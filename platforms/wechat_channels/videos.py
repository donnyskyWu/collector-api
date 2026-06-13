"""
视频数据 API — 基于原始 wechat-video-api 适配

- GET /accounts/{id}/videos         获取视频列表
- GET /accounts/{id}/videos/stats   视频汇总统计
- GET /videos/{export_id}           单条视频详情（含评论）
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query

from app.core.account.registry import get_registry

from .models import (
    ApiResponse, VideoItem, VideoListResponse, VideoDetail,
    VideoStatsResponse, CommentItem,
)
from .client import client_pool, _video_to_item, _comment_to_item

logger = logging.getLogger("collector.wechat_channels.videos")
router = APIRouter(prefix="", tags=["视频号-视频数据"])


@router.get("/accounts/{account_id}/videos", response_model=ApiResponse[VideoListResponse])
async def list_videos(
    account_id: str,
    page_size: int = Query(20, ge=1, le=50, description="每页条数"),
):
    """获取账号视频列表（含播放量、点赞数等数据）"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    try:
        client = client_pool.get(account_id)
        raw_videos = client.get_video_list(page_size=page_size)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    items = [_video_to_item(v) for v in raw_videos]
    return ApiResponse(data=VideoListResponse(
        account_id=account_id,
        total=len(items),
        items=[VideoItem(**it) for it in items],
    ))


@router.get("/accounts/{account_id}/videos/stats", response_model=ApiResponse[VideoStatsResponse])
async def video_stats(
    account_id: str,
    page_size: int = Query(50, ge=1, le=50, description="统计范围"),
):
    """获取账号视频统计数据汇总"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    try:
        client = client_pool.get(account_id)
        raw_videos = client.get_video_list(page_size=page_size)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    if not raw_videos:
        return ApiResponse(data=VideoStatsResponse(account_id=account_id))

    total_reads = total_likes = total_favs = 0
    total_comments = total_forwards = 0
    max_reads = max_likes = 0

    for v in raw_videos:
        reads = v.get("readCount", 0)
        likes = v.get("likeCount", 0)
        total_reads += reads
        total_likes += likes
        total_favs += v.get("favCount", 0)
        total_comments += v.get("commentCount", 0)
        total_forwards += v.get("forwardCount", 0)
        max_reads = max(max_reads, reads)
        max_likes = max(max_likes, likes)

    n = len(raw_videos)
    return ApiResponse(data=VideoStatsResponse(
        account_id=account_id,
        total_videos=n,
        total_reads=total_reads,
        total_likes=total_likes,
        total_favs=total_favs,
        total_comments=total_comments,
        total_forwards=total_forwards,
        avg_reads=round(total_reads / n, 1) if n else 0.0,
        avg_likes=round(total_likes / n, 1) if n else 0.0,
        max_reads=max_reads,
        max_likes=max_likes,
    ))


@router.get("/videos/{export_id}", response_model=ApiResponse[VideoDetail])
async def get_video_detail(
    export_id: str,
    account_id: str = Query(..., description="所属账号 ID"),
):
    """获取单条视频详情（含完整数据和评论列表）"""
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    try:
        client = client_pool.get(account_id)
        raw_videos = client.get_video_list(page_size=50)
        video = None
        for v in raw_videos:
            if v.get("exportId") == export_id:
                video = v
                break
        if not video:
            raise HTTPException(status_code=404, detail="视频不存在")

        raw_comments = client.get_comment_list(export_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    item = _video_to_item(video)
    comments = [_comment_to_item(c) for c in raw_comments]

    return ApiResponse(data=VideoDetail(
        **item,
        comments=[CommentItem(**c) for c in comments],
    ))
