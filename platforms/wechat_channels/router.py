"""
微信视频号 API — 统一路由入口

聚合了:
  1. 文档对齐端点 (follower-stats, video-list, video-stats, live-list, live-stats, follower-list)
  2. 原始 wechat-video-api 恢复端点 (auth, accounts, videos, live)
  3. 外部访问路径 — wechat-channels-live 对齐文档 2.4
"""
from __future__ import annotations
import logging
import time as time_module

from fastapi import APIRouter, HTTPException, Query

from app.core.exceptions import UpstreamError, RestrictedError
from app.core.account.registry import get_registry

from .client import client_pool, _video_to_item, _comment_to_item, ClientError
from .auth import router as auth_router
from .accounts import router as accounts_router
from .videos import router as videos_router
from .live import router as live_router

logger = logging.getLogger("collector.wechat_channels")

# ─── Internal router: /api/v1/internal/wechat-channels/* ──────
internal_router = APIRouter(prefix="/api/v1/internal/wechat-channels", tags=["视频号"])

# Mount original restored sub-routers
internal_router.include_router(auth_router)      # /auth/*
internal_router.include_router(accounts_router)  # /accounts/*
internal_router.include_router(videos_router)    # /accounts/{id}/videos, /videos/{id}
internal_router.include_router(live_router)      # /accounts/{id}/lives/*


def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, message="success"):
    return {"code": 0, "message": message, "data": data, "request_id": "", "timestamp": _now_ms()}


def _get_client(account_id: str):
    """获取受管理的 SDK 客户端"""
    info = get_registry().get(account_id)
    if not info:
        raise HTTPException(status_code=404, detail="账号不存在")
    return client_pool.get(account_id)


# ─── 粉丝统计 (文档 2.2.1) ───

@internal_router.get("/follower-stats")
async def follower_stats(account_id: str = Query(..., description="账号ID")):
    """获取视频号粉丝统计 — 从直播总数据中提取"""
    try:
        client = _get_client(account_id)
        data = client.get_live_total_data()
        return _ok(data={
            "total_followers": data.get("total_fans", 0),
            "new_followers_today": data.get("new_follow", 0),
            "unfollowed_today": data.get("unfollow", 0),
            "net_growth_today": data.get("net_follow", 0),
            "stat_date": "",
        })
    except ClientError as e:
        raise UpstreamError(str(e))


# ─── 粉丝列表 (文档 2.2.2) ───

@internal_router.get("/follower-list")
async def follower_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号粉丝列表 — 视频号助手暂不提供粉丝列表 API"""
    raise RestrictedError("视频号粉丝列表接口暂不支持，视频号助手不提供粉丝详情 API")


# ─── 视频列表 (文档 2.2.3) ───

@internal_router.get("/video-list")
async def video_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号短视频列表"""
    try:
        client = _get_client(account_id)
        videos = client.get_video_list(page_size=page_size)
        items = [_video_to_item(v) for v in videos]
        return _ok(data={
            "total": len(items),
            "cursor": "",
            "has_more": len(items) == page_size,
            "videos": items,
        })
    except ClientError as e:
        raise UpstreamError(str(e))


# ─── 视频详情 (文档 2.2.4) ───

@internal_router.get("/video-stats")
async def video_stats(
    account_id: str = Query(..., description="账号ID"),
    video_url: str = Query("", description="视频URL"),
    object_id: str = Query("", description="视频export_id"),
):
    """获取视频号单条短视频详细数据"""
    try:
        client = _get_client(account_id)
        if not object_id and video_url:
            raise HTTPException(status_code=400, detail="请提供 export_id (object_id)")
        if not object_id:
            raise HTTPException(status_code=400, detail="请提供视频 export_id")
        videos = client.get_video_list(page_size=50)
        match = None
        for v in videos:
            if v.get("exportId") == object_id:
                match = v
                break
        if not match:
            raise HTTPException(status_code=404, detail="未找到该视频")
        item = _video_to_item(match)
        try:
            comments = client.get_comment_list(object_id)
            item["comments"] = [_comment_to_item(c) for c in comments[:20]]
        except Exception:
            item["comments"] = []
        return _ok(data={
            "video_id": item.get("export_id", ""),
            "title": item.get("title", ""),
            "play_count": item.get("read_count", 0),
            "like_count": item.get("like_count", 0),
            "share_count": item.get("forward_count", 0),
            "comment_count": item.get("comment_count", 0),
            "favorite_count": item.get("fav_count", 0),
            "stat_date": "",
        })
    except ClientError as e:
        raise UpstreamError(str(e))


# ─── 直播列表 (文档 2.4.1) ───

@internal_router.get("/live-list")
async def live_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取视频号历史直播记录列表"""
    try:
        client = _get_client(account_id)
        result = client.get_live_replay_list(page_size=page_size)
        lives = result.get("live_list", []) if isinstance(result, dict) else []
        items = []
        for live in lives:
            items.append({
                "live_id": live.get("liveId", ""),
                "title": live.get("liveDesc", ""),
                "description": live.get("liveDesc", ""),
                "create_time": live.get("createTime", ""),
                "start_time": live.get("startTime", ""),
                "end_time": live.get("endTime", ""),
                "live_url": live.get("shareUrl", ""),
                "status": "finished" if live.get("endTime") else "live",
                "cover_url": live.get("coverUrl", ""),
            })
        return _ok(data={
            "total": result.get("totalCount", len(items)) if isinstance(result, dict) else len(items),
            "cursor": "",
            "has_more": False,
            "lives": items,
        })
    except ClientError as e:
        raise UpstreamError(str(e))


# ─── 直播详情 (文档 2.4.2) ───

@internal_router.get("/live-stats")
async def live_stats(
    account_id: str = Query(..., description="账号ID"),
    live_url: str = Query("", description="直播间URL"),
    live_id: str = Query("", description="直播ID"),
):
    """获取视频号单场直播详细数据 — 返回日汇总 + 粉丝趋势"""
    try:
        client = _get_client(account_id)
        total_data = client.get_live_total_data()
        fans_trend = client.get_live_fans_trend()
        return _ok(data={
            "live_id": live_id or "",
            "title": "",
            "view_count": total_data.get("total_watch_uv", 0),
            "peak_online": total_data.get("max_online", 0),
            "total_interactions": total_data.get("total_comment", 0) + total_data.get("total_like", 0),
            "like_count": total_data.get("total_like", 0),
            "comment_count": total_data.get("total_comment", 0),
            "share_count": total_data.get("total_forward", 0),
            "new_followers": total_data.get("new_follow", 0),
            "total_gift_amount": total_data.get("total_gmv", 0) or 0,
            "avg_watch_duration": total_data.get("avg_watch", 0),
            "stat_date": "",
            "fans_trend": fans_trend,
        })
    except ClientError as e:
        raise UpstreamError(str(e))


# ─── wechat-channels-live: 文档对齐专用路由 ───────────────────
# 文档要求 /internal/wechat-channels-live/live-list 和 /live-stats
# 这两个端点的 SDK 增强版已在 channels 路由上有，此处加 doc-aligned 副本

live_spec_router = APIRouter(prefix="/api/v1/internal/wechat-channels-live", tags=["视频号直播"])

# Reuse the same handler functions — they're defined above
# We mount them as GET endpoints on the live_spec_router
live_spec_router.add_api_route("/live-list", live_list, methods=["GET"])
live_spec_router.add_api_route("/live-stats", live_stats, methods=["GET"])
