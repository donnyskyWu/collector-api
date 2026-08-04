from __future__ import annotations

from app.core.store import SqliteStore
from platforms.wechat_mp import db


def prepare_database(tmp_path, monkeypatch):
    store = SqliteStore(str(tmp_path / "articles.db"))
    monkeypatch.setattr(db, "_articles_db", store)
    db.init_article_db()
    return store


def test_saved_article_is_immediately_searchable(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    db.save_article({
        "url": "https://mp.weixin.qq.com/s?__biz=a&mid=1&idx=1&sn=x",
        "title": "足球旅行产品观察",
        "summary": "面向球迷的旅游服务",
        "content_text": "本文分析世界杯期间的酒店和门票产品。",
    }, account_name="测试公众号")

    result = db.search_articles("足球", account_name="测试公众号")

    assert result["total"] == 1
    assert result["articles"][0]["title"] == "足球旅行产品观察"


def test_search_matches_body_and_filters_account(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    db.save_article({
        "url": "https://mp.weixin.qq.com/s?__biz=a&mid=2&idx=1&sn=x",
        "title": "普通标题",
        "content_text": "这是一份关于旅游产品设计的深度分析。",
    }, account_name="甲公众号")
    db.save_article({
        "url": "https://mp.weixin.qq.com/s?__biz=b&mid=3&idx=1&sn=x",
        "title": "旅游产品周报",
        "content_text": "其他内容",
    }, account_name="乙公众号")

    result = db.search_articles("旅游产品", account_name="甲公众号")

    assert result["total"] == 1
    assert result["articles"][0]["account_name"] == "甲公众号"


def test_rebuild_indexes_existing_articles(tmp_path, monkeypatch):
    store = prepare_database(tmp_path, monkeypatch)
    with store.connect() as connection:
        connection.execute(
            """INSERT INTO articles
               (article_key,url,title,account_name,content_text,created_at)
               VALUES ('old','https://example.com/old','历史文章','旧公众号','足球分析','2026-01-01')"""
        )
        connection.execute("DELETE FROM articles_fts")
        connection.commit()

    indexed = db.rebuild_article_search_index()
    result = db.search_articles("足球分析")

    assert indexed == 1
    assert result["total"] == 1


def test_updated_article_replaces_old_index_text(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    article = {
        "url": "https://mp.weixin.qq.com/s?__biz=a&mid=4&idx=1&sn=x",
        "title": "旧产品标题",
        "content_text": "旧内容",
    }
    db.save_article(article, account_name="测试公众号")
    article["title"] = "足球新标题"
    article["content_text"] = "新内容"
    db.save_article(article, account_name="测试公众号")

    assert db.search_articles("旧产品")["total"] == 0
    assert db.search_articles("足球")["total"] == 1


def test_terminal_article_failure_is_used_as_incremental_boundary(tmp_path, monkeypatch):
    prepare_database(tmp_path, monkeypatch)
    url = "https://mp.weixin.qq.com/s?__biz=a&mid=9&idx=1&sn=x"

    db.record_article_failure(
        url,
        "测试公众号",
        "article_unavailable",
        "内容暂时无法查看",
        terminal=True,
    )

    assert url in db.get_article_urls("测试公众号")
