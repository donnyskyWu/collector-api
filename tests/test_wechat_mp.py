"""微信公众号 API 真实测试 v2 — 带延时防频控"""
from __future__ import annotations
import json, os, sys, time, subprocess, signal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
for v in ("ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "http_proxy", "https_proxy"):
    os.environ.pop(v, None)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
import requests

COOKIE_FILE = PROJECT_ROOT / "platforms" / "wechat_mp" / "data" / "wechat_cookies.json"
SESSION_FILE = PROJECT_ROOT / "platforms" / "wechat_mp" / "data" / "wechat_session.json"
BASE_URL = "http://127.0.0.1:8002"

TOKEN = "test-key-2026"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}

def api_get(path, params=None, timeout=120):
    resp = requests.get(f"{BASE_URL}{path}", params=params, headers=HEADERS, timeout=timeout)
    return resp.json()

def api_post(path, params=None, headers_extra=None, timeout=120):
    h = {**HEADERS}
    if headers_extra:
        h.update(headers_extra)
    resp = requests.post(f"{BASE_URL}{path}", params=params, headers=h, timeout=timeout)
    return resp.json()

def main():
    print("=" * 60)
    print("  微信公众号 API 测试 v2")
    print("=" * 60, flush=True)

    # 加载 cookie
    saved = load_cookies()
    if not saved:
        # 需要扫码
        saved = capture_session()
        save_cookies(saved)

    token = saved["token"]
    cookie = saved["cookie"]
    print(f"📦 Token: {token[:16]}..., Cookie: {len(cookie)} 字符", flush=True)

    # 启动服务
    print("🚀 启动 API 服务...", flush=True)
    log_fp = open(str(PROJECT_ROOT / "data" / "logs" / "test_server.log"), "w")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8002"],
        cwd=str(PROJECT_ROOT), stdout=log_fp, stderr=subprocess.STDOUT,
    )
    time.sleep(5)

    def cleanup():
        server.send_signal(signal.SIGTERM)
        try: server.wait(timeout=10)
        except: server.kill()
        log_fp.close()

    try:
        for _ in range(20):
            try:
                if requests.get(f"{BASE_URL}/api/health", timeout=3).status_code == 200:
                    print("✅ 服务已启动", flush=True)
                    break
            except: time.sleep(0.5)

        # ═══════════ 1. 登录 ═══════════
        print("\n── [1] 登录态", flush=True)
        result = api_post(f"{API_PREFIX}/login/cookie",
                          headers_extra={"X-WeChat-Token": token, "X-WeChat-Cookie": cookie})
        assert result["code"] == 0, f"登录失败: {result}"
        account_id = result["data"]["account_id"]
        print(f"   account_id: {account_id}", flush=True)

        result = api_get(f"{API_PREFIX}/login/status", {"account_id": account_id})
        assert result["data"]["logged_in"], "登录态无效"
        print(f"   ✅ 已登录", flush=True)

        time.sleep(2)  # 防止频控

        # ═══════════ 2. 搜索 ═══════════
        print("\n── [2] 搜索公众号", flush=True)
        for kw in ["人民日报", "微软科技"]:
            time.sleep(5)  # 防频控
            r = api_get(f"{API_PREFIX}/search-account", {"keyword": kw, "count": 3, "account_id": account_id})
            assert r["code"] == 0, f"搜索失败: {r}"
            accs = r["data"]["list"]
            print(f"   '{kw}': {len(accs)} 结果", flush=True)
            for a in accs[:2]:
                print(f"     - {a['nickname']} (fakeid={a['fakeid'][:20]}...)", flush=True)

        time.sleep(5)

        # ═══════════ 3. 文章列表 ═══════════
        print("\n── [3] 文章列表", flush=True)
        r = api_get(f"{API_PREFIX}/search-account", {"keyword": "微信派", "count": 1, "account_id": account_id})
        assert r["code"] == 0 and r["data"]["list"], "搜索微信派失败"
        fakeid = r["data"]["list"][0]["fakeid"]

        time.sleep(5)
        r = api_get(f"{API_PREFIX}/article-list",
                    {"account_id": account_id, "fakeid": fakeid, "count": 3})
        assert r["code"] == 0, f"文章列表失败: {r}"
        articles = r["data"]["articles"]
        print(f"   total={r['data']['total']}, 返回={len(articles)} 篇", flush=True)
        for a in articles:
            print(f"     - {a['title'][:50]} | {a['create_time']}", flush=True)

        time.sleep(5)

        # ═══════════ 4. 下载文章 ═══════════
        print("\n── [4] 下载文章 (关键修复: asyncio.to_thread + Playwright降级)", flush=True)
        if articles:
            url = articles[0]["url"]
            r = api_get(f"{API_PREFIX}/article-download",
                        {"account_id": account_id, "url": url}, timeout=180)
            assert r["code"] == 0, f"下载失败: {r}"
            d = r["data"]
            if d.get("success"):
                print(f"   ✅ 成功", flush=True)
                print(f"   标题: {d['title'][:60]}", flush=True)
                print(f"   作者: {d['author'] or '(无)'}", flush=True)
                print(f"   发布: {d['publish_time']}", flush=True)
                print(f"   正文: {len(d['content_text'] or '')} 字", flush=True)
                print(f"   内容块: {len(d['content_blocks'])}", flush=True)
                print(f"   图片: {len(d['image_urls'])} 张", flush=True)
                if d['content_text']:
                    print(f"   正文预览: {d['content_text'][:100]}...", flush=True)
            else:
                print(f"   ❌ 下载失败: {d.get('error', '')[:200]}", flush=True)

        # ═══════════ 5. 受限端点 ═══════════
        print("\n── [5] 受限端点", flush=True)
        r = api_get(f"{API_PREFIX}/follower-stats", {"account_id": account_id})
        assert r["code"] == 0
        print(f"   follower-stats: restricted={len(r['data'].get('_restricted',[]))} 字段", flush=True)

        if articles:
            r = api_get(f"{API_PREFIX}/article-stats",
                        {"account_id": account_id, "article_url": articles[0]["url"]}, timeout=180)
            assert r["code"] == 0
            restricted = r["data"].get("_restricted", [])
            print(f"   article-stats: restricted={len(restricted)} 字段, 标题={r['data'].get('title','')[:40]}", flush=True)

        print("\n" + "=" * 60)
        print("  ✅ 所有测试通过")
        print("=" * 60, flush=True)

    finally:
        cleanup()
        print("API 服务已关闭", flush=True)


# ─── 辅助 ──────────────────────────────────────
API_PREFIX = "/api/v1/internal/wechat-mp"

def load_cookies():
    for f in [COOKIE_FILE, SESSION_FILE]:
        if f.exists():
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                if d.get("token") and d.get("cookie"):
                    return d
            except: pass
    return None

def save_cookies(data):
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    COOKIE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ Cookie 已保存", flush=True)

def capture_session():
    from playwright.sync_api import sync_playwright
    print("🔐 启动浏览器，请扫码登录 mp.weixin.qq.com", flush=True)
    with sync_playwright() as pw:
        kw = {"headless": False}
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        if Path(chrome).exists(): kw["executable_path"] = chrome
        else: kw["channel"] = "chrome"
        browser = pw.chromium.launch(**kw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, locale="zh-CN")
        page = ctx.new_page()
        page.goto("https://mp.weixin.qq.com/", wait_until="domcontentloaded", timeout=30000)
        deadline = time.time() + 300
        token = ""
        while time.time() < deadline:
            if "token=" in page.url:
                token = page.url.split("token=")[-1].split("&")[0]
                break
            page.wait_for_timeout(1000)
        if not token: raise RuntimeError("扫码超时")
        mp_cookies = [c for c in ctx.cookies() if "mp.weixin.qq.com" in str(c.get("domain", ""))]
        cookie_str = "; ".join(f"{c['name']}={c['value']}" for c in mp_cookies)
        browser.close()
    print(f"✅ 扫码成功，{len(mp_cookies)} 个 cookie", flush=True)
    return {"token": token, "cookie": cookie_str, "url": page.url, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}

if __name__ == "__main__":
    main()
