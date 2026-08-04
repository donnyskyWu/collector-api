from __future__ import annotations
import time as _time
import json
from typing import Any, Generic, Literal, TypeVar
from pydantic import BaseModel, Field, field_validator

T = TypeVar("T")

# 支持的平台枚举
PLATFORMS = ("wechat_mp", "bilibili", "kuaishou", "xiaohongshu",
             "douyin", "wechat_channels")

# 输入大小限制（防御 DoS）
MAX_CREDENTIAL_SIZE = 64 * 1024   # 64KB
MAX_IDENTITY_SIZE = 16 * 1024     # 16KB
MAX_NICKNAME_LEN = 64


class ApiResponse(BaseModel, Generic[T]):
    code: int = 0
    message: str = "success"
    data: T | None = None
    request_id: str = ""
    timestamp: int = 0


class CursorPage(BaseModel):
    total: int = 0
    cursor: str = ""
    has_more: bool = False


class OffsetPage(BaseModel):
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 0


# ─── 公共响应辅助 ────────────────────────────────────────

def ok(data: Any = None, message: str = "success") -> dict:
    # P1-4: 从 contextvars 读 rid
    from app.core.context import get_request_id
    return {
        "code": 0, "message": message, "data": data,
        "request_id": get_request_id(), "timestamp": int(_time.time() * 1000),
    }


# ─── 请求体 ─────────────────────────────────────

class AccountImportRequest(BaseModel):
    platform: Literal[
        "wechat_mp", "bilibili", "kuaishou", "kuaishou_front", "xiaohongshu",
        "douyin", "wechat_channels",
    ]
    credential: dict
    nickname: str = Field(default="", max_length=MAX_NICKNAME_LEN)
    identity: dict | None = None

    @field_validator("credential")
    @classmethod
    def _validate_credential_size(cls, v: dict) -> dict:
        # 用序列化后的字节数（更准确）
        if len(json.dumps(v, ensure_ascii=False)) > MAX_CREDENTIAL_SIZE:
            raise ValueError(f"credential 序列化后超过 {MAX_CREDENTIAL_SIZE} bytes")
        return v

    @field_validator("identity")
    @classmethod
    def _validate_identity_size(cls, v):
        if v is None:
            return v
        if len(json.dumps(v, ensure_ascii=False)) > MAX_IDENTITY_SIZE:
            raise ValueError(f"identity 序列化后超过 {MAX_IDENTITY_SIZE} bytes")
        return v


class AccountBatchImportItem(AccountImportRequest):
    """批量导入项（与单条相同 schema）"""


class AccountBatchImportRequest(BaseModel):
    items: list[AccountBatchImportItem]

    @field_validator("items")
    @classmethod
    def _validate_batch_size(cls, v: list) -> list:
        from app.config import settings
        max_size = settings.ACCOUNT_BATCH_IMPORT_MAX
        if max_size and len(v) > max_size:
            raise ValueError(f"批量导入最多 {max_size} 条, 当前 {len(v)}")
        if not v:
            raise ValueError("items 不能为空")
        return v


class AccountImportCookieRequest(BaseModel):
    """单个 cookie 字符串导入 — 用于用户从浏览器 F12 复制的快捷路径

    支持所有主流平台：抖音/快手/小红书/B站/视频号。
    """
    platform: Literal[
        "douyin", "douyin_front", "kuaishou", "kuaishou_front",
        "xiaohongshu", "bilibili", "wechat_channels",
    ]
    cookie: str = Field(..., min_length=1, max_length=16384,
                        description="浏览器 F12 → Application → Cookies 复制的 'k=v; k2=v2' 字符串")
    nickname: str = Field(default="", max_length=64)


class QrCodeRequest(BaseModel):
    platform: Literal[
        "wechat_mp", "bilibili", "kuaishou", "kuaishou_front", "xiaohongshu",
        "xiaohongshu_cp", "douyin", "douyin_front", "wechat_channels",
    ]
