from __future__ import annotations
from typing import Any
from pydantic import BaseModel, Field


class KuaishouVideoItem(BaseModel):
    photo_id: str = ""
    title: str = ""
    description: str = ""
    author_name: str = ""
    author_id: str = ""
    publish_time: str = ""
    video_url: str = ""
    cover_url: str = ""
    duration: int = 0
    play_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    collect_count: int = 0


class KuaishouVideoDownload(BaseModel):
    photo_id: str = ""
    download_url: str = ""
    download_url_hd: str = ""
    file_size: int = 0
    duration: int = 0
    resolution: str = ""
    format: str = "mp4"
    expires_at: str = ""


class KuaishouFollowerStats(BaseModel):
    total_followers: int = 0
    new_followers_today: int = 0
    unfollowed_today: int = 0
    net_growth_today: int = 0
    stat_date: str = ""


class KuaishouVideoStats(BaseModel):
    video_id: str = ""
    title: str = ""
    play_count: int = 0
    like_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    collect_count: int = 0
    stat_date: str = ""
