#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gates / submit_body 单元测试（离线，不发网络请求）。"""

import pytest

from src.submit import gates, submit_body
from src.submit.gates import GateReport
from src.submit.submit_body import (build_body, SubmitBodyParams,
                                   official_kcal, avg_power, total_ascent)


class TestGateReport:
    def test_all_clean_no_hard_block(self):
        r = GateReport(cheat_clean=True, policy_ok=True, daily_ok=True,
                       valid_window_ok=True)
        assert not r.any_hard_block()
        assert not r.any_unavailable()

    def test_cheat_marked_blocks(self):
        r = GateReport(cheat_clean=False, cheat_reason="外挂",
                       policy_ok=True, daily_ok=True, valid_window_ok=True)
        assert r.any_hard_block()

    def test_daily_cap_blocks(self):
        r = GateReport(cheat_clean=True, policy_ok=True,
                       daily_ok=False, daily_used=5, daily_cap=5,
                       valid_window_ok=True)
        assert r.any_hard_block()

    def test_unavailable_not_block_but_flagged(self):
        r = GateReport(cheat_clean=None, policy_ok=None, daily_ok=None,
                       valid_window_ok=None)
        assert not r.any_hard_block()          # 接口不可用不当作硬门
        assert r.any_unavailable()

    def test_lines_render(self):
        r = GateReport(cheat_clean=True, policy_ok=True, daily_ok=True,
                       valid_window_ok=True, min_distance=1000, valid_time=0)
        txt = "\n".join(r.lines())
        assert "cheatlist" in txt and "policy" in txt and "daily" in txt


class TestValidWindow:
    def test_future_stop_rejected(self):
        # now=1000, now+2000=3000；stop=3500 > 3000 → 未来，驳回
        assert gates.valid_window_ok(1000, 0, 3500, 0) is False
        # 边界：stop 恰好 now+1000（2000），在窗内
        assert gates.valid_window_ok(1000, 0, 2000, 0) is True

    def test_in_window(self):
        assert gates.valid_window_ok(1000, 0, 900, 0) is True

    def test_policy_valid_time_cap(self):
        # 记录时长 1200s > validTime 1000s → 不在有效时段
        assert gates.valid_window_ok(10**9, 0, 1200 * 1000, 1000) is False
        assert gates.valid_window_ok(10**9, 0, 900 * 1000, 1000) is True


def _params(**kw):
    base = dict(uid=1, selected_unid=2, policy=1, policy_ts=1, min_distance=1000,
                weight=68.0, face_check=1, five_point_json="[]", address="",
                uuid="X", total_time_sec=1200, total_dis_m=3000.0,
                total_steps=3600, start_ms=1, start_lat=23.0, start_lng=113.0)
    base.update(kw)
    return SubmitBodyParams(**base)


class TestSubmitBody:
    NEKO_KEYS = set(
        "allLocJson sportType policy totalTime startTime stopTime getPrize "
        "status uuid uid selectedUnid selRunTime selDistance totalDis speed "
        "validDis validTime complete unCompleteReason calorie totalSteps "
        "avgStepFreq useMobilityTools faceCheck totalAscent avgPower "
        "speedPerTenSec stepsPerTenSec isUpload more latitude longitude "
        "maxRunTime minSteps fivePointJson errorCode geeToken unauthorized "
        "themeId goalId address".split()
    )

    def test_key_set_matches_neko(self):
        b = build_body(_params())
        assert set(b) == self.NEKO_KEYS

    def test_kcal_official_vectors(self):
        # 与 Neko track/calorie.rs 黄金向量一致
        assert official_kcal(68.0, 1220, 3300.0) == 219
        assert official_kcal(68.0, 600, 1000.0) == 74

    def test_avg_power_vector(self):
        assert avg_power(68.0, 3300.0, 1220) == 202

    def test_total_ascent_positive_diff_only(self):
        pts = [(23.0, 113.0, 0, 100.0), (23.0, 113.0, 1, 105.0),
               (23.0, 113.0, 2, 102.0), (23.0, 113.0, 3, 108.0)]
        assert total_ascent(pts) == 11  # 100→105(+5) 与 102→108(+6)，下降不计

    def test_ten_sec_windows_count(self):
        b = build_body(_params(total_time_sec=1200))
        assert len(b["speedPerTenSec"]) == 120
        assert len(b["stepsPerTenSec"]) == 120

    def test_complete_and_sporttype(self):
        b = build_body(_params())
        assert b["complete"] is True
        assert b["sportType"] == 1
