"""用户业务逻辑。"""
from __future__ import annotations

import logging

from .client import XHSClient
from .session import create_client_for_account

logger = logging.getLogger("collector.xiaohongshu.user")


async def get_user_info(account_id: str, user_id: str, retries: int = 2) -> dict | None:
    """获取用户主页信息，失败时自动重试。"""
    for attempt in range(retries + 1):
        client = create_client_for_account(account_id)
        try:
            info = await client.get_user_info(user_id)
            if info:
                return info
        except Exception:
            pass
        finally:
            await client.close()
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return None


async def get_self_info(account_id: str, retries: int = 2) -> dict | None:
    """获取当前登录(自己)账号资料。"""
    from .session import get_self_info_for_account

    try:
        return await get_self_info_for_account(account_id)
    except Exception:
        pass
    for attempt in range(retries + 1):
        client = create_client_for_account(account_id)
        try:
            info = await client.get_self_info()
            if info:
                return info
        except Exception:
            pass
        finally:
            await client.close()
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return None


async def get_user_notes(account_id: str, user_id: str, cursor: str = "", retries: int = 2) -> dict:
    """获取用户发布的笔记列表（支持分页）。"""
    last_error = ""
    for attempt in range(retries + 1):
        client = create_client_for_account(account_id)
        try:
            result = await client.get_user_notes(user_id, cursor)
            if result.get("error"):
                last_error = str(result["error"])
                logger.warning(
                    "账号 %s user_posted 失败 (attempt %s): %s",
                    account_id,
                    attempt + 1,
                    last_error,
                )
            else:
                return {
                    "user_id": user_id,
                    "notes": result.get("notes", []),
                    "total": len(result.get("notes", [])),
                    "has_more": result.get("has_more", False),
                    "cursor": result.get("cursor", ""),
                }
        except Exception as exc:
            last_error = str(exc)
            logger.warning(
                "账号 %s user_posted 异常 (attempt %s): %s",
                account_id,
                attempt + 1,
                last_error,
            )
        finally:
            await client.close()
        if attempt < retries:
            import asyncio
            await asyncio.sleep(2)
    return {
        "user_id": user_id,
        "notes": [],
        "total": 0,
        "has_more": False,
        "cursor": "",
        "error": last_error or "user_posted API 无响应，请确认 Cookie 已完整登录（非游客态 guest）",
    }
