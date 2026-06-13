# tests/test_middleware.py
import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from app.core.middleware import RequestIdMiddleware, RequestLogMiddleware
from app.core.security import APIAuthMiddleware
from app.config import settings


@pytest.fixture
def app():
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(APIAuthMiddleware)

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/v1/internal/douyin/video-list")
    async def protected_endpoint():
        return {"data": "ok"}

    return app


def test_health_bypasses_auth(app):
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200


def test_request_id_injected(app):
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert "X-Request-Id" in resp.headers


def test_protected_endpoint_rejects_no_token(app):
    with TestClient(app) as client:
        resp = client.get("/api/v1/internal/douyin/video-list")
    assert resp.status_code == 401


def test_protected_endpoint_accepts_valid_token(app):
    with TestClient(app) as client:
        resp = client.get(
            "/api/v1/internal/douyin/video-list",
            headers={"Authorization": f"Bearer {settings.API_TOKEN}"}
        )
    assert resp.status_code == 200
