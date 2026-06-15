from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.wechat_channels")


class WechatChannelsKeepAlive(KeepAliveStrategy):
    """视频号保活 — 真实 HTTP 探活 + SDK heartbeat（若可用）"""

    def platform(self) -> str:
        return "wechat_channels"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        cookie = credential.get("cookie", "")
        if not cookie:
            return False

        # 1. 真实 HTTP 探活（始终执行）
        try:
            import requests as rq
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/132.0.0.0 Safari/537.36"
                ),
                "Cookie": cookie,
            }
            resp = rq.get(
                "https://channels.weixin.qq.com",
                headers=headers, timeout=10, allow_redirects=True,
            )
            if resp.status_code >= 500:
                logger.warning("账号 %s 视频号探活失败 (status=%d)", account_id, resp.status_code)
                return False
        except Exception:
            logger.debug("账号 %s 视频号 HTTP 探活异常", account_id, exc_info=True)
            return False

        # 2. SDK heartbeat（尽最大努力，不可用时跳过）
        try:
            from .client import client_pool
            client = client_pool.get(account_id)
            client.heartbeat()
            logger.debug("账号 %s SDK 心跳成功", account_id)
        except Exception:
            logger.debug("账号 %s SDK 心跳跳过（SDK 不可用或账号未初始化）", account_id)

        return True
