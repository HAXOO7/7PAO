#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""响应密钥派生（NetSecKit 自定义 KDF），逐位移植自 pace-forge src/crypto/kdf.rs。

三段式：byte_hash → feistel_transform → final_mix。位运算必须逐位对齐，
任何一处差异都会导致响应解不出来（表现为 JSON 解析失败）。

黄金向量（来自 Rust 侧 cargo test，换实现时必须逐位一致）：
    response_kdf("0123456789" x4) == c2 c3 fb fb ff ff ff ff ff ff ff ff 00 00 00 00
"""

U32 = 0xFFFFFFFF


def _rot_right(v: int, n: int) -> int:
    v &= U32
    return ((v >> n) | (v << (32 - n))) & U32


def byte_hash(data: bytes) -> int:
    """自定义滚动哈希（易盾构造，非 FNV/Pearson）。"""
    h = 0
    for b in data:
        h = (b | ((h << 8) & U32)) ^ ((h >> 24) & 0xFF)
        h &= U32
    return h


def feistel_transform(s0: int, s1: int, s2: int, s3: int):
    t = s2 ^ s0
    mix = (_rot_right(t, 24) ^ _rot_right(t, 8) ^ t) & U32
    new_s1 = mix ^ s1
    new_s3 = mix ^ s3
    t2 = new_s3 ^ new_s1
    mix2 = (_rot_right(t2, 24) ^ _rot_right(t2, 8) ^ t2) & U32
    new_s0 = mix2 ^ s0
    new_s2 = mix2 ^ s2
    return new_s0, new_s1, new_s2, new_s3


def final_mix(s0: int, s1: int, s2: int, s3: int) -> bytes:
    a = ((~(s2 | s3)) & U32) ^ s1
    b = (s2 ^ s3) ^ a
    c = ((a & s2) ^ s0) & U32
    b = (b ^ c) & U32
    a = ((~(b | c)) & U32) ^ a
    d = ((a & b) ^ s3) & U32

    out = bytearray(16)
    out[0:4] = d.to_bytes(4, "little")
    out[4:8] = a.to_bytes(4, "little")
    out[8:12] = b.to_bytes(4, "little")
    out[12:16] = c.to_bytes(4, "little")
    return bytes(out)


def response_kdf(kd1: str, kd2: str, kd3: str, kd4: str) -> bytes:
    h1 = byte_hash(kd1.encode("ascii"))
    h2 = byte_hash(kd2.encode("ascii"))
    h3 = byte_hash(kd3.encode("ascii"))
    h4 = byte_hash(kd4.encode("ascii"))
    s0, s1, s2, s3 = feistel_transform(h1, h2, h3, h4)
    return final_mix(s0, s1, s2, s3)


def _selftest() -> None:
    # 黄金向量校验：与 Rust 实现逐位一致才允许上线
    got = response_kdf("0123456789", "0123456789", "0123456789", "0123456789")
    want = bytes([0xC2, 0xC3, 0xFB, 0xFB, 0xFF, 0xFF, 0xFF, 0xFF,
                  0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00])
    assert got == want, "KDF 输出与 Rust 黄金向量不一致：%s" % got.hex()
    assert byte_hash(b"a") == 0x61
    assert byte_hash(b"ab") == 0x6162
    assert byte_hash(b"abc") == 0x616263


if __name__ == "__main__":
    _selftest()
    print("kdf self-test OK")
