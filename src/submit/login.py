#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登录：极验 v4 本地求解 → 密码校验 → 拿 uid/token。
对齐 Neko HAXOO7/runOO7 api/login.rs 现行链（旧 v78 路径已 404 下线）。

流程（运动世界校园）：
  1. POST /api/v65/security/checkGeeUse（免验证码探测：data=true 可跳过 GT4）
  2. 本地解 GT4（geetest.solve_gt4）→ 四凭证
     POST /api/v70270/security/geevalidate（信封 body，校验极验）
  3. POST /api/v70100/login（Authorization: Basic + 信封 body，密码校验）→ uid/token/unid

单设备锁：服务端按 device_id 认设备。同一账号必须永远用同一 device_id，
否则会撞 10121（「已在其他设备登录」）并锁号一小时。DeviceProfile 已按
账号 scope 持久化 device_id，天然满足。
"""

import base64
import json
import time as _time
import uuid as _uuid

from .client import Client, expect_ok, ProtocolError
from .geetest import solve_gt4
from .textlog import redact_json, truncate
from . import const as c


def _gee_check(client: Client, username: str, log) -> bool:
    """checkGeeUse 免验证码探测：data=true 时本次登录可跳过 GT4。
    未登录态调用；请求异常一律按 False 走原流程（不阻塞登录）。"""
    body = {
        "username": username,
        "uuid": str(_uuid.uuid4()),
        "unid": 0,
        "type": 2,
    }
    try:
        raw = client.request("POST", c.HOSTS["run"] + c.LOGIN_GEECHECK_PATH, body)
        v = expect_ok(raw)
        skip = v.get("data") is True
        log("[login] checkGeeUse data=%s（%s）" % (skip, "跳过 GT4" if skip else "走 GT4 流程"))
        return skip
    except Exception as e:  # noqa: BLE001
        log("[login] checkGeeUse 失败（%s），按需验证码处理" % e)
        return False


def _gee_validate(client: Client, username: str, gee: dict, run_uuid: str, log) -> None:
    """POST geevalidate 校验极验四凭证。业务非 10000 → 抛 ProtocolError（10003 触发重试）。"""
    body = {
        "lotNumber": gee.get("lotNumber", ""),
        "captchaOutput": gee.get("captchaOutput", ""),
        "passToken": gee.get("passToken", ""),
        "genTime": gee.get("genTime", ""),
        "isOffline": False,
        "osType": 1,
        "businessType": 0,
        "uuid": run_uuid,
        "username": username,
    }
    raw = client.request("POST", c.HOSTS["run"] + c.LOGIN_GEEVALIDATE_PATH, body)
    v = expect_ok(raw)
    code = v.get("error")
    if code != c.CODE_OK:
        # 10003 = 校验未通过（重破滑块）；其余按未通过处理
        raise ProtocolError("geevalidate 未通过 error=%s message=%s"
                            % (code, v.get("message") or ""))
    log("[login] 极验校验通过")


def _password_login(client: Client, username: str, password: str, run_uuid: str, log) -> dict:
    """POST /login（Authorization: Basic + 信封 body），返回 {uid, token, unid}。"""
    device = client.device
    body = {
        "device_model": device.device_name,
        "os_version": device.os_version,
        "mac_address": "",
        "imei": "",
        "loginType": 0,
        "username": username,
        "password": password,
        "uuid": run_uuid,
        "osType": "0",
    }
    b64 = base64.b64encode(("%s:%s" % (username, password)).encode("utf-8")).decode("ascii")
    extra = {"Authorization": "Basic " + b64}
    log("[login] 提交密码校验（/login）...")
    raw = client.request("POST", c.HOSTS["run"] + c.LOGIN_PATH, body, extra_headers=extra)
    v = expect_ok(raw)
    data = v.get("data") or {}
    uid = data.get("uid")
    token = data.get("token")
    if not uid or not token:
        raise ProtocolError("登录成功但缺 uid/token: %s"
                            % truncate(json.dumps(redact_json(v), ensure_ascii=False), 200))
    client.with_credentials(uid=uid, token=token, unid=data.get("unid"))
    # 持久化 token，供下次登录前自动登出旧会话（解 10121）
    client.save_persisted_token(token)
    return {"uid": uid, "token": token, "unid": data.get("unid")}


def login(client: Client, phone: str, password: str, log=print) -> dict:
    """完整登录（Neko 现行 3 步链），成功返回 {uid, token, unid}。

    调用方需先 client.with_credentials(uid=phone)（占位 uid，让设备头成立）；
    本函数成功后会把真实 uid/token/unid 写回 client。
    """
    username = phone
    run_uuid = str(_uuid.uuid4())
    # 解 10121 死锁：先登出该 scope 旧会话（若持久化有 token），再走登录
    client.logout_old_session(log)
    log("[login] 检查免验证码（%s）..." % (username[:3] + "****" + username[-4:]))
    skip = _gee_check(client, username, log)
    if not skip:
        log("[login] 本地解极验滑块（GT4）...")
        validated = False
        for attempt in range(1, 4):
            try:
                gee = solve_gt4(c.CAPTCHA_ID_BIZ0, log=log)
                _gee_validate(client, username, gee, run_uuid, log)
                validated = True
                break
            except ProtocolError as e:
                if "10003" in str(e) and attempt < 3:
                    log("[login] 极验校验失败（%d/3），2s 后重试..." % attempt)
                    _time.sleep(2)
                    continue
                raise
        if not validated:
            raise ProtocolError("极验连续校验失败（10003），请稍后重试")
        _time.sleep(2)
    return _password_login(client, username, password, run_uuid, log)
