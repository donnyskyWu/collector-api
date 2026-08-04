"""抖音 API HTTP 客户端"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlencode, quote

import requests

from .abogus import sign_params
from .endpoints import ENDPOINTS_NEEDING_SIGN
from app.core.account.registry import get_registry
from app.core.guardian import Guardian

logger = logging.getLogger("douyin.client")
_guardian = Guardian(account_rate_max=10, global_rate_max=50)

# 默认 User-Agent（与 douyin.js 的签名参数兼容）
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)

# 需要签名的端点列表（URL 前缀匹配）
SIGN_ENDPOINTS = [
    "/aweme/v1/web/aweme/detail/",
    "/aweme/v1/web/music/aweme/",
    "/aweme/v1/web/user/follower/list/",
]

# 重试配置
MAX_RETRIES = 3
RETRY_DELAY = 2.0


def _needs_sign(url: str) -> bool:
    """判断 URL 是否需要 a_bogus 签名"""
    for ep in SIGN_ENDPOINTS:
        if ep in url:
            return True
    return False


def _cookies_to_dict(cookie_str: str) -> dict[str, str]:
    """Cookie 字符串转字典"""
    result = {}
    for part in cookie_str.replace("; ", ";").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            result[k.strip()] = v.strip()
    return result


def request(
    account_id: str,
    url: str,
    params: dict[str, Any] | None = None,
    method: str = "GET",
) -> dict:
    """发起抖音 API 请求，自动处理限流、签名、重试

    Args:
        account_id: 账号 ID
        url: API 端点 URL
        params: 请求参数
        method: HTTP 方法

    Returns:
        API 响应 JSON 字典

    Raises:
        RuntimeError: 限流/熔断/签名失败/API 错误
    """
    # 1. 防封检查（阻塞等待配额，避免 burst 时直接 account_rate_limit）
    try:
        _guardian.acquire(account_id)
    except RuntimeError as e:
        raise RuntimeError(str(e))

    # 2. 获取 Cookie
    registry = get_registry()
    cred = registry.get_credential(account_id)
    if not cred or not cred.get("cookie"):
        raise RuntimeError("账号 Cookie 不存在或已过期")
    cookie = cred["cookie"]

    # 3. 构建参数
    params = dict(params or {})
    params.setdefault("device_platform", "webapp")
    params.setdefault("aid", "6383")
    ua = DEFAULT_UA

    # 4. 构建请求头
    headers = {
        "User-Agent": ua,
        "Referer": "https://www.douyin.com/",
        "Cookie": cookie,
        "Accept": "application/json, text/plain, */*",
    }

    # 5. 签名（如果需要）
    if _needs_sign(url):
        try:
            a_bogus = sign_params(params, ua)
            params["a_bogus"] = a_bogus
        except RuntimeError as e:
            raise RuntimeError(f"a_bogus 签名失败: {e}")

    # 6. 发送请求（带重试）
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.request(
                method=method,
                url=url,
                params=params,
                headers=headers,
                timeout=15,
            )
        except requests.RequestException as e:
            last_error = e
            time.sleep(RETRY_DELAY * (attempt + 1))
            continue

        # 检查响应
        if resp.status_code != 200:
            last_error = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            time.sleep(RETRY_DELAY * (attempt + 1))
            continue

        try:
            data = resp.json()
        except ValueError as e:
            last_error = RuntimeError(f"JSON 解析失败: {e}")
            time.sleep(RETRY_DELAY * (attempt + 1))
            continue

        sc = data.get("status_code", 0)

        # 100003 / 5 = 需要重新登录
        if sc in (100003, 5):
            registry = get_registry()
            registry.mark_expired(account_id)
            _guardian.record_failure(account_id)
            raise RuntimeError("Cookie 已过期，请重新登录")

        if sc != 0:
            last_error = RuntimeError(f"API 错误 status_code={sc}")
            _guardian.record_failure(account_id)
            time.sleep(RETRY_DELAY * (attempt + 1))
            continue

        # 成功
        _guardian.record_success(account_id)
        return data

    # 全部重试失败
    _guardian.record_failure(account_id)
    raise RuntimeError(f"请求失败（重试 {MAX_RETRIES} 次）: {last_error}")
