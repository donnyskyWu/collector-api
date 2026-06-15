from __future__ import annotations
import asyncio
import logging
from .registry import get_registry
from .strategy import KeepAliveStrategy

logger = logging.getLogger("collector.patrol")


class PatrolEngine:
    """单机异步保活巡检引擎"""

    def __init__(self, interval_seconds: int = 300):
        self._interval = interval_seconds
        self._strategies: dict[str, KeepAliveStrategy] = {}
        self._task: asyncio.Task | None = None
        self._running = False

    def register_strategy(self, strategy: KeepAliveStrategy):
        self._strategies[strategy.platform()] = strategy
        logger.info("注册保活策略: %s", strategy.platform())

    async def start(self):
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="patrol")
        logger.info("保活巡检引擎已启动(间隔 %d 秒)", self._interval)

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("保活巡检引擎已停止")

    async def _loop(self):
        await asyncio.sleep(30)  # 启动后先等30秒
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("巡检异常")
            await asyncio.sleep(self._interval)

    async def _tick(self):
        registry = get_registry()
        active_accounts = registry.list_all()  # 扫描所有账号
        count = 0
        for rec in active_accounts:
            aid = rec["account_id"]
            platform = rec["platform"]
            # active / cookie_expired / relogin_needed → 都尝试探活
            # circuit_broken 状态目前仅存在于 Guardian 内存中（断路器），
            # 不会写入 SQLite——因此此处不检查，避免死代码。

            strategy = self._strategies.get(platform)
            if not strategy:
                continue

            try:
                import json
                credential = json.loads(rec.get("credential", "{}"))
                ok = await asyncio.to_thread(strategy.keepalive, aid, credential)
                if ok:
                    registry.touch(aid)
                    # 恢复 active 状态 — 闭环：cookie_expired/relogin_needed 探活成功 → 自动恢复
                    if rec.get("status") != "active":
                        registry.mark_active(aid)
                        logger.info("账号 %s 保活成功, 状态恢复为 active", aid)
                    count += 1
                else:
                    if strategy.is_relogin_allowed():
                        new_cred = await asyncio.to_thread(strategy.relogin, aid)
                        if new_cred:
                            registry.update_credential(aid, new_cred)
                            registry.mark_active(aid)
                            continue
                    registry.mark_relogin_needed(aid)
            except Exception:
                logger.warning("账号 %s 保活异常", aid)

        logger.info("巡检完成: %d/%d 存活", count, len(active_accounts))
