from __future__ import annotations
import asyncio
import logging
from .registry import get_registry
from .strategy import KeepAliveStrategy

logger = logging.getLogger("collector.patrol")


class PatrolEngine:
    """单机异步保活巡检引擎

    P1-7: 改为 asyncio.gather 并发 + Semaphore 限流,
    100 账号场景下能在 interval 内完成所有保活
    """

    def __init__(self, interval_seconds: int = 300, max_concurrent: int = 10):
        self._interval = interval_seconds
        self._strategies: dict[str, KeepAliveStrategy] = {}
        self._task: asyncio.Task | None = None
        self._running = False
        # P1-7: 同一时刻最多 N 个账号并发保活,避免线程池被 Playwright 占满
        self._sem = asyncio.Semaphore(max_concurrent)

    def register_strategy(self, strategy: KeepAliveStrategy):
        self._strategies[strategy.platform()] = strategy
        logger.info("注册保活策略: %s", strategy.platform())

    async def start(self):
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="patrol")
        logger.info("保活巡检引擎已启动(间隔 %d 秒, 最大并发 %d)",
                    self._interval, self._sem._value)

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (asyncio.CancelledError, asyncio.TimeoutError):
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

    async def _keepalive_one(self, rec: dict) -> bool:
        """单账号保活 (供 gather 调度,Semaphore 限流)"""
        async with self._sem:
            aid = rec["account_id"]
            platform = rec["platform"]
            strategy = self._strategies.get(platform)
            if not strategy:
                return False
            registry = get_registry()
            try:
                # P1-7: 改用 get_credential (走解密)
                credential = registry.get_credential(aid) or {}
                ok = await asyncio.to_thread(strategy.keepalive, aid, credential)
                if ok:
                    registry.touch(aid)
                    if rec.get("status") != "active":
                        registry.mark_active(aid)
                        logger.info("账号 %s 保活成功, 状态恢复为 active", aid)
                    return True
                # 失败: 尝试 relogin
                if strategy.is_relogin_allowed():
                    new_cred = await asyncio.to_thread(strategy.relogin, aid)
                    if new_cred:
                        registry.update_credential(aid, new_cred)
                        registry.mark_active(aid)
                        return True
                registry.mark_relogin_needed(aid)
                return False
            except Exception:
                logger.warning("账号 %s 保活异常", aid)
                return False

    async def _tick(self):
        registry = get_registry()
        active_accounts = registry.list_all()
        if not active_accounts:
            return

        # P1-7: 并发调度所有账号保活 (Semaphore 限流)
        results = await asyncio.gather(
            *(self._keepalive_one(rec) for rec in active_accounts),
            return_exceptions=True,
        )
        alive = sum(1 for r in results if r is True)
        # 统计指标
        try:
            from app.core.metrics import set_accounts_by_status
            by_status = {}
            for rec in active_accounts:
                rec2 = registry.get(rec["account_id"])
                s = rec2.get("status", "unknown") if rec2 else "unknown"
                by_status[s] = by_status.get(s, 0) + 1
            set_accounts_by_status(by_status)
        except Exception:
            pass

        logger.info("巡检完成: %d/%d 存活", alive, len(active_accounts))
