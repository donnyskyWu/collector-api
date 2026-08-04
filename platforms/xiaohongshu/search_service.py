"""搜索业务逻辑。"""
from __future__ import annotations

from .browser import browser_manager
from .client import XHSClient
from .session import get_credential_cookie, parse_cookie_str
from app.core.account.registry import get_registry
import random


def _build_client(account_id: str = "") -> XHSClient:
    """构建已登录的 XHSClient，不传 account_id 时自动取最新的 active 账号"""
    reg = get_registry()
    if not account_id:
        accounts = reg.list_by_platform("xiaohongshu")
        # 取最新的 active 账号（created_at 最新）
        active = [a for a in accounts if a.get("status") == "active"]
        if active:
            active.sort(key=lambda a: a.get("created_at", ""), reverse=True)
            account_id = active[0]["account_id"]

    if account_id:
        info = reg.get(account_id)
        if info:
            cookie_str = get_credential_cookie(account_id, info)
            if cookie_str:
                cookies, _ = parse_cookie_str(cookie_str)
                return XHSClient(cookies=cookies, cookie_str=cookie_str)

    return XHSClient(browser_manager)


async def search_notes(
    keyword: str,
    sort: str = "general",
    page_num: int = 1,
    note_type: int = 0,
    time_range: int = 0,
) -> dict:
    """搜索笔记（支持多维过滤）。"""
    client = _build_client()
    notes = await client.search_notes(keyword, sort, page_num, note_type, time_range)

    return {
        "notes": notes,
        "total": len(notes),
        "keyword": keyword,
    }


async def search_users(keyword: str, page_num: int = 1) -> dict:
    """搜索用户。"""
    client = _build_client()
    users = await client.search_users(keyword, page_num)
    return {
        "users": users,
        "total": len(users),
        "keyword": keyword,
    }
