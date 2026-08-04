"""抖音前台搜索稳定层：缓存、串行执行、账号冷却和自动切换。"""

from __future__ import annotations

import asyncio
import hashlib
import time
from typing import Any

from app.core.account.registry import get_registry
from app.core.store import JsonStore
from .external_api import _signed_search, _aweme_to_video


class DouyinSearchService:
    """抖音搜索账号池：缓存 + 串行执行 + 账号冷却 + 自动切换。"""

    CACHE_TTL = 6 * 60 * 60
    COOLDOWN_STEPS = (30 * 60, 2 * 60 * 60, 24 * 60 * 60)

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}
        self._cache = JsonStore("douyin_search_cache.json")
        self._state = JsonStore("douyin_search_accounts.json")
        self._last_search_time: dict[str, float] = {}

    def _account_lock(self, key: str) -> asyncio.Lock:
        """per-account / per-cache-key 锁，避免全局互斥"""
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    @staticmethod
    def _cache_key(keyword: str, offset: str) -> str:
        raw = f"{keyword.strip()}\0{offset}".encode("utf-8")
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
        accounts = get_registry().list_by_platform("douyin_front")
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

    def _healthy(self, account_id: str) -> None:
        self._state.set(account_id, {"failures": 0, "result2_failures": 0, "verify_check_failures": 0, "cooldown_until": 0, "reason": ""})

    def clear_cooldown(self, account_id: str):
        """清除账号冷却状态（被 registry 重新激活后调用）"""
        self._state.delete(account_id)

    async def _throttle(self, account_id: str) -> None:
        now = time.monotonic()
        last = self._last_search_time.get(account_id, 0)
        if now - last < 1.0:
            await asyncio.sleep(1.0 - (now - last))
        self._last_search_time[account_id] = time.monotonic()

    def _handle_error(self, account_id: str, e: Exception) -> bool:
        msg = str(e).lower()
        if "verify_check" in msg or "风控" in msg:
            # 三振出局：verify_check 可能是瞬时频控，前 2 次短冷却，第 3 次才长冷却
            old = self._state.get(account_id) or {}
            vc_failures = int(old.get("verify_check_failures", 0)) + 1
            if vc_failures >= 3:
                self._state.set(account_id, {
                    **old, "failures": int(old.get("failures", 0)) + 1,
                    "verify_check_failures": vc_failures,
                    "cooldown_until": time.time() + 7200,  # 2h
                    "reason": f"verify_check 达 3 次: {msg}",
                })
            else:
                self._state.set(account_id, {
                    **old, "verify_check_failures": vc_failures,
                    "cooldown_until": time.time() + 300,  # 5min
                    "reason": f"verify_check({vc_failures}/3): {msg}",
                })
            return True
        if "status_code=2" in msg or "sessionid" in msg:
            self._cooldown(account_id, f"登录失效: {msg}")
            get_registry().mark_relogin_needed(account_id)
            return True
        return False

    async def run(self, keyword: str, offset: int = 0, page_size: int = 10,
                  preferred_id: str = "") -> dict[str, Any]:
        """搜索视频（带缓存 + 账号冷却 + 自动切换）"""
        keyword = (keyword or "").strip()
        if not keyword:
            return {"code": 40001, "message": "关键词无效或为空", "data": None}

        cache_key = self._cache_key(keyword, str(offset))
        cached = self._cached(cache_key)
        if cached is not None:
            return {"code": 0, "message": "success", "data": cached}

        # cache_key 粒度锁：不阻塞其他关键词的缓存检查
        async with self._account_lock(cache_key):
            cached = self._cached(cache_key)
            if cached is not None:
                return {"code": 0, "message": "success", "data": cached}

            accounts = self._accounts(preferred_id)
            if not accounts:
                return {"code": 40006, "message": "抖音搜索账号均在冷却中", "data": None}

            last_err = None
            registry = get_registry()
            for account_id in accounts:
                # per-account 锁：不同账号不互斥
                async with self._account_lock(f"acct:{account_id}"):
                    await self._throttle(account_id)
                    credential = registry.get_credential(account_id) or {}
                    cookie = credential.get("cookie", "")
                    if not cookie:
                        continue
                    try:
                        data = await _signed_search(
                            keyword, offset, page_size,
                            cookie=cookie,
                        )
                        blocks = data.get("data") or []
                        videos = [_aweme_to_video(b.get("aweme_info") or b.get("aweme") or {})
                                  for b in blocks if isinstance(b, dict) and ((b.get("aweme_info") or b.get("aweme") or {}).get("aweme_id"))]
                        payload = {
                            "keyword": keyword,
                            "total": len(videos),
                            "cursor": str(offset + len(videos)),
                            "has_more": len(videos) >= page_size,
                            "videos": videos,
                            "cache_hit": False,
                            "account_id": account_id,
                        }
                        self._cache.set(cache_key, {"saved_at": time.time(), "payload": payload})
                        self._healthy(account_id)
                        return {"code": 0, "message": "success", "data": payload}
                    except Exception as e:
                        last_err = e
                        if self._handle_error(account_id, e):
                            continue
                        return {"code": 40006, "message": str(e), "data": None}

            return {"code": 40006, "message": f"抖音搜索暂无可用账号: {last_err}" if last_err else "抖音搜索暂无可用账号", "data": None}

    async def run_search_user(self, keyword: str, offset: int = 0, page_size: int = 10,
                              preferred_id: str = "") -> dict[str, Any]:
        """搜索用户（search/stream + frontierSign，解析 type=4 块提取用户列表）

        search/stream 的 aweme_user_web 通道返回混合类型数据：
          type=1 → aweme_info（视频）
          type=4 → user_list（用户列表，每个元素含 user_info）
        """
        keyword = (keyword or "").strip()
        if not keyword:
            return {"code": 40001, "message": "关键词无效或为空", "data": None}

        cache_key = self._cache_key(f"user:{keyword}", str(offset))
        cached = self._cached(cache_key)
        if cached is not None:
            return {"code": 0, "message": "success", "data": cached}

        async with self._account_lock(cache_key):
            cached = self._cached(cache_key)
            if cached is not None:
                return {"code": 0, "message": "success", "data": cached}

            accounts = self._accounts(preferred_id)
            if not accounts:
                return {"code": 40006, "message": "抖音搜索账号均在冷却中", "data": None}

            last_err = None
            registry = get_registry()
            for account_id in accounts:
                async with self._account_lock(f"acct:{account_id}"):
                    await self._throttle(account_id)
                    credential = registry.get_credential(account_id) or {}
                    cookie = credential.get("cookie", "")
                    if not cookie:
                        continue
                    try:
                        data = await _signed_search(
                            keyword, offset, page_size, cookie=cookie,
                            search_channel="aweme_user_web",
                        )
                        # 从 type=4 块提取用户列表
                        users = []
                        for block in data.get("data") or []:
                            if not isinstance(block, dict) or block.get("type") != 4:
                                continue
                            for user_entry in block.get("user_list") or []:
                                u = user_entry.get("user_info") or user_entry
                                if not u.get("sec_uid"):
                                    continue
                                avatar = (u.get("avatar_larger") or u.get("avatar_thumb") or {}).get("url_list", [""])[0]
                                users.append({
                                    "sec_uid": u.get("sec_uid", ""),
                                    "nickname": u.get("nickname", ""),
                                    "unique_id": u.get("unique_id", ""),
                                    "follower_count": u.get("follower_count", 0),
                                    "aweme_count": u.get("aweme_count", 0),
                                    "avatar": avatar,
                                    "signature": u.get("signature", ""),
                                })
                        payload = {
                            "keyword": keyword,
                            "total": len(users),
                            "cursor": str(offset + len(users)),
                            "has_more": len(users) >= page_size,
                            "users": users,
                            "cache_hit": False,
                            "account_id": account_id,
                        }
                        self._cache.set(cache_key, {"saved_at": time.time(), "payload": payload})
                        self._healthy(account_id)
                        return {"code": 0, "message": "success", "data": payload}
                    except Exception as e:
                        last_err = e
                    if self._handle_error(account_id, e):
                        continue
                    return {"code": 40006, "message": str(e), "data": None}

            return {"code": 40006, "message": f"抖音搜索暂无可用账号: {last_err}" if last_err else "抖音搜索暂无可用账号", "data": None}


_service: DouyinSearchService | None = None


def get_search_service() -> DouyinSearchService:
    global _service
    if _service is None:
        _service = DouyinSearchService()
    return _service
