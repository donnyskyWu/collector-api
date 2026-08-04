"""微信视频号 external 路由 — 替换原 stub。"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.exceptions import ParamError, UpstreamError
from app.models.common import ok

from .external_api import (
    get_operator_profile,
    get_user_works_via_operator,
    search_users,
    search_videos,
)

external_router = APIRouter(prefix="/api/v1/external/wechat-channels", tags=["视频号-外部"])


@external_router.get("/search-user", summary="关键词搜索视频号账号")
async def ext_search_user(
    keyword: str = Query(..., description="搜索关键词"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(10, ge=1, le=20),
):
    try:
        return ok(data=search_users(keyword, cursor=cursor, page_size=page_size))
    except ValueError as e:
        raise ParamError(str(e))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/search-video", summary="关键词搜索视频号作品")
async def ext_search_video(
    keyword: str = Query(..., description="搜索关键词"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(10, ge=1, le=20),
):
    try:
        return ok(data=search_videos(keyword, cursor=cursor, page_size=page_size))
    except ValueError as e:
        raise ParamError(str(e))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/user-works", summary="视频号账号作品列表")
async def ext_user_works(
    operator_account_id: str = Query(..., description="已登录的视频号运营账号ID"),
    finder_username: str = Query("", description="目标视频号 username（竞品；助手仅支持本号）"),
    page_size: int = Query(20, ge=1, le=50),
):
    try:
        return ok(data=get_user_works_via_operator(
            operator_account_id, finder_username=finder_username, page_size=page_size,
        ))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/user-profile", summary="视频号账号资料")
async def ext_user_profile(
    operator_account_id: str = Query(..., description="已登录的视频号运营账号ID"),
):
    try:
        return ok(data=get_operator_profile(operator_account_id))
    except RuntimeError as e:
        raise UpstreamError(str(e))


@external_router.get("/follower-stats", summary="视频号粉丝统计")
async def ext_follower_stats(
    operator_account_id: str = Query(..., description="已登录的视频号运营账号ID"),
):
    try:
        profile = get_operator_profile(operator_account_id)
        return ok(data={
            "finder_username": profile.get("finder_username", ""),
            "nickname": profile.get("nickname", ""),
            "total_followers": profile.get("fans_count", 0),
            "stat_date": "",
        })
    except RuntimeError as e:
        raise UpstreamError(str(e))
