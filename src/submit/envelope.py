#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""请求信封构造 + 响应解密（NetSecKit 4.2.4），移植自 pace-forge。

服务端看到的 body / headerSign 结构：
    {"d":"<AES密文b64>","h":"<MD5>","k":"<RSA加密的AES key>","p":"101","t":"0"}

内层明文是固定顺序 JSON，末尾带 \n：
    {"data":"<业务JSON的b64>","keyDataFour":"…","keyDataOne":"…",
     "keyDataThree":"…","keyDataTwo":"…","platform":2,"timeStamp":<秒>}\n

关键细节（逐字对齐，改动需重新对真实服务器确认）：
  - AES-128-CBC 的 IV 是 16 字节全零（不是随机 IV）
  - AES key 每请求随机（字符集 KEY_ALPHABET），RSA-1024 PKCS#1 v1.5 加密放 k
  - 内层 JSON 字段顺序与末尾换行不能改，否则 h(MD5) 对不上
  - 响应 key 由 KDF(kd1..kd4) 派生，本地必须保留才能解开响应
"""

import base64
import hashlib
import json
import os
import time

from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import (
    load_der_public_key, PublicFormat, Encoding)

from .const import (KEY_ALPHABET, KEYDATA_TAIL, PROTO_VERSION,
                    REQ_RSA_PKCS1_B64, RESP_VERIFY_SPKI_B64)
from .kdf import response_kdf


class SessionKeys:
    """一次请求的会话密钥材料。"""

    def __init__(self, kd1: str, kd2: str, kd3: str, kd4: str):
        self.kd1, self.kd2, self.kd3, self.kd4 = kd1, kd2, kd3, kd4
        self.response_key = response_kdf(kd1, kd2, kd3, kd4)

    @staticmethod
    def generate() -> "SessionKeys":
        # 32 位 hex（uuid4 去横线等价），加固定尾巴切成四段
        raw = os.urandom(16).hex()
        candidate = raw + KEYDATA_TAIL
        return SessionKeys(candidate[0:10], candidate[10:20],
                           candidate[20:30], candidate[30:40])


def _aes128_cbc_encrypt(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
    c = Cipher(algorithms.AES(key), modes.CBC(iv))
    e = c.encryptor()
    # PKCS#7 填充
    pad = 16 - (len(plaintext) % 16)
    data = plaintext + bytes([pad] * pad)
    return e.update(data) + e.finalize()


def _aes128_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    c = Cipher(algorithms.AES(key), modes.CBC(iv))
    d = c.decryptor()
    plain = d.update(ciphertext) + d.finalize()
    pad = plain[-1]
    if not (1 <= pad <= 16) or plain[-pad:] != bytes([pad] * pad):
        raise ValueError("PKCS#7 去填充失败（响应 key 不匹配？）")
    return plain[:-pad]


def _rsa_encrypt(key_b64_pkcs1: str, plaintext: bytes) -> bytes:
    der = base64.b64decode(key_b64_pkcs1)
    pub = load_der_public_key(der)
    return pub.encrypt(plaintext, padding.PKCS1v15())


class Envelope:
    def __init__(self, wire: str, session: SessionKeys):
        self.wire = wire
        self.session = session


def seal_full(plaintext: str, session: SessionKeys = None,
              order: str = "insert") -> Envelope:
    """把业务明文（已是 JSON 字符串）打成信封。

    order: "insert" → d,h,k,p,t；"observed" → k,p,d,h,t（点位接口真实样本顺序）。
    """
    if session is None:
        session = SessionKeys.generate()

    b64_data = base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
    ts = int(time.time())
    inner = (
        '{"data":"%s","keyDataFour":"%s","keyDataOne":"%s",'
        '"keyDataThree":"%s","keyDataTwo":"%s","platform":2,"timeStamp":%d}\n'
    ) % (b64_data, session.kd4, session.kd1, session.kd3, session.kd2, ts)
    inner_bytes = inner.encode("utf-8")
    h = hashlib.md5(inner_bytes).hexdigest()

    alpha = KEY_ALPHABET.decode("ascii")
    req_key = "".join(alpha[b % len(alpha)] for b in os.urandom(16)).encode("ascii")
    d = base64.b64encode(_aes128_cbc_encrypt(req_key, b"\x00" * 16, inner_bytes)).decode("ascii")
    k = base64.b64encode(_rsa_encrypt(REQ_RSA_PKCS1_B64, req_key)).decode("ascii")

    if order == "observed":
        wire = '{"k":"%s","p":"%s","d":"%s","h":"%s","t":"0"}' % (k, PROTO_VERSION, d, h)
    else:
        wire = '{"d":"%s","h":"%s","k":"%s","p":"%s","t":"0"}' % (d, h, k, PROTO_VERSION)
    return Envelope(wire, session)


def seal(plaintext: str, order: str = "insert") -> Envelope:
    return seal_full(plaintext, None, order)


def open_response(wire: str, session: SessionKeys,
                  require_signature: bool = False) -> str:
    """解密响应，返回业务 JSON 原文。

    响应结构 {"r":"<AES密文b64>","s":"<RSA签名b64>","v":101}：
      v 必须 101 → AES-128-CBC(全零 IV, session.response_key) 去 PKCS#7
      → 验 s（MD5 明文 PKCS#1 v1.5，fail-closed 可选）
      → 内层 {"data":"<b64>"} 解出业务 JSON。
    """
    v = json.loads(wire)
    ver = v.get("v")
    if ver != 101:
        raise ValueError("响应版本不是 101，实为 %r" % ver)

    r = v.get("r")
    if r is None:
        raise ValueError("响应缺 r 字段")
    cipher = base64.b64decode(r)
    plain_padded = _aes128_cbc_decrypt(session.response_key, b"\x00" * 16, cipher)

    s = v.get("s", "")
    if s and not s.strip() == "":
        if not _verify_signature(plain_padded, s):
            if require_signature:
                raise ValueError("响应签名校验失败，数据可能被篡改")
    elif require_signature:
        raise ValueError("响应缺 s 字段，强制验签模式下不接受")

    inner = json.loads(plain_padded.decode("utf-8"))
    data_b64 = inner.get("data")
    if data_b64 is None:
        raise ValueError("内层缺 data 字段")
    return base64.b64decode(data_b64).decode("utf-8", "replace")


def _verify_signature(plaintext: bytes, sig_b64: str) -> bool:
    der = base64.b64decode(RESP_VERIFY_SPKI_B64)
    pub = load_der_public_key(der)
    sig = base64.b64decode(sig_b64)
    block_size = (pub.key_size + 7) // 8
    if len(sig) != block_size:
        return False
    n = pub.public_numbers().n
    e = pub.public_numbers().e
    sig_int = int.from_bytes(sig, "big")
    recovered = pow(sig_int, e, n)
    recovered_bytes = recovered.to_bytes(block_size, "big")
    if not recovered_bytes.startswith(b"\x00\x01"):
        return False
    rest = recovered_bytes[2:]
    try:
        sep = rest.index(b"\x00") + 2
    except ValueError:
        return False
    if sep < 10 or any(b != 0xFF for b in recovered_bytes[2:sep]):
        return False
    recovered_digest = recovered_bytes[sep + 1:]
    expected = hashlib.md5(plaintext).digest()
    # 比末尾 N 字节：兼容裸 MD5（16B）与 DigestInfo（34B）两种 PKCS#1 T 形态
    return (len(recovered_digest) >= len(expected)
            and recovered_digest[-len(expected):] == expected)


def _selftest() -> None:
    env = seal('{"a":1}')
    v = json.loads(env.wire)
    for key in ["d", "h", "k", "p", "t"]:
        assert key in v, "缺字段 %s" % key
    assert v["p"] == "101" and v["t"] == "0"
    assert len(v["k"]) == 172, "RSA-1024 密文 b64 应 172 字符"
    assert len(v["h"]) == 32
    # 同明文两次信封必须不同（随机 key + 随机会话）
    a = seal('{"a":1}')
    b = seal('{"a":1}')
    assert json.loads(a.wire)["d"] != json.loads(b.wire)["d"]


if __name__ == "__main__":
    _selftest()
    print("envelope self-test OK")
