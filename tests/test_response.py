# tests/test_response.py
from app.models.common import ApiResponse


def test_api_response_success_envelope():
    resp = ApiResponse(code=0, message="success", data={"key": "val"},
                       request_id="req_001", timestamp=1715670000000)
    body = resp.model_dump()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["data"] == {"key": "val"}
    assert body["request_id"] == "req_001"
    assert body["timestamp"] == 1715670000000


def test_api_response_null_data():
    resp = ApiResponse(code=40001, message="参数错误", request_id="req_002",
                       timestamp=1715670000000)
    body = resp.model_dump()
    assert body["data"] is None


def test_api_response_generic_type():
    resp = ApiResponse[dict](data={"title": "test"})
    assert resp.data["title"] == "test"
