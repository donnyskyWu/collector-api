"""
账号管理 API

- GET    /api/v1/accounts         列表所有账号
- GET    /api/v1/accounts/{id}    获取账号详情
- PATCH  /api/v1/accounts/{id}    更新账号配置
- DELETE /api/v1/accounts/{id}    删除账号
- POST   /api/v1/accounts/{id}/refresh  刷新登录态
- GET    /api/v1/accounts/{id}/stats    账号统计
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, HTTPException

from app.models import (
    ApiResponse, AccountInfo, AccountStats, VideoItem, VideoListResponse,
)
from app.store import get_account, list_accounts, delete_account, update_account, now_iso
from service.wechat_client import client_pool, _video_to_item
from service.guardian import guardian

logger = logging.getLogger("wechat-video-api.api.accounts")
router = APIRouter(prefix="/accounts", tags=["账号管理"])


@router.get("", response_model=ApiResponse[list[AccountInfo]])
async def list_all_accounts():
    """获取所有已登录账号列表"""
    accounts = list_accounts()
    result = []
    for aid, info in accounts.items():
        result.append(AccountInfo(
            id=aid,
            nickname=info.get("nickname", "未知"),
            finder_username=info.get("finder_username", ""),
            status=info.get("status", "unknown"),
            fans_count=info.get("fans_count"),
            created_at=info.get("created_at", ""),
            last_used_at=info.get("last_used_at", ""),
            circuit_break_until=info.get("circuit_break_until"),
        ))
    return ApiResponse(data=result)


@router.get("/{account_id}", response_model=ApiResponse[AccountInfo])
async def get_account_detail(account_id: str):
    """获取单个账号详情"""
    info = get_account(account_id)
    if not info:
        raise HTTPException(status_code=404, detail="账号不存在")
    return ApiResponse(data=AccountInfo(
        id=account_id,
        nickname=info.get("nickname", "未知"),
        finder_username=info.get("finder_username", ""),
        status=info.get("status", "unknown"),
        fans_count=info.get("fans_count"),
        created_at=info.get("created_at", ""),
        last_used_at=info.get("last_used_at", ""),
        circuit_break_until=info.get("circuit_break_until"),
    ))


@router.patch("/{account_id}", response_model=ApiResponse)
async def update_account_config(account_id: str, nickname: str = Body(None), proxy_id: str = Body(None)):
    """更新账号配置（昵称、代理）"""
    info = get_account(account_id)
    if not info:
        raise HTTPException(status_code=404, detail="账号不存在")
    updates = {}
    if nickname is not None:
        updates["nickname"] = nickname
    if proxy_id is not None:
        updates["proxy_id"] = proxy_id
    if updates:
        update_account(account_id, **updates)
    return ApiResponse(message="更新成功")


@router.delete("/{account_id}", response_model=ApiResponse)
async def delete_account_api(account_id: str):
    """删除账号"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    delete_account(account_id)
    client_pool.remove(account_id)
    return ApiResponse(message="已删除")


@router.post("/{account_id}/refresh", response_model=ApiResponse[AccountInfo])
async def refresh_account(account_id: str, cookie: str = None):
    """刷新账号登录态（可传入新 Cookie）"""
    info = get_account(account_id)
    if not info:
        raise HTTPException(status_code=404, detail="账号不存在")

    if cookie:
        update_account(account_id, cookie=cookie, status="active")

    client_pool.refresh(account_id)

    updated = get_account(account_id)
    return ApiResponse(data=AccountInfo(
        id=account_id,
        nickname=updated.get("nickname", "未知"),
        finder_username=updated.get("finder_username", ""),
        status=updated.get("status", "unknown"),
        fans_count=updated.get("fans_count"),
        created_at=updated.get("created_at", ""),
        last_used_at=now_iso(),
    ))


@router.get("/{account_id}/stats", response_model=ApiResponse[AccountStats])
async def get_account_stats(account_id: str):
    """获取账号统计数据（遍历所有视频汇总）"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")

    try:
        client = client_pool.get(account_id)
        videos = client.get_video_list(page_size=50)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    total_reads = total_likes = total_favs = 0
    total_comments = total_forwards = 0

    for v in videos:
        total_reads += v.get("readCount", 0)
        total_likes += v.get("likeCount", 0)
        total_favs += v.get("favCount", 0)
        total_comments += v.get("commentCount", 0)
        total_forwards += v.get("forwardCount", 0)

    info = get_account(account_id)
    return ApiResponse(data=AccountStats(
        account_id=account_id,
        nickname=info.get("nickname", "未知"),
        total_videos=len(videos),
        total_reads=total_reads,
        total_likes=total_likes,
        total_favs=total_favs,
        total_comments=total_comments,
        total_forwards=total_forwards,
    ))


@router.post("/{account_id}/reset-circuit-break", response_model=ApiResponse)
async def reset_circuit_break(account_id: str):
    """手动重置账号的熔断状态"""
    if not get_account(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    guardian.reset(account_id)
    update_account(account_id, circuit_break_until=None, circuit_break_count=0)
    return ApiResponse(message="熔断已重置")
