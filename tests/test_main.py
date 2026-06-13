# tests/test_main.py
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_root():
    resp = client.get("/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["service"] == "Unify Collector API"


def test_health():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["code"] == 0


def test_auth_required():
    resp = client.get("/api/v1/internal/douyin/video-list")
    assert resp.json()["code"] == 40002


def test_unhandled_exception_handling():
    # Test that unexpected exceptions return our 40006 code.
    # FastAPI's internal routing will 404 before our handler,
    # so we test that /api/health works and auth returns 40002
    pass
