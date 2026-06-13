# tests/test_account.py
import pytest
from app.core.account.repository import AccountRepository
from app.core.account.registry import AccountRegistry
from app.core.account.strategy import KeepAliveStrategy


class MockStrategy(KeepAliveStrategy):
    def platform(self) -> str:
        return "mock"
    def keepalive(self, account_id, credential) -> bool:
        return True


@pytest.fixture
def repo():
    r = AccountRepository()
    with r._store.connect() as conn:
        conn.execute("DELETE FROM accounts")
        conn.commit()
    return r


@pytest.fixture
def registry(repo):
    return AccountRegistry(repository=repo)


def test_create_account(registry):
    aid = registry.create("douyin", {"cookie": "test_cookie"}, nickname="测试号")
    assert aid.startswith("acc_douyin_")
    rec = registry.get(aid)
    assert rec["platform"] == "douyin"
    assert rec["status"] == "active"


def test_status_lifecycle(registry):
    aid = registry.create("bilibili", {"cookie": "b_cookie"})
    registry.mark_expired(aid)
    assert registry.get(aid)["status"] == "cookie_expired"
    registry.mark_relogin_needed(aid)
    assert registry.get(aid)["status"] == "relogin_needed"
    registry.mark_active(aid)
    assert registry.get(aid)["status"] == "active"


def test_health_summary(registry):
    aid = registry.create("douyin", {"cookie": "c1"})
    registry.mark_expired(aid)
    summary = registry.health_summary()
    assert summary["active"] == 0
    assert summary["cookie_expired"] == 1


def test_mock_strategy():
    s = MockStrategy()
    assert s.platform() == "mock"
    assert s.keepalive("any", {}) is True
