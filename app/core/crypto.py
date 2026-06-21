"""敏感数据加解密 (Fernet 对称加密)

用于加密账号 credential 字段 (cookie/token 字符串)。
密钥从 settings.CREDENTIAL_FERNET_KEY 读 (生产必须 32 字节 url-safe base64)。

P0-2: 启动时强制要求 key,缺失则启动即崩 (除非显式 ALLOW_PLAINTEXT_CREDENTIALS=true)
"""

from __future__ import annotations
import os
import logging
from typing import Any

logger = logging.getLogger("collector.crypto")

_singleton = None
_checked = False


def _get_fernet():
    """延迟初始化 Fernet。第一次调用时检查 key 是否配置,缺失则 RuntimeError."""
    global _singleton, _checked
    if _singleton is not None:
        return _singleton

    from app.config import settings
    key = settings.CREDENTIAL_FERNET_KEY.strip() if settings.CREDENTIAL_FERNET_KEY else ""

    if not key:
        # P0-2: 第一次调用时检查,缺失 key 强制要求配置
        if not _checked:
            _checked = True
            if not settings.ALLOW_PLAINTEXT_CREDENTIALS:
                raise RuntimeError(
                    "CREDENTIAL_FERNET_KEY 未配置 — 拒绝以明文存储凭据。\n"
                    "生成密钥: python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'\n"
                    "然后在 .env 中设置: CREDENTIAL_FERNET_KEY=<生成的密钥>\n"
                    "或本地开发临时豁免: ALLOW_PLAINTEXT_CREDENTIALS=true (生产禁止)"
                )
            logger.warning(
                "CREDENTIAL_FERNET_KEY 未配置且 ALLOW_PLAINTEXT_CREDENTIALS=true, "
                "credential 将以明文存储 — 仅供开发/测试使用"
            )
        return None

    try:
        from cryptography.fernet import Fernet
        _singleton = Fernet(key.encode() if isinstance(key, str) else key)
        _checked = True
        return _singleton
    except Exception as e:
        raise RuntimeError(
            f"Fernet 初始化失败 (检查 CREDENTIAL_FERNET_KEY 格式, 须为 32 字节 url-safe base64): {e}"
        )


def is_encryption_enabled() -> bool:
    return _get_fernet() is not None


def encrypt_credential(cred: dict) -> str:
    """加密 credential dict → Fernet token (str)"""
    import json
    f = _get_fernet()
    if f is None:
        # 仅在 ALLOW_PLAINTEXT_CREDENTIALS=true 时走这里
        return json.dumps(cred, ensure_ascii=False)
    raw = json.dumps(cred, ensure_ascii=False).encode()
    return f.encrypt(raw).decode()


def decrypt_credential(blob: str) -> dict:
    """解密 → credential dict
    自动兼容: Fernet token (新) / JSON 字符串 (历史明文)
    """
    import json
    f = _get_fernet()
    if f is None:
        # 明文模式: blob 应该是 JSON 字符串
        return json.loads(blob)
    # 先尝试 Fernet 解密
    try:
        raw = f.decrypt(blob.encode() if isinstance(blob, str) else blob)
        return json.loads(raw.decode())
    except Exception:
        # 兼容历史明文数据 (迁移期): 尝试 JSON 解析
        try:
            return json.loads(blob)
        except Exception as e:
            logger.error("credential 解密失败 (既不是 Fernet token 也不是 JSON): %s", e)
            return {}
