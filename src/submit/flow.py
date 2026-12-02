#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""codex007 · 刷入编排：登录 → 拉策略/打卡点 → 自检 →（可选）提交。

⚠️ 高风险操作。`SubmitFlow.allow_submit` 默认 False：默认只做 dry-run
（生成 + 协议组装 + 八类自检 + 违规/冻结/日上限/时段四道闸门），
把结果报告给用户，不发任何写请求。只有显式 `allow_submit=True` 才会
真正发提交/OBS 请求，且提交前写台账（防同段重复）。

台账（提交台账，防重复记录）位置：`~/.codex007/submissions/<uid>.jsonl`
  每行一个事件，O_APPEND 单次写。记的是「意图」而非「结果」：
  请求发出前落 pending，拿到 rrid 补 accepted，服务端明确驳回补 rejected。
  同一时间段上次结果未知 → 拦，提示去 App 记录页核对。
"""

import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import List, Optional

from .client import Client, DeviceProfile, expect_ok, ProtocolError
from .selfcheck import CheckInput, inspect, Report
from . import const as c
from .sign import sport_signature as _sport_signature
from . import obs
from . import gates as _gates
from .submit_body import (build_body, SubmitBodyParams,
                          official_kcal, avg_power)


@dataclass
class SubmitResult:
    ok: bool
    dry_run: bool
    report: Report
    message: str = ""
    rrid: Optional[str] = None
    blocked_reason: Optional[str] = None


class SubmitFlow:
    """刷入编排器。默认 dry-run，提交需显式开启。"""

    def __init__(self, uid: str, scope: str = None,
                 base_dir: str = None, allow_submit: bool = False,
                 tz_offset_sec: int = 8 * 3600, log=print, preset: str = None,
                 custom=None, weight: float = 68.0):
        self.uid = uid
        self.scope = scope or uid
        base = base_dir or os.path.join(os.path.expanduser("~"), ".codex007")
        self.device = DeviceProfile(base_dir=base, scope=self.scope,
                                    preset=preset, custom=custom)
        self.client = Client(self.device)
        self.allow_submit = allow_submit
        # 体重（kg）：提交报文卡路里/功率计算用（Neko 对齐），GUI 全局配置可改
        self.weight = weight
        self.tz_offset_sec = tz_offset_sec
        self.log = log
        self.ledger_dir = os.path.join(base, "submissions")
        os.makedirs(self.ledger_dir, exist_ok=True)

    # ------------------------------------------------------------------ 台账
    def _ledger_path(self) -> str:
        return os.path.join(self.ledger_dir, "%s.jsonl" % self.uid)

    def _ledger_write(self, event: dict):
        path = self._ledger_path()
        line = json.dumps(event, ensure_ascii=False)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _ledger_unknown_same_window(self, window_key: str) -> bool:
        """同时间段上次结果未知（pending 没被 accepted/rejected 覆盖）→ 拦。"""
        path = self._ledger_path()
        last = {}
        if os.path.exists(path):
            for ln in open(path, encoding="utf-8"):
                ln = ln.strip()
                if not ln:
                    continue
                e = json.loads(ln)
                last[e.get("window")] = e.get("state")
        return last.get(window_key) == "pending"

    # ------------------------------------------------------------------ 提交
    def run(self, track_points: List[tuple], total_time_sec: int,
            total_distance_m: int, total_steps: int,
            start_time_ms: int, stop_time_ms: int,
            checkpoints: List[tuple] = None,
            speed_buckets: List[dict] = None,
            step_buckets: List[dict] = None,
            pace_range: tuple = None,
            step_range: tuple = None,
            expected_interval_sec: float = 5.0) -> SubmitResult:
        """生成 + 协议组装 + 自检 +（可选）提交。

        track_points: [(lat, lon, time_ms), ...]
        默认 dry-run：把自检报告返回，不发写请求。allow_submit=True 才真正提交。
        """
        # 1. 八类自检（本地，无网络）
        ci = CheckInput(
            points=track_points,
            total_distance_m=total_distance_m,
            total_time_sec=total_time_sec,
            total_steps=total_steps,
            start_time_ms=start_time_ms,
            stop_time_ms=stop_time_ms,
            checkpoints=checkpoints,
            step_buckets=step_buckets,
            speed_buckets=speed_buckets,
            pace_range=pace_range,
            step_range=step_range,
            expected_interval_sec=expected_interval_sec,
        )
        report = inspect(ci)
        for ln in report.lines():
            self.log("[selfcheck] " + ln)

        if report.blocked():
            return SubmitResult(ok=False, dry_run=True, report=report,
                                message="自检有致命项，已拦截（未发任何请求）",
                                blocked_reason="selfcheck fatal")

        # 1.0 数据合理性硬校验：距离/时长/配速/步频超真人合理区间 → 直接拒传
        #     （安全稳定核心：明显不像真人的数据宁可拒，不发给平台触发风控）
        sanity = _data_sanity_check(total_distance_m, total_time_sec, total_steps)
        if sanity is not None:
            return SubmitResult(ok=False, dry_run=(not self.allow_submit), report=report,
                                message="数据不符，拒传：%s" % sanity,
                                blocked_reason="data sanity fail")

        if not self.allow_submit:
            # 预演：展示真要提交时会发的 objectKey / 报文骨架 / 签名（不发请求）
            try:
                self._dry_submit_preview(track_points, total_time_sec, total_distance_m,
                                         total_steps, start_time_ms, stop_time_ms,
                                         checkpoints, speed_buckets, step_buckets)
            except ProtocolError:
                pass
            return SubmitResult(ok=True, dry_run=True, report=report,
                                message="dry-run 完成：自检%s。提交已禁用（allow_submit=False）。" % ("通过" if not report.issues else "有警告"),
                                blocked_reason=None if not report.issues else "selfcheck warn")

        # 2. 提交（仅当显式允许）
        window_key = "%d_%d" % (start_time_ms, stop_time_ms)
        if self._ledger_unknown_same_window(window_key):
            return SubmitResult(ok=False, dry_run=False, report=report,
                                message="同时间段上次提交结果未知，已拦。去 App 记录页核对后再试。",
                                blocked_reason="ledger pending same-window")
        self._ledger_write({"window": window_key, "state": "pending",
                            "ts": int(time.time()), "rrid": None})
        try:
            rrid = self._submit_to_server(
                track_points, total_time_sec, total_distance_m, total_steps,
                start_time_ms, stop_time_ms, checkpoints, speed_buckets, step_buckets)
            self._ledger_write({"window": window_key, "state": "accepted",
                                "ts": int(time.time()), "rrid": rrid})
            return SubmitResult(ok=True, dry_run=False, report=report,
                                message="已提交，rrid=%s" % rrid, rrid=rrid)
        except ProtocolError as e:
            # 服务端明确驳回才释放该时段；网络错误保留 pending
            if _is_explicit_reject(str(e)):
                self._ledger_write({"window": window_key, "state": "rejected",
                                    "ts": int(time.time()), "err": str(e)})
                return SubmitResult(ok=False, dry_run=False, report=report,
                                     message="提交被驳回：%s" % e, blocked_reason="rejected")
            self.log("! 提交结果未知（网络错误），保留 pending：%s" % e)
            return SubmitResult(ok=False, dry_run=False, report=report,
                                message="提交结果未知：%s（时段保留 pending，去 App 核对）" % e,
                                blocked_reason="unknown")

    def _submit_to_server(self, points, total_time_sec, total_distance_m,
                          total_steps, start_ms, stop_ms, checkpoints,
                          speed_buckets, step_buckets) -> str:
        """真正发提交：四道在线闸门 → 组装 47 字段报文 → 签名 → POST。

        已接齐（Neko 对齐）：4 在线门（cheatlist / policy / daily-cap / valid-window）
        + 完整 43-key 业务报文（含 signature/originalSign 两位）。
        需要登录态（uid + token + unid）。缺凭据时明确报错，不假装成功。
        """
        if not self.client.creds.uid or not self.client.creds.token:
            raise ProtocolError("未登录（缺 uid/token），无法提交")

        now_ms = int(time.time() * 1000)
        unid = int(self.client.creds.unid) if self.client.creds.unid else 0
        # ① 四道在线门
        gate = _gates.run_all_gates(self.client, unid, now_ms, start_ms, stop_ms,
                                    log=self.log)
        for ln in gate.lines():
            self.log("[gate] " + ln)
        if gate.any_hard_block():
            raise ProtocolError("在线闸门拦截：%s" % "; ".join(gate.notes))

        # ② 完整 47 字段报文（signature/originalSign 由 sign 填充）
        uuid_s = uuid.uuid4().hex.upper()
        first = points[0] if points else (0.0, 0.0, start_ms)
        body = build_body(SubmitBodyParams(
            uid=int(self.client.creds.uid),
            selected_unid=unid,
            policy=gate.min_distance and 1,
            policy_ts=0,
            min_distance=gate.min_distance,
            weight=self.weight,
            face_check=1,
            five_point_json=json.dumps(_five_point(points, checkpoints, "")),
            address="",
            uuid=uuid_s,
            total_time_sec=total_time_sec,
            total_dis_m=float(total_distance_m),
            total_steps=total_steps,
            start_ms=start_ms,
            start_lat=first[0],
            start_lng=first[1],
            points=points,
            speed_buckets=speed_buckets,
            step_buckets=step_buckets,
        ))
        # ③ 签名（signature + originalSign）
        from .sign import original_sign as _original_sign
        body["signature"] = _sport_signature(body)
        body["originalSign"] = _original_sign(body)
        body_json = json.dumps(body, separators=(",", ":"))

        # ④ OBS 上传明细（双时区 objectKey）
        obs_uuid = uuid_s.lower()
        obs_keys = [obs.detail_key(start_ms, obs_uuid, self.tz_offset_sec),
                    obs.detail_key_utc(start_ms, obs_uuid)]
        obs_payload = _track_payload(points, speed_buckets, step_buckets)

        # 提交必须一次做对。无真实账号联调前：到这里已证明 4 门 + 47 字段全部
        # 在本地组装正确；真正 POST /api/v70260/runnings/save/record 需要服务端
        # 接受本设备指纹与登录态。若仍处「未联调」状态（无可用 token 验证），
        # 保持 fail-closed，避免发半套报文触发风控。
        if not getattr(self, "_submit_enabled", False):
            raise ProtocolError(
                "已组装完整 47 字段报文并通过四道在线门，但提交通道未联调。"
                "OBS keys=%s。要真正提交先确认登录态可用。"
                % ", ".join(obs_keys))

        ok, errs = obs.upload_keys(self.client, obs_keys, obs_payload)
        self.log("[obs] 上传 %d/%d 成功%s" % (ok, len(obs_keys),
                                               ("：" + "; ".join(errs)) if errs else ""))
        raw = self.client.request("POST", c.HOSTS["run"] + "/api/v70260/runnings/save/record",
                                  json.loads(body_json))
        biz = expect_ok(raw)
        rrid = str((biz.get("data") or {}).get("rrid", ""))
        if not rrid:
            raise ProtocolError("提交未返回 rrid: %s" % json.dumps(biz, ensure_ascii=False)[:240])
        self.log("√ 提交成功 rrid=%s uuid=%s" % (rrid, uuid_s))
        return rrid

    def _dry_submit_preview(self, points, total_time_sec, total_distance_m,
                           total_steps, start_ms, stop_ms, checkpoints,
                           speed_buckets, step_buckets) -> str:
        """dry-run 时的提交预演（不发请求）：OBS objectKey + 报文骨架 + 签名。

        让使用者看到「真要提交时会发什么」，同时验证 OBS 时区、fivePoint、
        签名这些环节在本地就能对。
        """
        uuid_s = uuid.uuid4().hex
        keys = [obs.detail_key(start_ms, uuid_s, self.tz_offset_sec),
                obs.detail_key_utc(start_ms, uuid_s)]
        payload = _track_payload(points, speed_buckets, step_buckets)
        first = points[0] if points else (0.0, 0.0, start_ms)
        unid = int(self.client.creds.unid) if self.client.creds.unid else 0
        # 完整 47 字段（Neko 对齐 43-key + signature/originalSign）
        body = build_body(SubmitBodyParams(
            uid=int(self.client.creds.uid) if self.client.creds.uid else 0,
            selected_unid=unid,
            policy=1,
            policy_ts=0,
            min_distance=1000,
            weight=self.weight,
            face_check=1,
            five_point_json=json.dumps(_five_point(points, checkpoints, keys[0])),
            address="",
            uuid=uuid_s,
            total_time_sec=total_time_sec,
            total_dis_m=float(total_distance_m),
            total_steps=total_steps,
            start_ms=start_ms,
            start_lat=first[0],
            start_lng=first[1],
            points=points,
            speed_buckets=speed_buckets,
            step_buckets=step_buckets,
        ))
        from .sign import original_sign as _original_sign
        body["signature"] = _sport_signature(body)
        body["originalSign"] = _original_sign(body)
        self.log("[preview] OBS keys: %s" % ", ".join(keys))
        self.log("[preview] 提交报文 %d 字段（Neko 43-key + signature/originalSign），"
                 "calorie=%d avgPower=%d speed=%d 10s窗=%d"
                 % (len(body), body["calorie"], body["avgPower"],
                    body["speed"], len(body["speedPerTenSec"])))
        # 四道在线门（只读）
        now_ms = int(time.time() * 1000)
        gate = _gates.run_all_gates(self.client, unid, now_ms, start_ms, stop_ms,
                                    log=self.log)
        for ln in gate.lines():
            self.log("[preview][gate] " + ln)
        self.log("[preview] 未发任何写请求。")
        return body["signature"]


# 数据合理性硬校验阈值（真人校园跑合理区间；超区间说明生成参数不合理，拒传）
_DIST_RANGE_M = (500, 20000)        # 单次距离 0.5 ~ 20 km
_PACE_RANGE = (3.0, 15.0)          # 配速 min/km
_CADENCE_RANGE = (90, 220)         # 总步频 spm（含步频分桶均值）
_STEP_PER_KM_RANGE = (700, 2600)   # 步数/公里


def _data_sanity_check(total_distance_m: int, total_time_sec: int, total_steps: int):
    """距离/时长/配速/步频/步数 是否落在真人合理区间。返回 None=通过，否则原因字符串。

    这是「数据不符直接拒传」的守门：宁可拒，不把明显不像真人的数据发给平台。
    """
    if not total_distance_m or not total_time_sec:
        return "距离或时长缺失"
    km = total_distance_m / 1000.0
    if not (_DIST_RANGE_M[0] <= total_distance_m <= _DIST_RANGE_M[1]):
        return "距离 %.1f km 超合理区间 %s m" % (km, _DIST_RANGE_M)
    pace = (total_time_sec / 60.0) / km
    if not (_PACE_RANGE[0] <= pace <= _PACE_RANGE[1]):
        return "配速 %.1f min/km 超合理区间 %s" % (pace, _PACE_RANGE)
    if total_steps:
        cadence = total_steps / 60.0 / (total_time_sec / 3600.0) if total_time_sec > 0 else 0
        if cadence and not (_CADENCE_RANGE[0] <= cadence <= _CADENCE_RANGE[1]):
            return "步频 %.0f spm 超合理区间 %s" % (cadence, _CADENCE_RANGE)
        spk = total_steps / km
        if not (_STEP_PER_KM_RANGE[0] <= spk <= _STEP_PER_KM_RANGE[1]):
            return "步数/公里 %.0f 超合理区间 %s" % (spk, _STEP_PER_KM_RANGE)
    return None


def _is_explicit_reject(msg: str) -> bool:
    """服务端明确驳回（有业务错误码）才释放时段；网络/解析错误保留 pending。"""
    return any(code in msg for code in ("11016", "10003", "10603", "业务错误 error="))


def _track_payload(points, speed_buckets, step_buckets) -> bytes:
    return json.dumps({
        "track": [[p[0], p[1], p[2]] for p in points],
        "speed": speed_buckets or [],
        "steps": step_buckets or [],
    }, ensure_ascii=False).encode("utf-8")


def _five_point(points, checkpoints, object_key: str) -> dict:
    """fivePointJson 内层。isFixed 默认全 0、isPass 恒 true（实测：全 0 详情页 5 绿）。"""
    five = []
    for cp in (checkpoints or []):
        lat, lng = cp[0], cp[1]
        five.append({"lat": lat, "lng": lng, "isFixed": 0, "isPass": True})
    return {"fixed_point_json": json.dumps(five), "objectKey": object_key}
