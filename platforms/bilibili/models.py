from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

# ─── 内部数据模型（B站 API 原始结构） ─────────────────────────

class OwnerInfo(BaseModel):
    mid: int
    name: str
    face: str

class VideoStat(BaseModel):
    """三连数据——创作者最核心关注"""
    aid: int
    view: int = 0
    danmaku: int = 0
    reply: int = 0
    favorite: int = 0
    coin: int = 0
    share: int = 0
    like: int = 0
    now_rank: int = 0
    his_rank: int = 0

class SubtitleInfo(BaseModel):
    lan: str = ""
    lan_doc: str = ""
    subtitle_url: str = ""

class VideoPage(BaseModel):
    cid: int
    page: int
    part: str = ""
    duration: int = 0

class StreamInfo(BaseModel):
    quality: int
    quality_desc: str = ""
    base_url: str = ""
    backup_urls: list[str] = []
    width: int = 0
    height: int = 0
    codecs: str = ""

class AudioStream(BaseModel):
    id: int
    base_url: str = ""
    bandwidth: int = 0
    codecs: str = ""

class TagItem(BaseModel):
    tag_id: int
    tag_name: str
    cover: str = ""
    content: str = ""

class SeriesItem(BaseModel):
    number: int
    subject: str
    status: int
    name: str

# ─── FastAPI 响应模型 ────────────────────────────────────────

# ── 1. 视频摘要（列表用） ──

class BilibiliVideoResponse(BaseModel):
    bvid: str
    aid: int
    title: str
    pic: str
    duration: int
    pubdate: int
    desc: str = ""
    owner: OwnerInfo
    stat: VideoStat
    tname: str = ""

# ── 2. 视频详情（含三连+字幕） ──

class VideoDetailResponse(BaseModel):
    bvid: str
    aid: int
    title: str
    pic: str
    description: str = ""
    tname: str = ""
    duration: int
    pubdate: int
    ctime: int
    stat: VideoStat
    owner: OwnerInfo
    videos: int = 1
    pages: list[VideoPage] = []
    subtitles: list[SubtitleInfo] = []
    tags: list[TagItem] = []
    reply_count: int = 0

# ── 3. 播放地址（下载链接） ──

class PlayUrlResponse(BaseModel):
    bvid: str
    aid: int
    cid: int
    quality: int
    quality_desc: str = ""
    video_streams: list[StreamInfo] = []
    audio_streams: list[AudioStream] = []
    duration: int = 0

# ── 4. 字幕内容 ──

class SubtitleContent(BaseModel):
    from_time: float = 0
    to_time: float = 0
    content: str = ""
    sid: int = 0

class SubtitleResponse(BaseModel):
    bvid: str
    cid: int
    lan: str = ""
    lan_doc: str = ""
    lines: list[SubtitleContent] = []

# ── 5. 扫码登录 ──

class LoginQRCodeResponse(BaseModel):
    qrcode_key: str
    qrcode_url: str = Field(description="扫码 URL，用浏览器打开或用二维码生成器转成图片")
    qrcode_image: str = Field(description="二维码图片 URL（使用 api.qrserver.com 生成）")

class LoginPollResponse(BaseModel):
    """轮询扫码状态的结果"""
    status: str = Field(description="pending=等待扫码 / scanned=已扫待确认 / confirmed=登录成功 / expired=已过期")
    message: str = ""
    auth_key: str | None = Field(None, description="登录成功后的认证密钥，后续用 X-Auth-Key 头携带")
    user_info: dict | None = Field(None, description="登录成功后返回的用户信息")

# ── 6. 用户信息 ──

class UserInfoResponse(BaseModel):
    mid: int
    name: str
    face: str
    level: int = 0
    sign: str = ""
    following: int = 0
    follower: int = 0

# ── 7. 用户投稿/发布列表 ──

class UserVideoItem(BaseModel):
    """用户发布的一条视频"""
    bvid: str
    aid: int
    title: str
    pic: str = Field(description="封面图 URL")
    description: str = ""
    duration: int = Field(description="视频时长（秒）")
    pubdate: int = Field(description="发布时间（Unix 时间戳）")
    created: int = 0
    # 统计数据
    play: int = 0
    video_review: int = 0
    favorites: int = 0
    mid: int = 0
    author: str = ""
    tname: str = ""

class UserVideosResponse(BaseModel):
    mid: int
    name: str
    face: str = ""
    total: int = Field(description="总视频数")
    pn: int = Field(description="当前页码")
    ps: int = Field(description="每页数量")
    items: list[UserVideoItem]

# ── 8. 作品详情（含所有分P下载地址） ──


class PlayUrlsBatchResponse(BaseModel):
    """视频所有分P的下载地址"""
    bvid: str
    aid: int
    total: int
    pages: list[PlayUrlResponse] = []


class PopularListResponse(BaseModel):
    items: list[BilibiliVideoResponse]
    no_more: bool = False
    total: int = 0

class RelatedVideosResponse(BaseModel):
    """相关推荐"""
    items: list[BilibiliVideoResponse]


class SearchUserItem(BaseModel):
    """搜索用户结果中的单条"""
    mid: int
    uname: str = ""
    upic: str = ""
    usign: str = ""
    fans: int = 0
    videos: int = 0
    level: int = 0


class SearchUserResponse(BaseModel):
    """搜索用户结果"""
    keyword: str
    items: list[SearchUserItem] = []
    total: int = 0


class SearchResponse(BaseModel):
    keyword: str
    page: int
    pagesize: int
    num_results: int
    num_pages: int
    items: list[BilibiliVideoResponse]

class SeriesListResponse(BaseModel):
    items: list[SeriesItem]

class ErrorResponse(BaseModel):
    error: str
    detail: str | None = None
