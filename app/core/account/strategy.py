from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any


class KeepAliveStrategy(ABC):
    """平台保活策略基类"""

    @abstractmethod
    def platform(self) -> str:
        """平台标识"""

    @abstractmethod
    def keepalive(self, account_id: str, credential: dict[str, Any]) -> bool:
        """执行保活动作, 返回 True 表示存活/续期成功, False 表示失效"""

    def is_relogin_allowed(self) -> bool:
        """是否支持自动重新登录(默认不支持)"""
        return False

    def relogin(self, account_id: str) -> dict[str, Any] | None:
        """自动重新登录, 返回新credential或None(失败)"""
        return None
