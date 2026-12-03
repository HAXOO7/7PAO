#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成引擎

作者: 猫娘幽浮喵
功能: 协调规划器、轨迹生成器和导出器，完成完整的数据生成流程
"""

import datetime
import logging
import os
import zipfile
from typing import Optional

from src import paths
from src.config_manager import ConfigManager
from src.core.models import (
    DailyPlan,
    GenerationConfig,
    GenerationResult,
    ExportData,
)
from src.core.track_analyzer import TrackAnalyzer
from src.core.track_generator import TrackGenerator
from src.core.coordinate_corrector import CoordinateCorrector
from src.core.helpers import (
    generate_pace,
    calculate_duration,
    calculate_calories,
    generate_start_time,
)
from src.planners.daily_planner import DailyPlanner
from src.planners.total_km_planner import TotalKmPlanner
from src.planners.single_planner import SinglePlanner
from src.exporters.base import BaseExporter
from src.exporters.tcx_exporter import TcxExporter

logger = logging.getLogger(__name__)


class GenerationEngine:
    """生成引擎

    协调各模块完成跑步数据的完整生成流程：
    规划 -> 轨迹生成 -> 导出
    """

    def __init__(self, config_manager: ConfigManager) -> None:
        """初始化生成引擎

        Args:
            config_manager: 配置管理器实例
        """
        self._config_manager = config_manager
        self._exporters: dict[str, BaseExporter] = {"tcx": TcxExporter()}

        logger.info("生成引擎初始化完成")

    @staticmethod
    def _synthetic_loop(anchor: tuple, distance_m: float, seed: int = 20261203) -> list:
        """城市+经纬度模式（track_id='none'，Neko 对齐）：现场合成一个闭合环形轨迹。

        不依赖任何轨迹预设文件。围绕 anchor(lat,lng) 画一个周长≈distance_m 的
        椭圆环（长轴=短轴的 1.4 倍），24 个采样点。之后由 _translate_to_anchor
        保证坐标与城市一致。
        """
        import math
        from src.core.models import GeoPoint

        lat, lng = float(anchor[0]), float(anchor[1])
        m_per_deg_lat = 111320.0
        m_per_deg_lng = 111320.0 * math.cos(math.radians(lat))
        if m_per_deg_lng <= 0:
            m_per_deg_lng = 1.0
        # 椭圆：2π*b*( (1 + (a/b)^2)/2 ) = 近似周长 P；设 a=1.4b，解 b
        # P ≈ 2πb * (1 + 1.96)/2 = 2πb*1.48 ≈ 9.314*b → b = P/9.314
        b_m = distance_m / 9.314
        a_m = b_m * 1.4
        n = 24
        pts = []
        # 固定相位偏移让不同距离起点不重合，视觉更自然
        phase = (seed % 360) * math.pi / 180.0
        for i in range(n):
            t = 2.0 * math.pi * i / n + phase
            dx_m = a_m * math.cos(t)
            dy_m = b_m * math.sin(t)
            plng = lng + dx_m / m_per_deg_lng
            plat = lat + dy_m / m_per_deg_lat
            # 越出合法范围钳制（GCJ-02 与 WGS-84 经度都在 -180~180）
            plat = max(-89.9, min(89.9, plat))
            plng = max(-179.9, min(179.9, plng))
            pts.append(GeoPoint(longitude=plng, latitude=plat))
        return pts

    def generate_daily(
        self,
        start_date: datetime.date,
        end_date: datetime.date,
        min_km: float,
        max_km: float,
        config: GenerationConfig,
        duration_min: float = 0,
    ) -> list[GenerationResult]:
        """每日范围生成

        Args:
            start_date: 开始日期
            end_date: 结束日期
            min_km: 每日最低公里数
            max_km: 每日最高公里数
            config: 生成配置

        Returns:
            生成结果列表
        """
        logger.info(
            "每日范围生成: %s ~ %s, %.1f-%.1f km",
            start_date, end_date, min_km, max_km,
        )

        if duration_min and duration_min > 0:
            import random
            p1 = round(duration_min / min_km, 2)
            p2 = round(duration_min / max_km, 2)
            lo, hi = (p1, p2) if p1 < p2 else (p2, p1)
            config.min_pace = lo
            config.max_pace = hi
            logger.info("时长模式：duration_min=%s → 配速区间 %.2f-%.2f", duration_min, lo, hi)

        planner = DailyPlanner(config)
        plans = planner.plan(start_date, end_date, min_km, max_km)

        return self._generate_from_plans(plans, config)

    def generate_total(
        self,
        start_date: datetime.date,
        end_date: datetime.date,
        total_km: float,
        config: GenerationConfig,
        duration_min: float = 0,
    ) -> list[GenerationResult]:
        """总公里数生成

        Args:
            start_date: 开始日期
            end_date: 结束日期
            total_km: 总公里数
            config: 生成配置

        Returns:
            生成结果列表
        """
        logger.info(
            "总公里数生成: %s ~ %s, 目标 %.1f km",
            start_date, end_date, total_km,
        )

        if duration_min and duration_min > 0:
            import random
            # 总公里数模式：按总目标配速反推均值；保留波动（每公里自然起伏），不锁死
            p = round(duration_min / (total_km / max((end_date - start_date).days, 1)), 2)
            spread = max(0.05, p * 0.035)
            config.min_pace = round(p - spread, 3)
            config.max_pace = round(p + spread, 3)
            config.enable_pace_fluctuation = True
            logger.info("总公里数时长模式：duration_min=%s → 平均配速 %.2f ± %.2f", duration_min, p, spread)

        planner = TotalKmPlanner(config)
        running_plan = planner.plan(start_date, end_date, total_km)

        logger.info(
            "规划完成: 目标 %.2f km, 实际 %.2f km, 跑步天数 %d",
            running_plan.target_total_km,
            running_plan.actual_total_km,
            running_plan.running_days,
        )

        return self._generate_from_plans(running_plan.daily_plans, config)

    def generate_single(
        self,
        date: datetime.date,
        distance: float,
        config: GenerationConfig,
    ) -> GenerationResult:
        """单文件生成

        Args:
            date: 日期
            distance: 距离（公里）
            config: 生成配置

        Returns:
            生成结果
        """
        logger.info("单文件生成: %s, %.2f km", date, distance)

        planner = SinglePlanner()
        plan = planner.plan(date, distance)

        results = self._generate_from_plans([plan], config)
        return results[0]

    def generate_dates(
        self,
        dates: list[datetime.date],
        min_km: float,
        max_km: float,
        config: GenerationConfig,
    ) -> list[GenerationResult]:
        """指定日期批量生成

        Args:
            dates: 日期列表
            min_km: 最低公里数
            max_km: 最高公里数
            config: 生成配置

        Returns:
            生成结果列表
        """
        logger.info(
            "指定日期批量生成: %d 天, %.2f-%.2f km/天",
            len(dates), min_km, max_km,
        )

        import random
        planner = SinglePlanner()
        plans = [planner.plan(d, round(random.uniform(min_km, max_km), 2)) for d in dates]

        return self._generate_from_plans(plans, config)

    def _generate_from_plans(
        self,
        plans: list[DailyPlan],
        config: GenerationConfig,
    ) -> list[GenerationResult]:
        """根据计划列表生成所有文件

        Args:
            plans: 每日计划列表
            config: 生成配置

        Returns:
            生成结果列表
        """
        results: list[GenerationResult] = []

        # 加载轨迹
        if (config.track_id or "").strip().lower() == "none":
            # 城市+经纬度模式：不读文件，现场合成环形轨迹（Neko 对齐）
            _anchor = (config.anchor_lat, config.anchor_lng)
            if _anchor[0] is None or _anchor[1] is None:
                raise ValueError(
                    "track_id=none（纯城市+经纬度）需要起点经纬度：请在设备信息全局配置或表单里填 anchor_lat/anchor_lng"
                )
            # 用最大计划距离作为环形周长估算（生成时 _translate 会精修）
            _max_km = max((p.distance_km for p in plans), default=5.0)
            base_coords = self._synthetic_loop(_anchor, _max_km * 1000.0)
            analyzer = TrackAnalyzer(base_coords)
        else:
            track_def = self._config_manager.load_track(config.track_id)
            base_coords = track_def.base_coordinates
            analyzer = TrackAnalyzer(base_coords)
        analysis = analyzer.analyze_track()

        # Fitness files use WGS-84 while track definitions stay in GCJ-02.
        corrector: Optional[CoordinateCorrector] = (
            CoordinateCorrector() if config.apply_correction else None
        )

        # 创建轨迹生成器
        track_gen = TrackGenerator(
            track_analysis=analysis,
            analyzer=analyzer,
            corrector=corrector,
            max_deviation=config.max_deviation_meters,
            smooth_factor=config.smooth_factor,
            enable_pace_fluctuation=config.enable_pace_fluctuation,
            enable_cadence=config.enable_cadence,
            altitude_range=getattr(config, "altitude_range", None),
            pace_profile=getattr(config, "pace_profile", "shape"),
        )

        for plan in plans:
            try:
                result = self._generate_single_file(
                    plan, config, track_gen, analyzer,
                )
                results.append(result)
            except Exception as e:
                logger.error(
                    "生成 %s 的数据失败: %s", plan.date, e, exc_info=True,
                )

        logger.info("生成完成: %d/%d 个文件", len(results), len(plans))
        return results

    def _get_exporter(self, output_format: str) -> BaseExporter:
        """按输出格式获取导出器

        Args:
            output_format: 输出格式（"tcx" 或 "fit"）

        Returns:
            导出器实例

        Raises:
            ValueError: 不支持的输出格式
        """
        exporter = self._exporters.get(output_format)
        if exporter is not None:
            return exporter

        if output_format == "fit":
            # 惰性导入: garmin-fit-sdk 未安装时仅影响 FIT 模式
            try:
                from src.exporters.fit_exporter import FitExporter
            except ImportError as exc:
                raise ValueError(
                    "FIT 模式需要 garmin-fit-sdk（pip install "
                    "garmin-fit-sdk），或将 output_format 改为 tcx"
                ) from exc
            self._exporters["fit"] = FitExporter()
            return self._exporters["fit"]

        raise ValueError(
            f"不支持的输出格式: {output_format}（可选 tcx/fit）"
        )

    def _generate_single_file(
        self,
        plan: DailyPlan,
        config: GenerationConfig,
        track_gen: TrackGenerator,
        analyzer: TrackAnalyzer,
    ) -> GenerationResult:
        """生成单个TCX文件

        Args:
            plan: 每日计划
            config: 生成配置
            track_gen: 轨迹生成器
            analyzer: 轨迹分析器

        Returns:
            生成结果
        """
        distance_km = plan.distance_km
        pace = generate_pace(config.min_pace, config.max_pace)
        duration = calculate_duration(distance_km, pace)
        # 固定时长优先：给了 --duration-min 就用 距离/时长 反推配速与时长，
        # 结束时间 = 开始时间 + duration（用户只设开始时间 + 跑多久）。
        # 关键：固定时长只锁“平均配速/总时长”，不锁波动——每公里仍带自然起伏，
        # 避免“阶段配速全一样 / 逐点速度恒定”的假数据（对齐官方每公里数据）。
        if config.fixed_duration_min > 0:
            duration = config.fixed_duration_min * 60.0
            mean_pace = (duration / 60.0) / max(distance_km, 1e-6)  # min/km
            pace = mean_pace
            # 围绕均值小幅波动（±3.5%），保证每公里配速/逐点速度有起伏但均值不变
            spread = max(0.05, mean_pace * 0.035)
            config.min_pace = round(mean_pace - spread, 3)
            config.max_pace = round(mean_pace + spread, 3)
            config.enable_pace_fluctuation = True
        start_time = generate_start_time(
            plan.date,
            (config.start_time_min, config.start_time_max),
        )
        # 卡路里：默认官方 MET 分段公式（Neko 对齐，用体重+时长+距离），
        # 比简化 60kcal/km 更贴近官方 App 显示值；
        # calories_per_km 设了正数才回退到旧的按公里线性算法。
        from src.core.helpers import official_kcal
        if config.calories_per_km and config.calories_per_km > 0:
            calories = calculate_calories(
                distance_km, duration, config.calories_per_km,
            )
        else:
            calories = official_kcal(
                config.weight_kg, int(duration), distance_km * 1000.0,
            )

        # 生成轨迹点
        trackpoints = []
        if config.include_track:
            _anchor = None
            if config.anchor_lat is not None and config.anchor_lng is not None:
                _anchor = (config.anchor_lat, config.anchor_lng)
            geo_points = track_gen.generate_smooth_track(
                distance_km, config.points_per_km,
                anchor=_anchor,
            )
            trackpoints = track_gen.generate_tcx_trackpoints(
                geo_points, start_time, duration, pace,
                config.enable_pace_fluctuation,
                config.enable_cadence,
                target_distance_m=distance_km * 1000.0,
            )

        # 构建导出数据
        export_data = ExportData(
            date=plan.date,
            start_time=start_time,
            distance_km=distance_km,
            duration_seconds=duration,
            calories=calories,
            trackpoints=trackpoints,
        )

        # 导出文件（相对路径锚定 get_output_root：源码模式为 CWD、
        # frozen 模式为 exe 旁可写目录；绝对路径经 join 天然透传）
        exporter = self._get_exporter(config.output_format)
        output_dir = os.path.abspath(
            os.path.join(paths.get_output_root(), config.output_dir)
        )
        os.makedirs(output_dir, exist_ok=True)
        filename = (
            f"{plan.date.strftime('%Y-%m-%d')}_{distance_km}km"
            f"{exporter.get_file_extension()}"
        )
        filepath = os.path.join(output_dir, filename)

        exporter.export(export_data, filepath)

        logger.info(
            "文件已生成: %s (%.2f km, 配速 %.2f min/km)",
            filename, distance_km, pace,
        )


        # 可选 ZIP 打包（daily/total/single 统一生效）
        zip_path = ""
        if config.create_zip:
            zip_path = os.path.splitext(filepath)[0] + ".zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(filepath, os.path.basename(filepath))
            logger.info("ZIP已生成: %s", zip_path)
        # 可选本地完整 HTML 报告（总信息+阶段配速+步频，生成后直接看，不用上传）
        report_path = ""
        if config.create_report:
            from src.report import build_report_file
            report_path = build_report_file(
                export_data, os.path.dirname(filepath) or ".",
                open_browser=config.open_report,
                distance_km=distance_km, calories=calories,
            )
            logger.info("报告已生成: %s", report_path)
        return GenerationResult(
            filepath=filepath,
            date=plan.date,
            distance_km=distance_km,
            pace_min_per_km=pace,
            duration_seconds=duration,
            calories=calories,
            zip_path=zip_path,
            report_path=report_path,
        )
