"""
微信视频号客户端池 — 多账号隔离管理
"""

from __future__ import annotations

import logging
import sys
import json
from pathlib import Path
from threading import Lock
from typing import Any, Optional

from app.config import settings
from app.core.account.registry import get_registry
from app.core.guardian import Guardian

logger = logging.getLogger("collector.wechat_channels")

# SDK package is at libs/wx_video_sdk/__init__.py, so sys.path needs libs/
_SDK_PARENT = str(Path(__file__).resolve().parent.parent.parent / "libs")
if _SDK_PARENT not in sys.path:
    sys.path.insert(0, _SDK_PARENT)
_SDK_PATH = _SDK_PARENT + "/wx_video_sdk"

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

    # 当 SDK 不可用时提供占位函数
    def parse_timestamp(ts):
        import datetime
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else ""


_channels_guardian = Guardian(account_rate_max=10, global_rate_max=50)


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
            registry = get_registry()
            account = registry.get(self.account_id)
            if account:
                self._apply_cookie_from_store(account)
                self._apply_auth_from_store(account)
            return self._client

    def _apply_cookie_from_store(self, account: dict) -> None:
        cred_str = account.get("credential", "{}")
        try:
            cred = json.loads(cred_str) if isinstance(cred_str, str) else cred_str
        except (json.JSONDecodeError, TypeError):
            cred = {}
        cookie_str = cred.get("cookie", "")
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
        identity_str = account.get("identity", "{}")
        try:
            identity = json.loads(identity_str) if isinstance(identity_str, str) else identity_str
        except (json.JSONDecodeError, TypeError):
            identity = {}
        self._client.finder_username = identity.get("finder_username", account.get("finder_username", ""))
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
        """指纹管理 — 当前跳过，后续可接入"""
        pass

    def _apply_proxy(self) -> None:
        """代理管理 — 当前跳过，后续可接入"""
        pass

    def _call(self, method: str, *args, **kwargs) -> Any:
        if _channels_guardian.is_broken(self.account_id):
            raise ClientError(f"账号 {self.account_id} 处于熔断状态")

        client = self._ensure_client()
        self._apply_fingerprint()
        self._apply_proxy()

        try:
            result = getattr(client, method)(*args, **kwargs)
            _channels_guardian.record_success(self.account_id)
            registry = get_registry()
            registry.touch(self.account_id)
            return result
        except WxAuthError as e:
            logger.error("账号 %s 认证过期: %s", self.account_id, e)
            registry = get_registry()
            registry.mark_expired(self.account_id)
            raise ClientError(f"认证过期: {e}")
        except (WxAPIError, WxNetworkError) as e:
            _channels_guardian.record_failure(self.account_id)
            raise ClientError(f"API 调用失败: {e}")
        except Exception as e:
            _channels_guardian.record_failure(self.account_id)
            raise ClientError(f"未知错误: {e}")

    def get_video_list(self, page_size: int = 20, last_buff: str = "") -> list[dict]:
        return self._call("get_video_list", pageSize=page_size, lastBuff=last_buff)

    def get_video_page(self, page_size: int = 20, last_buff: str = "") -> dict:
        return self._call("get_video_page", pageSize=page_size, lastBuff=last_buff)

    def get_account_profile(self) -> dict:
        return self._call("get_finder_info")

    def get_fans_total(self) -> int:
        return self._call("get_fans_total")

    def get_fans_portrait(self) -> dict:
        return self._call("get_fans_portrait")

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
    desc = video.get("desc", {}) or {}
    # 媒体信息: desc.media[0] 含视频下载地址(url)/封面(coverUrl)/缩略图(thumbUrl)/时长等
    media_list = desc.get("media", []) if isinstance(desc.get("media"), list) else []
    media = media_list[0] if media_list else {}
    video_url = media.get("url") or None
    cover_url = media.get("coverUrl") or ""
    if not cover_url:
        ci = desc.get("coverUrl", {})
        cover_url = ci.get("url", "") if isinstance(ci, dict) else (ci if isinstance(ci, str) else "")
    thumb_url = media.get("thumbUrl") or ""
    try:
        file_size = int(media.get("fileSize", 0) or 0)
    except (ValueError, TypeError):
        file_size = 0
    return {
        "export_id": video.get("exportId", ""),
        "object_id": video.get("objectId", ""),
        "title": desc.get("description", "未命名视频"),
        "description": desc.get("description", ""),
        "create_time": parse_timestamp(video.get("createTime", 0)) if video.get("createTime") else "",
        "read_count": video.get("readCount", 0),
        "like_count": video.get("likeCount", 0),
        "fav_count": video.get("favCount", 0),
        "comment_count": video.get("commentCount", 0),
        "forward_count": video.get("forwardCount", 0),
        # 进阶互动指标
        "follow_count": video.get("followCount", 0),          # 该作品带来的涨粉
        "full_play_rate": video.get("fullPlayRate", 0),       # 完播率(千分比)
        "avg_play_time_sec": video.get("avgPlayTimeSec", 0),  # 平均播放时长(秒)
        # 媒体/下载
        "cover_url": cover_url or "",
        "thumb_url": thumb_url,
        "video_url": video_url,
        "duration": media.get("videoPlayLen", 0) or 0,
        "width": media.get("width", 0) or 0,
        "height": media.get("height", 0) or 0,
        "file_size": file_size,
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
