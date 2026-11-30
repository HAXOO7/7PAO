#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""src.report 终端渲染 + 报告计算单元测试（离线）。"""

import datetime

from src.core.models import ExportData, TrackpointData
from src.report import compute_report, render_terminal, render_html


def _tps(n=60, speed=2.5, cad=80):
    out = []
    for i in range(n):
        out.append(TrackpointData(
            time="2026-11-27T07:00:00", latitude=23.0, longitude=113.0,
            altitude=10.0, distance_meters=i * 12.5,
            run_cadence=cad, speed=speed))
    return out


def _data():
    start = datetime.datetime(2026, 11, 27, 7, 0, 0)
    return ExportData(date=start.date(), start_time=start, distance_km=3.0,
                      duration_seconds=1500.0, calories=220,
                      trackpoints=_tps())


def test_compute_report_fields():
    rep = compute_report(_data(), distance_km=3.0, calories=220)
    assert rep["distance_km"] == 3.0
    assert rep["duration_sec"] == 1500
    assert rep["official_kcal"] > 0, "官方卡路里应>0"
    assert rep["per_km"], "分段数据(每km)应非空"
    assert rep["per_km"][0].get("pace_str"), "分段配速应非空"
    # 官方「每公里数据」列口径：#/公里/分段用时/累计用时/配速
    assert rep["per_km"][0].get("seg_time_str"), "分段用时应非空"
    assert rep["per_km"][0].get("cum_time_str"), "累计用时应非空"
    assert rep["per_km"][0].get("km_str") == "1.00", "完整公里应显示 1.00"
    assert "pace_range_str" in rep, "分段配速区间字段应存在"
    assert "ascent_split" in rep, "分段爬升字段应存在"
    assert rep["series"], "逐点序列应非空"


def test_render_terminal_contains_sections():
    rep = compute_report(_data(), distance_km=3.0, calories=220)
    txt = render_terminal(rep)
    for kw in ("完整数据核对", "总距离", "平均配速", "每公里数据", "分段用时", "累计用时", "逐点采样"):
        assert kw in txt, "缺: " + kw


def test_render_terminal_per_km_cap():
    rep = compute_report(_data(), distance_km=3.0, calories=220)
    n = len(rep["per_km"])
    capped = render_terminal(rep, max_stages=1)
    assert "仅列前 1" in capped or n <= 1


def test_render_html_selfcontained():
    rep = compute_report(_data(), distance_km=3.0, calories=220)
    html = render_html(rep, "x.fit")
    assert "<svg" in html, "应含逐点曲线 SVG"
    assert "cdn" not in html and "<script src" not in html, "应零外部依赖"
