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

    # 是否使用 headless 模式。二维码服务始终禁止弹出可见浏览器；
    # 该字段仅为兼容旧配置，运行时会强制为 True。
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
    api_accept_url: str = ""                  # 确认登录的 API（快手专用）
    api_callback_url: str = ""                # 获取最终凭据的 API（快手专用）
    api_poll_interval: float = 2.0            # 轮询间隔
    api_qrcode_field: str = "url"             # 响应中 QR url 的字段名
    api_key_field: str = "qrcode_key"         # 响应中 key 的字段名
    api_poll_codes: dict = field(default_factory=dict)  # {pending: 86101, scanned: 86090, confirmed: 0, expired: 86038}

    # ── 平台 API 参数配置 ──
    api_params: dict = field(default_factory=dict)  # 平台专用参数（快手 sid/channelType 等）


# ─── 平台策略定义 ──────────────────────────────────────────

STRATEGIES: dict[str, QrLoginStrategy] = {

    # ── API-based: 微信公众号 ──
    # 流程: GET / → startlogin → getqrcode → action=ask(轮询) → action=login(获取凭据)
    "wechat_mp": QrLoginStrategy(
        platform="wechat_mp",
        mode="api",
        login_url="https://mp.weixin.qq.com/",  # 浏览器降级备用
        qr_selectors=['img[src*="getqrcode"]', "img.login__type__container__scan__qrcode"],
        success_detector="url_contains",
        success_value="token=",
        cookie_domains=["mp.weixin.qq.com"],
        cookie_name_contains=["wxuin", "data_ticket", "slave_user", "bizuin"],
        qr_ttl_seconds=180,
        # API 模式：getqrcode 返回 JPEG 图片二进制
        api_generate_url="https://mp.weixin.qq.com/cgi-bin/scanloginqrcode",
        api_poll_url="https://mp.weixin.qq.com/cgi-bin/scanloginqrcode",
        api_callback_url="https://mp.weixin.qq.com/cgi-bin/bizlogin",
        api_poll_codes={"pending": 0, "scanned": 4, "confirmed": 1, "expired": 3},
        api_params={"ua": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5 Safari/605.1.15"},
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

    # ── API-based: 快手创作者后台 ──
    # 文档: id.kuaishou.com/rest/c/infra/ks/qr/start + scanResult + acceptResult + callback
    "kuaishou": QrLoginStrategy(
        platform="kuaishou",
        mode="api",
        login_url="https://passport.kuaishou.com/pc/account/login/?sid=kuaishou.web.cp.api",  # 浏览器降级备用
        qr_selectors=["div.qrcode", ".qrcode", '[class*="qrcode"]'],
        success_detector="cookie_exists",
        success_value="passToken",
        cookie_domains=[".kuaishou.com", ".id.kuaishou.com"],
        cookie_name_contains=["passToken", "userId", "kuaishou.web.cp"],
        qr_ttl_seconds=120,
        # API 模式参数
        api_generate_url="https://id.kuaishou.com/rest/c/infra/ks/qr/start",
        api_poll_url="https://id.kuaishou.com/rest/c/infra/ks/qr/scanResult",
        api_accept_url="https://id.kuaishou.com/rest/c/infra/ks/qr/acceptResult",
        api_callback_url="https://id.kuaishou.com/pass/kuaishou/login/qr/callback",
        api_qrcode_field="imageData",
        api_key_field="qrLoginToken",
        api_poll_codes={"pending": 0, "scanned": 1, "confirmed": 1, "expired": 707},
        api_params={"sid": "kuaishou.web.cp.api", "channelType": "PC_PAGE", "isWebSig4": "true"},
    ),

    # ── API-based: 快手前台用户登录（用于前台搜索/用户主页）──
    # 与创作者后台同 API，仅 sid/channelType 不同
    "kuaishou_front": QrLoginStrategy(
        platform="kuaishou_front",
        mode="api",
        login_url="https://passport.kuaishou.com/pc/account/login/?sid=kuaishou.web.api",  # 浏览器降级备用
        qr_selectors=["div.qrcode img", "div.qrcode", '[class*="qrcode"] img'],
        success_detector="cookie_exists",
        success_value="kuaishou.server.webday7_st",
        cookie_domains=[".kuaishou.com", ".id.kuaishou.com"],
        cookie_name_contains=["userId", "kuaishou.server.webday7_st", "kwssectoken"],
        qr_ttl_seconds=300,
        # API 模式参数（与创作者后台同 API，不同 sid/channelType）
        api_generate_url="https://id.kuaishou.com/rest/c/infra/ks/qr/start",
        api_poll_url="https://id.kuaishou.com/rest/c/infra/ks/qr/scanResult",
        api_accept_url="https://id.kuaishou.com/rest/c/infra/ks/qr/acceptResult",
        api_callback_url="https://id.kuaishou.com/pass/kuaishou/login/qr/callback",
        api_qrcode_field="imageData",
        api_key_field="qrLoginToken",
        api_poll_codes={"pending": 0, "scanned": 1, "confirmed": 1, "expired": 707},
        api_params={"sid": "kuaishou.server.webday7", "channelType": "UNKNOWN", "isWebSig4": "true"},
    ),

    # ── API-based: 小红书创作者平台 ──
    # customer.xiaohongshu.com，无需签名，2步完成
    "xiaohongshu_cp": QrLoginStrategy(
        platform="xiaohongshu_cp",
        mode="api",
        cookie_domains=["customer.xiaohongshu.com", ".xiaohongshu.com"],
        cookie_name_contains=["web_session", "a1"],
        qr_ttl_seconds=180,
        api_generate_url="https://customer.xiaohongshu.com/api/cas/customer/web/qr-code",
        api_poll_url="https://customer.xiaohongshu.com/api/cas/customer/web/qr-code",
        api_qrcode_field="url",
        api_key_field="id",
        api_poll_codes={"pending": 2, "scanned": 3, "confirmed": 1, "expired": 0},
        api_params={"service": "https://creator.xiaohongshu.com"},
    ),

    # ── API-based: 小红书 ──
    # 需要已有 Cookie 中的 a1 进行签名（qrcode/create 依赖真实 a1，非匿名 session）
    "xiaohongshu": QrLoginStrategy(
        platform="xiaohongshu",
        mode="api",
        login_url="https://creator.xiaohongshu.com/login",  # 浏览器降级备用
        qr_selectors=["img.css-1lhmg90", ".qrcode-img img", "img.qrcode", 'img[src*="qr"]'],
        success_detector="url_contains",
        success_value="/new/home",
        cookie_domains=[".xiaohongshu.com", "creator.xiaohongshu.com"],
        cookie_name_contains=["web_session", "a1"],
        qr_ttl_seconds=180,
        api_generate_url="https://edith.xiaohongshu.com/api/sns/web/v1/login/qrcode/create",
        api_poll_url="https://edith.xiaohongshu.com/api/qrcode/userinfo",
        api_callback_url="https://edith.xiaohongshu.com/api/sns/web/v1/login/qrcode/status",
        api_qrcode_field="url",
        api_key_field="qr_id",
        api_poll_codes={"pending": 0, "scanned": 1, "confirmed": 2, "expired": -1},
        api_params={"need_real_cookie": "true"},
    ),

    # ── Browser-based: 抖音创作者后台 ──
    # API 模式已确认完全不可用：
    #   - login.douyin.com 返回 4031 IP 封禁（所有 httpx/curl_cffi 请求）
    #   - is_from_ttaccountsdk=1 绕过 4031 但返回"身份验证"QR（非登录 QR，poll 返回"非法应用"）
    #   - 创作者后台 QR 需在浏览器中展示（canvas 渲染，JS 动态生成）
    # 使用 Playwright 打开 creator.douyin.com，页面显示 QR（canvas 动画 QR），等待 URL 切换到 creator-micro/
    "douyin": QrLoginStrategy(
        platform="douyin",
        mode="browser",
        login_url="https://creator.douyin.com/",
        qr_selectors=[
            "canvas:nth-of-type(2)",           # 第2个 canvas 是 180x180 的 QR
            "canvas",
            "img[class*=\"qrcode_img\"]",
            "img[alt*=\"二维码\"]",
            ".qrcode-img img",
        ],
        success_detector="url_contains",
        success_value="/creator-micro/",
        cookie_domains=[".douyin.com", "creator.douyin.com"],
        cookie_name_contains=["sessionid"],
        qr_ttl_seconds=180,
        # 保留 API 参数用于 fallback（虽然不可用，但保持架构一致）
        api_generate_url="https://login.douyin.com/passport/web/get_qrcode/",
        api_poll_url="https://login.douyin.com/passport/web/check_qrconnect/",
        api_qrcode_field="qrcode",
        api_key_field="token",
        api_poll_codes={"pending": "new", "scanned": "scanned", "confirmed": "confirmed", "expired": "expired"},
        api_params={"aid": "2906", "passport_jssdk_version": "2.4.3", "is_frontier": "false",
                   "language": "zh"},
    ),

    # ── Browser-based: 抖音前台用户登录（用于搜索前台数据）──
    # 注意：www.douyin.com 无独立 QR 登录页（首页无 QR 元素，/login/ 返回 JSON 错误）。
    # 与 douyin（创作者）使用同一个 creator.douyin.com 页面登录。
    # Cookie domain 为 .douyin.com，前台和创作者共享同一 session。
    # 区别仅在 success_detector 和 cookie 过滤：
    #   - douyin: 等待 URL 跳转到 /creator-micro/
    #   - douyin_front: 等待 sessionid Cookie 出现即可
    "douyin_front": QrLoginStrategy(
        platform="douyin_front",
        mode="browser",
        login_url="https://creator.douyin.com/",
        qr_selectors=[
            "canvas",
            "img[class*=\"qrcode_img\"]",
            "img[alt*=\"二维码\"]",
            ".qrcode-img img",
        ],
        success_detector="cookie_exists",
        success_value="sessionid",
        cookie_domains=[".douyin.com"],
        cookie_name_contains=["sessionid", "sid_tt"],
        qr_ttl_seconds=180,
        api_generate_url="https://login.douyin.com/passport/web/get_qrcode/",
        api_poll_url="https://login.douyin.com/passport/web/check_qrconnect/",
        api_qrcode_field="qrcode",
        api_key_field="token",
        api_poll_codes={"pending": "new", "scanned": "scanned", "confirmed": "confirmed", "expired": "expired"},
        api_params={"aid": "6383", "passport_jssdk_version": "3.1.3", "is_frontier": "true",
                   "language": "zh"},
    ),

    # ── API-based: 视频号（开放平台 OAuth 页面）──
    # 流程: GET OAuth 页面 → 提取 uuid → GET /connect/qrcode/{uuid} 获取 JPEG 二维码
    #      → 长轮询 long.open.weixin.qq.com 获取 wx_code
    #      → GET callback URL 获取 session cookie
    # 降级: Playwright 打开 OAuth 页面，等待 oauth-callback.html 跳转
    "wechat_channels": QrLoginStrategy(
        platform="wechat_channels",
        mode="api",
        # 浏览器降级备用
        login_url=(
            "https://open.weixin.qq.com/connect/qrconnect"
            "?appid=wx20d84d087938fd46&scope=snsapi_login"
            "&redirect_uri=https://channels.weixin.qq.com/platform/oauth-callback.html"
        ),
        qr_selectors=[
            'img[src*="qrcode"]',
            "img.qrcode",
            'img[src*="connect/qrcode"]',
        ],
        success_detector="url_contains",
        success_value="oauth-callback.html",
        cookie_domains=[".weixin.qq.com", "channels.weixin.qq.com"],
        cookie_name_contains=["sessionid", "wxuin"],
        wait_after_load=5,
        qr_ttl_seconds=180,
        # API 模式: OAuth 页面 → 提取 uuid → /connect/qrcode/{uuid} JPEG → 长轮询
        api_generate_url="https://open.weixin.qq.com/connect/qrconnect",
        api_poll_url="https://long.open.weixin.qq.com/connect/l/qrconnect",
        api_callback_url="https://channels.weixin.qq.com/platform/oauth-callback.html",
        api_qrcode_field="qrcode_jpeg",  # 特殊标记：使用 /connect/qrcode/{uuid} JPEG
        api_key_field="uuid",
        api_poll_interval=1.0,  # 长轮询本身阻塞，只需短超时重试
        api_poll_codes={"pending": "timeout", "scanned": 402, "confirmed": 405, "expired": 403},
        api_params={
            "appid": "wx20d84d087938fd46",
            "scope": "snsapi_login",
            "redirect_uri": "https://channels.weixin.qq.com/platform/oauth-callback.html",
        },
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
