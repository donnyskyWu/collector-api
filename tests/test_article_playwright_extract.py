"""用 Playwright 渲染新版微信文章并提取内容+图片"""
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

cookies = []
for part in cookie_str.split(";"):
    part = part.strip()
    if "=" in part:
        name, value = part.split("=", 1)
        cookies.append({"name": name.strip(), "value": value.strip(), "domain": ".mp.weixin.qq.com", "path": "/"})

from platforms.wechat_mp.scraper import wechat_public_request

# Get 2 articles from 微信派 — one image-heavy, one text-heavy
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
    {"action": "list_ex", "begin": "0", "count": "2",
     "query": "", "token": token, "lang": "zh_CN",
     "f": "json", "ajax": "1", "type": "9", "fakeid": fakeid},
    cookie_str, retries=1, retry_on_freq_control=False,
)

articles = result.get("app_msg_list", [])
print(f"Fetched {len(articles)} articles from API")

# Also search for a text-heavy account like "人民日报"
result2 = wechat_public_request(
    "/cgi-bin/searchbiz",
    {"action": "search_biz", "begin": "0", "count": "1",
     "query": "人民日报", "token": token, "lang": "zh_CN",
     "f": "json", "ajax": "1"},
    cookie_str, retries=1, retry_on_freq_control=False,
)
rmrb_fakeid = result2["list"][0]["fakeid"]
result2 = wechat_public_request(
    "/cgi-bin/appmsg",
    {"action": "list_ex", "begin": "0", "count": "1",
     "query": "", "token": token, "lang": "zh_CN",
     "f": "json", "ajax": "1", "type": "9", "fakeid": rmrb_fakeid},
    cookie_str, retries=1, retry_on_freq_control=False,
)
if result2.get("app_msg_list"):
    articles.append(result2["app_msg_list"][0])
    print(f"Added 人民日报 article")

from playwright.sync_api import sync_playwright

for i, art in enumerate(articles):
    url = art.get("link", "").replace("http://", "https://")
    title = art.get("title", "")
    print(f"\n{'='*60}")
    print(f"[{i+1}] {title}")
    print(f"URL: {url[:100]}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="zh-CN")
        context.add_cookies(cookies)
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)

        # Wait for Vue to render — look for content containers
        try:
            page.wait_for_selector("#js_content", timeout=10000)
        except Exception:
            pass
        page.wait_for_timeout(2000)

        # Extract all content
        html = page.content()

        # Use the existing parse_wechat_article_html from scraper
        from platforms.wechat_mp.scraper import parse_wechat_article_html

        article = parse_wechat_article_html(html, url)
        print(f"  Title: {article.get('title', '')[:60]}")
        print(f"  Author: {article.get('author', '')}")
        print(f"  Account: {article.get('account_name', '')}")
        print(f"  Publish: {article.get('publish_time', '')}")
        print(f"  Summary: {article.get('summary', '')[:120]}")
        print(f"  Content text: {len(article.get('content_text', '') or '')} chars")
        print(f"  Content blocks: {len(article.get('content_blocks', []) or [])}")
        print(f"  Image URLs: {len(article.get('image_urls', []) or [])}")
        print(f"  Content HTML: {len(article.get('content_html', '') or '')} chars")

        if article.get("content_text"):
            print(f"  Content preview: {article['content_text'][:200]}...")
        if article.get("image_urls"):
            for img in article["image_urls"][:3]:
                print(f"  Image: {img[:100]}")

        browser.close()

print("\nDone!")
