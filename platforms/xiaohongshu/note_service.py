"""笔记与评论业务逻辑。"""
from __future__ import annotations

import asyncio

from .session import create_client_for_account


async def get_note_detail(account_id: str, note_id: str, xsec_token: str, retries: int = 2) -> dict | None:
    """获取笔记详情，失败时自动重试。"""
    for attempt in range(retries + 1):
        client = create_client_for_account(account_id)
        try:
            detail = await client.get_note_detail(note_id, xsec_token)
            if detail:
                return detail
        except Exception:
            pass
        finally:
            await client.close()
        if attempt < retries:
            await asyncio.sleep(2)
    return None


async def get_note_comments(account_id: str, note_id: str, xsec_token: str, retries: int = 2) -> dict:
    """获取笔记评论，失败时自动重试。"""
    for attempt in range(retries + 1):
        client = create_client_for_account(account_id)
        try:
            comments = await client.get_comments(note_id, xsec_token)
            return {
                "note_id": note_id,
                "comments": comments,
                "total": len(comments),
            }
        except Exception:
            pass
        finally:
            await client.close()
        if attempt < retries:
            await asyncio.sleep(2)
    return {"note_id": note_id, "comments": [], "total": 0}
