#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web 观察层（只读）：记录 / 详情 / 学期 / 排行 / 违规自查 / 日志尾读。

复用 src.submit 的只读 fetch_*（records/observe/gates）。浏览器不能直连
协议，登录凭据由前端提交到 /api/observe/login（仅存进程内存 + localStorage，
不落盘），之后各端点复用该会话。全部接口不可用时安全降级为空/None，
不阻塞、不崩。敏感值回显前过 textlog.redact_json。
"""

import json
import os
import re
from typing import Dict, List, Optional

from flask import jsonify

from src.paths import get_writable_base
from src.submit import (
    Client, DeviceProfile, platform_login,
    records as rec_mod, observe as obs_mod, gates, textlog,
)
from src.submit.client import ProtocolError

# 进程内登录会话：login -> (Client, {"uid","token","unid"})
_SESSIONS: Dict[str, tuple] = {}
_MAX_SESSIONS = 8

# 日志尾读上限（行）
_LOG_MAX_LINES = 2000
# 日志行着色前缀
_LOG_MARK_RE = re.compile(r"^([√×⚠])\s*(.*)$")
# 去掉 logging 时间戳/级别前缀，把 √/×/⚠ 标记还原到行首再判定着色
_LOG_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \[\w+\] [^:]+:\s*")


def _strip_log_prefix(text: str) -> str:
    """去掉「YYYY-MM-DD HH:MM:SS [LEVEL] name: 」前缀（无则原样返回）。"""
    return _LOG_PREFIX_RE.sub("", text or "", count=1)


def _login_reason(phone: str, password: str) -> str:
    """登录失败原因（B3：把真实 error code 透传给 GUI，不再是笼统兜底）。"""
    phone = (phone or "").strip()
    try:
        client = Client(DeviceProfile(scope=phone))
        client.with_credentials(uid=phone)
        sess = platform_login(client, phone, password, log=lambda *_: None)
        client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))
        return ""
    except ProtocolError as e:
        return _decode_protocol_reason(str(e))
    except Exception as e:  # noqa: BLE001
        return "接口不可用: %s" % type(e).__name__


def _decode_protocol_reason(msg: str) -> str:
    """把 ProtocolError 里的 error code 翻成可读原因（10121 多端锁 / 10175 账号密码错等）。"""
    import re as _re
    m = _re.search(r"error=(\d+)", msg or "")
    code = m.group(1) if m else ""
    known = {
        "10121": "多端登录锁定（账号已在其他设备登录，需等约 1 小时或原设备退出）",
        "10175": "账号或密码错误",
        "10003": "极验校验未通过",
    }
    if code in known:
        return "登录失败 code=%s：%s" % (code, known[code])
    # 尝试把 GBK 乱码消息解回中文
    g = _re.search(r"message=([^)]*)", msg or "")
    tail = ""
    if g:
        raw = g.group(1)
        try:
            tail = " " + raw.encode("latin-1", "ignore").decode("gbk", "replace")
        except Exception:  # noqa: BLE001
            tail = ""
    return ("登录失败 code=%s%s" % (code, tail)).strip() if code else ("登录失败（接口不可用/校验未通过）")


def _safe_client(phone: str, password: str):
    """登录并返回已带凭据的 Client；失败 → None。按手机号复用进程会话。"""
    phone = (phone or "").strip()
    if not phone or not password:
        return None
    hit = _SESSIONS.get(phone)
    if hit is not None:
        client, _ = hit
        return client
    try:
        client = Client(DeviceProfile(scope=phone))
        client.with_credentials(uid=phone)
        sess = platform_login(client, phone, password, log=lambda *_: None)
        client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))
    except Exception:  # noqa: BLE001 - 登录失败安全降级
        return None
    # 控制会话数量，避免内存膨胀
    if len(_SESSIONS) >= _MAX_SESSIONS and _SESSIONS:
        _SESSIONS.pop(next(iter(_SESSIONS)))
    _SESSIONS[phone] = (client, sess)
    return client


def login(phone: str, password: str) -> Optional[dict]:
    client = _safe_client(phone, password)
    if client is None:
        return None
    info = _SESSIONS[(phone or "").strip()][1]
    return {"uid": info["uid"], "unid": info.get("unid"), "token": textlog.mask(info.get("token") or "")}


def login_detail(phone: str, password: str) -> dict:
    """B3：登录并返回 {ok, error?}。失败时 error 带真实原因（10121/10175/… 而非笼统兜底）。
    成功时复用 login() 的会话。"""
    info = login(phone, password)
    if info is not None:
        return {"ok": True, **info}
    reason = _login_reason(phone, password)
    return {"ok": False, "error": reason}


def logout(phone: str) -> bool:
    """彻底登出：先带 token 调服务端 /user/logout 清掉该设备在线会话，再删本地。

    3.2.12 之前只删本地 _SESSIONS，服务端那台 device 仍判"在线"→ 记录挂着、
    下次登录撞 10121。现对齐 Neko logout（先服务端后本地）。
    返回：服务端 /user/logout 是否成功（无本地会话时 False，仅清本地）。
    """
    key = (phone or "").strip()
    hit = _SESSIONS.get(key)
    server_ok = False
    if hit is not None:
        client, _info = hit
        try:
            from src.submit import const as _c
            # client 已带该会话的 uid/token/unid（登录成功时 with_credentials 写过）
            client.request("POST", _c.HOSTS["run"] + _c.LOGIN_LOGOUT_PATH, {})
            server_ok = True
        except Exception:  # noqa: BLE001 - 服务端登出失败仍要清本地（不崩 GUI）
            server_ok = False
    # 清掉该 scope 持久化的 token 文件，避免下次登录前自动登出带出已失效旧 token
    try:
        if hit is not None:
            hit[0].clear_persisted_token()
    except Exception:  # noqa: BLE001
        pass
    _SESSIONS.pop(key, None)
    return server_ok


def get_records(phone: str, password: str) -> List[dict]:
    client = _safe_client(phone, password)
    if client is None:
        return []
    rows = rec_mod.fetch_records(client, log=lambda *_: None)
    return [
        {
            "rrid": r.rrid, "totalDis": r.total_dis, "totalTime": r.total_time,
            "startTime": r.start_time, "complete": r.complete,
            "avgStepFreq": r.avg_step_freq, "calorie": r.calorie,
            "avgPower": r.avg_power, "totalSteps": r.total_steps,
            "uuid": r.uuid, "statusInfo": r.status_info,
        }
        for r in rows
    ]


def get_detail(phone: str, password: str, rrid: int) -> dict:
    client = _safe_client(phone, password)
    if client is None:
        return {}
    d = rec_mod.fetch_detail(client, int(rrid), log=lambda *_: None)
    return textlog.redact_json(d) if d else {}


def get_semester(phone: str, password: str) -> Optional[dict]:
    client = _safe_client(phone, password)
    if client is None:
        return None
    s = obs_mod.fetch_semester(client, log=lambda *_: None)
    return textlog.redact_json(s) if s else None


def get_rank(phone: str, password: str, kind: str = "main", rtype: int = 1,
             sort: int = 1, gender: int = 1, date: str = "") -> List[dict]:
    client = _safe_client(phone, password)
    if client is None:
        return []
    rows = obs_mod.fetch_rank(client, kind=kind, rtype=rtype, sort=sort,
                              gender=gender, date=date, log=lambda *_: None)
    return rows or []


def get_cheat(phone: str, password: str) -> dict:
    """违规自查。返回 {"available":bool, "clean":bool|None, "reason":str}。"""
    client = _safe_client(phone, password)
    if client is None:
        return {"available": False, "clean": None, "reason": ""}
    clean, reason = gates.check_cheatlist(client, client.creds.unid or 0, log=lambda *_: None)
    return {"available": clean is not None, "clean": clean, "reason": reason or ""}


def _log_path() -> str:
    return os.path.join(get_writable_base(), "desktop.log")


def get_log_tail(max_lines: int = _LOG_MAX_LINES) -> dict:
    """读 desktop.log 尾部（脱敏 + √/×/⚠ 着色）。文件不存在 → available=False。"""
    path = _log_path()
    if not os.path.isfile(path):
        return {"available": False, "path": path, "lines": []}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return {"available": False, "path": path, "lines": []}
    tail = lines[-max_lines:]
    out: List[dict] = []
    for raw in tail:
        text = raw.rstrip("\n")
        kind = "plain"
        # 去掉 logging 前缀「2026-.. [LEVEL] name: 」，让 √/×/⚠ 标记回到行首再判定
        body = _strip_log_prefix(text)
        m = _LOG_MARK_RE.match(body)
        if m:
            kind = {"√": "ok", "×": "err", "⚠": "warn"}[m.group(1)]
            body = m.group(2)
        elif "失败" in body or "错误" in body:
            kind = "err"
        elif "成功" in body:
            kind = "ok"
        out.append({"text": body, "kind": kind})
    return {"available": True, "path": path, "lines": out}
