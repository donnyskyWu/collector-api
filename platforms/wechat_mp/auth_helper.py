"""
Auth Key 认证体系（参考 wechat-article-exporter 设计）

核心思路：
- 扫码登录后，生成随机 auth_key 关联用户的 cookie/token
- 后续所有请求通过 X-Auth-Key Header 携带 auth_key
- 服务端解析 auth_key 获取 cookie，自动注入微信后台请求
- 支持多用户隔离，支持 session 过期检测
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from scraper.wechat_mp_core import read_session, safe_text, now_text

AUTH_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "auth_keys.json"
SESSION_EXPIRE_DAYS = 4  # 微信公众平台 session 有效期约 4 天


def _load_auth_db() -> dict[str, Any]:
    """加载 auth_key 数据库"""
    AUTH_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not AUTH_DB_PATH.exists():
        return {"keys": {}}
    try:
        return json.loads(AUTH_DB_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"keys": {}}


def _save_auth_db(db: dict[str, Any]) -> None:
    """保存 auth_key 数据库"""
    AUTH_DB_PATH.write_text(
        json.dumps(db, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def create_auth_key() -> str:
    """登录成功后，生成 auth_key 并关联 session（cookie+token）"""
    wechat_session = read_session()
    if not wechat_session or not wechat_session.get("token"):
        raise RuntimeError("尚未登录微信公众平台，请先扫码")

    auth_key = secrets.token_hex(16)
    now = now_text()
    expires_at = (datetime.now() + timedelta(days=SESSION_EXPIRE_DAYS)).isoformat()

    db = _load_auth_db()
    db["keys"][auth_key] = {
        "token": wechat_session["token"],
        "cookie": wechat_session["cookie"],
        "created_at": now,
        "expires_at": expires_at,
        "last_used_at": now,
    }
    _save_auth_db(db)
    return auth_key


def get_session_by_auth_key(auth_key: str) -> dict[str, str] | None:
    """根据 auth_key 获取对应的 session（cookie+token）"""
    if not auth_key:
        return None
    db = _load_auth_db()
    record = db["keys"].get(auth_key)
    if not record:
        return None

    # 检查是否过期
    expires_at = record.get("expires_at", "")
    if expires_at and expires_at < datetime.now().isoformat():
        # 过期，尝试用 wechat_mp_core 读最新的 session
        latest = read_session()
        if latest and latest.get("token") and latest.get("cookie"):
            record["token"] = latest["token"]
            record["cookie"] = latest["cookie"]
            record["expires_at"] = (datetime.now() + timedelta(days=SESSION_EXPIRE_DAYS)).isoformat()
            record["last_used_at"] = now_text()
            db["keys"][auth_key] = record
            _save_auth_db(db)
            return {"token": record["token"], "cookie": record["cookie"]}
        return None

    # 更新最后使用时间
    record["last_used_at"] = now_text()
    db["keys"][auth_key] = record
    _save_auth_db(db)

    return {"token": record["token"], "cookie": record["cookie"]}


def resolve_auth_key_from_header(auth_header: str | None) -> str | None:
    """从请求头中解析 auth_key"""
    if not auth_header:
        return None
    # 支持 Bearer 前缀和纯 key 两种格式
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    if auth_header.startswith("X-Auth-Key "):
        return auth_header[11:].strip()
    return auth_header.strip()


def list_auth_keys() -> list[dict[str, str]]:
    """列出所有有效的 auth_key（不含敏感信息）"""
    db = _load_auth_db()
    now_iso = datetime.now().isoformat()
    result = []
    for key, record in db["keys"].items():
        is_expired = record.get("expires_at", "") < now_iso
        result.append({
            "auth_key": key[:8] + "..." if not is_expired else key[:8] + "...(已过期)",
            "created_at": record.get("created_at", ""),
            "expires_at": record.get("expires_at", ""),
            "last_used_at": record.get("last_used_at", ""),
            "is_expired": is_expired,
        })
    return result


def remove_auth_key(auth_key: str) -> bool:
    """删除指定的 auth_key"""
    db = _load_auth_db()
    if auth_key in db["keys"]:
        del db["keys"][auth_key]
        _save_auth_db(db)
        return True
    return False


def cleanup_expired_keys() -> int:
    """清理过期的 auth_key"""
    db = _load_auth_db()
    now_iso = datetime.now().isoformat()
    expired = [k for k, v in db["keys"].items() if v.get("expires_at", "") < now_iso]
    for k in expired:
        del db["keys"][k]
    if expired:
        _save_auth_db(db)
    return len(expired)
