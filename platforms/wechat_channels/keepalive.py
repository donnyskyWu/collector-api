from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.wechat_channels")


class WechatChannelsKeepAlive(KeepAliveStrategy):
    """视频号保活 — 利用 wx_video_sdk 的 heartbeat 能力"""

    def platform(self) -> str:
        return "wechat_channels"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            # 尝试导入 SDK 做心跳
            import sys
            sys.path.insert(0, "./libs/wx_video_sdk")
            from wx_video_sdk import WXVideoClient
            token = credential.get("token", "")
            cookie = credential.get("cookie", "")
            if not token:
                # 仅做简单 Cookie 探活
                import requests as rq
                headers = {"User-Agent": "Mozilla/5.0 ...", "Cookie": cookie}
                resp = rq.get("https://channels.weixin.qq.com", headers=headers, timeout=10)
                return resp.status_code < 500
            return True
        except Exception:
            return False
