#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑步记录查询（只读）。移植自 NekoSportsWorldTool 谱系 HAXOO7/runOO7 · src/api/records.rs。

  列表：POST /api/v70230/runnings/records
  详情：POST /api/v70260/runnings/get_one_record

详情面板要展示的全字段（对齐 Neko draw_detail_panel）：
  距离 / 有效里程 / 时长 / 卡路里 / 功率 / 步数 / 步频 / 爬升 / 配速区间 /
  地址 / 状态 / 开始时间 + reasonList 达标判定逐项 √/×。
全部只读，接口不可用安全返回空。
"""

import json
from dataclasses import dataclass, field
from typing import List, Optional

from .client import Client, expect_ok, ProtocolError
from . import const as c

RECORDS_PATH = "/api/v70230/runnings/records"
GET_ONE_PATH = "/api/v70260/runnings/get_one_record"


@dataclass
class RecordRow:
    """记录列表行（表格展示 + 供 --ref 挑 rrid）。"""
    rrid: int = 0
    total_dis: float = 0.0
    total_time: int = 0
    start_time: int = 0
    complete: bool = False
    avg_step_freq: int = 0
    calorie: int = 0
    avg_power: int = 0
    total_steps: int = 0
    uuid: str = ""
    status_info: str = ""


def fetch_records(client: Client, log=print) -> List[RecordRow]:
    """拉记录列表并归一化。接口不可用 → 空列表（不抛）。"""
    try:
        raw = client.request("POST", c.HOSTS["run"] + RECORDS_PATH, {})
        biz = expect_ok(raw)
        # 服务端 records 接口 data 直接是记录数组；兼容 dict 包裹(list/records)与字符串 JSON
        data = biz.get("data")
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except (ValueError, TypeError):
                data = None
        if isinstance(data, list):
            arr = data
        elif isinstance(data, dict):
            arr = data.get("list") or data.get("records") or []
        else:
            arr = []
        rows = []
        for r in arr:
            rows.append(RecordRow(
                rrid=int(r.get("rrid", 0) or 0),
                total_dis=float(r.get("totalDis", 0.0) or 0.0),
                total_time=int(r.get("totalTime", 0) or 0),
                start_time=int(r.get("startTime", 0) or 0),
                complete=bool(r.get("complete", False)),
                avg_step_freq=int(r.get("avgStepFreq", 0) or 0),
                calorie=int(r.get("calorie", 0) or 0),
                avg_power=int(r.get("avgPower", 0) or 0),
                total_steps=int(r.get("totalSteps", 0) or 0),
                uuid=str(r.get("uuid", "") or ""),
                status_info=str(r.get("statusInfo", "") or ""),
            ))
        rows.sort(key=lambda x: x.rrid, reverse=True)
        return rows
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[records] 记录列表不可用: %s" % e)
        return []


def fetch_detail(client: Client, rrid: int, log=print) -> dict:
    """拉单条详情（验证提交结果 / 展示全字段 + 达标判定）。

    返回内层 data 对象；接口不可用 → {}（不抛）。reasonList 解析进
    detail["reasonList"]（每项 {reason, complete}）。
    """
    try:
        body = {"rrid": rrid, "uuid": None, "calculateBadge": False}
        raw = client.request("POST", c.HOSTS["run"] + GET_ONE_PATH, body)
        biz = expect_ok(raw)
        inner = _get_data_field(biz)
        # data 可能再包一层 data（Neko 语义：Obs 一层包裹）
        if isinstance(inner, dict) and "data" in inner and not any(
                k in inner for k in ("totalDis", "totalTime", "reasonList")):
            inner = _get_data_field(inner)
        if not inner:
            return {}
        # 解析达标判定
        reasons = inner.get("reasonList")
        if isinstance(reasons, list):
            inner["reasonList"] = [
                {"reason": r.get("reason", ""), "complete": bool(r.get("complete", False))}
                for r in reasons if isinstance(r, dict)
            ]
        return inner
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[records] 详情不可用 (rrid=%s): %s" % (rrid, e))
        return {}


def _get_data_field(biz: dict) -> dict:
    """详情接口的 data 为单条记录对象（dict）；兼容字符串 JSON 包裹。"""
    data = biz.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = {}
    return data if isinstance(data, dict) else {}
