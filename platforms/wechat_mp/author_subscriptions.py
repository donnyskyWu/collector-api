"""微信公众号作者订阅、同步周期和调度状态。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import secrets
from typing import Callable

from app.core.store import SqliteStore

logger = logging.getLogger("collector.wechat_mp.authors")


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _text(value: datetime | None = None) -> str:
    return (value or _now_dt()).isoformat(timespec="microseconds")


def _normalize(value: str) -> str:
    return "".join(str(value).lower().split())


class AuthorRepository:
    def __init__(self, db_name: str = "wechat_mp_authors.db"):
        self._store = SqliteStore(db_name)
        with self._store.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS wechat_mp_authors (
                    author_id TEXT PRIMARY KEY,
                    account_name TEXT NOT NULL,
                    normalized_name TEXT UNIQUE NOT NULL,
                    fakeid TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    sync_interval_minutes INTEGER NOT NULL DEFAULT 360,
                    sync_limit INTEGER NOT NULL DEFAULT 10,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_task_id TEXT NOT NULL DEFAULT '',
                    last_attempt_at TEXT NOT NULL DEFAULT '',
                    last_success_at TEXT NOT NULL DEFAULT '',
                    last_collected INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    next_run_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_wechat_mp_authors_due
                ON wechat_mp_authors(enabled, next_run_at);
            """)
            connection.commit()

    def register(
        self,
        account_name: str,
        interval_minutes: int = 360,
        sync_limit: int = 10,
        fakeid: str = "",
    ) -> tuple[dict, bool]:
        name = str(account_name).strip()
        key = _normalize(name)
        if not key:
            raise ValueError("公众号名称不能为空")
        interval = max(int(interval_minutes), 10)
        limit = min(max(int(sync_limit), 1), 100)
        existing_id = ""
        with self._store.connect() as connection:
            row = connection.execute(
                "SELECT author_id FROM wechat_mp_authors WHERE normalized_name=?", (key,),
            ).fetchone()
            if row:
                existing_id = row["author_id"]
                connection.execute(
                    """UPDATE wechat_mp_authors
                       SET account_name=?, fakeid=CASE WHEN ?='' THEN fakeid ELSE ? END,
                           sync_interval_minutes=?, sync_limit=?, updated_at=?
                       WHERE author_id=?""",
                    (name, fakeid, fakeid, interval, limit, _text(), row["author_id"]),
                )
                connection.commit()
            else:
                author_id = f"wma_{secrets.token_hex(8)}"
                now = _text()
                connection.execute(
                    """INSERT INTO wechat_mp_authors
                       (author_id,account_name,normalized_name,fakeid,sync_interval_minutes,
                        sync_limit,next_run_at,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (author_id, name, key, fakeid, interval, limit, now, now, now),
                )
                connection.commit()
        if existing_id:
            return self.get(existing_id) or {}, False
        return self.get(author_id) or {}, True

    def get(self, author_id: str) -> dict | None:
        row = self._store.fetchone(
            "SELECT * FROM wechat_mp_authors WHERE author_id=?", (author_id,),
        )
        return self._record(row)

    def find_by_name(self, account_name: str) -> dict | None:
        row = self._store.fetchone(
            "SELECT * FROM wechat_mp_authors WHERE normalized_name=?",
            (_normalize(account_name),),
        )
        return self._record(row)

    def list_all(self) -> list[dict]:
        rows = self._store.fetchall(
            "SELECT * FROM wechat_mp_authors ORDER BY created_at DESC"
        )
        return [self._record(row) for row in rows]

    def list_due(self) -> list[dict]:
        rows = self._store.fetchall(
            """SELECT * FROM wechat_mp_authors
               WHERE enabled=1 AND next_run_at<=?
               ORDER BY next_run_at, created_at""",
            (_text(),),
        )
        return [self._record(row) for row in rows]

    def update(
        self,
        author_id: str,
        enabled: bool | None = None,
        interval_minutes: int | None = None,
        sync_limit: int | None = None,
    ) -> dict:
        current = self.get(author_id)
        if not current:
            raise KeyError("公众号作者不存在")
        interval = (
            current["sync_interval_minutes"]
            if interval_minutes is None else max(int(interval_minutes), 10)
        )
        limit = current["sync_limit"] if sync_limit is None else min(max(int(sync_limit), 1), 100)
        active = current["enabled"] if enabled is None else bool(enabled)
        next_run = _text(_now_dt() + timedelta(minutes=interval)) if active else current["next_run_at"]
        with self._store.connect() as connection:
            connection.execute(
                """UPDATE wechat_mp_authors
                   SET enabled=?,sync_interval_minutes=?,sync_limit=?,next_run_at=?,updated_at=?
                   WHERE author_id=?""",
                (int(active), interval, limit, next_run, _text(), author_id),
            )
            connection.commit()
        return self.get(author_id) or {}

    def mark_queued(self, account_name: str, task_id: str) -> None:
        author = self.find_by_name(account_name)
        if not author:
            return
        next_run = _now_dt() + timedelta(minutes=author["sync_interval_minutes"])
        self._status_update(account_name, "queued", task_id, "", next_run)

    def mark_success(self, account_name: str, collected: int) -> None:
        now = _text()
        with self._store.connect() as connection:
            connection.execute(
                """UPDATE wechat_mp_authors SET status='active',last_success_at=?,
                   last_collected=?,last_error='',updated_at=? WHERE normalized_name=?""",
                (now, int(collected), now, _normalize(account_name)),
            )
            connection.commit()

    def mark_failure(self, account_name: str, error: str) -> None:
        self._status_update(account_name, "error", "", str(error), None)

    def _status_update(self, name: str, status: str, task_id: str, error: str, next_run) -> None:
        now = _text()
        with self._store.connect() as connection:
            connection.execute(
                """UPDATE wechat_mp_authors SET status=?,last_task_id=CASE WHEN ?='' THEN last_task_id ELSE ? END,
                   last_attempt_at=?,last_error=?,next_run_at=CASE WHEN ?='' THEN next_run_at ELSE ? END,updated_at=?
                   WHERE normalized_name=?""",
                (status, task_id, task_id, now, error, _text(next_run) if next_run else "",
                 _text(next_run) if next_run else "", now, _normalize(name)),
            )
            connection.commit()

    @staticmethod
    def _record(row) -> dict | None:
        if not row:
            return None
        result = dict(row)
        result["enabled"] = bool(result["enabled"])
        return result


class AuthorScheduler:
    def __init__(self, repository=None, enqueue: Callable | None = None):
        self.repository = repository or get_author_repository()
        self.enqueue = enqueue
        self._running = False
        self._task: asyncio.Task | None = None

    def run_due_once(self) -> int:
        if self.enqueue is None:
            from .task_queue import get_task_worker
            self.enqueue = get_task_worker().repository.enqueue
        count = 0
        for author in self.repository.list_due():
            task, _ = self.enqueue(author["account_name"], author["sync_limit"])
            self.repository.mark_queued(author["account_name"], task["task_id"])
            count += 1
        return count

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="wechat-mp-author-scheduler")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            try:
                self.run_due_once()
            except Exception as exc:
                logger.warning("公众号作者调度失败：%s", exc)
            await asyncio.sleep(30)


_repository = AuthorRepository()
_scheduler = AuthorScheduler(_repository)


def get_author_repository() -> AuthorRepository:
    return _repository


def get_author_scheduler() -> AuthorScheduler:
    return _scheduler
