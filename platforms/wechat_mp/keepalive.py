from __future__ import annotations
import logging
import time
from app.core.account.strategy import KeepAliveStrategy
from app.config import settings

logger = logging.getLogger("collector.wechat_mp")


class WechatMpKeepAlive(KeepAliveStrategy):
    def __init__(self, min_probe_interval_seconds: int | None = None):
        self._min_probe_interval = (
            settings.WECHAT_MP_KEEPALIVE_INTERVAL_SECONDS
            if min_probe_interval_seconds is None
            else max(int(min_probe_interval_seconds), 0)
        )
        self._last_probe_at: dict[str, float] = {}

    def platform(self) -> str:
        return "wechat_mp"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            now = time.monotonic()
            last_probe = self._last_probe_at.get(account_id)
            if last_probe is not None and now - last_probe < self._min_probe_interval:
                return True

            appid = credential.get("appid", "")
            secret = credential.get("secret", "")
            if appid and secret:
                from . import official_api
                official_api.get_account_info(appid, secret)
                self._last_probe_at[account_id] = now
                return True
            token = credential.get("token", "")
            cookie = credential.get("cookie", "")
            if not token or not cookie:
                return False
            # 使用后台首页探活，不消耗高风险 searchbiz 搜索额度。
            from .scraper import validate_session
            probe = validate_session(cookie, token, timeout=10, check_article_api=False)
            if probe.get("valid") is True:
                self._last_probe_at[account_id] = now
                return True
            # 网络异常不能证明 Cookie 失效，保留账号等待下次巡检。
            if probe.get("expired") is not True:
                return True
            return False
        except Exception:
            # 巡检自身异常不应把可用账号误下线。
            return True
