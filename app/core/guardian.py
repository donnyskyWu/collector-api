from __future__ import annotations
import logging
import time
import threading
import random
from typing import Optional
from app.config import settings

logger = logging.getLogger("collector.guardian")


class SlidingWindow:
    """滑动窗口限流器"""
    def __init__(self, max_requests: int, window_seconds: int = 60):
        self._max = max_requests
        self._window = window_seconds
        self._timestamps: list[float] = []
        self._lock = threading.Lock()

    def allow(self) -> bool:
        now = time.time()
        cutoff = now - self._window
        with self._lock:
            self._timestamps = [t for t in self._timestamps if t > cutoff]
            if len(self._timestamps) >= self._max:
                return False
            self._timestamps.append(now)
            return True

    def remaining(self) -> int:
        now = time.time()
        cutoff = now - self._window
        with self._lock:
            self._timestamps = [t for t in self._timestamps if t > cutoff]
            return max(0, self._max - len(self._timestamps))

    def wait(self, jitter_min: float = 1.0, jitter_max: float = 3.0):
        """等待窗口内有配额(含随机抖动，模仿人类操作节奏)"""
        while not self.allow():
            time.sleep(random.uniform(jitter_min, jitter_max))


class CircuitBreaker:
    """账号级断路器"""
    def __init__(self, threshold: int = 5, timeout: int = 300):
        self._records: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._threshold = threshold
        self._timeout = timeout

    def record_failure(self, account_id: str) -> bool:
        with self._lock:
            rec = self._records.setdefault(
                account_id, {"fail_count": 0, "break_until": 0.0}
            )
            rec["fail_count"] += 1
            if rec["fail_count"] >= self._threshold:
                rec["break_until"] = time.time() + self._timeout
                logger.warning("账号 %s 触发熔断！冷却 %d 秒", account_id, self._timeout)
                return True
            logger.warning("账号 %s 请求失败 (%d/%d)", account_id, rec["fail_count"], self._threshold)
            return False

    def record_success(self, account_id: str):
        with self._lock:
            rec = self._records.get(account_id)
            if rec:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0

    def is_broken(self, account_id: str) -> bool:
        with self._lock:
            rec = self._records.get(account_id)
            if not rec:
                return False
            if rec["break_until"] > time.time():
                return True
            if rec["break_until"] > 0:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0
            return False

    def reset(self, account_id: str):
        with self._lock:
            rec = self._records.get(account_id)
            if rec:
                rec["fail_count"] = 0
                rec["break_until"] = 0.0
                logger.info("账号 %s 熔断已重置", account_id)

    def broken_count(self) -> int:
        now = time.time()
        with self._lock:
            return sum(1 for r in self._records.values() if r["break_until"] > now)

    def get_broken_accounts(self) -> dict[str, float]:
        now = time.time()
        with self._lock:
            return {aid: r["break_until"] for aid, r in self._records.items()
                    if r["break_until"] > now}


class Guardian:
    """防封管理器(单例，各平台传参实例化)"""
    def __init__(
        self,
        account_rate_max: int = 10,
        global_rate_max: int = 50,
        circuit_threshold: int = 5,
        circuit_timeout: int = 300,
    ):
        self._account_limiters: dict[str, SlidingWindow] = {}
        self._global_limiter = SlidingWindow(global_rate_max)
        self._circuit_breaker = CircuitBreaker(circuit_threshold, circuit_timeout)
        self._account_rate_max = account_rate_max
        self._lock = threading.Lock()

    def _get_limiter(self, account_id: str) -> SlidingWindow:
        with self._lock:
            if account_id not in self._account_limiters:
                self._account_limiters[account_id] = SlidingWindow(self._account_rate_max)
            return self._account_limiters[account_id]

    def check(self, account_id: str) -> tuple[bool, str]:
        if self._circuit_breaker.is_broken(account_id):
            return False, "circuit_broken"
        if not self._get_limiter(account_id).allow():
            return False, "account_rate_limit"
        if not self._global_limiter.allow():
            return False, "global_rate_limit"
        return True, "ok"

    def acquire(self, account_id: str):
        """阻塞等待配额，成功后记录(含随机抖动)"""
        while True:
            allowed, reason = self.check(account_id)
            if allowed:
                time.sleep(random.uniform(0.5, 1.5))
                return
            if reason == "circuit_broken":
                raise RuntimeError(f"账号 {account_id} 处于熔断状态")
            time.sleep(random.uniform(1.0, 3.0))

    def record_success(self, account_id: str):
        self._circuit_breaker.record_success(account_id)

    def record_failure(self, account_id: str) -> bool:
        return self._circuit_breaker.record_failure(account_id)

    def is_broken(self, account_id: str) -> bool:
        return self._circuit_breaker.is_broken(account_id)

    def reset(self, account_id: str):
        self._circuit_breaker.reset(account_id)
