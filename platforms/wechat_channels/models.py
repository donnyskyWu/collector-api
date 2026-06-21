from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


# ── 统一响应格式 ──────────────────────────────────────────────

class ApiResponse(BaseModel, Generic[T]):
    """统一 API 响应"""
    code: int = Field(0, description="状态码: 0=成功, 非0=错误")
    message: str = Field("ok", description="提示信息")
    data: Optional[T] = Field(None, description="响应数据")


# ── 登录相关 ──────────────────────────────────────────────────

class QRCodeResponse(BaseModel):
    """获取二维码返回"""
    session_id: str = Field("", description="登录会话ID, 轮询 /auth/status 时回传")
    token: str = Field(description="微信登录 token")
    qrcode_url: str = Field(description="二维码完整 URL")


class LoginStatusResponse(BaseModel):
    """扫码登录状态查询返回"""
    status: str = Field(description="登录状态: WAITING_SCAN/SCANNED/SUCCESS/EXPIRED/CANCELLED")
    message: str = Field(description="状态说明")
    account_id: Optional[str] = Field(None, description="登录成功后返回账号 ID")


class SessionInfo(BaseModel):
    """登录会话信息"""
    account_id: str = Field(description="账号 ID")
    nickname: str = Field(description="微信昵称")
    finder_username: str = Field(description="视频号用户名")
    created_at: str = Field(description="创建时间")
    last_used_at: str = Field(description="最后使用时间")
    status: str = Field("active", description="状态: active/circuit_break")


# ── 账号管理 ──────────────────────────────────────────────────

class AccountInfo(BaseModel):
    """账号信息"""
    id: str = Field(description="账号 ID")
    nickname: str = Field(description="账号昵称")
    finder_username: str = Field(description="视频号用户名")
    status: str = Field("active", description="状态")
    fans_count: Optional[int] = Field(None, description="粉丝数")
    created_at: str = Field(description="添加时间")
    last_used_at: str = Field(description="最后使用时间")
    circuit_break_until: Optional[str] = Field(None, description="熔断截止时间")


class AccountStats(BaseModel):
    """账号统计信息"""
    account_id: str = Field(description="账号 ID")
    nickname: str = Field(description="账号昵称")
    total_videos: int = Field(0, description="视频总数")
    total_reads: int = Field(0, description="总播放量")
    total_likes: int = Field(0, description="总点赞数")
    total_favs: int = Field(0, description="总收藏数")
    total_comments: int = Field(0, description="总评论数")
    total_forwards: int = Field(0, description="总转发数")


# ── 视频数据 ──────────────────────────────────────────────────

class VideoItem(BaseModel):
    """视频条目"""
    export_id: str = Field(description="视频 exportId")
    object_id: str = Field("", description="视频 objectId")
    title: str = Field("", description="视频标题")
    description: str = Field("", description="视频描述")
    create_time: str = Field("", description="创建时间")
    read_count: int = Field(0, description="播放量")
    like_count: int = Field(0, description="点赞数")
    fav_count: int = Field(0, description="收藏数")
    comment_count: int = Field(0, description="评论数")
    forward_count: int = Field(0, description="转发数")
    follow_count: int = Field(0, description="作品带来的涨粉数")
    full_play_rate: float = Field(0.0, description="完播率(0~1)")
    avg_play_time_sec: float = Field(0.0, description="平均播放时长(秒)")
    cover_url: Optional[str] = Field(None, description="封面图 URL")
    thumb_url: Optional[str] = Field(None, description="缩略图 URL")
    video_url: Optional[str] = Field(None, description="视频下载地址")
    duration: int = Field(0, description="视频时长(秒)")
    width: int = Field(0, description="宽")
    height: int = Field(0, description="高")
    file_size: int = Field(0, description="文件大小(字节)")


class VideoListResponse(BaseModel):
    """视频列表"""
    account_id: str = Field(description="账号 ID")
    total: int = Field(0, description="总数")
    items: list[VideoItem] = Field(default_factory=list, description="视频列表")


class VideoDetail(BaseModel):
    """单条视频详情"""
    export_id: str = Field(description="视频 exportId")
    object_id: str = Field("", description="视频 objectId")
    title: str = Field("", description="视频标题")
    description: str = Field("", description="视频描述")
    create_time: str = Field("", description="创建时间")
    read_count: int = Field(0, description="播放量")
    like_count: int = Field(0, description="点赞数")
    fav_count: int = Field(0, description="收藏数")
    comment_count: int = Field(0, description="评论数")
    forward_count: int = Field(0, description="转发数")
    follow_count: int = Field(0, description="作品带来的涨粉数")
    full_play_rate: float = Field(0.0, description="完播率(0~1)")
    avg_play_time_sec: float = Field(0.0, description="平均播放时长(秒)")
    cover_url: Optional[str] = Field(None, description="封面图 URL")
    thumb_url: Optional[str] = Field(None, description="缩略图 URL")
    video_url: Optional[str] = Field(None, description="视频下载地址")
    duration: int = Field(0, description="视频时长(秒)")
    width: int = Field(0, description="宽")
    height: int = Field(0, description="高")
    file_size: int = Field(0, description="文件大小(字节)")
    comments: list[CommentItem] = Field(default_factory=list, description="评论列表")


class CommentItem(BaseModel):
    """评论条目"""
    comment_id: str = Field(description="评论 ID")
    content: str = Field("", description="评论内容")
    nickname: str = Field("", description="用户昵称")
    create_time: str = Field("", description="评论时间")
    like_count: int = Field(0, description="点赞数")
    reply_count: int = Field(0, description="回复数")


class VideoStatsResponse(BaseModel):
    """视频统计汇总"""
    account_id: str = Field(description="账号 ID")
    total_videos: int = Field(0, description="视频总数")
    total_reads: int = Field(0, description="总播放量")
    total_likes: int = Field(0, description="总点赞数")
    total_favs: int = Field(0, description="总收藏数")
    total_comments: int = Field(0, description="总评论数")
    total_forwards: int = Field(0, description="总转发数")
    avg_reads: float = Field(0.0, description="平均播放量")
    avg_likes: float = Field(0.0, description="平均点赞数")
    max_reads: int = Field(0, description="最高播放量")
    max_likes: int = Field(0, description="最高点赞数")


# ── 直播数据 ──────────────────────────────────────────────────

class LiveItem(BaseModel):
    """单场直播记录"""
    live_id: str = Field(description="直播唯一标识")
    title: str = Field("", description="直播标题")
    description: str = Field("", description="直播描述")
    start_time: Optional[str] = Field(None, description="开播时间")
    end_time: Optional[str] = Field(None, description="结束时间(回放未提供)")
    duration: int = Field(0, description="直播时长(秒)")
    status: str = Field("finished", description="状态: scheduled/live/finished")
    cover_url: Optional[str] = Field(None, description="封面图 URL")
    object_id: Optional[str] = Field(None, description="视频号内部对象 ID")
    replay_status: int = Field(0, description="回放状态")
    is_member_live: int = Field(0, description="是否会员直播")

class LiveListResponse(BaseModel):
    """直播列表响应"""
    total: int = Field(0, description="总记录数")
    cursor: Optional[str] = Field(None, description="分页游标")
    lives: list[LiveItem] = Field(default_factory=list, description="直播列表")

class LiveDailySummary(BaseModel):
    """直播数据日汇总"""
    live_count: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日直播场次")
    audience_count: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日观众人次")
    new_follow_count: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日新增粉丝")
    hot_quota: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日热度值")
    payed_gmv: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日支付 GMV")
    payed_num: list[LiveTotalDataPoint] = Field(default_factory=list, description="每日支付人数")

class LiveTotalDataPoint(BaseModel):
    """每日数据点"""
    ts: int = Field(description="时间戳")
    value: int = Field(description="数值")

class LiveHistoryItem(BaseModel):
    """单场直播历史记录"""
    object_id: str = Field("", description="直播对象 ID")
    live_id: str = Field("", description="直播 ID")
    start_time: Optional[str] = Field(None, description="开播时间")
    duration: int = Field(0, description="直播时长(秒)")
    title: str = Field("", description="直播标题")
    view_count: int = Field(0, description="观看人次")
    like_count: int = Field(0, description="点赞数")
    comment_count: int = Field(0, description="评论数")
    share_count: int = Field(0, description="分享数")
    new_followers: int = Field(0, description="新增粉丝")
    gift_amount: float = Field(0.0, description="礼物金额")

class LiveHistoryResponse(BaseModel):
    """直播历史列表响应"""
    total_count: int = Field(0, description="总场次")
    total_duration: int = Field(0, description="总时长(秒)")
    lives: list[LiveHistoryItem] = Field(default_factory=list, description="历史直播列表")

class FansTrendItem(BaseModel):
    """粉丝来源趋势"""
    tab_type: int = Field(0, description="来源类型")
    tab_type_name: str = Field("", description="来源名称")
    add: list[int] = Field(default_factory=list, description="新增粉丝(两日)")
    reduce: list[int] = Field(default_factory=list, description="掉粉(两日)")
    net_add: list[int] = Field(default_factory=list, description="净增(两日)")
    total: list[int] = Field(default_factory=list, description="累积(两日)")

class FansTrendResponse(BaseModel):
    """粉丝趋势响应"""
    add: list[int] = Field(default_factory=list, description="新增")
    reduce: list[int] = Field(default_factory=list, description="减少")
    net_add: list[int] = Field(default_factory=list, description="净增")
    total: list[int] = Field(default_factory=list, description="总数")
    fans_data_by_tabtype: list[FansTrendItem] = Field(default_factory=list, description="按来源拆分")


class ChannelsVideoItem(BaseModel):
    video_id: str = ""
    title: str = ""
    description: str = ""
    publish_time: str = ""
    video_url: str = ""
    cover_url: str = ""
    duration: int = 0
    object_id: str = ""


class ChannelsVideoStats(BaseModel):
    video_id: str = ""
    title: str = ""
    play_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    favorite_count: int = 0
    stat_date: str = ""


class ChannelsLiveItem(BaseModel):
    live_id: str = ""
    title: str = ""
    description: str = ""
    create_time: str = ""
    start_time: str = ""
    end_time: str = ""
    live_url: str = ""
    status: str = "finished"
    cover_url: str = ""


class ChannelsLiveStats(BaseModel):
    live_id: str = ""
    title: str = ""
    view_count: int = 0
    peak_online: int = 0
    total_interactions: int = 0
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    new_followers: int = 0
    total_gift_amount: float = 0.0
    avg_watch_duration: int = 0
    stat_date: str = ""


class ChannelsFollowerStats(BaseModel):
    total_followers: int = 0
    new_followers_today: int = 0
    unfollowed_today: int = 0
    net_growth_today: int = 0
    stat_date: str = ""


# ── 辅助函数 ──────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
