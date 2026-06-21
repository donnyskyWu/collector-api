"""小红书数据采集 API"""

from __future__ import annotations
import time as time_module
import logging
from fastapi import APIRouter, Query, Body

from app.core.exceptions import NotFoundError
from app.models.common import ok
from . import auth_service, user_service, search_service, note_service, download_service, interact_service, publish_service
from .models import (
    SearchRequest, SearchUserRequest, DownloadRequest,
)

logger = logging.getLogger("collector.xiaohongshu")
internal_router = APIRouter(prefix="/api/v1/internal/xiaohongshu", tags=["小红书"])





# ─── 登录 ───

@internal_router.post("/auth/login")
async def login():
    """打开登录页，返回二维码。前端轮询 /auth/status 等待扫码结果"""
    result = await auth_service.login_by_qrcode()
    return ok(data={
        "qrcode_base64": result["qrcode_base64"],
        "session_id": result["session_id"],
        "expires_at": result["expires_at"],
    })


@internal_router.get("/auth/status")
async def status():
    """轮询扫码登录状态。登录成功后自动保存 Cookie、提取 user_id、关闭浏览器"""
    result = await auth_service.check_login_status()
    return ok(data={
        "logged_in": result["logged_in"],
        "expired": result.get("expired", False),
        "user_id": result.get("user_id"),
        "nickname": result.get("nickname"),
    })


@internal_router.post("/auth/cookie")
async def set_cookie(cookie_str: str = Body(..., embed=True)):
    """直接设置 Cookie 登录"""
    result = await auth_service.login_by_cookie(cookie_str)
    return ok(data={"logged_in": result["logged_in"], "nickname": result.get("nickname")})


# ─── 用户 ───

@internal_router.get("/user/me",
                     summary="自己账号资料 (user_id/粉丝数/关注数)",
                     description="返回当前登录账号的 user_id、昵称、粉丝数、关注数等。需先登录。")
async def get_my_info():
    info = await user_service.get_self_info()
    if not info:
        raise NotFoundError("未登录或无法获取自己账号资料，请先扫码登录")
    return ok(data=info)


@internal_router.get("/user/{user_id}")
async def get_user_info(user_id: str):
    """获取用户主页信息"""
    info = await user_service.get_user_info(user_id)
    if not info:
        raise NotFoundError("用户未找到或无法访问")
    return ok(data=info)


@internal_router.get("/user/{user_id}/notes")
async def get_user_notes(user_id: str, cursor: str = Query("", description="分页游标")):
    """获取用户发布的笔记列表"""
    result = await user_service.get_user_notes(user_id, cursor)
    return ok(data=result)


# ─── 搜索 ───

@internal_router.post("/search/note")
async def search_notes(req: SearchRequest):
    """搜索笔记（支持多维过滤：排序/类型/时间范围）"""
    result = await search_service.search_notes(
        keyword=req.keyword, sort=req.sort, page_num=req.page,
        note_type=req.note_type, time_range=req.time_range,
    )
    return ok(data=result)


@internal_router.post("/search/user")
async def search_users(req: SearchUserRequest):
    """搜索用户"""
    result = await search_service.search_users(keyword=req.keyword, page_num=req.page)
    return ok(data=result)


# ─── 笔记 ───

@internal_router.get("/note/{note_id}")
async def get_note(note_id: str, xsec_token: str = Query(..., description="xsec_token 参数")):
    """获取笔记详情"""
    detail = await note_service.get_note_detail(note_id, xsec_token)
    if not detail:
        raise NotFoundError("笔记未找到或无法访问")
    return ok(data=detail)


@internal_router.get("/note/{note_id}/comments")
async def get_comments(note_id: str, xsec_token: str = Query(..., description="xsec_token 参数")):
    """获取笔记评论"""
    result = await note_service.get_note_comments(note_id, xsec_token)
    return ok(data=result)


# ─── 下载 ───

@internal_router.post("/download")
async def get_download_links(req: DownloadRequest):
    """获取笔记无水印下载链接"""
    result = await download_service.get_download_links(req.note_url)
    return ok(data=result)


# ─── 互动 ───

@internal_router.post("/interact/like")
async def like_note(
    note_id: str = Body(...), xsec_token: str = Body(...), liked: bool = Body(True),
):
    """点赞或取消点赞"""
    result = await interact_service.like_note(note_id, xsec_token, liked)
    return ok(data=result)


@internal_router.post("/interact/comment")
async def comment_note(
    note_id: str = Body(...), xsec_token: str = Body(...), content: str = Body(..., min_length=1),
):
    """评论笔记"""
    result = await interact_service.comment_note(note_id, xsec_token, content)
    return ok(data=result)


@internal_router.post("/interact/favorite")
async def favorite_note(
    note_id: str = Body(...), xsec_token: str = Body(...), favorited: bool = Body(True),
):
    """收藏或取消收藏"""
    result = await interact_service.favorite_note(note_id, xsec_token, favorited)
    return ok(data=result)


# ─── 发布 ───

@internal_router.post("/publish/image")
async def publish_image(
    title: str = Body(..., min_length=1), desc: str = Body(""),
    images: list[str] = Body(..., min_length=1), tags: list[str] | None = Body(None),
):
    """发布图文笔记"""
    result = await publish_service.publish_image_note(title, desc, images, tags)
    return ok(data=result)


@internal_router.post("/publish/video")
async def publish_video(
    title: str = Body(..., min_length=1), desc: str = Body(""),
    video_path: str = Body(...), tags: list[str] | None = Body(None),
):
    """发布视频笔记"""
    result = await publish_service.publish_video_note(title, desc, video_path, tags)
    return ok(data=result)
