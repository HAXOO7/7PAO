#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提交前在线闸门（移植自 NekoSportsWorldTool 谱系 HAXOO7/runOO7 · src/api/*.rs）。

四道在线门 + 记录回读，全部走「读」接口（无写请求），在真正提交前跑，
命中任一「硬门」就本地拦截，避免把注定被驳回/撞风控的报文发出去。

  1) CHEATLIST   —— 违规通报名单（POST /api/v78/cheat/cheatlist @ DISCOVERY）
                     self=null 干净；非 null 说明账号已被标记（含原因）。
  2) POLICY      —— 跑步策略（POST /api/v70103/runModePolicy @ RUN）
                     runRuleModel.minDistance → 提交的 selDistance；validTime → 有效时长门。
  3) RECORDS     —— 记录列表（POST /api/v70230/runnings/records @ RUN）
                     统计今日已交次数，撞日次限额（freeze / daily-cap）就拦。
  4) VALID-WIN   —— 有效时段门（本地算：策略 validTime + 当前本地时间窗）。

设计原则（与 flow.py 一致）：
  - 纯读，绝不发写请求；
  - 接口不可用（网络/解密失败）时不阻塞本地 dry-run，只记 WARN，
    真正提交（allow_submit=True）时任一门不可用则回退 fail-closed；
  - 同账号必须同一 device_id（Client 已按 scope 持久化），避免 10121 锁号。
"""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .client import Client, expect_ok, ProtocolError
from . import const as c

# 各门的路径（与 Neko 对齐；域名取自 const.HOSTS）。
CHEATLIST_PATH = "/api/v78/cheat/cheatlist"          # @ discovery
POLICY_PATH = "/api/v70103/runModePolicy"            # @ run
RECORDS_PATH = "/api/v70230/runnings/records"        # @ run

# 日次限额默认值（策略未给时兜底；与真人 App 常见的「每日 3-5 次」一致）。
DEFAULT_DAILY_CAP = 5


@dataclass
class GateReport:
    """四道在线门的判定汇总。"""
    cheat_clean: Optional[bool] = None          # None=接口不可用
    cheat_reason: str = ""
    policy_ok: Optional[bool] = None
    min_distance: int = 1000
    valid_time: int = 0
    daily_ok: Optional[bool] = None
    daily_used: int = 0
    daily_cap: int = DEFAULT_DAILY_CAP
    valid_window_ok: Optional[bool] = None
    notes: List[str] = field(default_factory=list)

    def any_hard_block(self) -> bool:
        """任一「硬门」明确不通过 → True（接口不可用不算）。"""
        if self.cheat_clean is False:
            return True
        if self.daily_ok is False:
            return True
        if self.valid_window_ok is False:
            return True
        if self.policy_ok is False:
            return True
        return False

    def any_unavailable(self) -> bool:
        """任一硬门接口不可用（无法判定）→ True。"""
        return (
            self.cheat_clean is None
            or self.policy_ok is None
            or self.daily_ok is None
            or self.valid_window_ok is None
        )

    def lines(self) -> List[str]:
        out = []
        def tag(ok):
            return "√" if ok is True else ("x" if ok is False else "?")
        out.append("%s [cheatlist] self=%s%s" % (
            tag(self.cheat_clean),
            "干净" if self.cheat_clean else ("被标记" if self.cheat_clean is False else "未知"),
            ("（%s）" % self.cheat_reason) if self.cheat_reason else ""))
        out.append("%s [policy] minDistance=%d validTime=%d" % (
            tag(self.policy_ok), self.min_distance, self.valid_time))
        out.append("%s [daily] 已交 %d / 限额 %d" % (
            tag(self.daily_ok), self.daily_used, self.daily_cap))
        out.append("%s [valid-window] %s" % (
            tag(self.valid_window_ok), "在有效时段" if self.valid_window_ok else "不在/未知"))
        for n in self.notes:
            out.append("  · " + n)
        return out


def _get_data_field(biz: dict) -> dict:
    """对齐 Neko parse_data_field：data 可能是 JSON 字符串。"""
    import json
    data = biz.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = {}
    return data if isinstance(data, dict) else {}


def check_cheatlist(client: Client, unid: int, log=print) -> Tuple[Optional[bool], str]:
    """违规通报名单门。返回 (self 是否干净, 原因)。接口不可用 → (None, 说明)。"""
    try:
        body = {"pageNum": 1, "pageSize": 20, "unid": unid}
        raw = client.request("POST", c.HOSTS["discovery"] + CHEATLIST_PATH, body)
        biz = expect_ok(raw)
        data = _get_data_field(biz)
        self_info = data.get("self")
        if self_info in (None, ""):
            return True, ""
        reason = (self_info.get("reason") or self_info.get("punishReason")
                  or self_info.get("cause") or "").strip()
        return False, reason
    except (ProtocolError, Exception) as e:  # noqa: BLE001 - 接口不可用不阻塞 dry-run
        log("[gates] cheatlist 不可用: %s" % e)
        return None, "接口不可用"


def fetch_policy(client: Client, unid: int, log=print):
    """跑步策略门。返回 (ok, min_distance, valid_time)。接口不可用 → (None, 默认, 默认)。"""
    try:
        body = {"runMode": 1, "ruleUpdateTime": 0, "geoFenceUpdateTime": 0,
                "selectUnid": unid, "operateType": 0}
        raw = client.request("POST", c.HOSTS["run"] + POLICY_PATH, body)
        biz = expect_ok(raw)
        data = _get_data_field(biz)
        rule = data.get("runRuleModel") or {}
        min_distance = int(rule.get("minDistance", 1000))
        valid_time = int(rule.get("validTime", 0))
        if int(data.get("timestamp", 0)) == 0:
            log("[gates] policy 缺 timestamp")
            return None, min_distance, valid_time
        return True, min_distance, valid_time
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[gates] policy 不可用: %s" % e)
        return None, 1000, 0


def daily_usage(client: Client, today_ms_start: int, today_ms_end: int, log=print):
    """记录列表门：统计今天 [今日起, 现] 已交次数。返回 (ok, used, cap)。"""
    import datetime as _dt
    cap = DEFAULT_DAILY_CAP
    try:
        raw = client.request("POST", c.HOSTS["run"] + RECORDS_PATH, {})
        biz = expect_ok(raw)
        data = _get_data_field(biz)
        rows = (data.get("list") or data.get("records") or [])
        used = 0
        for r in rows:
            st = int(r.get("startTime", 0))
            if today_ms_start <= st <= today_ms_end:
                used += 1
        ok = used < cap
        return ok, used, cap
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[gates] records 不可用: %s" % e)
        return None, 0, cap


def valid_window_ok(now_ms: int, start_ms: int, stop_ms: int,
                    valid_time: int, log=print) -> Optional[bool]:
    """有效时段门（本地）：记录必须落在「现在之前」（stop 不得在未来），
    且若策略给了 validTime，记录时长不得超过 validTime。
    缺 now_ms（<=0）→ 退化为只判时长；start/stop 非法 → None。"""
    if stop_ms <= 0:
        return None
    if now_ms > 0 and stop_ms > now_ms + 2000:
        return False
    dur_sec = max((stop_ms - start_ms) // 1000, 0)
    if valid_time > 0 and dur_sec > valid_time:
        return False
    return True


def run_all_gates(client: Client, unid: int, now_ms: int,
                  start_ms: int, stop_ms: int, log=print) -> GateReport:
    """跑全部四道在线门，返回 GateReport。任一「接口不可用」不阻断 dry-run，
    但会标记 any_unavailable()；真正提交前若 allow_submit 需自行检查。"""
    rep = GateReport()
    rep.cheat_clean, rep.cheat_reason = check_cheatlist(client, unid, log)
    pol_ok, min_distance, valid_time = fetch_policy(client, unid, log)
    rep.policy_ok = pol_ok
    rep.min_distance = min_distance
    rep.valid_time = valid_time
    rep.daily_ok, rep.daily_used, rep.daily_cap = daily_usage(
        client, now_ms, now_ms, log)
    rep.valid_window_ok = valid_window_ok(now_ms, start_ms, stop_ms, valid_time, log)
    # 备注
    if rep.cheat_clean is None:
        rep.notes.append("cheatlist 接口不可用，未能判定违规状态")
    if rep.policy_ok is None:
        rep.notes.append("policy 接口不可用，minDistance/validTime 用默认值")
    if rep.daily_ok is None:
        rep.notes.append("records 接口不可用，未判定日次限额")
    return rep
