from __future__ import annotations
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    HOST: str = "0.0.0.0"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"

    API_TOKEN: str = "change-me-in-production"

    DATA_DIR: str = "./data"

    RATE_LIMIT_PER_ACCOUNT: int = 10
    RATE_LIMIT_GLOBAL: int = 50
    CIRCUIT_BREAKER_THRESHOLD: int = 5
    CIRCUIT_BREAKER_TIMEOUT: int = 300

    # 微信公众号后台探测会消耗 searchbiz 配额，默认每 12 小时最多探测一次。
    WECHAT_MP_KEEPALIVE_INTERVAL_SECONDS: int = 43200

    # QR 会话管理
    # 200 号场景需要 ≥50。设 0 表示无限制
    QR_MAX_SESSIONS: int = 50
    QR_CLEANUP_INTERVAL: int = 30
    QR_SESSION_TTL_SECONDS: int = 300
    # 启动 QR 的最大并发数 (0=无限制)
    QR_MAX_CONCURRENT_START: int = 5

    # API 限流 (防御 DoS + 异常客户端)
    # 单个 token 每分钟最大请求数。0=无限
    API_RATE_LIMIT_PER_MIN: int = 120
    # 单个 session_id 每分钟最大 poll 次数。0=无限
    QR_POLL_RATE_LIMIT_PER_MIN: int = 30
    # 单个 IP 每分钟最大请求数。0=无限
    API_RATE_LIMIT_PER_IP_PER_MIN: int = 200

    # 账号导入批量上限
    ACCOUNT_BATCH_IMPORT_MAX: int = 50

    # CORS (空列表=拒绝所有跨域)
    CORS_ALLOWED_ORIGINS: str = ""

    # Playwright Chrome 可执行文件路径 (Linux/Windows 部署用)
    # Mac 默认路径可省略,会自动 fallback 到 channel="chrome"
    CHROME_EXECUTABLE_PATH: str = ""

    WX_SDK_PATH: str = "./libs/wx_video_sdk"

    # P0-2: 凭据加密开关
    # 生产必须配 CREDENTIAL_FERNET_KEY,缺失时启动会拒绝
    # 仅当 ALLOW_PLAINTEXT_CREDENTIALS=true 才豁免 (本地开发/测试)
    CREDENTIAL_FERNET_KEY: str = ""
    ALLOW_PLAINTEXT_CREDENTIALS: bool = False

    # P1-6: 信任的反向代理 (逗号分隔, 留空 = 不信任 X-Forwarded-For)
    # 配了之后,XFF 只有从这些 IP 来的请求才解析,否则用 request.client.host
    # 防止 per-IP 限流被攻击者伪造 XFF 绕过
    TRUSTED_PROXIES: str = ""

    # P2-9: 允许的 Host 头 (逗号分隔, 留空=允许所有, 生产建议配置)
    # 防 Host header 攻击 (缓存投毒 / 密码重置链接伪造)
    ALLOWED_HOSTS: str = ""
    ALERT_WEBHOOK_URL: str = ""

    # 抖音外部竞品采集 Cookie（.env 中 DOUYIN_COOKIE，含 sessionid）
    DOUYIN_COOKIE: str = ""


settings = Settings()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(settings.DATA_DIR)
if not DATA_DIR.is_absolute():
    DATA_DIR = PROJECT_ROOT / DATA_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)
