from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any

from app.core.account.registry import get_registry
from app.core.store import JsonStore
from .external_api import search, search_user, _to_search_video, _to_search_user
from .browser_engine import search_via_browser


class KuaishouSearchService:
    """快手前台搜索稳定层：缓存、串行执行、账号冷却和自动切换。"""

    CACHE_TTL = 6 * 60 * 60
    COOLDOWN_STEPS = (30 * 60, 2 * 60 * 60, 24 * 60 * 60)
    MIN_SEARCH_INTERVAL = 0.5  # 同一账号搜索最小间隔（防频控）

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._cache = JsonStore("kuaishou_search_cache.json")
        self._state = JsonStore("kuaishou_search_accounts.json")
        self._last_search_time: dict[str, float] = {}

    def _account_lock(self, key: str) -> asyncio.Lock:
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    @staticmethod
    def _cache_key(keyword: str, page: str) -> str:
        raw = f"{keyword.strip()}\0{page}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def _cache_key_user(keyword: str, pcursor: str) -> str:
        raw = f"user:{keyword.strip()}\0{pcursor}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _cached(self, key: str) -> dict[str, Any] | None:
        item = self._cache.get(key)
        if not item or time.time() - float(item.get("saved_at", 0)) > self.CACHE_TTL:
            return None
        payload = dict(item["payload"])
        payload["cache_hit"] = True
        return payload

    def _accounts(self, preferred_id: str = "") -> list[str]:
        now = time.time()
        accounts = get_registry().list_by_platform("kuaishou_front")
        active = [a["account_id"] for a in accounts if a.get("status") == "active"]
        active.sort(key=lambda aid: (aid != preferred_id, aid))
        return [aid for aid in active if float((self._state.get(aid) or {}).get("cooldown_until", 0)) <= now]

    def _cooldown(self, account_id: str, reason: str) -> None:
        old = self._state.get(account_id) or {}
        failures = int(old.get("failures", 0)) + 1
        seconds = self.COOLDOWN_STEPS[min(failures - 1, len(self.COOLDOWN_STEPS) - 1)]
        self._state.set(account_id, {
            "failures": failures,
            "cooldown_until": time.time() + seconds,
            "reason": reason,
        })

    async def _throttle(self, account_id: str) -> None:
        """限制同一账号的搜索频率，避免触发快手频控"""
        now = time.monotonic()
        last = self._last_search_time.get(account_id, 0)
        elapsed = now - last
        if elapsed < self.MIN_SEARCH_INTERVAL:
            await asyncio.sleep(self.MIN_SEARCH_INTERVAL - elapsed)
        self._last_search_time[account_id] = time.monotonic()

    def _healthy(self, account_id: str) -> None:
        self._state.set(account_id, {"failures": 0, "result2_failures": 0, "cooldown_until": 0, "reason": ""})

    def clear_cooldown(self, account_id: str):
        """清除账号冷却状态（被 registry 重新激活后调用）"""
        self._state.delete(account_id)

    @staticmethod
    def _valid_keyword(keyword: str) -> bool:
        """校验关键词是否有效"""
        kw = keyword.strip()
        return len(kw) >= 1 and len(kw.encode("utf-8")) <= 500

    def _handle_error(self, account_id: str, message: str, keyword: str = "") -> bool:
        """处理搜索异常，返回 True=继续尝试下一个账号，False=直接返回错误"""
        m = message.lower()

        # 验证码/频率限制 — 冷却但不标记过期
        if "captcha" in m or "验证码" in m or "400002" in m:
            self._cooldown(account_id, f"验证码: {message}")
            return True

        # sig4 签名问题 — 冷却不标记过期（可能是临时网络问题）
        if "sig4" in m or "result=50" in m:
            self._cooldown(account_id, f"签名: {message}")
            return True

        # result=2：可能是登录过期，也可能是频控/瞬时故障
        # 有效关键词返回 result=2 → 先记失败次数，达阈值才标记过期
        if "登录态失效" in m or ("result=2" in m and self._valid_keyword(keyword)):
            old = self._state.get(account_id) or {}
            failures = int(old.get("result2_failures", 0)) + 1
            if failures >= 3:
                # 连续 3 次 result=2 才标记登录过期
                get_registry().mark_relogin_needed(account_id)
                self._state.set(account_id, {**old, "result2_failures": failures, "cooldown_until": time.time() + 300, "reason": f"登录过期: {message}"})
            else:
                self._state.set(account_id, {**old, "result2_failures": failures, "cooldown_until": time.time() + 60, "reason": f"result=2({failures}/3): {message}"})
            return True

        return False

    async def run(self, keyword: str, page: str = "1", preferred_id: str = "") -> dict[str, Any]:
        # 提前校验关键词
        if not self._valid_keyword(keyword):
            return {"code": 40001, "message": "关键词无效或为空", "data": None}

        cached = self._cached(self._cache_key(keyword, page))
        if cached is not None:
            return {"code": 0, "message": "success", "data": cached}

        ck = self._cache_key(keyword, page)
        async with self._account_lock(ck):
            cached = self._cached(ck)
            if cached is not None:
                return {"code": 0, "message": "success", "data": cached}

            accounts = self._accounts(preferred_id)
            if not accounts:
                return {"code": 40006, "message": "快手搜索账号均在冷却中", "data": None}

            last: dict[str, Any] | None = None
            registry = get_registry()
            for account_id in accounts:
                async with self._account_lock(f"acct:{account_id}"):
                    await self._throttle(account_id)
                    credential = registry.get_credential(account_id) or {}
                    cookie = credential.get("cookie", "")
                    if not cookie:
                        continue
                    try:
                        data = await search_via_browser(keyword, cookie, search_type="feed")
                        feeds = data.get("feeds", [])
                        videos = [_to_search_video(f) for f in feeds]
                        payload = {
                            "total": len(videos),
                            "cursor": data.get("pcursor", ""),
                            "searchSessionId": data.get("searchSessionId", ""),
                            "videos": videos,
                            "cache_hit": False,
                            "account_id": account_id,
                        }
                        self._cache.set(ck, {
                            "saved_at": time.time(), "payload": payload,
                        })
                        self._healthy(account_id)
                        return {"code": 0, "message": "success", "data": payload}
                    except Exception as e:
                        message = str(e)
                        last = {"code": 40006, "message": message, "data": None}
                        if self._handle_error(account_id, message, keyword):
                            continue
                        return last

            return last or {"code": 40006, "message": "快手搜索暂无可用账号", "data": None}

    async def run_search_user(self, keyword: str, pcursor: str = "",
                              preferred_id: str = "") -> dict[str, Any]:
        """搜索快手作者（带缓存 + 账号冷却 + 自动切换）"""
        if not self._valid_keyword(keyword):
            return {"code": 40001, "message": "关键词无效或为空", "data": None}

        cache_key = self._cache_key_user(keyword, pcursor)
        cached = self._cached(cache_key)
        if cached is not None:
            return {"code": 0, "message": "success", "data": cached}

        async with self._account_lock(cache_key):
            cached = self._cached(cache_key)
            if cached is not None:
                return {"code": 0, "message": "success", "data": cached}

            accounts = self._accounts(preferred_id)
            if not accounts:
                return {"code": 40006, "message": "快手搜索账号均在冷却中", "data": None}

            last: dict[str, Any] | None = None
            registry = get_registry()
            for account_id in accounts:
                async with self._account_lock(f"acct:{account_id}"):
                    await self._throttle(account_id)
                    credential = registry.get_credential(account_id) or {}
                    cookie = credential.get("cookie", "")
                    if not cookie:
                        continue
                    try:
                        data = await search_via_browser(keyword, cookie, search_type="user")
                        users_list = data.get("users", [])
                        users = [_to_search_user(u) for u in users_list]
                        payload = {
                            "total": len(users),
                            "cursor": data.get("pcursor", ""),
                            "searchSessionId": data.get("searchSessionId", ""),
                            "users": users,
                            "cache_hit": False,
                            "account_id": account_id,
                        }
                        self._cache.set(cache_key, {
                            "saved_at": time.time(), "payload": payload,
                        })
                        self._healthy(account_id)
                        return {"code": 0, "message": "success", "data": payload}
                    except Exception as e:
                        message = str(e)
                        last = {"code": 40006, "message": message, "data": None}
                        if self._handle_error(account_id, message, keyword):
                            continue
                        return last


_service: KuaishouSearchService | None = None


def get_search_service() -> KuaishouSearchService:
    global _service
    if _service is None:
        _service = KuaishouSearchService()
    return _service
