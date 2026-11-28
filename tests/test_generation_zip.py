#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""generation_engine 的 create_zip 行为测试（离线，真实 config 目录 + tmp 输出）。

覆盖 daily/total/single 三条路径共用的 _generate_single_file 打包逻辑：
config.create_zip=True → 在输出目录多落一个同基名 .zip；False → 不落。
"""

import datetime
import os
import zipfile

from src.config_manager import ConfigManager
from src.core.models import GenerationConfig
from src.generation_engine import GenerationEngine

# 复用仓库根 config/（含 campus_default 轨迹 + default_settings）
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _engine():
    cm = ConfigManager(os.path.join(_REPO_ROOT, "config"))
    return GenerationEngine(cm)


def _cfg(tmp, **kw):
    base = dict(
        track_id="campus_default",
        output_dir=os.path.join(tmp, "out"),
        output_format="fit",
        include_track=True,
        apply_correction=False,
        enable_pace_fluctuation=False,
        create_zip=False,
        min_pace=8.0, max_pace=8.0,
        start_time_min="07:00", start_time_max="07:00",
    )
    base.update(kw)
    return GenerationConfig(**base)


def test_single_create_zip(tmp_path):
    eng = _engine()
    cfg = _cfg(str(tmp_path), create_zip=True)
    res = eng.generate_single(datetime.date(2026, 11, 20), 2.0, cfg)
    assert os.path.isfile(res.filepath)
    assert res.zip_path, "zip_path 应被设置"
    assert os.path.isfile(res.zip_path)
    # zip 内应有该 fit 文件
    names = zipfile.ZipFile(res.zip_path).namelist()
    assert os.path.basename(res.filepath) in names


def test_single_no_zip(tmp_path):
    eng = _engine()
    cfg = _cfg(str(tmp_path), create_zip=False)
    res = eng.generate_single(datetime.date(2026, 11, 20), 2.0, cfg)
    assert res.zip_path == ""
    # 输出目录里没有 .zip
    out = os.path.join(str(tmp_path), "out")
    assert not any(f.endswith(".zip") for f in os.listdir(out))


def test_daily_create_zip(tmp_path):
    eng = _engine()
    cfg = _cfg(str(tmp_path), create_zip=True)
    results = eng.generate_daily(
        datetime.date(2026, 11, 20), datetime.date(2026, 11, 20),
        1.0, 3.0, cfg)
    assert results, "daily 应至少一个结果"
    assert all(r.zip_path and os.path.isfile(r.zip_path) for r in results)
