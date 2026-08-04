from __future__ import annotations

from platforms.wechat_mp.task_queue import WechatMpTaskRepository


def test_enqueue_merges_same_active_author_task(tmp_path):
    repository = WechatMpTaskRepository(str(tmp_path / "tasks.db"))

    first, first_created = repository.enqueue("微信派", limit=10)
    second, second_created = repository.enqueue(" 微信派 ", limit=20)

    assert first_created is True
    assert second_created is False
    assert second["task_id"] == first["task_id"]
    assert repository.list_all()[0]["limit_count"] == 10


def test_completed_task_allows_new_incremental_task(tmp_path):
    repository = WechatMpTaskRepository(str(tmp_path / "tasks.db"))
    first, _ = repository.enqueue("微信派", limit=10)
    repository.complete(first["task_id"], {"collected": 3})

    second, created = repository.enqueue("微信派", limit=5)

    assert created is True
    assert second["task_id"] != first["task_id"]


def test_claim_is_fifo_and_marks_running(tmp_path):
    repository = WechatMpTaskRepository(str(tmp_path / "tasks.db"))
    first, _ = repository.enqueue("甲公众号", limit=1)
    repository.enqueue("乙公众号", limit=1)

    claimed = repository.claim_next()

    assert claimed["task_id"] == first["task_id"]
    assert repository.get(first["task_id"])["status"] == "running"


def test_recover_interrupted_tasks_after_restart(tmp_path):
    repository = WechatMpTaskRepository(str(tmp_path / "tasks.db"))
    task, _ = repository.enqueue("微信派", limit=1)
    repository.claim_next()

    recovered = repository.recover_interrupted()

    assert recovered == 1
    assert repository.get(task["task_id"])["status"] == "pending"


def test_fail_records_chinese_error(tmp_path):
    repository = WechatMpTaskRepository(str(tmp_path / "tasks.db"))
    task, _ = repository.enqueue("微信派", limit=1)

    repository.fail(task["task_id"], "所有账号都在冷却中")

    stored = repository.get(task["task_id"])
    assert stored["status"] == "failed"
    assert stored["error"] == "所有账号都在冷却中"
