from __future__ import annotations
import hmac
import logging
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from app.core.exceptions import AuthError
from app.config import settings

logger = logging.getLogger("collector.security")


# 旧的平台专属登录端点白名单（精确路径，不含子路径通配）
LEGACY_PLATFORM_LOGIN_PATHS = frozenset([
    # 旧平台登录端点，保留兼容；新端点 /api/v1/auth/* 必须 Bearer
    # 这些路径会在 lifespan 中按需注册
])


class APIAuthMiddleware(BaseHTTPMiddleware):
    EXCLUDED_PATHS = {
        "/", "/docs", "/openapi.json", "/redoc",
        "/api/health", "/api/stats", "/api/auth/keys",
        # K8s probes
        "/livez", "/readyz", "/metrics",
    }

    # P1-3: 收紧 PUBLIC_PREFIXES,只放真正公开的端点
    # 留桩端点也需认证 (防止未鉴权访问未实现接口探测)
    PUBLIC_PREFIXES = (
        # 旧版账号健康 (保持向后兼容,仅 dashboard 查询)
        "/api/accounts/",
        # 平台健康检查 (K8s probe 用,仅返回 200,无敏感数据)
        "/api/v1/internal/douyin/health",
    )

    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        try:
            # 跳过白名单
            if path in self.EXCLUDED_PATHS:
                return await call_next(request)

            # 公开前缀
            if any(path.startswith(p) for p in self.PUBLIC_PREFIXES):
                return await call_next(request)

            # 精确路径豁免（避免 /internal/ 启发式过宽）
            if path in LEGACY_PLATFORM_LOGIN_PATHS:
                return await call_next(request)

            auth = request.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                raise AuthError("认证失败: 缺少 Authorization: Bearer {token}")

            token = auth[len("Bearer "):]

            # 拒绝默认 token（防止"认证形同虚设"）
            if settings.API_TOKEN == "change-me-in-production":
                logger.error("API_TOKEN 未配置 (仍是默认值), 拒绝请求")
                raise AuthError("认证失败: 服务端 API_TOKEN 未配置")

            # 使用常量时间比较，防止时序攻击
            if not hmac.compare_digest(token, settings.API_TOKEN):
                raise AuthError("认证失败: Token 无效")

            request.state.api_token = token
            return await call_next(request)

        except AuthError as e:
            # P1-5: envelope 统一 (code/message/data/request_id/timestamp)
            from app.core.context import get_request_id
            import time
            return JSONResponse(
                status_code=e.http_status,
                content={
                    "code": e.code, "message": e.message, "data": None,
                    "request_id": get_request_id(),
                    "timestamp": int(time.time() * 1000),
                },
            )
