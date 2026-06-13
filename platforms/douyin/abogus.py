"""a_bogus 签名引擎

封装 Node.js + douyin.js 的 subprocess 调用。
函数名注意拼写：sign_datail（不是 sign_detail）
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

_JS_PATH = Path(__file__).parent / "douyin.js"


def _load_js() -> str:
    """加载 JS 签名脚本"""
    return _JS_PATH.read_text(encoding="utf-8")


_JS_CODE = _load_js()


def sign(query: str, user_agent: str, fn_name: str = "sign_datail") -> str:
    """生成 a_bogus 签名

    Args:
        query: URL 查询参数字符串 (key=value&key=value)
        user_agent: User-Agent 字符串
        fn_name: JS 函数名，默认为 sign_datail

    Returns:
        a_bogus 签名字符串
    """
    wrapper = f"""
{_JS_CODE}
const query = {json.dumps(query)};
const ua = {json.dumps(user_agent)};
console.log({fn_name}(query, ua));
"""
    result = subprocess.run(
        ["node", "-e", wrapper],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(f"a_bogus 签名失败: {result.stderr}")
    return result.stdout.strip()


def sign_params(params: dict, user_agent: str) -> str:
    """从参数字典生成 a_bogus 签名"""
    from urllib.parse import quote
    query = "&".join([f"{k}={quote(str(v))}" for k, v in params.items()])
    return sign(query, user_agent)
