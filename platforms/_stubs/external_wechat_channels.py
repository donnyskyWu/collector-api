"""外部视频号留桩端点"""
from fastapi import APIRouter
from app.core.exceptions import NotImplementedError

router = APIRouter(prefix="/api/v1/external/wechat-channels", tags=["外部视频号"], deprecated=True)

@router.get("/follower-stats", summary="[未实现] 外部视频号粉丝统计")
async def ext_channels_follower_stats():
    raise NotImplementedError("外部视频号搜索模块未实现")

@router.get("/search-video", summary="[未实现] 外部视频号视频搜索")
async def ext_channels_search_video():
    raise NotImplementedError("外部视频号搜索模块未实现")
