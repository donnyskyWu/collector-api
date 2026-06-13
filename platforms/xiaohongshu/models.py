"""Pydantic 请求/响应模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


# ── 通用响应 ──

class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "1.0.0"


class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None


# ── 登录 ──

class LoginResponse(BaseModel):
    qrcode_base64: str = Field(description="登录二维码 base64")
    session_id: str = Field(description="会话 ID，用于轮询登录结果")


class LoginStatusResponse(BaseModel):
    logged_in: bool
    nickname: str | None = None
    avatar: str | None = None


# ── 搜索 ──

class SearchRequest(BaseModel):
    keyword: str = Field(..., min_length=1, description="搜索关键词")
    sort: str = Field(default="general", description="排序: general / popularity_descending / time_descending / comment_descending / collect_descending")
    page: int = Field(default=1, ge=1, description="页码")
    note_type: int = Field(default=0, ge=0, le=2, description="笔记类型: 0=不限, 1=视频, 2=图文")
    time_range: int = Field(default=0, ge=0, le=3, description="时间范围: 0=不限, 1=一天内, 2=一周内, 3=半年内")


class NoteSummary(BaseModel):
    note_id: str
    title: str
    type: str = ""  # "video" | "normal"
    desc: str = ""
    cover: str | None = None
    author_id: str | None = None
    author_name: str | None = None
    likes: int | None = None
    xsec_token: str | None = None


class SearchResponse(BaseModel):
    notes: list[NoteSummary]
    total: int = 0
    keyword: str


# ── 搜索用户 ──

class SearchUserRequest(BaseModel):
    keyword: str = Field(..., min_length=1, description="搜索关键词")
    page: int = Field(default=1, ge=1, description="页码")


class UserSummary(BaseModel):
    user_id: str
    nickname: str
    avatar: str | None = None
    desc: str | None = None
    followers: int = 0
    notes: int = 0


class SearchUserResponse(BaseModel):
    users: list[UserSummary]
    total: int = 0
    keyword: str


# ── 笔记详情 ──

class NoteRequest(BaseModel):
    note_id: str = Field(..., description="笔记 ID")
    xsec_token: str = Field(..., description="xsec_token 参数")


class NoteDetailResponse(BaseModel):
    note_id: str
    title: str
    desc: str
    type: str = ""  # "video" | "normal"
    images: list[str] = []
    video_url: str | None = None
    author_id: str
    author_name: str
    author_avatar: str | None = None
    likes: int = 0
    collects: int = 0
    comments_count: int = 0
    tags: list[str] = []


# ── 评论 ──

class CommentItem(BaseModel):
    comment_id: str
    user_name: str
    content: str
    likes: int = 0
    create_time: str | int | None = None
    replies: list[CommentItem] = []  # 二级评论


class CommentsResponse(BaseModel):
    note_id: str
    comments: list[CommentItem]
    total: int = 0


# ── 下载 ──

class DownloadRequest(BaseModel):
    note_url: str = Field(..., description="小红书笔记完整 URL")


class DownloadResponse(BaseModel):
    files: list[dict] = Field(description="下载文件列表: [{url, filename, type}]")


# ── 用户 ──

class UserInfoResponse(BaseModel):
    user_id: str
    nickname: str
    avatar: str | None = None
    desc: str | None = None
    followers: int = 0
    following: int = 0
    notes: int = 0


class UserNoteItem(BaseModel):
    note_id: str
    title: str
    type: str = ""  # "video" | "normal"
    cover: str | None = None
    url: str


class UserNotesResponse(BaseModel):
    user_id: str
    notes: list[UserNoteItem]
    total: int = 0
    has_more: bool = False
    cursor: str = ""
