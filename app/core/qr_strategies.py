"""跨平台 QR 扫码登录策略配置

支持两种模式：
1. browser — Playwright 打开登录页，截取 QR 元素，等待登录成功
2. api     — 调用 API 获取 qrcode_url+key，本地生成 QR 图，轮询 API

新增平台只需在此文件追加一个条目。
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Literal


@dataclass
class QrLoginStrategy:
    platform: str

    # ── 通用字段 ──
    mode: Literal["browser", "api"] = "browser"

    # 二维码有效时长（秒），与各平台实际过期时间对齐
    # None = 使用默认 300s
    qr_ttl_seconds: int | None = None

    # 是否使用 headless 模式（默认 True）
    # 抖音等强 anti-bot 平台需要 headless=False（可见浏览器）才能扫码
    use_headless: bool = True

    # cookie 域名过滤
    cookie_domains: list[str] = field(default_factory=list)
    cookie_name_contains: list[str] = field(default_factory=list)

    # ── browser 模式字段 ──
    login_url: str = ""                       # 登录页 URL
    qr_selectors: list[str] = field(default_factory=list)  # QR 元素 CSS 选择器
    success_detector: str = ""                # "url_contains" | "cookie_exists"
    success_value: str = ""                   # detector 匹配值
    extra_fields: dict[str, str] = field(default_factory=dict)
    wait_after_load: int = 3                  # JS 渲染等待时间
    pre_click_selector: str = ""              # 显示 QR 前需点击的按钮

    # ── api 模式字段 ──
    api_generate_url: str = ""                # 生成 QR 的 API
    api_generate_params: dict = field(default_factory=dict)
    api_poll_url: str = ""                    # 轮询 API
    api_poll_interval: float = 2.0            # 轮询间隔
    api_qrcode_field: str = "url"             # 响应中 QR url 的字段名
    api_key_field: str = "qrcode_key"         # 响应中 key 的字段名
    api_poll_codes: dict = field(default_factory=dict)  # {pending: 86101, scanned: 86090, confirmed: 0, expired: 86038}


# ─── 平台策略定义 ──────────────────────────────────────────

STRATEGIES: dict[str, QrLoginStrategy] = {

    # ── Browser-based: 微信公众号 ──
    "wechat_mp": QrLoginStrategy(
        platform="wechat_mp",
        mode="browser",
        login_url="https://mp.weixin.qq.com/",
        qr_selectors=[
            "img.qrcode",
            "#qrcode_img",
            'img[src*="showqrcode"]',
        ],
        success_detector="url_contains",
        success_value="token=",
        cookie_domains=["mp.weixin.qq.com"],
        cookie_name_contains=["wxuin", "data_ticket", "slave_user", "bizuin"],
        extra_fields={"token": "url_token_param"},
        wait_after_load=3,
        qr_ttl_seconds=180,  # 微信扫码二维码 3 分钟过期
    ),

    # ── API-based: B站（无需浏览器）──
    "bilibili": QrLoginStrategy(
        platform="bilibili",
        mode="api",
        api_generate_url="https://passport.bilibili.com/x/passport-login/web/qrcode/generate",
        api_generate_params={
            "source": "main-fe-header",
            "go_url": "https://www.bilibili.com/",
            "web_location": "333.1007",
        },
        api_poll_url="https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
        api_poll_interval=2.0,
        api_qrcode_field="url",
        api_key_field="qrcode_key",
        api_poll_codes={
            "pending": 86101,
            "scanned": 86090,
            "confirmed": 0,
            "expired": 86038,  # 平台主动返回 expired
        },
        cookie_domains=[".bilibili.com"],
        cookie_name_contains=["SESSDATA", "bili_jct", "DedeUserID"],
        qr_ttl_seconds=180,  # B站 QR 3 分钟过期
    ),

    # ── Browser-based: 快手 ──
    "kuaishou": QrLoginStrategy(
        platform="kuaishou",
        mode="browser",
        login_url="https://passport.kuaishou.com/pc/account/login?sid=kuaishou.cp.api",
        qr_selectors=[
            "div.qrcode",
            ".qrcode",
            ".qr-login .qrcode",
            '[class*="qrcode"]',
        ],
        success_detector="cookie_exists",
        success_value="passToken",
        cookie_domains=[".kuaishou.com"],
        cookie_name_contains=["passToken", "userId", "kuaishou.web.cp"],
        wait_after_load=5,
        qr_ttl_seconds=120,  # 快手 QR 2 分钟过期
        use_headless=False,  # 快手也有 anti-bot
        # 默认在密码登录 tab,需先点击 "扫码登录" 切换
        pre_click_selector=".platform-switch.platform-switch-pc",
    ),

    # ── Browser-based: 小红书 ──
    "xiaohongshu": QrLoginStrategy(
        platform="xiaohongshu",
        mode="browser",
        login_url="https://creator.xiaohongshu.com/login",
        qr_selectors=[
            "img.css-1lhmg90",  # 实际 QR 元素的 class (196x196)
            ".qrcode-img img",
            "img.qrcode",
            ".login-qr img",
            'img[src*="qr"]',
        ],
        # 小红书登录后 URL 从 /login 跳转到 /new/home
        success_detector="url_contains",
        success_value="/new/home",
        cookie_domains=[".xiaohongshu.com", "creator.xiaohongshu.com"],
        cookie_name_contains=["access-token-creator.xiaohongshu.com", "web_session", "a1"],
        wait_after_load=5,
        # 默认显示短信登录，需先点击右上角扫码图标切换
        pre_click_selector="img.css-wemwzq",
        qr_ttl_seconds=180,  # 小红书 QR 3 分钟过期
    ),

    # ── Browser-based: 抖音 ──
    "douyin": QrLoginStrategy(
        platform="douyin",
        mode="browser",
        login_url="https://creator.douyin.com/",
        qr_selectors=[
            "img[class*=\"qrcode_img\"]",  # 抖音 QR 元素的 class (248x248)
            "img[alt*=\"二维码\"]",
            ".qrcode-img img",
            ".qr-code img",
        ],
        # 抖音扫码后：URL 变为 creator-micro/home（创作者后台首页）
        success_detector="url_contains",
        success_value="/creator-micro/",
        cookie_domains=[".douyin.com", "creator.douyin.com"],
        cookie_name_contains=["passport_auth_mix_state", "sessionid"],
        wait_after_load=3,
        qr_ttl_seconds=180,  # 抖音 QR 3 分钟过期
        use_headless=False,  # 抖音 anti-bot 强，headless 被拦截
    ),

    # ── Browser-based: 视频号 ──
    "wechat_channels": QrLoginStrategy(
        platform="wechat_channels",
        mode="browser",
        login_url="https://channels.weixin.qq.com/",
        qr_selectors=[
            "img.qrcode",  # 视频号 QR 在 iframe 内的精确选择器
            ".iframe-wrap img",
            'img[src*="data:image/png;base64"]',
            ".qrcode_img img",
            'img[src*="qrcode"]',
        ],
        # 视频号扫码确认后注入 sessionid + wxuin（与公众号同 mechanism）
        success_detector="cookie_exists",
        success_value="sessionid",
        cookie_domains=["channels.weixin.qq.com", ".weixin.qq.com"],
        cookie_name_contains=["sessionid", "wxuin", "data_ticket"],
        wait_after_load=5,
        qr_ttl_seconds=180,  # 视频号 QR 3 分钟过期
    ),
}


# ─── 通用 QR 发现规则（browser 模式兜底）───────────────────

GENERIC_QR_SELECTORS: list[str] = [
    # img-based
    'img[src*="qr"]', 'img[class*="qr"]', 'img[id*="qr"]',
    '[class*="qrcode"] img', '#qrcode img',
    'img[alt*="维码"]', 'img[alt*="QR"]', 'img[alt*="qr"]',
    # div/canvas-based
    'div.qrcode', '.qrcode', '[class*="qr-code"]', '[class*="qrcode"]',
    'canvas[class*="qr"]',
]
