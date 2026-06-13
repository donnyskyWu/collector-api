
from __future__ import annotations
from typing import Any, Generic, Optional, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")

class ApiResponse(BaseModel, Generic[T]):
    code: int = Field(0, description="状态码")
    message: str = Field("success", description="提示信息")
    data: Optional[T] = Field(None, description="响应数据")
    request_id: str = Field("", description="请求追踪ID")
    timestamp: int = Field(0, description="服务器时间戳")

class DouyinLiveItem(BaseModel):
    live_id: str = Field("", description="直播唯一标识")
    title: str = Field("", description="直播标题")
    start_time: Optional[str] = Field(None, description="开播时间")
    end_time: Optional[str] = Field(None, description="关播时间")
    duration: str = Field("", description="直播时长")
    status: str = Field("finished", description="直播状态")
    cover_url: Optional[str] = Field(None, description="封面图")
    live_url: Optional[str] = Field(None, description="直播间地址")

class DouyinLiveListResponse(BaseModel):
    total: int = Field(0, description="总记录数")
    cursor: Optional[str] = Field(None, description="分页游标")
    lives: list[DouyinLiveItem] = Field(default_factory=list, description="直播列表")

class DouyinLiveStats(BaseModel):
    live_id: str = Field("", description="直播ID")
    title: str = Field("", description="直播标题")
    start_time: Optional[str] = Field(None, description="开播时间")
    end_time: Optional[str] = Field(None, description="关播时间")
    duration: str = Field("", description="直播时长")
    view_count: int = Field(0, description="总观看人次")
    peak_online: int = Field(0, description="最高同时在线人数")
    avg_online: int = Field(0, description="平均在线人数")
    like_count: int = Field(0, description="点赞数")
    comment_count: int = Field(0, description="评论数")
    share_count: int = Field(0, description="分享数")
    new_followers: int = Field(0, description="新增粉丝数")
    total_gift_amount: float = Field(0.0, description="礼物总收入(音浪)")
    avg_watch_duration: float = Field(0.0, description="人均观看时长(分钟)")
    fans_group_count: int = Field(0, description="加粉丝团人数")
    gift_users_count: int = Field(0, description="送礼人数")
    expose_count: str = Field("", description="曝光人数")
    entry_rate: str = Field("", description="进房率%")
    gift_rate: str = Field("", description="送礼率%")
    income: int = Field(0, description="预计本场收入(元)")
    stat_date: Optional[str] = Field(None, description="统计日期")
