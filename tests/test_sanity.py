#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow._data_sanity_check 单元测试（数据不符拒传守门）。"""

from src.submit.flow import _data_sanity_check


class TestDataSanity:
    def test_normal_passes(self):
        # 3km / 1500s(25min) / 步数约 12 min/km → 步频合理
        assert _data_sanity_check(3000, 1500, 2250) is None

    def test_missing_rejects(self):
        assert _data_sanity_check(0, 0, 0) is not None

    def test_too_short_rejects(self):
        # 100m 太短
        r = _data_sanity_check(100, 60, 60)
        assert r is not None and "距离" in r

    def test_bad_pace_rejects(self):
        # 3km 只跑 60s → 配速 0.33 min/km 超快
        r = _data_sanity_check(3000, 60, 500)
        assert r is not None and "配速" in r

    def test_bad_cadence_rejects(self):
        # 步频异常：3km/1500s 但步数 6000（步频 400 spm 超区间）
        r = _data_sanity_check(3000, 1500, 6000)
        assert r is not None
