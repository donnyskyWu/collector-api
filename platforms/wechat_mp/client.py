"""
微信公众号后台 API 封装（v3 - 风控终极增强版）

风控策略（融合各项目最佳实践）：
1. 严格限速: 每分钟最多 6 次请求（每 10 秒 1 次）
2. 随机抖动: 每次请求延时 8-15 秒（模仿人类操作节奏）
3. 频控检测: 检测到 freq control 后等待 60 秒重试
4. 指数退避: 连续失败时延时倍增（30s → 60s → 120s）
5. 冷却账本: 频控后标记冷却，冷却期内自动跳过
"""

from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path
from typing import Any

from .scraper import (  # type: ignore[attr-defined]
    get_cached_account_identity,
    normalize_text,
    read_session,
    remember_account_identity,
    safe_text,
    wechat_public_request,
)


# ─── RateLimiter v2：增强版请求限速器 ─────────────────────────
# 借鉴 wangliguo: 每页请求间隔 random.randint(3, 6)
# 增强: 每分钟上限 + 频控后 60s 等待 + 指数退避
import threading
class RateLimiter:
    """请求限速器，控制对微信后台的请求频率（线程安全）"""

    def __init__(self, max_per_minute: int = 6):
        self.max_per_minute = max_per_minute
        self._lock = threading.Lock()
        self._request_times: list[float] = []  # 最近 1 分钟的请求时间戳
        self._cooldown_accounts: dict[str, float] = {}  # 频控中的公众号

    def wait(self, account_name: str = ""):
        """等待合适的时间再发起请求（线程安全）
        测试结论：curl_cffi 请求仅需 0.6s，不需要长时间等待
        后台 API 每分钟 6 次已足够，间隔 1-3s 即可
        """
        now = time.time()

        with self._lock:
            # 检查公众号是否在冷却中
            if account_name and account_name in self._cooldown_accounts:
                until = self._cooldown_accounts[account_name]
                if now < until:
                    wait = until - now + random.uniform(1, 2)
                    time.sleep(wait)
                    now = time.time()

            # 清理 1 分钟前的记录
            self._request_times = [t for t in self._request_times if now - t < 60]

            # 如果最近 1 分钟请求数超过上限，等待
            if len(self._request_times) >= self.max_per_minute:
                oldest = min(self._request_times)
                wait_until = oldest + 60 - now + random.uniform(1, 3)
                if wait_until > 0:
                    time.sleep(wait_until)
                    self._request_times = []

        # 简短延时 1-3 秒（防止瞬间多发触发后台限速）
        time.sleep(random.uniform(1, 3))
        with self._lock:
            self._request_times.append(time.time())

    def mark_cooldown(self, account_name: str, wait_seconds: int = 300):
        """标记某个公众号进入冷却状态（线程安全）"""
        with self._lock:
            self._cooldown_accounts[account_name] = time.time() + wait_seconds

    def is_on_cooldown(self, account_name: str) -> bool:
        """检查公众号是否在冷却中（线程安全）"""
        with self._lock:
            if account_name not in self._cooldown_accounts:
                return False
            if time.time() < self._cooldown_accounts[account_name]:
                return True
            del self._cooldown_accounts[account_name]
            return False

    def wait_on_error(self, attempt: int):
        """频控/错误时等待（指数退避）"""
        delay = min(30 * (2 ** attempt) + random.uniform(0, 10), 300)
        time.sleep(delay)


# 全局限速器
_rate_limiter = RateLimiter()


# ─── 核心函数 ──────────────────────────────────────────────────
def get_session_or_raise() -> dict[str, str]:
    session = read_session()
    if not session or not session.get("token") or not session.get("cookie"):
        raise RuntimeError("未登录，请先调用 POST /api/login 完成扫码登录")
    return {"token": session["token"], "cookie": session["cookie"]}


def _safe_request(
    path: str,
    params: dict[str, Any],
    cookie: str,
    account_name: str = "",
    retries: int = 3,
) -> dict[str, Any]:
    """安全的请求包装：限速 + 冷却检测 + 频控重试

    借鉴 wangliguo: 频控后等待 60s 重试
    借鉴 wechat_mp_core: 冷却账本
    """
    # 冷却检测
    if account_name and _rate_limiter.is_on_cooldown(account_name):
        raise RuntimeError(f"公众号 [{account_name}] 正在冷却中，请稍后再试")

    for attempt in range(retries):
        _rate_limiter.wait(account_name)
        try:
            payload = wechat_public_request(
                path, params, cookie,
                timeout=15, retries=1, retry_on_freq_control=False,
            )
            return payload
        except RuntimeError as exc:
            err_msg = str(exc).lower()
            if "freq control" in err_msg:
                if account_name:
                    _rate_limiter.mark_cooldown(account_name, wait_seconds=300)
                raise RuntimeError("频控，请等待 5 分钟后重试") from exc
            raise  # 非频控错误直接抛出

    raise RuntimeError("重试耗尽")


def search_account(
    keyword: str,
    session: dict[str, str] | None = None,
    begin: int = 0,
    count: int = 5,
) -> dict[str, Any]:
    if session is None:
        session = get_session_or_raise()
    token = session["token"]
    cookie = session["cookie"]

    if begin == 0:
        cached = get_cached_account_identity(keyword)
        if cached and safe_text(cached.get("fakeid")):
            return {
                "total": 1,
                "list": [{
                    "fakeid": safe_text(cached.get("fakeid")),
                    "nickname": safe_text(cached.get("nickname"), keyword),
                    "alias": safe_text(cached.get("alias")),
                    "round_head_img": "",
                    "service_type": 0,
                }],
                "cache_hit": True,
            }

    payload = _safe_request(
        "/cgi-bin/searchbiz",
        {
            "action": "search_biz", "begin": str(begin), "count": str(count),
            "query": keyword, "token": token, "lang": "zh_CN",
            "f": "json", "ajax": "1",
        },
        cookie,
        account_name=keyword,
    )

    total = int(payload.get("total", 0) or 0)
    raw_list = payload.get("list", [])
    if not isinstance(raw_list, list):
        raw_list = []

    result_list = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        result_list.append({
            "fakeid": safe_text(item.get("fakeid")),
            "nickname": safe_text(item.get("nickname")),
            "alias": safe_text(item.get("alias")),
            "round_head_img": safe_text(item.get("round_head_img")),
            "service_type": int(item.get("service_type", 0) or 0),
        })

    query_key = normalize_text(keyword)
    for item in result_list:
        if query_key in {
            normalize_text(item.get("nickname", "")),
            normalize_text(item.get("alias", "")),
        }:
            remember_account_identity(
                keyword,
                {
                    **item,
                    "match_type": "exact",
                },
            )
            break

    return {"total": total, "list": result_list, "cache_hit": False}


def get_articles_list(
    fakeid: str,
    session: dict[str, str] | None = None,
    begin: int = 0,
    count: int = 20,
    keyword: str = "",
) -> dict[str, Any]:
    if session is None:
        session = get_session_or_raise()
    token = session["token"]
    cookie = session["cookie"]

    params: dict[str, Any] = {
        "action": "list_ex", "begin": str(begin),
        "count": str(min(count, 20)), "query": keyword,
        "token": token, "lang": "zh_CN", "f": "json",
        "ajax": "1", "type": "9", "fakeid": fakeid,
    }
    payload = _safe_request(
        "/cgi-bin/appmsg",
        params,
        cookie,
        account_name=f"fakeid:{fakeid}",
    )

    total = int(payload.get("app_msg_cnt", 0) or 0)
    raw_list = payload.get("app_msg_list", [])
    if not isinstance(raw_list, list):
        raw_list = []

    articles = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        articles.append({
            "title": safe_text(item.get("title")),
            "url": safe_text(item.get("link")).replace("http://mp.weixin.qq.com/", "https://mp.weixin.qq.com/"),
            "digest": safe_text(item.get("digest")),
            "create_time": time.strftime("%Y-%m-%d %H:%M", time.localtime(int(item.get("create_time", 0) or 0))),
            "cover": safe_text(item.get("cover")),
            "aid": safe_text(item.get("aid")),
            "is_original": int(item.get("copyright_type", 0) or 0),
        })

    return {"total": total, "list": articles, "has_more": (begin + count) < total}


def get_publish_list(
    session: dict[str, str] | None = None,
    begin: int = 0,
    end: int = 5,
    publish_type: str = "101_1",
) -> dict[str, Any]:
    """获取自己公众号的发表记录（发表记录列表）

    调用微信后台 /cgi-bin/appmsgpublish 接口，
    返回已发布的文章列表（含标题、链接、阅读量等）。
    注意：此接口获取的是自己的发表记录，非其他公众号数据。
    """
    if session is None:
        session = get_session_or_raise()
    token = session["token"]
    cookie = session["cookie"]

    params: dict[str, Any] = {
        "sub": "list",
        "begin": str(begin),
        "end": str(end),
        "type": publish_type,
        "free_publish_type": 1,
        "sub_action": "list_ex",
        "token": token,
        "lang": "zh_CN",
        "f": "json",
        "ajax": "1",
    }
    payload = _safe_request("/cgi-bin/appmsgpublish", params, cookie)

    # 微信返回的 publish_page 是 JSON 字符串，需要二次解析
    publish_page_raw = payload.get("publish_page", "{}")
    if isinstance(publish_page_raw, str):
        try:
            publish_page = json.loads(publish_page_raw)
        except (json.JSONDecodeError, TypeError):
            publish_page = {}
    else:
        publish_page = publish_page_raw or {}

    total_count = int(publish_page.get("total_count", 0) or 0)
    publish_list_raw = publish_page.get("publish_list", [])
    if not isinstance(publish_list_raw, list):
        publish_list_raw = []

    articles = []
    for item in publish_list_raw:
        if not isinstance(item, dict):
            continue
        # publish_info 也是 JSON 字符串
        publish_info_raw = item.get("publish_info", "{}")
        if isinstance(publish_info_raw, str):
            try:
                publish_info = json.loads(publish_info_raw)
            except (json.JSONDecodeError, TypeError):
                publish_info = {}
        else:
            publish_info = publish_info_raw or {}

        # 从 appmsgex 中提取文章信息
        appmsgex = publish_info.get("appmsgex", [])
        if not isinstance(appmsgex, list):
            appmsgex = []

        for msg in appmsgex:
            if not isinstance(msg, dict):
                continue
            update_time = int(msg.get("update_time", 0) or 0)
            sent_time = int(publish_info.get("sent_info", {}).get("time", 0) or 0)
            appmsgid = str(msg.get("appmsgid", "") or "")
            itemidx = int(msg.get("itemidx", 1) or 1)
            aid = safe_text(msg.get("aid"))
            if not aid and appmsgid:
                aid = f"{appmsgid}_{itemidx}"
            articles.append({
                "title": safe_text(msg.get("title")),
                "link": safe_text(msg.get("link")),
                "cover": safe_text(msg.get("cover")),
                "digest": safe_text(msg.get("digest")),
                "author": safe_text(msg.get("author_name")),
                "publish_time": time.strftime("%Y-%m-%d %H:%M", time.localtime(sent_time)) if sent_time else "",
                "update_time": time.strftime("%Y-%m-%d %H:%M", time.localtime(update_time)) if update_time else "",
                "is_original": int(msg.get("copyright_type", 0) or 0) == 1,
                "is_deleted": bool(msg.get("is_deleted", False)),
                "album_title": safe_text(msg.get("appmsg_album_infos", [{}])[0].get("title", "") if msg.get("appmsg_album_infos") else ""),
                "appmsgid": appmsgid,
                "itemidx": itemidx,
                "aid": aid,
                "article_id": aid,
                "msgid": aid,
            })

    return {
        "total_count": total_count,
        "masssend_count": int(publish_page.get("masssend_count", 0) or 0),
        "publish_count": int(publish_page.get("publish_count", 0) or 0),
        "is_admin": bool(payload.get("is_admin", False)),
        "articles": articles,
    }


def download_article(
    url: str,
    session: dict[str, str] | None = None,
    force_browser: bool = False,
) -> dict[str, Any]:
    """下载单篇文章

    策略：优先 curl_cffi（快），新版 Vue 页面无 #js_content 时自动降级到 Playwright
    """
    if session is None:
        session = get_session_or_raise()
    if not url:
        return {"success": False, "url": url, "title": "", "author": "",
                "publish_time": "", "summary": "", "content_text": "",
                "content_blocks": [], "image_urls": [], "error": "缺少文章 URL"}

    cookie = safe_text(session.get("cookie", ""))
    from .scraper import fetch_article_html_via_curl_cffi, parse_wechat_article_html, normalize_content_blocks, fetch_article_html_via_browser  # type: ignore[attr-defined]

    def _build_response(article: dict, success: bool, error_msg: str = None) -> dict:
        if success:
            return {
                "success": True,
                "url": safe_text(article.get("url")),
                "title": safe_text(article.get("title"), "未命名文章"),
                "author": safe_text(article.get("author")),
                "publish_time": safe_text(article.get("publish_time")),
                "summary": safe_text(article.get("summary")),
                "content_text": safe_text(article.get("content_text")),
                "content_blocks": list(article.get("content_blocks") or []),
                "image_urls": list(article.get("image_urls") or []),
                "error": None,
            }
        return {"success": False, "url": url, "title": "", "author": "",
                "publish_time": "", "summary": "", "content_text": "",
                "content_blocks": [], "image_urls": [], "error": error_msg}

    # Step 1: curl_cffi（快速，无需浏览器）
    if not force_browser:
        try:
            html = fetch_article_html_via_curl_cffi(url, cookie=cookie)
            # 检测是否为 Vue 渲染页面（旧版有 #js_content / rich_media_content）
            has_old_content = "#js_content" in html or "rich_media_content" in html
            if has_old_content:
                article = parse_wechat_article_html(html, url)
                if article.get("content_text") or article.get("content_blocks"):
                    return _build_response(article, success=True)
            # 新版页面 — 降级到浏览器
        except Exception:
            pass  # curl_cffi 失败，降级到浏览器

    # Step 2: Playwright 浏览器渲染（支持 Vue 动态加载页面）
    try:
        html = fetch_article_html_via_browser(url, cookie=cookie, headless=True, stealth=True)
        article = parse_wechat_article_html(html, url)
        if article.get("content_text") or article.get("content_blocks"):
            return _build_response(article, success=True)
        return _build_response(article, success=False, error_msg="正文内容为空")
    except Exception as exc:
        return _build_response({}, success=False, error_msg=str(exc))
