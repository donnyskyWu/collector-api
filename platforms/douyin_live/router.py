"""抖音直播数据 API — 对齐文档 2.5"""

from __future__ import annotations
import logging
import time as time_module
from fastapi import APIRouter, HTTPException, Query

from app.core.exceptions import UpstreamError

logger = logging.getLogger("collector.douyin_live")
internal_router = APIRouter(prefix="/api/v1/internal/douyin-live", tags=["抖音直播"])


def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, message="success"):
    return {"code": 0, "message": message, "data": data, "request_id": "", "timestamp": _now_ms()}


@internal_router.get("/live-list")
async def live_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取抖音历史直播记录列表 (文档 2.5.1)"""
    try:
        from .playwright_service import get_service
        svc = get_service()
        lives_data = await svc.get_live_list()
        return _ok(data={
            "total": len(lives_data),
            "cursor": "",
            "has_more": False,
            "lives": lives_data,
        })
    except Exception as e:
        raise UpstreamError(f"获取直播列表失败: {e}")


@internal_router.get("/live-stats")
async def live_stats(
    account_id: str = Query(..., description="账号ID"),
    live_url: str = Query("", description="直播间URL"),
    live_id: str = Query("", description="直播ID"),
):
    """获取抖音单场直播详细数据 (文档 2.5.2) — 保留增强字段"""
    try:
        from .playwright_service import get_service
        svc = get_service()
        stats = await svc.get_live_stats()
        return _ok(data=stats)
    except Exception as e:
        raise UpstreamError(f"获取直播详情失败: {e}")
