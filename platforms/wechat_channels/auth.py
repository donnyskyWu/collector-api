"""
登录相关 API — 基于原始 wechat-video-api 适配
"""
from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Body, HTTPException

from app.core.account.registry import get_registry

from .models import ApiResponse, QRCodeResponse, LoginStatusResponse, SessionInfo, now_iso
from .client import client_pool, ClientError, _SDK_AVAILABLE

logger = logging.getLogger("collector.wechat_channels.auth")
router = APIRouter(prefix="/auth", tags=["视频号-登录认证"])

_login_sessions: dict[str, dict] = {}


def _identity_field(account: dict, key: str, default: str = "") -> str:
    """安全地从 account 的 identity JSON 字段提取值"""
    raw = account.get("identity", "{}")
    try:
        identity = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        identity = {}
    return identity.get(key, default)


@router.post("/qrcode", response_model=ApiResponse[QRCodeResponse])
async def get_qrcode():
    if not _SDK_AVAILABLE:
        raise HTTPException(status_code=503, detail="wx_video_sdk 未就绪")
    tmp_id = f"tmp_{uuid.uuid4().hex[:8]}"
    client = client_pool.get(tmp_id)
    try:
        steps = client.login_steps()
        status, msg = next(steps)
        if status != "QR_CODE_READY":
            raise HTTPException(status_code=500, detail=f"获取二维码失败: {msg}")
        token = getattr(client.client, "token", "") if client.client else ""
        _login_sessions[tmp_id] = {"token": token, "steps": steps, "created_at": now_iso()}
        return ApiResponse(data=QRCodeResponse(token=token, qrcode_url=msg))
    except ClientError as e:
        client_pool.remove(tmp_id)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/status", response_model=ApiResponse[LoginStatusResponse])
async def poll_login_status(session_id: str = Body(...)):
    if session_id not in _login_sessions:
        raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
    session = _login_sessions[session_id]
    steps = session["steps"]
    try:
        status, msg = next(steps)
        if status == "SUCCESS":
            client = client_pool.get(session_id)
            c = client.client
            if c:
                cookie_str = "; ".join(f"{k}={v}" for k, v in (c.cookie or {}).items())
                registry = get_registry()
                account_id = registry.create(
                    platform="wechat_channels",
                    credential={"cookie": cookie_str},
                    identity={"finder_username": getattr(c, "finder_username", "")},
                    nickname=getattr(c, "nick_name", "") or "",
                )
                client_pool.refresh(account_id)
                client_pool.remove(session_id)
                _login_sessions.pop(session_id, None)
                return ApiResponse(data=LoginStatusResponse(status="SUCCESS", message="登录成功", account_id=account_id))
        if status in ("EXPIRED", "CANCELLED", "NO_ACCOUNT"):
            client_pool.remove(session_id)
            _login_sessions.pop(session_id, None)
            return ApiResponse(data=LoginStatusResponse(status=status, message=f"登录失败: {msg}"))
        return ApiResponse(data=LoginStatusResponse(status=status, message=msg))
    except StopIteration:
        return ApiResponse(data=LoginStatusResponse(status="UNKNOWN", message="登录流程异常结束"))


@router.post("/cookie", response_model=ApiResponse[SessionInfo])
async def login_with_cookie(cookie: str = Body(...), nickname: str = Body("")):
    if not _SDK_AVAILABLE:
        raise HTTPException(status_code=503, detail="wx_video_sdk 未就绪")
    tmp_id = f"tmp_{uuid.uuid4().hex[:12]}"
    client = client_pool.get(tmp_id)
    ok = client.init_with_cookie(cookie)
    c = client.client
    final_nickname = (nickname or (c.nick_name if c else "")) or "未知账号"
    finder_username = c.finder_username if c else ""
    if not ok or not finder_username:
        client_pool.remove(tmp_id)
        raise HTTPException(status_code=400, detail="Cookie 无效，未能获取账号信息")
    registry = get_registry()
    account_id = registry.create(
        platform="wechat_channels",
        credential={"cookie": cookie},
        identity={"finder_username": finder_username},
        nickname=final_nickname,
    )
    client_pool.refresh(account_id)
    client_pool.remove(tmp_id)
    return ApiResponse(data=SessionInfo(
        account_id=account_id, nickname=final_nickname, finder_username=finder_username,
        created_at=now_iso(), last_used_at=now_iso(), status="active",
    ))


@router.get("/sessions", response_model=ApiResponse[list[SessionInfo]])
async def list_sessions():
    registry = get_registry()
    accounts = registry.list_by_platform("wechat_channels")
    return ApiResponse(data=[SessionInfo(
        account_id=a.get("account_id", ""),
        nickname=a.get("nickname", "未知"),
        finder_username=_identity_field(a, "finder_username"),
        created_at=a.get("created_at", ""),
        last_used_at=a.get("updated_at", ""),
        status=a.get("status", "unknown"),
    ) for a in accounts])


@router.delete("/sessions/{account_id}", response_model=ApiResponse)
async def logout(account_id: str):
    registry = get_registry()
    if not registry.get(account_id):
        raise HTTPException(status_code=404, detail="账号不存在")
    registry.delete(account_id)
    client_pool.remove(account_id)
    return ApiResponse(message="已登出")
