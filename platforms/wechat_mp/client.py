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

import random
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper.wechat_mp_core import (
    collect_single_article,
    read_session,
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
                if attempt + 1 < retries:
                    _rate_limiter.wait_on_error(attempt)
                    continue
                raise RuntimeError(f"频控，请等待 5 分钟后重试")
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

    return {"total": total, "list": result_list}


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
    payload = _safe_request("/cgi-bin/appmsg", params, cookie)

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


def download_article(
    url: str,
    session: dict[str, str] | None = None,
    force_browser: bool = False,
) -> dict[str, Any]:
    """下载单篇文章（使用 curl_cffi，无需长时间等待，不调用浏览器）"""
    if session is None:
        session = get_session_or_raise()
    if not url:
        return {"success": False, "url": url, "title": "", "author": "",
                "publish_time": "", "summary": "", "content_text": "",
                "content_blocks": [], "image_urls": [], "error": "缺少文章 URL"}

    # 直接使用 curl_cffi 获取，不走 collect_single_article（避免 Playwright 冲突）
    cookie = safe_text(session.get("cookie", ""))
    try:
        from scraper.wechat_mp_core import fetch_article_html_via_curl_cffi, parse_wechat_article_html, normalize_content_blocks
        html = fetch_article_html_via_curl_cffi(url, cookie=cookie)
        article = parse_wechat_article_html(html, url)
        if article.get("content_text") or article.get("content_blocks"):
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
                "content_blocks": [], "image_urls": [], "error": "正文内容为空"}
    except Exception as exc:
        err_msg = str(exc)
        # 不降级到浏览器渲染，直接返回错误
        return {"success": False, "url": url, "title": "", "author": "",
                "publish_time": "", "summary": "", "content_text": "",
                "content_blocks": [], "image_urls": [], "error": err_msg}
