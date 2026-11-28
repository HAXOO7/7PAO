#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登录：极验 v4 本地求解 → 密码校验 → 拿 uid/token。移植自 pace-forge src/api/login.rs。

流程（运动世界校园）：
  1. 取极验 challenge（checkGeeUse）
  2. 本地解 GT4 滑块（geetest.solve_gt4）
  3. 提交登录（geetest 凭证 + 密码），服务端回 uid/token

单设备锁：服务端按 device_id 认设备。同一账号必须永远用同一 device_id，
否则会撞 10121（「已在其他设备登录」）并锁号一小时。DeviceProfile 已按
账号 scope 持久化 device_id，天然满足。
"""

import json

from .client import Client, expect_ok, ProtocolError
from .geetest import solve_gt4
from .textlog import redact_json, truncate
from . import const as c


def get_gee_challenge(client: Client, phone: str) -> str:
    """取极验 challenge（captcha_id）。"""
    body = {"mobile": phone, "geetest": 1}
    raw = client.request("POST", c.HOSTS["run"] + "/api/v78/user/login/checkGeeUse", body)
    v = expect_ok(raw)
    return v.get("data", {}).get("captchaId") or ""


def login(client: Client, phone: str, password: str, log=print) -> dict:
    """完整登录，成功返回 {uid, token, unid}。

    client 需已 with_credentials(仅 uid) 或直接匿名；登录成功后调用方
    应把返回的 token 写回 client.with_credentials(uid, token)。
    """
    log("[login] 取极验 challenge（%s）..." % phone[:3] + "****" + phone[-4:])
    captcha_id = get_gee_challenge(client, phone)
    if not captcha_id:
        # 部分账号未开极验，直接密码登录
        return _password_login(client, phone, password, geetest=None)
    log("[login] 本地解极验滑块...")
    gee = solve_gt4(captcha_id, log=log)
    log("[login] 极验通过，提交密码校验...")
    return _password_login(client, phone, password, geetest=gee)


def _password_login(client: Client, phone: str, password: str, geetest) -> dict:
    body = {"mobile": phone, "password": password, "geetest": geetest or {}}
    raw = client.request("POST", c.HOSTS["run"] + "/api/v78/user/login", body)
    v = expect_ok(raw)
    data = v.get("data") or {}
    uid = data.get("uid")
    token = data.get("token")
    if not uid or not token:
        # 脱敏后回显，避免把 token 打到日志
        raise ProtocolError("登录成功但缺 uid/token: %s"
                            % truncate(json.dumps(redact_json(v), ensure_ascii=False), 200))
    client.with_credentials(uid=uid, token=token, unid=data.get("unid"))
    return {"uid": uid, "token": token, "unid": data.get("unid")}
