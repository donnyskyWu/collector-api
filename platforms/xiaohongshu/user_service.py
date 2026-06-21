"""用户业务逻辑。"""
from __future__ import annotations

from .browser import browser_manager
from .client import XHSClient


async def get_user_info(user_id: str, retries: int = 2) -> dict | None:
    """获取用户主页信息，失败时自动重试。"""
    last_error = None
    for attempt in range(retries + 1):
        try:
            client = XHSClient(browser_manager)
            info = await client.get_user_info(user_id)
            if info:
                return info
        except Exception as e:
            last_error = e
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return None


async def get_self_info(retries: int = 2) -> dict | None:
    """获取当前登录(自己)账号资料。"""
    for attempt in range(retries + 1):
        try:
            client = XHSClient(browser_manager)
            info = await client.get_self_info()
            if info:
                return info
        except Exception:
            pass
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return None


async def get_user_notes(user_id: str, cursor: str = "", retries: int = 2) -> dict:
    """获取用户发布的笔记列表（支持分页）。"""
    last_error = None
    for attempt in range(retries + 1):
        try:
            client = XHSClient(browser_manager)
            result = await client.get_user_notes(user_id, cursor)
            return {
                "user_id": user_id,
                "notes": result.get("notes", []),
                "total": len(result.get("notes", [])),
                "has_more": result.get("has_more", False),
                "cursor": result.get("cursor", ""),
            }
        except Exception as e:
            last_error = e
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return {"user_id": user_id, "notes": [], "total": 0, "has_more": False, "cursor": ""}
