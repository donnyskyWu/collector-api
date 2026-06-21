from __future__ import annotations
from typing import Any
from app.core.store import SqliteStore

ACCOUNTS_DB = "accounts.db"


class AccountRepository:
    """账号注册表持久化层(SQLite, 接口隔离——将来换PG只改此类)"""

    def __init__(self):
        self._store = SqliteStore(ACCOUNTS_DB)
        self._init_schema()

    def _init_schema(self):
        with self._store.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    nickname TEXT NOT NULL DEFAULT '',
                    credential TEXT NOT NULL DEFAULT '{}',
                    identity TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'active',
                    health TEXT NOT NULL DEFAULT '{}',
                    last_alive TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_accounts_platform ON accounts(platform);
                CREATE INDEX IF NOT EXISTS idx_accounts_status ON accounts(status);
            """)
            conn.commit()

    def insert_or_replace(self, account_id: str, platform: str, **fields: Any):
        """创建或替换账号 — ⚠️ 非部分更新！

        INSERT OR REPLACE 会先 DELETE 旧行再 INSERT 新行。
        所有未在 fields 中传入的列将被设置为默认值。
        如需部分更新，请使用 update_status / update_credential / touch。
        """
        # 防御: 阻止覆盖已存在账号 (调用方应使用 update 系列 API)
        with self._store.connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM accounts WHERE account_id = ?", (account_id,),
            ).fetchone()
            if existing:
                raise ValueError(
                    f"账号 {account_id} 已存在, 拒绝 INSERT OR REPLACE。"
                    f"请使用 update_credential / update_status / update_identity / touch 更新"
                )
        now = fields.pop("now", _now())
        with self._store.connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO accounts
                   (account_id, platform, nickname, credential, identity, status, health,
                    last_alive, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    account_id, platform,
                    fields.get("nickname", ""),
                    fields.get("credential", "{}"),
                    fields.get("identity", "{}"),
                    fields.get("status", "active"),
                    fields.get("health", "{}"),
                    fields.get("last_alive", ""),
                    fields.get("created_at", now),
                    now,
                ),
            )
            conn.commit()

    def find(self, account_id: str) -> dict | None:
        row = self._store.fetchone("SELECT * FROM accounts WHERE account_id=?", (account_id,))
        return dict(row) if row else None

    def find_all(self) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts ORDER BY created_at DESC")
        return [dict(r) for r in rows]

    def find_by_status(self, status: str) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts WHERE status=?", (status,))
        return [dict(r) for r in rows]

    def find_by_platform(self, platform: str) -> list[dict]:
        rows = self._store.fetchall("SELECT * FROM accounts WHERE platform=?", (platform,))
        return [dict(r) for r in rows]

    def update_status(self, account_id: str, status: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET status=?, updated_at=? WHERE account_id=?",
                (status, _now(), account_id),
            )
            conn.commit()

    def update_credential(self, account_id: str, credential: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET credential=?, updated_at=? WHERE account_id=?",
                (credential, _now(), account_id),
            )
            conn.commit()

    def update_identity(self, account_id: str, identity: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET identity=?, updated_at=? WHERE account_id=?",
                (identity, _now(), account_id),
            )
            conn.commit()

    def update_nickname(self, account_id: str, nickname: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET nickname=?, updated_at=? WHERE account_id=?",
                (nickname, _now(), account_id),
            )
            conn.commit()

    def touch(self, account_id: str):
        with self._store.connect() as conn:
            conn.execute(
                "UPDATE accounts SET last_alive=?, updated_at=? WHERE account_id=?",
                (_now(), _now(), account_id),
            )
            conn.commit()

    def delete(self, account_id: str) -> bool:
        with self._store.connect() as conn:
            cur = conn.execute("DELETE FROM accounts WHERE account_id=?", (account_id,))
            conn.commit()
            return cur.rowcount > 0

    def count_by_status(self) -> dict[str, int]:
        rows = self._store.fetchall("SELECT status, COUNT(*) as cnt FROM accounts GROUP BY status")
        return {r["status"]: r["cnt"] for r in rows}


def _now() -> str:
    # P1-9: 统一 UTC,避免容器 TZ 改变后排序错乱
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
