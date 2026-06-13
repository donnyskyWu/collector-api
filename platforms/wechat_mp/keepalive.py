from __future__ import annotations
import logging
from app.core.account.strategy import KeepAliveStrategy

logger = logging.getLogger("collector.wechat_mp")


class WechatMpKeepAlive(KeepAliveStrategy):
    def platform(self) -> str:
        return "wechat_mp"

    def keepalive(self, account_id: str, credential: dict) -> bool:
        try:
            token = credential.get("token", "")
            cookie = credential.get("cookie", "")
            if not token or not cookie:
                return False
            # 探测 token 有效性 — 请求 searchbiz 接口
            from .client import _safe_request
            payload = _safe_request(
                "/cgi-bin/searchbiz",
                {"action": "search_biz", "begin": "0", "count": "1",
                 "query": "test", "token": token, "lang": "zh_CN",
                 "f": "json", "ajax": "1"},
                cookie, account_name="keepalive", retries=1,
            )
            base_resp = payload.get("base_resp", {})
            return int(base_resp.get("ret", -1) or -1) == 0
        except Exception:
            return False
