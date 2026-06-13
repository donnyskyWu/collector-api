# tests/test_patrol.py
import pytest
from app.core.account.patrol import PatrolEngine
from app.core.account.strategy import KeepAliveStrategy


class AlwaysAliveStrategy(KeepAliveStrategy):
    def platform(self): return "test"
    def keepalive(self, account_id, credential): return True


@pytest.mark.asyncio
async def test_patrol_registers_strategy():
    engine = PatrolEngine(interval_seconds=999)
    engine.register_strategy(AlwaysAliveStrategy())
    assert "test" in engine._strategies


@pytest.mark.asyncio
async def test_patrol_start_stop():
    engine = PatrolEngine(interval_seconds=999)
    await engine.start()
    assert engine._running is True
    await engine.stop()
    assert engine._running is False
