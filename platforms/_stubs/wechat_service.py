"""服务号留桩端点"""
from fastapi import APIRouter
from app.core.exceptions import NotImplementedError

router = APIRouter(prefix="/api/v1/internal/wechat-service", tags=["服务号"], deprecated=True)

@router.get("/follower-stats", summary="[未实现] 服务号粉丝统计")
async def svc_follower_stats():
    raise NotImplementedError("服务号模块未实现")

@router.get("/follower-list", summary="[未实现] 服务号粉丝列表")
async def svc_follower_list():
    raise NotImplementedError("服务号模块未实现")

@router.get("/article-list", summary="[未实现] 服务号文章列表")
async def svc_article_list():
    raise NotImplementedError("服务号模块未实现")

@router.get("/article-stats", summary="[未实现] 服务号文章详情")
async def svc_article_stats():
    raise NotImplementedError("服务号模块未实现")
