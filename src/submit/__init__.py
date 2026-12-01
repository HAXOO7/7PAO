#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""codex007 · 校园跑「刷入」模块（运动世界校园 / 非官方协议）。

本包把 pace-forge（Rust）里已实机验证的 NetSecKit 4.2.4 协议移植到 Python：
加解密信封、签名、极验 v4 本地求解、轨迹自检与提交。

⚠️ 风险与免责：这是对第三方应用私有协议的逆向实现，请求会真实落到你的账号。
   仅供学习研究，务必只用自己的账号、自行判断所在学校/平台的合规性，
   后果自负。提交入口默认关闭（见 SubmitFlow.allow_submit），需显式开启。
"""

from .const import HOSTS, SIGN_SALT, REQ_RSA_PKCS1_B64, RESP_VERIFY_SPKI_B64, PROTO_VERSION

from .client import Client, DeviceProfile, Credentials, ProtocolError
from .selfcheck import inspect, CheckInput, Report, Level
from .flow import SubmitFlow, SubmitResult
from .login import login as platform_login
from . import obs, geetest, sign, kdf, envelope, gates, submit_body, textlog
from . import reference
from .gates import GateReport, run_all_gates
from .device_profiles import build_shell, PRESETS, get_preset, list_presets
from .submit_body import build_body, SubmitBodyParams, official_kcal, avg_power, total_ascent
from .reference import (ReferenceRecord, ReferenceAnchor, auto_reference,
                       manual_reference, fetch_record_list, build_anchor)
from .records import RecordRow, fetch_records, fetch_detail
from . import records, observe
from .observe import fetch_semester, fetch_rank

__all__ = [
    "HOSTS", "SIGN_SALT", "REQ_RSA_PKCS1_B64",
    "RESP_VERIFY_SPKI_B64", "PROTO_VERSION",
    "Client", "DeviceProfile", "Credentials", "ProtocolError",
    "inspect", "CheckInput", "Report", "Level",
    "SubmitFlow", "SubmitResult", "platform_login",
    "obs", "geetest", "sign", "kdf", "envelope", "textlog",
    "gates", "submit_body", "GateReport", "run_all_gates",
    "build_body", "SubmitBodyParams", "official_kcal", "avg_power", "total_ascent",
    "reference", "ReferenceRecord", "ReferenceAnchor",
    "auto_reference", "manual_reference", "fetch_record_list", "build_anchor",
    "RecordRow", "fetch_records", "fetch_detail",
    "records", "observe", "fetch_semester", "fetch_rank",
    "build_shell", "PRESETS", "get_preset", "list_presets",
]
