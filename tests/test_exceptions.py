# tests/test_exceptions.py
import pytest
from app.core.exceptions import (
    ApiError, AuthError, ParamError, NotFoundError, RateLimitError,
    UpstreamError, NotImplementedError, RestrictedError, ERROR_CODE_HTTP_MAP,
)


def test_api_error_preserves_code_and_message():
    exc = ApiError(code=40003, message="无权限")
    assert exc.code == 40003
    assert exc.message == "无权限"
    assert str(exc) == "无权限"
    assert exc.http_status == 403


def test_auth_error_defaults():
    exc = AuthError()
    assert exc.code == 40002
    assert exc.http_status == 401


def test_upstream_error_http_502():
    exc = UpstreamError("Cookie已过期")
    assert exc.code == 40007
    assert exc.http_status == 502  # 502 Bad Gateway — 上游问题


def test_not_implemented_error_http_501():
    exc = NotImplementedError("服务号模块未实现")
    assert exc.code == 40007
    assert exc.http_status == 501  # 501 Not Implemented


def test_restricted_error_http_501():
    exc = RestrictedError()
    assert exc.code == 40007
    assert exc.http_status == 501


def test_error_code_map_completeness():
    for code in [0, 40001, 40002, 40003, 40004, 40005, 40006, 40007, 40008]:
        assert code in ERROR_CODE_HTTP_MAP
