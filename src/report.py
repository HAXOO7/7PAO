#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地完整报告（生成后即可看，无需上传平台）。

从 ExportData 算出对齐官方记录页的字段：总信息（距离/时长/卡路里/配速/
步频/爬升/配速区间）+ 阶段配速（每 10s 桶）+ 逐点步频/速度曲线。
输出 HTML（暗色主题），浏览器直接打开对照官方。

核心目的：之前「生成完只能看 日期/距离/配速/时长/卡路里，详细要上传后
才看得到」的弊端，现在生成完就地出全量报告，能直接核对数据是否符合。
"""

import html
import math
import os
from datetime import datetime
from typing import List

from src.core.models import ExportData


def pace_str(min_per_km: float) -> str:
    if min_per_km <= 0:
        return "-"
    return "%d:%02d" % (int(min_per_km), int(round((min_per_km - int(min_per_km)) * 60)))


def dur_str(sec: float) -> str:
    sec = int(sec or 0)
    return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)


def seg_time_str(sec: float) -> str:
    """官方「分段用时/累计用时」口径：M:SS（如 7:03 / 34:27），不显示 0 小时位。"""
    sec = int(sec or 0)
    return "%d:%02d" % (sec // 60, sec % 60)


def total_ascent(trackpoints) -> int:
    """累计爬升（米）：相邻点海拔上升累加，下降不计。"""
    up = 0
    prev = None
    for tp in trackpoints:
        a = tp.altitude or 0
        if prev is not None and a > prev:
            up += int(a - prev)
        prev = a
    return up


def compute_report(data: ExportData, distance_km: float = None,
                   calories: int = None, weight: float = 68.0) -> dict:
    """从 ExportData 算全量报告字段。卡路里/功率用官方公式（与提交体同口径）。"""
    tps = data.trackpoints or []
    total_time = data.duration_seconds or 0
    km = data.distance_km if distance_km is None else distance_km
    # 卡路里/功率：优先官方公式（与 submit 提交体一致，平台显示的就是这个值），
    # 与简单估算不同——避免报告与平台对不上。
    from src.submit.submit_body import official_kcal, avg_power
    off_cal = official_kcal(weight, int(total_time), km * 1000.0)
    off_pow = avg_power(weight, km * 1000.0, int(total_time))
    cal = calories if calories is not None else data.calories

    pace = (total_time / 60.0) / km if km > 0 else 0.0
    # 步频/步数对齐 submit 提交体口径（submit_body.py）：
    #   total_steps  = 平均总步频(双脚 spm) × 时长(min)
    #   avgStepFreq  = total_steps / total_time × 60（每分钟总步数，对齐官方 avgStepFreq）
    # 逐点 run_cadence 是单脚 spm，总步频 = ×2。
    avg_single = (sum(tp.run_cadence or 0 for tp in tps) / len(tps)) if tps else 0.0
    total_cadence = int(round(avg_single * 2))
    total_steps = int(round(total_time / 60.0 * total_cadence)) if (total_time > 0 and total_cadence) else 0
    avg_step_freq = max(1, int(round(total_steps / total_time * 60.0))) if total_time > 0 else 0
    ascent = total_ascent(tps)

    # 速度区间（对齐 Neko 官方 speedBottom/speedTop，单位 m/s）：
    # 取逐点速度的 min~max（过滤 0，避免转弯/起步哨兵值）。
    speeds = [tp.speed or 0 for tp in tps]
    valid_speeds = [s for s in speeds if s > 0.5]
    speed_bottom = round(min(valid_speeds), 2) if valid_speeds else 0.0
    speed_top = round(max(valid_speeds), 2) if valid_speeds else 0.0

    # ── 官方「分段数据」：每 1 公里一行（配速/海拔/步频），外加 分段配速区间 + 分段爬升 ──
    # 对齐运动世界官方记录页口径（见用户截图：分段 | 配速 | 海拔 | 步频，每行 1km）。
    # 用逐点累计距离切公里边界；配速=60/该km平均速度，海拔=该km均值，步频=该km总步频。
    per_km: List[dict] = []
    n = len(tps)
    if n and km > 0:
        full_km = int(km)
        paces = []
        _full_paces = []
        # 逐点时间戳（解析 ISO 时间）→ 用于算真实分段/累计用时（随配速起伏，而非恒 1000s）
        def _pt_sec(idx):
            t = tps[idx].time or ""
            try:
                _dt = datetime.fromisoformat(t.replace("Z", ""))
                return _dt.timestamp()
            except Exception:
                return None
        _t0 = _pt_sec(0) or 0.0
        def _sec_at(idx):
            s = _pt_sec(idx)
            return (s - _t0) if s is not None else 0.0
        # 每公里实际结束用时（秒）：取该段最后一个点的时间戳
        def _km_end_sec(kidx):
            hi_m = (kidx + 1) * 1000
            idxs = [i for i in range(n)
                    if (tps[i].distance_meters or 0) < hi_m]
            return _sec_at(idxs[-1]) if idxs else (kidx + 1) * 1000.0
        for kidx in range(full_km + 1):
            # 尾段（🚀 零头行）只在“有零头”时才出：距离非整数公里时 km-full_km>0；
            # 整公里（如 5.0）不产生 0.00km 的空尾行。
            if kidx == full_km and (km - full_km) <= 1e-6:
                continue
            lo_m = kidx * 1000
            hi_m = (kidx + 1) * 1000
            seg_idx = [i for i in range(n)
                       if (tps[i].distance_meters or 0) >= lo_m and (tps[i].distance_meters or 0) < hi_m]
            if not seg_idx:
                seg_idx = [i for i in range(n) if (tps[i].distance_meters or 0) == lo_m]
            if not seg_idx:
                continue
            seg_spd = [tps[i].speed or 0 for i in seg_idx]
            seg_alt = [tps[i].altitude or 0 for i in seg_idx]
            seg_cad = [tps[i].run_cadence or 0 for i in seg_idx]
            # 官方「每公里数据」列口径：分段用时 + 累计用时（min:ss，随配速起伏，非恒 1000s）
            cum_time_s = _km_end_sec(kidx)
            seg_time_s = cum_time_s - (_km_end_sec(kidx - 1) if kidx > 0 else 0.0)
            # 关键：分段配速用“实际分段用时/公里”反推（与总配速同口径，避免逐点 speed
            # 字段被波动拉偏导致 32'/km 与总配速 9'/km 对不上）；零头行距离=km-full_km。
            seg_km = km - full_km if kidx == full_km else 1.0
            if seg_time_s > 0 and seg_km > 0:
                seg_pace = (seg_time_s / 60.0) / seg_km
            else:
                seg_pace = 0.0
            paces.append(seg_pace)
            if kidx < full_km:
                _full_paces.append(seg_pace)
            per_km.append({
                "idx": kidx + 1,
                "km": round(km - kidx, 2),
                "km_str": ("%.2f" % (km - kidx)) if kidx == full_km else "1.00",
                "seg_time_str": seg_time_str(seg_time_s),
                "cum_time_str": seg_time_str(cum_time_s),
                "pace": round(seg_pace, 2),
                "pace_str": pace_str(seg_pace),
                "pace_official": "%d'%02d\"" % (int(seg_pace), int(round((seg_pace - int(seg_pace)) * 60))) if seg_pace > 0 else "-",
                "altitude": int(round(sum(seg_alt) / len(seg_alt))) if seg_alt else 0,
                "cadence": int(round(sum(seg_cad) / len(seg_cad) * 2)) if seg_cad else 0,
                "speed_bottom": round(min(seg_spd), 2) if seg_spd else 0,
                "speed_top": round(max(seg_spd), 2) if seg_spd else 0,
            })
        # 分段配速区间：只算完整公里（排除 🚀 零头行），用官方 X'XX" 单引号口径
        _rng = _full_paces if _full_paces else paces
        p_lo = min(_rng) if _rng else 0.0
        p_hi = max(_rng) if _rng else 0.0
        def _off(p):
            return ("%d'%02d\"" % (int(p), int(round((p - int(p)) * 60)))) if p > 0 else "-"
        pace_range_str = "%s ~ %s /km" % (_off(p_lo), _off(p_hi))
        # 分段爬升：每公里累计爬升（与总爬升同口径，分段展示）
        seg_ascent_list = []
        for kidx in range(full_km):
            lo_m = kidx * 1000
            hi_m = (kidx + 1) * 1000
            seg_idx = [i for i in range(n)
                       if (tps[i].distance_meters or 0) >= lo_m and (tps[i].distance_meters or 0) < hi_m]
            up = 0
            for a in range(1, len(seg_idx)):
                a0, a1 = (tps[seg_idx[a-1]].altitude or 0), (tps[seg_idx[a]].altitude or 0)
                if a1 > a0:
                    up += int(a1 - a0)
            seg_ascent_list.append(up)
        # 分段爬升规整展示：每公里一段，逗号分隔 + 单位 m（避免 "5 5 6 3 2" 乱数字）
        if seg_ascent_list:
            ascent_split = ",".join(str(x) for x in seg_ascent_list) + " m"
        else:
            ascent_split = "0 m"
    else:
        pace_range_str = "-"
        ascent_split = "0"

    # 逐点序列（供「点进去看详细」折线图）：时间(s)/速度(m·s⁻¹)/单脚步频(spm)，
    # 均匀下采样到 ≤240 点，避免巨页；保留首尾与整体形态。
    series: List[dict] = []
    n = len(tps)
    if tps:
        step = max(1, n // 240)
        for i in range(0, n, step):
            tps_i = tps[i]
            series.append({
                "t": int(total_time * i / max(n, 1)),
                "speed": round(tps_i.speed or 0.0, 2),
                "cadence": int(round((tps_i.run_cadence or 0) * 2)),  # 总步频 spm
                "altitude": round(tps_i.altitude or 0.0, 1),
                "distance_m": int(tps_i.distance_meters or 0),
            })

    return {
        "date": data.date,
        "start": data.start_time,
        "distance_km": round(km, 2),
        "duration_sec": int(total_time),
        "duration_str": dur_str(total_time),
        "calories": cal or 0,
        "official_kcal": off_cal,
        "official_power": off_pow,
        "total_steps": total_steps,
        "avg_pace": pace,
        "avg_pace_str": pace_str(pace),
                "avg_pace_official": "%d'%02d\"" % (int(pace), int(round((pace - int(pace)) * 60))) if pace > 0 else "-",
        "avg_cadence": avg_step_freq,
        "ascent": ascent,
        "speed_bottom": speed_bottom,
        "speed_top": speed_top,
        "per_km": per_km,
        "pace_range_str": pace_range_str,
        "ascent_split": ascent_split,
        "points": n,
        "series": series,
    }


def render_terminal(rep: dict, max_stages: int = 60) -> str:
    """终端完整数据（总信息 + 阶段配速表），--review 时直接打印，无需开 HTML。

    对齐官方口径：官方卡路里/功率 + 阶段配速 + 步频 + 速度区间。
    超长阶段表只列前 max_stages 桶，末尾标注总数。
    """
    L = []
    L.append("=" * 52)
    L.append("完整数据核对（对照官方）")
    L.append("=" * 52)
    L.append("日期        %s" % rep.get("date", "-"))
    L.append("开始时间    %s" % (rep.get("start") or "-"))
    L.append("总距离      %.2f km" % rep.get("distance_km", 0.0))
    L.append("时长        %s" % rep.get("duration_str", "-"))
    L.append("卡路里      %s kcal（官方 %s）" % (
        rep.get("calories", 0), rep.get("official_kcal", 0)))
    L.append("功率        %s W（官方 %s）" % (
        rep.get("avg_power", "-"), rep.get("official_power", 0)))
    L.append("步数        %s" % rep.get("total_steps", 0))
    L.append("平均配速    %s /km" % rep.get("avg_pace_official", rep.get("avg_pace_str", "-")))
    L.append("平均步频    %s spm（总）" % rep.get("avg_cadence", 0))
    L.append("爬升        %s m" % rep.get("ascent", 0))
    L.append("速度区间    %.2f ~ %.2f m/s" % (
        rep.get("speed_bottom", 0), rep.get("speed_top", 0)))
    L.append("")
    per_km = rep.get("per_km") or []
    if per_km:
        L.append("-" * 52)
        L.append("每公里数据")
        L.append("%-4s %-6s %-9s %-9s %-8s" % ("#", "公里", "分段用时", "累计用时", "配速/km"))
        for s in per_km[:max_stages]:
            L.append("%-4d %-6s %-9s %-9s %-8s" % (
                s["idx"], s.get("km_str", "1.00"), s.get("seg_time_str", "-"),
                s.get("cum_time_str", "-"), s["pace_str"]))
        if len(per_km) > max_stages:
            L.append("… 仅列前 %d / %d 公里" % (max_stages, len(per_km)))
        L.append("分段配速区间  %s" % rep.get("pace_range_str", "-"))
        L.append("分段爬升      %s" % rep.get("ascent_split", "-"))
        L.append("-" * 52)
    L.append("逐点采样    %d 点（HTML 报告含逐点速度/步频曲线）" % rep.get("points", 0))
    return "\n".join(L)


def render_html(rep: dict, filepath_hint: str = "") -> str:
    """渲染暗色主题 HTML 报告。外层=总览+官方分段数据(每km)；详细数据=逐点层。"""
    def esc(x):
        return html.escape(str(x))

    series = rep.get("series") or []
    chart_svg = ""
    if len(series) >= 2:
        W, H, PAD = 840, 160, 30
        tmax = series[-1]["t"] or 1
        spmax = max((x["speed"] for x in series), default=1) or 1
        cmmax = max((x["cadence"] for x in series), default=1) or 1
        alts = [x.get("altitude", 0) for x in series]
        altn = min(alts) if alts else 0
        altd = (max(alts) - altn) if alts else 0
        altd = altd or 1
        iw, ih = W - 2 * PAD, H - 2 * PAD
        def pt(i, key, vmax):
            x0 = PAD + (series[i]["t"] / tmax) * iw
            y0 = H - PAD - (series[i][key] / vmax) * ih
            return "%.1f,%.1f" % (x0, y0)
        spd_pts = " ".join(pt(i, "speed", spmax) for i in range(len(series)))
        cad_pts = " ".join(pt(i, "cadence", cmmax) for i in range(len(series)))
        alt_pts = " ".join(
            "%.1f,%.1f" % (PAD + (series[i]["t"] / tmax) * iw,
                           H - PAD - ((series[i].get("altitude", 0) - altn) / altd) * ih)
            for i in range(len(series)))
        chart_svg = (
            '<div class="chart"><svg viewBox="0 0 %d %d" width="100%%" height="%d" '
            'preserveAspectRatio="none">'
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#2A3140"/>'
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#2A3140"/>'
            '<polyline points="%s" fill="none" stroke="#3B5BD7" stroke-width="2"/>'
            '<polyline points="%s" fill="none" stroke="#2F9E6F" stroke-width="1.5" stroke-dasharray="4 3"/>'
            '<polyline points="%s" fill="none" stroke="#C9A227" stroke-width="1" opacity=".7"/>'
            '</svg><div class="legend"><span style="color:#3B5BD7">速度 m/s</span>'
            '<span style="color:#2F9E6F">步频 spm(总)</span>'
            '<span style="color:#C9A227">海拔 m</span></div></div>'
            % (W, H, H, PAD, PAD, W - PAD, PAD, PAD, H - PAD, W - PAD, H - PAD,
               spd_pts, cad_pts, alt_pts))
    elif series:
        chart_svg = '<div class="chart"><div class="sub">逐点序列不足，无法绘图</div></div>'
    else:
        chart_svg = '<div class="chart"><div class="sub">无逐点数据</div></div>'

    # 外层：官方「每公里数据」表（列口径对齐官方记录页：# / 公里 / 分段用时 / 累计用时 / 配速）
    per_km_rows = []
    for s2 in rep.get("per_km", []):
        is_partial = s2.get("km_str", "1.00") != "1.00"
        # 末尾不足 1 公里的残段高亮（对齐官方绿色残段行）
        cls = ' class="km-partial"' if is_partial else ""
        # 官方口径：# 列（残段显示 🚀）/ 公里 / 分段用时 / 累计用时 / 配速（7'03" 单引号）
        hash_cell = ('<td><span class="rocket">🚀</span> {idx}</td>' if is_partial
                     else '<td>{idx}</td>')
        row = "<tr%s>" + hash_cell + \
              "<td>{km_str}</td><td>{seg_time_str}</td>" \
              "<td>{cum_time_str}</td><td>{pace_official}</td></tr>"
        per_km_rows.append((row % cls).format(**s2))
    per_km_html = "\n".join(per_km_rows)
    pace_range_html = esc(rep.get("pace_range_str", "-"))
    ascent_split_html = esc(rep.get("ascent_split", "-"))

    # 逐点层（详细数据）：全量逐点表（不截断，官方逐点口径 时刻/距离/速度/步频/海拔）
    pt_rows = []
    for x in (rep.get("series") or []):
        mm, ss = divmod(int(x["t"]), 60)
        pt_rows.append(
            "<tr><td>%d:%02d</td><td>%.0f m</td><td>%.2f m/s</td>"
            "<td>%d spm</td><td>%.1f m</td></tr>" % (
                mm, ss, x.get("distance_m", 0), x.get("speed", 0),
                x.get("cadence", 0), x.get("altitude", 0)))
    pt_html = "\n".join(pt_rows)

    date_str = rep["date"].strftime("%Y-%m-%d") if rep.get("date") else ""
    start_str = rep["start"].strftime("%H:%M:%S") if rep.get("start") else ""

    css = """
    body{background:#0E1116;color:#E6EAF2;font:14px 'Noto Sans SC','Segoe UI',sans-serif;margin:0;padding:20px}
    .wrap{max-width:880px;margin:0 auto}
    h1{font-size:18px;margin:0 0 4px} .sub{color:#5C6577;font-size:12px;margin-bottom:16px}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:18px}
    .card{background:#161B22;border:1px solid #2A3140;border-radius:6px;padding:12px}
    .card .k{color:#5C6577;font-size:11px;font-family:'JetBrains Mono',monospace}
    .card .v{font-size:20px;font-weight:700;font-family:'JetBrains Mono',monospace;margin-top:4px}
    table{width:100%;border-collapse:collapse;margin-top:8px}
    th{color:#5C6577;font-family:'JetBrains Mono',monospace;font-size:11px;text-transform:uppercase;
       letter-spacing:.06em;padding:6px 8px;border-bottom:1px solid #2A3140;text-align:left}
    td{font-family:'JetBrains Mono',monospace;font-size:12px;padding:6px 8px;border-bottom:1px solid #1E242E}
    h2{font-size:13px;color:#3B5BD7;margin:20px 0 6px}
    tr.km-partial td{color:#2F9E6F;font-weight:700}
    td .rocket{font-size:14px;margin-right:2px}
    .scroll{max-height:340px;overflow:auto;border:1px solid #2A3140;border-radius:6px}
    details.drill{margin-top:18px;border:1px solid #2A3140;border-radius:6px;background:#161B22}
    details.drill summary{cursor:pointer;padding:12px 14px;font-weight:700;color:#3B5BD7;list-style:none}
    details.drill summary::-webkit-details-marker{display:none}
    /* 用 HTML 三角字符代替 CSS content，避免 WebView 把 \25B8/\25BE 渲成乱码方块 */
    details.drill summary .tri{color:#5C6577;display:inline-block;width:14px}
    details.drill[open] summary .tri{transform:rotate(90deg)}
    .drill-body{padding:0 14px 14px}
    .chart{margin-top:10px;background:#0E1116;border:1px solid #1E242E;border-radius:6px;padding:10px}
    .chart svg{display:block}
    .legend{display:flex;gap:16px;margin-top:8px;font-size:11px;font-family:'JetBrains Mono',monospace}
    .kv{display:flex;gap:24px;margin:6px 0;font-size:13px}
    .kv b{color:#E6EAF2}
    .foot{color:#5C6577;font-size:11px;margin-top:20px;border-top:1px solid #2A3140;padding-top:10px}
    """
    cards = [
        ("距离", "%s km" % rep["distance_km"]),
        ("时长", rep["duration_str"]),
        ("配速", rep.get("avg_pace_official", rep["avg_pace_str"]) + " /km"),
        ("卡路里(官方)", "%d kcal" % rep["official_kcal"]),
        ("功率", "%d W" % rep["official_power"]),
        ("步数", str(rep["total_steps"])),
        ("步频", "%d spm" % rep["avg_cadence"]),
        ("爬升", "%s m" % rep["ascent"]),
        ("速度区间", "%.2f ~ %.2f m/s" % (rep["speed_bottom"], rep["speed_top"])),
        ("轨迹点", str(rep["points"])),
    ]
    card_html = "".join(
        '<div class="card"><div class="k">%s</div><div class="v">%s</div></div>' % (esc(k), esc(v))
        for k, v in cards)

    return """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>7PAO 跑步数据报告</title><style>%s</style></head>
<body><div class="wrap">
<h1>跑步数据报告 · 完整信息</h1>
<div class="sub">%s %s%s · 本地生成，可直接对照官方</div>
<div class="grid">%s</div>

<h2>每公里数据</h2>
<div class="scroll"><table>
<thead><tr><th>#</th><th>公里</th><th>分段用时</th><th>累计用时</th><th>配速</th></tr></thead>
<tbody>%s</tbody></table></div>
<div class="kv">
  <div>分段配速区间 <b>%s</b></div>
  <div>分段爬升 <b>%s</b></div>
</div>

<details class="drill" id="drill-detail"><summary><span class="tri">▸</span>详细数据（逐点海拔 / 配速 / 步频 / 曲线）</summary><div class="drill-body">
<h2>逐点曲线（速度 + 步频 + 海拔）</h2>
%s
<h2>逐点明细（全量 %d 行）</h2>
<div class="scroll"><table>
<thead><tr><th>时刻</th><th>累计距离</th><th>速度</th><th>步频</th><th>海拔</th></tr></thead>
<tbody>%s</tbody></table></div>
</div></details>

<div class="foot">生成时间 %s · 文件 %s · 对齐官方记录页（每公里数据 #/公里/分段用时/累计用时/配速 + 分段配速区间/爬升 + 逐点全量明细）</div>
</div></body></html>""" % (css, esc(date_str), esc(start_str),
                          ("（" + esc(filepath_hint) + "）") if filepath_hint else "",
                          card_html, per_km_html, pace_range_html, ascent_split_html,
                          chart_svg, len(series), pt_html,
                          datetime.now().strftime("%Y-%m-%d %H:%M:%S"), esc(filepath_hint))


def build_report_file(data: ExportData, out_dir: str, filename: str = None,
                     open_browser: bool = False, distance_km: float = None,
                     calories: int = None) -> str:
    """生成 HTML 报告文件，返回路径。open_browser=True 时弹浏览器。"""
    rep = compute_report(data, distance_km, calories)
    os.makedirs(out_dir, exist_ok=True)
    fn = filename or ("%s_report.html" % (data.date.strftime("%Y-%m-%d") if data.date else "run"))
    path = os.path.join(out_dir, fn)
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html(rep, os.path.basename(getattr(data, "_src_file", "") or "")))
    if open_browser:
        try:
            import webbrowser
            webbrowser.open(path)
        except Exception:
            pass
    return path
