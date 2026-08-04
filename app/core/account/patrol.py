from __future__ import annotations
import asyncio
import logging
from .registry import get_registry
from .strategy import KeepAliveStrategy

logger = logging.getLogger("collector.patrol")


class PatrolEngine:
    """单机异步保活巡检引擎

    职责：
      1. 定期对所有账号执行 keepalive 探活
      2. 探活失败 → 标记 relogin_needed
      3. 自动清理超过 7 天未存活的 relogin_needed 账号
      4. 支持并发限流
    """

    # relogin_needed 超过此天数未存活则自动删除
    AUTO_CLEANUP_DAYS = 7

    def __init__(self, interval_seconds: int = 300, max_concurrent: int = 10):
        self._interval = interval_seconds
        self._strategies: dict[str, KeepAliveStrategy] = {}
        self._task: asyncio.Task | None = None
        self._running = False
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
        await asyncio.sleep(30)
        while self._running:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("巡检异常")
            await asyncio.sleep(self._interval)

    async def _keepalive_one(self, rec: dict) -> bool:
        """单账号保活"""
        async with self._sem:
            aid = rec["account_id"]
            platform = rec["platform"]
            strategy = self._strategies.get(platform)
            if not strategy:
                return False
            registry = get_registry()
            try:
                credential = registry.get_credential(aid) or {}
                ok = await asyncio.to_thread(strategy.keepalive, aid, credential)
                if ok:
                    registry.touch(aid)
                    if rec.get("status") != "active":
                        registry.mark_active(aid)
                        logger.info("账号 %s 保活成功, 状态恢复为 active", aid)
                    return True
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

    async def _cleanup_stale_accounts(self):
        """自动清理超过 AUTO_CLEANUP_DAYS 未存活的 relogin_needed 账号"""
        registry = get_registry()
        from datetime import datetime, timezone
        import time as _time
        now = datetime.now(timezone.utc)
        count = 0
        for rec in registry.list_all():
            if rec.get("status") not in ("relogin_needed", "cookie_expired"):
                continue
            last_alive = rec.get("last_alive", "")
            if not last_alive:
                created = rec.get("created_at", "")
                if created:
                    try:
                        dt = datetime.strptime(created, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                        if (now - dt).days >= self.AUTO_CLEANUP_DAYS:
                            registry.delete(rec["account_id"])
                            count += 1
                            logger.info("自动清理过期账号 %s(%s), 创建于 %s", rec["account_id"], rec["platform"], created)
                    except: pass
                continue
            try:
                dt = datetime.strptime(last_alive, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                if (now - dt).days >= self.AUTO_CLEANUP_DAYS:
                    registry.delete(rec["account_id"])
                    count += 1
                    logger.info("自动清理过期账号 %s(%s), 最后存活 %s", rec["account_id"], rec["platform"], last_alive)
            except: pass
        if count:
            logger.info("本次清理 %d 个过期账号", count)

    async def _tick(self):
        registry = get_registry()
        # 先清理过期账号
        await self._cleanup_stale_accounts()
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
