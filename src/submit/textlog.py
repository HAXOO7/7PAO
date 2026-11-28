#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日志文本处理：敏感字段脱敏 + 多字节安全截断 + 关键词归类。
移植自 NekoSportsWorldTool 谱系 HAXOO7/runOO7 · src/textlog.rs。

用途：CLI 回显 / Web 日志面板共用。敏感值（token/password/passToken/secret 等）
保留前后各 4 字符、中间打码；截断按字符（不劈多字节）；入站行 √/×/⚠ 归类用于着色。
"""

from enum import Enum
from typing import Dict, List, Tuple


class LogKind(str, Enum):
    PLAIN = "plain"
    OK = "ok"
    ERR = "err"
    WARN = "warn"


# 登录会话、GT4 验证及常见鉴权响应中的凭证字段（键名忽略大小写）。
SENSITIVE_KEYS = (
    "token", "password", "passtoken", "access_token",
    "refresh_token", "authorization", "secret",
)


def classify(text: str) -> Tuple[LogKind, str]:
    """归类并剥离着色前缀：入站 √/×/⚠ 仅用于着色，不进展示文本。"""
    for prefix, kind in (("×", LogKind.ERR), ("⚠", LogKind.WARN), ("√", LogKind.OK)):
        if text.startswith(prefix):
            return kind, text[len(prefix):].lstrip()
    if "失败" in text or "错误" in text:
        return LogKind.ERR, text
    if "成功" in text:
        return LogKind.OK, text
    return LogKind.PLAIN, text


def clean(text: str) -> str:
    """只取展示文本（CLI 输出用）。"""
    return classify(text)[1]


def truncate(s: str, n: int) -> str:
    """按字符截断（字节切片会劈开多字节字符）。"""
    if n <= 0:
        return ""
    return s[:n]


def mask(value: str) -> str:
    """敏感值保留前后各 4 字符、中间打码；不超过 8 字符时全部掩码。"""
    if len(value) <= 8:
        return "****"
    return "%s****%s" % (value[:4], value[-4:])


def redact_json(value) -> object:
    """递归掩码敏感键的字符串值（键名忽略大小写）；保留原业务数据。"""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            kl = str(k).lower()
            if isinstance(v, str) and kl in SENSITIVE_KEYS:
                out[k] = mask(v)
            else:
                out[k] = redact_json(v)
        return out
    if isinstance(value, list):
        return [redact_json(x) for x in value]
    return value
