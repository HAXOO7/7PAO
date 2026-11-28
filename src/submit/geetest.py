#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极验 v4 滑块本地求解（移植自 pace-forge src/api/gt4.rs + gt4image.rs）。

流程：
  GET /load → bg/slice/lot_number/payload/process_token/pow_detail
    → 下两图 → 缺口识别（Canny + 归一化互相关）→ PoW(sha256 前导 "00")
    → get_w(AES-CBC 明文 + RSA 加密 str16 拼接)
  GET /verify → 四凭证 {lotNumber, captchaOutput, passToken, genTime}

注意：这条链路直连 gcaptcha4.geetest.com，不经运动世界的加密信封。
缺口识别用 OpenCV（cv2）做 NCC，比 Rust 侧手写 Canny+NCC 更稳；
识别结果 distance 若 <20 视为异常（贴边/匹配失败），当场换图重试。
"""

import base64
import hashlib
import io
import json
import time
import urllib.parse

import requests

from cryptography.hazmat.primitives.asymmetric import padding, rsa, utils
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .const import KEY_ALPHABET

GEE_HOST = "https://gcaptcha4.geetest.com"
STATIC_HOST = "https://static.geetest.com/"
UA_WEB = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.6")

# 极验公开的 jsbn 28bit limb 数组 → RSA 公钥（e=65537）。厂商发布值，跳过校验。
_GEE_RSA_LIMBS = [
    134982529, 254232810, 164556709, 234907349, 134685994, 35463984,
    258277946, 12518857, 44638621, 93783641, 212253739, 62792472,
    186688352, 109500232, 182488077, 261196188, 26354094, 103248217,
    106891695, 165771045, 41530993, 263704736, 111785174, 12753611,
    232116673, 155524985, 218291229, 122452343, 248250238, 118739550,
    251169095, 129059733, 149835464, 5498868, 71719731, 154456417, 49635,
]


def _gee_rsa_public() -> rsa.RSAPublicKey:
    """把 28bit limb 数组还原成 modulus，构造公钥（跳过校验）。"""
    dv = 1 << 28
    n = 0
    for limb in reversed(_GEE_RSA_LIMBS):
        n = n * dv + limb
    numbers = rsa.RSAPublicNumbers(65537, n)
    # 厂商发布的 modulus，值域校验会因非标准结构而报错，直接跳过
    return numbers.public_key()


def _bytes_to_hex(data: bytes) -> str:
    return data.hex()


def _get_distance_original(bg_png: bytes, slice_png: bytes) -> int:
    """缺口识别：对 bg 与 slice 做 Canny 边缘 + 归一化互相关，返回切片应移动的像素距离。

    移植自 pace-forge gt4image.rs 的 get_distance_original；这里用 OpenCV 的
    matchTemplate(NCC) 实现，对极验切图的灰度边缘做横向滑动匹配，取峰值列。
    """
    import cv2
    import numpy as np

    def _load(buf: bytes) -> "np.ndarray":
        arr = np.frombuffer(buf, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise ValueError("无法解码极验图片")
        return img

    bg = _load(bg_png)
    sl = _load(slice_png)
    # 极验 bg/slice 都是灰度或可转灰度；统一单通道
    if bg.ndim == 3:
        bg = cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)
    if sl.ndim == 3:
        sl = cv2.cvtColor(sl, cv2.COLOR_BGR2GRAY)

    # 边缘化降噪，再横向 NCC
    bg_e = cv2.Canny(bg, 50, 150)
    sl_e = cv2.Canny(sl, 50, 150)

    h, w = sl_e.shape
    if w >= bg.shape[1]:
        # 模板比图宽：整图滑不动，退化为按宽比折算
        return 0
    res = cv2.matchTemplate(bg_e, sl_e, cv2.TM_CCOEFF_NORMED)
    _, _, _, max_loc = cv2.minMaxLoc(res)
    return int(max_loc[0])


def _four_random_hex(rng) -> str:
    import random as _r
    v = int(65536.0 * (1.0 + _r.random()))
    s = format(v, "x")
    return s[1:5]


def _get_str_16() -> str:
    return "".join(_four_random_hex(None) for _ in range(4))


def _get_pow_nonce(pow_msg_base: str, max_attempts: int = 200_000) -> str:
    import random
    hexd = "0123456789abcdef"
    for _ in range(max_attempts):
        nonce = "".join(random.choice(hexd) for _ in range(16))
        h = hashlib.sha256((pow_msg_base + nonce).encode("ascii")).hexdigest()
        if h.startswith("00"):
            return nonce
    raise ValueError("PoW 超过 %d 次仍未找到 nonce" % max_attempts)


def _get_pow_msg(pow_detail: dict, captcha_id: str, lot_number: str) -> str:
    base = "|".join([
        str(pow_detail.get("version", "")),
        str(pow_detail.get("bits")),
        str(pow_detail.get("hashfunc", "")),
        str(pow_detail.get("datetime", "")),
        captcha_id, lot_number, "", "",
    ])
    nonce = _get_pow_nonce(base)
    return base + nonce


def _get_pow_sign(pow_msg: str) -> str:
    return hashlib.sha256(pow_msg.encode("ascii")).hexdigest()


def _aes_o(plaintext: str, str16: str) -> str:
    """AES-128-CBC(key=str16, IV=ASCII '0'*16, PKCS7) → hex。"""
    c = Cipher(algorithms.AES(str16.encode("ascii")),
               modes.CBC(b"0" * 16))
    e = c.encryptor()
    pad = 16 - (len(plaintext) % 16)
    data = plaintext.encode("utf-8") + bytes([pad] * pad)
    return _bytes_to_hex(e.update(data) + e.finalize())


def _rsa_encrypt_gg(plaintext: str) -> str:
    pub = _gee_rsa_public()
    ct = pub.encrypt(plaintext.encode("utf-8"), padding.PKCS1v15())
    return _bytes_to_hex(ct)


def _get_w(set_left: int, lot_number: str, pow_msg: str, pow_sign: str,
           str16: str) -> str:
    if len(lot_number) < 30:
        raise ValueError("lot_number 长度 %d 不足 30，无法切片" % len(lot_number))
    lf = lambda a, b: lot_number[a:b]
    userresponse = set_left / 1.0059466666666665 + 2.0
    plaintext = json.dumps({
        "setLeft": set_left,
        "passtime": 1887,
        "userresponse": userresponse,
        "device_id": "",
        "lot_number": lot_number,
        "pow_msg": pow_msg,
        "pow_sign": pow_sign,
        "geetest": "captcha",
        "lang": "zh",
        "ep": "123",
        "biht": "1426265548",
        "gee_guard": {"roe": {"aup": "3", "sep": "3", "egp": "3",
                              "auh": "3", "rew": "3", "snh": "3",
                              "res": "3", "cdc": "3"}},
        "YciC": "P3Vn",
        lf(26, 30) + lf(7, 11): lf(6, 14),
        "em": {"ph": 0, "cp": 0, "ek": "11", "wd": 1, "nt": 0, "si": 0, "sc": 0},
    }, separators=(",", ":"))
    return _aes_o(plaintext, str16) + _rsa_encrypt_gg(str16)


def _jsonp_value(text: str) -> dict:
    start = text.find("(")
    end = text.rfind(")")
    if end <= start:
        raise ValueError("JSONP 格式错误")
    return json.loads(text[start + 1:end])


def _uuid4() -> str:
    import uuid
    return str(uuid.uuid4())


def _download(agent, url: str) -> bytes:
    r = agent.get(url, timeout=20)
    r.raise_for_status()
    return r.content


def _urlencode(s: str) -> str:
    return urllib.parse.quote(s, safe="~")


def solve_gt4(captcha_id: str, log=print) -> dict:
    """完整 GT4 求解（带重试）。返回 {lotNumber, captchaOutput, passToken, genTime}。"""
    agent = requests.Session()
    agent.headers["User-Agent"] = UA_WEB
    last_err = "未知"
    for attempt in range(1, 6):
        try:
            return _solve_once(agent, captcha_id, log)
        except Exception as e:  # noqa: BLEPT001 - 网络/识别失败都换图重试
            log("[gt4] 第 %d 次失败: %s" % (attempt, e))
            last_err = str(e)
            time.sleep(2)
    raise ValueError("GT4 连续 5 次失败: %s" % last_err)


def _solve_once(agent, captcha_id: str, log) -> dict:
    cb = "geetest_%d" % (int(time.time() * 1000))
    challenge = _uuid4().replace("-", "")
    load_url = (
        f"{GEE_HOST}/load?callback={cb}&captcha_id={captcha_id}"
        f"&challenge={challenge}&client_type=web&risk_type=slide&lang=zh"
    )
    resp = agent.get(load_url, timeout=20)
    data = _jsonp_value(resp.text)["data"]
    bg = data["bg"]
    slice_img = data["slice"]
    lot_number = data["lot_number"]
    payload = data["payload"]
    process_token = data["process_token"]
    pow_detail = data["pow_detail"]

    bg_png = _download(agent, f"{STATIC_HOST}{bg}")
    slice_png = _download(agent, f"{STATIC_HOST}{slice_img}")
    dist = _get_distance_original(bg_png, slice_png)
    log("[gt4] 缺口识别 distance=%d" % dist)
    if dist < 20:
        raise ValueError("缺口识别异常 distance=%d，换图重试" % dist)

    pow_msg = _get_pow_msg(pow_detail, captcha_id, lot_number)
    pow_sign = _get_pow_sign(pow_msg)
    str16 = _get_str_16()
    w = _get_w(dist, lot_number, pow_msg, pow_sign, str16)

    cb2 = "geetest_%d" % (int(time.time() * 1000))
    verify_url = (
        f"{GEE_HOST}/verify?callback={cb2}&captcha_id={captcha_id}"
        f"&client_type=web&lot_number={_urlencode(lot_number)}"
        f"&payload={_urlencode(payload)}&process_token={_urlencode(process_token)}"
        f"&payload_protocol=1&pt=1&w={_urlencode(w)}"
    )
    resp2 = agent.get(verify_url, timeout=20)
    root = _jsonp_value(resp2.text)
    if root.get("status") != "success":
        raise ValueError("GT4 /verify 请求失败: %s" % resp2.text[:200])
    d = root.get("data", {})
    result = d.get("result", "")
    if result != "success":
        raise ValueError("GT4 滑块未通过 result=%s fail_count=%s distance=%s"
                         % (result, d.get("fail_count"), d.get("distance")))
    seccode = d["seccode"]
    return {
        "lotNumber": seccode.get("lot_number"),
        "captchaOutput": seccode.get("captcha_output"),
        "passToken": seccode.get("pass_token"),
        "genTime": seccode.get("gen_time"),
    }
