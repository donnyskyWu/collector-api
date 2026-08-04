"""小红书数据采集 API"""

from __future__ import annotations
import time as time_module
import logging
from fastapi import APIRouter, Query, Body

from app.core.exceptions import NotFoundError
from app.models.common import ok
from . import auth_service, user_service, search_service, note_service, download_service, interact_service, publish_service
from .client import _parse_count
from .session import GUEST_SESSION_MESSAGE
from .models import (
    SearchRequest, SearchUserRequest, DownloadRequest,
)

logger = logging.getLogger("collector.xiaohongshu")
internal_router = APIRouter(prefix="/api/v1/internal/xiaohongshu", tags=["小红书"])


def _pick_field(source: dict, *keys: str):
    """取第一个 present 的字段；0 视为有效值（区别于 `or` 链）。"""
    for key in keys:
        if key in source:
            value = source[key]
            if value is not None:
                return value
    return None


def _normalize_follower_count(info: dict) -> int | None:
    raw = _pick_field(
        info,
        "followers",
        "fans",
        "fans_count",
        "follower_count",
        "total_followers",
    )
    if raw is None:
        return None
    return _parse_count(raw)


def _ensure_logged_in_self_info(info: dict | None) -> dict:
    if not info or not info.get("user_id"):
        raise NotFoundError(
            "未登录或无法获取自己账号资料。"
            "请在 M4 粘贴含 web_session 与 a1 的 Cookie 并同步凭证。"
        )
    if info.get("guest"):
        raise NotFoundError(GUEST_SESSION_MESSAGE)
    return info


# ─── 文档对齐采集端点 ───

@internal_router.get("/follower-stats",
                     summary="小红书粉丝统计",
                     description="返回当前登录账号粉丝数，须先 import 或扫码登录。")
async def follower_stats(account_id: str = Query(..., description="Collector 账号 ID")):
    info = _ensure_logged_in_self_info(await user_service.get_self_info(account_id))
    fans = _normalize_follower_count(info)
    return ok(data={
        "account_id": account_id or info.get("user_id", ""),
        "user_id": info.get("user_id"),
        "total_followers": fans,
        "fans_count": fans,
        "follower_count": fans,
        "nickname": info.get("nickname"),
    })


@internal_router.get("/video-list",
                     summary="小红书笔记列表",
                     description="返回当前登录账号发布的笔记列表。")
async def video_list(
    account_id: str = Query(..., description="Collector 账号 ID"),
    cursor: str = Query("", description="分页游标"),
    page_size: int = Query(20, ge=1, le=50, description="每页数量"),
):
    info = _ensure_logged_in_self_info(await user_service.get_self_info(account_id))
    result = await user_service.get_user_notes(account_id, info["user_id"], cursor)
    if result.get("error"):
        raise NotFoundError(str(result["error"]))
    notes = result.get("notes", [])
    if page_size and len(notes) > page_size:
        notes = notes[:page_size]
    return ok(data={
        "account_id": account_id or info.get("user_id", ""),
        "user_id": info.get("user_id"),
        "total": result.get("total", len(notes)),
        "has_more": result.get("has_more", False),
        "cursor": result.get("cursor", ""),
        "notes": notes,
    })


@internal_router.get("/video-stats",
                     summary="小红书笔记详情/互动数据",
                     description="获取单条笔记详情，需提供 note_id 与 xsec_token。")
async def video_stats(
    account_id: str = Query(..., description="Collector 账号 ID"),
    note_id: str = Query(..., description="笔记 ID"),
    xsec_token: str = Query(..., description="xsec_token"),
):
    from . import note_service
    detail = await note_service.get_note_detail(account_id, note_id, xsec_token)
    if not detail:
        raise NotFoundError("笔记未找到或无法访问")
    return ok(data={
        "account_id": account_id,
        "note_id": note_id,
        "title": detail.get("title") or detail.get("display_title"),
        "desc": detail.get("desc") or detail.get("description"),
        "liked_count": detail.get("liked_count") or detail.get("like_count"),
        "collected_count": detail.get("collected_count") or detail.get("collect_count"),
        "comment_count": detail.get("comment_count"),
        "share_count": detail.get("share_count"),
    })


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
    """直接设置 Cookie 登录（本地调试；生产请走 /api/v1/accounts/import）。"""
    from .session import parse_cookie_str, validate_cookie, missing_cookie_message, probe_self
    from .cookie_manager import cookie_manager

    missing = validate_cookie(cookie_str)
    if missing:
        from app.core.exceptions import ParamError
        raise ParamError(missing_cookie_message(missing))

    cookies, cookie_dict = parse_cookie_str(cookie_str)
    cookie_manager.save(cookies, cookie_str)

    # 若 Registry 中已有同 Cookie 账号则探活并回填 user_id
    from app.core.account.registry import get_registry
    reg = get_registry()
    matched_id = None
    for acct in reg.list_by_platform("xiaohongshu"):
        cred = reg.get_credential(acct["account_id"]) or {}
        if cred.get("cookie") == cookie_str:
            matched_id = acct["account_id"]
            break
    user_id = None
    nickname = None
    if matched_id:
        self_info = await probe_self(matched_id, cookie_str)
        if self_info:
            user_id = self_info.get("user_id")
            nickname = self_info.get("nickname")
    return ok(data={"logged_in": True, "nickname": nickname, "user_id": user_id})


# ─── 用户 ───

@internal_router.get("/user/me",
                     summary="自己账号资料 (user_id/粉丝数/关注数)",
                     description="返回当前登录账号的 user_id、昵称、粉丝数、关注数等。需先登录。")
async def get_my_info(account_id: str = Query(..., description="Collector 账号 ID")):
    info = _ensure_logged_in_self_info(await user_service.get_self_info(account_id))
    return ok(data=info)


@internal_router.get("/user/{user_id}")
async def get_user_info(user_id: str, account_id: str = Query(..., description="Collector 账号 ID")):
    """获取用户主页信息"""
    info = await user_service.get_user_info(account_id, user_id)
    if not info:
        raise NotFoundError("用户未找到或无法访问")
    return ok(data=info)


@internal_router.get("/user/{user_id}/notes")
async def get_user_notes(
    user_id: str,
    account_id: str = Query(..., description="Collector 账号 ID"),
    cursor: str = Query("", description="分页游标"),
):
    """获取用户发布的笔记列表"""
    result = await user_service.get_user_notes(account_id, user_id, cursor)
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
async def get_note(note_id: str, xsec_token: str = Query(..., description="xsec_token 参数"),
                   account_id: str = Query(..., description="Collector 账号 ID")):
    """获取笔记详情"""
    detail = await note_service.get_note_detail(account_id, note_id, xsec_token)
    if not detail:
        raise NotFoundError("笔记未找到或无法访问")
    return ok(data=detail)


@internal_router.get("/note/{note_id}/comments")
async def get_comments(note_id: str, xsec_token: str = Query(..., description="xsec_token 参数"),
                       account_id: str = Query(..., description="Collector 账号 ID")):
    """获取笔记评论"""
    result = await note_service.get_note_comments(account_id, note_id, xsec_token)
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
