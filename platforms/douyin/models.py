"""请求/响应 Pydantic 模型"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ─── 通用响应 ───────────────────────────────────────────────
class ApiResponse(BaseModel):
    code: int = 200
    message: str = "ok"
    data: Any = None


class ErrorResponse(BaseModel):
    code: int = 400
    message: str = "error"
    detail: str = ""


# ─── Cookie 登录 ─────────────────────────────────────────────
class CookieLoginRequest(BaseModel):
    cookie: str = Field(..., description="抖音 Cookie（从浏览器复制）")
    nickname: str = Field("", description="账号昵称（可选）")


class CookieLoginResponse(BaseModel):
    account_id: str
    nickname: str = ""
    sec_uid: str = ""
    status: str = "active"


# ─── 账号信息 ────────────────────────────────────────────────
class AccountInfo(BaseModel):
    id: str
    nickname: str = ""
    sec_uid: str = ""
    status: str = "active"
    cookie_preview: str = ""
    created_at: str = ""
    last_used_at: str = ""
    circuit_break_until: str | None = None
    proxy_id: str = ""


class AccountDetail(BaseModel):
    id: str
    nickname: str = ""
    sec_uid: str = ""
    status: str = "active"
    created_at: str = ""
    updated_at: str = ""
    expires_at: str = ""
    proxy_id: str = ""


class AccountUpdateRequest(BaseModel):
    nickname: str | None = None
    proxy_id: str | None = None


class RefreshCookieRequest(BaseModel):
    cookie: str = Field(..., description="新的 Cookie")


# ─── 视频数据 ────────────────────────────────────────────────
class VideoItem(BaseModel):
    aweme_id: str = ""
    title: str = ""
    create_time: int = 0
    duration: int = 0
    cover: str = ""
    play_count: int = 0
    digg_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    collect_count: int = 0
    download_url: str = ""


class VideoListResponse(BaseModel):
    account_id: str
    total: int = 0
    has_more: bool = False
    max_cursor: int = 0
    items: list[VideoItem] = []


class VideoStatsResponse(BaseModel):
    total_videos: int = 0
    total_plays: int = 0
    total_likes: int = 0
    total_comments: int = 0
    total_shares: int = 0
    total_collects: int = 0
    avg_plays: float = 0.0
    avg_likes: float = 0.0


# ─── 粉丝数据 ────────────────────────────────────────────────
class FollowerItem(BaseModel):
    sec_uid: str = ""
    nickname: str = ""
    avatar: str = ""
    follower_count: int = 0
    following_count: int = 0
    total_favorited: int = 0
    signature: str = ""


class FollowerListResponse(BaseModel):
    account_id: str
    total: int = 0
    has_more: bool = False
    items: list[FollowerItem] = []


# ─── 用户资料 ────────────────────────────────────────────────
class UserProfile(BaseModel):
    nickname: str = ""
    sec_uid: str = ""
    avatar: str = ""
    follower_count: int = 0
    following_count: int = 0
    total_favorited: int = 0
    aweme_count: int = 0
    signature: str = ""
    ip_location: str = ""


# ─── 系统 ────────────────────────────────────────────────────
class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "1.0.0"
    accounts: dict = {}
    guardian: dict = {}


# ─── API 规范文档对齐模型 ────────────────────────────────

class VideoListSpecItem(BaseModel):
    """文档 2.3.3 视频列表项"""
    video_id: str = ""
    title: str = ""
    description: str = ""
    publish_time: str = ""
    video_url: str = ""
    cover_url: str = ""
    duration: int = 0
    item_id: str = ""
    play_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    collect_count: int = 0


class VideoStatsSpecItem(BaseModel):
    """文档 2.3.4 视频详细数据"""
    video_id: str = ""
    title: str = ""
    play_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    collect_count: int = 0
    stat_date: str = ""


class FollowerStatsResponse(BaseModel):
    """文档 2.3.1 粉丝统计(受限)"""
    total_followers: int = 0
    new_followers_today: int = 0
    unfollowed_today: int = 0
    net_growth_today: int = 0
    stat_date: str = ""


class FollowerListSpecItem(BaseModel):
    """文档 2.3.2 粉丝列表项"""
    follower_id: str = ""
    nickname: str = ""
    avatar_url: str = ""
    open_id: str = ""
    follow_time: int = 0


class ParseVideoResponse(BaseModel):
    """文档 3.2.1 解析抖音视频"""
    video_id: str = ""
    item_id: str = ""
    title: str = ""
    description: str = ""
    author_name: str = ""
    author_id: str = ""
    author_douyin_id: str = ""
    publish_time: str = ""
    video_url: str = ""
    cover_url: str = ""
    duration: int = 0
    music_title: str = ""


class VideoDownloadResponse(BaseModel):
    """文档 3.2.2 视频下载地址"""
    video_id: str = ""
    item_id: str = ""
    download_url: str = ""
    download_url_hd: str = ""
    file_size: int = 0
    duration: int = 0
    resolution: str = ""
    format: str = "mp4"
    expires_at: str = ""
