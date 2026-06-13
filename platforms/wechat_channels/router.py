"""微信视频号 API — 对齐文档 2.2 + 2.4"""

from __future__ import annotations
import logging
import time as time_module
from fastapi import APIRouter, HTTPException, Query

from app.core.exceptions import UpstreamError

logger = logging.getLogger("collector.wechat_channels")
internal_router = APIRouter(prefix="/api/v1/internal/wechat-channels", tags=["视频号"])


def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, message="success"):
    return {"code": 0, "message": message, "data": data, "request_id": "", "timestamp": _now_ms()}


# ─── 粉丝统计 (文档 2.2.1) ───

@internal_router.get("/follower-stats")
async def follower_stats(
    account_id: str = Query(..., description="账号ID"),
):
    """获取视频号粉丝统计"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        info = reg.get(account_id)
        if not info:
            raise HTTPException(status_code=404, detail="账号不存在")
        # 尝试从 SDK 获取
        return _ok(data={
            "total_followers": 0,
            "new_followers_today": 0,
            "unfollowed_today": 0,
            "net_growth_today": 0,
            "stat_date": "",
            "_note": "视频号粉丝统计需接通 SDK，当前返回占位数据",
        })
    except HTTPException:
        raise
    except Exception as e:
        raise UpstreamError(f"视频号粉丝统计失败: {e}")


# ─── 粉丝列表 (文档 2.2.2) ───

@internal_router.get("/follower-list")
async def follower_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号粉丝列表"""
    from app.core.exceptions import RestrictedError
    raise RestrictedError("视频号粉丝列表依赖官方接口，当前未接入")


# ─── 视频列表 (文档 2.2.3) ───

@internal_router.get("/video-list")
async def video_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号短视频列表"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        info = reg.get(account_id)
        if not info:
            raise HTTPException(status_code=404, detail="账号不存在")
        return _ok(data={
            "total": 0,
            "cursor": "",
            "videos": [],
            "_note": "视频号视频列表需接通 wx_video_sdk, 当前返回占位数据",
        })
    except HTTPException:
        raise
    except Exception as e:
        raise UpstreamError(f"视频号视频列表失败: {e}")


# ─── 视频详情 (文档 2.2.4) ───

@internal_router.get("/video-stats")
async def video_stats(
    account_id: str = Query(..., description="账号ID"),
    video_url: str = Query("", description="视频URL"),
    object_id: str = Query("", description="视频对象ID"),
):
    """获取视频号单条短视频详细数据"""
    try:
        return _ok(data={
            "video_id": "",
            "title": "",
            "play_count": 0,
            "like_count": 0,
            "share_count": 0,
            "comment_count": 0,
            "favorite_count": 0,
            "stat_date": "",
            "_note": "视频号视频详情需接通 wx_video_sdk, 当前返回占位数据",
        })
    except Exception as e:
        raise UpstreamError(f"视频号视频详情失败: {e}")


# ─── 直播列表 (文档 2.4.1) ───

@internal_router.get("/live-list")
async def live_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号历史直播记录列表"""
    try:
        return _ok(data={
            "total": 0,
            "cursor": "",
            "lives": [],
            "_note": "视频号直播列表需接通 wx_video_sdk, 当前返回占位数据",
        })
    except Exception as e:
        raise UpstreamError(f"视频号直播列表失败: {e}")


# ─── 直播详情 (文档 2.4.2) ───

@internal_router.get("/live-stats")
async def live_stats(
    account_id: str = Query(..., description="账号ID"),
    live_url: str = Query("", description="直播间URL"),
    live_id: str = Query("", description="直播ID"),
):
    """获取视频号单场直播详细数据"""
    try:
        return _ok(data={
            "live_id": "",
            "title": "",
            "view_count": 0,
            "peak_online": 0,
            "total_interactions": 0,
            "like_count": 0,
            "comment_count": 0,
            "share_count": 0,
            "new_followers": 0,
            "total_gift_amount": 0,
            "avg_watch_duration": 0,
            "stat_date": "",
            "_note": "视频号直播详情需接通 wx_video_sdk, 当前返回占位数据",
        })
    except Exception as e:
        raise UpstreamError(f"视频号直播详情失败: {e}")
