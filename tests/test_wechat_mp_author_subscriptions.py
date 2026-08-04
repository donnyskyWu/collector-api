from __future__ import annotations

from datetime import datetime, timedelta, timezone

from platforms.wechat_mp.author_subscriptions import AuthorRepository, AuthorScheduler


def make_repository(tmp_path):
    return AuthorRepository(str(tmp_path / "authors.db"))


def test_register_author_is_idempotent(tmp_path):
    repository = make_repository(tmp_path)

    first, created_first = repository.register("七哥战术板", interval_minutes=360)
    second, created_second = repository.register(" 七哥战术板 ", interval_minutes=120)

    assert created_first is True
    assert created_second is False
    assert second["author_id"] == first["author_id"]
    assert second["sync_interval_minutes"] == 120


def test_disable_author_removes_it_from_due_list(tmp_path):
    repository = make_repository(tmp_path)
    author, _ = repository.register("微信派", interval_minutes=60)

    repository.update(author["author_id"], enabled=False)

    assert repository.list_due() == []


def test_due_author_is_enqueued_and_next_run_is_advanced(tmp_path):
    repository = make_repository(tmp_path)
    author, _ = repository.register("微信派", interval_minutes=60)
    calls: list[tuple[str, int]] = []

    scheduler = AuthorScheduler(
        repository=repository,
        enqueue=lambda name, limit: calls.append((name, limit)) or ({"task_id": "task-1"}, True),
    )
    scheduler.run_due_once()

    stored = repository.get(author["author_id"])
    assert calls == [("微信派", 10)]
    assert stored["status"] == "queued"
    assert stored["last_task_id"] == "task-1"
    assert stored["next_run_at"] > stored["updated_at"]


def test_success_and_failure_are_recorded(tmp_path):
    repository = make_repository(tmp_path)
    author, _ = repository.register("微信派", interval_minutes=60)

    repository.mark_success("微信派", collected=3)
    succeeded = repository.get(author["author_id"])
    repository.mark_failure("微信派", "所有账号冷却中")
    failed = repository.get(author["author_id"])

    assert succeeded["status"] == "active"
    assert succeeded["last_collected"] == 3
    assert succeeded["last_success_at"]
    assert failed["status"] == "error"
    assert failed["last_error"] == "所有账号冷却中"


def test_update_interval_recalculates_next_run(tmp_path):
    repository = make_repository(tmp_path)
    author, _ = repository.register("微信派", interval_minutes=60)
    before = datetime.now(timezone.utc)

    updated = repository.update(author["author_id"], interval_minutes=180)

    next_run = datetime.fromisoformat(updated["next_run_at"])
    assert next_run >= before + timedelta(minutes=179)
