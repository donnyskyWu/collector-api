from __future__ import annotations
import logging
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from app.core.exceptions import AuthError
from app.config import settings

logger = logging.getLogger("collector.security")


class APIAuthMiddleware(BaseHTTPMiddleware):
    EXCLUDED_PATHS = {"/", "/docs", "/openapi.json", "/redoc", "/api/health", "/api/stats", "/api/auth/keys"}

    PUBLIC_PREFIXES = (
        # 外部采集端点（规范要求 API Key，当前宽松放行）
        "/api/v1/external/",
        # 留桩端点（返回 501，无需认证）
        "/api/v1/internal/wechat-service/",
        "/api/v1/internal/wecom/",
        # 账号健康仪表盘（聚合平台查询）
        "/api/accounts/",
        # 平台健康检查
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

            # 平台登录类端点跳过(无账号时无法带token)
            if any(path.endswith(s) for s in ("/qrcode", "/poll", "/cookie", "/login")):
                return await call_next(request)

            auth = request.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                raise AuthError("认证失败: 缺少 Authorization: Bearer {token}")

            token = auth[len("Bearer "):]
            if token != settings.API_TOKEN and settings.API_TOKEN != "change-me-in-production":
                raise AuthError("认证失败: Token 无效")

            request.state.api_token = token
            return await call_next(request)

        except AuthError as e:
            return JSONResponse(
                status_code=e.http_status,
                content={"code": e.code, "message": e.message},
            )
