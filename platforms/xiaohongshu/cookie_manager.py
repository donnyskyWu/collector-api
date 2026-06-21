"""Cookie 持久化管理。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .config import XHS_COOKIE_FILE


class CookieManager:
    """管理小红书登录 Cookie 的持久化与状态检查。"""

    def __init__(self):
        self.cookie_file = Path(XHS_COOKIE_FILE)
        self._cookies: list[dict] = []
        self._cookie_str: str = ""

    # ── 文件读写 ──

    def load(self) -> bool:
        """从文件加载 Cookie，返回是否成功。"""
        if not self.cookie_file.exists():
            return False
        try:
            data = json.loads(self.cookie_file.read_text(encoding="utf-8"))
            self._cookies = data.get("cookies", [])
            self._cookie_str = data.get("cookie_str", "")
            return True
        except (json.JSONDecodeError, KeyError):
            return False

    def save(self, cookies: list[dict], cookie_str: str = ""):
        """保存 Cookie 到文件 + 同步写入 Registry。"""
        self._cookies = cookies
        self._cookie_str = cookie_str
        self.cookie_file.parent.mkdir(parents=True, exist_ok=True)
        self.cookie_file.write_text(
            json.dumps(
                {"cookies": cookies, "cookie_str": cookie_str, "saved_at": time.time()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        self._sync_to_registry()

    def _sync_to_registry(self):
        """将凭证同步写入统一账号 Registry"""
        try:
            from app.core.account.registry import get_registry
            reg = get_registry()
            credential = {"cookie": self._cookie_str}
            for acct in reg.list_by_platform("xiaohongshu"):
                cred = reg.get_credential(acct["account_id"])
                if cred and cred.get("cookie") == self._cookie_str:
                    return  # 已存在
            nickname = "小红书"
            for c in self._cookies:
                if c.get("name") == "web_session":
                    # 从 cookie 中提取 nickname 不易，用默认名
                    pass
            reg.create("xiaohongshu", credential, identity={}, nickname=nickname)
        except Exception:
            pass  # Registry 同步失败不影响主流程

    # ── 属性 ──

    @property
    def cookies(self) -> list[dict]:
        if not self._cookies:
            self.load()
        return self._cookies

    @property
    def cookie_str(self) -> str:
        if not self._cookie_str:
            self.load()
        return self._cookie_str

    @property
    def exists(self) -> bool:
        if not self._cookies:
            self.load()
        return bool(self._cookies)

    def clear(self):
        """清空 Cookie。"""
        self._cookies = []
        self._cookie_str = ""
        if self.cookie_file.exists():
            self.cookie_file.unlink()

    def is_valid(self) -> bool:
        """简单检查 Cookie 是否仍在有效期内。"""
        if not self._cookies:
            self.load()
        if not self._cookies:
            return False
        # 检查是否有 web_session 这个关键字段
        for c in self._cookies:
            if c.get("name") == "web_session":
                expires = c.get("expires", 0)
                if expires and expires < time.time():
                    return False
                return True
        return False


cookie_manager = CookieManager()
