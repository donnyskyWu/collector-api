"""微信视频号外部竞品采集。

视频号无公开竞品 API，采用：
1. operator_account_id + 视频号助手会话拉取（桥接）
2. 关键词搜索走 channels 公开推荐接口（需 WECHAT_CHANNELS_COOKIE，best-effort）
"""

from __future__ import annotations

import os
from typing import Any

import requests

from app.core.account.registry import get_registry

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)

# 公开搜索/推荐（best-effort，可能随微信变更失效）
_CHANNELS_SEARCH_URL = (
    "https://channels.weixin.qq.com/cgi-bin/mmfindersearch-bin/post_finder_recommend"
)


def _get_channels_cookie() -> str:
    return os.environ.get("WECHAT_CHANNELS_COOKIE", "").strip()


def _get_operator_client(account_id: str):
    info = get_registry().get(account_id)
    if not info:
        raise RuntimeError(f"账号 {account_id} 不存在")
    from platforms.wechat_channels.client import client_pool
    return client_pool.get(account_id)


def get_operator_profile(account_id: str) -> dict[str, Any]:
    """运营视频号资料（用于验证会话）。"""
    client = _get_operator_client(account_id)
    profile = client.get_account_profile()
    return {
        "account_id": account_id,
        "nickname": profile.get("nickname", ""),
        "finder_username": profile.get("finderUsername", "") or profile.get("uniqId", ""),
        "fans_count": profile.get("fansCount", 0),
        "avatar": profile.get("headImgUrl", ""),
    }


def get_user_works_via_operator(
    operator_account_id: str,
    finder_username: str = "",
    page_size: int = 20,
) -> dict[str, Any]:
    """通过已登录的运营号拉取视频列表。

    说明：微信视频号助手 API 仅返回**当前登录账号**作品。
    若 finder_username 与运营号不一致，返回空列表并附带提示。
    竞品账号作品需依赖公开搜索接口或后续专用爬虫。
    """
    client = _get_operator_client(operator_account_id)
    profile = client.get_account_profile()
    own_username = profile.get("finderUsername", "") or profile.get("uniqId", "")
    if finder_username and finder_username not in (own_username, ""):
        return {
            "finder_username": finder_username,
            "total": 0,
            "videos": [],
            "has_more": False,
            "cursor": "",
            "_note": "视频号助手仅支持拉取当前登录账号作品；竞品请用 search-video 关键词搜索",
        }
    from platforms.wechat_channels.client import _video_to_item
    raw = client.get_video_list(page_size=min(page_size, 50))
    items = [_video_to_item(v) for v in raw if isinstance(v, dict)]
    return {
        "finder_username": own_username,
        "total": len(items),
        "videos": items,
        "has_more": len(items) >= page_size,
        "cursor": str(page_size) if len(items) >= page_size else "",
    }


def search_videos(keyword: str, cursor: str = "", page_size: int = 10) -> dict[str, Any]:
    """关键词搜索视频号公开作品（best-effort）。"""
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("keyword 不能为空")
    cookie = _get_channels_cookie()
    headers = {
        "User-Agent": DEFAULT_UA,
        "Referer": "https://channels.weixin.qq.com/",
        "Content-Type": "application/json",
    }
    if cookie:
        headers["Cookie"] = cookie
    payload = {
        "query": keyword,
        "offset": int(cursor) if str(cursor).isdigit() else 0,
        "limit": min(max(page_size, 1), 20),
    }
    try:
        resp = requests.post(
            _CHANNELS_SEARCH_URL,
            json=payload,
            headers=headers,
            timeout=20,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        data = resp.json()
        # WeChat's gateway may return HTTP 200 for an unknown/removed route.
        # Do not misclassify that transport-level success as an empty result.
        if isinstance(data, dict) and data.get("errCode") not in (None, 0):
            raise RuntimeError(
                f"微信视频号搜索接口错误 {data.get('errCode')}: "
                f"{data.get('errMsg', '')}"
            )
    except Exception as e:
        raise RuntimeError(
            f"视频号公开搜索失败: {e}。请配置 WECHAT_CHANNELS_COOKIE 或使用 operator_account_id 桥接"
        ) from e

    videos = []
    for item in data.get("data", {}).get("list", []) or data.get("list", []) or []:
        if not isinstance(item, dict):
            continue
        feed = item.get("feed") or item.get("object") or item
        desc = feed.get("desc", {}) if isinstance(feed.get("desc"), dict) else {}
        videos.append({
            "export_id": feed.get("exportId", "") or feed.get("export_id", ""),
            "title": desc.get("description", "") or feed.get("title", ""),
            "nickname": (feed.get("contact", {}) or {}).get("nickname", ""),
            "finder_username": (feed.get("contact", {}) or {}).get("username", ""),
            "read_count": feed.get("readCount", 0) or feed.get("read_count", 0),
            "like_count": feed.get("likeCount", 0) or feed.get("like_count", 0),
            "comment_count": feed.get("commentCount", 0) or feed.get("comment_count", 0),
            "create_time": str(feed.get("createTime", "")),
        })
    return {
        "keyword": keyword,
        "total": len(videos),
        "cursor": str(payload["offset"] + len(videos)),
        "has_more": len(videos) >= page_size,
        "videos": videos,
    }


def search_users(keyword: str, cursor: str = "", page_size: int = 10) -> dict[str, Any]:
    """关键词搜索视频号账号 — 从 search_videos 结果聚合作者。"""
    result = search_videos(keyword, cursor=cursor, page_size=page_size)
    seen: set[str] = set()
    users = []
    for v in result.get("videos", []):
        uname = v.get("finder_username", "")
        if not uname or uname in seen:
            continue
        seen.add(uname)
        users.append({
            "finder_username": uname,
            "nickname": v.get("nickname", ""),
        })
    return {
        "keyword": keyword,
        "total": len(users),
        "cursor": result.get("cursor", ""),
        "has_more": result.get("has_more", False),
        "users": users,
    }
