from __future__ import annotations
from pydantic import BaseModel, Field


class ArticleListItem(BaseModel):
    """文档 2.1.3 文章列表项"""
    article_id: str = ""
    title: str = ""
    author: str = ""
    publish_time: str = ""
    article_url: str = ""
    cover_url: str = ""
    digest: str = ""


class ArticleStatsItem(BaseModel):
    """文档 2.1.4 文章详细数据"""
    article_id: str = ""
    title: str = ""
    read_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    favorite_count: int = 0
    stat_date: str = ""


class FollowerStatsResponse(BaseModel):
    """文档 2.1.1 粉丝统计"""
    total_followers: int = 0
    new_followers_today: int = 0
    unfollowed_today: int = 0
    net_growth_today: int = 0
    stat_date: str = ""


class FollowerListItem(BaseModel):
    """文档 2.1.2 粉丝列表项"""
    openid: str = ""
    nickname: str = ""
    avatar_url: str = ""
    subscribe_time: int = 0
    country: str = ""
    province: str = ""
    city: str = ""


class SearchAccountItem(BaseModel):
    fakeid: str = ""
    nickname: str = ""
    alias: str = ""
    round_head_img: str = ""
    service_type: int = 0


class ArticleDetailResponse(BaseModel):
    """增强: 文章正文采集"""
    title: str = ""
    url: str = ""
    account_name: str = ""
    author: str = ""
    publish_time: str = ""
    summary: str = ""
    content_text: str = ""
    content_blocks: list = []
    image_urls: list[str] = []


class CollectTaskResponse(BaseModel):
    """增强: 批量采集"""
    task_id: str = ""
    account_name: str = ""
    status: str = ""
    progress: str = ""
