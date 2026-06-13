"""
微信视频号客户端池 — 多账号隔离管理
"""

from __future__ import annotations

import logging
import os
import sys
import json
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any, Optional

from app.config import SDK_PATH, settings
from app.store import get_account, update_account
from service.fingerprints import fingerprint_manager
from service.guardian import guardian
from service.throttler import throttler

logger = logging.getLogger("wechat-video-api.wechat_client")

_SDK_PATH = str(SDK_PATH.resolve())
if _SDK_PATH not in sys.path:
    sys.path.insert(0, _SDK_PATH)

try:
    from wx_video_sdk import WXVideoClient
    from wx_video_sdk.exceptions import WxAuthError, WxAPIError, WxNetworkError
    from wx_video_sdk.utils import parse_timestamp
    from wx_video_sdk.cache import CacheHandler
    _SDK_AVAILABLE = True
except ImportError as e:
    logger.warning("wx_video_sdk 导入失败: %s", e)
    logger.warning("请确保 wx_video_sdk 在路径: %s", _SDK_PATH)
    _SDK_AVAILABLE = False
    WXVideoClient = None  # type: ignore
    WxAuthError = Exception  # type: ignore
    WxAPIError = Exception  # type: ignore
    WxNetworkError = Exception  # type: ignore
    CacheHandler = None  # type: ignore
    from wx_video_sdk.utils import parse_timestamp


class ClientError(Exception):
    """客户端操作异常"""
    pass


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


_CACHE_COOKIE_FIELD = "CACHE_COOKIES"


class _ManagedClient:
    """受管理的客户端实例"""

    def __init__(self, account_id: str):
        self.account_id = account_id
        self._client: Optional[Any] = None
        self._lock = Lock()

    @property
    def client(self) -> Any:
        """暴露底层 client 供外部直接调用"""
        return self._client

    def _cache_dir(self) -> Path:
        p = Path(settings.DATA_DIR) / "cookies" / self.account_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _create_client(self) -> Any:
        cache_path = str(self._cache_dir() / "session.json")
        return WXVideoClient(cache_file_path=cache_path)

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is not None:
                return self._client
            self._client = self._create_client()
            account = get_account(self.account_id)
            if account:
                self._apply_cookie_from_store(account)
                self._apply_auth_from_store(account)
            return self._client

    def _apply_cookie_from_store(self, account: dict) -> None:
        cookie_str = account.get("cookie", "")
        if cookie_str and self._client:
            cookie_dict = {}
            for part in cookie_str.split("; "):
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookie_dict[k.strip()] = v.strip()
            self._client.cookie = cookie_dict

    def _apply_auth_from_store(self, account: dict) -> None:
        if not self._client:
            return
        self._client.finder_username = account.get("finder_username", "")
        self._client.nick_name = account.get("nickname", "")
        try:
            if self._client.cache_handler:
                self._client._load_auth_data_from_cache()
        except Exception:
            pass

    def init_with_cookie(self, cookie_str: str) -> bool:
        """
        使用 cookie 初始化客户端并获取认证数据。
        返回 True 表示认证成功（有 finder_username）。
        """
        client = self._create_client()
        self._client = client

        # 解析 cookie
        cookie_dict = {}
        for part in cookie_str.split("; "):
            if "=" in part:
                k, v = part.split("=", 1)
                cookie_dict[k.strip()] = v.strip()
        client.cookie = cookie_dict

        # 保存 cookie 到 cache 文件（让 login_with_cache 能读取）
        if client.cache_handler:
            client.cache_handler.saveCache("self", _CACHE_COOKIE_FIELD, cookie_str)

        # 尝试从 cache 登录（读取 auth data）
        try:
            ok = client.login_with_cache()
            if ok:
                return True
        except Exception:
            pass

        # cache 登录失败，但 cookie 可能仍然有效
        # 尝试直接请求 auth_data API
        try:
            client._fetch_and_save_auth_data()
            return bool(client.finder_username)
        except Exception as e:
            logger.warning("账号 %s auth_data 获取失败: %s", self.account_id, e)
            return False

    def _apply_fingerprint(self) -> None:
        fp = fingerprint_manager.get()
        client = self._client
        if client and hasattr(client, 'session'):
            sess = getattr(client, 'session', None)
            if sess:
                sess.headers.update({
                    "User-Agent": fp["user_agent"],
                    "Accept-Language": fp["accept_language"],
                })

    def _apply_proxy(self) -> None:
        account = get_account(self.account_id)
        if not account:
            return
        proxy_id = account.get("proxy_id")
        if proxy_id:
            from app.store import get_proxy
            proxy = get_proxy(proxy_id)
            if proxy and self._client and hasattr(self._client, 'session'):
                proxy_url = f"{proxy['protocol']}://"
                if proxy.get("username"):
                    proxy_url += f"{proxy['username']}:{proxy['password']}@"
                proxy_url += f"{proxy['host']}:{proxy['port']}"
                sess = getattr(self._client, 'session', None)
                if sess:
                    sess.proxies = {"http": proxy_url, "https": proxy_url}

    def _call(self, method: str, *args, **kwargs) -> Any:
        if not throttler.check_account(self.account_id):
            raise ClientError(f"账号 {self.account_id} 请求过于频繁，请稍后重试")
        if guardian.is_broken(self.account_id):
            raise ClientError(f"账号 {self.account_id} 处于熔断状态")

        client = self._ensure_client()
        self._apply_fingerprint()
        self._apply_proxy()

        try:
            result = getattr(client, method)(*args, **kwargs)
            guardian.record_success(self.account_id)
            update_account(self.account_id, last_used_at=_now_iso())
            return result
        except WxAuthError as e:
            logger.error("账号 %s 认证过期: %s", self.account_id, e)
            update_account(self.account_id, status="auth_expired")
            raise ClientError(f"认证过期: {e}")
        except (WxAPIError, WxNetworkError) as e:
            guardian.record_failure(self.account_id)
            raise ClientError(f"API 调用失败: {e}")
        except Exception as e:
            guardian.record_failure(self.account_id)
            raise ClientError(f"未知错误: {e}")

    def get_video_list(self, page_size: int = 20) -> list[dict]:
        return self._call("get_video_list", pageSize=page_size)

    def get_comment_list(self, export_id: str) -> list[dict]:
        return self._call("get_comment_list", export_id=export_id)

    def heartbeat(self) -> None:
        self._call("heartbeat")

    def login_steps(self):
        client = self._ensure_client()
        return client.login_steps()

    # ── 直播 API ──

    def get_live_replay_list(self, page_size: int = 20, current_page: int = 1) -> dict:
        return self._call("get_live_replay_list", page_size=page_size, current_page=current_page)

    def get_live_total_data(self) -> dict:
        return self._call("get_live_total_data")

    def get_live_fans_trend(self) -> dict:
        return self._call("get_live_fans_trend")

    def get_live_permission_status(self) -> dict:
        """获取直播权限状态"""
        client = self._ensure_client()
        data, _ = client.request_with_base(
            client.LIVE_BASE,
            "/live/get_live_permission_apply_status",
        )
        return data


class ClientPool:
    def __init__(self):
        self._clients: dict[str, _ManagedClient] = {}
        self._lock = Lock()

    def get(self, account_id: str) -> _ManagedClient:
        with self._lock:
            if account_id not in self._clients:
                self._clients[account_id] = _ManagedClient(account_id)
            return self._clients[account_id]

    def remove(self, account_id: str) -> None:
        with self._lock:
            self._clients.pop(account_id, None)

    def refresh(self, account_id: str) -> _ManagedClient:
        self.remove(account_id)
        return self.get(account_id)


client_pool = ClientPool()


# ── 转换函数 ──────────────────────────────────────────────────

def _video_to_item(video: dict) -> dict:
    desc = video.get("desc", {})
    cover_url = None
    try:
        ci = desc.get("coverUrl", {})
        cover_url = ci.get("url", "") if isinstance(ci, dict) else (ci if isinstance(ci, str) else None)
    except Exception:
        pass
    return {
        "export_id": video.get("exportId", ""),
        "title": desc.get("description", "未命名视频"),
        "description": desc.get("description", ""),
        "create_time": parse_timestamp(video.get("createTime", 0)) if video.get("createTime") else "",
        "read_count": video.get("readCount", 0),
        "like_count": video.get("likeCount", 0),
        "fav_count": video.get("favCount", 0),
        "comment_count": video.get("commentCount", 0),
        "forward_count": video.get("forwardCount", 0),
        "cover_url": cover_url or "",
        "video_url": None,
    }


def _comment_to_item(comment: dict) -> dict:
    content = comment.get("commentContent", "")
    if isinstance(content, dict):
        content = content.get("text", "") or str(content)
    return {
        "comment_id": comment.get("commentId", ""),
        "content": content,
        "nickname": comment.get("fromNickname", ""),
        "create_time": parse_timestamp(comment.get("createTime", 0)) if comment.get("createTime") else "",
        "like_count": comment.get("likeCount", 0),
        "reply_count": len(comment.get("levelTwoComment", [])),
    }
