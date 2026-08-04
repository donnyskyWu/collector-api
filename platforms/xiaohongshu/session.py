"""小红书账号会话：从 Registry 加载 Cookie、校验字段、探活并持久化 user_id。"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.core.account.registry import get_registry
from app.core.exceptions import NotFoundError, ParamError

from .client import XHSClient

logger = logging.getLogger("collector.xiaohongshu.session")

GUEST_SESSION_MESSAGE = (
    "Cookie 为游客态(guest)，无法采集粉丝数与笔记列表。"
    "请在小红书 Web 端完整登录后，从 F12 复制含 web_session、a1 的 Cookie 并同步凭证。"
)

# Cookie 必填项（签名与登录态）
REQUIRED_COOKIE_KEYS = ("web_session", "a1")
# 建议一并复制，缺失时部分 API 可能失败
RECOMMENDED_COOKIE_KEYS = ("webId", "websectiga", "xsecappid", "gid")

_USER_ID_RE = re.compile(r"^[a-f0-9]{24}$")


def parse_cookie_str(cookie_str: str) -> tuple[list[dict], dict[str, str]]:
    """解析 Cookie 字符串为 Playwright 列表 + dict。

    支持浏览器复制的 ``k=v; k2=v2`` 格式；值内可含 ``=``（如 id_token）。
    """
    cookies: list[dict] = []
    cookie_dict: dict[str, str] = {}
    normalized = cookie_str.replace("; ", ";").strip()
    for item in normalized.split(";"):
        item = item.strip()
        if not item or "=" not in item:
            continue
        name, value = item.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        cookie_dict[name] = value
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".xiaohongshu.com",
            "path": "/",
        })
    return cookies, cookie_dict


def normalize_credential(cookie_str: str, source: str = "manual_paste") -> dict:
    """归一化 credential：cookie 字符串 + 解析 dict 双备份。"""
    cookie_str = (cookie_str or "").strip()
    _, cookie_dict = parse_cookie_str(cookie_str)
    return {
        "cookie": cookie_str,
        "cookies": cookie_dict,
        "cookie_str": cookie_str,
        "source": source,
    }


def cookie_keys_in_str(cookie_str: str) -> set[str]:
    _, cookie_dict = parse_cookie_str(cookie_str)
    return set(cookie_dict.keys())


def validate_cookie(cookie_str: str) -> list[str]:
    """返回缺失的必填 Cookie 字段名。"""
    present = cookie_keys_in_str(cookie_str)
    return [k for k in REQUIRED_COOKIE_KEYS if k not in present]


def missing_cookie_message(missing: list[str], recommended_missing: list[str] | None = None) -> str:
    parts = [
        f"Cookie 缺少必填字段: {', '.join(missing)}。"
        f"请在浏览器 F12 → Application → Cookies → xiaohongshu.com 复制完整 Cookie，"
        f"至少包含 {', '.join(REQUIRED_COOKIE_KEYS)}。",
    ]
    if recommended_missing:
        parts.append(f"建议补充: {', '.join(recommended_missing)}。")
    return " ".join(parts)


def resolve_account(account_id: str) -> dict:
    if not account_id:
        raise ParamError("account_id 不能为空，请先绑定 Collector 账号并同步凭证")
    info = get_registry().get(account_id)
    if not info:
        raise NotFoundError(f"账号 {account_id} 不存在，请重新绑定并同步凭证")
    if info.get("platform") != "xiaohongshu":
        raise ParamError(f"账号 {account_id} 平台不是 xiaohongshu")
    status = info.get("status", "active")
    if status == "relogin_needed":
        raise ParamError("账号 Cookie 已失效，请在 M4 重新粘贴 Cookie 并同步凭证")
    if status == "cookie_expired":
        raise ParamError("账号 Cookie 已过期，请在 M4 重新粘贴 Cookie 并同步凭证")
    return info


def get_credential_cookie(account_id: str, info: dict | None = None) -> str:
    info = info or resolve_account(account_id)
    cred = get_registry().get_credential(account_id) or {}
    cookie = (cred.get("cookie") or cred.get("cookie_str") or "").strip()
    if not cookie and cred.get("cookies"):
        cookies_obj = cred["cookies"]
        if isinstance(cookies_obj, dict):
            cookie = "; ".join(f"{k}={v}" for k, v in cookies_obj.items())
    if not cookie:
        raise ParamError(
            "账号 Cookie 未配置。请在 M4 采集页粘贴 Cookie 并点击「保存凭证」→「同步凭证」。"
        )
    missing = validate_cookie(cookie)
    if missing:
        raise ParamError(missing_cookie_message(missing))
    return cookie


def load_identity(info: dict) -> dict:
    raw = info.get("identity") or "{}"
    if isinstance(raw, dict):
        return dict(raw)
    try:
        return json.loads(raw) if raw else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def looks_like_user_id(value: str) -> bool:
    return bool(_USER_ID_RE.match((value or "").strip()))


def get_user_id_from_identity(info: dict) -> str:
    identity = load_identity(info)
    for key in ("user_id", "external_account_id"):
        val = (identity.get(key) or "").strip()
        if looks_like_user_id(val):
            return val
    return ""


def persist_identity(account_id: str, identity: dict, **fields: Any) -> dict:
    identity = dict(identity or {})
    identity.update({k: v for k, v in fields.items() if v})
    get_registry().update_identity(account_id, identity)
    return identity


def create_client_for_account(account_id: str) -> XHSClient:
    """按 Registry 账号创建带 Cookie 的 API 客户端。"""
    info = resolve_account(account_id)
    cookie_str = get_credential_cookie(account_id, info)
    cookies, _ = parse_cookie_str(cookie_str)
    return XHSClient(cookies=cookies, cookie_str=cookie_str)


async def probe_self(account_id: str, cookie_str: str | None = None) -> dict | None:
    """探活：调用 /user/me，成功则持久化 user_id / nickname。"""
    info = resolve_account(account_id)
    cookie_str = cookie_str or get_credential_cookie(account_id, info)
    cookies, _ = parse_cookie_str(cookie_str)
    client = XHSClient(cookies=cookies, cookie_str=cookie_str)
    try:
        self_info = await client.get_self_info()
        if not self_info or not self_info.get("user_id"):
            return None
        if self_info.get("guest"):
            logger.warning("账号 %s Cookie 为游客态(guest)，标记 relogin_needed", account_id)
            get_registry().mark_relogin_needed(account_id)
            return None
        identity = load_identity(info)
        persist_identity(
            account_id,
            identity,
            user_id=self_info["user_id"],
            nickname=self_info.get("nickname") or identity.get("nickname"),
        )
        get_registry().mark_active(account_id)
        get_registry().touch(account_id)
        return self_info
    finally:
        await client.close()


async def get_self_info_for_account(account_id: str) -> dict | None:
    """获取当前登录账号资料；identity 有 user_id 时仍走 API 刷新粉丝数。"""
    info = resolve_account(account_id)
    cookie_str = get_credential_cookie(account_id, info)
    missing = validate_cookie(cookie_str)
    if missing:
        raise ParamError(missing_cookie_message(missing))

    self_info = await probe_self(account_id, cookie_str)
    if self_info:
        return self_info

    identity = load_identity(info)
    fallback_uid = get_user_id_from_identity(info)
    if fallback_uid:
        client = create_client_for_account(account_id)
        try:
            profile = await client.get_user_info(fallback_uid)
            if profile:
                return {
                    "user_id": fallback_uid,
                    "nickname": profile.get("nickname") or identity.get("nickname", ""),
                    "followers": profile.get("followers", 0),
                    "following": profile.get("following", 0),
                    "interaction": 0,
                }
        finally:
            await client.close()
        return {
            "user_id": fallback_uid,
            "nickname": identity.get("nickname", ""),
            "followers": 0,
            "following": 0,
            "interaction": 0,
        }

    recommended = [k for k in RECOMMENDED_COOKIE_KEYS if k not in cookie_keys_in_str(cookie_str)]
    msg = (
        "Cookie 已入库但无法获取账号资料（/user/me 失败）。"
        "请确认 Cookie 来自已登录的小红书创作者/Web 端且未过期。"
    )
    if recommended:
        msg += " " + missing_cookie_message([], recommended)
    raise ParamError(msg)
