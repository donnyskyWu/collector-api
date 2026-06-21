"""统一 QR 扫码路由

/api/v1/auth — 跨平台扫码登录
POST /qrcode → 获取二维码 base64
GET  /poll   → 轮询直到登录成功
DELETE /qrcode → 取消
"""

from __future__ import annotations
import re
from fastapi import APIRouter, Query

from app.core.qr_manager import get_qr_manager
from app.models.common import ok, QrCodeRequest

router = APIRouter(prefix="/api/v1/auth", tags=["扫码登录"])

# session_id 校验: uuid4 hex 32 字符 (防 DoS / 路径注入)
_SESSION_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def _validate_session_id(session_id: str) -> str:
    if not session_id or not _SESSION_ID_RE.match(session_id):
        from app.core.exceptions import ParamError
        raise ParamError("session_id 格式无效")
    return session_id


@router.post("/qrcode")
async def start_qrcode(body: QrCodeRequest):
    mgr = get_qr_manager()
    result = await mgr.start(body.platform)
    return ok(data=result)


@router.get("/poll")
async def poll_qrcode(session_id: str = Query(..., description="QR 会话 ID (32 位 hex)")):
    _validate_session_id(session_id)
    mgr = get_qr_manager()
    result = await mgr.poll(session_id)
    return ok(data=result)


@router.delete("/qrcode")
async def cancel_qrcode(session_id: str = Query(..., description="QR 会话 ID (32 位 hex)")):
    _validate_session_id(session_id)
    mgr = get_qr_manager()
    deleted = await mgr.cancel(session_id)
    return ok(data={"session_id": session_id, "cancelled": deleted})
