#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""步频拟人化回归：stride 主导 + OU 均值回归去掉机器指纹。

关键断言：
  - 逐点步频序列的一阶自相关 >> 白噪声下限 2/√n（旧纯线性+独立噪声 ≈ 下限）；
  - 步幅 = 60·v/总步频 落在合理跑者区间；
  - 平均步频与 stride 模型典型值一致（GAIT_MISMATCH 不再误触发）。
"""

import math

import pytest

from src.core.cadence_generator import CadenceGenerator


def _lag1(xs):
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / len(xs)
    den = sum((x - m) ** 2 for x in xs)
    if den < 1e-9:
        return 0.0
    return sum((xs[i] - m) * (xs[i + 1] - m) for i in range(len(xs) - 1)) / den


@pytest.mark.unit
class TestCadenceHumanlike:
    def test_autocorr_well_above_whitenoise_floor(self):
        n = 600
        speeds = [2.3] * n
        profile = CadenceGenerator(random_seed=42).generate_cadence_profile(n, speeds)
        ac = _lag1(profile)
        floor = 2.0 / math.sqrt(n)
        assert ac > floor, "逐点步频一阶自相关 %.3f 未超过白噪声下限 %.3f" % (ac, floor)

    def test_stride_in_plausible_band(self):
        gen = CadenceGenerator(random_seed=11)
        for speed in (2.0, 2.6, 3.2, 3.8):
            prof = gen.generate_cadence_profile(40, [speed] * 40)
            for spm in prof:
                stride = 60.0 * speed / spm
                assert 0.55 <= stride <= 1.6, "步幅 %.2f 越界 (v=%.1f)" % (stride, speed)

    def test_avg_cadence_tracks_stride_model(self):
        # stride 模型典型值：spm = 60·v/(0.70+0.09·v)，钳 [150,192]
        for v in (2.3, 2.6, 3.0):
            prof = CadenceGenerator(random_seed=5).generate_cadence_profile(400, [v] * 400)
            avg = sum(prof) / len(prof)
            stride = 0.70 + 0.09 * v
            model = min(192.0, max(150.0, 60.0 * v / stride))
            assert abs(avg - model) < 25.0, "v=%.1f 平均步频 %.0f 偏离 stride 模型 %.0f" % (
                v, avg, model)
