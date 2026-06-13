from app.core.store import JsonStore, SqliteStore


def test_json_store_set_and_get():
    store = JsonStore("_test_store.json")
    store.set("k1", {"name": "test"})
    assert store.get("k1") == {"name": "test"}
    store.delete("k1")


def test_json_store_update():
    store = JsonStore("_test_store.json")
    store.set("k1", {"a": 1, "b": 2})
    store.update("k1", b=99)
    assert store.get("k1")["b"] == 99
    store.delete("k1")


def test_json_store_delete_nonexistent():
    store = JsonStore("_test_store.json")
    assert store.delete("nonexistent") is False


def test_sqlite_store_execute_and_fetch():
    store = SqliteStore("_test.db")
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("INSERT INTO t (val) VALUES (?)", ("hello",))
        conn.commit()
    row = store.fetchone("SELECT val FROM t WHERE id=1")
    assert row["val"] == "hello"
    store.execute("DELETE FROM t")
