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

    WX_SDK_PATH: str = "./libs/wx_video_sdk"
    ALERT_WEBHOOK_URL: str = ""


settings = Settings()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(settings.DATA_DIR)
if not DATA_DIR.is_absolute():
    DATA_DIR = PROJECT_ROOT / DATA_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)
