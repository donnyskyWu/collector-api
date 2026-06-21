from __future__ import annotations
import time
import uuid
import logging
from collections import defaultdict
from threading import Lock
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("collector.middleware")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-Id", f"req_{uuid.uuid4().hex[:12]}")
        request.state.request_id = request_id
        # P1-4: 同时设到 contextvars,让响应工厂 (ok/_ok) 能拿到
        from app.core.context import set_request_id
        set_request_id(request_id)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.time()
        response = await call_next(request)
        elapsed = time.time() - start
        # 记录 HTTP 指标
        try:
            from app.core.metrics import inc_http_request, observe_http_request
            route = request.url.path.split("?")[0] or "/"
            inc_http_request(request.method, route, response.status_code)
            observe_http_request(request.method, route, elapsed)
        except Exception:
            pass  # 指标不可用不影响主流程
        logger.info(
            "%s %s -> %s (%.2fs)",
            request.method, request.url.path, response.status_code, elapsed,
        )
        return response


# ─── 限流中间件 ──────────────────────────────────────

class _SlidingWindowCounter:
    """线程安全的滑动窗口计数器 (按 key + 时间桶)"""

    def __init__(self, window_seconds: int = 60):
        self.window = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def check_and_add(self, key: str, max_count: int) -> bool:
        """检查并加一次。返回 True=允许, False=超限"""
        if max_count <= 0:  # 0 表示无限
            return True
        now = time.time()
        cutoff = now - self.window
        with self._lock:
            timestamps = self._buckets[key]
            # 清理过期
            self._buckets[key] = [t for t in timestamps if t > cutoff]
            if len(self._buckets[key]) >= max_count:
                return False
            self._buckets[key].append(now)
            return True

    def reset(self, key: str):
        with self._lock:
            self._buckets.pop(key, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """限流中间件: per-token + per-IP
    滑动窗口 60 秒, 超过限制返 429。
    """
    EXEMPT_PATHS = {
        "/", "/docs", "/openapi.json", "/redoc",
        "/api/health", "/api/stats", "/api/auth/keys",
        "/livez", "/readyz", "/metrics",
    }

    def __init__(self, app):
        super().__init__(app)
        from app.config import settings
        self._per_min = settings.API_RATE_LIMIT_PER_MIN
        self._per_ip_min = settings.API_RATE_LIMIT_PER_IP_PER_MIN
        # P1-6: 信任代理白名单 (逗号分隔, 留空=不信任 XFF)
        self._trusted_proxies = {
            ip.strip() for ip in settings.TRUSTED_PROXIES.split(",")
            if ip.strip()
        }
        self._counter = _SlidingWindowCounter(60)
        self._ip_counter = _SlidingWindowCounter(60)

    @staticmethod
    def _err_envelope(request: Request, code: int, message: str, status: int,
                      limit: int = 60, remaining: int = 0):
        """P1-5: 统一错误响应 envelope (code/message/data/request_id/timestamp)
        P2-6: 加 X-RateLimit-* / Retry-After 头 (限流场景)
        """
        rid = getattr(request.state, "request_id", "")
        import time
        return JSONResponse(
            status_code=status,
            content={
                "code": code,
                "message": message,
                "data": None,
                "request_id": rid,
                "timestamp": int(time.time() * 1000),
            },
            headers={
                "Retry-After": "60",
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": str(remaining),
                "X-RateLimit-Reset": str(int(time.time()) + 60),
            },
        )

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in self.EXEMPT_PATHS:
            return await call_next(request)

        # 1. per-IP 限流
        # P1-6: 只在直连 IP 是受信任代理时才解析 XFF
        direct_ip = request.client.host if request.client else "unknown"
        if self._trusted_proxies and direct_ip in self._trusted_proxies:
            xff = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            client_ip = xff or direct_ip
        else:
            client_ip = direct_ip
        if not self._ip_counter.check_and_add(f"ip:{client_ip}", self._per_ip_min):
            return self._err_envelope(
                request, 40005,
                f"IP 请求频率超限, 限 {self._per_ip_min} 次/分钟", 429,
                limit=self._per_ip_min, remaining=0
            )

        # 2. per-token 限流
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
            token_key = f"token:{token[:8]}"
            if not self._counter.check_and_add(token_key, self._per_min):
                return self._err_envelope(
                    request, 40005,
                    f"Token 请求频率超限, 限 {self._per_min} 次/分钟", 429,
                    limit=self._per_min, remaining=0
                )

        return await call_next(request)
