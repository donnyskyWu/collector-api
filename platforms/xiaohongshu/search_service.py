"""搜索业务逻辑。"""
from __future__ import annotations

from .browser import browser_manager
from .client import XHSClient
import random


async def search_notes(
    keyword: str,
    sort: str = "general",
    page_num: int = 1,
    note_type: int = 0,
    time_range: int = 0,
) -> dict:
    """搜索笔记（支持多维过滤）。"""
    client = XHSClient(browser_manager)
    notes = await client.search_notes(keyword, sort, page_num, note_type, time_range)

    return {
        "notes": notes,
        "total": len(notes),
        "keyword": keyword,
    }


async def search_users(keyword: str, page_num: int = 1) -> dict:
    """搜索用户。"""
    client = XHSClient(browser_manager)
    users = await client.search_users(keyword, page_num)
    return {
        "users": users,
        "total": len(users),
        "keyword": keyword,
    }
