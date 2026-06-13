from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class LoginResponse(BaseModel):
    status: str = Field(description="登录状态: logged_in / need_login / logging_in")
    message: str = Field(description="提示信息")
    session_token: str | None = Field(None, description="会话标识")


class LoginStatusResponse(BaseModel):
    logged_in: bool = Field(description="是否已登录")
    session_token: str | None = Field(None, description="会话标识")
    expired_at: str | None = Field(None, description="过期时间")


class CollectRequest(BaseModel):
    account_name: str = Field(description="公众号名称", examples=["人民日报"])
    limit: int | None = Field(None, description="采集数量上限，不传则全部采集")
    days: int | None = Field(None, description="最近 N 天，不传则不限制")


class ArticleItem(BaseModel):
    index: int = Field(description="序号")
    title: str = Field(description="标题")
    url: str = Field(description="原文链接")
    publish_time: str = Field(description="发布时间")
    path: str = Field(description="本地路径标识")


class ArticleDetail(BaseModel):
    title: str = Field(description="标题")
    url: str = Field(description="原文链接")
    account_name: str = Field(description="公众号名称")
    author: str = Field(description="作者")
    publish_time: str = Field(description="发布时间")
    summary: str = Field(description="摘要")
    content_text: str = Field(description="正文纯文本")
    content_blocks: list[dict[str, str]] = Field(default_factory=list, description="正文结构化块")
    image_urls: list[str] = Field(default_factory=list, description="图片链接列表")


class CollectTaskResponse(BaseModel):
    task_id: str = Field(description="任务标识")
    account_name: str = Field(description="公众号名称")
    status: str = Field(description="任务状态: running / completed / failed")
    progress: str = Field(description="进度描述")


class TaskStatusResponse(BaseModel):
    task_id: str = Field(description="任务标识")
    account_name: str = Field(description="公众号名称")
    status: str = Field(description="任务状态")
    total: int = Field(0, description="总数")
    progress: str | None = Field(None, description="进度描述")
    skipped: int = Field(0, description="跳过数（已存在）")
    success: int = Field(0, description="成功数")
    failure: int = Field(0, description="失败数")
    started_at: str | None = Field(None, description="开始时间")
    finished_at: str | None = Field(None, description="完成时间")
    error: str | None = Field(None, description="错误信息")
    articles: list[ArticleItem] = Field(default_factory=list, description="文章列表")


class SearchRequest(BaseModel):
    keyword: str = Field(description="搜索关键词")
    page: int = Field(1, ge=1, description="页码")


class SearchResult(BaseModel):
    keyword: str = Field(description="搜索关键词")
    total: int = Field(0, description="结果数")
    page: int = Field(1, description="页码")
    articles: list[ArticleDetail] = Field(default_factory=list, description="文章列表")


class ErrorResponse(BaseModel):
    error: str = Field(description="错误信息")
    detail: str | None = Field(None, description="详细错误")

# ─── 搜索与下载模型（v2 增强） ───────────────────────────────

class AccountInfo(BaseModel):
    """公众号信息"""
    fakeid: str = Field(description="公众号 fakeid")
    nickname: str = Field(description="公众号名称")
    alias: str = Field(description="公众号别名/微信号")
    round_head_img: str | None = Field(None, description="头像 URL")
    service_type: int = Field(0, description="公众号类型")


class AccountSearchResponse(BaseModel):
    """搜索公众号结果"""
    keyword: str = Field(description="搜索关键词")
    total: int = Field(0, description="结果总数")
    accounts: list[AccountInfo] = Field(default_factory=list, description="搜索结果列表")


class ArticleListResponse(BaseModel):
    """公众号文章列表（直接来自 appmsg 接口）"""
    fakeid: str = Field(description="公众号 fakeid")
    total: int = Field(0, description="文章总数")
    begin: int = Field(0, description="起始位置")
    articles: list[dict[str, Any]] = Field(default_factory=list, description="文章列表")
    has_more: bool = Field(False, description="是否还有更多")


class DownloadResponse(BaseModel):
    """下载单篇文章结果"""
    url: str = Field(description="文章 URL")
    title: str = Field(description="标题")
    author: str = Field(description="作者")
    publish_time: str = Field(description="发布时间")
    summary: str = Field(description="摘要")
    content_text: str = Field(description="正文纯文本")
    content_blocks: list[dict[str, str]] = Field(default_factory=list, description="正文结构化块")
    image_urls: list[str] = Field(default_factory=list, description="图片列表")
    success: bool = Field(True, description="是否成功")
    error: str | None = Field(None, description="错误信息")
