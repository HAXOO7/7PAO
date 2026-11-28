#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""47 字段提交报文组装（移植自 NekoSportsWorldTool 谱系 HAXOO7/runOO7 · src/api/submit.rs）。

纯本地组装，不发任何请求：输入「轨迹点 + 总量 + 策略 + 体重/打卡/五点」，
输出 Neko 实测对齐的完整 47 字段 body（含 signature/originalSign 之外的 45 个业务
字段 + signature/originalSign 两个签名位）。提交时由 flow.py 调用 sign.sport_signature
与 sign.original_sign 填充 signature/originalSign，再打信封发 /api/v70260/runnings/save/record。

字段逐条对齐 Neko submit.rs 的 body（sportType=1 自由跑 + 实时五点），数值口径
（speed 的 *1024 缩放、avgStepFreq 取整、totalAscent 正差分累计、calorie 官方 MET
分段、avgPower=1.1·w·v）一并保留。
"""

import math
from dataclasses import dataclass
from typing import List, Optional, Tuple


# 有效配速窗口（判定规则 2'21"–10'00"/km ≈ 1.667–7.092 m/s），硬边界留余量。
SPEED_FLOOR = 1.90
SPEED_CEIL = 6.30


def _round_to(x: float, n: int) -> float:
    return round(x + 1e-9, n)


def total_ascent(points: List[Tuple[float, float, int, Optional[float]]]) -> int:
    """bdA 正差分累计（米）。points 第 4 维为 bdA（可为 None）。"""
    ascent = 0.0
    prev = None
    for p in points:
        a = p[3] if len(p) > 3 else None
        if a is None:
            continue
        if prev is not None and a - prev > 0:
            ascent += a - prev
        prev = a
    return int(_round_to(ascent, 0))


def official_kcal(weight: float, total_time_sec: int, total_dis_m: float) -> int:
    """官方 MET(pace 分/km) 分段卡路里。对齐 Neko track/calorie.rs。"""
    km = total_dis_m / 1000.0
    if km <= 0.0:
        met = 12.0
    else:
        pace = (total_time_sec / 60.0) / km
        if pace < 10.0:
            met = 33.0 / pace + 4.1
        elif pace < 12.0:
            met = 102.0 / pace - 3.7
        else:
            met = 33.6 / pace + 1.0
    met = round(met * 10.0) / 10.0  # 官方按 0.1 粒度取整
    return int(round(weight * met * (total_time_sec / 3600.0)))


def avg_power(weight: float, total_dis_m: float, total_time_sec: int) -> int:
    """官方兜底功率（瓦）：1.1·体重·v(m/s)。"""
    if total_time_sec <= 0:
        return 0
    return int(round(1.1 * weight * (total_dis_m / total_time_sec)))


def build_ten_sec_windows(points, total_time_sec: int, start_ms: int,
                         speed_buckets=None, step_buckets=None,
                         rrid_seed: int = 60000) -> Tuple[List[dict], List[dict]]:
    """Android 10s 窗（speed + steps）。对齐 Neko android_tensec。

    优先用传入的 speed_buckets / step_buckets（每 10s 一个，含 distance/stepsNum）；
    缺省则按轨迹点时间轴从 0..totalTime 切 10s 窗。id 种子 60000（queueNum=w/10-1）。
    """
    speed_windows, step_windows = [], []
    if speed_buckets or step_buckets:
        for i, b in enumerate(speed_buckets or []):
            lo = i * 10
            hi = min(lo + 10, total_time_sec)
            speed_windows.append({
                "beginTime": start_ms + lo * 1000,
                "distance": _round_to(float(b.get("distance", 0.0)), 2),
                "endTime": start_ms + hi * 1000,
                "flag": start_ms,
                "id": rrid_seed + i,
                "queueNum": i,
                "state": 0,
            })
        for i, b in enumerate(step_buckets or []):
            lo = i * 10
            hi = min(lo + 10, total_time_sec)
            step_windows.append({
                "avgDiff": 0.0,
                "beginTime": start_ms + lo * 1000,
                "endTime": start_ms + hi * 1000,
                "flag": start_ms,
                "id": rrid_seed + i,
                "maxDiff": 0.0,
                "minDiff": 1000.0,
                "queueNum": i,
                "state": 0,
                "stepsNum": int(b.get("steps_num", 0)),
            })
        return speed_windows, step_windows

    # 兜底：从轨迹点切 10s 窗（第 4 维为累计距离时按差分，否则记 0）
    has_cum = len(points) > 0 and len(points[0]) > 4
    w = 0
    qn = 0
    while w < total_time_sec:
        lo = w
        hi = min(w + 10, total_time_sec)
        d = 0.0
        st = 0
        for p in points:
            tt = (p[2] - start_ms) // 1000
            if tt > hi:
                break
            cum = p[4] if has_cum else 0.0
            if lo == 0 and tt <= hi:
                d = cum
                st = int(p[5]) if len(p) > 5 and p[5] is not None else 0
        if has_cum:
            d_before = 0.0
            for p in points:
                tt = (p[2] - start_ms) // 1000
                if tt <= lo:
                    d_before = p[4]
                if tt <= hi:
                    d_before = p[4]
            d = max(0.0, d - d_before) if d_before else d
        speed_windows.append({
            "beginTime": start_ms + lo * 1000, "distance": _round_to(d, 2),
            "endTime": start_ms + hi * 1000, "flag": start_ms,
            "id": rrid_seed + qn, "queueNum": qn, "state": 0,
        })
        step_windows.append({
            "avgDiff": 0.0, "beginTime": start_ms + lo * 1000,
            "endTime": start_ms + hi * 1000, "flag": start_ms,
            "id": rrid_seed + qn, "maxDiff": 0.0, "minDiff": 1000.0,
            "queueNum": qn, "state": 0, "stepsNum": max(0, st),
        })
        qn += 1
        w += 10
    return speed_windows, step_windows


@dataclass
class SubmitBodyParams:
    uid: int
    selected_unid: int
    policy: int
    policy_ts: int
    min_distance: int
    weight: float
    face_check: int
    five_point_json: str
    address: str
    uuid: str
    total_time_sec: int
    total_dis_m: float
    total_steps: int
    start_ms: int
    start_lat: float
    start_lng: float
    points: List = None
    speed_buckets: List = None
    step_buckets: List = None


def build_body(p: SubmitBodyParams) -> dict:
    """组装 47 字段 body（不含 signature/originalSign，由 flow.py 追加）。"""
    total_time = p.total_time_sec
    total_dis = p.total_dis_m
    total_steps = p.total_steps
    start_ms = p.start_ms
    stop_ms = start_ms + total_time * 1000
    ascent = total_ascent(p.points or [])
    power = avg_power(p.weight, total_dis, total_time)
    kcal = official_kcal(p.weight, total_time, total_dis)

    dis_ceil = math.ceil(total_dis * 100.0) / 100.0
    speed = int(_round_to(total_time / dis_ceil * 50.0 / 3.0, 2) * 1024.0)
    avg_step_freq = max(1, int(round(total_steps / total_time * 60.0)))

    speed_windows, step_windows = build_ten_sec_windows(
        p.points or [], total_time, start_ms, p.speed_buckets, p.step_buckets)

    body = {
        "allLocJson": "",
        "sportType": 1,
        "policy": p.policy,
        "totalTime": total_time,
        "startTime": start_ms,
        "stopTime": stop_ms,
        "getPrize": False,
        "status": 0,
        "uuid": p.uuid,
        "uid": p.uid,
        "selectedUnid": p.selected_unid,
        "selRunTime": total_time,
        "selDistance": p.min_distance,
        "totalDis": int(_round_to(total_dis, 0)),
        "speed": speed,
        "validDis": int(_round_to(total_dis, 0)),
        "validTime": total_time,
        "complete": True,
        "unCompleteReason": 0,
        "calorie": kcal,
        "totalSteps": total_steps,
        "avgStepFreq": avg_step_freq,
        "useMobilityTools": 0,
        "faceCheck": p.face_check,
        "totalAscent": ascent,
        "avgPower": power,
        "speedPerTenSec": speed_windows,
        "stepsPerTenSec": step_windows,
        "isUpload": False,
        "more": False,
        "latitude": p.start_lat,
        "longitude": p.start_lng,
        "maxRunTime": 0,
        "minSteps": 0,
        "fivePointJson": p.five_point_json,
        "errorCode": 0,
        "geeToken": "",
        "unauthorized": 0,
        "themeId": 0,
        "goalId": None,
        "address": (p.address or "").strip(),
    }
    return body
