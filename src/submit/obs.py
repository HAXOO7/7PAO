#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OBS 对象存储上传（移植自 pace-forge src/api/obs.rs）。

跑步轨迹明细不是塞在提交报文里，而是先传到对象存储，提交时只给 objectKey。
坑：换签名的 method 是 "Put"（首字母大写）；objectKey 的小时段是本地时区
（中国校区 UTC+8），用 UTC 拼 key 会整整早 8 小时，服务端按本地时区取对象取空。
"""

import json
import time

import requests

from .client import Client, expect_ok
from . import const as c

OBS_SIGN_PATH = "/api/obs/temporary/url"
BUCKET = "iydsj-hbase-hot"


def sign_url(client: Client, method: str, key: str) -> str:
    body = {"bucketName": BUCKET, "objectKey": key,
            "method": method, "contentType": "application/json"}
    raw = client.request("POST", c.HOSTS["run"] + OBS_SIGN_PATH, body)
    v = expect_ok(raw)
    data = v.get("data", v)
    if isinstance(data, str):
        data = json.loads(data)
    signed = data.get("signedUrl") if isinstance(data, dict) else v.get("signedUrl")
    if not signed:
        raise RuntimeError("OBS 签名响应缺 signedUrl")
    return signed


def put_object(signed_url: str, payload: bytes, timeout: int = 30) -> None:
    """PUT 上传，握手抖动重试；明确状态码（签名过期/桶权限）不重试。"""
    last = None
    for attempt in range(4):
        if attempt:
            time.sleep(0.3 * attempt)
        try:
            r = requests.put(signed_url, data=payload,
                             headers={"Content-Type": "application/json"}, timeout=timeout)
            r.raise_for_status()
            return
        except requests.HTTPError as e:
            raise RuntimeError("OBS PUT 失败: %s" % e)
        except requests.RequestException as e:
            last = e
    raise RuntimeError("OBS 请求没有发出: %s" % last)


def fetch_object(client: Client, key: str):
    signed = sign_url(client, "Get", key)
    r = requests.get(signed, timeout=30)
    r.raise_for_status()
    return json.loads(r.text)


def upload_keys(client: Client, keys, payload: bytes):
    """上传到多个 objectKey，返回 (成功数, 错误列表)。两个时区各传一份最稳。"""
    ok = 0
    errs = []
    for key in keys:
        try:
            url = sign_url(client, "Put", key)
            put_object(url, payload)
            v = fetch_object(client, key)
            if isinstance(v, (dict, list)):
                ok += 1
            else:
                errs.append("%s: 回读内容不是 JSON 对象" % key)
        except Exception as e:  # noqa: BLE001 - 每个 key 独立失败
            errs.append("%s: %s" % (key, e))
    return ok, errs


def _civil_from_days(days: int, hour: int):
    z = days + 719468
    era = z // 146097 if z >= 0 else (z - 1) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 365240) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + 3 if mp < 10 else mp - 9
    if m <= 2:
        y += 1
    return y, m, d, hour


def _key_at_offset(now_ms: int, uuid_s: str, offset_sec: int) -> str:
    secs = now_ms // 1000 + offset_sec
    days = secs // 86400
    hour = (secs % 86400) // 3600
    y, m, d, h = _civil_from_days(days, hour)
    return "run_data/%04d%02d%02d%02d/%s.json" % (y, m, d, h, uuid_s)


def detail_key(now_ms: int, uuid_s: str, tz_offset_sec: int = 8 * 3600) -> str:
    """详情页 objectKey（本地时区）。"""
    return _key_at_offset(now_ms, uuid_s, tz_offset_sec)


def detail_key_utc(now_ms: int, uuid_s: str) -> str:
    """UTC 版 objectKey（服务端按 UTC 取时命中）。"""
    return _key_at_offset(now_ms, uuid_s, 0)


def fallback_key(uid: str, sport_type: int, start_sec: int, uuid_s: str) -> str:
    return "runData/%s/%d/%d_%s.txt" % (uid, sport_type, start_sec, uuid_s)
