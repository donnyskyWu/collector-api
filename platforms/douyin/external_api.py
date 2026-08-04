"""抖音外部竞品采集 — 无需 account_id，使用 DOUYIN_COOKIE 环境变量（可选）。
搜索部分使用 Playwright 签名引擎 + httpx（解决 verify_check）。
"""

from __future__ import annotations

import os
import re
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

from dotenv import dotenv_values

from app.config import DATA_DIR, settings
from .abogus import sign_params
from .endpoints import (
    GENERAL_SEARCH,
    USER_POST,
    USER_PROFILE,
    USER_SEARCH,
)
from .http_transport import http_get_json

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

_SIGN_PATHS = (
    "/aweme/v1/web/aweme/detail/",
    "/aweme/v1/web/user/profile/other/",
    "/aweme/v1/web/aweme/post/",
    "/aweme/v1/web/general/search/single/",
    "/aweme/v1/web/discover/search/",
)

_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
_IDENTITY_DB = DATA_DIR / "douyin_identities.db"


def _normalize_identity(value: str) -> str:
    return "".join(str(value).lower().split())


def init_identity_db() -> None:
    with sqlite3.connect(str(_IDENTITY_DB)) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS douyin_identities (
            sec_uid TEXT PRIMARY KEY,
            nickname TEXT NOT NULL DEFAULT '',
            unique_id TEXT NOT NULL DEFAULT '',
            nickname_key TEXT NOT NULL DEFAULT '',
            unique_id_key TEXT NOT NULL DEFAULT '',
            follower_count INTEGER NOT NULL DEFAULT 0,
            aweme_count INTEGER NOT NULL DEFAULT 0,
            avatar TEXT NOT NULL DEFAULT '',
            signature TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )""")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_douyin_nickname ON douyin_identities(nickname_key)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_douyin_unique_id ON douyin_identities(unique_id_key)"
        )


def _get_cached_identity(keyword: str) -> dict | None:
    init_identity_db()
    key = _normalize_identity(keyword)
    with sqlite3.connect(str(_IDENTITY_DB)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """SELECT * FROM douyin_identities
               WHERE nickname_key=? OR unique_id_key=? ORDER BY updated_at DESC LIMIT 1""",
            (key, key),
        ).fetchone()
    return dict(row) if row else None


def _remember_identities(users: list[dict]) -> None:
    from datetime import datetime, timezone
    init_identity_db()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(str(_IDENTITY_DB)) as connection:
        for user in users:
            sec_uid = str(user.get("sec_uid") or "")
            if not sec_uid:
                continue
            connection.execute(
                """INSERT OR REPLACE INTO douyin_identities
                   (sec_uid,nickname,unique_id,nickname_key,unique_id_key,follower_count,
                    aweme_count,avatar,signature,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (sec_uid, user.get("nickname", ""), user.get("unique_id", ""),
                 _normalize_identity(user.get("nickname", "")),
                 _normalize_identity(user.get("unique_id", "")),
                 int(user.get("follower_count", 0) or 0), int(user.get("aweme_count", 0) or 0),
                 user.get("avatar", ""), user.get("signature", ""), now),
            )
        connection.commit()


init_identity_db()


@lru_cache(maxsize=1)
def _cookie_candidates() -> tuple[str, ...]:
    file_cookie = (_cookie_from_env_file() or "").strip()
    env_cookie = (os.environ.get("DOUYIN_COOKIE") or "").strip()
    settings_cookie = (settings.DOUYIN_COOKIE or "").strip()
    ordered = []
    for c in (file_cookie, env_cookie, settings_cookie):
        if c and c not in ordered:
            ordered.append(c)
    with_session = [c for c in ordered if "sessionid=" in c]
    without_session = [c for c in ordered if "sessionid=" not in c]
    return tuple(with_session + without_session)


def _cookie_from_env_file() -> str:
    try:
        return (dotenv_values(_ENV_FILE).get("DOUYIN_COOKIE") or "").strip()
    except OSError:
        return ""


def _get_cookie() -> str:
    candidates = _cookie_candidates()
    return candidates[0] if candidates else ""


def _cookie_get(name: str) -> str:
    cookie = _get_cookie()
    if not cookie:
        return ""
    m = re.search(rf"(?:^|;\s*){re.escape(name)}=([^;]+)", cookie)
    return m.group(1).strip() if m else ""


def _web_base_params() -> dict[str, Any]:
    params: dict[str, Any] = {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "pc_client_type": "3",
        "pc_libra_divert": "Mac",
        "version_code": "190600",
        "version_name": "19.6.0",
        "update_version_code": "802000",
        "support_h265": "1",
        "support_dash": "1",
        "cookie_enabled": "true",
        "screen_width": "1920",
        "screen_height": "1080",
        "browser_language": "zh-CN",
        "browser_platform": "MacIntel",
        "browser_name": "Chrome",
        "browser_version": "136.0.7103.59",
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": "136.0.7103.59",
        "os_name": "Mac OS",
        "os_version": "10.15.7",
        "cpu_core_num": "10",
        "device_memory": "8",
        "platform": "PC",
        "downlink": "10",
        "effective_type": "4g",
        "round_trip_time": "50",
    }
    ms_token = _cookie_get("msToken")
    if ms_token:
        params["msToken"] = ms_token
    webid = _cookie_get("webid") or _cookie_get("webid_sso")
    if webid:
        params["webid"] = webid
    verify_fp = _cookie_get("verifyFp") or _cookie_get("fp")
    if verify_fp:
        params["verifyFp"] = verify_fp
        params["fp"] = verify_fp
    uifid = _cookie_get("uifid")
    if uifid:
        params["uifid"] = uifid
    return params


def _search_hint(data: dict) -> str | None:
    nil_info = data.get("search_nil_info") or {}
    nil_type = (data.get("search_nil_type") or "").strip()
    text = ""
    if isinstance(nil_info, dict):
        nil_type = nil_type or (nil_info.get("search_nil_type") or "").strip()
        text = (nil_info.get("search_nil_item") or nil_info.get("text") or "").strip()
    if nil_type == "verify_check":
        return (
            "抖音搜索被服务端风控拦截（verify_check）。"
            "请从已登录的 Chrome 复制完整 DOUYIN_COOKIE（含 sessionid）到 .env。"
        )
    if nil_type:
        return f"抖音搜索无结果: search_nil_type={nil_type}" + (f" ({text})" if text else "")
    return None


def _needs_sign(url: str) -> bool:
    return any(p in url for p in _SIGN_PATHS)


def _external_request(url: str, params: dict[str, Any] | None = None, *,
                      referer: str | None = None,
                      cookie: str | None = None) -> dict:
    """非搜索请求（profile/post/detail），仍用 a_bogus

    cookie: 可选，传入时优先使用；不传则从 .env/settings 读取 DOUYIN_COOKIE
    """
    params = {**_web_base_params(), **dict(params or {})}
    headers = {
        "User-Agent": DEFAULT_UA,
        "Referer": referer or "https://www.douyin.com/",
        "Accept": "application/json, text/plain, */*",
    }
    if cookie:
        # 清洗非 ASCII 字符（requests 的 latin-1 header 编码要求）
        headers["Cookie"] = cookie.encode("ascii", errors="replace").decode("ascii")
    else:
        _cookie = _get_cookie()
        if _cookie:
            headers["Cookie"] = _cookie
        elif "/search/" in url:
            raise RuntimeError("搜索需要登录 Cookie：请在 .env 配置 DOUYIN_COOKIE")

    if _needs_sign(url):
        params["a_bogus"] = sign_params(params, DEFAULT_UA)

    data = http_get_json(url, params=params, headers=headers, timeout=20)

    # 检测 search_nil_info 中的 verify_check（用户搜索风控标记）
    nil_info = data.get("search_nil_info") or {}
    nil_type = (nil_info.get("search_nil_type") or "").strip()
    if nil_type == "verify_check":
        raise RuntimeError(
            "抖音搜索被风控拦截（verify_check），请确认 Cookie 有效"
        )

    sc = data.get("status_code", 0)
    if sc not in (0, None):
        msg = data.get("status_msg") or data.get("message") or f"status_code={sc}"
        if sc in (100003, 5) or "登录" in str(msg):
            raise RuntimeError("搜索/用户接口需要有效 sessionid")
        raise RuntimeError(f"抖音 API 错误: {msg}")
    return data


def _aweme_to_video(aweme: dict) -> dict:
    stat = aweme.get("statistics") or {}
    video = aweme.get("video") or {}
    author = aweme.get("author") or {}
    aweme_id = str(aweme.get("aweme_id", ""))
    return {
        "video_id": aweme_id,
        "item_id": aweme_id,
        "title": aweme.get("desc", ""),
        "description": aweme.get("desc", ""),
        "publish_time": str(aweme.get("create_time", 0)),
        "video_url": f"https://www.douyin.com/video/{aweme_id}" if aweme_id else "",
        "cover_url": (video.get("cover") or {}).get("url_list", [""])[0],
        "duration": video.get("duration", 0),
        "play_count": stat.get("play_count", 0),
        "like_count": stat.get("digg_count", 0),
        "share_count": stat.get("share_count", 0),
        "comment_count": stat.get("comment_count", 0),
        "collect_count": stat.get("collect_count", 0),
        "author_name": author.get("nickname", ""),
        "author_id": str(author.get("uid", "")),
        "author_sec_uid": author.get("sec_uid", ""),
    }


def get_user_profile(sec_uid: str) -> dict:
    sec_uid = (sec_uid or "").strip()
    if not sec_uid:
        raise ValueError("sec_uid 不能为空")
    data = _external_request(USER_PROFILE, {"sec_user_id": sec_uid})
    user = data.get("user") or {}
    return {
        "sec_uid": sec_uid,
        "nickname": user.get("nickname", ""),
        "unique_id": user.get("unique_id", ""),
        "avatar": (user.get("avatar_larger") or {}).get("url_list", [""])[0],
        "follower_count": user.get("follower_count", 0),
        "following_count": user.get("following_count", 0),
        "aweme_count": user.get("aweme_count", 0),
        "total_favorited": user.get("total_favorited", 0),
        "signature": user.get("signature", ""),
        "ip_location": user.get("ip_location", ""),
    }


def get_user_videos(sec_uid: str, cursor: int | str = 0, page_size: int = 20) -> dict:
    sec_uid = (sec_uid or "").strip()
    if not sec_uid:
        raise ValueError("sec_uid 不能为空")
    try:
        max_cursor = int(cursor) if str(cursor).strip() else 0
    except ValueError:
        max_cursor = 0
    page_size = min(max(page_size, 1), 50)
    data = _external_request(USER_POST, {
        "sec_user_id": sec_uid,
        "max_cursor": max_cursor,
        "count": page_size,
    })
    aweme_list = data.get("aweme_list") or []
    has_more = bool(data.get("has_more"))
    new_cursor = data.get("max_cursor", 0)
    videos = [_aweme_to_video(a) for a in aweme_list if isinstance(a, dict)]
    return {
        "sec_uid": sec_uid,
        "total": len(videos),
        "cursor": str(new_cursor),
        "has_more": has_more,
        "videos": videos,
    }


async def _signed_search(
    keyword: str,
    offset: int = 0,
    count: int = 10,
    cookie: str | None = None,
    search_channel: str = "aweme_video_web",
) -> dict:
    """浏览器内 fetch 完成搜索（浏览器签名+浏览器发请求，指纹一致）

    使用 Playwright 浏览器环境 + frontierSign 签名 + fetch：
      1. 注入 Cookie（搜索账号池中的 Cookie）
      2. 浏览器内 frontierSign 生成 X-Bogus
      3. 浏览器内 fetch 发请求
      4. 自动 NDJSON 解析

    search_channel: aweme_video_web（视频）| aweme_user_web（用户）
    """
    cookie = cookie or _get_cookie()
    if not cookie or "sessionid=" not in cookie:
        raise RuntimeError("搜索需要有效 Cookie（含 sessionid），请在 .env 配置 DOUYIN_COOKIE")

    from .sign_engine import search_via_browser
    return await search_via_browser(
        keyword, offset, count, cookie=cookie,
        search_channel=search_channel,
    )


def search_videos(keyword: str, cursor: int | str = 0, page_size: int = 10,
                  cookie: str | None = None) -> dict:
    """搜索抖音视频（GENERAL_SEARCH + a_bogus 签名）"""
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("keyword 不能为空")
    try:
        offset = int(cursor) if str(cursor).strip() else 0
    except ValueError:
        offset = 0
    page_size = min(max(page_size, 1), 20)

    data = _external_request(GENERAL_SEARCH, {
        "keyword": keyword,
        "offset": str(offset),
        "count": str(page_size),
        "search_source": "normal_search",
        "search_channel": "aweme_video_web",
        "list_type": "single",
        "is_filter": "false",
        "sort_type": "0",
        "publish_time": "0",
    }, referer=f"https://www.douyin.com/search/{quote(keyword)}",
       cookie=cookie)

    videos = []
    for block in data.get("data") or []:
        if not isinstance(block, dict):
            continue
        aweme = block.get("aweme_info") or block.get("aweme") or {}
        if aweme.get("aweme_id"):
            videos.append(_aweme_to_video(aweme))

    return {
        "keyword": keyword,
        "total": len(videos),
        "cursor": str(offset + len(videos)),
        "has_more": len(videos) >= page_size,
        "videos": videos,
    }


def search_users(keyword: str, cursor: int | str = 0, page_size: int = 10,
                 cookie: str | None = None) -> dict:
    """搜索抖音用户（浏览器 fetch -> discover/search/ + a_bogus）

    cookie: 可选，传入时优先使用；不传则从 .env/settings 读取 DOUYIN_COOKIE
    """
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("keyword 不能为空")

    if str(cursor).strip() in ("", "0"):
        cached = _get_cached_identity(keyword)
        if cached:
            user = {key: cached.get(key) for key in (
                "sec_uid", "nickname", "unique_id", "follower_count",
                "aweme_count", "avatar", "signature",
            )}
            return {
                "keyword": keyword, "total": 1, "cursor": "1",
                "has_more": False, "users": [user], "cache_hit": True,
            }

    try:
        offset = int(cursor) if str(cursor).strip() else 0
    except ValueError:
        offset = 0
    page_size = min(max(page_size, 1), 20)

    # discover/search + a_bogus 签名（不再走浏览器路径）
    # 修复后的 _web_base_params 指纹参数更接近真实浏览器，降低风控概率
    data = _external_request(USER_SEARCH, {
        "keyword": keyword,
        "offset": offset,
        "count": page_size,
        "search_source": "normal_search",
        "search_channel": "aweme_user_web",
    }, referer=f"https://www.douyin.com/search/{quote(keyword)}?type=general",
                             cookie=cookie)

    users = []
    for block in data.get("user_list") or data.get("data") or []:
        if not isinstance(block, dict):
            continue
        u = block.get("user_info") or block
        if not u.get("sec_uid"):
            continue
        users.append({
            "sec_uid": u.get("sec_uid", ""),
            "nickname": u.get("nickname", ""),
            "unique_id": u.get("unique_id", ""),
            "follower_count": u.get("follower_count", 0),
            "aweme_count": u.get("aweme_count", 0),
            "avatar": (u.get("avatar_thumb") or u.get("avatar_larger") or {}).get("url_list", [""])[0],
            "signature": u.get("signature", ""),
        })

    _remember_identities(users)
    return {
        "keyword": keyword,
        "total": len(users),
        "cursor": str(offset + len(users)),
        "has_more": len(users) >= page_size,
        "users": users,
        "cache_hit": False,
    }


def resolve_sec_uid(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if v.startswith("MS4wLjAB") and len(v) >= 32:
        return v
    m = re.search(r"sec_uid=([^&]+)", v)
    if m:
        return m.group(1)
    return v
