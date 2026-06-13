from fastapi import APIRouter

from platforms.douyin import internal_router as douyin_internal, external_router as douyin_external
from platforms.bilibili import router as bilibili_router
from platforms.kuaishou import internal_router as kuaishou_internal, external_router as kuaishou_external
from platforms.douyin_live import internal_router as douyin_live_router
from platforms.wechat_channels import internal_router as wechat_channels_router
from platforms.wechat_mp import internal_router as wechat_mp_router

root_router = APIRouter()

root_router.include_router(douyin_internal)
root_router.include_router(douyin_external)
root_router.include_router(bilibili_router)
root_router.include_router(kuaishou_internal)
root_router.include_router(kuaishou_external)
root_router.include_router(douyin_live_router)
root_router.include_router(wechat_channels_router)
root_router.include_router(wechat_mp_router)
