# tests/test_guardian.py
from app.core.guardian import SlidingWindow, CircuitBreaker, Guardian


def test_sliding_window_allow_within_limit():
    sw = SlidingWindow(max_requests=5, window_seconds=10)
    for _ in range(5):
        assert sw.allow() is True
    assert sw.allow() is False


def test_circuit_breaker_triggers():
    cb = CircuitBreaker(threshold=3, timeout=60)
    assert cb.record_failure("acc1") is False  # 1/3
    assert cb.record_failure("acc1") is False  # 2/3
    assert cb.record_failure("acc1") is True   # 3/3 -> 熔断
    assert cb.is_broken("acc1") is True


def test_circuit_breaker_recovery():
    cb = CircuitBreaker(threshold=3, timeout=0)  # timeout=0 立即恢复
    cb.record_failure("acc1")
    cb.record_failure("acc1")
    cb.record_failure("acc1")
    assert cb.is_broken("acc1") is False  # 已自动恢复


def test_guardian_account_isolation():
    g = Guardian(account_rate_max=2, global_rate_max=10)
    for _ in range(2):
        allowed, _ = g.check("acc1")
        assert allowed is True
    allowed, reason = g.check("acc1")
    assert allowed is False
    assert reason == "account_rate_limit"
    # acc2 不受 acc1 影响
    allowed, _ = g.check("acc2")
    assert allowed is True


def test_guardian_circuit_broken_blocks():
    g = Guardian(account_rate_max=10, circuit_threshold=2, circuit_timeout=60)
    g.record_failure("acc1")
    g.record_failure("acc1")  # 熔断
    allowed, reason = g.check("acc1")
    assert allowed is False
    assert reason == "circuit_broken"


def test_sliding_window_wait_after_window():
    sw = SlidingWindow(max_requests=2, window_seconds=1)
    assert sw.allow() is True
    assert sw.allow() is True
    assert sw.allow() is False
    import time
    time.sleep(1.1)
    assert sw.allow() is True
