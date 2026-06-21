"""
B站 Cookie / 会话管理

扫码登录成功后将 Cookie 存储到本地文件，
通过 auth_key 机制管理多会话。
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SESSION_PATH = DATA_DIR / "bilibili_session.json"
AUTH_DB_PATH = DATA_DIR / "bilibili_auth_keys.json"
SESSION_EXPIRE_DAYS = 7


def _ensure_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    return datetime.now().isoformat()


# ─── Cookie 存储 ─────────────────────────────────────────────

def save_cookie(cookie_str: str, user_info: dict | None = None) -> dict:
    """保存扫码登录后的 Cookie 到本地 + 同步写入 Registry"""
    _ensure_dir()
    session = {
        "cookie": cookie_str,
        "user_info": user_info or {},
        "saved_at": _now(),
    }
    SESSION_PATH.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    _sync_to_registry("bilibili", {"cookie": cookie_str}, user_info or {})
    return session


def read_cookie() -> dict[str, str] | None:
    """读取已存储的 Cookie"""
    if not SESSION_PATH.exists():
        return None
    try:
        data = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
        cookie = data.get("cookie", "")
        if not cookie:
            return None
        return {"cookie": cookie, "user_info": data.get("user_info", {})}
    except Exception:
        return None


def clear_cookie():
    """清除本地 Cookie"""
    if SESSION_PATH.exists():
        SESSION_PATH.unlink()


def get_cookie_string() -> str:
    """获取纯文本 Cookie 字符串"""
    session = read_cookie()
    if session:
        return session.get("cookie", "")
    return ""


# ─── Auth Key 管理（多会话支持） ──────────────────────────────

def _load_auth_db() -> dict[str, Any]:
    _ensure_dir()
    if not AUTH_DB_PATH.exists():
        return {"keys": {}}
    try:
        return json.loads(AUTH_DB_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"keys": {}}


def _save_auth_db(db: dict[str, Any]):
    AUTH_DB_PATH.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")


def create_auth_key(cookie_str: str, user_info: dict | None = None) -> str:
    """登录成功后生成 auth_key，关联 Cookie + 同步写入 Registry"""
    auth_key = secrets.token_hex(16)
    expires_at = (datetime.now() + timedelta(days=SESSION_EXPIRE_DAYS)).isoformat()
    db = _load_auth_db()
    db["keys"][auth_key] = {
        "cookie": cookie_str,
        "user_info": user_info or {},
        "created_at": _now(),
        "expires_at": expires_at,
        "last_used_at": _now(),
    }
    _save_auth_db(db)
    _sync_to_registry("bilibili", {"cookie": cookie_str}, user_info or {})
    return auth_key


def _sync_to_registry(platform: str, credential: dict, identity: dict):
    """将凭证同步写入统一账号 Registry（幂等，按 cookie 去重）"""
    try:
        from app.core.account.registry import get_registry
        reg = get_registry()
        for acct in reg.list_by_platform(platform):
            cred = reg.get_credential(acct["account_id"])
            if cred and cred.get("cookie") == credential.get("cookie"):
                return  # 已存在相同 cookie 的账号，跳过
        nickname = identity.get("uname", identity.get("nickname", "")) or platform
        reg.create(platform, credential, identity=identity, nickname=nickname)
    except Exception:
        pass  # Registry 同步失败不影响主流程


def get_cookie_by_auth_key(auth_key: str) -> str | None:
    """根据 auth_key 获取 Cookie"""
    if not auth_key:
        return None
    db = _load_auth_db()
    record = db["keys"].get(auth_key)
    if not record:
        return None
    expires_at = record.get("expires_at", "")
    if expires_at and expires_at < _now():
        return None
    record["last_used_at"] = _now()
    db["keys"][auth_key] = record
    _save_auth_db(db)
    return record.get("cookie", "")
