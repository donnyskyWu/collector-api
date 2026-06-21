"""Prometheus 指标

提供全局单例指标对象，业务代码各处 import 使用。
集成 prometheus_client 库，暴露在 /metrics 端点。
"""

from __future__ import annotations
import os
import time
from threading import Lock

# 可选依赖: prometheus_client (启动时如果缺失则禁用指标)
try:
    from prometheus_client import Counter, Histogram, Gauge, Info
    _METRICS_ENABLED = True
except ImportError:  # pragma: no cover
    _METRICS_ENABLED = False


_singleton_lock = Lock()
_state: dict = {"counters": {}, "histograms": {}, "gauges": {}, "info": {}}


def _ensure_counters(name: str, labels: list[str] | None = None):
    if not _METRICS_ENABLED:
        return None
    with _singleton_lock:
        if name not in _state["counters"]:
            _state["counters"][name] = Counter(name, name, labels or [])
        return _state["counters"][name]


def _ensure_histogram(name: str, labels: list[str] | None = None,
                       buckets: tuple = (10, 30, 60, 120, 180, 300)):
    if not _METRICS_ENABLED:
        return None
    with _singleton_lock:
        if name not in _state["histograms"]:
            _state["histograms"][name] = Histogram(name, name, labels or [], buckets=buckets)
        return _state["histograms"][name]


def _ensure_gauge(name: str, labels: list[str] | None = None):
    if not _METRICS_ENABLED:
        return None
    with _singleton_lock:
        if name not in _state["gauges"]:
            _state["gauges"][name] = Gauge(name, name, labels or [])
        return _state["gauges"][name]


# ─── 预定义业务指标 ─────────────────────────────────

def inc_qr_created(platform: str, mode: str):
    c = _ensure_counters("qr_sessions_created_total", ["platform", "mode"])
    if c: c.labels(platform=platform, mode=mode).inc()


def inc_qr_confirmed(platform: str):
    c = _ensure_counters("qr_sessions_confirmed_total", ["platform"])
    if c: c.labels(platform=platform).inc()


def inc_qr_expired(platform: str, reason: str):
    c = _ensure_counters("qr_sessions_expired_total", ["platform", "reason"])
    if c: c.labels(platform=platform, reason=reason).inc()


def observe_qr_duration(platform: str, outcome: str, seconds: float):
    h = _ensure_histogram("qr_session_duration_seconds", ["platform", "outcome"],
                          buckets=(5, 10, 30, 60, 120, 180, 300, 600))
    if h: h.labels(platform=platform, outcome=outcome).observe(seconds)


def set_qr_active(platform: str, count: int):
    g = _ensure_gauge("qr_sessions_active", ["platform"])
    if g: g.labels(platform=platform).set(count)


def inc_account_keepalive(platform: str, outcome: str):
    """outcome: success / fail / timeout / freq_control"""
    c = _ensure_counters("account_keepalive_attempts_total", ["platform", "outcome"])
    if c: c.labels(platform=platform, outcome=outcome).inc()


def inc_platform_upstream_error(platform: str, code: str):
    c = _ensure_counters("platform_upstream_errors_total", ["platform", "code"])
    if c: c.labels(platform=platform, code=code).inc()


def observe_platform_upstream(platform: str, endpoint: str, seconds: float):
    h = _ensure_histogram("platform_upstream_latency_seconds", ["platform", "endpoint"],
                          buckets=(0.1, 0.5, 1, 2, 5, 10, 30))
    if h: h.labels(platform=platform, endpoint=endpoint).observe(seconds)


def inc_http_request(method: str, route: str, status: int):
    c = _ensure_counters("http_requests_total", ["method", "route", "status"])
    if c: c.labels(method=method, route=route, status=str(status)).inc()


def observe_http_request(method: str, route: str, seconds: float):
    h = _ensure_histogram("http_request_duration_seconds", ["method", "route"],
                          buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10))
    if h: h.labels(method=method, route=route).observe(seconds)


def inc_auth_failure(reason: str):
    c = _ensure_counters("auth_failures_total", ["reason"])
    if c: c.labels(reason=reason).inc()


def set_accounts_by_status(platform: str, status: str, count: int):
    g = _ensure_gauge("accounts_total", ["platform", "status"])
    if g: g.labels(platform=platform, status=status).set(count)


# ─── 进程级指标 ─────────────────────────────────

def update_process_metrics():
    """更新进程级指标 (在 lifespan 中定期调用)"""
    import resource
    try:
        rusage = resource.getrusage(resource.RUSAGE_SELF)
        rss_mb = rusage.ru_maxrss / 1024  # macOS/Linux KB → MB
        if rusage.ru_maxrss < 10 * 1024 * 1024:  # Linux 是 KB
            rss_mb = rusage.ru_maxrss / 1024
        else:  # macOS 是 bytes
            rss_mb = rusage.ru_maxrss / 1024 / 1024
    except Exception:
        rss_mb = 0

    g = _ensure_gauge("process_resident_memory_bytes")
    if g: g.set(rss_mb * 1024 * 1024)

    # Open FDs
    import os as _os
    try:
        fds = len(_os.listdir("/proc/self/fd")) if _os.path.isdir("/proc/self/fd") else 0
        g = _ensure_gauge("process_open_fds")
        if g: g.set(fds)
    except Exception:
        pass


def get_metrics():
    """返回指标对象用于测试 (或返回空 dict)"""
    return _state


def is_metrics_enabled() -> bool:
    return _METRICS_ENABLED
