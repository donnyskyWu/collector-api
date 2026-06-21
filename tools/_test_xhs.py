"""临时调试脚本 — 测试小红书 Cookie 有效性和 API 响应"""
import asyncio, json
from pathlib import Path
from playwright.async_api import async_playwright

COOKIE_FILE = Path(__file__).resolve().parent.parent / "data" / "cookies" / "xiaohongshu.json"

async def main():
    cookies_data = json.loads(COOKIE_FILE.read_text())
    cookie_list = cookies_data.get('cookies', [])
    print(f"加载 {len(cookie_list)} 个 Cookie")

    pw = await async_playwright().__aenter__()
    browser = await pw.chromium.launch(headless=False, channel='chrome')
    context = await browser.new_context(viewport={'width': 1440, 'height': 900})
    await context.add_cookies(cookie_list)
    page = await context.new_page()

    await page.goto('https://www.xiaohongshu.com/explore', wait_until='domcontentloaded')
    await page.wait_for_timeout(3000)
    print(f"URL: {page.url[:80]}")
    logged_in = 'login' not in page.url.lower()
    print(f"登录状态: {logged_in}")

    if not logged_in:
        print("Cookie 已过期，需要重新扫码")
        await browser.close()
        return

    # 用浏览器原生 fetch 调用 API（自带正确签名）
    result = await page.evaluate("""
        async () => {
            const resp = await fetch(
                'https://edith.xiaohongshu.com/api/sns/web/v1/search/notes',
                {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json;charset=UTF-8'},
                    body: JSON.stringify({
                        keyword: '美食', page: 1, page_size: 5,
                        sort: 'general', search_id: 'test001',
                        note_type: 0, ext_flags: [],
                        filters: [
                            {tags: ['general'], type: 'sort_type'},
                            {tags: ['不限'], type: 'filter_note_type'},
                            {tags: ['不限'], type: 'filter_note_time'}
                        ],
                        image_formats: ['jpg', 'webp', 'avif']
                    })
                }
            );
            const data = await resp.json();
            const items = data.data?.items || [];
            return {
                code: data.code,
                items: items.length,
                first: items[0]?.note_card?.display_title || ''
            };
        }
    """)
    print(f"浏览器 fetch: code={result['code']}, items={result['items']}")
    if result['items']:
        print(f"  第一篇: {result['first'][:60]}")

    await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
