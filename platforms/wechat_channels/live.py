"""
视频号直播数据 API

遵循自媒体平台 API 规范文档 v1.0 格式。

接口列表:
  GET /accounts/{id}/lives              - 直播回放列表 (live-list)
  GET /accounts/{id}/lives/daily-summary - 直播数据日汇总
  GET /accounts/{id}/lives/fans-trend    - 直播粉丝趋势
"""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from app.models import (
    ApiResponse, LiveListResponse, LiveItem, LiveDailySummary,
    LiveTotalDataPoint, FansTrendResponse, FansTrendItem,
    LiveHistoryResponse, LiveHistoryItem,
)
from app.store import get_account
from service.live_playwright import get_service

logger = logging.getLogger("wechat-video-api.api.live")
router = APIRouter(prefix="", tags=["直播数据"])


def _parse_timestamp(ts: int) -> str:
    if not ts: return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _to_points(raw: list) -> list[LiveTotalDataPoint]:
    return [LiveTotalDataPoint(ts=p.get("ts", 0), value=int(p.get("value", 0))) for p in (raw or [])]


@router.get("/accounts/{account_id}/lives", response_model=ApiResponse[LiveListResponse])
async def get_live_list(
    account_id: str,
    page_size: int = Query(20, description="每页数量"),
    current_page: int = Query(1, description="当前页码"),
):
    """获取视频号直播回放列表"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        svc = get_service()
        data = await svc.run()
    except Exception as e:
        logger.error(f"获取直播列表失败 [{account_id}]: {e}")
        raise HTTPException(status_code=502, detail=f"微信API调用失败: {e}")

    objs = data.get("replay", {}).get("replayObjects", [])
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
    return ApiResponse(data=LiveListResponse(total=data.get("replay",{}).get("totalCount", 0), lives=lives))


@router.get("/accounts/{account_id}/lives/daily-summary", response_model=ApiResponse[LiveDailySummary])
async def get_live_daily_summary(account_id: str):
    """获取直播数据日汇总（场次/观众/新增粉丝/GMV）"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        svc = get_service()
        data = await svc.run()
    except Exception as e:
        logger.error(f"获取直播汇总失败 [{account_id}]: {e}")
        raise HTTPException(status_code=502, detail=f"微信API调用失败: {e}")

    ld = data.get("live_total", {})
    return ApiResponse(data=LiveDailySummary(
        live_count=_to_points(ld.get("liveCount", [])),
        audience_count=_to_points(ld.get("audienceCount", [])),
        new_follow_count=_to_points(ld.get("newFollowCount", [])),
        hot_quota=_to_points(ld.get("hotQuota", [])),
        payed_gmv=_to_points(ld.get("payedGmv", [])),
        payed_num=_to_points(ld.get("payedNum", [])),
    ))


@router.get("/accounts/{account_id}/lives/fans-trend", response_model=ApiResponse[FansTrendResponse])
async def get_live_fans_trend(account_id: str):
    """获取直播粉丝趋势（两日对比）"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        svc = get_service()
        data = await svc.run()
    except Exception as e:
        logger.error(f"获取粉丝趋势失败 [{account_id}]: {e}")
        raise HTTPException(status_code=502, detail=f"微信API调用失败: {e}")

    fd = data.get("fans", {})
    items = [
        FansTrendItem(tab_type=fb.get("tabType", 0), tab_type_name=fb.get("tabTypeName", ""),
                       add=fb.get("add", []), reduce=fb.get("reduce", []),
                       net_add=fb.get("netAdd", []), total=fb.get("total", []))
        for fb in fd.get("fansDataByTabtype", [])
    ]
    return ApiResponse(data=FansTrendResponse(
        add=fd.get("add", []), reduce=fd.get("reduce", []),
        net_add=fd.get("netAdd", []), total=fd.get("total", []),
        fans_data_by_tabtype=items,
    ))




@router.get("/accounts/{account_id}/lives/history", response_model=ApiResponse[LiveHistoryResponse])
async def get_live_history(account_id: str):
    """获取直播历史统计数据（单场级别）"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    try:
        svc = get_service()
        data = await svc.run()
    except Exception as e:
        logger.error(f"获取直播历史失败 [{account_id}]: {e}")
        raise HTTPException(status_code=502, detail=f"微信API调用失败: {e}")

    hd = data.get("live_history", {})
    objs = hd.get("liveObjectList", [])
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
        total_count=hd.get("totalLiveCount", 0),
        total_duration=hd.get("totalLiveDuration", 0),
        lives=lives,
    ))


@router.get("/accounts/{account_id}/live", response_model=ApiResponse)
async def get_live_legacy(account_id: str):
    """兼容旧接口"""
    return await get_live_daily_summary(account_id)
