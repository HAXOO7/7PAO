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


# ---------------------------------------------------------------------------
# 提交报文 signature / originalSign —— 对齐 Neko HAXOO7/runOO7 · crypto/sign.rs。
#
# 与 tokenSign 不同：提交签名不是「全 key 按名排序 + 全字段」，而是
# 固定 31 字段顺序 + Android String.valueOf 语义（null→"null"、bool→"true"/"false"），
# 过滤掉 signature/originalSign 两位本身。originalSign 用自然序拼接（无 MD5 无盐）。
# 全 key 的 sign_with_salt 仅保留给 tokenSign（3 key）用，提交不再走它。
# ---------------------------------------------------------------------------

# UploadSignEntity 31 字段固定顺序（对齐 Neko UPLOAD_SIGN_FIELD_ORDER）。
UPLOAD_SIGN_FIELD_ORDER = [
    "sportType", "totalTime", "totalDis", "speed", "startTime", "stopTime",
    "complete", "selDistance", "unCompleteReason", "getPrize", "status",
    "uuid", "uid", "avgStepFreq", "totalSteps", "selectedUnid", "calorie",
    "policy", "selRunTime", "validDis", "validTime", "useMobilityTools",
    "errorCode", "geeToken", "unauthorized", "themeId", "faceCheck",
    "goalId", "address", "avgPower", "totalAscent",
]


def _android_value(v) -> str:
    """Android String.valueOf 语义：None→"null"、bool→"true"/"false"、其余原样。"""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _build_sign_map(body: dict, has_room_id: bool) -> list:
    """按 31 字段固定顺序取值（缺字段跳过），可选 roomId。过滤 signature。"""
    m = []
    for key in UPLOAD_SIGN_FIELD_ORDER:
        if key in body:
            m.append((key, _android_value(body[key])))
    if has_room_id and "roomId" in body:
        m.append(("roomId", _android_value(body["roomId"])))
    m = [(k, v) for k, v in m if k.lower() != "signature"]
    return m


def sport_signature(body: dict, has_room_id: bool = False) -> str:
    """提交报文 signature：31 字段固定序 + String.valueOf + 忽略大小写排序 + MD5(串+盐)。"""
    items = _build_sign_map(body, has_room_id)
    items.sort(key=lambda kv: kv[0].lower())
    query = "&".join("%s=%s" % (k, v) for k, v in items)
    return hashlib.md5((query + SIGN_SALT).encode("utf-8")).hexdigest()


def original_sign(body: dict, has_room_id: bool = False) -> str:
    """提交 originalSign：同一组字段按原始 key 自然序（大小写敏感）拼接，无 MD5 无盐。"""
    items = _build_sign_map(body, has_room_id)
    items.sort(key=lambda kv: kv[0])
    return "&".join("%s=%s" % (k, v) for k, v in items)


def _selftest() -> None:
    got = token_sign({"uid": "123", "token": "abc", "timeStamp": "1730000000000"})
    assert got == "3388658301c0b8e4a40f73cc17c81e71", "签名与 Rust 黄金向量不一致：%s" % got
    assert len(token_sign({"a": "1"})) == 32
    # Neko 黄金向量（31 字段 + roomId 样例）——对齐 HAXOO7/runOO7 crypto/sign.rs tests。
    sample = {
        "sportType": 3, "totalTime": 1000, "totalDis": 1200, "speed": 1200,
        "startTime": 1700000000000, "stopTime": 1700000001000, "complete": True,
        "selDistance": 1500, "unCompleteReason": 0, "getPrize": False, "status": 1,
        "uuid": "test-uuid", "uid": 13056447, "avgStepFreq": 134, "totalSteps": 1000,
        "selectedUnid": 57501, "calorie": 0, "policy": 0, "selRunTime": 0,
        "validDis": 1100, "validTime": 900, "useMobilityTools": 0, "errorCode": 0,
        "geeToken": "", "unauthorized": 0, "themeId": 0, "faceCheck": 1,
        "goalId": None, "address": "", "avgPower": 0, "totalAscent": 0,
        "roomId": 1001,
    }
    assert sport_signature(sample, True) == "f2b958b2b9c8e99c4156076fbc72aabe", "Neko roomId 向量不符"
    assert sport_signature(sample, False) == "6187185669bbd60d0c9ff4148f33e16d", "Neko 无 roomId 向量不符"
    orig = original_sign(sample, True)
    assert orig.startswith("address=&avgPower=0&avgStepFreq=134&calorie=0&complete=true&errorCode=0&faceChec")
    assert "goalId=null" in orig, "goalId=None 应输出 'null'（Android String.valueOf）"


if __name__ == "__main__":
    _selftest()
    print("sign self-test OK")
