#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""加盐 MD5 签名，移植自 pace-forge src/crypto/sign.rs。

算法（tokenSign 与提交 signature 共用）：
  丢弃 None 值与 signature 键 → 布尔转小写 → 按 (key.lower(), key) 双键排序
  → "k1=v1&k2=v2&..." 末尾接盐 → MD5 小写 hex。

注意这是摘要不是 HMAC，盐是公开常量。

黄金向量（Rust 侧 cargo test）：
  token_sign({"uid":"123","token":"abc","timeStamp":"1730000000000"})
  == 3388658301c0b8e4a40f73cc17c81e71
"""

import hashlib

from .const import SIGN_SALT


def _canonical(fields: dict) -> str:
    items = [(k, str(v)) for k, v in fields.items()
             if v is not None and k.lower() != "signature"]
    items.sort(key=lambda kv: (kv[0].lower(), kv[0]))
    return "&".join("%s=%s" % (k, v) for k, v in items)


def sign_with_salt(fields: dict, salt: str) -> str:
    return hashlib.md5((_canonical(fields) + salt).encode("utf-8")).hexdigest()


def token_sign(fields: dict) -> str:
    """请求头 tokenSign。"""
    return sign_with_salt(fields, SIGN_SALT)


def sport_signature(fields: dict) -> str:
    """提交报文 signature（与 tokenSign 同一套算法）。"""
    return sign_with_salt(fields, SIGN_SALT)


def original_sign(fields: dict) -> str:
    """Android 侧按原始字符串（大小写敏感）排序后的拼接串，仅用于排查。"""
    items = [(k, str(v)) for k, v in fields.items()
             if v is not None and k.lower() != "signature"]
    items.sort(key=lambda kv: kv[0])
    return "&".join("%s=%s" % (k, v) for k, v in items)


def _selftest() -> None:
    got = token_sign({"uid": "123", "token": "abc", "timeStamp": "1730000000000"})
    assert got == "3388658301c0b8e4a40f73cc17c81e71", "签名与 Rust 黄金向量不一致：%s" % got
    assert len(token_sign({"a": "1"})) == 32


if __name__ == "__main__":
    _selftest()
    print("sign self-test OK")
