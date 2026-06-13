"""XHS-specific configuration with fallbacks to global settings."""
from __future__ import annotations

import os
from pathlib import Path

from app.config import settings as global_settings, DATA_DIR

# Keep global settings reference for shared fields
settings = global_settings

# ── XHS-specific settings ──

# API base URL
XHS_API_URL: str = getattr(global_settings, "xhs_api_url", "https://edith.xiaohongshu.com")

# Web base URL
XHS_BASE_URL: str = getattr(global_settings, "xhs_base_url", "https://www.xiaohongshu.com")

# Cookie file path (XHS-specific)
XHS_COOKIE_FILE: str = getattr(global_settings, "xhs_cookie_file", "") or str(
    DATA_DIR / "cookies" / "xiaohongshu.json"
)

# Download directory
XHS_DOWNLOAD_DIR: str = getattr(global_settings, "xhs_download_dir", "") or str(
    DATA_DIR / "downloads" / "xiaohongshu"
)

# Headless mode (default True in server context)
HEADLESS: bool = getattr(global_settings, "headless", True)
