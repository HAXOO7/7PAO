#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""参考数据选择（reference.py）单元测试——用 mock client，不发网络请求。"""

import json
import pytest

from src.submit import reference as R
from src.core.cadence_generator import CadenceGenerator


class FakeClient:
    """按 RECORDS_PATH 返回预置记录列表的假 client。"""

    def __init__(self, rows, error=False):
        self.rows = rows
        self.error = error
        self.unid = "2002"

    def request(self, method, url, body=None):
        if self.error:
            raise R.ProtocolError("接口不可用")
        biz = {"error": 10000, "data": json.dumps({"list": self.rows})}
        return json.dumps(biz)

    def with_credentials(self, *a, **k):
        return self


def _row(rrid, dis, t, steps, freq, complete=True):
    return {"rrid": rrid, "totalDis": dis, "totalTime": t, "totalSteps": steps,
            "avgStepFreq": freq, "complete": complete, "statusInfo": "有效"}


class TestReferenceRecord:
    def test_qualified_requires_complete_and_distance(self):
        r = R.ReferenceRecord(rrid=1, total_dis=1000, total_time=600,
                              total_steps=1500, avg_step_freq=150, complete=True)
        assert r.is_qualified
        # 未完成不算达标
        r2 = R.ReferenceRecord(rrid=2, total_dis=1000, total_time=600,
                               total_steps=1500, avg_step_freq=150, complete=False)
        assert not r2.is_qualified

    def test_stride_and_pace(self):
        r = R.ReferenceRecord(rrid=1, total_dis=3000.0, total_time=1800,
                              total_steps=3600, avg_step_freq=120, complete=True)
        assert abs(r.stride_m - 0.8333) < 0.01
        # 1800s / 3km = 30 分钟 / 3 = 10 分/km
        assert abs(r.pace_min_per_km - 10.0) < 0.01


class TestAutoReference:
    def test_auto_picks_qualified_most_recent(self):
        rows = [
            _row(10, 3000, 1800, 3600, 150, complete=True),
            _row(11, 3000, 1800, 3600, 160, complete=False),   # 未达标，排除
            _row(12, 3000, 1800, 3600, 170, complete=True),
        ]
        client = FakeClient(rows)
        anchor = R.auto_reference(client, max_count=3, log=lambda *_: None)
        assert anchor.active
        assert anchor.source == "auto"
        # 只取达标 rrid 10/12（rrid 11 未完成）
        assert {r.rrid for r in anchor.records} == {10, 12}

    def test_auto_falls_back_to_none_when_no_qualified(self):
        rows = [_row(1, 3000, 1800, 3600, 150, complete=False)]
        client = FakeClient(rows)
        anchor = R.auto_reference(client, log=lambda *_: None)
        assert not anchor.active
        assert anchor.source == "none"

    def test_api_unavailable_returns_empty(self):
        client = FakeClient([], error=True)
        anchor = R.auto_reference(client, log=lambda *_: None)
        assert not anchor.active


class TestAutoQualityFilter:
    """auto 模式剔除疑似非真人（步频/配速超合理区间）的记录。"""

    def test_skips_suspicious_cadence(self):
        rows = [
            _row(1, 3000, 1800, 3600, 150, complete=True),   # 真人合理
            _row(2, 3000, 600, 3600, 300, complete=True),    # 步频 300 spm 超区间（疑似刷的）
        ]
        client = FakeClient(rows)
        anchor = R.auto_reference(client, log=lambda *_: None)
        assert anchor.active
        assert [r.rrid for r in anchor.records] == [1], "rrid 2 应被剔除"

    def test_all_suspicious_falls_back_to_none(self):
        rows = [
            _row(1, 3000, 600, 3600, 300, complete=True),    # 步频 300 超区间
            _row(2, 3000, 600, 3600, 310, complete=True),    # 步频 310 超区间
        ]
        client = FakeClient(rows)
        anchor = R.auto_reference(client, log=lambda *_: None)
        assert not anchor.active, "全超区间应回退纯模型"
        assert anchor.source == "none"

    def test_is_human_plausible(self):
        ok = R.ReferenceRecord(rrid=1, total_dis=3000, total_time=1800,
                              total_steps=3600, avg_step_freq=160, complete=True)
        bad = R.ReferenceRecord(rrid=2, total_dis=3000, total_time=1800,
                                total_steps=3600, avg_step_freq=300, complete=True)
        assert R.is_human_plausible(ok)
        assert not R.is_human_plausible(bad)


class TestManualReference:
    def test_manual_keeps_order_and_drops_missing(self):
        rows = [
            _row(10, 3000, 1800, 3600, 150),
            _row(20, 3000, 1800, 3600, 180),
        ]
        client = FakeClient(rows)
        anchor = R.manual_reference(client, [20, 10, 99], log=lambda *_: None)
        # 99 不存在被丢弃；顺序保留 [20,10]
        assert [r.rrid for r in anchor.records] == [20, 10]
        assert anchor.source == "manual"

    def test_manual_avg_step_freq(self):
        rows = [
            _row(10, 3000, 1800, 3600, 150),
            _row(20, 3000, 1800, 3600, 180),
        ]
        client = FakeClient(rows)
        anchor = R.manual_reference(client, [10, 20], log=lambda *_: None)
        assert anchor.avg_step_freq == 165


class TestAnchorFeedsCadence:
    def test_anchor_pulls_cadence_toward_anchor(self):
        n = 400
        speeds = [2.3] * n
        base = CadenceGenerator(random_seed=1).generate_cadence_profile(n, speeds)
        anchored = CadenceGenerator(random_seed=1, cadence_anchor_spm=200).generate_cadence_profile(n, speeds)
        assert sum(anchored) / n > sum(base) / n, "锚点 200 应把平均步频拉高"

    def test_none_anchor_matches_default(self):
        n = 200
        speeds = [2.3] * n
        a = CadenceGenerator(random_seed=7).generate_cadence_profile(n, speeds)
        b = CadenceGenerator(random_seed=7, cadence_anchor_spm=None).generate_cadence_profile(n, speeds)
        assert a == b, "anchor=None 必须与默认行为一致（向后兼容）"
