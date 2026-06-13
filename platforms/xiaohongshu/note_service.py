"""笔记与评论业务逻辑。"""
from __future__ import annotations

import asyncio

from .browser import browser_manager
from .client import XHSClient


async def get_note_detail(note_id: str, xsec_token: str, retries: int = 2) -> dict | None:
    """获取笔记详情，失败时自动重试。

    client.get_note_detail 已返回格式化后的 dict，直接透传。
    """
    last_error = None
    for attempt in range(retries + 1):
        try:
            client = XHSClient(browser_manager)
            detail = await client.get_note_detail(note_id, xsec_token)
            if detail:
                return detail
        except Exception as e:
            last_error = e
        if attempt < retries:
            await asyncio.sleep(2)
    return None


async def get_note_comments(note_id: str, xsec_token: str, retries: int = 2) -> dict:
    """获取笔记评论，失败时自动重试。

    client.get_comments 已返回格式化后的列表，直接包装为响应格式。
    """
    last_error = None
    for attempt in range(retries + 1):
        try:
            client = XHSClient(browser_manager)
            comments = await client.get_comments(note_id, xsec_token)
            return {
                "note_id": note_id,
                "comments": comments,
                "total": len(comments),
            }
        except Exception as e:
            last_error = e
        if attempt < retries:
            await asyncio.sleep(2)
    return {"note_id": note_id, "comments": [], "total": 0}
