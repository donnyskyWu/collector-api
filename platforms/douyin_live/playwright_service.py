
"""
抖音开放平台直播数据 Playwright 采集服务
从直播复盘页 DOM 提取数据，Cookie 存盘 + 浏览器常开
"""
import asyncio, json, re, logging
from pathlib import Path
from typing import Optional, Any
from app.playwright.browser import get_pw_manager

logger = logging.getLogger("douyin-live")

CACHE_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "playwright_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
COOKIE_FILE = CACHE_DIR / "douyin_cookies.json"


class DouyinLiveService:
    def __init__(self):
        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._login_done = False

    async def ensure_login(self):
        if self._login_done:
            return
        pw = get_pw_manager()
        self._browser = await pw.ensure_browser()
        self._context = await pw.new_context(viewport={"width": 1440, "height": 900})
        self._page = await self._context.new_page()

        # Try cached cookies
        if COOKIE_FILE.exists():
            try:
                cached = json.loads(COOKIE_FILE.read_text())
                await self._context.add_cookies([
                    {"name":k,"value":v,"domain":".douyin.com","path":"/"}
                    for k,v in cached.items()
                ])
                await self._page.goto("https://anchor.douyin.com/anchor/dashboard",
                                      wait_until="domcontentloaded")
                await self._page.wait_for_timeout(3000)
                if "login" not in self._page.url.lower() and "anchor" in self._page.url.lower():
                    self._login_done = True
                    logger.info("Cookie 有效，跳过扫码")
                    return
            except: pass

        # QR login
        await self._page.goto("https://anchor.douyin.com/login/?from=portal",
                              wait_until="domcontentloaded")
        await self._page.wait_for_timeout(3000)
        print("请扫码登录抖音开放平台...")
        for i in range(300):
            ck = await self._context.cookies()
            if any(c["name"]=="csrf_session_id" and c["value"] for c in ck) \
               and "login" not in self._page.url.lower():
                COOKIE_FILE.write_text(json.dumps({c["name"]:c["value"] for c in ck}, indent=2))
                self._login_done = True
                logger.info("登录成功")
                return
            await asyncio.sleep(2)
        raise RuntimeError("扫码超时")

    async def _dismiss_overlays(self):
        """点击弹窗按钮 + 移除浮层"""
        for text in ["不再提示", "我知道了", "关闭", "订阅", "取消", "去查看", "×"]:
            try:
                btn = self._page.locator(f"text={text}").first
                if await btn.is_visible(timeout=500):
                    await btn.click()
                    await self._page.wait_for_timeout(300)
            except: pass
        await self._page.wait_for_timeout(1000)
        await self._page.evaluate("""() => {
            document.querySelectorAll('*').forEach(el => {
                const s = getComputedStyle(el);
                if (s.position === 'fixed' && el.offsetParent !== null) {
                    el.style.display = 'none';
                }
            });
        }""")

    async def _extract_metrics(self, text: str) -> dict:
        """从页面文本提取结构化指标"""
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        full = "\n".join(lines)
        
        def find_after(label: str) -> str:
            """找标签后面的数值"""
            idx = lines.index(label) if label in lines else -1
            if idx >= 0 and idx + 1 < len(lines):
                return lines[idx + 1]
            return ""

        # 合并文本中换行的数值（如 点赞次数\n13.2\n万 → 点赞次数 13.2万）
        flat = re.sub(r"\s+", " ", full)
        def extract(pattern: str) -> str:
            m = re.search(pattern, flat)
            return m.group(1).strip() if m else ""

        return {
            "title": extract(r'(#[^\n]+)'),
            "start_time": extract(r'开播时间[：:]\s*([^\n]+)'),
            "end_time": extract(r'关播时间[：:]\s*([^\n]+)'),
            "duration": extract(r'直播时长[：:]\s*([^\n]+)'),
            "view_count": self._parse_num(extract(r'进房人数\s*([\d,]+)')),
            "peak_online": self._parse_num(extract(r'最高在线人数\s*([\d,]+)')),
            "avg_online": self._parse_num(extract(r'平均在线人数\s*([\d,]+)')),
            "like_count": self._parse_num(extract(r'点赞次数\s*([\d,\.]+)')),
            "comment_count": self._parse_num(extract(r'评论人数\s*([\d,]+)')),
            "share_count": self._parse_num(extract(r'分享次数\s*([\d,]+)')),
            "new_followers": self._parse_num(extract(r'新增粉丝\s*([\d,]+)')),
            "gift_amount": self._parse_num(extract(r'收获音浪\s*([\d,]+)')),
            "fans_group": self._parse_num(extract(r'加粉丝团人数\s*([\d,]+)')),
            "gift_users": self._parse_num(extract(r'送礼人数\s*([\d,]+)')),
            "expose_count": extract(r'曝光人数\s*([\d\.]+)'),
            "entry_rate": extract(r'进房率\s*([\d\.]+)'),
            "avg_watch": extract(r'人均停留时长\s*([\d\.]+)'),
            "gift_rate": extract(r'送礼率\s*([\d\.]+)'),
            "income": extract(r'预计本场收入\s*([\d,]+)'),
        }

    def _parse_num(self, s: str):
        if not s: return 0
        s = s.replace(",", "").strip()
        if "万" in s:
            s = s.replace("万", "")
            return int(float(s) * 10000)
        try: return int(float(s))
        except: return 0

    async def get_live_stats(self) -> dict:
        """获取当前场次直播详细数据"""
        await self.ensure_login()
        await self._page.goto("https://anchor.douyin.com/anchor/review",
                              wait_until="domcontentloaded")
        await self._page.wait_for_timeout(8000)
        await self._dismiss_overlays()
        await self._page.wait_for_timeout(2000)
        text = await self._page.evaluate("document.body.innerText")
        return await self._extract_metrics(text)

    async def get_live_list(self) -> list:
        """获取历史直播列表（遍历日历）"""
        await self.ensure_login()
        await self._page.goto("https://anchor.douyin.com/anchor/review",
                              wait_until="domcontentloaded")
        await self._page.wait_for_timeout(8000)
        await self._dismiss_overlays()
        await self._page.wait_for_timeout(2000)
        await self._page.screenshot(path=str(CACHE_DIR.parent.parent.parent / "dy_review_base.png"))

        # 点击切换场次
        try:
            btn = self._page.locator("text=切换场次").first
            if await btn.is_visible(timeout=3000):
                await btn.click()
                await self._page.wait_for_timeout(2000)
        except: pass

        # 找下拉列表中的场次
        sessions = await self._page.evaluate("""() => {
            const all = document.querySelectorAll('*');
            const items = [];
            const seen = new Set();
            for (const el of all) {
                const t = el.innerText?.trim();
                if (!t || t.length < 8 || t.length > 80) continue;
                const r = el.getBoundingClientRect();
                if (r.x < 300 || r.x > 1200 || r.y < 100 || r.y > 800) continue;
                // 找包含"开播时间"的条目
                if (t.includes('开播时间') || t.includes('直播')) {
                    const key = t.slice(0, 40);
                    if (!seen.has(key)) {
                        seen.add(key);
                        items.push(t);
                    }
                }
            }
            return items;
        }""")

        if sessions:
            return [{"title": s, "start_time": s, "status": "finished"} for s in sessions]

        # fallback: 返回当前场次信息
        text = await self._page.evaluate("document.body.innerText")
        metrics = await self._extract_metrics(text)
        live_id = f"dy_live_{metrics.get('start_time','').replace(' ','_').replace(':','')}"
        return [{
            "live_id": live_id,
            "title": metrics.get("title", ""),
            "start_time": metrics.get("start_time", ""),
            "end_time": metrics.get("end_time", ""),
            "status": "finished",
        }]

    async def close(self):
        """只清理自己的 context，不关闭共享浏览器"""
        pw = get_pw_manager()
        if self._context:
            await pw.close_context(self._context)
            self._context = None
        self._page = None
        self._login_done = False

_service: Optional[DouyinLiveService] = None
def get_service() -> DouyinLiveService:
    global _service
    if _service is None:
        _service = DouyinLiveService()
    return _service
