from __future__ import annotations

import json
import hashlib
import os
import re
import sys
import time
from collections import OrderedDict
from datetime import datetime
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

import requests

import curl_cffi
from curl_cffi.requests import Session as CurlSession

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT_SECONDS = 20

SKILL_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = SKILL_ROOT / "data"
SESSION_FILE = DATA_DIR / "wechat_session.json"
STATE_FILE = DATA_DIR / "wechat_runtime_state.json"
OUTPUT_FOLDER_NAME = "微信公众号文章下载"

TITLE_PATTERNS = (
    re.compile(r'var\s+msg_title\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+msg_title\s*=\s*'([^']*)'"),
)
ACCOUNT_PATTERNS = (
    re.compile(r'var\s+nickname\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+nickname\s*=\s*'([^']*)'"),
)
ACCOUNT_ID_PATTERNS = (
    re.compile(r'var\s+user_name\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+user_name\s*=\s*'([^']*)'"),
)
SUMMARY_PATTERNS = (
    re.compile(r'var\s+msg_desc\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+msg_desc\s*=\s*'([^']*)'"),
)
COVER_PATTERNS = (
    re.compile(r'var\s+msg_cdn_url\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+msg_cdn_url\s*=\s*'([^']*)'"),
)
PUBLISH_PATTERNS = (
    re.compile(r'var\s+publish_time\s*=\s*"([^"]*)"'),
    re.compile(r"var\s+publish_time\s*=\s*'([^']*)'"),
)
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
MARKETING_PREFIX_PATTERNS = [
    re.compile(r"^点击上方蓝字"),
    re.compile(r"^点击蓝字"),
    re.compile(r"^关注公众号"),
    re.compile(r"^欢迎关注"),
    re.compile(r"^设为星标"),
    re.compile(r"^设置星标"),
]
MARKETING_CONTAINS_PATTERNS = [
    "点击关注公众号",
    "设置星标",
    "第一时间收到",
    "免费分析",
    "点击上方蓝字",
]


class ArticleHTMLParser(HTMLParser):
    def __init__(self, root_modes: tuple[str, ...]) -> None:
        super().__init__(convert_charrefs=True)
        self.root_modes = root_modes
        self.depth = 0
        self.content_depth = 0
        self.ignored_depth = 0
        self.content_parts: list[str] = []
        self.content_text_parts: list[str] = []
        self.image_urls: list[str] = []
        self.meta: dict[str, str] = {}
        self.text_parts = {
            "activity_name": [],
            "rich_media_title": [],
            "js_name": [],
            "js_author_name": [],
            "publish_time": [],
        }
        self.active_targets: list[tuple[str, int]] = []

    @staticmethod
    def _class_list(attrs: dict[str, str]) -> list[str]:
        return [item for item in attrs.get("class", "").split() if item]

    def _matches_content_root(self, attrs: dict[str, str]) -> bool:
        class_list = self._class_list(attrs)
        if "id_js_content" in self.root_modes and attrs.get("id") == "js_content":
            return True
        if "class_rich_media_content" in self.root_modes and "rich_media_content" in class_list:
            return True
        if "id_img_content" in self.root_modes and attrs.get("id") == "img-content":
            return True
        return False

    def _detect_text_target(self, attrs: dict[str, str]) -> str | None:
        class_list = self._class_list(attrs)
        if attrs.get("id") == "activity-name":
            return "activity_name"
        if "rich_media_title" in class_list:
            return "rich_media_title"
        if attrs.get("id") == "js_name":
            return "js_name"
        if attrs.get("id") == "js_author_name":
            return "js_author_name"
        if attrs.get("id") == "publish_time":
            return "publish_time"
        return None

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        self.depth += 1
        attrs = {key: value or "" for key, value in attrs_list}

        if tag == "meta":
            prop = attrs.get("property", "")
            if prop in {"og:title", "og:description", "og:image"} and attrs.get("content"):
                self.meta[prop] = attrs["content"]

        target = self._detect_text_target(attrs)
        if target:
            self.active_targets.append((target, self.depth))

        entering_content = self._matches_content_root(attrs)
        if entering_content:
            self.content_parts.append(self.get_starttag_text())
            self.content_depth = 1
        elif self.content_depth > 0:
            if tag in {"script", "style"}:
                self.ignored_depth = 1
                return
            self.content_parts.append(self.get_starttag_text())
            if tag not in VOID_TAGS:
                self.content_depth += 1

        if self.content_depth > 0 and tag == "img":
            image_url = _clean_text(attrs.get("data-src") or attrs.get("src") or "")
            if image_url and image_url not in self.image_urls:
                self.image_urls.append(image_url)

    def handle_startendtag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {key: value or "" for key, value in attrs_list}
        if tag == "meta":
            prop = attrs.get("property", "")
            if prop in {"og:title", "og:description", "og:image"} and attrs.get("content"):
                self.meta[prop] = attrs["content"]
        if self.content_depth > 0 or self._matches_content_root(attrs):
            self.content_parts.append(self.get_starttag_text())
        if tag == "img" and (self.content_depth > 0 or self._matches_content_root(attrs)):
            image_url = _clean_text(attrs.get("data-src") or attrs.get("src") or "")
            if image_url and image_url not in self.image_urls:
                self.image_urls.append(image_url)

    def handle_data(self, data: str) -> None:
        if self.ignored_depth > 0:
            return
        if self.content_depth > 0:
            self.content_parts.append(escape(data))
            cleaned = _clean_text(data)
            if cleaned:
                self.content_text_parts.append(cleaned)
        for target, _depth in self.active_targets:
            cleaned = _clean_text(data)
            if cleaned:
                self.text_parts[target].append(cleaned)

    def handle_endtag(self, tag: str) -> None:
        if self.ignored_depth > 0:
            self.ignored_depth -= 1
            self.depth -= 1
            return
        if self.content_depth > 0:
            self.content_parts.append(f"</{tag}>")
            self.content_depth -= 1
        while self.active_targets and self.active_targets[-1][1] == self.depth:
            self.active_targets.pop()
        self.depth -= 1


class ContentTextParser(HTMLParser):
    BLOCK_TAGS = {
        "p",
        "section",
        "article",
        "li",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignored_depth = 0
        self.current_parts: list[str] = []
        self.paragraphs: list[str] = []

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.ignored_depth += 1
            return
        if self.ignored_depth > 0:
            return
        if tag == "br":
            self.current_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored_depth > 0:
            if tag in {"script", "style"}:
                self.ignored_depth -= 1
            return
        if tag in self.BLOCK_TAGS:
            self._flush_paragraph()

    def handle_data(self, data: str) -> None:
        if self.ignored_depth > 0:
            return
        text = unescape(str(data or "")).replace("\u200b", "")
        if not text:
            return
        normalized = re.sub(r"[ \t\r\f\v]+", " ", text)
        if normalized.strip():
            self.current_parts.append(normalized)

    def close(self) -> None:
        super().close()
        self._flush_paragraph()

    def _flush_paragraph(self) -> None:
        if not self.current_parts:
            return
        text = "".join(self.current_parts)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
        text = re.sub(r"[ ]{2,}", " ", text)
        text = re.sub(r"\s+([，。！？；：、”’）】》〉])", r"\1", text)
        text = re.sub(r"([“‘（【《〈])\s+", r"\1", text)
        text = text.strip()
        if text:
            self.paragraphs.append(text)
        self.current_parts = []


class ContentBlockParser(HTMLParser):
    BLOCK_TAGS = ContentTextParser.BLOCK_TAGS

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignored_depth = 0
        self.current_parts: list[str] = []
        self.blocks: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        attrs = {key: value or "" for key, value in attrs_list}
        if tag in {"script", "style"}:
            self.ignored_depth += 1
            return
        if self.ignored_depth > 0:
            return
        if tag == "br":
            self.current_parts.append("\n")
            return
        if tag == "img":
            self._flush_paragraph()
            image_url = _clean_text(attrs.get("data-src") or attrs.get("src") or "")
            if image_url:
                self.blocks.append({"type": "image", "url": image_url})

    def handle_endtag(self, tag: str) -> None:
        if self.ignored_depth > 0:
            if tag in {"script", "style"}:
                self.ignored_depth -= 1
            return
        if tag in self.BLOCK_TAGS:
            self._flush_paragraph()

    def handle_data(self, data: str) -> None:
        if self.ignored_depth > 0:
            return
        text = unescape(str(data or "")).replace("\u200b", "")
        if not text:
            return
        normalized = re.sub(r"[ \t\r\f\v]+", " ", text)
        if normalized.strip():
            self.current_parts.append(normalized)

    def close(self) -> None:
        super().close()
        self._flush_paragraph()

    def _flush_paragraph(self) -> None:
        if not self.current_parts:
            return
        text = "".join(self.current_parts)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
        text = re.sub(r"[ ]{2,}", " ", text)
        text = re.sub(r"\s+([，。！？；：、”’）】》〉])", r"\1", text)
        text = re.sub(r"([“‘（【《〈])\s+", r"\1", text)
        text = text.strip()
        if text:
            self.blocks.append({"type": "paragraph", "text": text})
        self.current_parts = []


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_runtime_state() -> dict[str, Any]:
    ensure_data_dir()
    if not STATE_FILE.exists():
        return {"accounts": {}, "cooldowns": {}}
    try:
        payload = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"accounts": {}, "cooldowns": {}}
    if not isinstance(payload, dict):
        return {"accounts": {}, "cooldowns": {}}
    accounts = payload.get("accounts")
    cooldowns = payload.get("cooldowns")
    return {
        "accounts": accounts if isinstance(accounts, dict) else {},
        "cooldowns": cooldowns if isinstance(cooldowns, dict) else {},
    }


def _save_runtime_state(state: dict[str, Any]) -> None:
    ensure_data_dir()
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_text(value: Any, fallback: str = "") -> str:
    text = str(value or "").strip()
    return text if text else fallback


def normalize_text(value: str) -> str:
    return "".join(str(value).lower().split())


def _account_state_key(account_name: str) -> str:
    return normalize_text(account_name)


def _session_state_key(session: dict[str, str]) -> str:
    token = safe_text(session.get("token"))
    cookie = safe_text(session.get("cookie"))
    raw = f"{token}|{cookie}"
    if not raw.strip("|"):
        return "anonymous"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def get_cached_account_identity(account_name: str) -> dict[str, Any] | None:
    state = _load_runtime_state()
    payload = state["accounts"].get(_account_state_key(account_name))
    return payload if isinstance(payload, dict) else None


def remember_account_identity(account_name: str, identity: dict[str, Any]) -> None:
    key = _account_state_key(account_name)
    if not key:
        return
    state = _load_runtime_state()
    state["accounts"][key] = {
        "account_name": safe_text(account_name),
        "nickname": safe_text(identity.get("nickname"), account_name),
        "alias": safe_text(identity.get("alias")),
        "fakeid": safe_text(identity.get("fakeid")),
        "match_type": safe_text(identity.get("match_type")),
        "updated_at": now_text(),
    }
    _save_runtime_state(state)


def clear_account_identity(account_name: str) -> None:
    key = _account_state_key(account_name)
    if not key:
        return
    state = _load_runtime_state()
    if key in state["accounts"]:
        state["accounts"].pop(key, None)
        _save_runtime_state(state)


def _purge_expired_cooldowns(state: dict[str, Any]) -> bool:
    changed = False
    now_ts = time.time()
    cooldowns = state.get("cooldowns", {})
    if not isinstance(cooldowns, dict):
        state["cooldowns"] = {}
        return True
    for key, payload in list(cooldowns.items()):
        if not isinstance(payload, dict):
            cooldowns.pop(key, None)
            changed = True
            continue
        until_ts = float(payload.get("until_ts", 0) or 0)
        if until_ts <= now_ts:
            cooldowns.pop(key, None)
            changed = True
    return changed


def _cooldown_key(resource: str, account_name: str, session: dict[str, str]) -> str:
    return "|".join([safe_text(resource), _session_state_key(session), _account_state_key(account_name) or "-"])


def get_active_cooldown(resource: str, account_name: str, session: dict[str, str]) -> dict[str, Any] | None:
    state = _load_runtime_state()
    if _purge_expired_cooldowns(state):
        _save_runtime_state(state)
    payload = state["cooldowns"].get(_cooldown_key(resource, account_name, session))
    return payload if isinstance(payload, dict) else None


def set_cooldown(resource: str, account_name: str, session: dict[str, str], wait_seconds: int, reason: str) -> dict[str, Any]:
    effective_wait = max(int(wait_seconds or 0), 180)
    until_ts = time.time() + effective_wait
    payload = {
        "resource": safe_text(resource),
        "account_name": safe_text(account_name),
        "session_key": _session_state_key(session),
        "reason": safe_text(reason),
        "wait_seconds": effective_wait,
        "set_at": now_text(),
        "until_ts": until_ts,
        "until_text": datetime.fromtimestamp(until_ts).strftime("%Y-%m-%d %H:%M:%S"),
    }
    state = _load_runtime_state()
    state["cooldowns"][_cooldown_key(resource, account_name, session)] = payload
    _save_runtime_state(state)
    return payload


def ensure_cooldown_clear(resource: str, account_name: str, session: dict[str, str]) -> None:
    payload = get_active_cooldown(resource, account_name, session)
    if not payload:
        return
    until_text = safe_text(payload.get("until_text"))
    reason = safe_text(payload.get("reason"), "freq control")
    raise RuntimeError(f"{resource} 接口仍处于冷却中，原因：{reason}。请在 {until_text} 后再试。")


def sanitize_path_name(value: str, fallback: str = "未命名公众号") -> str:
    text = safe_text(value, fallback)
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip().rstrip(".")
    return sanitized or fallback


def get_documents_dir() -> Path:
    # 跨平台: 优先用环境变量,否则用 ~/Documents
    # Linux 服务器可能没有 ~/Documents,fallback 到 DATA_DIR
    env_path = os.environ.get("OUTPUT_ROOT", "")
    if env_path:
        return Path(env_path)
    home = Path.home()
    documents = home / "Documents"
    if documents.exists():
        return documents
    # Linux fallback: 用 DATA_DIR
    from app.config import settings
    data_dir = Path(settings.DATA_DIR)
    if not data_dir.is_absolute():
        data_dir = data_dir.resolve()
    fallback = data_dir / "downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_default_output_root() -> Path:
    return get_documents_dir() / OUTPUT_FOLDER_NAME


def build_output_dir(account_name: str, output_root: Path | None = None) -> Path:
    root = output_root or get_default_output_root()
    return root / sanitize_path_name(account_name)


def _clean_text(value: Any) -> str:
    return unescape(str(value or "")).replace("\u200b", "").strip()


def _extract_by_patterns(raw_html: str, patterns: tuple[re.Pattern[str], ...]) -> str:
    for pattern in patterns:
        matched = pattern.search(raw_html)
        if matched:
            return _clean_text(matched.group(1))
    return ""


def normalize_article_url(url: str) -> str:
    normalized = str(url).strip()
    if normalized.startswith("http://mp.weixin.qq.com/"):
        normalized = "https://" + normalized[len("http://") :]
    return normalized


def article_has_content(article: dict[str, Any]) -> bool:
    title = safe_text(article.get("title"))
    content_text = safe_text(article.get("content_text"))
    content_html = safe_text(article.get("content_html"))
    return bool(title and (content_text or content_html))


def article_has_unwanted_markers(article: dict[str, Any]) -> bool:
    text = safe_text(article.get("content_text"))
    if "完成验证后即可继续访问" in text:
        return True
    if "环境异常" in text and "去验证" in text:
        return True
    markers = ["System.import", "var first_sceen__time"]
    return any(marker in text for marker in markers)


def classify_failure(error_text: str) -> str:
    text = safe_text(error_text).lower()
    if not text:
        return "unknown"
    if "freq control" in text:
        return "freq_control"
    if "重新扫码登录" in text or "登录态" in text:
        return "session_expired"
    if "正文为空" in text or "正文内容" in text:
        return "empty_content"
    if "验证页" in text or "完成验证后即可继续访问" in text or "去验证" in text:
        return "blocked_page"
    if "暂时无法查看" in text or "内容已被删除" in text or "文章不存在" in text:
        return "article_unavailable"
    if "图片" in text:
        return "image_error"
    if "http " in text or "抓取失败" in text or "url" in text:
        return "network_error"
    return "content_error"


def is_marketing_paragraph(text: str) -> bool:
    value = safe_text(text)
    if not value:
        return False
    compact = re.sub(r"\s+", "", value)
    if any(pattern.search(compact) for pattern in MARKETING_PREFIX_PATTERNS):
        return True
    return sum(1 for marker in MARKETING_CONTAINS_PATTERNS if marker in compact) >= 2


def trim_marketing_blocks(blocks: list[dict[str, str]]) -> list[dict[str, str]]:
    trimmed = list(blocks)
    while trimmed and trimmed[0].get("type") == "paragraph" and is_marketing_paragraph(safe_text(trimmed[0].get("text"))):
        trimmed.pop(0)
    return trimmed


def build_summary_from_blocks(blocks: list[dict[str, str]]) -> str:
    for block in blocks:
        if block.get("type") != "paragraph":
            continue
        text = safe_text(block.get("text"))
        if not text or is_marketing_paragraph(text):
            continue
        return text[:120].strip()
    return ""


def trim_article_content(article: dict[str, Any]) -> dict[str, Any]:
    content_blocks = normalize_content_blocks(article.get("content_blocks"))
    if not content_blocks:
        return article
    trimmed_blocks = trim_marketing_blocks(content_blocks)
    if not trimmed_blocks:
        trimmed_blocks = content_blocks
    article["content_blocks"] = trimmed_blocks
    article["image_urls"] = collect_image_urls_from_blocks(trimmed_blocks)
    article["content_text"] = "\n\n".join(
        safe_text(block.get("text"))
        for block in trimmed_blocks
        if block.get("type") == "paragraph" and safe_text(block.get("text"))
    )
    summary = safe_text(article.get("summary"))
    if not summary or is_marketing_paragraph(summary):
        article["summary"] = build_summary_from_blocks(trimmed_blocks) or (article["content_text"].split("\n", 1)[0][:120].strip() if article["content_text"] else "")
    return article


def _format_timestamp(value: Any) -> str:
    try:
        return datetime.fromtimestamp(int(value)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def match_account_name(account_name: str, source_name: str) -> str:
    normalized_query = normalize_text(account_name)
    normalized_source = normalize_text(source_name)
    if not normalized_query or not normalized_source:
        return "fuzzy"
    if normalized_query == normalized_source:
        return "exact"
    if normalized_query in normalized_source or normalized_source in normalized_query:
        return "contains"
    return "fuzzy"


def select_official_account(account_name: str, accounts: list[dict[str, Any]]) -> dict[str, Any] | None:
    ranked_accounts: list[tuple[int, dict[str, Any]]] = []
    priority = {"exact": 0, "contains": 1, "fuzzy": 2}
    for account in accounts:
        nickname = safe_text(account.get("nickname"))
        alias = safe_text(account.get("alias"))
        nickname_match = match_account_name(account_name, nickname)
        alias_match = match_account_name(account_name, alias)
        match_type = nickname_match
        if priority[alias_match] < priority[nickname_match]:
            match_type = alias_match
        ranked_accounts.append((priority[match_type], account))

    if not ranked_accounts:
        return None
    ranked_accounts.sort(key=lambda item: item[0])
    return ranked_accounts[0][1]


def search_wechat_articles_brave(query: str, fetch_count: int, variants: list[str] | None = None) -> list[dict[str, str]]:
    candidate_queries = [safe_text(item) for item in (variants or [query]) if safe_text(item)]
    if not candidate_queries:
        candidate_queries = [safe_text(query)]

    seen_urls: set[str] = set()
    results: list[dict[str, str]] = []
    for keyword in candidate_queries:
        request = Request(
            f"https://search.brave.com/search?{urlencode({'q': f'{keyword} site:mp.weixin.qq.com', 'source': 'web'})}",
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with urlopen(request, timeout=20) as response:
                page = response.read().decode("utf-8", errors="ignore")
        except HTTPError as exc:
            if exc.code == 429:
                raise RuntimeError("Brave 搜索触发频率限制，请稍后重试。") from exc
            raise RuntimeError(f"Brave 搜索失败：HTTP {exc.code}") from exc
        except URLError as exc:
            raise RuntimeError(f"Brave 搜索失败：{exc.reason}") from exc

        for raw_link in re.findall(r'https://mp\.weixin\.qq\.com/s[^"\'\s<>]+', page):
            url = normalize_article_url(unescape(raw_link).replace("&amp;", "&").replace("...", "").strip())
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            details = collect_single_article(url)
            if details.get("ok") and isinstance(details.get("article"), dict):
                article = details["article"]
                results.append(
                    {
                        "title": safe_text(article.get("title")),
                        "url": url,
                        "source": safe_text(article.get("account_name")),
                        "date": safe_text(article.get("publish_time")),
                        "snippet": safe_text(article.get("summary")) or safe_text(article.get("content_text"))[:120],
                    }
                )
            else:
                results.append(
                    {
                        "title": "",
                        "url": url,
                        "source": "",
                        "date": "",
                        "snippet": "搜索命中链接，待正文采集时再次解析。",
                    }
                )
            if len(results) >= fetch_count:
                return results
    return results


def discover_articles_by_account_search(
    account_name: str,
    limit: int | None = None,
    variants: list[str] | None = None,
    preferred_names: list[str] | None = None,
    allow_fuzzy: bool = True,
) -> dict[str, Any]:
    query = safe_text(account_name)
    if not query:
        raise ValueError("公众号名称不能为空。")

    visible_limit = limit or 10
    fetch_count = max(visible_limit * 3, 10)
    articles = search_wechat_articles_brave(
        query,
        fetch_count=fetch_count,
        variants=variants or [query, f"{query} 公众号", f"{query} 微信公众号"],
    )

    preferred_keys = [safe_text(item) for item in (preferred_names or []) if safe_text(item)]
    ranked: list[tuple[int, dict[str, Any]]] = []
    priority = {"exact": 0, "contains": 1, "fuzzy": 2}
    for item in articles:
        source = safe_text(item.get("source"))
        match_candidates = [match_account_name(query, source)]
        match_candidates.extend(match_account_name(name, source) for name in preferred_keys)
        match_type = min(match_candidates, key=lambda value: priority[value])
        ranked.append(
            (
                priority[match_type],
                {
                    "title": safe_text(item.get("title")),
                    "url": safe_text(item.get("url")),
                    "source": safe_text(item.get("source")),
                    "date": safe_text(item.get("date")),
                    "snippet": safe_text(item.get("snippet")),
                    "match_type": match_type,
                },
            )
        )

    ranked.sort(key=lambda item: item[0])
    all_results = [item[1] for item in ranked if safe_text(item[1].get("url"))]
    preferred = [item for item in all_results if safe_text(item.get("match_type")) != "fuzzy"]
    visible_results = (preferred if preferred or not allow_fuzzy else [])[:visible_limit]
    if not visible_results and allow_fuzzy:
        visible_results = all_results[:visible_limit]

    warning = ""
    if not visible_results:
        warning = "没有发现来源可确认属于目标公众号的文章。"
    elif not preferred:
        warning = "没有找到来源公众号完全匹配的文章，当前返回的是近似搜索结果。"

    return {
        "query": query,
        "count": len(visible_results),
        "selected_account": None,
        "results": visible_results,
        "warning": warning,
        "known_hit_url": "",
        "stop_reason": "exhausted",
        "discovery_source": "search",
    }


def parse_wechat_article_html(html: str, url: str) -> dict[str, Any]:
    parser: ArticleHTMLParser | None = None
    for root_modes in [
        ("id_js_content",),
        ("class_rich_media_content",),
        ("id_img_content",),
    ]:
        candidate = ArticleHTMLParser(root_modes)
        candidate.feed(html)
        candidate.close()
        if candidate.content_text_parts or candidate.content_parts:
            parser = candidate
            break
    if parser is None:
        parser = ArticleHTMLParser(("id_js_content",))
        parser.feed(html)
        parser.close()
    title = (
        _clean_text(" ".join(parser.text_parts["activity_name"]))
        or _clean_text(" ".join(parser.text_parts["rich_media_title"]))
        or _clean_text(parser.meta.get("og:title", ""))
        or _extract_by_patterns(html, TITLE_PATTERNS)
    )
    account_name = _clean_text(" ".join(parser.text_parts["js_name"])) or _extract_by_patterns(html, ACCOUNT_PATTERNS)
    account_id = _extract_by_patterns(html, ACCOUNT_ID_PATTERNS)
    author = _clean_text(" ".join(parser.text_parts["js_author_name"]))
    publish_time = _clean_text(" ".join(parser.text_parts["publish_time"])) or _extract_by_patterns(html, PUBLISH_PATTERNS)
    summary = _clean_text(parser.meta.get("og:description", "")) or _extract_by_patterns(html, SUMMARY_PATTERNS)
    cover_url = _clean_text(parser.meta.get("og:image", "")) or _extract_by_patterns(html, COVER_PATTERNS)

    content_html = "".join(parser.content_parts).strip()
    content_blocks = html_to_content_blocks(content_html)
    content_text = html_to_readable_text(content_html)
    image_urls = collect_image_urls_from_blocks(content_blocks) or list(parser.image_urls)

    # 尝试用 Scrapling WeChatArticleExtractor 补充字段
    try:
        # 从环境变量读 Scrapling 路径 (生产部署应 pip install scrapling)
        import os as _os
        import sys as _sys
        _extractor_path = _os.environ.get("SCRAPLING_PATH", "")
        if _extractor_path and _extractor_path not in _sys.path:
            _sys.path.insert(0, _extractor_path)
        from scrapling.extractors.wechat import WeChatArticleExtractor as _Extractor
        _enhanced = _Extractor.from_html(html, url=url)
        # 补充当前解析器遗漏的字段（不覆盖现有值）
        if not publish_time and _enhanced.get("publish_time"):
            publish_time = _enhanced["publish_time"]
        if not image_urls and _enhanced.get("image_urls"):
            image_urls = _enhanced["image_urls"]
        # 添加额外字段（当前解析器没有的）
        extra = {
            "publish_timestamp": _enhanced.get("publish_timestamp"),
            "comment_id": _enhanced.get("comment_id", ""),
            "source_url": _enhanced.get("source_url", ""),
            "video_urls": _enhanced.get("video_urls", []),
        }
    except (ImportError, AttributeError, Exception):
        extra = {}

    result = {
        "url": url,
        "title": title,
        "account_name": account_name,
        "account_id": account_id,
        "author": author,
        "publish_time": publish_time,
        "summary": summary,
        "cover_url": cover_url,
        "content_html": content_html,
        "content_blocks": content_blocks,
        "content_text": content_text,
        "image_urls": image_urls,
    }
    if extra:
        result.update(extra)
    return result


def html_to_readable_text(content_html: str) -> str:
    parser = ContentTextParser()
    parser.feed(content_html or "")
    parser.close()
    return "\n\n".join(item for item in parser.paragraphs if item)


def html_to_content_blocks(content_html: str) -> list[dict[str, str]]:
    parser = ContentBlockParser()
    parser.feed(content_html or "")
    parser.close()
    return [item for item in parser.blocks if item.get("type") in {"paragraph", "image"}]


def normalize_content_blocks(blocks: Any) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    if not isinstance(blocks, list):
        return normalized
    for item in blocks:
        if not isinstance(item, dict):
            continue
        block_type = safe_text(item.get("type"))
        if block_type == "paragraph":
            text = safe_text(item.get("text"))
            if text:
                normalized.append({"type": "paragraph", "text": text})
        elif block_type == "image":
            url = safe_text(item.get("url"))
            if url:
                normalized.append({"type": "image", "url": url})
    return normalized


def collect_image_urls_from_blocks(blocks: list[dict[str, str]]) -> list[str]:
    image_urls: list[str] = []
    seen: set[str] = set()
    for item in blocks:
        if item.get("type") != "image":
            continue
        url = safe_text(item.get("url"))
        if not url or url in seen:
            continue
        seen.add(url)
        image_urls.append(url)
    return image_urls


def read_session() -> dict[str, str] | None:
    if not SESSION_FILE.exists():
        return None
    try:
        payload = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except Exception:
        delete_session()
        return None
    if not isinstance(payload, dict):
        delete_session()
        return None
    token = safe_text(payload.get("token"))
    cookie = safe_text(payload.get("cookie"))
    if not token or not cookie or not token.isdigit():
        delete_session()
        return None
    if "wxuin=" not in cookie or "data_ticket=" not in cookie:
        delete_session()
        return None
    return {
        "token": token,
        "cookie": cookie,
        "url": safe_text(payload.get("url")),
        "saved_at": safe_text(payload.get("saved_at")),
    }


def save_session(session: dict[str, str]) -> None:
    ensure_data_dir()
    payload = {
        "token": safe_text(session.get("token")),
        "cookie": safe_text(session.get("cookie")),
        "url": safe_text(session.get("url")),
        "saved_at": now_text(),
    }
    SESSION_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def delete_session() -> None:
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()


def build_cookie_string(cookies: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in cookies:
        name = safe_text(item.get("name"))
        value = str(item.get("value", ""))
        if name:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


def parse_cookie_string(cookie: str) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for raw_part in safe_text(cookie).split(";"):
        part = raw_part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = safe_text(name)
        if not name:
            continue
        parsed.append(
            {
                "name": name,
                "value": value.strip(),
                "domain": "mp.weixin.qq.com",
                "path": "/",
                "httpOnly": False,
                "secure": True,
            }
        )
    return parsed


def build_playwright_launch_kwargs(headless: bool) -> dict[str, Any]:
    launch_kwargs: dict[str, Any] = {"headless": headless}
    # 跨平台 Chromium 路径优先级
    # 1. 环境变量 CHROME_EXECUTABLE_PATH (运维设置)
    # 2. Mac 默认路径
    # 3. Linux 常见路径 (apt 装的 chromium / chrome)
    # 4. channel="chrome" (fallback)
    candidates = []
    env_chrome = os.environ.get("CHROME_EXECUTABLE_PATH", "")
    if env_chrome:
        candidates.append(env_chrome)
    if sys.platform == "darwin":
        candidates.append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    elif sys.platform.startswith("linux"):
        candidates.extend([
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/google-chrome",
            "/opt/google/chrome/chrome",
        ])
    elif sys.platform == "win32":
        candidates.extend([
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ])

    for path in candidates:
        if path and Path(path).exists():
            launch_kwargs["executable_path"] = path
            return launch_kwargs

    # fallback: Playwright 内置 channel
    launch_kwargs["channel"] = "chrome"
    return launch_kwargs


def capture_wechat_session(timeout_seconds: int = 180) -> dict[str, str]:
    if timeout_seconds < 30 or timeout_seconds > 300:
        raise ValueError("扫码等待时间必须在 30 到 300 秒之间")
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise RuntimeError("缺少依赖 playwright，请先安装并执行 playwright install。") from exc

    with sync_playwright() as playwright:
        launch_kwargs = build_playwright_launch_kwargs(headless=False)
        try:
            browser = playwright.chromium.launch(**launch_kwargs)
        except Exception:
            fallback_kwargs = {"headless": False}
            browser = playwright.chromium.launch(**fallback_kwargs)
        context = browser.new_context()
        page = context.new_page()
        try:
            page.goto("https://mp.weixin.qq.com/", wait_until="domcontentloaded", timeout=30000)
            deadline = datetime.now().timestamp() + timeout_seconds
            token = ""
            current_url = page.url
            while datetime.now().timestamp() < deadline:
                current_url = page.url
                if "token=" in current_url:
                    token = current_url.split("token=")[-1].split("&")[0]
                    break
                page.wait_for_timeout(1000)

            cookies = [
                item
                for item in context.cookies()
                if "mp.weixin.qq.com" in str(item.get("domain", ""))
            ]
        finally:
            browser.close()

    cookie = build_cookie_string(cookies)
    if not token or not cookie:
        raise RuntimeError("没有拿到有效登录态。请确认你已经扫码并进入公众号后台。")
    session = {"token": token, "cookie": cookie, "url": current_url}
    save_session(session)
    return session


def wechat_public_request(
    path: str,
    params: dict[str, Any],
    cookie: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    method: str = "GET",
    referer: str = "https://mp.weixin.qq.com/",
    retries: int = 6,
    retry_on_freq_control: bool = True,
) -> dict[str, Any]:
    """微信公众平台后台 API 请求（使用 curl_cffi 模拟 Chrome TLS 指纹）
    
    使用 curl_cffi 替代 requests 以绕过 TLS 指纹检测。
    requests 使用 Python 原生 urllib TLS 栈，指纹特征明显。
    curl_cffi 使用 curl 引擎 + Chrome131 的 TLS 参数，指纹与真实浏览器一致。
    """
    from urllib.parse import urlencode
    request_headers = {
        "User-Agent": USER_AGENT,
        "Cookie": cookie,
        "Referer": referer,
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    last_error = "公众号平台请求失败。"
    for attempt in range(retries):
        session = None
        try:
            session = CurlSession()
            full_url = f"https://mp.weixin.qq.com{path}?{urlencode(params)}"
            response = session.get(
                full_url,
                impersonate="chrome131",
                headers=request_headers,
                timeout=timeout,
            )
            response.raise_for_status()
            raw_body = response.text
        except curl_cffi.requests.exceptions.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else "unknown"
            last_error = f"公众号平台请求失败：HTTP {status_code}"
            if attempt + 1 >= retries:
                raise RuntimeError(last_error) from exc
            time.sleep(5 + attempt * 4)
            continue
        except curl_cffi.requests.exceptions.RequestException as exc:
            last_error = f"公众号平台请求失败：{exc}"
            if attempt + 1 >= retries:
                raise RuntimeError(last_error) from exc
            time.sleep(5 + attempt * 4)
            continue
        except Exception as exc:
            # 兜底：捕获其他异常（如 curl_cffi 网络错误）
            last_error = f"公众号平台请求失败：{exc}"
            if attempt + 1 >= retries:
                raise RuntimeError(last_error) from exc
            time.sleep(5 + attempt * 4)
            continue
        finally:
            if session:
                session.close()
                session = None

        try:
            payload = json.loads(raw_body)
        except Exception as exc:
            raise RuntimeError("公众号平台返回了非 JSON 数据，请检查登录态是否有效。") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("公众号平台返回格式异常。")

        base_resp = payload.get("base_resp", {})
        if isinstance(base_resp, dict):
            ret = int(base_resp.get("ret", 0) or 0)
            err_msg = safe_text(base_resp.get("err_msg"))
            if ret == 200003:
                raise RuntimeError("已保存登录态已失效，请重新扫码登录。")
            if ret and ret != 0:
                last_error = f"公众号平台返回错误：{err_msg or f'ret={ret}'}"
                if retry_on_freq_control and "freq control" in err_msg.lower() and attempt + 1 < retries:
                    time.sleep(5 + attempt * 4)
                    continue
                raise RuntimeError(last_error)
        return payload
    raise RuntimeError(last_error)


def wechat_public_request_with_freq_control_window(
    path: str,
    params: dict[str, Any],
    cookie: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    method: str = "GET",
    referer: str = "https://mp.weixin.qq.com/",
    wait_seconds: int = 0,
    retry_interval_seconds: int = 15,
    status_callback: Any = None,
    cooldown_resource: str = "",
    cooldown_account_name: str = "",
    cooldown_session: dict[str, str] | None = None,
) -> dict[str, Any]:
    resource_name = safe_text(cooldown_resource or path.rsplit("/", 1)[-1] or "wechat")
    session_payload = cooldown_session or {}
    if session_payload and cooldown_account_name:
        ensure_cooldown_clear(resource_name, cooldown_account_name, session_payload)
    try:
        return wechat_public_request(
            path,
            params,
            cookie,
            timeout=timeout,
            method=method,
            referer=referer,
            retries=1,
            retry_on_freq_control=False,
        )
    except RuntimeError as exc:
        message = safe_text(exc)
        if "freq control" not in message.lower():
            raise
        if session_payload and cooldown_account_name:
            cooldown = set_cooldown(resource_name, cooldown_account_name, session_payload, wait_seconds, message)
            cooldown_until = safe_text(cooldown.get("until_text"))
            if callable(status_callback):
                status_callback(f"{resource_name} 接口触发频控，已进入冷却，到 {cooldown_until} 前不再重试。")
            raise RuntimeError(f"{message}，已写入冷却窗口，请在 {cooldown_until} 后再试。") from exc
        raise


def validate_session(
    cookie: str,
    token: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    check_article_api: bool = False,
) -> dict[str, Any]:
    try:
        session = CurlSession()
        resp = session.get(
            f"https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token={token}",
            impersonate="chrome131",
            headers={
                "User-Agent": USER_AGENT,
                "Cookie": cookie,
                "Referer": "https://mp.weixin.qq.com/",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        final_url = str(resp.url)
        body = resp.text
    except Exception as exc:
        return {
            "valid": False,
            "expired": False,
            "probe_failed": True,
            "message": f"暂时无法连接微信后台，不能据此判断登录态失效：{exc}",
        }

    if "acctclose" in final_url or "login" in final_url or "scan" in final_url or "token=" not in final_url:
        return {"valid": False, "expired": True, "message": "本地登录态已失效，请重新扫码登录。"}
    if "登录" in body and "公众号" not in body:
        return {"valid": False, "expired": True, "message": "本地登录态已失效，请重新扫码登录。"}

    if not check_article_api:
        return {
            "valid": True,
            "expired": False,
            "article_api_available": True,
            "message": "已读取本地登录态。",
            "url": final_url,
        }

    try:
        search_payload = wechat_public_request(
            "/cgi-bin/searchbiz",
            {
                "lang": "zh_CN",
                "f": "json",
                "token": token,
                "query": "微信",
                "count": "1",
                "action": "search_biz",
                "ajax": "1",
                "begin": "0",
            },
            cookie,
            timeout=timeout,
            retries=1,
            retry_on_freq_control=False,
        )
    except RuntimeError as exc:
        message = safe_text(exc)
        if "重新扫码登录" in message or "登录态" in message:
            return {"valid": False, "expired": True, "article_api_available": False, "message": message}
        return {"valid": True, "expired": False, "article_api_available": False, "message": message, "url": final_url}

    fakeid = ""
    accounts = search_payload.get("list", []) if isinstance(search_payload, dict) else []
    if isinstance(accounts, list) and accounts:
        fakeid = safe_text(accounts[0].get("fakeid"))

    if fakeid:
        try:
            wechat_public_request(
                "/cgi-bin/appmsg",
                {
                    "lang": "zh_CN",
                    "f": "json",
                    "token": token,
                    "query": "",
                    "begin": "0",
                    "count": "1",
                    "type": "9",
                    "action": "list_ex",
                    "fakeid": fakeid,
                },
                cookie,
                timeout=timeout,
                retries=1,
                retry_on_freq_control=False,
            )
        except RuntimeError as exc:
            message = safe_text(exc)
            if "重新扫码登录" in message or "登录态" in message:
                return {"valid": False, "expired": True, "article_api_available": False, "message": message}
            return {
                "valid": True,
                "expired": False,
                "article_api_available": False,
                "message": message,
                "url": final_url,
            }

    return {
        "valid": True,
        "expired": False,
        "article_api_available": True,
        "message": "已读取本地登录态。",
        "url": final_url,
    }


def ensure_session(timeout_seconds: int = 180) -> tuple[dict[str, str], str]:
    session = read_session()
    if session:
        validation = validate_session(session["cookie"], session["token"], check_article_api=False)
        if validation.get("valid"):
            session["url"] = safe_text(validation.get("url"), session.get("url", ""))
            return session, "reused"
        delete_session()

    session = capture_wechat_session(timeout_seconds=timeout_seconds)
    validation = validate_session(session["cookie"], session["token"], check_article_api=False)
    if not validation.get("valid"):
        delete_session()
        raise RuntimeError(safe_text(validation.get("message"), "扫码后的登录态无效，请重新扫码登录。"))
    session["url"] = safe_text(validation.get("url"), session.get("url", ""))
    save_session(session)
    return session, "logged_in"


def discover_official_account_identity(
    account_name: str,
    session: dict[str, str],
    freq_control_wait_seconds: int = 0,
    freq_control_retry_interval_seconds: int = 15,
    status_callback: Any = None,
    use_cache: bool = True,
) -> dict[str, Any] | None:
    query = safe_text(account_name)
    if not query:
        raise ValueError("公众号名称不能为空。")

    if use_cache:
        cached_identity = get_cached_account_identity(query)
        if cached_identity and safe_text(cached_identity.get("fakeid")):
            return {
                "nickname": safe_text(cached_identity.get("nickname"), query),
                "alias": safe_text(cached_identity.get("alias")),
                "fakeid": safe_text(cached_identity.get("fakeid")),
                "match_type": safe_text(cached_identity.get("match_type"), "cached"),
                "identity_source": "cache",
            }

    token = safe_text(session.get("token"))
    cookie = safe_text(session.get("cookie"))
    payload = wechat_public_request_with_freq_control_window(
        "/cgi-bin/searchbiz",
        {
            "lang": "zh_CN",
            "f": "json",
            "token": token,
            "query": query,
            "count": "5",
            "action": "search_biz",
            "ajax": "1",
            "begin": "0",
        },
        cookie,
        wait_seconds=freq_control_wait_seconds,
        retry_interval_seconds=freq_control_retry_interval_seconds,
        status_callback=status_callback,
        cooldown_resource="searchbiz",
        cooldown_account_name=query,
        cooldown_session=session,
    )
    accounts = payload.get("list", [])
    if not isinstance(accounts, list) or not accounts:
        return None

    selected = select_official_account(query, accounts)
    if selected is None:
        return None

    selected_name = safe_text(selected.get("nickname"), query)
    selected_alias = safe_text(selected.get("alias"))
    identity = {
        "nickname": selected_name,
        "alias": selected_alias,
        "fakeid": safe_text(selected.get("fakeid")),
        "match_type": match_account_name(query, selected_name or selected_alias),
        "identity_source": "searchbiz",
    }
    remember_account_identity(query, identity)
    return identity


def discover_articles_by_account_authenticated(
    account_name: str,
    session: dict[str, str],
    limit: int | None = None,
    known_urls: set[str] | None = None,
    freq_control_wait_seconds: int = 0,
    freq_control_retry_interval_seconds: int = 15,
    status_callback: Any = None,
) -> dict[str, Any]:
    query = safe_text(account_name)
    if not query:
        raise ValueError("公众号名称不能为空。")
    token = safe_text(session.get("token"))
    cookie = safe_text(session.get("cookie"))
    selected_account = discover_official_account_identity(
        query,
        session,
        freq_control_wait_seconds=freq_control_wait_seconds,
        freq_control_retry_interval_seconds=freq_control_retry_interval_seconds,
        status_callback=status_callback,
    )
    if selected_account is None:
        return {"query": query, "count": 0, "selected_account": None, "results": [], "warning": "没有找到匹配公众号。"}

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    known_url_set = {normalize_article_url(url) for url in (known_urls or set()) if safe_text(url)}
    encountered_known_url = ""
    refreshed_identity = False
    limit_reached = False
    begin = 0
    while True:
        fakeid = safe_text(selected_account.get("fakeid"))
        selected_name = safe_text(selected_account.get("nickname"), query)
        selected_alias = safe_text(selected_account.get("alias"))
        identity_source = safe_text(selected_account.get("identity_source"), "searchbiz")
        if not fakeid:
            raise RuntimeError("公众号平台返回缺少 fakeid，无法继续拉取历史文章。")
        articles_payload = wechat_public_request_with_freq_control_window(
            "/cgi-bin/appmsg",
            {
                "lang": "zh_CN",
                "f": "json",
                "token": token,
                "query": "",
                "begin": str(begin),
                "count": "5",
                "type": "9",
                "action": "list_ex",
                "fakeid": fakeid,
            },
            cookie,
            wait_seconds=freq_control_wait_seconds,
            retry_interval_seconds=freq_control_retry_interval_seconds,
            status_callback=status_callback,
            cooldown_resource="appmsg",
            cooldown_account_name=query,
            cooldown_session=session,
        )
        article_items = articles_payload.get("app_msg_list", [])
        if not isinstance(article_items, list) or not article_items:
            if begin == 0 and identity_source == "cache" and not refreshed_identity:
                refreshed_identity = True
                clear_account_identity(query)
                selected_account = discover_official_account_identity(
                    query,
                    session,
                    freq_control_wait_seconds=freq_control_wait_seconds,
                    freq_control_retry_interval_seconds=freq_control_retry_interval_seconds,
                    status_callback=status_callback,
                    use_cache=False,
                )
                if selected_account is None:
                    break
                continue
            break
        for item in article_items:
            url = normalize_article_url(item.get("link", ""))
            if not url or url in seen:
                continue
            if known_url_set and url in known_url_set:
                encountered_known_url = url
                break
            seen.add(url)
            results.append(
                {
                    "title": safe_text(item.get("title")),
                    "url": url,
                    "source": selected_name,
                    "date": _format_timestamp(item.get("update_time")),
                    "snippet": safe_text(item.get("digest")),
                    "match_type": "authenticated",
                }
            )
            if limit is not None and len(results) >= max(int(limit), 0):
                limit_reached = True
                break
        if encountered_known_url:
            break
        if limit_reached:
            break
        begin += len(article_items)
        if len(article_items) < 5:
            break
        time.sleep(1.2)

    warning = ""
    if not results:
        warning = "公众号已命中，但没有返回历史文章。"
    elif match_account_name(query, selected_name or selected_alias) == "fuzzy":
        warning = f"当前命中的是近似公众号：{selected_name}"

    return {
        "query": query,
        "count": len(results),
        "selected_account": selected_account,
        "results": results,
        "warning": warning,
        "known_hit_url": encountered_known_url,
        "stop_reason": (
            "known_url_hit" if encountered_known_url
            else "limit_reached" if limit_reached
            else "exhausted"
        ),
        "discovery_source": "authenticated",
        "identity_source": safe_text(selected_account.get("identity_source"), "searchbiz"),
    }


def discover_articles_by_account(
    account_name: str,
    session: dict[str, str],
    limit: int | None = None,
    known_urls: set[str] | None = None,
    freq_control_wait_seconds: int = 0,
    freq_control_retry_interval_seconds: int = 15,
    status_callback: Any = None,
) -> dict[str, Any]:
    query = safe_text(account_name)
    if not query:
        raise ValueError("公众号名称不能为空。")
    return discover_articles_by_account_authenticated(
        query,
        session=session,
        limit=limit,
        known_urls=known_urls,
        freq_control_wait_seconds=freq_control_wait_seconds,
        freq_control_retry_interval_seconds=freq_control_retry_interval_seconds,
        status_callback=status_callback,
    )


# ─── curl_cffi 抗检测抓取（替代 requests，绕过 TLS 指纹检测） ─

def normalize_fetch_url(url: str) -> str:
    """将文章 URL 转为可抓取的格式：http→https，去除#rd锚点"""
    url = normalize_article_url(url)
    if '#rd' in url:
        url = url.rsplit('#rd', 1)[0]
    if '#wechat_redirect' in url:
        url = url.rsplit('#wechat_redirect', 1)[0]
    return url


def fetch_article_html_via_curl_cffi(
    url: str,
    cookie: str = "",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    proxy: str | None = None,
    impersonate: str = "chrome131",
) -> str:
    """用 curl_cffi 模拟 Chrome TLS 指纹获取文章正文
    
    url 自动从 http→https 转换，去除锚点。

    原理：
    微信 CDN 通过 TLS 握手指纹（JA3）检测非浏览器请求。
    requests 库使用 Python/urllib 的 TLS 实现，指纹特征明显。
    curl_cffi 使用 curl 引擎 + Chrome 131 的 TLS 参数，指纹与真实浏览器一致。
    配合微信后台 cookie 可完全绕过 CDN 风控。

    重试策略：
    验证结论：限速是 URL 级别，换 IP 无效，等待也无法在短时间内恢复。
    所以只重试 1 次（等 10 秒），应对偶发网络波动。
    仍被限速则跳过，由上层决定是否报告。
    """
    url = normalize_fetch_url(url)
    import time
    cookie = str(cookie).strip()

    for attempt in range(2):
        session = CurlSession()
        try:
            headers = {
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Referer": "https://mp.weixin.qq.com/" if attempt == 0 else "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-site",
                "Sec-Fetch-User": "?1",
                "Upgrade-Insecure-Requests": "1",
            }
            if cookie:
                headers["Cookie"] = cookie

            resp = session.get(
                url,
                impersonate=impersonate,
                headers=headers,
                timeout=timeout_seconds,
                allow_redirects=True,
            )
            resp.raise_for_status()
            html = resp.text

            # 检测是否被 CAPTCHA 拦截
            if _is_verify_page(html):
                if attempt == 0:
                    # 等 10 秒重试 1 次，不过就跳过
                    session.close()
                    session = None
                    time.sleep(10)
                    continue
                raise RuntimeError(
                    "文章被微信 CDN 风控拦截（CAPTCHA），重试后仍未通过。"
                    "原因：该 URL 被 CDN 限速，不会自动恢复。"
                    "解决：在浏览器中手动打开一次完成验证，或跳过该文章"
                )

            # 检测正文内容
            has_content = '#js_content' in html or 'rich_media_content' in html
            if not has_content:
                raise RuntimeError("页面返回成功但未找到文章正文")

            return html
        except RuntimeError:
            if attempt == 0:
                if session:
                    session.close()
                    session = None
                time.sleep(10)
                continue
            raise
        except Exception as exc:
            raise RuntimeError(f"curl_cffi 抓取失败：{exc}") from exc
        finally:
            if session:
                session.close()

    raise RuntimeError("重试耗尽，无法获取文章正文")


def _curl_cffi_available() -> bool:
    """检查 curl_cffi 是否可用且支持 impersonate"""
    try:
        import curl_cffi
        return hasattr(curl_cffi, '__version__')
    except ImportError:
        return False


# ─── 风控对抗：文章抓取增强 ───────────────────────────────────
# User-Agent 池（轮换使用减少特征指纹）
FETCH_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Mobile Safari/537.36",
]

# P2-11: requests Session 池（按 cookie 签名共享连接）, LRU 限最大 100 条, 防止内存泄漏
_fetch_sessions: "OrderedDict[str, requests.Session]" = OrderedDict()
_FETCH_SESSION_MAX = 100
_fetch_ua_index = 0


def _get_fetch_session(cookie: str) -> tuple["requests.Session", str]:
    """获取文章抓取 Session（带轮换 UA + 完整浏览器 headers）"""
    global _fetch_ua_index
    _fetch_ua_index = (_fetch_ua_index + 1) % len(FETCH_USER_AGENTS)
    ua = FETCH_USER_AGENTS[_fetch_ua_index]

    session_key = hashlib.md5(cookie.encode()).hexdigest()[:8] if cookie else "no_cookie"
    if session_key not in _fetch_sessions:
        s = requests.Session()
        s.headers.update({
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Referer": "https://mp.weixin.qq.com/",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-site",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
            "DNT": "1",
        })
        if cookie:
            s.headers["Cookie"] = cookie
        _fetch_sessions[session_key] = s
        # P2-11: LRU 淘汰 — 超过 maxsize 关闭最旧的 session
        if len(_fetch_sessions) > _FETCH_SESSION_MAX:
            old_key, old_session = _fetch_sessions.popitem(last=False)
            try: old_session.close()
            except Exception: pass
    else:
        s = _fetch_sessions[session_key]
        s.headers.update({"User-Agent": ua, "Cookie": cookie} if cookie else {"User-Agent": ua})
        # 移到末尾 (LRU 标记)
        _fetch_sessions.move_to_end(session_key)
    return s, ua


def fetch_article_html(
    url: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    cookie: str = "",
    proxy: str | None = None,
) -> str:
    """增强版文章抓取：requests.Session + 轮换 UA + 完整浏览器 headers + 重试 + 代理支持

    Args:
        url: 文章 URL
        timeout_seconds: 超时秒数
        cookie: 微信 Cookie
        proxy: HTTP 代理地址（如 http://127.0.0.1:7890），绕过 IP 封禁
    """
    session, ua = _get_fetch_session(cookie)
    max_retries = 3
    last_error = ""

    for attempt in range(max_retries):
        try:
            if attempt == 0:
                session.headers["Referer"] = "https://mp.weixin.qq.com/"
            elif attempt == 1:
                session.headers["Referer"] = "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN"
            elif attempt == 2:
                session.headers.pop("Referer", None)

            proxies = {"http": proxy, "https": proxy} if proxy else None
            response = session.get(url, timeout=timeout_seconds, proxies=proxies)
            response.raise_for_status()
            response.encoding = response.encoding or response.apparent_encoding or "utf-8"
            return response.text
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else "unknown"
            last_error = f"文章抓取失败：HTTP {status_code}"
            if attempt + 1 < max_retries:
                time.sleep(2 + attempt * 3)
                continue
        except requests.RequestException as exc:
            last_error = f"文章抓取失败：{exc}"
            if attempt + 1 < max_retries:
                time.sleep(2 + attempt * 3)
                continue

    raise RuntimeError(last_error)


def _apply_playwright_stealth(page) -> None:
    """Playwright 反检测：隐藏自动化痕迹"""
    page.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        window.chrome = { runtime: {}, loadTimes: function() {}, csi: function() {} };
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
        Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
    """)


def fetch_article_html_via_browser(
    url: str, cookie: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    headless: bool = True,
    stealth: bool = True,
) -> str:
    """增强版浏览器文章抓取：反检测 + 可配置无头模式"""
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError as exc:
        raise RuntimeError("缺少依赖 playwright，请先安装并执行 playwright install。") from exc

    cookies = parse_cookie_string(cookie)
    if not cookies:
        raise RuntimeError("当前登录态缺少可用 cookie，无法通过浏览器上下文抓取正文。")

    with sync_playwright() as playwright:
        launch_kwargs = {"headless": headless}
        if stealth:
            launch_kwargs["args"] = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-web-security",
                "--disable-features=IsolateOrigins,site-per-process",
            ]

        try:
            browser = playwright.chromium.launch(**launch_kwargs)
        except Exception:
            browser = playwright.chromium.launch(headless=True)

        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
            locale="zh-CN",
        )
        try:
            context.add_cookies(cookies)
            page = context.new_page()
            if stealth:
                _apply_playwright_stealth(page)
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_seconds * 1000)
            page.wait_for_timeout(3000)
            return page.content()
        finally:
            browser.close()


def _is_verify_page(html: str) -> bool:
    """检测文章页是否返回了验证/风控页面"""
    markers = (
        "环境异常", "完成验证后即可继续访问", "去验证",
        "secitptpage", "verify7ddfd1.css", "verify.html",
        "register_code", "cap_appid", "cap_sid", "poc_token",
        "target_url",
    )
    return any(m in html for m in markers)


def fetch_article_with_proxy_check(
    url: str,
    cookie: str = "",
    timeout: int = 20,
    proxy: str | None = None,
) -> str:
    """智能文章抓取：自动检测 CAPTCHA，支持代理降级

    策略：
    1. 先尝试直连（带 cookie + 完整 headers）
    2. 如果被 CAPTCHA 拦截且配置了代理，通过代理重试
    3. 如果都没代理，返回 HTML 供上层判断
    """
    try:
        html = fetch_article_html(url, cookie=cookie, timeout_seconds=timeout)
        if not _is_verify_page(html):
            return html
    except RuntimeError:
        if not proxy:
            raise
        html = ""

    # 被 CAPTCHA 拦截，尝试代理
    if proxy:
        try:
            html = fetch_article_html(url, cookie=cookie, timeout_seconds=timeout, proxy=proxy)
            if not _is_verify_page(html):
                return html
        except RuntimeError:
            pass

    raise RuntimeError(
        "文章页被微信风控拦截（IP 级别 CAPTCHA）。"
        "解决策略：① 配置 HTTP 代理绕过 IP 封禁 "
        "② 等待几分钟后重试（IP 封禁通常临时）"
        "③ 手动在浏览器打开文章完成验证"
    )


def collect_single_article(
    url: str,
    session: dict[str, str] | None = None,
    force_browser: bool = False,
) -> dict[str, Any]:
    """采集单篇文章

    策略：优先 curl_cffi（快），新版 Vue 页面无 #js_content 时自动降级到 Playwright
    """
    try:
        cookie = safe_text((session or {}).get("cookie"))

        if force_browser:
            html = fetch_article_html_via_browser(url, cookie=cookie, stealth=True)
        else:
            try:
                html = fetch_article_html_via_curl_cffi(url, cookie=cookie)
                # 检测是否为 Vue 渲染的新版页面
                if "#js_content" not in html and "rich_media_content" not in html:
                    # 新版页面 — 需要浏览器渲染
                    html = fetch_article_html_via_browser(url, cookie=cookie, headless=True, stealth=True)
            except Exception:
                html = fetch_article_html_via_browser(url, cookie=cookie, headless=True, stealth=True)

        article = trim_article_content(parse_wechat_article_html(html, url))
        if article_has_content(article) and not article_has_unwanted_markers(article):
            return {"url": url, "ok": True, "article": article, "error": ""}

        if "该内容暂时无法查看" in html or "内容已被删除" in html:
            raise RuntimeError("文章不可访问：该内容暂时无法查看或已被删除。")
        if _is_verify_page(html):
            raise RuntimeError(
                "文章被微信风控拦截（CAPTCHA 验证页）。解决策略："
                "① 等待 60 秒后重试 ② 使用 force_browser=true 参数 "
                "③ 重新扫码登录获取新 session ④ 在浏览器手动打开文章完成验证"
            )
        raise RuntimeError("页面返回成功，但正文为空或缺少正文内容。")
    except Exception as exc:
        return {"url": url, "ok": False, "article": None, "error": str(exc),
                "failure_category": classify_failure(str(exc))}


def collect_articles_by_account(
    account_name: str,
    session: dict[str, str],
    limit: int | None = None,
    known_urls: set[str] | None = None,
    freq_control_wait_seconds: int = 0,
    freq_control_retry_interval_seconds: int = 15,
    status_callback: Any = None,
) -> dict[str, Any]:
    discovered = discover_articles_by_account(
        account_name,
        session,
        limit=limit,
        known_urls=known_urls,
        freq_control_wait_seconds=freq_control_wait_seconds,
        freq_control_retry_interval_seconds=freq_control_retry_interval_seconds,
        status_callback=status_callback,
    )
    urls: list[str] = []
    for item in discovered["results"]:
        url = safe_text(item.get("url"))
        if not url:
            continue
        urls.append(url)
        if limit is not None and len(urls) >= limit:
            break
    results = [collect_single_article(url, session=session) for url in urls]
    return {
        "query": safe_text(discovered.get("query"), account_name),
        "count": len(results),
        "success_count": sum(1 for item in results if item.get("ok")),
        "results": results,
        "warning": safe_text(discovered.get("warning")),
        "known_hit_url": safe_text(discovered.get("known_hit_url")),
        "stop_reason": safe_text(discovered.get("stop_reason"), "exhausted"),
        "discovery_source": safe_text(discovered.get("discovery_source"), "authenticated"),
        "selected_account": discovered.get("selected_account"),
        "discovered_count": int(discovered.get("count", 0) or 0),
    }


def render_article_markdown(article: dict[str, Any]) -> str:
    lines = [
        f"# {safe_text(article.get('title'), '未命名文章')}",
        "",
        f"- 公众号：{safe_text(article.get('account_name'), '未知公众号')}",
        f"- 作者：{safe_text(article.get('author'), '未知作者')}",
        f"- 发布时间：{safe_text(article.get('publish_time'), '未知时间')}",
        f"- 原文链接：{safe_text(article.get('url'))}",
    ]
    summary = safe_text(article.get("summary"))
    if summary:
        lines.extend(["", "## 摘要", "", summary])
    content_blocks = normalize_content_blocks(article.get("content_blocks"))
    if content_blocks:
        body_lines: list[str] = []
        for block in content_blocks:
            if block.get("type") == "paragraph":
                body_lines.append(safe_text(block.get("text")))
            elif block.get("type") == "image":
                body_lines.append(f"![文内图片]({safe_text(block.get('url'))})")
            if body_lines and body_lines[-1] != "":
                body_lines.append("")
        while body_lines and body_lines[-1] == "":
            body_lines.pop()
        lines.extend(["", "## 正文", ""] + (body_lines or ["正文为空"]))
    else:
        lines.extend(["", "## 正文", "", safe_text(article.get("content_text"), "正文为空")])
    return "\n".join(lines).rstrip() + "\n"


def render_reader_html(index_payload: dict[str, Any], article_map: dict[str, dict[str, Any]]) -> str:
    payload_json = json.dumps(index_payload, ensure_ascii=False).replace("</", "<\\/")
    article_json = json.dumps(article_map, ensure_ascii=False).replace("</", "<\\/")
    title = escape(safe_text(index_payload.get("account_name"), "微信公众号历史文章"))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{title}</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #edf1f7;
      --panel: rgba(255, 255, 255, 0.78);
      --panel-strong: rgba(255, 255, 255, 0.92);
      --border: rgba(15, 23, 42, 0.08);
      --text: #1f2937;
      --muted: #667085;
      --subtle: #94a3b8;
      --accent: #5b82b8;
      --accent-soft: rgba(91, 130, 184, 0.12);
      --shadow: 0 22px 54px rgba(15, 23, 42, 0.10);
      --shadow-soft: 0 14px 36px rgba(15, 23, 42, 0.08);
      --radius-lg: 30px;
      --radius-md: 20px;
      --radius-sm: 16px;
    }}
    * {{ box-sizing: border-box; }}
    html, body {{ margin: 0; min-height: 100%; }}
    body {{
      font-family: "SF Pro Display", "SF Pro Text", -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
      background:
        radial-gradient(circle at top left, rgba(10,132,255,.12), transparent 28%),
        radial-gradient(circle at top right, rgba(52,199,89,.10), transparent 24%),
        linear-gradient(180deg, #f6f8fb 0%, var(--bg) 48%, #eef2f7 100%);
      color: var(--text);
      -webkit-font-smoothing: antialiased;
      text-rendering: optimizeLegibility;
    }}
    .app {{
      display: grid;
      grid-template-columns: 360px minmax(0, 1fr);
      min-height: 100vh;
      gap: 0;
      padding: 0;
    }}
    .sidebar {{
      position: sticky;
      top: 0;
      align-self: start;
      height: 100vh;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      background: rgba(13, 23, 39, 0.78);
      color: #f8fafc;
      border-right: 1px solid rgba(255,255,255,0.08);
      border-radius: 0;
      backdrop-filter: blur(26px) saturate(160%);
    }}
    .sidebar-head {{
      padding: 30px 28px 20px;
      border-bottom: 1px solid rgba(255,255,255,0.08);
    }}
    .sidebar-title {{
      margin: 0;
      font-size: 24px;
      line-height: 1.12;
      letter-spacing: -0.04em;
      font-weight: 760;
    }}
    .sidebar-meta {{
      margin-top: 12px;
      color: rgba(226,232,240,.78);
      font-size: 13px;
      line-height: 1.75;
      letter-spacing: 0.01em;
    }}
    .sidebar-list {{
      flex: 1;
      overflow: auto;
      padding: 18px 18px 24px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }}
    .sidebar-list::-webkit-scrollbar,
    .article-wrap::-webkit-scrollbar {{ width: 10px; }}
    .sidebar-list::-webkit-scrollbar-thumb,
    .article-wrap::-webkit-scrollbar-thumb {{
      background: rgba(148,163,184,.35);
      border-radius: 999px;
      border: 2px solid transparent;
      background-clip: padding-box;
    }}
    .sidebar-item {{
      all: unset;
      display: block;
      cursor: pointer;
      padding: 18px 18px 17px;
      border-radius: 22px;
      background: rgba(255,255,255,0.06);
      border: 1px solid rgba(255,255,255,0.05);
      transition: transform .16s ease, background .16s ease, border-color .16s ease, box-shadow .16s ease;
    }}
    .sidebar-item:hover {{
      transform: translateY(-1px);
      background: rgba(120, 147, 178, 0.16);
      border-color: rgba(162, 192, 224, 0.18);
      box-shadow: inset 0 1px 0 rgba(255,255,255,0.04);
    }}
    .sidebar-item.active {{
      background: linear-gradient(180deg, rgba(56, 124, 212, 0.92), rgba(41, 98, 181, 0.94));
      border-color: rgba(177, 211, 247, 0.26);
      box-shadow: 0 14px 28px rgba(32, 84, 156, 0.22);
    }}
    .item-title {{
      font-size: 15px;
      line-height: 1.62;
      font-weight: 650;
      letter-spacing: -0.012em;
      display: -webkit-box;
      -webkit-line-clamp: 4;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }}
    .item-meta {{
      margin-top: 10px;
      color: rgba(226,232,240,.72);
      font-size: 12px;
      line-height: 1.5;
    }}
    .content {{
      min-width: 0;
      padding: 34px 42px 36px 34px;
    }}
    .content-toolbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      margin: 0 -42px 20px -34px;
      padding: 14px 34px 14px 34px;
      background: rgba(255,255,255,.94);
      backdrop-filter: blur(18px) saturate(160%);
      border-bottom: 1px solid rgba(148,163,184,.18);
      box-shadow: 0 8px 24px rgba(15,23,42,.08);
      opacity: 0;
      transform: translateY(-100%);
      pointer-events: none;
      transition: opacity .18s ease, transform .18s ease;
    }}
    .content-toolbar.visible {{
      opacity: 1;
      transform: translateY(0);
      pointer-events: auto;
    }}
    .content-toolbar-title {{
      min-width: 0;
      font-size: 15px;
      line-height: 1.45;
      letter-spacing: -0.012em;
      font-weight: 650;
      color: #0f172a;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .content-toolbar-copy {{
      flex: 0 0 auto;
      border-radius: 12px;
      box-shadow: 0 8px 20px rgba(103, 128, 156, 0.14);
    }}
    .content-toolbar-copy:hover {{
      box-shadow: 0 10px 24px rgba(103, 128, 156, 0.18);
    }}
    .copy-btn {{
      border: 1px solid rgba(137, 156, 181, 0.20);
      background: linear-gradient(180deg, rgba(248, 250, 253, 0.98) 0%, rgba(235, 241, 248, 0.96) 100%);
      color: #4a617d;
      padding: 11px 18px;
      border-radius: 14px;
      font-size: 14px;
      font-weight: 620;
      letter-spacing: 0.004em;
      cursor: pointer;
      box-shadow: inset 0 1px 0 rgba(255,255,255,.84), 0 8px 20px rgba(128, 144, 166, 0.12);
      transition: transform .16s ease, box-shadow .16s ease, background .16s ease, border-color .16s ease;
    }}
    .copy-btn:hover {{
      transform: translateY(-1px);
      background: linear-gradient(180deg, rgba(241, 246, 252, 0.99) 0%, rgba(226, 234, 243, 0.98) 100%);
      color: #415976;
      border-color: rgba(128, 149, 174, 0.28);
      box-shadow: inset 0 1px 0 rgba(255,255,255,.90), 0 10px 24px rgba(128, 144, 166, 0.16);
    }}
    .copy-btn:active {{
      transform: translateY(0);
      background: linear-gradient(180deg, rgba(230, 237, 246, 0.99) 0%, rgba(218, 228, 240, 0.97) 100%);
      color: #3d5673;
    }}
    .article-top {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 24px;
    }}
    .article-top-main {{
      min-width: 0;
      flex: 1;
    }}
    .article-copy {{
      flex: 0 0 auto;
      position: sticky;
      top: 0;
    }}
    .article-wrap {{
      overflow: auto;
      padding: 0 8px 32px 8px;
    }}
    .article-card {{
      max-width: 960px;
      margin: 0 auto;
      padding: 52px 58px 64px;
      border-radius: var(--radius-lg);
      background: var(--panel-strong);
      backdrop-filter: blur(20px) saturate(160%);
      border: 1px solid rgba(255,255,255,0.62);
      box-shadow: var(--shadow);
    }}
    .article-title {{
      margin: 0;
      font-size: clamp(36px, 4.1vw, 52px);
      line-height: 1.16;
      letter-spacing: -0.042em;
      font-weight: 760;
      color: #111827;
    }}
    .article-meta {{
      margin-top: 30px;
      display: flex;
      flex-wrap: wrap;
      gap: 10px 12px;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.5;
    }}
    .chip {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 12px;
      border-radius: 999px;
      background: rgba(148,163,184,.10);
      border: 1px solid rgba(148,163,184,.14);
    }}
    .article-link {{
      display: inline-block;
      margin-top: 18px;
      color: var(--accent);
      text-decoration: none;
      font-size: 14px;
      font-weight: 560;
      word-break: break-all;
    }}
    .section {{
      margin-top: 42px;
    }}
    .section-title {{
      margin: 0 0 18px;
      font-size: 22px;
      line-height: 1.3;
      letter-spacing: -0.024em;
      font-weight: 720;
      color: #111827;
    }}
    .summary {{
      color: #344054;
      font-size: 17px;
      line-height: 2.02;
      letter-spacing: 0.006em;
      background: linear-gradient(180deg, rgba(10,132,255,.05), rgba(255,255,255,.72));
      border: 1px solid rgba(10,132,255,.07);
      border-radius: 22px;
      padding: 22px 24px;
    }}
    .body {{
      color: #223044;
      font-size: 19px;
      line-height: 2.08;
      letter-spacing: 0.008em;
    }}
    .body p,
    .body-block {{
      margin: 0 0 1.36em;
      text-wrap: pretty;
    }}
    .body p:last-child,
    .body-block:last-child {{ margin-bottom: 0; }}
    .body-image-wrap {{
      margin: 1.9em 0 2.1em;
    }}
    .image-grid {{
      display: flex;
      flex-direction: column;
      gap: 22px;
    }}
    .image-card {{
      margin: 0 auto;
      width: min(100%, 760px);
      overflow: hidden;
      border-radius: 26px;
      background: linear-gradient(180deg, rgba(255,255,255,.96), rgba(241,245,249,.98));
      border: 1px solid rgba(148,163,184,.14);
      box-shadow: var(--shadow-soft);
    }}
    .image-card.image-inline {{
      width: min(100%, 780px);
      margin: 0;
    }}
    .image-card img {{
      display: block;
      width: 100%;
      height: auto;
      background: #f8fafc;
    }}
    .empty {{
      margin: 120px auto;
      max-width: 720px;
      text-align: center;
      color: var(--muted);
      font-size: 18px;
      line-height: 1.8;
      padding: 48px;
      border-radius: 28px;
      background: var(--panel);
      border: 1px solid var(--border);
      box-shadow: var(--shadow);
    }}
    .toast {{
      position: fixed;
      right: 28px;
      bottom: 28px;
      padding: 12px 16px;
      border-radius: 14px;
      background: rgba(17,24,39,.92);
      color: #f8fafc;
      font-size: 14px;
      line-height: 1.4;
      box-shadow: 0 14px 30px rgba(15,23,42,.2);
      opacity: 0;
      transform: translateY(10px);
      pointer-events: none;
      transition: opacity .18s ease, transform .18s ease;
    }}
    .toast.show {{
      opacity: 1;
      transform: translateY(0);
    }}
    @media (max-width: 1120px) {{
      .app {{ grid-template-columns: 320px minmax(0, 1fr); }}
      .content {{ padding: 22px 24px 24px 20px; }}
      .content-toolbar {{
        top: 0;
        margin: 0 -24px 18px -20px;
        padding: 13px 20px;
      }}
      .article-card {{ padding: 40px 34px 46px; }}
    }}
    @media (max-width: 920px) {{
      .app {{ grid-template-columns: 1fr; }}
      .sidebar {{
        position: relative;
        top: 0;
        height: auto;
        max-height: 42vh;
        border-right: 0;
      }}
      .content {{ padding: 18px; }}
      .content-toolbar {{
        top: 0;
        margin: 0 -18px 16px;
        padding: 12px 18px;
      }}
      .content-toolbar-title {{ font-size: 14px; }}
      .article-card {{ padding: 24px 20px 30px; border-radius: 24px; }}
      .article-title {{ font-size: 30px; }}
      .section-title {{ font-size: 20px; }}
      .summary {{ padding: 18px 18px; font-size: 16px; line-height: 1.92; }}
      .body {{ font-size: 17px; line-height: 1.96; letter-spacing: 0.004em; }}
      .article-top {{
        flex-direction: column;
        align-items: stretch;
      }}
      .article-copy {{
        align-self: flex-end;
      }}
    }}
  </style>
</head>
<body>
  <div class="app">
    <aside class="sidebar">
      <div class="sidebar-head">
        <h1 class="sidebar-title">{title}</h1>
        <div class="sidebar-meta">共 {len(article_map)} 篇，已优化为更适合阅读的本地页面</div>
      </div>
      <div id="list" class="sidebar-list"></div>
    </aside>
    <section class="content">
      <div id="content-toolbar" class="content-toolbar" aria-hidden="true">
        <div id="content-toolbar-title" class="content-toolbar-title">{title}</div>
        <button id="content-toolbar-copy" class="copy-btn content-toolbar-copy" type="button">复制全文</button>
      </div>
      <div class="article-wrap">
        <article id="article"></article>
      </div>
    </section>
  </div>
  <div id="toast" class="toast"></div>
  <script id="payload" type="application/json">{payload_json}</script>
  <script id="articles" type="application/json">{article_json}</script>
  <script>
    const payload = JSON.parse(document.getElementById('payload').textContent);
    const articleMap = JSON.parse(document.getElementById('articles').textContent);
    const listEl = document.getElementById('list');
    const articleEl = document.getElementById('article');
    const toastEl = document.getElementById('toast');
    const toolbarEl = document.getElementById('content-toolbar');
    const toolbarTitleEl = document.getElementById('content-toolbar-title');
    const toolbarCopyEl = document.getElementById('content-toolbar-copy');
    let activePath = '';

    function escapeHtml(text) {{
      return String(text || '').replace(/[&<>"]/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[ch]));
    }}

    function showToast(message) {{
      toastEl.textContent = message;
      toastEl.classList.add('show');
      window.clearTimeout(showToast._timer);
      showToast._timer = window.setTimeout(() => toastEl.classList.remove('show'), 1800);
    }}

    function buildParagraphs(text) {{
      return String(text || '')
        .split(/\\n{{2,}}/)
        .map(line => line.trim())
        .filter(Boolean)
        .map(line => '<p>' + escapeHtml(line).replace(/\\n/g, '<br>') + '</p>')
        .join('');
    }}

    function buildContentBlocks(blocks) {{
      if (!Array.isArray(blocks) || !blocks.length) {{
        return '';
      }}
      return blocks
        .map((block, index) => {{
          if (!block || typeof block !== 'object') {{
            return '';
          }}
          if (block.type === 'paragraph') {{
            const text = String(block.text || '').trim();
            if (!text) {{
              return '';
            }}
            return '<p class="body-block">' + escapeHtml(text).replace(/\\n/g, '<br>') + '</p>';
          }}
          if (block.type === 'image') {{
            const url = String(block.url || '').trim();
            if (!url) {{
              return '';
            }}
            return `<figure class="body-image-wrap"><div class="image-card image-inline"><img src="${{escapeHtml(url)}}" alt="文内图片 ${{index + 1}}" loading="lazy"></div></figure>`;
          }}
          return '';
        }})
        .filter(Boolean)
        .join('');
    }}

    function renderArticle(article) {{
      if (!article) {{
        articleEl.innerHTML = '<div class="empty">没有找到文章内容。</div>';
        toolbarTitleEl.textContent = payload.account_name || '微信公众号历史文章';
        updateToolbarVisibility();
        return;
      }}
      toolbarTitleEl.textContent = article.title || '未命名文章';
      const images = Array.isArray(article.image_urls) ? article.image_urls : [];
      const contentBlocks = Array.isArray(article.content_blocks) ? article.content_blocks : [];
      const summary = String(article.summary || '').trim();
      const contentText = String(article.content_text || '').trim();
      const blockHtml = buildContentBlocks(contentBlocks);
      const imageHtml = !blockHtml && images.length
        ? `<section class="section"><h2 class="section-title">文内图片</h2><div class="image-grid">${{images.map((url, index) => `<figure class="image-card"><img src="${{escapeHtml(url)}}" alt="图片 ${{index + 1}}" loading="lazy"></figure>`).join('')}}</div></section>`
        : '';
      articleEl.innerHTML = `
        <div class="article-card">
          <div class="article-top">
            <div class="article-top-main">
              <h1 class="article-title">${{escapeHtml(article.title || '未命名文章')}}</h1>
            </div>
            <button class="copy-btn article-copy" type="button" data-copy-inline>复制全文</button>
          </div>
          <div class="article-meta">
            <span class="chip">公众号：${{escapeHtml(article.account_name || '未知公众号')}}</span>
            <span class="chip">作者：${{escapeHtml(article.author || '未知作者')}}</span>
            <span class="chip">发布时间：${{escapeHtml(article.publish_time || '未知时间')}}</span>
          </div>
          <a class="article-link" href="${{escapeHtml(article.url || '#')}}" target="_blank" rel="noreferrer">查看原文</a>
          ${{summary ? `<section class="section"><h2 class="section-title">摘要</h2><div class="summary">${{escapeHtml(summary)}}</div></section>` : ''}}
          <section class="section">
            <h2 class="section-title">正文</h2>
            <div class="body">${{blockHtml || buildParagraphs(contentText)}}</div>
          </section>
          ${{imageHtml}}
        </div>
      `;
      const inlineCopyBtn = articleEl.querySelector('[data-copy-inline]');
      if (inlineCopyBtn) {{
        inlineCopyBtn.addEventListener('click', copyCurrentArticle);
      }}
      updateToolbarVisibility();
    }}

    async function copyCurrentArticle() {{
      if (!activePath || !articleMap[activePath]) {{
        showToast('当前没有可复制的文章');
        return;
      }}
      const article = articleMap[activePath];
      const text = [
        article.title || '',
        '',
        article.summary ? `摘要\\n${{article.summary}}` : '',
        article.content_text || '',
      ].filter(Boolean).join('\\n\\n');
      try {{
        await navigator.clipboard.writeText(text);
        showToast('已复制全文（不含图片）');
      }} catch (error) {{
        showToast('复制失败，请检查浏览器权限');
      }}
    }}

    function openArticle(path) {{
      activePath = path;
      document.querySelectorAll('.sidebar-item[data-path]').forEach(button => {{
        button.classList.toggle('active', button.dataset.path === path);
      }});
      renderArticle(articleMap[path]);
      window.scrollTo({{ top: 0, behavior: 'auto' }});
    }}

    function updateToolbarVisibility() {{
      if (!toolbarEl) {{
        return;
      }}
      const shouldShow = window.scrollY > 160;
      toolbarEl.classList.toggle('visible', shouldShow);
      toolbarEl.setAttribute('aria-hidden', shouldShow ? 'false' : 'true');
    }}

    (payload.articles || []).forEach((item, index) => {{
      const article = articleMap[item.path] || {{}};
      const button = document.createElement('button');
      button.className = 'sidebar-item';
      button.dataset.path = item.path;
      button.innerHTML = `
        <div class="item-title">${{escapeHtml(`${{index + 1}}. ${{item.title || '未命名文章'}}`)}}</div>
        <div class="item-meta">${{escapeHtml(item.publish_time || article.publish_time || '')}}</div>
      `;
      button.onclick = () => openArticle(item.path);
      listEl.appendChild(button);
    }});

    if ((payload.articles || [])[0]) {{
      openArticle(payload.articles[0].path);
    }} else {{
      renderArticle(null);
    }}

    window.addEventListener('scroll', updateToolbarVisibility, {{ passive: true }});
    if (toolbarCopyEl) {{
      toolbarCopyEl.addEventListener('click', copyCurrentArticle);
    }}
  </script>
</body>
</html>"""
