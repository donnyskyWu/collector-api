from __future__ import annotations

# 错误码 → HTTP 状态码映射
# 第一性: HTTP 状态码服务基础设施, body code 忠于文档
ERROR_CODE_HTTP_MAP: dict[int, int] = {
    0: 200,
    40001: 400,  # 参数错误
    40002: 401,  # 认证失败
    40003: 403,  # 权限不足
    40004: 404,  # 资源不存在
    40005: 429,  # 频率超限
    40006: 500,  # 服务器内部错误(真·我方故障)
    40007: 502,  # 上游采集失败(平台抽风/Cookie失效/熔断)
    40008: 504,  # 请求超时(上游超时)
}

# 特殊语义码
NOT_IMPLEMENTED_CODE = 40007   # 留桩未实现(HTTP 501)
RESTRICTED_CODE = 40007        # 受限-依赖后台通道未接入(HTTP 501)


class ApiError(Exception):
    """业务异常，携带文档错误码"""

    def __init__(self, code: int, message: str, http_status: int | None = None):
        self.code = code
        self.message = message
        self.http_status = http_status or ERROR_CODE_HTTP_MAP.get(code, 500)

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"{type(self).__name__}(code={self.code}, message={self.message!r})"


class AuthError(ApiError):
    def __init__(self, message: str = "认证失败"):
        super().__init__(code=40002, message=message, http_status=401)


class ParamError(ApiError):
    def __init__(self, message: str = "参数错误"):
        super().__init__(code=40001, message=message, http_status=400)


class NotFoundError(ApiError):
    def __init__(self, message: str = "资源不存在"):
        super().__init__(code=40004, message=message, http_status=404)


class RateLimitError(ApiError):
    def __init__(self, message: str = "请求频率超限"):
        super().__init__(code=40005, message=message, http_status=429)


class UpstreamError(ApiError):
    """上游平台采集失败(平台风控/Cookie失效/熔断)"""
    def __init__(self, message: str = "上游采集失败"):
        super().__init__(code=40007, message=message, http_status=502)


class NotImplementedError(ApiError):
    """留桩未实现"""
    def __init__(self, message: str = "功能未实现"):
        super().__init__(code=NOT_IMPLEMENTED_CODE, message=message, http_status=501)


class RestrictedError(ApiError):
    """依赖后台数据通道，当前未接入"""
    def __init__(self, message: str = "该指标依赖创作者后台数据通道，当前未接入"):
        super().__init__(code=RESTRICTED_CODE, message=message, http_status=501)
