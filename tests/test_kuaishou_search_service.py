import pytest

import platforms.kuaishou.search_service as module
from platforms.kuaishou.search_service import KuaishouSearchService


class MemoryStore:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


class Registry:
    def list_by_platform(self, platform):
        assert platform == "kuaishou_front"
        return [
            {"account_id": "a", "status": "active"},
            {"account_id": "b", "status": "active"},
        ]

    def get_credential(self, account_id):
        return {"cookie": account_id}


@pytest.mark.asyncio
async def test_frequency_control_switches_account_and_caches(monkeypatch):
    service = KuaishouSearchService()
    service._cache = MemoryStore()
    service._state = MemoryStore()
    calls = []

    async def fake_search(keyword, page, cookie=None):
        calls.append(cookie)
        if cookie == "a":
            return {"code": 40006, "message": "快手搜索受限 (result=50)", "data": None}
        return {"code": 0, "message": "success", "data": {"videos": [{"photo_id": "1"}]}}

    monkeypatch.setattr(module, "get_registry", lambda: Registry())
    monkeypatch.setattr(module, "search", fake_search)

    first = await service.run("美食", preferred_id="a")
    second = await service.run("美食", preferred_id="a")

    assert calls == ["a", "b"]
    assert first["data"]["account_id"] == "b"
    assert second["data"]["cache_hit"] is True
    assert service._state.get("a")["cooldown_until"] > 0
