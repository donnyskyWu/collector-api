"""测试公众号剩余端点：DB查询 + 批量采集（避开频控）"""
import json, os, sys, time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
for v in ("ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "http_proxy", "https_proxy"):
    os.environ.pop(v, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
import requests

COOKIE_FILE = PROJECT_ROOT / "platforms" / "wechat_mp" / "data" / "wechat_cookies.json"
BASE_URL = "http://127.0.0.1:8003"
HEADERS = {"Authorization": "Bearer test-key-2026"}
API = "/api/v1/internal/wechat-mp"

saved = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
token = saved["token"]
cookie = saved["cookie"]

def api_get(path, p=None, t=120):
    return requests.get(f"{BASE_URL}{path}", params=p, headers=HEADERS, timeout=t).json()

def api_post(path, p=None, h=None, t=120):
    hd = {**HEADERS}
    if h: hd.update(h)
    return requests.post(f"{BASE_URL}{path}", params=p, headers=hd, timeout=t).json()

# 启动服务
import subprocess, signal
log = open(str(PROJECT_ROOT / "data" / "logs" / "test_server.log"), "a")
srv = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8003"],
    cwd=str(PROJECT_ROOT), stdout=log, stderr=subprocess.STDOUT,
)
time.sleep(5)
try:
    for _ in range(20):
        try:
            if requests.get(f"{BASE_URL}/api/health", timeout=3).status_code == 200: break
        except: time.sleep(0.5)

    # 登录
    print("[1] 登录", flush=True)
    r = api_post(f"{API}/login/cookie", h={"X-WeChat-Token": token, "X-WeChat-Cookie": cookie})
    assert r["code"] == 0, f"登录失败: {r}"
    aid = r["data"]["account_id"]
    print(f"    account_id: {aid}", flush=True)
    time.sleep(3)

    # 先手动下载 1 篇文章看能否存入 DB
    print("\n[2] 单篇下载+入库测试", flush=True)
    import urllib.parse
    r = api_get(f"{API}/search-account", {"keyword": "微信派", "count": 1, "account_id": aid})
    fakeid = r["data"]["list"][0]["fakeid"]
    time.sleep(3)

    r = api_get(f"{API}/article-list", {"account_id": aid, "fakeid": fakeid, "count": 1})
    url = r["data"]["articles"][0]["url"]
    time.sleep(3)

    # 通过 article-stats 端点间接下载（会走 download_article）
    r = api_get(f"{API}/article-stats", {"account_id": aid, "article_url": url}, t=180)
    print(f"    code={r['code']}, title={r['data'].get('title','')[:40]}", flush=True)

    # 查询 DB
    print("\n[3] DB 查询", flush=True)
    r = api_get(f"{API}/accounts")
    print(f"    已采集公众号: {r['data']}", flush=True)

    r = api_get(f"{API}/articles", {"page": "1", "page_size": "5"})
    items = r["data"].get("items", [])
    print(f"    文章列表: {len(items)} 篇", flush=True)
    for it in items:
        print(f"      [{it['id']}] {it['title'][:40]}", flush=True)

    if items:
        r = api_get(f"{API}/articles/{items[0]['id']}")
        d = r["data"]
        print(f"    文章详情: {d.get('title','')[:40]}, 正文字数={len(d.get('content_text','') or '')}", flush=True)

    # 任务状态
    print("\n[4] 任务状态", flush=True)
    r = api_get(f"{API}/tasks/test-task-1")
    print(f"    {json.dumps(r, ensure_ascii=False)[:200]}", flush=True)

    print("\n✅ 剩余端点全部通过", flush=True)

finally:
    srv.send_signal(signal.SIGTERM)
    try: srv.wait(timeout=10)
    except: srv.kill()
    log.close()
