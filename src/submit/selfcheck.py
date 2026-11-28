#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提交前自检（八类检查），移植自 pace-forge src/track/preflight.rs。

目标：**宁可本地失败，也不把注定被驳回的报文发出去**。
服务端驳回一次会记错误次数，异常次数多了触发风控，正常提交也会被拦。

三级：
  Fatal —— 必然被驳回（里程对不上、时间戳错位、打卡点未命中、采样轴坏）
  Warn  —— 可能被驳回（配速/步频越界、桶越界、步态不匹配）
  Info  —— 仅提示（数据不太自然但合规）

本模块输入是「已合成的轨迹 + 报文声明量」，与 CampusRunning 现有生成器解耦：
  把生成器的点位/分桶/总里程/总步数/起止戳喂进来即可跑，不依赖 Rust 类型。
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


class Level:
    INFO = "INFO"
    WARN = "WARN"
    FATAL = "FATAL"


@dataclass
class Issue:
    level: str
    code: str
    message: str

    @staticmethod
    def fatal(code, msg):
        return Issue(Level.FATAL, code, msg)

    @staticmethod
    def warn(code, msg):
        return Issue(Level.WARN, code, msg)

    @staticmethod
    def info(code, msg):
        return Issue(Level.INFO, code, msg)


@dataclass
class Report:
    issues: List[Issue] = field(default_factory=list)

    def blocked(self) -> bool:
        return any(i.level == Level.FATAL for i in self.issues)

    def fatal_count(self) -> int:
        return sum(1 for i in self.issues if i.level == Level.FATAL)

    def warn_count(self) -> int:
        return sum(1 for i in self.issues if i.level == Level.WARN)

    def summary(self) -> str:
        if not self.issues:
            return "全部通过"
        f = self.fatal_count()
        w = self.warn_count()
        i = len(self.issues) - f - w
        return "%d 致命 / %d 警告 / %d 提示" % (f, w, i)

    def lines(self) -> List[str]:
        tag = {Level.FATAL: "x 致命", Level.WARN: "! 警告", Level.INFO: ". 提示"}
        return ["%s [%s] %s" % (tag.get(i.level, "?"), i.code, i.message) for i in self.issues]


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def path_length_m(points) -> float:
    """点位折线实测总长（米）。points: [(lat, lon, time_ms), ...]。"""
    total = 0.0
    for a, b in zip(points, points[1:]):
        total += _haversine_m(a[0], a[1], b[0], b[1])
    return total


def _lag1_autocorr(xs: List[float]) -> float:
    if len(xs) < 2:
        return 0.0
    mean = sum(xs) / len(xs)
    den = sum((x - mean) ** 2 for x in xs)
    if den < 1e-9:
        return 0.0
    num = sum((xs[i] - mean) * (xs[i + 1] - mean) for i in range(len(xs) - 1))
    return num / den


@dataclass
class CheckInput:
    points: List[Tuple[float, float, int]]
    total_distance_m: int
    total_time_sec: int
    total_steps: int
    start_time_ms: int
    stop_time_ms: int
    checkpoints: Optional[List[Tuple[float, float, str]]] = None
    step_buckets: Optional[List[dict]] = None
    speed_buckets: Optional[List[dict]] = None
    pace_range: Optional[Tuple[float, float]] = None
    step_range: Optional[Tuple[int, int]] = None
    expected_interval_sec: Optional[float] = None
    now_ms: Optional[int] = None
    actual_length_m: Optional[float] = None


PACE_BODY_OUT_WARN = 0.15
BUCKET_OUT_WARN = 0.40


def _dist(a, b):
    return _haversine_m(a[0], a[1], b[0], b[1])


def inspect(c: CheckInput) -> Report:
    issues: List[Issue] = []
    pts = c.points
    now_ms = c.now_ms

    if c.start_time_ms <= 0 or c.stop_time_ms <= 0:
        issues.append(Issue.fatal("TIME_MISSING", "起止时间戳缺失"))
    elif c.stop_time_ms <= c.start_time_ms:
        issues.append(Issue.fatal("TIME_ORDER",
                                  "stopTime(%d) 不晚于 startTime(%d)" % (c.stop_time_ms, c.start_time_ms)))
    else:
        span = (c.stop_time_ms - c.start_time_ms) / 1000
        if abs(span - c.total_time_sec) > 2:
            issues.append(Issue.fatal("TIME_SPAN",
                                      "时间跨度 %ds 与 totalTime %ds 不一致" % (span, c.total_time_sec)))
        if now_ms is not None and c.stop_time_ms > now_ms + 2000:
            issues.append(Issue.fatal("TIME_FUTURE",
                                      "stopTime 比服务器现在晚 %ds：记录结束落在未来，服务端会驳回"
                                      % ((c.stop_time_ms - now_ms) / 1000)))

    if not pts:
        issues.append(Issue.fatal("TRACK_EMPTY", "轨迹为空"))
        return Report(issues)

    first_t, last_t = pts[0][2], pts[-1][2]
    if first_t != c.start_time_ms:
        issues.append(Issue.fatal("TRACK_START", "首点时间 %d ≠ startTime %d" % (first_t, c.start_time_ms)))
    if last_t != c.stop_time_ms:
        issues.append(Issue.fatal("TRACK_STOP", "末点时间 %d ≠ stopTime %d" % (last_t, c.stop_time_ms)))

    dup = sum(1 for a, b in zip(pts, pts[1:]) if b[2] <= a[2])
    if dup:
        issues.append(Issue.fatal("TRACK_TIME_ORDER", "%d 处时间戳未严格递增" % dup))

    measured = c.actual_length_m if c.actual_length_m is not None else path_length_m(pts)
    if abs(measured - c.total_distance_m) > 2.0:
        issues.append(Issue.fatal("DIST_MISMATCH",
                                  "折线实测 %.1fm 与 totalDis %dm 不符" % (measured, c.total_distance_m)))

    bad_geo = sum(1 for p in pts
                  if not (-90 <= p[0] <= 90 and -180 <= p[1] <= 180 and not (p[0] == 0 and p[1] == 0)))
    if bad_geo:
        issues.append(Issue.fatal("GEO_INVALID", "%d 个坐标越界或为 (0,0)" % bad_geo))

    max_jump = max((_dist(a, b) for a, b in zip(pts, pts[1:])), default=0.0)
    if max_jump > 200.0:
        issues.append(Issue.fatal("GEO_JUMP", "相邻点最大跳变 %.0fm，超过 200m 会被判瞬移" % max_jump))
    elif max_jump > 60.0:
        issues.append(Issue.warn("GEO_JUMP_SOFT", "相邻点最大跳变 %.0fm，偏大" % max_jump))

    for lat, lng, name in (c.checkpoints or []):
        best = min((_dist(p, (lat, lng, "")) for p in pts), default=float("inf"))
        if best > 0.5:
            issues.append(Issue.fatal("CP_MISS", "打卡点 %s 最近距离 %.1fm，未命中（要求 ≤0.5m）" % (name, best)))

    if c.step_buckets is not None:
        expect_buckets = max(c.total_time_sec // 10, 1)
        if len(c.step_buckets) != expect_buckets:
            issues.append(Issue.fatal("BUCKET_COUNT", "步数桶 %d 个，应为 %d 个" % (len(c.step_buckets), expect_buckets)))
        step_sum = sum(b.get("steps_num", 0) for b in c.step_buckets)
        if step_sum != c.total_steps:
            issues.append(Issue.fatal("BUCKET_STEPS", "步数分桶和 %d ≠ totalSteps %d" % (step_sum, c.total_steps)))
        counts = [float(b.get("steps_num", 0)) for b in c.step_buckets]
        if len(counts) >= 8:
            ac = _lag1_autocorr(counts)
            if ac < 0.1:
                issues.append(Issue.info("BUCKET_AC_LOW", "步数一阶自相关 %.3f 偏低，序列接近白噪声" % ac))

    if c.speed_buckets is not None:
        worst = run = 0
        for b in c.speed_buckets:
            if b.get("distance", 0.0) < 0.5:
                run += 1
                worst = max(worst, run)
            else:
                run = 0
        if worst >= 2:
            issues.append(Issue.warn("BUCKET_EMPTY", "连续 %d 个速度桶位移不足 0.5m，接近静止" % worst))

    if c.expected_interval_sec is not None and len(pts) >= 3:
        expect = c.expected_interval_sec
        dts = sorted((b[2] - a[2]) / 1000.0 for a, b in zip(pts, pts[1:]))
        median = dts[len(dts) // 2]
        if expect > 0 and abs(median - expect) > expect * 0.3:
            issues.append(Issue.fatal("SAMPLE_RATE",
                                      "上报间隔中位数 %.2fs，与配置 %.2fs 相差超 30%%（采样器实现有偏差）" % (median, expect)))
        if expect >= 4.0 and dts and dts[0] < 3.0:
            issues.append(Issue.fatal("SAMPLE_RATE_SHORT",
                                      "出现 %.1fs 的上报间隔，真机最短非零间隔是 3s" % dts[0]))
        if not (4.0 <= expect <= 6.0):
            issues.append(Issue.warn("SAMPLE_RATE_DEVICE", "上报间隔配置 %.2fs，偏离真机 5s/点" % expect))

    avg_v = c.total_distance_m / max(c.total_time_sec, 1)
    pace = 1000.0 / avg_v / 60.0 if avg_v > 0 else 0.0
    if c.pace_range:
        fast, slow = min(c.pace_range), max(c.pace_range)
        if pace < fast or pace > slow:
            issues.append(Issue.fatal("PACE_OUT", "配速 %.2f 分/km 超出允许区间 [%s, %s]" % (pace, fast, slow)))
        body = out_of = 0
        for a, b in zip(pts, pts[1:]):
            dt = (b[2] - a[2]) / 1000.0
            if dt <= 0:
                continue
            v = _dist(a, b) / dt
            if v < 1.0:
                continue
            body += 1
            pp = 1000.0 / v / 60.0
            if pp < fast or pp > slow:
                out_of += 1
        if body >= 20 and (out_of / body) > PACE_BODY_OUT_WARN:
            issues.append(Issue.warn("PACE_OUT_BODY",
                                     "主体段 %.1f%% 采样点配速超出 [%s, %s]（告警线 %.0f%%）"
                                     % (out_of / body * 100, fast, slow, PACE_BODY_OUT_WARN * 100)))

    if pace and pace < 3.0:
        issues.append(Issue.warn("PACE_FAST", "配速 %.2f 分/km 快得离谱（世界纪录约 2.83）" % pace))

    avg_cad = c.total_steps * 60.0 / max(c.total_time_sec, 1)
    cad_lo, cad_hi = c.step_range if c.step_range else (60, 250)
    if not (cad_lo <= avg_cad <= cad_hi):
        issues.append(Issue.fatal("CADENCE_OUT", "平均步频 %.0f 步/分 超出服务端区间 [%d, %d]" % (avg_cad, cad_lo, cad_hi)))

    if c.step_buckets and c.step_range:
        cl, ch = min(c.step_range), max(c.step_range)
        bad = total = 0
        for b in c.step_buckets:
            dt = (b.get("end_time", 0) - b.get("begin_time", 0)) / 1000.0
            if dt <= 0:
                continue
            total += 1
            cad = b.get("steps_num", 0) * 60.0 / dt
            if cad < cl or cad > ch:
                bad += 1
        if total >= 6 and bad > BUCKET_OUT_WARN * total:
            issues.append(Issue.warn("BUCKET_CADENCE_OUT", "%d/%d 个 10 秒桶步频超出 [%d, %d]" % (bad, total, cl, ch)))

    # 典型步频：用 stride 主导模型（与 CadenceGenerator 同源：stride=0.70+0.09·v，
    # spm=60·v/stride，钳在 [150,192]），替换旧的 pace-forge 线性式 34.4+44.5·v。
    _stride = 0.70 + 0.09 * avg_v
    g_cadence = min(192.0, max(150.0, 60.0 * avg_v / _stride if _stride > 0 else 0.0))
    if abs(avg_cad - g_cadence) > 25.0:
        issues.append(Issue.warn("GAIT_MISMATCH", "步频 %.0f 与该速度典型步频 %.0f 差 %.0f 步" % (avg_cad, g_cadence, abs(avg_cad - g_cadence))))

    stride = (avg_v * 60.0 / avg_cad) if avg_cad > 0 else 0.0
    if not (0.4 <= stride <= 1.8):
        issues.append(Issue.warn("STRIDE_OUT", "推算步幅 %.2fm 超出常见范围" % stride))

    if c.total_time_sec <= 0:
        issues.append(Issue.fatal("DURATION", "totalTime 必须为正"))
    if c.total_distance_m <= 0:
        issues.append(Issue.fatal("DISTANCE", "totalDis 必须为正"))
    if c.actual_length_m is not None and abs(c.actual_length_m - c.total_distance_m) > 2.0:
        issues.append(Issue.fatal("SIM_DIST", "合成里程 %.1fm 与报文 %dm 不符" % (c.actual_length_m, c.total_distance_m)))

    return Report(issues)


if __name__ == "__main__":
    import math as _m
    start = 1_730_000_000_000
    pts = []
    t = start
    lat0, lon0 = 30.5, 104.0
    dlon_per_seg = 0.000088   # 每段约 8.4m（纬度 30° 处 1° 经度≈96km）
    for i in range(360):
        pts.append((lat0, lon0 + i * dlon_per_seg, t))
        t += 5000
    total_dist = int(round(path_length_m(pts)))
    total_time = (pts[-1][2] - pts[0][2]) // 1000
    total_steps = int(total_time * 2.5)   # 150 步/分
    ci = CheckInput(points=pts, total_distance_m=total_dist, total_time_sec=total_time,
                    total_steps=total_steps, start_time_ms=start, stop_time_ms=pts[-1][2],
                    expected_interval_sec=5.0, pace_range=(4.0, 10.0), step_range=(60, 250))
    rep = inspect(ci)
    print(rep.summary())
    for ln in rep.lines():
        print(" ", ln)
    assert not rep.blocked(), "冒烟轨迹不应被阻断: " + repr(rep.lines())
    print("selfcheck smoke OK")
