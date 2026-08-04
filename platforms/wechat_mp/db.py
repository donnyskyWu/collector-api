"""微信公众号文章数据库层"""
from __future__ import annotations
import json
from app.core.store import SqliteStore

_articles_db = SqliteStore("wechat_articles.db")


def init_article_db():
    with _articles_db.connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                article_key TEXT UNIQUE NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                account_name TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                publish_time TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                content_text TEXT NOT NULL DEFAULT '',
                content_blocks TEXT NOT NULL DEFAULT '[]',
                image_urls TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_articles_account ON articles(account_name);
            CREATE INDEX IF NOT EXISTS idx_articles_key ON articles(article_key);
            CREATE TABLE IF NOT EXISTS article_failures (
                url TEXT PRIMARY KEY,
                account_name TEXT NOT NULL DEFAULT '',
                error_category TEXT NOT NULL DEFAULT '',
                error_message TEXT NOT NULL DEFAULT '',
                terminal INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_article_failures_account
            ON article_failures(account_name, terminal);
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                article_id UNINDEXED,
                title,
                summary,
                content_text,
                tokenize='trigram'
            );
        """)
        conn.execute(
            """INSERT INTO articles_fts(article_id,title,summary,content_text)
               SELECT a.id,a.title,a.summary,a.content_text
               FROM articles a
               WHERE NOT EXISTS (
                   SELECT 1 FROM articles_fts f WHERE f.article_id=a.id
               )"""
        )
        conn.commit()


init_article_db()


def _build_article_key(url: str) -> str:
    from urllib.parse import parse_qs, urlsplit
    query = parse_qs(urlsplit(url).query)
    biz = (query.get("__biz") or [""])[0]
    mid = (query.get("mid") or [""])[0]
    idx = (query.get("idx") or [""])[0]
    sn = (query.get("sn") or [""])[0]
    key = "|".join([biz, mid, idx, sn])
    return key if key.strip("|") else url


def save_article(article: dict, account_name: str = ""):
    from datetime import datetime
    content_blocks = article.get("content_blocks", [])
    image_urls = list(article.get("image_urls") or [])
    article_key = _build_article_key(article.get("url", ""))
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _articles_db.connect() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO articles
               (article_key, url, title, account_name, author,
                publish_time, summary, content_text,
                content_blocks, image_urls, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (article_key, article.get("url", ""),
             article.get("title", "未命名文章"), account_name or article.get("account_name", ""),
             article.get("author", ""), article.get("publish_time", ""),
             article.get("summary", ""), article.get("content_text", ""),
             json.dumps(content_blocks, ensure_ascii=False), json.dumps(image_urls, ensure_ascii=False),
             now),
        )
        row = conn.execute(
            "SELECT id,title,summary,content_text FROM articles WHERE article_key=?",
            (article_key,),
        ).fetchone()
        conn.execute("DELETE FROM articles_fts WHERE article_id=?", (row["id"],))
        conn.execute(
            """INSERT INTO articles_fts(article_id,title,summary,content_text)
               VALUES (?,?,?,?)""",
            (row["id"], row["title"], row["summary"], row["content_text"]),
        )
        conn.commit()


def rebuild_article_search_index() -> int:
    """根据文章主表完整重建本地全文索引。"""
    with _articles_db.connect() as conn:
        conn.execute("DELETE FROM articles_fts")
        cursor = conn.execute(
            """INSERT INTO articles_fts(article_id,title,summary,content_text)
               SELECT id,title,summary,content_text FROM articles"""
        )
        conn.commit()
        return cursor.rowcount


def search_articles(
    keyword: str,
    account_name: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """在本地标题、摘要和正文中搜索，不请求微信。"""
    query = str(keyword).strip()
    if not query:
        raise ValueError("搜索关键词不能为空")
    offset = (max(int(page), 1) - 1) * int(page_size)
    limit = min(max(int(page_size), 1), 100)
    params: list = []

    if len(query) < 3:
        pattern = f"%{query}%"
        where = "(a.title LIKE ? OR a.summary LIKE ? OR a.content_text LIKE ?)"
        params.extend([pattern, pattern, pattern])
        order_by = "a.id DESC"
        source = "like"
    else:
        phrase = '"' + query.replace('"', '""') + '"'
        where = "articles_fts MATCH ?"
        params.append(phrase)
        order_by = "bm25(articles_fts), a.id DESC"
        source = "fts5"

    if account_name:
        where += " AND a.account_name=?"
        params.append(account_name)

    count_row = _articles_db.fetchone(
        f"""SELECT COUNT(*) AS cnt
            FROM articles_fts JOIN articles a ON a.id=articles_fts.article_id
            WHERE {where}""",
        tuple(params),
    )
    rows = _articles_db.fetchall(
        f"""SELECT a.*
            FROM articles_fts JOIN articles a ON a.id=articles_fts.article_id
            WHERE {where}
            ORDER BY {order_by} LIMIT ? OFFSET ?""",
        tuple([*params, limit, offset]),
    )
    return {
        "keyword": query,
        "account_name": account_name,
        "total": int(count_row["cnt"] if count_row else 0),
        "page": max(int(page), 1),
        "page_size": limit,
        "search_source": source,
        "articles": [dict(row) for row in rows],
    }


def query_articles(account_name: str = "", page: int = 1, page_size: int = 20) -> list[dict]:
    offset = (page - 1) * page_size
    if account_name:
        rows = _articles_db.fetchall(
            "SELECT * FROM articles WHERE account_name=? ORDER BY id DESC LIMIT ? OFFSET ?",
            (account_name, page_size, offset),
        )
    else:
        rows = _articles_db.fetchall(
            "SELECT * FROM articles ORDER BY id DESC LIMIT ? OFFSET ?",
            (page_size, offset),
        )
    return [dict(r) for r in rows]


def get_article_by_id(article_id: int) -> dict | None:
    row = _articles_db.fetchone("SELECT * FROM articles WHERE id=?", (article_id,))
    return dict(row) if row else None


def get_article_count(account_name: str = "") -> int:
    if account_name:
        row = _articles_db.fetchone("SELECT COUNT(*) as cnt FROM articles WHERE account_name=?", (account_name,))
    else:
        row = _articles_db.fetchone("SELECT COUNT(*) as cnt FROM articles")
    return row["cnt"] if row else 0


def get_article_urls(account_name: str) -> set[str]:
    """返回指定公众号已入库链接，用于增量采集遇旧即停。"""
    rows = _articles_db.fetchall(
        "SELECT url FROM articles WHERE account_name=?",
        (account_name,),
    )
    urls = {str(row["url"]) for row in rows if row["url"]}
    failed_rows = _articles_db.fetchall(
        "SELECT url FROM article_failures WHERE account_name=? AND terminal=1",
        (account_name,),
    )
    urls.update(str(row["url"]) for row in failed_rows if row["url"])
    return urls


def record_article_failure(
    url: str,
    account_name: str,
    category: str,
    message: str,
    terminal: bool = False,
) -> None:
    """记录文章失败；终态失败用于避免定时任务反复尝试。"""
    from datetime import datetime
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _articles_db.connect() as conn:
        conn.execute(
            """INSERT INTO article_failures
               (url,account_name,error_category,error_message,terminal,attempts,updated_at)
               VALUES (?,?,?,?,?,1,?)
               ON CONFLICT(url) DO UPDATE SET
                 account_name=excluded.account_name,
                 error_category=excluded.error_category,
                 error_message=excluded.error_message,
                 terminal=excluded.terminal,
                 attempts=article_failures.attempts+1,
                 updated_at=excluded.updated_at""",
            (url, account_name, category, message, int(terminal), now),
        )
        conn.commit()
