"""统一敏感信息脱敏与密钥检测工具（P-20 / FR-09）。"""

from __future__ import annotations

import re
from typing import Any

_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.MULTILINE,
)
_SECRET_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_PRIVATE_KEY_RE, "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"sk-[A-Za-z0-9_-]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{20,}"), r"\1[REDACTED_TOKEN]"),
)
_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "authorization",
    "private_key",
    "access_token",
    "refresh_token",
    "token",
)


def redact_text(text: str) -> str:
    """对文本中的常见密钥、令牌与私钥块执行脱敏替换。"""
    if not text:
        return text
    cleaned = text
    for pattern, repl in _SECRET_REPLACEMENTS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def redact_data(value: Any, *, max_depth: int = 8) -> Any:
    """递归脱敏 dict/list 中的敏感键与文本值。"""
    if max_depth <= 0:
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_data(item, max_depth=max_depth - 1) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(part in key_lower for part in _SENSITIVE_KEY_PARTS) and isinstance(v, str) and v:
                # 避免误脱敏 token 计数整数字段（如 input_tokens / output_tokens）
                result[k] = "[REDACTED]"
            else:
                result[k] = redact_data(v, max_depth=max_depth - 1)
        return result
    return value


def find_secret_matches(text: str) -> list[str]:
    """检测文本中是否包含疑似明文密钥或私钥头，返回命中的规则标签列表。"""
    hits: list[str] = []
    labels = ("private_key", "openai_api_key", "github_token", "aws_key", "bearer_token")
    for (pattern, _), label in zip(_SECRET_REPLACEMENTS, labels):
        if pattern.search(text):
            hits.append(label)
    return hits
