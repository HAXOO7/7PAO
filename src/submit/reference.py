#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""参考数据选择（用账号自己的历史「达标」记录做拟人化锚点）。

动机：之前刷过/真实跑过的记录里，「达标」的那几条最能代表账号本人的
步频/配速/步幅形态。生成新数据时，用这些记录的平均 avgStepFreq / 配速 / 步幅
作为「锚点」，让本次输出更像「你本人」——而不是纯靠 stride+OU 模型盲跑。

模式（与 CLI 对应）：
  - auto（默认）：选最近 N 条**达标**记录做参照；一条都没有就回退「无参考」。
  - manual：调用方显式给 rrid 列表（`--ref 123,456`），自己挑——可以挑真实跑
    的、也可以故意不挑之前刷的达标数据。
  - none：明确不用参考（纯模型）。

达标判定（对齐 Neko records.rs 的 RunDetail）：
  complete == True 且 reasonList 中无「未达标/异常」项（complete=False 的条目
  视为未达标）。validDis 缺失时退回 totalDis>0。

本模块只做「读 + 选 + 汇总成锚点」，不发写请求。返回的 ReferenceAnchor 喂给
CadenceGenerator 作 cadence 锚点（有则围绕其回归，无则用默认 stride 中心）。
"""

import json
from dataclasses import dataclass, field
from typing import List, Optional

from .client import Client, expect_ok, ProtocolError
from . import const as c

RECORDS_PATH = "/api/v70230/runnings/records"
GET_ONE_PATH = "/api/v70260/runnings/get_one_record"

# 自动模式默认取最近几条达标记录做参照（越多越稳，但取太多次数无意义）。
AUTO_REF_COUNT = 3

# 真人合理区间（auto 模式质量过滤用）：步频 spm 与配速 min/km。
# 超区间的达标记录疑似「非真人刷的」，剔除并警告，避免拿假数据当锚点。
HUMAN_CADENCE_RANGE = (120, 190)      # 总步频 spm
HUMAN_PACE_RANGE = (5.0, 12.0)        # 配速 min/km


def is_human_plausible(rec: "ReferenceRecord") -> bool:
    """记录步频/配速是否落在真人合理区间（疑似刷的会超区间）。"""
    if rec.avg_step_freq and not (HUMAN_CADENCE_RANGE[0] <= rec.avg_step_freq <= HUMAN_CADENCE_RANGE[1]):
        return False
    pace = rec.pace_min_per_km
    if pace and not (HUMAN_PACE_RANGE[0] <= pace <= HUMAN_PACE_RANGE[1]):
        return False
    return True


@dataclass
class ReferenceRecord:
    rrid: int
    total_dis: float
    total_time: int
    total_steps: int
    avg_step_freq: int        # 总步频 spm（双脚合计）
    complete: bool
    status_info: str = ""
    reason_ok: bool = True    # reasonList 全 complete=True 才算达标

    @property
    def pace_min_per_km(self) -> float:
        if self.total_time <= 0 or self.total_dis <= 0:
            return 0.0
        return (self.total_time / 60.0) / (self.total_dis / 1000.0)

    @property
    def stride_m(self) -> float:
        """步幅 = 总距离/总步数（米/步，双脚合计）。"""
        if self.total_steps <= 0:
            return 0.0
        return self.total_dis / self.total_steps

    @property
    def is_qualified(self) -> bool:
        """达标：complete 且 reasonList 无未达标项。"""
        return self.complete and self.reason_ok and self.total_dis > 0


@dataclass
class ReferenceAnchor:
    """多份参考记录汇总成的拟人化锚点。空 anchor（records 为空）= 不用参考。"""
    records: List[ReferenceRecord] = field(default_factory=list)
    source: str = "none"          # "auto" | "manual" | "none"

    @property
    def active(self) -> bool:
        return bool(self.records)

    @property
    def avg_step_freq(self) -> int:
        """参考记录的平均总步频（spm）。"""
        if not self.records:
            return 0
        return int(sum(r.avg_step_freq for r in self.records) / len(self.records))

    @property
    def avg_pace_min_per_km(self) -> float:
        if not self.records:
            return 0.0
        return sum(r.pace_min_per_km for r in self.records) / len(self.records)

    @property
    def avg_stride_m(self) -> float:
        if not self.records:
            return 0.0
        return sum(r.stride_m for r in self.records) / len(self.records)

    def summary(self) -> str:
        if not self.records:
            return "无参考记录（纯 stride+OU 模型）"
        return ("参考 %d 条（%s）：平均步频 %dspm 配速 %.2f' 步幅 %.2fm"
                % (len(self.records), self.source,
                   self.avg_step_freq, self.avg_pace_min_per_km,
                   self.avg_stride_m))


def _get_data_field(biz: dict) -> dict:
    data = biz.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            data = {}
    return data if isinstance(data, dict) else {}


def fetch_record_list(client: Client, log=print) -> List[ReferenceRecord]:
    """拉记录列表并归一化为 ReferenceRecord。接口不可用 → 空列表。"""
    try:
        raw = client.request("POST", c.HOSTS["run"] + RECORDS_PATH, {})
        biz = expect_ok(raw)
        data = _get_data_field(biz)
        rows = data.get("list") or data.get("records") or []
        out = []
        for r in rows:
            rec = ReferenceRecord(
                rrid=int(r.get("rrid", 0)),
                total_dis=float(r.get("totalDis", 0.0)),
                total_time=int(r.get("totalTime", 0)),
                total_steps=int(r.get("totalSteps", 0)),
                avg_step_freq=int(r.get("avgStepFreq", 0)),
                complete=bool(r.get("complete", False)),
                status_info=str(r.get("statusInfo", "")),
            )
            out.append(rec)
        out.sort(key=lambda x: x.rrid, reverse=True)  # 新记录在前
        return out
    except (ProtocolError, Exception) as e:  # noqa: BLE001
        log("[reference] 记录列表不可用: %s" % e)
        return []


def build_anchor(records: List[ReferenceRecord], source: str,
                 max_count: int = AUTO_REF_COUNT) -> ReferenceAnchor:
    """从候选记录里按 source 选出参考锚点。

    source="auto"   → 只取 is_qualified 的前 max_count 条（达标优先）；
    source="manual" → 调用方已筛好（按 rrid 顺序），原样取前 max_count 条；
    source="none"   → 空锚点。
    """
    if source == "none":
        return ReferenceAnchor(records=[], source="none")
    if source == "auto":
        picks = [r for r in records if r.is_qualified][:max_count]
    else:  # manual
        picks = records[:max_count]
    return ReferenceAnchor(records=picks, source=source)


def auto_reference(client: Client, max_count: int = AUTO_REF_COUNT, log=print) -> ReferenceAnchor:
    """默认行为：自动选最近的达标记录（经真人合理区间过滤）。

    质量过滤：步频/配速超合理区间的达标记录（疑似非真人刷的）会被剔除并警告；
    全被剔 → 回退纯模型。锚点只用于开始前参考，提交前可手动 --ref 覆盖。
    """
    records = fetch_record_list(client, log)
    qualified = [r for r in records if r.is_qualified]
    if not qualified:
        log("[reference] 无达标记录，回退纯模型（不参考）")
        return ReferenceAnchor(records=[], source="none")
    plausible = [r for r in qualified if is_human_plausible(r)]
    skipped = [r for r in qualified if not is_human_plausible(r)]
    if skipped:
        log("[reference] ⚠ 剔除 %d 条疑似非真人数据（步频/配速超合理区间）: rrid=%s"
            % (len(skipped), [r.rrid for r in skipped[:5]]))
    if not plausible:
        log("[reference] 达标记录均超合理区间，疑似非真人，回退纯模型。"
            "若要参考请手动 --ref <rrid> 挑真实跑的。")
        return ReferenceAnchor(records=[], source="none")
    anchor = build_anchor(plausible, "auto", max_count)
    log("[reference] 自动参考: %s" % anchor.summary())
    return anchor


def manual_reference(client: Client, rrids: List[int], log=print) -> ReferenceAnchor:
    """手动：按给定 rrid 取记录（保留原顺序），作为锚点。"""
    records = fetch_record_list(client, log)
    by_rrid = {r.rrid: r for r in records}
    picks = [by_rrid[r] for r in rrids if r in by_rrid]
    miss = [r for r in rrids if r not in by_rrid]
    if miss:
        log("[reference] 手动参考缺 rrid: %s（列表里没有，可能已删/不属于本账号）" % miss)
    anchor = build_anchor(picks, "manual", max_count=len(picks))
    log("[reference] 手动参考: %s" % anchor.summary())
    return anchor
