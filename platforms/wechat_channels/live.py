"""
视频号直播数据 API — 基于原始 wechat-video-api 适配

接口列表:
  GET /accounts/{id}/lives              - 直播回放列表
  GET /accounts/{id}/lives/daily-summary - 直播数据日汇总
  GET /accounts/{id}/lives/fans-trend    - 直播粉丝趋势
  GET /accounts/{id}/lives/history       - 直播历史统计
  GET /accounts/{id}/live                - 兼容旧接口
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from app.core.account.registry import get_registry

from .models import (
    ApiResponse, LiveListResponse, LiveItem, LiveDailySummary,
    LiveTotalDataPoint, FansTrendResponse, FansTrendItem,
    LiveHistoryResponse, LiveHistoryItem,
)
from .client import client_pool

logger = logging.getLogger("collector.wechat_channels.live")
router = APIRouter(prefix="", tags=["视频号-直播数据"])


def _parse_timestamp(ts: int) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _to_points(raw: list) -> list[LiveTotalDataPoint]:
    return [LiveTotalDataPoint(ts=p.get("ts", 0), value=int(p.get("value", 0))) for p in (raw or [])]


def _try_get_replay_data(account_id: str) -> dict:
    """尝试通过 SDK 获取直播回放数据，失败返回空字典"""
    try:
        client = client_pool.get(account_id)
        result = client.get_live_replay_list(page_size=50, current_page=1)
        return result if isinstance(result, dict) else {}
    except Exception as e:
        logger.warning("获取直播数据失败 [%s]: %s", account_id, e)
        return {}


def _try_get_total_data(account_id: str) -> dict:
    """尝试通过 SDK 获取直播汇总数据"""
    try:
        client = client_pool.get(account_id)
        return client.get_live_total_data()
    except Exception as e:
        logger.warning("获取直播汇总失败 [%s]: %s", account_id, e)
        return {}


def _try_get_fans_trend(account_id: str) -> dict:
    """尝试通过 SDK 获取粉丝趋势"""
    try:
        client = client_pool.get(account_id)
        return client.get_live_fans_trend()
    except Exception as e:
        logger.warning("获取粉丝趋势失败 [%s]: %s", account_id, e)
        return {}


def _try_get_live_history(account_id: str) -> dict:
    """尝试通过 SDK 获取直播历史"""
    try:
        # get_live_history uses live_total_data combined with replay as fallback
        client = client_pool.get(account_id)
        total = client.get_live_total_data()
        return total if isinstance(total, dict) else {}
    except Exception as e:
        logger.warning("获取直播历史失败 [%s]: %s", account_id, e)
        return {}


@router.get("/accounts/{account_id}/lives", response_model=ApiResponse[LiveListResponse])
async def get_live_list(
    account_id: str,
    page_size: int = Query(20, description="每页数量"),
    current_page: int = Query(1, description="当前页码"),
):
    """获取视频号直播回放列表"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    data = _try_get_replay_data(account_id)
    objs = data.get("replay", {}).get("replayObjects", [])
    # Also check if the SDK returns replay directly as top-level list
    if not objs and isinstance(data, dict) and "totalCount" in data:
        objs = data.get("live_list", [])

    lives = []
    for obj in objs:
        media = obj.get("media", {})
        lives.append(LiveItem(
            live_id=obj.get("liveId", ""),
            title=media.get("description", ""),
            description=media.get("description", ""),
            start_time=_parse_timestamp(int(obj.get("startTime", 0))),
            duration=obj.get("duration", 0),
            status="finished" if obj.get("replayStatus") == 1 else "unknown",
            cover_url=media.get("thumbUrl", ""),
            object_id=obj.get("objectId", ""),
            replay_status=obj.get("replayStatus", 0),
            is_member_live=obj.get("isMemberLive", 0),
        ))

    # If SDK returned empty but we got items directly from live_list field
    if not lives and isinstance(data, dict):
        raw_lives = data.get("live_list", [])
        for lv in raw_lives:
            lives.append(LiveItem(
                live_id=lv.get("liveId", ""),
                title=lv.get("liveDesc", ""),
                description=lv.get("liveDesc", ""),
                start_time=str(lv.get("startTime", "")),
                duration=lv.get("duration", 0),
                status="finished" if lv.get("endTime") else "live",
                cover_url=lv.get("coverUrl", ""),
                object_id=lv.get("objectId", ""),
            ))

    return ApiResponse(data=LiveListResponse(
        total=len(lives),
        lives=lives,
    ))


@router.get("/accounts/{account_id}/lives/daily-summary", response_model=ApiResponse[LiveDailySummary])
async def get_live_daily_summary(account_id: str):
    """获取直播数据日汇总（场次/观众/新增粉丝/GMV）"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    data = _try_get_total_data(account_id)
    return ApiResponse(data=LiveDailySummary(
        live_count=_to_points(data.get("liveCount", [])),
        audience_count=_to_points(data.get("audienceCount", [])),
        new_follow_count=_to_points(data.get("newFollowCount", [])),
        hot_quota=_to_points(data.get("hotQuota", [])),
        payed_gmv=_to_points(data.get("payedGmv", [])),
        payed_num=_to_points(data.get("payedNum", [])),
    ))


@router.get("/accounts/{account_id}/lives/fans-trend", response_model=ApiResponse[FansTrendResponse])
async def get_live_fans_trend(account_id: str):
    """获取直播粉丝趋势（两日对比）"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    data = _try_get_fans_trend(account_id)
    if not data:
        return ApiResponse(data=FansTrendResponse())

    items = [
        FansTrendItem(
            tab_type=fb.get("tabType", 0),
            tab_type_name=fb.get("tabTypeName", ""),
            add=fb.get("add", []),
            reduce=fb.get("reduce", []),
            net_add=fb.get("netAdd", []),
            total=fb.get("total", []),
        )
        for fb in data.get("fansDataByTabtype", [])
    ]
    return ApiResponse(data=FansTrendResponse(
        add=data.get("add", []),
        reduce=data.get("reduce", []),
        net_add=data.get("netAdd", []),
        total=data.get("total", []),
        fans_data_by_tabtype=items,
    ))


@router.get("/accounts/{account_id}/lives/history", response_model=ApiResponse[LiveHistoryResponse])
async def get_live_history(account_id: str):
    """获取直播历史统计数据（单场级别）"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    data = _try_get_live_history(account_id)
    objs = data.get("liveObjectList", [])
    if not objs:
        # Try alternative field names
        objs = data.get("live_history", {}).get("liveObjectList", [])

    lives = []
    for obj in objs:
        lives.append(LiveHistoryItem(
            object_id=obj.get("objectId", ""),
            live_id=obj.get("liveId", ""),
            start_time=_parse_timestamp(int(obj.get("startTime", 0))),
            duration=obj.get("duration", 0),
            title=obj.get("title", ""),
            view_count=obj.get("viewCount", 0),
            like_count=obj.get("likeCount", 0),
            comment_count=obj.get("commentCount", 0),
            share_count=obj.get("shareCount", 0),
            new_followers=obj.get("newFollowCount", 0),
            gift_amount=float(obj.get("giftAmount", 0)),
        ))

    return ApiResponse(data=LiveHistoryResponse(
        total_count=len(lives),
        total_duration=sum(l.duration for l in lives),
        lives=lives,
    ))


@router.get("/accounts/{account_id}/live", response_model=ApiResponse)
async def get_live_legacy(account_id: str):
    """兼容旧接口"""
    return await get_live_daily_summary(account_id)
