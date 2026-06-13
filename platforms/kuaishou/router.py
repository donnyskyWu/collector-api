from __future__ import annotations
import logging
import time as time_module
from fastapi import APIRouter, HTTPException, Query

from app.models.common import ApiResponse
from app.core.exceptions import UpstreamError, RestrictedError
from .external_api import parse_from_share_url, video_download, search, get_user_works
from .internal_api import KuaishouInternalClient

logger = logging.getLogger("collector.kuaishou")

internal_router = APIRouter(prefix="/api/v1/internal/kuaishou", tags=["快手-内部"])
external_router = APIRouter(prefix="/api/v1/external/kuaishou", tags=["快手-外部"])


def _now_ms() -> int:
    return int(time_module.time() * 1000)


def _ok(data=None, message="success"):
    return {"code": 0, "message": message, "data": data, "request_id": "", "timestamp": _now_ms()}


# ═══════════ External endpoints ═══════════

@external_router.get("/parse-video")
async def api_parse_video(
    video_url: str = Query("", description="快手分享URL"),
    photo_id: str = Query("", description="视频photoId"),
):
    """解析快手视频 (文档 3.1.x 外部)"""
    if not video_url and not photo_id:
        raise HTTPException(status_code=400, detail="video_url 或 photo_id 至少提供一个")
    try:
        if video_url:
            result = await parse_from_share_url(video_url)
        else:
            raise HTTPException(status_code=400, detail="photo_id方式暂未支持")
        return _ok(data=result)
    except Exception as e:
        raise UpstreamError(f"快手解析失败: {e}")


@external_router.get("/video-download")
async def api_video_download(
    video_url: str = Query(..., description="快手视频分享URL"),
    quality: str = Query("hd", description="画质"),
):
    """获取视频无水印下载地址"""
    try:
        result = await video_download(video_url, quality)
        return _ok(data=result)
    except Exception as e:
        raise UpstreamError(f"快手下载失败: {e}")


@external_router.get("/search-video")
async def api_search_video(
    keyword: str = Query(..., description="搜索关键字"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """关键字搜索快手视频"""
    try:
        page = cursor if cursor else "1"
        result = await search(keyword, page)
        return _ok(data=result)
    except Exception as e:
        raise UpstreamError(f"快手搜索失败: {e}")


@external_router.get("/user-videos")
async def api_user_videos(
    user_id: str = Query(..., description="快手userEid"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """获取快手用户作品列表"""
    try:
        result = await get_user_works(user_id, cursor)
        return _ok(data=result)
    except Exception as e:
        raise UpstreamError(f"快手用户作品获取失败: {e}")


# ═══════════ Internal endpoints ═══════════

@internal_router.get("/follower-stats")
async def api_follower_stats(account_id: str = Query(..., description="账号ID")):
    """快手粉丝统计"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        cred = reg.get_credential(account_id)
        cookie = cred.get("cookie", "") if cred else ""
        if not cookie:
            raise HTTPException(status_code=400, detail="账号Cookie未配置")
        client = KuaishouInternalClient(cookie)
        try:
            result = await client.get_follower_stats()
            return _ok(data=result)
        finally:
            await client.close()
    except Exception as e:
        raise UpstreamError(f"快手粉丝统计失败: {e}")


@internal_router.get("/follower-list")
async def api_follower_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """快手粉丝列表"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        cred = reg.get_credential(account_id)
        cookie = cred.get("cookie", "") if cred else ""
        if not cookie:
            raise HTTPException(status_code=400, detail="账号Cookie未配置")
        client = KuaishouInternalClient(cookie)
        try:
            result = await client.get_follower_list(cursor, page_size)
            return _ok(data=result)
        finally:
            await client.close()
    except Exception as e:
        raise UpstreamError(f"快手粉丝列表失败: {e}")


@internal_router.get("/video-list")
async def api_video_list(
    account_id: str = Query(..., description="账号ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, description="每页数量"),
):
    """快手作品列表"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        cred = reg.get_credential(account_id)
        cookie = cred.get("cookie", "") if cred else ""
        if not cookie:
            raise HTTPException(status_code=400, detail="账号Cookie未配置")
        client = KuaishouInternalClient(cookie)
        try:
            result = await client.get_video_list(cursor, page_size)
            return _ok(data=result)
        finally:
            await client.close()
    except Exception as e:
        raise UpstreamError(f"快手作品列表失败: {e}")


@internal_router.get("/video-stats")
async def api_video_stats(
    account_id: str = Query(..., description="账号ID"),
    video_url: str = Query("", description="作品URL"),
    photo_id: str = Query("", description="作品photoId"),
):
    """快手作品详细数据"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        cred = reg.get_credential(account_id)
        cookie = cred.get("cookie", "") if cred else ""
        if not cookie:
            raise HTTPException(status_code=400, detail="账号Cookie未配置")
        client = KuaishouInternalClient(cookie)
        try:
            result = await client.get_video_stats(video_url, photo_id)
            return _ok(data=result)
        finally:
            await client.close()
    except Exception as e:
        raise UpstreamError(f"快手作品详情失败: {e}")
