#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读观察接口：学期完成度 / 排行榜（移植自 Neko HAXOO7/runOO7 · api/{semester,rank}.rs）。

全部走「读」接口（无写请求），供 CLI / Web 展示。接口不可用安全返回 None/[]。
违规名单（cheatlist）已在 gates.py；这里补齐学期 + 排行榜两块信息面。
"""

import json
from typing import List, Optional

from .client import Client, expect_ok, ProtocolError
from . import const as c

SEMESTER_SUMMARY_PATH = "/api/v55/runnings/recordssummary/semester"   # @ run
SEMESTER_PERSONAL_PATH = "/api/v41/running/getPersonalSemesterInfo"   # @ run
RANK_MAIN_PATH = "/api/v41/rank"                                     # @ discovery
RANK_HISTORY_PATH = "/api/v41/historyRank"                            # @ discovery
RANK_INDOOR_PATH = "/api/v43/runnings/indoor/studentRank"            # @ discovery


def _get_data_field(biz: dict):
    data = biz.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = None
    return data


def fetch_semester(client: Client, log=print) -> Optional[dict]:
    """学期完成度（汇总 + 个人）。不可用 → None。"""
    try:
        raw = client.request("POST", c.HOSTS["run"] + SEMESTER_SUMMARY_PATH, {})
        biz = expect_ok(raw)
        data = _get_data_field(biz) or {}
        out = {
            "sname": str(data.get("sname", "") or ""),
            "semesterDis": float(data.get("semesterDis", 0.0) or 0.0),
            "semesterValidDis": float(data.get("semesterValidDis", 0.0) or 0.0),
            "semesterCount": int(data.get("semesterCount", 0) or 0),
            "semesterValidCount": int(data.get("semesterValidCount", 0) or 0),
        }
        # 个人完成度（结构未定型，全量落地供核对）
        try:
            raw2 = client.request("POST", c.HOSTS["run"] + SEMESTER_PERSONAL_PATH,
                                  {"runMode": 1})
            biz2 = expect_ok(raw2)
            personal = _get_data_field(biz2) or {}
            out["personal"] = personal
            if out["semesterCount"] == 0:
                out["semesterCount"] = int(personal.get("semesterGoalCount", 0) or 0)
            if out["semesterValidCount"] == 0:
                out["semesterValidCount"] = int(personal.get("semesterValid", 0) or 0)
            if not out["sname"]:
                out["sname"] = str(personal.get("sname", "") or "")
        except (ProtocolError, Exception) as e:  # noqa: BLE001
            log("[semester] 个人完成度不可用: %s" % e)
        return out
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[semester] 学期汇总不可用: %s" % e)
        return None


def fetch_rank(client: Client, kind: str = "main", rtype: int = 1, sort: int = 1,
               gender: int = 1, date: str = "", log=print) -> List[dict]:
    """排行榜（main/history/indoor）。不可用 → []。

    kind: "main"(rtype=1个人 2班级 3院系; sort=1日 2月) / "history"(sort=1日 2月)
          / "indoor"(range=1日 2周 3月)。
    """
    try:
        unid = int(client.creds.unid) if client.creds.unid else 0
        if kind == "history":
            path, host = RANK_HISTORY_PATH, "discovery"
            body = {"unid": unid, "sortType": sort, "gender": gender,
                    "pageNo": 1, "pageSize": 20}
        elif kind == "indoor":
            path, host = RANK_INDOOR_PATH, "discovery"
            body = {"pageNum": 1, "pageSize": 20, "gender": gender,
                    "dateRange": rtype}
        else:  # main
            path, host = RANK_MAIN_PATH, "discovery"
            # 对齐 Neko：main 榜 date 为空时默认当天（YYYY-MM-DD），
            # 空串会导致服务端路由 404
            if not date:
                import datetime as _dt
                date = _dt.date.today().strftime("%Y-%m-%d")
            body = {"unid": unid, "type": rtype, "sortType": sort,
                    "date": date, "gender": gender}
        raw = client.request("POST", c.HOSTS[host] + path, body)
        biz = expect_ok(raw)
        data = _get_data_field(biz)
        if isinstance(data, list):
            arr = data
        else:
            arr = (data or {}).get("list") or (data or {}).get("records") \
                or (data or {}).get("rankList") or []
        rows = []
        for i, r in enumerate(arr if isinstance(arr, list) else []):
            if not isinstance(r, dict):
                continue
            rows.append({
                "sort": int(r.get("sort") or r.get("rank") or (i + 1)),
                "name": str(r.get("name") or r.get("userName") or r.get("nickname") or ""),
                "length": float(r.get("length") or r.get("totalDis") or r.get("dis") or 0.0),
            })
        return rows
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[rank] 排行榜不可用: %s" % e)
        return []
