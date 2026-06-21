"""
账号管理 API — 基于原始 wechat-video-api 适配

- GET    /accounts         列表所有账号
- GET    /accounts/{id}    获取账号详情
- PATCH  /accounts/{id}    更新账号配置
- DELETE /accounts/{id}    删除账号
- POST   /accounts/{id}/refresh  刷新登录态
- GET    /accounts/{id}/stats    账号统计
- POST   /accounts/{id}/reset-circuit-break  重置熔断
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Body

from app.core.exceptions import NotFoundError, UpstreamError
from app.core.account.registry import get_registry
from app.core.guardian import Guardian as SharedGuardian

from .models import ApiResponse, AccountInfo, AccountStats, now_iso
from .client import client_pool, ClientError

logger = logging.getLogger("collector.wechat_channels.accounts")
router = APIRouter(prefix="/accounts", tags=["视频号-账号管理"])


def _identity_field(account: dict, key: str, default: str = "") -> str:
    raw = account.get("identity", "{}")
    try:
        identity = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        identity = {}
    return identity.get(key, default)


def _account_to_info(account: dict) -> AccountInfo:
    return AccountInfo(
        id=account.get("account_id", ""),
        nickname=account.get("nickname", "未知"),
        finder_username=_identity_field(account, "finder_username"),
        status=account.get("status", "unknown"),
        fans_count=account.get("fans_count") or account.get("fansCount"),
        created_at=account.get("created_at", ""),
        last_used_at=account.get("updated_at", ""),
        circuit_break_until=account.get("circuit_break_until", account.get("circuitBreakUntil")),
    )


@router.get("", response_model=ApiResponse[list[AccountInfo]])
async def list_all_accounts():
    """获取所有已登录账号列表"""
    registry = get_registry()
    accounts = registry.list_by_platform("wechat_channels")
    return ApiResponse(data=[_account_to_info(a) for a in accounts])


@router.get("/{account_id}", response_model=ApiResponse[AccountInfo])
async def get_account_detail(account_id: str):
    """获取单个账号详情"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")
    return ApiResponse(data=_account_to_info(info))


@router.patch("/{account_id}", response_model=ApiResponse)
async def update_account_config(account_id: str, nickname: str = Body(None), proxy_id: str = Body(None)):
    """更新账号配置（昵称、代理）"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")
    if nickname is not None:
        registry.update_nickname(account_id, nickname)
    # proxy_id is not yet supported through the current registry
    return ApiResponse(message="更新成功")


@router.delete("/{account_id}", response_model=ApiResponse)
async def delete_account_api(account_id: str):
    """删除账号"""
    registry = get_registry()
    if not registry.get(account_id):
        raise NotFoundError("账号不存在")
    registry.delete(account_id)
    client_pool.remove(account_id)
    return ApiResponse(message="已删除")


@router.post("/{account_id}/refresh", response_model=ApiResponse[AccountInfo])
async def refresh_account(account_id: str, cookie: str = Body(None)):
    """刷新账号登录态（可传入新 Cookie）"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")

    if cookie:
        registry.update_credential(account_id, {"cookie": cookie})
        registry.mark_active(account_id)

    client_pool.refresh(account_id)

    updated = registry.get(account_id)
    return ApiResponse(data=_account_to_info(updated))


@router.get("/{account_id}/profile", response_model=ApiResponse)
async def get_account_profile(account_id: str):
    """获取视频号账号资料（昵称/头像/粉丝总数/作品数等，来自后台 auth_data）。"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")
    try:
        client = client_pool.get(account_id)
        fu = client.get_account_profile()
    except ClientError as e:
        raise UpstreamError(str(e))
    except Exception as e:
        raise UpstreamError(str(e))

    fans = fu.get("fansCount")
    return ApiResponse(data={
        "account_id": account_id,
        "finder_username": fu.get("finderUsername", ""),
        "nickname": fu.get("nickname", ""),
        "admin_nickname": fu.get("adminNickname", ""),
        "head_img_url": fu.get("headImgUrl", ""),
        "cover_img_url": fu.get("coverImgUrl", ""),
        "uniq_id": fu.get("uniqId", ""),
        "acct_type": fu.get("acctType"),
        "auth_icon_type": fu.get("authIconType"),
        "is_master_finder": fu.get("isMasterFinder"),
        "fans_count": fans,
        "feeds_count": fu.get("feedsCount"),
    })


@router.get("/{account_id}/stats", response_model=ApiResponse[AccountStats])
async def get_account_stats(account_id: str):
    """获取账号统计数据（遍历所有视频汇总）"""
    registry = get_registry()
    info = registry.get(account_id)
    if not info:
        raise NotFoundError("账号不存在")

    try:
        client = client_pool.get(account_id)
        videos = client.get_video_list(page_size=50)
    except Exception as e:
        raise UpstreamError(str(e))

    total_reads = total_likes = total_favs = 0
    total_comments = total_forwards = 0

    for v in videos:
        total_reads += v.get("readCount", 0)
        total_likes += v.get("likeCount", 0)
        total_favs += v.get("favCount", 0)
        total_comments += v.get("commentCount", 0)
        total_forwards += v.get("forwardCount", 0)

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
    registry = get_registry()
    if not registry.get(account_id):
        raise NotFoundError("账号不存在")
    # Use a shared guardian — in practice each platform has its own
    # that's accessible from the guard instance in client.py
    from .client import _channels_guardian
    _channels_guardian.reset(account_id)
    return ApiResponse(message="熔断已重置")
