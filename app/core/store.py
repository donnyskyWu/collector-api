from __future__ import annotations
import fcntl
import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any
from contextlib import contextmanager
from app.config import DATA_DIR


class JsonStore:
    """线程安全+进程安全的JSON文件存储(文件锁+原子写入)"""

    def __init__(self, filename: str):
        self._path = DATA_DIR / filename
        self._lock = Lock()
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        with open(self._path, "r", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def _write(self, data: dict[str, Any]):
        tmp = self._path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                tmp.rename(self._path)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._read().get(key, default)

    def set(self, key: str, value: Any):
        with self._lock:
            data = self._read()
            data[key] = value
            self._write(data)

    def delete(self, key: str) -> bool:
        with self._lock:
            data = self._read()
            if key in data:
                del data[key]
                self._write(data)
                return True
            return False

    def all(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._read())

    def update(self, key: str, **fields: Any) -> bool:
        with self._lock:
            data = self._read()
            if key not in data or not isinstance(data[key], dict):
                return False
            data[key].update(fields)
            self._write(data)
            return True


class SqliteStore:
    """SQLite 数据库连接管理器(上下文管理器+Row工厂)"""

    def __init__(self, db_name: str):
        self._path = DATA_DIR / db_name
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn_lock = Lock()
        self._conn: sqlite3.Connection | None = None

    @contextmanager
    def connect(self):
        with self._conn_lock:
            conn = sqlite3.connect(str(self._path))
            conn.row_factory = sqlite3.Row
            try:
                yield conn
            finally:
                conn.close()

    @contextmanager
    def transaction(self):
        with self.connect() as conn:
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def execute(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params)

    def fetchone(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: tuple = ()):
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()
