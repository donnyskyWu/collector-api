"""测试用 Playwright 浏览器抓取新版微信文章"""
from __future__ import annotations
import json, sys, os, re, time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
for v in ("ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "http_proxy", "https_proxy"):
    os.environ.pop(v, None)

COOKIE_FILE = PROJECT_ROOT / "platforms" / "wechat_mp" / "data" / "wechat_cookies.json"
saved = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
cookie_str = saved["cookie"]
token = saved["token"]

# Parse cookie string for Playwright
cookies = []
for part in cookie_str.split(";"):
    part = part.strip()
    if "=" in part:
        name, value = part.split("=", 1)
        cookies.append({
            "name": name.strip(),
            "value": value.strip(),
            "domain": ".mp.weixin.qq.com",
            "path": "/",
        })

from platforms.wechat_mp.scraper import wechat_public_request

# Get article URL via API
result = wechat_public_request(
    "/cgi-bin/searchbiz",
    {"action": "search_biz", "begin": "0", "count": "1",
     "query": "微信派", "token": token, "lang": "zh_CN",
     "f": "json", "ajax": "1"},
    cookie_str, retries=1, retry_on_freq_control=False,
)
fakeid = result["list"][0]["fakeid"]
result = wechat_public_request(
    "/cgi-bin/appmsg",
    {"action": "list_ex", "begin": "0", "count": "1",
     "query": "", "token": token, "lang": "zh_CN",
     "f": "json", "ajax": "1", "type": "9", "fakeid": fakeid},
    cookie_str, retries=1, retry_on_freq_control=False,
)
test_url = result["app_msg_list"][0]["link"].replace("http://", "https://")
print(f"URL: {test_url}")

# Use Playwright to render
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    launch_kwargs = {"headless": True}
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if Path(chrome).exists():
        launch_kwargs["executable_path"] = chrome
    else:
        launch_kwargs["channel"] = "chrome"

    browser = pw.chromium.launch(**launch_kwargs)
    context = browser.new_context(
        viewport={"width": 1280, "height": 800},
        locale="zh-CN",
    )
    context.add_cookies(cookies)
    page = context.new_page()

    try:
        print("Loading page...")
        page.goto(test_url, wait_until="domcontentloaded", timeout=30000)

        # Wait for content to render - try multiple selectors
        selectors = ["#js_content", ".rich_media_content", ".share_content_page",
                      "#js_article", "[id*=content]", "[class*=content]"]
        for sel in selectors:
            try:
                page.wait_for_selector(sel, timeout=5000)
                print(f"Selector found: {sel}")
            except Exception:
                pass

        # Wait a bit more for Vue to render
        page.wait_for_timeout(3000)

        html = page.content()
        print(f"Rendered HTML length: {len(html)}")

        # Check if content is now present
        has_content = '#js_content' in html or 'rich_media_content' in html
        print(f"Has old-style content: {has_content}")

        # Try to extract content via selectors
        content_text = ""
        for sel in ["#js_content", ".rich_media_content", "#js_article",
                     ".share_content_page", "[class*=rich_media]"]:
            try:
                el = page.query_selector(sel)
                if el:
                    text = el.inner_text()
                    print(f"Content from '{sel}': {len(text)} chars")
                    print(f"Preview: {text[:200]}")
                    content_text = text
                    break
            except Exception as e:
                print(f"  {sel}: {e}")

        # Try evaluating JS to get content
        try:
            text = page.evaluate("""() => {
                const el = document.getElementById('js_content');
                if (el) return el.innerText;
                const rm = document.querySelector('.rich_media_content');
                if (rm) return rm.innerText;
                // Try to find any content area
                const article = document.getElementById('js_article');
                if (article) return article.innerText;
                return '';
            }""")
            if text:
                print(f"\nJS eval content: {len(text)} chars")
                print(f"Preview: {text[:300]}")
        except Exception as e:
            print(f"JS eval error: {e}")

    finally:
        browser.close()

print("\nDone!")
