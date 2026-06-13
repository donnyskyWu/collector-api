"""企业微信留桩端点"""
from fastapi import APIRouter
from app.core.exceptions import NotImplementedError

router = APIRouter(prefix="/api/v1/internal/wecom", tags=["企业微信"], deprecated=True)

@router.get("/customer-list", summary="[未实现] 企业微信客户列表")
async def wecom_customer_list():
    raise NotImplementedError("企业微信模块未实现")
