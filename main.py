#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
codex007 - 主程序
用于生成校园跑步数据的运动数据文件（默认 FIT，兼容 TCX）

作者: 猫娘幽浮喵
功能:
1. 根据时间范围和每日公里数范围生成数据文件
2. 根据时间和总公里数生成匹配数据的数据文件
3. 配速、总公里数、跑步开始时间范围可自定义
4. 支持多轨迹和预设模板
"""

import os
import sys
import json
import re
import argparse
import datetime
import logging

# 解决Windows控制台中文乱码问题
# 注：用 reconfigure 原地改编码而非 detach 重建——detach 会使原流
# 进入失效态，PyInstaller frozen 退出期 flush 旧流时将抛
# "underlying buffer has been detached"（源码模式无此问题）
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        # 非标准流环境（被重定向或替换），保持原编码即可
        pass

# 导入自定义模块
from src.paths import get_config_dir
from src.config_manager import ConfigManager
from src.template_manager import TemplateManager
from src.generation_engine import GenerationEngine


def setup_logging(verbose: bool = False):
    """配置日志"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )


def generate_by_daily_range(args, engine: GenerationEngine, template_manager: TemplateManager):
    """根据每日公里数范围生成数据文件"""
    print("=" * 60)
    print("根据每日公里数范围生成数据文件")
    print("=" * 60)

    # 构建配置
    overrides = {
        "min_pace": args.min_pace,
        "max_pace": args.max_pace,
        "start_time_min": args.start_time_min,
        "start_time_max": args.start_time_max,
        "output_dir": args.output_dir,
        "include_track": not args.no_track,
        "apply_correction": not args.no_correction,
        "enable_pace_fluctuation": not args.no_pace_fluctuation,
        "create_zip": args.zip,
    }
    if args.track:
        overrides["track_id"] = args.track
    if args.format:
        overrides["output_format"] = args.format

    config = template_manager.apply_template(
        template_id=args.template,
        overrides=overrides
    )

    # 解析日期
    start_date = datetime.datetime.strptime(args.start_date, "%Y-%m-%d").date()
    end_date = datetime.datetime.strptime(args.end_date, "%Y-%m-%d").date()

    # 生成
    results = engine.generate_daily(start_date, end_date, args.min_km, args.max_km, config)

    print(f"\n任务完成！")
    print(f"生成的文件: {len(results)}个")
    print(f"输出目录: {args.output_dir}")
    print(f"包含轨迹: {'否' if args.no_track else '是'}")

    return [r.filepath for r in results]


def generate_by_total_km(args, engine: GenerationEngine, template_manager: TemplateManager):
    """根据总公里数生成匹配数据的数据文件"""
    print("=" * 60)
    print("根据总公里数生成匹配数据的数据文件")
    print("=" * 60)

    # 构建配置
    overrides = {
        "min_pace": args.min_pace,
        "max_pace": args.max_pace,
        "start_time_min": args.start_time_min,
        "start_time_max": args.start_time_max,
        "output_dir": args.output_dir,
        "include_track": not args.no_track,
        "apply_correction": not args.no_correction,
        "enable_pace_fluctuation": not args.no_pace_fluctuation,
        "create_zip": args.zip,
        "weekend_factor": args.weekend_factor,
        "rest_days_per_week": args.rest_days_per_week,
        "min_daily_km": args.min_daily_km,
        "max_daily_km": args.max_daily_km,
    }
    if args.track:
        overrides["track_id"] = args.track
    if args.format:
        overrides["output_format"] = args.format

    config = template_manager.apply_template(
        template_id=args.template,
        overrides=overrides
    )

    # 解析日期
    start_date = datetime.datetime.strptime(args.start_date, "%Y-%m-%d").date()
    end_date = datetime.datetime.strptime(args.end_date, "%Y-%m-%d").date()

    # 生成
    results = engine.generate_total(start_date, end_date, args.total_km, config)

    # 打印计划摘要
    planner_results = engine.generate_total.__self__
    print(f"\n跑步计划摘要:")
    print(f"  目标总距离: {args.total_km} 公里")
    print(f"  时间范围: {args.start_date} 至 {args.end_date}")

    print(f"\n任务完成！")
    print(f"生成的文件: {len(results)}个")
    print(f"输出目录: {args.output_dir}")
    print(f"包含轨迹: {'否' if args.no_track else '是'}")

    return [r.filepath for r in results]


def generate_single_file(args, engine: GenerationEngine, template_manager: TemplateManager):
    """生成单个数据文件"""
    print("=" * 60)
    print("生成单个数据文件")
    print("=" * 60)

    # 构建配置
    overrides = {
        "output_dir": args.output_dir,
        "include_track": not args.no_track,
        "apply_correction": not args.no_correction,
        "enable_pace_fluctuation": not args.no_pace_fluctuation,
        "create_zip": args.zip,
    }
    if args.track:
        overrides["track_id"] = args.track
    if args.format:
        overrides["output_format"] = args.format
    if args.pace:
        # 单文件模式使用固定配速
        overrides["min_pace"] = args.pace
        overrides["max_pace"] = args.pace

    # 单文件模式使用固定开始时间
    overrides["start_time_min"] = args.start_time
    overrides["start_time_max"] = args.start_time

    config = template_manager.apply_template(
        template_id=args.template,
        overrides=overrides
    )

    # 解析日期
    date = datetime.datetime.strptime(args.date, "%Y-%m-%d").date()

    # 生成
    result = engine.generate_single(date, args.distance, config)

    print(f"\n任务完成！")
    print(f"生成的文件: {os.path.basename(result.filepath)}")
    print(f"输出目录: {args.output_dir}")
    print(f"包含轨迹: {'否' if args.no_track else '是'}")

    return [result.filepath]


def run_brush(args, engine: GenerationEngine, template_manager: TemplateManager):
    """生成一条轨迹并对其跑「刷入」自检（默认 dry-run，不发写请求）。

    需要 13 个以上依赖（requests / cryptography / opencv-python-headless / numpy）；
    缺失时给出提示并退出，不影响普通生成命令。
    """
    try:
        from src.submit import SubmitFlow
        from src.core.models import GeoPoint
    except Exception as e:  # noqa: BLE001
        print("刷入自检不可用（缺少 submit 依赖）: %s" % e)
        print("安装: pip install requests cryptography numpy opencv-python-headless")
        return

    print("=" * 60)
    print("codex007 · 刷入自检（运动世界校园）" + ("  [提交已开启]" if args.do_submit else "  [dry-run，不发写请求]"))
    print("=" * 60)

    # 构建生成配置（复用 single 的逻辑）
    overrides = {
        "output_dir": "output",
        "include_track": True,
        "apply_correction": False,
        "enable_pace_fluctuation": True,
        "create_zip": False,
    }
    if args.track:
        overrides["track_id"] = args.track
    if args.pace:
        overrides["min_pace"] = args.pace
        overrides["max_pace"] = args.pace
    config = template_manager.apply_template(template_id=args.template, overrides=overrides)

    date = datetime.datetime.strptime(args.date, "%Y-%m-%d").date()

    flow = SubmitFlow(uid=args.uid, allow_submit=args.do_submit)
    # 可选登录：拉四道在线门（只读）；缺凭据则各门降级为「接口不可用」
    if args.login_phone and args.password:
        from src.submit import platform_login
        from src.submit.login import _password_login
        try:
            sess = platform_login(flow.client, args.login_phone, args.password, log=print)
            flow.client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))
            print("已登录 uid=%s unid=%s" % (sess["uid"], sess.get("unid")))
        except Exception as e:  # noqa: BLE001
            print("登录失败，各在线门降级为不可用: %s" % e)

    # 参考数据选择（只读）：决定本次生成是否锚定账号本人的历史步频。
    anchor_spm, anchor_desc = _select_reference(flow, args)
    print("参考: %s" % anchor_desc)

    # 生成轨迹（不写文件，只取点位 + 总时长/配速/步数），注入参考锚点
    result = _build_track_for_check(args, engine, template_manager, config, date,
                                    cadence_anchor_spm=anchor_spm)
    if result is None:
        print("无法生成轨迹，自检中止。")
        return
    points, total_dist, total_time, total_steps, start_ms, speed_buckets, step_buckets = result

    print("轨迹: %d 点 / %.1f m / %d s / %d 步" % (len(points), total_dist, total_time, total_steps))

    res = flow.run(points, total_time, total_dist, total_steps,
                   start_ms, start_ms + total_time * 1000,
                   checkpoints=[], expected_interval_sec=5.0,
                   pace_range=(4.0, 10.0), step_range=(60, 250),
                   speed_buckets=speed_buckets, step_buckets=step_buckets)
    print("-" * 60)
    print(res.message)
    if res.blocked_reason:
        print("拦截原因: %s" % res.blocked_reason)


def _select_reference(flow, args):
    """按 --ref 选参考锚点，返回 (anchor_spm 或 None, 描述)。

    默认 auto：自动选最近 N 条「达标」记录；none：不参考；
    给定 rrid 列表（逗号分隔）：手动挑（可挑真实跑的，也可不挑之前刷的达标数据）。
    任何接口不可用都安全回退 None（不阻塞生成）。
    """
    from src.submit import reference
    mode = (args.ref or "auto").strip()
    if mode == "none":
        return None, "不参考（纯 stride+OU 模型）"
    try:
        if mode == "auto":
            anchor = reference.auto_reference(flow.client, max_count=args.ref_count, log=print)
        else:
            rrids = [int(x) for x in re.split(r"[,\s]+", mode) if x.strip().isdigit()]
            if not rrids:
                print("[ref] 无法解析 rrid 列表: %s（应为逗号分隔数字），回退自动参考" % mode)
                anchor = reference.auto_reference(flow.client, max_count=args.ref_count, log=print)
            else:
                anchor = reference.manual_reference(flow.client, rrids, log=print)
        if not anchor.active:
            return None, "无可用参考记录（回退纯模型）"
        return anchor.avg_step_freq, anchor.summary()
    except Exception as e:  # noqa: BLE001 - 参考失败不阻塞
        print("[ref] 参考选择失败，回退纯模型: %s" % e)
        return None, "参考不可用（回退纯模型）"


def _build_track_for_check(args, engine, template_manager, config, date,
                           cadence_anchor_spm=None):
    """生成轨迹点位并返回 (points, total_dist, total_time, total_steps, start_ms,
    speed_buckets, step_buckets)。桶用步频拟人化模型的逐点步频/速度按 10s 聚合。"""
    from src.core.models import GeoPoint
    from src.core.track_analyzer import TrackAnalyzer
    from src.core.track_generator import TrackGenerator

    track_def = engine._config_manager.load_track(config.track_id)
    analyzer = TrackAnalyzer(track_def.base_coordinates)
    analysis = analyzer.analyze_track()
    gen = TrackGenerator(track_analysis=analysis, analyzer=analyzer,
                         cadence_anchor_spm=cadence_anchor_spm)

    distance_m = args.distance * 1000.0
    pace = args.pace or config.min_pace
    duration = int(distance_m / 1000.0 * pace * 60.0)

    start_time = datetime.datetime.strptime(args.date + " 07:00", "%Y-%m-%d %H:%M").replace(tzinfo=None)
    start_ms = int(start_time.timestamp() * 1000)

    # 平滑轨迹 → TCX 点位（带步频/速度）。generate_smooth_track 按 km 生成
    track_points = gen.generate_smooth_track(target_distance_km=args.distance, points_per_km=100)
    tcx_pts = gen.generate_tcx_trackpoints(
        track_points, start_time, float(duration),
        base_pace_min_per_km=pace, enable_pace_fluctuation=True, enable_cadence=True)

    # GeoPoint(lat,lon) + 按时间均匀布点 → (lat, lon, time_ms) 三元组
    n = len(tcx_pts)
    # 首末点必须精确落在报文边界（TRACK_START/TRACK_STOP 硬判），
    # 用最大余数法把总时长分配到各段，ΣΔt 精确等于 total_time。
    stop_ms = start_ms + duration * 1000
    if n <= 1:
        points = [(tp.latitude, tp.longitude, start_ms) for tp in tcx_pts]
    else:
        total_ms = stop_ms - start_ms
        base, rem = divmod(total_ms, n - 1)
        times = [start_ms + i * base + min(i, rem) for i in range(n - 1)] + [stop_ms]
        points = [(tp.latitude, tp.longitude, times[i]) for i, tp in enumerate(tcx_pts)]
    total_steps = int(duration * 2.5)  # 约 150 步/分
    # 报文的 totalDis 用轨迹实测里程（折线长），否则 DIST_MISMATCH 会拦下
    from src.submit.selfcheck import path_length_m
    measured = int(round(path_length_m(points)))

    # 10s 速度/步数桶：用逐点步频（cadence 拟人化模型）与速度按 10s 聚合，
    # 使提交体 speedPerTenSec / stepsPerTenSec 与 totalSteps 一致。
    # 10s 速度/步数桶：用逐点步频（cadence 拟人化模型）与速度按 10s 聚合。
    # run_cadence 是单脚 spm；总步频=×2；桶步数=总步频·(10/60)，与 totalSteps 一致。
    n_buckets = max(duration // 10, 1)
    n_pts = len(tcx_pts)
    spm_total = [(tp.run_cadence or 0) * 2 for tp in tcx_pts]  # 总步频 spm
    spd = [tp.speed or 0.0 for tp in tcx_pts]
    pts_per_bucket = max(n_pts // n_buckets, 1)
    speed_buckets, step_buckets = [], []
    for bi in range(n_buckets):
        lo = bi * pts_per_bucket
        hi = min(lo + pts_per_bucket, n_pts)
        seg = range(lo, hi) if hi > lo else range(0, 0)
        v_vals = [spd[i] for i in seg]
        v_avg = (sum(v_vals) / len(v_vals)) if v_vals else 0.0
        cad_vals = [spm_total[i] for i in seg]
        cad_avg = (sum(cad_vals) / len(cad_vals)) if cad_vals else 0.0
        # 桶位移 = v_avg·10s；桶步数 = 总步频·(10/60)
        # begin_time/end_time 用 ms（对齐协议 beginTime/endTime；selfcheck 按 /1000 取秒）
        speed_buckets.append({"distance": round(v_avg * 10.0, 2),
                              "begin_time": bi * 10 * 1000, "end_time": (bi * 10 + 10) * 1000})
        step_buckets.append({"steps_num": int(round(cad_avg * 10.0 / 60.0)),
                              "begin_time": bi * 10 * 1000, "end_time": (bi * 10 + 10) * 1000})
    # 步频驱动总步数（替代固定 2.5）：与桶和一致
    total_steps = sum(b["steps_num"] for b in step_buckets)
    return points, measured, duration, total_steps, start_ms, speed_buckets, step_buckets


def list_tracks(config_manager: ConfigManager):
    """列出所有可用轨迹"""
    print("可用轨迹:")
    for track_id in config_manager.list_tracks():
        try:
            track = config_manager.load_track(track_id)
            print(f"  {track_id}: {track.name} - {track.description}")
        except Exception as e:
            print(f"  {track_id}: [加载失败] {e}")


def list_templates(template_manager: TemplateManager):
    """列出所有可用模板"""
    print("可用模板:")
    for tmpl in template_manager.list_available():
        print(f"  {tmpl['id']}: {tmpl['name']} - {tmpl['description']}")


def manage_amap_key(args):
    """管理高德地图 Key 配置"""
    config_dir = get_config_dir()
    key_file = os.path.join(config_dir, "amap_key.json")

    # --show: 显示当前配置
    if args.show:
        if not os.path.isfile(key_file):
            print("当前未配置高德 Key")
            return
        try:
            with open(key_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            print(f"Key:          {data.get('key', '(未设置)')}")
            print(f"安全密钥:     {data.get('securityJsCode', '(未设置)')}")
        except (json.JSONDecodeError, OSError) as e:
            print(f"读取配置失败: {e}")
        return

    # --clear: 清除配置
    if args.clear:
        if os.path.isfile(key_file):
            try:
                os.remove(key_file)
                print("已清除高德 Key 配置")
            except OSError as e:
                print(f"清除失败: {e}")
        else:
            print("当前未配置高德 Key，无需清除")
        return

    # --key 传参或交互式输入
    key = args.key
    scode = args.security_code

    if not key:
        # 未指定 --key 时进入交互模式（忽略单独传入的 --security-code）
        print("请输入高德地图 API 配置（申请教程见 docs/amap_key_guide.md）")
        key = input("Key: ").strip()
        if not key:
            print("Key 不能为空，已取消")
            return
        scode_input = input("安全密钥 (securityJsCode，可留空): ").strip()
        scode = scode_input or ""

    if not scode:
        scode = ""

    # 保存配置
    try:
        os.makedirs(config_dir, exist_ok=True)
        with open(key_file, "w", encoding="utf-8") as f:
            json.dump({"key": key, "securityJsCode": scode}, f, ensure_ascii=False, indent=2)
        print(f"高德 Key 配置已保存到 {key_file}")
    except OSError as e:
        print(f"保存失败: {e}")



# ---------------------------------------------------------------------------
# 只读观察命令（对齐 Neko cli/cmds.rs）：records / record-info / semester /
# cheat / rank。全部走「读」接口，输出先过 textlog.redact_json 脱敏；
# 接口不可用安全降级（空/提示），不影响其他命令。
# ---------------------------------------------------------------------------

def _make_observe_client(phone: str, password: str):
    """构造已登录的协议 Client（设备指纹按登录手机号隔离持久化）。
    登录失败 → 打印原因并返回 (None, None)。"""
    from src.submit import (Client, DeviceProfile, platform_login)
    try:
        client = Client(DeviceProfile(scope=phone))
        client.with_credentials(uid=phone)
        sess = platform_login(client, phone, password, log=print)
        client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))
        return client, str(sess["uid"])
    except Exception as e:  # noqa: BLE001
        print("登录失败，无法查询: %s" % e)
        return None, None


def _fmt_hms(ms) -> str:
    """毫秒时间戳 → 本地 'YYYY-MM-DD HH:MM:SS'；非法 → ''。"""
    try:
        return datetime.datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return ""


def _fmt_pace(total_dis: float, total_time: int) -> str:
    """配速 分:秒/公里。"""
    if total_dis > 0 and total_time > 0:
        p = total_time / (total_dis / 1000.0)
        return "%d:%02d" % (p // 60, int(p) % 60)
    return "-"


def _fmt_dur(total_time: int) -> str:
    return "%d:%02d:%02d" % (total_time // 3600, (total_time % 3600) // 60, total_time % 60)


def run_records(args) -> int:
    """记录列表（供挑 --ref 用）。"""
    from src.submit import records
    client, _ = _make_observe_client(args.login, args.password)
    if client is None:
        return 1
    rows = records.fetch_records(client, log=print)
    if not rows:
        print("（记录列表为空或接口不可用）")
        return 0
    print("%-16s %8s %8s %6s %6s %4s  rrid" % ("时间", "距离m", "时长", "配速", "步频", "达标"))
    for r in rows:
        t = _fmt_hms(r.start_time)[5:] if r.start_time else "-"
        print("%-16s %8.0f %8s %6s %6d %4s  %d" % (
            t, r.total_dis, _fmt_dur(r.total_time), _fmt_pace(r.total_dis, r.total_time),
            r.avg_step_freq, "是" if r.complete else "否", r.rrid))
    print("提示: 记录不可用时 --ref 自动参考会回退纯模型，不会报错。")
    return 0


def run_record_info(args) -> int:
    """单条详情：全字段 + reasonList 达标判定逐项 √/×（脱敏回显）。"""
    from src.submit import records, textlog
    client, _ = _make_observe_client(args.login, args.password)
    if client is None:
        return 1
    d = records.fetch_detail(client, args.rrid, log=print)
    if not d:
        print("（详情为空或接口不可用）")
        return 0
    safe = textlog.redact_json(d)
    print("距离 %.0f m / 有效里程 %s m" % (safe.get("totalDis", 0), safe.get("validDis", "-")))
    print("时长 %s / 卡路里 %s / 功率 %s / 步数 %s / 步频 %s" % (
        _fmt_dur(int(safe.get("totalTime", 0) or 0)), safe.get("calorie", "-"),
        safe.get("avgPower", "-"), safe.get("totalSteps", "-"), safe.get("avgStepFreq", "-")))
    print("爬升 %s / 配速区间 %s~%s / 地址 %s / 状态 %s" % (
        safe.get("totalAscent", "-"), safe.get("speedBottom", "-"),
        safe.get("speedTop", "-"), safe.get("address", "-"), safe.get("statusInfo", "-")))
    print("开始 %s / 结束 %s / rrid %s / uuid %s" % (
        _fmt_hms(safe.get("startTime")), _fmt_hms(safe.get("endTime")),
        safe.get("rrid"), safe.get("uuid", "")))
    reasons = safe.get("reasonList")
    if reasons:
        print("达标判定:")
        for item in reasons:
            mark = "√" if item.get("complete") else "×"
            print("  %s %s" % (mark, item.get("reason", "")))
    return 0


def run_semester(args) -> int:
    """学期完成度。"""
    from src.submit import observe
    client, _ = _make_observe_client(args.login, args.password)
    if client is None:
        return 1
    s = observe.fetch_semester(client, log=print)
    if not s:
        print("（学期数据不可用）")
        return 0
    print("学期：%s  有效次数：%d/%d  有效里程：%.2f km（总 %.2f km）" % (
        s.get("sname", "?"), s.get("semesterValidCount", 0), s.get("semesterCount", 0),
        s.get("semesterValidDis", 0) / 1000.0, s.get("semesterDis", 0) / 1000.0))
    personal = s.get("personal")
    if personal:
        print("个人完成度：%s" % json.dumps(personal, ensure_ascii=False, default=str)[:400])
    return 0


def run_cheat(args) -> int:
    """违规通报名单自查（只读）。"""
    from src.submit import gates
    client, _ = _make_observe_client(args.login, args.password)
    if client is None:
        return 1
    clean, reason = gates.check_cheatlist(client, client.creds.unid or 0, log=print)
    if clean is None:
        print("（自查接口不可用，无法判定）")
        return 0
    if clean:
        print("自查：干净（self=null）")
    else:
        print("已被标记：%s" % (reason or "（无原因）"))
    return 0


def run_rank(args) -> int:
    """排行榜（main/history/indoor，只读）。"""
    from src.submit import observe
    client, _ = _make_observe_client(args.login, args.password)
    if client is None:
        return 1
    rows = observe.fetch_rank(client, kind=args.rank_kind, rtype=args.rank_type,
                              sort=args.rank_sort, gender=args.rank_gender,
                              date=args.rank_date or "", log=print)
    if not rows:
        print("（排行榜为空或接口不可用）")
        return 0
    for r in rows:
        print("%4d  %-20s  %8.2f km" % (r["sort"], r["name"][:20], r["length"] / 1000.0))
    return 0


def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='codex007')
    # 全局选项
    parser.add_argument('--list-tracks', action='store_true', help='列出所有可用轨迹')
    parser.add_argument('--list-templates', action='store_true', help='列出所有可用模板')
    parser.add_argument('--track', help='指定轨迹ID（默认: campus_default）')
    parser.add_argument('--template', help='指定预设模板')
    parser.add_argument('--verbose', '-v', action='store_true', help='显示详细日志')

    subparsers = parser.add_subparsers(dest='command', help='可用命令')

    # 每日公里数范围生成命令
    daily_parser = subparsers.add_parser('daily', help='根据每日公里数范围生成数据文件')
    daily_parser.add_argument('--start-date', required=True, help='开始日期 (YYYY-MM-DD)')
    daily_parser.add_argument('--end-date', required=True, help='结束日期 (YYYY-MM-DD)')
    daily_parser.add_argument('--min-km', type=float, required=True, help='最低公里数（周内基准）')
    daily_parser.add_argument('--max-km', type=float, required=True, help='最高公里数（周内基准）')
    daily_parser.add_argument('--min-pace', type=float, default=7.0, help='最快配速（分钟/公里） (默认: 7.0)')
    daily_parser.add_argument('--max-pace', type=float, default=8.0, help='最慢配速（分钟/公里） (默认: 8.0)')
    daily_parser.add_argument('--start-time-min', default='06:00', help='最早开始时间 (HH:MM) (默认: 06:00)')
    daily_parser.add_argument('--start-time-max', default='08:00', help='最晚开始时间 (HH:MM) (默认: 08:00)')
    daily_parser.add_argument('--output-dir', default='output', help='输出目录 (默认: output)')
    daily_parser.add_argument('--no-track', action='store_true', help='不生成轨迹点')
    daily_parser.add_argument('--no-correction', action='store_true', help='不应用坐标修正')
    daily_parser.add_argument('--no-pace-fluctuation', action='store_true', help='不应用配速波动')
    daily_parser.add_argument('--format', choices=['tcx', 'fit'], help='输出文件格式 (默认: fit，Keep 导入请用 fit)')
    daily_parser.add_argument('--zip', action='store_true', help='将生成的文件打包成ZIP压缩包')
    daily_parser.add_argument('--track', help='指定轨迹ID')
    daily_parser.add_argument('--template', help='指定预设模板')

    # 总公里数生成命令
    total_parser = subparsers.add_parser('total', help='根据总公里数生成匹配数据的数据文件')
    total_parser.add_argument('--start-date', required=True, help='开始日期 (YYYY-MM-DD)')
    total_parser.add_argument('--end-date', required=True, help='结束日期 (YYYY-MM-DD)')
    total_parser.add_argument('--total-km', type=float, required=True, help='总公里数')
    total_parser.add_argument('--min-daily-km', type=float, default=2.0, help='每日最低公里数 (默认: 2.0)')
    total_parser.add_argument('--max-daily-km', type=float, default=8.0, help='每日最高公里数 (默认: 8.0)')
    total_parser.add_argument('--weekend-factor', type=float, default=1.5, help='周末距离是周内的倍数 (默认: 1.5)')
    total_parser.add_argument('--rest-days-per-week', type=int, default=1, help='每周休息天数 (默认: 1)')
    total_parser.add_argument('--min-pace', type=float, default=7.0, help='最快配速（分钟/公里） (默认: 7.0)')
    total_parser.add_argument('--max-pace', type=float, default=8.0, help='最慢配速（分钟/公里） (默认: 8.0)')
    total_parser.add_argument('--start-time-min', default='06:00', help='最早开始时间 (HH:MM) (默认: 06:00)')
    total_parser.add_argument('--start-time-max', default='08:00', help='最晚开始时间 (HH:MM) (默认: 08:00)')
    total_parser.add_argument('--output-dir', default='output', help='输出目录 (默认: output)')
    total_parser.add_argument('--no-track', action='store_true', help='不生成轨迹点')
    total_parser.add_argument('--no-correction', action='store_true', help='不应用坐标修正')
    total_parser.add_argument('--no-pace-fluctuation', action='store_true', help='不应用配速波动')
    total_parser.add_argument('--format', choices=['tcx', 'fit'], help='输出文件格式 (默认: fit，Keep 导入请用 fit)')
    total_parser.add_argument('--zip', action='store_true', help='将生成的文件打包成ZIP压缩包')
    total_parser.add_argument('--track', help='指定轨迹ID')
    total_parser.add_argument('--template', help='指定预设模板')

    # 单个文件生成命令
    single_parser = subparsers.add_parser('single', help='生成单个数据文件')
    single_parser.add_argument('--date', required=True, help='日期 (YYYY-MM-DD)')
    single_parser.add_argument('--distance', type=float, required=True, help='距离（公里）')
    single_parser.add_argument('--pace', type=float, help='配速（分钟/公里），如果不指定则随机生成')
    single_parser.add_argument('--start-time', default='07:00', help='开始时间 (HH:MM) (默认: 07:00)')
    single_parser.add_argument('--output-dir', default='output', help='输出目录 (默认: output)')
    single_parser.add_argument('--no-track', action='store_true', help='不生成轨迹点')
    single_parser.add_argument('--no-correction', action='store_true', help='不应用坐标修正')
    single_parser.add_argument('--no-pace-fluctuation', action='store_true', help='不应用配速波动')
    single_parser.add_argument('--format', choices=['tcx', 'fit'], help='输出文件格式 (默认: fit，Keep 导入请用 fit)')
    single_parser.add_argument('--zip', action='store_true', help='将生成的文件打包成ZIP压缩包')
    single_parser.add_argument('--track', help='指定轨迹ID')
    single_parser.add_argument('--template', help='指定预设模板')

    # 高德 Key 管理命令
    key_parser = subparsers.add_parser('set-key', help='管理高德地图 API Key 配置')
    key_parser.add_argument('--key', help='高德 JS API Key')
    key_parser.add_argument('--security-code', help='高德安全密钥 (securityJsCode)')
    key_parser.add_argument('--show', action='store_true', help='显示当前保存的 Key 配置')
    key_parser.add_argument('--clear', action='store_true', help='清除保存的 Key 配置')

    # 刷入自检命令（运动世界校园，默认 dry-run）
    brush_parser = subparsers.add_parser('brush', help='对生成轨迹跑刷入自检（默认 dry-run，不发写请求）')
    brush_parser.add_argument('--date', required=True, help='日期 (YYYY-MM-DD)')
    brush_parser.add_argument('--distance', type=float, required=True, help='距离（公里）')
    brush_parser.add_argument('--pace', type=float, help='配速（分钟/公里）')
    brush_parser.add_argument('--uid', required=True, help='目标账号手机号（设备指纹按此隔离）')
    brush_parser.add_argument('--track', help='指定轨迹ID')
    brush_parser.add_argument('--template', help='指定预设模板')
    brush_parser.add_argument('--submit', dest='do_submit', action='store_true',
                              help='真正提交到平台（高风险，默认关；开启前请确认账号与合规）')
    brush_parser.add_argument('--weight', type=float, default=68.0, help='体重（kg），用于卡路里/功率')
    brush_parser.add_argument('--address', default='', help='提交 body 的 address 字段（城市名）')
    brush_parser.add_argument('--login', dest='login_phone', help='登录手机号（配合 --password 拉在线门）')
    brush_parser.add_argument('--password', help='登录密码（与 --login 配对）')
    brush_parser.add_argument('--ref', default='auto',
                              help='参考数据模式: auto=自动选最近达标记录(默认), '
                                   'none=不参考(纯模型), 或 rrid 列表(逗号分隔)手动选')
    brush_parser.add_argument('--ref-count', type=int, default=3,
                              help='auto/手动模式下取几条参考记录（默认 3）')

    # 只读观察命令（对齐 Neko）：records / record-info / semester / cheat / rank
    obs_parser = subparsers.add_parser('records', help='拉取跑步记录列表（只读，供挑 --ref）')
    obs_parser.add_argument('--login', required=True, help='登录手机号')
    obs_parser.add_argument('--password', required=True, help='登录密码')

    info_parser = subparsers.add_parser('record-info', help='单条记录详情 + 达标判定 √/×（只读）')
    info_parser.add_argument('--rrid', type=int, required=True, help='记录 rrid')
    info_parser.add_argument('--login', required=True, help='登录手机号')
    info_parser.add_argument('--password', required=True, help='登录密码')

    sem_parser = subparsers.add_parser('semester', help='学期完成度（只读）')
    sem_parser.add_argument('--login', required=True, help='登录手机号')
    sem_parser.add_argument('--password', required=True, help='登录密码')

    cheat_parser = subparsers.add_parser('cheat', help='违规通报名单自查（只读）')
    cheat_parser.add_argument('--login', required=True, help='登录手机号')
    cheat_parser.add_argument('--password', required=True, help='登录密码')

    rank_parser = subparsers.add_parser('rank', help='排行榜 main/history/indoor（只读）')
    rank_parser.add_argument('--kind', dest='rank_kind', default='main',
                             choices=['main', 'history', 'indoor'], help='榜类型（默认 main）')
    rank_parser.add_argument('--type', dest='rank_type', type=int, default=1,
                             help='main:1个人 2班级 3院系（默认 1）')
    rank_parser.add_argument('--sort', dest='rank_sort', type=int, default=1,
                             help='1日 2月（默认 1）')
    rank_parser.add_argument('--gender', dest='rank_gender', type=int, default=1,
                             help='1男 2女 0全部（默认 1）')
    rank_parser.add_argument('--date', dest='rank_date', default='',
                             help='指定日期 YYYY-MM-DD（main，可空）')
    rank_parser.add_argument('--login', required=True, help='登录手机号')
    rank_parser.add_argument('--password', required=True, help='登录密码')

    args = parser.parse_args()

    # 设置日志
    setup_logging(args.verbose)

    # 初始化管理器
    config_manager = ConfigManager(get_config_dir())
    template_manager = TemplateManager(config_manager)
    engine = GenerationEngine(config_manager)

    # 处理列表命令
    if args.list_tracks:
        list_tracks(config_manager)
        return

    if args.list_templates:
        list_templates(template_manager)
        return

    # 执行生成命令
    if args.command == 'daily':
        generate_by_daily_range(args, engine, template_manager)
    elif args.command == 'total':
        generate_by_total_km(args, engine, template_manager)
    elif args.command == 'single':
        generate_single_file(args, engine, template_manager)
    elif args.command == 'set-key':
        manage_amap_key(args)
    elif args.command == 'brush':
        run_brush(args, engine, template_manager)
    elif args.command == 'records':
        sys.exit(run_records(args))
    elif args.command == 'record-info':
        sys.exit(run_record_info(args))
    elif args.command == 'semester':
        sys.exit(run_semester(args))
    elif args.command == 'cheat':
        sys.exit(run_cheat(args))
    elif args.command == 'rank':
        sys.exit(run_rank(args))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
