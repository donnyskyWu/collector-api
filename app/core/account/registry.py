from __future__ import annotations
import json
import secrets
import logging
from .repository import AccountRepository

logger = logging.getLogger("collector.account")

ACCOUNT_STATUSES = ("active", "cookie_expired", "circuit_broken", "relogin_needed")


class AccountRegistry:
    """账号注册表(状态机+业务逻辑, 依赖Repository做持久化)"""

    def __init__(self, repository: AccountRepository | None = None):
        self._repo = repository or AccountRepository()

    def create(self, platform: str, credential: dict, identity: dict | None = None,
               nickname: str = "") -> str:
        account_id = f"acc_{platform}_{secrets.token_hex(8)}"
        # 加密 credential (如果配置了 CREDENTIAL_FERNET_KEY)
        from app.core.crypto import encrypt_credential
        self._repo.insert_or_replace(
            account_id=account_id,
            platform=platform,
            nickname=nickname,
            credential=encrypt_credential(credential),
            identity=json.dumps(identity or {}, ensure_ascii=False),
            status="active",
        )
        logger.info("账号 %s(%s) 创建成功", account_id, platform)
        return account_id

    def get(self, account_id: str) -> dict | None:
        rec = self._repo.find(account_id)
        if rec:
            # 解密 credential (如果加密)
            from app.core.crypto import decrypt_credential, is_encryption_enabled
            if is_encryption_enabled() and rec.get("credential"):
                try:
                    rec["credential"] = decrypt_credential(rec["credential"])
                except Exception:
                    pass
        return rec

    def list_all(self) -> list[dict]:
        return self._repo.find_all()

    def list_by_platform(self, platform: str) -> list[dict]:
        return self._repo.find_by_platform(platform)

    def list_needing_relogin(self) -> list[dict]:
        return self._repo.find_by_status("relogin_needed")

    def health_summary(self) -> dict:
        counts = self._repo.count_by_status()
        return {
            "total": sum(counts.values()),
            "active": counts.get("active", 0),
            "cookie_expired": counts.get("cookie_expired", 0),
            "circuit_broken": counts.get("circuit_broken", 0),
            "relogin_needed": counts.get("relogin_needed", 0),
        }

    def mark_expired(self, account_id: str):
        logger.warning("账号 %s 标记为 cookie_expired", account_id)
        self._repo.update_status(account_id, "cookie_expired")

    def mark_relogin_needed(self, account_id: str):
        logger.warning("账号 %s 标记为 relogin_needed", account_id)
        self._repo.update_status(account_id, "relogin_needed")

    def mark_active(self, account_id: str):
        self._repo.update_status(account_id, "active")

    def update_credential(self, account_id: str, credential: dict):
        from app.core.crypto import encrypt_credential
        self._repo.update_credential(
            account_id, encrypt_credential(credential)
        )

    def update_identity(self, account_id: str, identity: dict):
        self._repo.update_identity(
            account_id, json.dumps(identity, ensure_ascii=False)
        )

    def update_nickname(self, account_id: str, nickname: str):
        self._repo.update_nickname(account_id, nickname)

    def touch(self, account_id: str):
        self._repo.touch(account_id)

    def delete(self, account_id: str) -> bool:
        return self._repo.delete(account_id)

    def get_credential(self, account_id: str) -> dict | None:
        rec = self._repo.find(account_id)
        if not rec:
            return None
        # P0-3: 必须走解密,不能直接 json.loads (Fernet 启用后存的是 token 不是 JSON)
        from app.core.crypto import decrypt_credential
        try:
            return decrypt_credential(rec["credential"])
        except Exception:
            return {}


_registry: AccountRegistry | None = None


def get_registry() -> AccountRegistry:
    global _registry
    if _registry is None:
        _registry = AccountRegistry()
    return _registry
