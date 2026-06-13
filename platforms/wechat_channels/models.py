from __future__ import annotations
from pydantic import BaseModel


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
