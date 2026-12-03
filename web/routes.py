#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web API路由

作者: 猫娘幽浮喵
"""

import datetime
import json
import logging
import os
import time
import uuid
import zipfile
from typing import Optional

from flask import Flask, render_template, request, jsonify, send_file, abort, after_this_request

from src import __version__, paths
from web import observe as web_observe
from src.config_manager import ConfigManager
from src.template_manager import TemplateManager
from src.core.models import (
    GenerationConfig,
    GenerationResult,
    GeoPoint,
    TrackDefinition,
    CoordinateCorrection,
)
from src.core.track_analyzer import TrackAnalyzer

logger = logging.getLogger(__name__)

# 产品名称（与页面标题一致，经 /api/version 提供给前端展示）
APP_NAME = "codex007"

# 安全中间件：仅在「对外公开」(web_expose=true) 时启用访问令牌 + 限流。
# 本机模式（默认 127.0.0.1）不启用，避免误伤桌面端。
_EXPOSE: bool = False
_WEB_TOKEN: str = ""
_RATE_LIMIT_PER_MIN: int = 240
_rate_buckets: dict = {}  # ip -> (window_start_ms, count)

# 全局状态
_config_manager: Optional[ConfigManager] = None
_template_manager: Optional[TemplateManager] = None
_generation_jobs: dict = {}  # job_id -> results
_tracks_cache: Optional[list[dict]] = None  # 轨迹分析缓存


def _ensure_tracks_cache() -> list[dict]:
    """确保轨迹缓存已初始化（延迟初始化模式）

    Returns:
        缓存的轨迹列表
    """
    global _tracks_cache
    if _tracks_cache is None:
        _init_tracks_cache()
    return _tracks_cache


def _init_tracks_cache() -> None:
    """初始化轨迹缓存 - 预计算所有轨迹的分析结果"""
    global _tracks_cache
    if _config_manager is None:
        logger.warning("配置管理器未初始化，跳过缓存初始化")
        return
    _tracks_cache = []
    for track_id in _config_manager.list_tracks():
        try:
            track = _config_manager.load_track(track_id)
            analyzer = TrackAnalyzer(track.base_coordinates)
            analysis = analyzer.analyze_track()
            _tracks_cache.append({
                "id": track.id,
                "name": track.name,
                "description": track.description,
                "distance_meters": round(analysis.total_distance_meters, 1),
                "lap_distance_km": round(analysis.total_distance_meters / 1000, 3),
                "num_points": analysis.num_points,
                "is_clockwise": analysis.is_clockwise,
            })
        except Exception as e:
            logger.error("缓存轨迹 %s 失败: %s", track_id, e)
    logger.info("轨迹缓存初始化完成，共 %d 条", len(_tracks_cache))


def _attach_file_logger() -> None:
    """把 logger 输出落盘到 desktop.log（与 observe.get_log_tail 读取同一文件）。

    全局化日志：web 服务里所有 logger.info/warning/error（登录、生成、上传、
    设备、参考、观察层）都会写进这个文件，日志 tab 任意刷新都能看到最新。
    幂等：已挂过 FileHandler 则不再重复挂。
    """
    root = logging.getLogger()
    if not getattr(root, "_codex007_file_handler", False):
        log_path = os.path.join(paths.get_writable_base(), "desktop.log")
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            handler = logging.FileHandler(log_path, encoding="utf-8")
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                                  datefmt="%Y-%m-%d %H:%M:%S"))
            root.addHandler(handler)
            root._codex007_file_handler = True
            if root.level == logging.NOTSET or root.level > logging.INFO:
                root.setLevel(logging.INFO)
        except Exception as e:  # noqa: BLE001 - 日志写不进去不影响主流程
            try:
                print("[logging] 无法写 desktop.log: %s" % e)
            except Exception:  # noqa: BLE001
                pass


def create_app() -> Flask:
    """创建并配置 Flask 应用

    Returns:
        配置好的 Flask 应用实例
    """
    global _config_manager, _template_manager

    # 全局日志：所有 logger（登录/生成/上传/设备/参考）同时写 desktop.log，
    # 供「日志」tab 的 get_log_tail 读取（之前只输出到 stdout，文件不存在导致 tab 空白）。
    _attach_file_logger()

    # 只读资源根目录（源码模式为仓库根，frozen 模式为打包资源目录）
    project_root = paths.get_resource_root()
    template_folder = os.path.join(project_root, "web", "templates")
    static_folder = os.path.join(project_root, "web", "static")

    app = Flask(
        __name__,
        template_folder=template_folder,
        static_folder=static_folder,
    )

    _config_manager = ConfigManager(paths.get_config_dir())
    _template_manager = TemplateManager(_config_manager)

    # 注册路由
    app.add_url_rule("/", "index", index)
    app.add_url_rule("/api/version", "get_version", get_version, methods=["GET"])
    app.add_url_rule("/api/tracks", "list_tracks", list_tracks, methods=["GET"])
    app.add_url_rule(
        "/api/tracks/<track_id>", "get_track", get_track, methods=["GET"]
    )
    app.add_url_rule(
        "/api/templates", "list_templates", list_templates, methods=["GET"]
    )
    app.add_url_rule(
        "/api/template/<template_id>", "get_template", get_template, methods=["GET"]
    )
    app.add_url_rule(
        "/api/template", "create_template", create_template, methods=["POST"]
    )
    app.add_url_rule("/api/defaults", "get_defaults", get_defaults, methods=["GET"])
    app.add_url_rule(
        "/api/generate/daily", "generate_daily", generate_daily, methods=["POST"]
    )
    app.add_url_rule(
        "/api/generate/total", "generate_total", generate_total, methods=["POST"]
    )
    app.add_url_rule(
        "/api/generate/single", "generate_single", generate_single, methods=["POST"]
    )
    app.add_url_rule(
        "/api/generate/dates", "generate_dates", generate_dates, methods=["POST"]
    )
    app.add_url_rule(
        "/api/download/<job_id>", "download_files", download_files, methods=["GET"]
    )
    app.add_url_rule("/track-editor", "track_editor_page", track_editor_page)
    app.add_url_rule(
        "/api/tracks/<track_id>/coords",
        "get_track_coords",
        get_track_coords,
        methods=["GET"],
    )
    # 与 GET /api/tracks（endpoint "list_tracks"）同路径不同方法，endpoint 名必须不同
    app.add_url_rule("/api/tracks", "save_track_route", save_track, methods=["POST"])
    # 高德 Key 配置 API
    app.add_url_rule("/api/amap-key", "get_amap_key", get_amap_key, methods=["GET"])
    app.add_url_rule("/api/amap-key", "save_amap_key", save_amap_key, methods=["POST"])
    # 观察层（只读）：登录会话 + 记录/详情/学期/排行/违规 + 日志尾读
    app.add_url_rule("/api/observe/login", "obs_login", obs_login, methods=["POST"])
    app.add_url_rule("/api/observe/logout", "obs_logout", obs_logout, methods=["POST"])
    app.add_url_rule("/api/observe/records", "obs_records", obs_records, methods=["GET"])
    app.add_url_rule("/api/observe/records/<int:rrid>", "obs_record_detail", obs_record_detail, methods=["GET"])
    app.add_url_rule("/api/observe/semester", "obs_semester", obs_semester, methods=["GET"])
    app.add_url_rule("/api/observe/rank", "obs_rank", obs_rank, methods=["GET"])
    app.add_url_rule("/api/observe/cheat", "obs_cheat", obs_cheat, methods=["GET"])
    app.add_url_rule("/api/observe/log", "obs_log", obs_log, methods=["GET"])
    # GUI 直连：报告内嵌 + 直接上传（fail-closed，数据不符拒传）
    app.add_url_rule("/api/report/<job_id>", "get_report", get_report, methods=["GET"])
    app.add_url_rule("/api/submit", "direct_submit", direct_submit, methods=["POST"])
    app.add_url_rule("/api/submit-all", "submit_all", submit_all, methods=["POST"])
    app.add_url_rule("/api/detect-device", "detect_device", detect_device, methods=["GET"])
    app.add_url_rule("/api/device-info", "device_info", device_info, methods=["GET"])
    app.add_url_rule("/api/device-info/random", "device_info_random", device_info_random, methods=["POST"])
    # 全局设备配置（B1：A/B/C/D 共用）+ 账号 scope 设备 id（E1）
    app.add_url_rule("/api/device-profile", "device_profile_get", device_profile_get, methods=["GET"])
    app.add_url_rule("/api/device-profile", "device_profile_save", device_profile_save, methods=["POST"])
    app.add_url_rule("/api/device-history", "device_history", device_history, methods=["GET"])

    _install_security(app)

    return app


def _install_security(app: Flask) -> None:
    """对外公开时启用：访问令牌 + 每 IP 限流。本机模式（默认）不启用。

    配置来源：config/default_settings.json 的 web_expose / web_token。
    - web_expose=true 且未配 web_token → 启动时随机生成一次并写回配置。
    - 限流：滑动 1 分钟窗口，每 IP 上限 _RATE_LIMIT_PER_MIN 次。
    令牌校验只对 /api/* 与 /download 等写/敏感路由生效，静态页放行。
    """
    global _EXPOSE, _WEB_TOKEN
    cfg = _load_web_security_cfg()
    _EXPOSE = bool(cfg.get("web_expose", False))
    _WEB_TOKEN = str(cfg.get("web_token", "") or "")

    if not _EXPOSE:
        logger.info("Web 安全中间件：本机模式（web_expose=false），不校验令牌/不限流")
        return

    # 公开模式但没设令牌 → 生成一次并持久化，避免裸奔
    if not _WEB_TOKEN:
        _WEB_TOKEN = uuid.uuid4().hex
        _persist_web_security_cfg({"web_token": _WEB_TOKEN})
        logger.warning("Web 已对外公开且未设 web_token，已生成并写回配置；请把该 token 交给客户端")
    logger.warning("Web 已对外公开：启用访问令牌 + 限流（每 IP %d 次/分）", _RATE_LIMIT_PER_MIN)

    @app.before_request
    def _guard():
        if _EXPOSE:
            ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
            # 限流
            now_ms = int(time.time() * 1000)
            win, cnt = _rate_buckets.get(ip, (now_ms, 0))
            if now_ms - win >= 60_000:
                _rate_buckets[ip] = (now_ms, 1)
            else:
                if cnt >= _RATE_LIMIT_PER_MIN:
                    return jsonify(error="限流：请求过频，稍后再试"), 429
                _rate_buckets[ip] = (win, cnt + 1)
            # 令牌校验：仅对 /api/ 敏感路由
            if request.path.startswith("/api/") and request.endpoint not in ("get_amap_key",):
                got = request.headers.get("X-Auth-Token", "")
                if got != _WEB_TOKEN:
                    return jsonify(error="未授权：缺少或错误的 X-Auth-Token"), 401
        return None


def _load_web_security_cfg() -> dict:
    """读取 web 安全配置（web_expose / web_token），缺省安全。"""
    import json as _json
    p = os.path.join(paths.get_config_dir(), "default_settings.json")
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return _json.load(f)
        except Exception as e:  # noqa: BLE001
            logger.warning("读取 web 安全配置失败，按默认（本机、不公开）处理: %s", e)
    return {}


def _persist_web_security_cfg(patch: dict) -> None:
    """把 web 安全配置增量写回 default_settings.json。"""
    import json as _json
    p = os.path.join(paths.get_config_dir(), "default_settings.json")
    try:
        data = {}
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                data = _json.load(f)
        data.update(patch)
        with open(p, "w", encoding="utf-8") as f:
            _json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:  # noqa: BLE001
        logger.error("写回 web 安全配置失败: %s", e)


def index():
    """渲染主页面"""
    return render_template("index.html")


def get_version():
    """返回应用版本信息（数据来自 src/__init__.py 的 __version__）"""
    return jsonify({"name": APP_NAME, "version": __version__})


def get_amap_key():
    """返回高德地图 Key 配置（从 config/amap_key.json 读取）

    Returns:
        包含 key 和 securityJsCode 的 JSON 响应
    """
    config_dir = paths.get_config_dir()
    key_file = os.path.join(config_dir, "amap_key.json")

    if not os.path.isfile(key_file):
        return jsonify({"key": "", "securityJsCode": ""})

    try:
        with open(key_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return jsonify({
            "key": data.get("key", ""),
            "securityJsCode": data.get("securityJsCode", "")
        })
    except (json.JSONDecodeError, OSError) as e:
        logger.error("读取高德 Key 配置失败: %s", e)
        return jsonify({"key": "", "securityJsCode": ""})


def save_amap_key():
    """保存高德地图 Key 配置到 config/amap_key.json

    Request body:
        {"key": "...", "securityJsCode": "..."}

    Returns:
        保存结果 JSON 响应
    """
    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "无效的请求数据"}), 400

    config_dir = paths.get_config_dir()
    key_file = os.path.join(config_dir, "amap_key.json")

    key = str(data.get("key") or "").strip()
    scode = str(data.get("securityJsCode") or "").strip()

    # key 为空时删除配置文件
    if not key:
        if os.path.isfile(key_file):
            try:
                os.remove(key_file)
                logger.info("已清除高德 Key 配置文件")
            except OSError as e:
                logger.error("删除高德 Key 配置失败: %s", e)
                return jsonify({"error": "清除配置失败"}), 500
        return jsonify({"status": "cleared"})

    try:
        os.makedirs(config_dir, exist_ok=True)
        with open(key_file, "w", encoding="utf-8") as f:
            json.dump({"key": key, "securityJsCode": scode}, f, ensure_ascii=False, indent=2)
        logger.info("高德 Key 配置已保存")
        return jsonify({"status": "saved"})
    except OSError as e:
        logger.error("保存高德 Key 配置失败: %s", e)
        return jsonify({"error": "保存配置失败"}), 500


def list_tracks():
    """列出所有可用轨迹（使用缓存）"""
    return jsonify(_ensure_tracks_cache())


def get_track(track_id):
    """获取轨迹详情"""
    try:
        track = _config_manager.load_track(track_id)
        return jsonify({
            "id": track.id,
            "name": track.name,
            "description": track.description,
            "num_points": len(track.base_coordinates),
            "has_correction": track.coordinate_correction is not None,
        })
    except FileNotFoundError:
        abort(404, description=f"轨迹 {track_id} 不存在")


def track_editor_page():
    """渲染轨迹编辑器页面"""
    return render_template("track_editor.html")


def get_track_coords(track_id):
    """获取轨迹的完整坐标数据（供轨迹编辑器使用）"""
    try:
        track = _config_manager.load_track(track_id)
    except FileNotFoundError:
        abort(404, description=f"轨迹 {track_id} 不存在")
    except ValueError:
        # track_id 含非法字符（如路径分隔符），与保存侧校验对齐
        abort(404, description=f"轨迹 {track_id} 不存在")
    except Exception as e:
        # KeyError / JSONDecodeError 等文件损坏场景
        logger.error("加载轨迹坐标 %s 失败: %s", track_id, e, exc_info=True)
        # 详细异常只进日志，响应用固定文案避免泄露服务端路径等信息
        return jsonify({"error": "轨迹文件无法读取，请检查文件是否损坏"}), 500

    correction_data = None
    if track.coordinate_correction is not None:
        correction_data = {
            "current_center": {
                "longitude": track.coordinate_correction.current_center.longitude,
                "latitude": track.coordinate_correction.current_center.latitude,
            },
            "target_center": {
                "longitude": track.coordinate_correction.target_center.longitude,
                "latitude": track.coordinate_correction.target_center.latitude,
            },
        }

    return jsonify({
        "id": track.id,
        "name": track.name,
        "description": track.description,
        "base_coordinates": [
            {"longitude": p.longitude, "latitude": p.latitude}
            for p in track.base_coordinates
        ],
        "coordinate_correction": correction_data,
    })


def save_track():
    """保存轨迹（轨迹编辑器提交）"""
    global _tracks_cache

    data = request.get_json()
    if not isinstance(data, dict):
        return jsonify({"error": "无效的请求数据"}), 400

    try:
        # 解析旧版坐标修正字段（前端可能传 null）
        correction = None
        cc_data = data.get("coordinate_correction")
        if cc_data:
            correction = CoordinateCorrection(
                current_center=GeoPoint(
                    longitude=cc_data["current_center"]["longitude"],
                    latitude=cc_data["current_center"]["latitude"],
                ),
                target_center=GeoPoint(
                    longitude=cc_data["target_center"]["longitude"],
                    latitude=cc_data["target_center"]["latitude"],
                ),
            )

        track = TrackDefinition(
            id=data["id"],
            name=data["name"],
            description=data.get("description", ""),
            base_coordinates=[
                GeoPoint(longitude=p["longitude"], latitude=p["latitude"])
                for p in data["base_coordinates"]
            ],
            coordinate_correction=correction,
        )

        filepath, created = _config_manager.save_track(
            track, overwrite=bool(data.get("overwrite", False))
        )
    except KeyError as e:
        return jsonify({"error": f"请求数据缺少必填字段: {e}"}), 400
    except TypeError as e:
        return jsonify({"error": f"请求数据缺少必填字段: {e}"}), 400
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except FileExistsError:
        return jsonify({"error": f"轨迹 {data.get('id', '')} 已存在", "exists": True}), 409

    # 保存后回读验证，确保文件可正常加载且坐标可分析
    try:
        reloaded = _config_manager.load_track(track.id)
        analysis = TrackAnalyzer(reloaded.base_coordinates).analyze_track()
    except Exception as e:
        logger.error("保存后校验失败 %s: %s", track.id, e, exc_info=True)
        # 详细异常只进日志，响应用固定文案避免泄露服务端路径等信息
        return jsonify({"error": "保存后校验失败，文件可能已写入但无法回读"}), 500

    # 使轨迹列表缓存失效，下次请求时重新加载
    _tracks_cache = None

    logger.info("轨迹编辑器保存成功: %s (created=%s)", track.id, created)
    return jsonify({
        "id": track.id,
        "name": track.name,
        # 仅返回相对路径，避免向客户端暴露服务端目录结构
        "filepath": f"config/tracks/{os.path.basename(filepath)}",
        "created": created,
        "distance_meters": round(analysis.total_distance_meters, 1),
        "num_points": analysis.num_points,
    }), 201


def list_templates():
    """列出所有模板"""
    templates = _template_manager.list_available()
    return jsonify(templates)


def get_template(template_id):
    """获取模板详情（包含generation_config）"""
    template = _template_manager.load_template(template_id)
    if not template:
        abort(404, description=f"模板 {template_id} 不存在")
    return jsonify(template)


def create_template():
    """创建新模板"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "无效的请求数据"}), 400

    name = data.get("name")
    description = data.get("description", "")
    generation_config = data.get("generation_config", {})

    if not name:
        return jsonify({"error": "模板名称不能为空"}), 400

    try:
        result = _template_manager.save_template(name, description, generation_config)
        return jsonify(result), 201
    except Exception as e:
        logger.error("创建模板失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def get_defaults():
    """获取默认设置"""
    defaults = _config_manager.load_defaults()
    return jsonify(defaults)


def _parse_generate_request(data: dict) -> GenerationConfig:
    """从请求体解析生成配置

    Args:
        data: 请求体字典

    Returns:
        生成配置对象
    """
    overrides = {
        "min_pace": data.get("min_pace", 7.0),
        "max_pace": data.get("max_pace", 8.0),
        "start_time_min": data.get("start_time_min", "06:00"),
        "start_time_max": data.get("start_time_max", "08:00"),
        "output_dir": data.get("output_dir", "output"),
        "include_track": data.get("include_track", True),
        "apply_correction": data.get("apply_correction", True),
        "enable_pace_fluctuation": data.get("enable_pace_fluctuation", True),
        "enable_cadence": data.get("enable_cadence", True),
        "output_format": data.get("output_format", "fit"),
        "create_report": data.get("create_report", False),
        "device_preset": data.get("device_preset") or "android_redmi",
        "device_custom": (data.get("device_custom") or "").strip(),
        "device_id_form": (data.get("device_id_form") or "raw").strip() or "raw",
        "city": (data.get("city") or "冰岛").strip() or "冰岛",
        "altitude_range": _parse_altitude_range(data.get("altitude_min"), data.get("altitude_max")),
        "ref_rrid": (data.get("ref_rrid") or "").strip(),
        "direct_submit": bool(data.get("direct_submit", False)),
        "pace_profile": (data.get("pace_profile") or "shape").strip() or "shape",
    }
    if "track_id" in data:
        overrides["track_id"] = data["track_id"]

    return _template_manager.apply_template(
        template_id=data.get("template_id"),
        overrides=overrides,
    )


def generate_daily():
    """每日范围生成"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "无效的请求数据"}), 400

    try:
        config = _parse_generate_request(data)
        start = datetime.datetime.strptime(data["start_date"], "%Y-%m-%d").date()
        end = datetime.datetime.strptime(data["end_date"], "%Y-%m-%d").date()
        min_km = float(data["min_km"])
        _merge_global_profile(data, config)  # B1：全局设备配置（城市/海拔/形态/输出/设备）
        max_km = float(data["max_km"])

        from src.generation_engine import GenerationEngine

        engine = GenerationEngine(_config_manager)
        _dur_min = data.get("duration_min")
        _dur_min = float(_dur_min) if _dur_min else 0
        # A/B/D 也能看完整报告 + 直接上传：生成每个文件的 HTML 报告
        config.create_report = True
        results = engine.generate_daily(start, end, min_km, max_km, config, duration_min=_dur_min)

        _cleanup_old_jobs()

        job_id = (
            f"gen_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
            f"_{uuid.uuid4().hex[:6]}"
        )
        _generation_jobs[job_id] = results

        return jsonify({
            "job_id": job_id,
            "status": "complete",
            "total_files": len(results),
            "files": [_result_to_dict(r) for r in results],
            "download_url": f"/api/download/{job_id}",
            # 多文件：第一个文件的完整报告 HTML，供「查看完整报告」模态框（对照官方）
            "report_html": _read_report(getattr(results[0], "report_path", "") or "") if results else "",
            "report_path": (getattr(results[0], "report_path", "") or "") if results else "",
        })
    except Exception as e:
        logger.error("生成失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def generate_total():
    """总公里数生成"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "无效的请求数据"}), 400

    try:
        config = _parse_generate_request(data)
        config.weekend_factor = data.get("weekend_factor", config.weekend_factor)
        config.rest_days_per_week = data.get(
            "rest_days_per_week", config.rest_days_per_week
        )
        _merge_global_profile(data, config)  # B1：全局设备配置
        config.min_daily_km = data.get("min_daily_km", config.min_daily_km)
        config.max_daily_km = data.get("max_daily_km", config.max_daily_km)

        start = datetime.datetime.strptime(data["start_date"], "%Y-%m-%d").date()
        end = datetime.datetime.strptime(data["end_date"], "%Y-%m-%d").date()
        total_km = float(data["total_km"])

        from src.generation_engine import GenerationEngine

        engine = GenerationEngine(_config_manager)
        _dur_min = data.get("duration_min")
        _dur_min = float(_dur_min) if _dur_min else 0
        # B 也能看完整报告 + 直接上传：生成每个文件的 HTML 报告
        config.create_report = True
        results = engine.generate_total(start, end, total_km, config, duration_min=_dur_min)

        _cleanup_old_jobs()

        job_id = (
            f"gen_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
            f"_{uuid.uuid4().hex[:6]}"
        )
        _generation_jobs[job_id] = results

        return jsonify({
            "job_id": job_id,
            "status": "complete",
            "total_files": len(results),
            "files": [_result_to_dict(r) for r in results],
            "download_url": f"/api/download/{job_id}",
            "report_html": _read_report(getattr(results[0], "report_path", "") or "") if results else "",
            "report_path": (getattr(results[0], "report_path", "") or "") if results else "",
        })
    except Exception as e:
        logger.error("生成失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def generate_single():
    """单文件生成"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "无效的请求数据"}), 400

    try:
        config = _parse_generate_request(data)
        date = datetime.datetime.strptime(data["date"], "%Y-%m-%d").date()
        distance = float(data["distance"])
        _merge_global_profile(data, config)  # B1：全局设备配置

        # GUI「跑多久」手输：只设开始时间+时长，配速反推（时长/距离*60），锁配速
        _dur_min = data.get("duration_min")
        # 方案A：总时长、配速区间、配速形态三者并行——
        #   总时长定平均配速，配速区间做护栏（平均配速落区间外→拒绝，防矛盾假数据），
        #   形态在平均配速附近做快慢冲分布。
        _dur_min_val = 0.0
        if _dur_min:
            _dur_min_val = float(_dur_min)
        if _dur_min:
            if _dur_min > 0 and distance > 0:
                _pace = round(_dur_min / distance, 2)
                # 配速区间护栏：填了区间且平均配速落区间外 → 拒绝（不生成矛盾数据）
                _pmin = data.get("single_pace_min")
                _pmax = data.get("single_pace_max")
                _lo = _hi = None
                if _pmin and float(_pmin) > 0:
                    _lo = float(_pmin)
                if _pmax and float(_pmax) > 0:
                    _hi = float(_pmax)
                if _lo is not None and _hi is not None and _lo < _hi:
                    if not (_lo - 0.05 <= _pace <= _hi + 0.05):
                        return jsonify({
                            "error": ("总时长 %g min ÷ %g km = 平均配速 %.1f'，"
                                       "超出你设的配速区间 %.1f~%.1f'。请调整总时长或放宽区间。"
                                       % (_dur_min, distance, _pace, _lo, _hi)),
                        }), 400
                # 区间护栏通过：用平均配速 ± 形态波动带（让快慢冲落在区间内）
                if _lo is not None and _hi is not None:
                    config.min_pace = round(max(_lo, _pace - (_hi - _lo) * 0.5), 3)
                    config.max_pace = round(min(_hi, _pace + (_hi - _lo) * 0.5), 3)
                else:
                    # 没填区间：围绕均值小幅波动（旧行为）
                    _spread = max(0.05, _pace * 0.035)
                    config.min_pace = round(_pace - _spread, 3)
                    config.max_pace = round(_pace + _spread, 3)
                config.enable_pace_fluctuation = True
        else:
            # 每公里配速区间（最快~最慢 min/km）：填了则优先，区间内随机取一次配速
            _pmin = data.get("single_pace_min")
            _pmax = data.get("single_pace_max")
            if _pmin and _pmax and float(_pmin) > 0 and float(_pmax) > 0:
                lo, hi = min(float(_pmin), float(_pmax)), max(float(_pmin), float(_pmax))
                config.min_pace = lo
                config.max_pace = hi
            elif _pmin and float(_pmin) > 0:
                config.min_pace = config.max_pace = float(_pmin)
            else:
                # 未填区间 → 回退到单配速 single-pace（留空则沿用默认区间）
                _ps = data.get("pace")
                if _ps and float(_ps) > 0:
                    config.min_pace = config.max_pace = float(_ps)

        from src.generation_engine import GenerationEngine

        engine = GenerationEngine(_config_manager)
        result = engine.generate_single(date, distance, config)

        _cleanup_old_jobs()

        job_id = (
            f"gen_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
            f"_{uuid.uuid4().hex[:6]}"
        )
        _generation_jobs[job_id] = [result]

        _report_html = _read_report(getattr(result, "report_path", "") or "")
        return jsonify({
            "job_id": job_id,
            "status": "complete",
            "total_files": 1,
            "files": [_result_to_dict(result)],
            "download_url": f"/api/download/{job_id}",
            "report_html": _report_html,
            "report_path": getattr(result, "report_path", "") or "",
        })
    except Exception as e:
        logger.error("生成失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def generate_dates():
    """指定日期批量生成"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "无效的请求数据"}), 400

    try:
        config = _parse_generate_request(data)
        dates_raw = data.get("dates", [])
        if not dates_raw or not isinstance(dates_raw, list):
            return jsonify({"error": "请至少选择一个日期"}), 400
        _merge_global_profile(data, config)  # B1：全局设备配置

        # 逐元素校验类型与格式，避免 TypeError/ValueError 落入兜底 500 泄露异常文本
        dates = []
        for d in dates_raw:
            if not isinstance(d, str):
                return jsonify({"error": f"日期 {d!r} 无效，应为 YYYY-MM-DD 格式的字符串"}), 400
            try:
                dates.append(datetime.datetime.strptime(d, "%Y-%m-%d").date())
            except ValueError:
                return jsonify({"error": f"日期 {d} 无效，应为 YYYY-MM-DD 格式"}), 400
        # 去重排序：重复日期会生成同名文件相互覆盖，导致 total_files 虚高、ZIP 内出现重名条目
        dates = sorted(set(dates))
        min_km = float(data["min_km"])
        max_km = float(data["max_km"])

        from src.generation_engine import GenerationEngine

        engine = GenerationEngine(_config_manager)
        # D 也能看完整报告 + 直接上传：生成每个文件的 HTML 报告
        config.create_report = True
        results = engine.generate_dates(dates, min_km, max_km, config)

        _cleanup_old_jobs()

        if not results:
            # 全部日期生成失败（如开始时间晚于结束时间），不注册任务、不提供下载入口
            return jsonify({"error": "生成失败：所有日期均未成功生成文件，请检查配速与时间设置"}), 500

        job_id = (
            f"gen_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
            f"_{uuid.uuid4().hex[:6]}"
        )
        _generation_jobs[job_id] = results

        return jsonify({
            "job_id": job_id,
            "status": "complete",
            "total_files": len(results),
            "files": [_result_to_dict(r) for r in results],
            "download_url": f"/api/download/{job_id}",
            "report_html": _read_report(getattr(results[0], "report_path", "") or "") if results else "",
            "report_path": (getattr(results[0], "report_path", "") or "") if results else "",
        })
    except Exception as e:
        logger.error("生成失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def _cleanup_old_jobs(max_age_seconds: int = 3600) -> None:
    """清理过期的生成任务，释放内存和临时文件

    Args:
        max_age_seconds: 任务最大存活时间（秒），默认 1 小时
    """
    now = time.time()
    expired_ids = []

    for job_id in _generation_jobs:
        # job_id 格式: gen_YYYYMMDD_HHMMSS_xxxxxx
        try:
            ts_str = job_id.split("_")[1] + job_id.split("_")[2]
            job_ts = datetime.datetime.strptime(ts_str, "%Y%m%d%H%M%S").timestamp()
            if now - job_ts > max_age_seconds:
                expired_ids.append(job_id)
        except (IndexError, ValueError):
            # 格式不匹配的异常任务直接清理
            expired_ids.append(job_id)

    for job_id in expired_ids:
        results = _generation_jobs.pop(job_id, None)
        if results:
            # 清理可能残留的 ZIP 临时文件
            try:
                zip_path = os.path.join(
                    os.path.dirname(results[0].filepath),
                    f"{job_id}.zip",
                )
                if os.path.exists(zip_path):
                    os.remove(zip_path)
                    logger.debug("已清理临时 ZIP: %s", zip_path)
            except Exception as e:
                logger.debug("清理临时 ZIP 失败: %s", e)

    if expired_ids:
        logger.info("已清理 %d 个过期任务", len(expired_ids))


def download_files(job_id):
    """下载生成的文件"""
    # 每次下载前清理过期任务
    _cleanup_old_jobs()

    if job_id not in _generation_jobs:
        return jsonify({"error": "任务不存在或已过期，请重新生成"}), 404

    results = _generation_jobs[job_id]

    if not results:
        # 任务存在但没有成功生成的文件（如全部计划失败时注册的空结果）
        return jsonify({"error": "该任务没有可下载的文件"}), 400

    if len(results) == 1:
        filepath = results[0].filepath
        if not os.path.exists(filepath):
            _generation_jobs.pop(job_id, None)
            return jsonify({"error": "文件已过期，请重新生成"}), 410
        return send_file(filepath, as_attachment=True)

    # 多文件打包为 ZIP
    zip_path = os.path.join(
        os.path.dirname(results[0].filepath),
        f"{job_id}.zip",
    )

    # 验证源文件存在
    missing = [r for r in results if not os.path.exists(r.filepath)]
    if missing:
        _generation_jobs.pop(job_id, None)
        return jsonify({"error": "部分文件已过期，请重新生成"}), 410

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in results:
            zf.write(r.filepath, os.path.basename(r.filepath))

    # send_file 对普通文件是同步读取，响应构建完成后才触发回调，时序安全
    @after_this_request
    def remove_zip(response):
        """请求结束后删除临时 ZIP 文件"""
        try:
            if os.path.exists(zip_path):
                os.remove(zip_path)
        except OSError as e:
            logger.debug("删除临时 ZIP 失败: %s", e)
        return response

    return send_file(zip_path, as_attachment=True)


def _parse_altitude_range(am, ax):
    """把 GUI 的海拔 min/max 解析成 (lo, hi) 元组；任一缺失 → None（用默认缓坡）。"""
    try:
        lo = float(am) if am is not None else None
        hi = float(ax) if ax is not None else None
        if lo is not None and hi is not None and hi > lo:
            return (lo, hi)
        return None
    except Exception:  # noqa: BLE001
        return None


def _build_submit_device(uid, data):
    """组装提交设备（外壳 + 自定义 device_id + 可选自定义系统/机型/品牌）。

    - device_preset=custom + device_shell_*  → build_shell 手输外壳
    - 其它 preset → 预设外壳
    - device_custom（识别到的真机 device_id）优先，写进外壳 device_id（安全稳定）
    返回 (flow, device_id_used)；设备不可用异常 → 502。
    """
    from src.submit import SubmitFlow, build_shell
    dev_preset = data.get("device_preset") or "android_redmi"
    preset = dev_preset
    if dev_preset == "custom" and (data.get("device_shell_model") or data.get("device_shell_os")):
        preset = build_shell(
            platform=data.get("device_shell_os") or "android",
            model=data.get("device_shell_model") or "",
            brand=data.get("device_shell_brand") or "",
            os_version=data.get("device_shell_osver") or "",
            physic_pixel=data.get("device_shell_ppixel"),
            logic_pixel=data.get("device_shell_lpixel"),
        )
    flow = SubmitFlow(uid=uid, allow_submit=False, preset=(preset if isinstance(preset, str) else None),
                      custom=(None if isinstance(preset, str) else preset))
    _dc = (data.get("device_custom") or "").strip()
    if _dc:
        flow.device.device_id_override = _dc
    return flow, (preset if isinstance(preset, str) else "custom-shell")


def _submit_device_spec(data):
    """返回 (preset, custom_shell)：preset 为预设名或 "custom"，custom_shell 为 build_shell 结果或 None。"""
    from src.submit import build_shell
    dev_preset = data.get("device_preset") or "android_redmi"
    if dev_preset == "custom" and (data.get("device_shell_model") or data.get("device_shell_os")):
        shell = build_shell(
            platform=data.get("device_shell_os") or "android",
            model=data.get("device_shell_model") or "",
            brand=data.get("device_shell_brand") or "",
            physic_pixel=data.get("device_shell_ppixel"),
            logic_pixel=data.get("device_shell_lpixel"),
        )
        return None, shell
    return dev_preset, None


def _read_report(path: str) -> str:
    """读报告 HTML；不存在/读失败返回空串（GUI 侧不显示报告按钮）。"""
    if not path:
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:  # noqa: BLE001
        logger.warning("报告读取失败: %s", path)
        return ""


def get_report(job_id: str):
    """GET /api/report/<job_id>：回该 job 的完整报告 HTML（GUI 内嵌 iframe 展示）。"""
    results = _generation_jobs.get(job_id) or []
    html, p = "", ""
    for r in results:
        p = getattr(r, "report_path", "") or ""
        html = _read_report(p)
        if html:
            break
    return jsonify({"html": html, "report_path": p if html else ""})


def detect_device():
    """GET /api/detect-device?phone=&password=：登录账号，拉该账号真实设备列表。

    返回 {ok, uid, devices:[{device_id, platform, device_name, last_active_ms}], count}。
    接口不可用安全降级（ok=false + 原因），绝不抛 500 崩 GUI。
    识别到的 device_id 可填入 GUI「设备外壳」自定义，让提交体用真机指纹（安全稳定）。
    """
    phone = (request.args.get("phone") or "").strip()
    password = request.args.get("password") or ""
    if not phone or not password:
        return jsonify({"ok": False, "error": "缺少账号/密码"}), 400
    try:
        from src.submit import platform_login, Client, SubmitFlow
        from src.submit.const import HOSTS
        dev_preset = request.args.get("device_preset") or "android_redmi"
        flow0 = SubmitFlow(uid=phone, allow_submit=False, preset=dev_preset)
        client = flow0.client
        try:
            sess = platform_login(client, phone, password, log=logger.info)
        except Exception as e:  # noqa: BLE001
            return jsonify({"ok": False, "error": "登录失败（接口不可用）: %s" % e}), 502
        client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))
        # 拉设备列表（只读）；接口路径按 v7 协议，缺失字段安全回退
        try:
            # B2：旧 /api/v78/user/device/list 已下线（404）。改走 Neko 现行
            # /api/v41/user/HomePageInfo（登录 profile，含 uid 侧身份）；设备
            # 指纹用本地持久化的 device_id 兜底（Neko 亦如此，不靠服务端设备列表）。
            raw = client.request("POST", HOSTS["run"] + "/api/v41/user/HomePageInfo", {})
            from src.submit.client import expect_ok
            biz = expect_ok(raw)
            data = biz.get("data") or {}
            if isinstance(data, str):
                import json as _json
                try: data = _json.loads(data)
                except Exception: data = {}
            # 本地持久化 device_id（与提交一致，Neko 同样不靠服务端设备列表）
            try:
                from src.submit.client import DeviceProfile as _DP
                local_dev = _DP(scope=phone)
            except Exception:  # noqa: BLE001
                local_dev = None
            profile = data if isinstance(data, dict) else {}
            devices = []
            if local_dev is not None:
                devices.append({
                    "device_id": local_dev.device_id,
                    "platform": local_dev.platform,
                    "device_name": local_dev.device_name,
                    "last_active_ms": int(getattr(local_dev, "app_install_time", 0) or 0),
                    "source": "local_persisted",
                })
            # 追加本地持久化过的其他设备（曾登录过的，去重 device_id）
            try:
                _seen = {d["device_id"] for d in devices if d.get("device_id")}
                import glob as _glob
                _base = os.path.join(os.path.expanduser("~"), ".codex007")
                for _f in sorted(_glob.glob(os.path.join(_base, ".codex007-device-id*"))):
                    if _f.endswith(".token"):
                        continue
                    _name = os.path.basename(_f)
                    try:
                        _did = open(_f, "r", encoding="utf-8").read().strip()
                    except OSError:
                        _did = ""
                    if not _did or _did in _seen:
                        continue
                    _scope = _name[len(".codex007-device-id-"):] if _name.startswith(".codex007-device-id-") else ""
                    _seen.add(_did)
                    devices.append({
                        "device_id": _did,
                        "platform": "android",
                        "device_name": "历史登录设备" + (("（账号…%s）" % _scope[-4:]) if _scope else "（全局）"),
                        "has_token": os.path.isfile(_f + ".token"),
                        "source": "local_history",
                    })
            except Exception:  # noqa: BLE001 - 历史扫描失败不阻塞识别
                pass
            if profile:
                return jsonify({
                    "ok": True, "uid": sess["uid"], "devices": devices,
                    "count": len(devices),
                    "profile": {k: profile.get(k) for k in ("name", "weight", "uid") if k in profile},
                })
            return jsonify({"ok": True, "uid": sess["uid"], "devices": devices, "count": len(devices)})
        except Exception as e:  # noqa: BLE001
            # 设备接口不可用：仍回登录成功 + 空设备（GUI 显示「识别失败，可用预设」）
            return jsonify({"ok": True, "uid": sess["uid"], "devices": [], "count": 0,
                           "note": "设备列表接口不可用（%s）" % e}), 200
    except Exception as e:  # noqa: BLE001
        logger.error("detect_device 失败: %s", e, exc_info=True)
        return jsonify({"ok": False, "error": str(e)}), 500


# ── 设备信息页（对齐 Neko「设备信息」tab：集中管设备指纹，UUID 恒定复用）──
# 机型/系统随机池（稳定常见真机口径）
_DEV_IOS_OS = ["17.0", "17.5", "18.1", "18.2"]
_DEV_IOS_MODEL = ["iPhone", "iPhone 15", "iPhone 14", "iPhone 13 mini"]
_DEV_ANDROID_OS = ["12", "13", "14", "15"]
_DEV_ANDROID_MODEL = ["22081212C", "OPPO A96", "Xiaomi 13", "Redmi K60", "HUAWEI Mate 40", "vivo V2309A"]


def device_info():
    """GET /api/device-info：当前设备身份信息（只读展示 + 可选外壳）。
    返回 device_id（持久化 UUID）、外壳预设列表、默认城市/海拔、台账路径。"""
    import os as _os
    from src.submit import PRESETS, list_presets, get_preset
    from src.submit.client import DeviceProfile
    prof = DeviceProfile()
    home = _os.path.join(_os.path.expanduser("~"), ".codex007")
    default = get_preset("android_redmi")
    return jsonify({
        "ok": True,
        "device_id": prof.device_id,
        "device_id_file": _os.path.join(home, ".codex007-device-id"),
        "ledger_dir": _os.path.join(home, "submissions"),
        "default_city": "冰岛",
        "presets": list_presets(),
        "default_preset": "android_redmi",
        "default_shell": {
            "platform": default.platform, "model": default.device_name,
            "os_version": default.os_version, "physic_pixel": default.physic_pixel,
            "logic_pixel": default.logic_pixel, "cpu_model": default.cpu_model,
        },
    })


def device_info_random():
    """POST /api/device-info/random：整套随机（Neko randomize）——按平台随机一套稳定外壳。
    返回外壳 spec（前端回填到表单）；实际生效仍走「保存/应用」，UUID 保持不变。"""
    import random as _rnd
    from src.submit import build_shell
    data = request.get_json(silent=True) or {}
    plat = (data.get("platform") or "android").lower()
    is_ios = plat.startswith("ios") or plat == "iphone"
    if is_ios:
        model = _rnd.choice(_DEV_IOS_MODEL)
        osv = _rnd.choice(_DEV_IOS_OS)
        brand = "Apple"
        pp, lp, cpu = "1179x2556", "393x873", "arm64e"
    else:
        model = _rnd.choice(_DEV_ANDROID_MODEL)
        osv = _rnd.choice(_DEV_ANDROID_OS)
        brand = "Android"
        pp, lp, cpu = "1080x2400", "393x873", "arm64-v8a"
    shell = build_shell(platform=plat, model=model, brand=brand, os_version=osv,
                       physic_pixel=pp, logic_pixel=lp, cpu_model=cpu)
    logger.info("√ 设备随机：生成 %s · %s (%s)，UUID 不变", plat, model, osv)
    return jsonify({
        "ok": True,
        "platform": plat, "model": model, "brand": brand, "os_version": osv,
        "physic_pixel": pp, "logic_pixel": lp, "cpu_model": cpu,
        "device_name": shell.device_name, "user_agent": shell.user_agent,
        "note": "已生成随机外壳（UUID 不变，保存/应用后才生效）",
    })


# ── 全局设备配置（B1）：config/device_profile.json，A/B/C/D 生成与提交都读它 ──
# 改一次设备信息 tab → 写这份 → 四种模式生成/提交都跟随（不再只在 single 表单里）。
_DEV_PROFILE_DEFAULTS = {
    "platform": "android",
    "device_preset": "android_redmi",
    "device_custom": "",
    "device_id_form": "raw",
    "shell_model": "", "shell_brand": "", "shell_osver": "",
    "shell_ppixel": "", "shell_lpixel": "",
    "city": "冰岛",
    # 起点经纬度锚点（Neko anchor_lat/lon 对齐）：轨迹整体平移到这里，
    # 提交的城市+坐标一致。city 默认「冰岛」是占位，提交前校验会拦截默认值。
    "anchor_lat": "", "anchor_lng": "",
    "altitude_min": "", "altitude_max": "",
    "ref_rrid": "",
    "pace_min": "", "pace_max": "",
    "pace_profile": "shape",
    "output_format": "fit",
    "weight_kg": "68",
}


def _dev_profile_path() -> str:
    return os.path.join(paths.get_config_dir(), "device_profile.json")


def _load_dev_profile() -> dict:
    p = _dev_profile_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            merged = dict(_DEV_PROFILE_DEFAULTS)
            merged.update({k: v for k, v in (data or {}).items() if k in _DEV_PROFILE_DEFAULTS})
            return merged
        except Exception:  # noqa: BLE001
            return dict(_DEV_PROFILE_DEFAULTS)
    return dict(_DEV_PROFILE_DEFAULTS)


def _save_dev_profile(data: dict) -> dict:
    p = _dev_profile_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    merged = _load_dev_profile()
    for k in _DEV_PROFILE_DEFAULTS:
        if k in data:
            merged[k] = data[k]
    with open(p, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged


def _merge_global_profile(data: dict, config) -> None:
    """B1：把全局设备配置作为基础填进 config；请求里显式给的字段优先覆盖。
    这样 A/B/C/D 生成 + 直接提交，改一次设备信息 tab 就全局跟随。"""
    prof = _load_dev_profile()
    # 设备外壳：请求没显式给预设才用全局（预设/自定义/外壳字段）
    if not (data.get("device_preset") or "").strip():
        config.device_preset = prof.get("device_preset") or "android_redmi"
        if (prof.get("device_custom") or "").strip():
            config.device_custom = prof.get("device_custom")
    # UUID 上传形态：请求没显式给就补全局（raw/lower/neko）
    _form_req = str(data.get("device_id_form") or "").strip()
    if not _form_req:
        config.device_id_form = prof.get("device_id_form") or "raw"
    else:
        config.device_id_form = _form_req
    # 城市/海拔/参考/形态/输出：请求没显式覆盖就补全局（与预设判断解耦，
    # 修"GUI 总传预设导致全局城市/海拔/形态/输出不生效"的 bug）
    if not (data.get("city") or "").strip():
        config.city = prof.get("city") or "冰岛"
    # 起点经纬度锚点（Neko anchor 对齐）：请求没显式给就补全局 device_profile 的值，
    # 让轨迹整体平移到该点，提交坐标+城市一致。
    _lat_req = str(data.get("anchor_lat") or "").strip()
    _lng_req = str(data.get("anchor_lng") or "").strip()
    _lat_prof = str(prof.get("anchor_lat") or "").strip()
    _lng_prof = str(prof.get("anchor_lng") or "").strip()
    _lat = _lat_req or _lat_prof
    _lng = _lng_req or _lng_prof
    if _lat and _lng:
        try:
            config.anchor_lat = float(_lat)
            config.anchor_lng = float(_lng)
        except ValueError:
            pass
    _alt_min = str(prof.get("altitude_min") or "").strip()
    _alt_max = str(prof.get("altitude_max") or "").strip()
    if (not data.get("altitude_min") and not data.get("altitude_max")) and (_alt_min or _alt_max):
        config.altitude_range = _parse_altitude_range(_alt_min, _alt_max)
    if not (data.get("ref_rrid") or "").strip() and (prof.get("ref_rrid") or "").strip():
        config.ref_rrid = prof.get("ref_rrid")
    if not (data.get("pace_profile") or "").strip():
        config.pace_profile = prof.get("pace_profile") or "shape"
    if not (data.get("output_format") or "").strip():
        config.output_format = prof.get("output_format") or "fit"
    # 配速区间：全局配置填了则补进 config（请求体没显式给区间时才用）
    _gp_min = str(prof.get("pace_min") or "").strip()
    _gp_max = str(prof.get("pace_max") or "").strip()
    if not (data.get("single_pace_min") or data.get("single_pace_max")
            or data.get("min_pace") or data.get("max_pace")):
        if _gp_min:
            try:
                config.min_pace = float(_gp_min)
            except ValueError:
                pass
        if _gp_max:
            try:
                config.max_pace = float(_gp_max)
            except ValueError:
                pass
    # 体重：请求体显式给了（表单输入）优先；没给则补全局 device_profile 的值
    _gw_req = str(data.get("weight_kg") or "").strip()
    if _gw_req:
        try:
            config.weight_kg = float(_gw_req)
        except ValueError:
            pass
    else:
        _gw = str(prof.get("weight_kg") or "").strip()
        if _gw:
            try:
                config.weight_kg = float(_gw)
            except ValueError:
                pass


def device_profile_get():
    """GET /api/device-profile：读全局设备配置（A/B/C/D 共用的默认设备/城市/海拔/形态/输出）。"""
    prof = _load_dev_profile()
    # E1：若带 phone 参数，返回该账号 scope 的 device_id（与上传真实一致）
    phone = (request.args.get("phone") or "").strip()
    from src.submit.client import DeviceProfile
    if phone:
        try:
            dp = DeviceProfile(scope=phone)
            prof["device_id_account"] = dp.device_id
            prof["device_id_scope"] = phone
        except Exception:  # noqa: BLE001
            prof["device_id_account"] = ""
    else:
        try:
            prof["device_id_account"] = DeviceProfile().device_id
            prof["device_id_scope"] = ""
        except Exception:  # noqa: BLE001
            prof["device_id_account"] = ""
    return jsonify({"ok": True, **prof})


def device_history():
    """GET /api/device-history：列出本地持久化过的设备指纹（曾登录过的设备）。

    服务端设备列表接口已下线，改扫本地 ~/.codex007/ 下的 device-id 文件
    （含账号 scope 的 .codex007-device-id-<sha8>）+ .token 文件。
    返回 {ok, devices:[{device_id, scope, has_token, path}], count}。
    GUI 据此可列出"之前登录过的设备"，自定义直接选。
    """
    from src.submit.client import short_hash
    import glob
    base = os.path.join(os.path.expanduser("~"), ".codex007")
    devices = []
    if os.path.isdir(base):
        # 全局 + 账号 scope 的 device-id 文件（排除 .token 后缀的 token 文件）
        for f in sorted(glob.glob(os.path.join(base, ".codex007-device-id*"))):
            if f.endswith(".token"):
                continue
            name = os.path.basename(f)
            scope = ""
            if name.startswith(".codex007-device-id-"):
                scope = name[len(".codex007-device-id-"):]
            try:
                did = open(f, "r", encoding="utf-8").read().strip()
            except OSError:
                did = ""
            has_tok = os.path.isfile(f + ".token")
            devices.append({
                "device_id": did,
                "scope": scope,
                "has_token": has_tok,
                "path": f,
                "source": "local_history",
                "platform": "android",
                "device_name": "历史登录设备" + (("（…%s）" % scope[-4:]) if scope else "（全局）"),
            })
    return jsonify({"ok": True, "devices": devices, "count": len(devices)})


def device_profile_save():
    """POST /api/device-profile：保存全局设备配置（设备信息 tab「应用外壳/恢复默认」写入）。"""
    data = request.get_json(silent=True) or {}
    merged = _save_dev_profile(data)
    logger.info("√ 保存全局设备配置：预设=%s 城市=%s 形态=%s 输出=%s",
                merged.get("device_preset"), merged.get("city"),
                merged.get("pace_profile"), merged.get("output_format"))
    # 保存即校验城市+经纬度（Neko 对齐）：城市空/==默认占位「冰岛」/经纬度没填 → 存下了
    # 但提交必被拦，所以这里给出 warning 提示，避免"冰岛默认值被存成真实配置"的误解。
    from src.core.helpers import is_configured_location, location_block_reason, DEFAULT_CITY_PLACEHOLDER
    _ok_loc = is_configured_location(
        merged.get("city", ""), merged.get("anchor_lat", ""), merged.get("anchor_lng", "")
    )
    _warn = ""
    if not _ok_loc:
        _warn = location_block_reason(
            merged.get("city", ""), merged.get("anchor_lat", ""), merged.get("anchor_lng", "")
        )
    return jsonify({"ok": True, "location_ok": _ok_loc, "location_warning": _warn, **merged})


def direct_submit():
    """POST /api/submit：GUI「直接上传」——登录→参考记录（手动 rrid 优先/自动达标）
    →生成同口径点位→自检+数据合理性校验→confirm=True 才真提交（fail-closed，
    数据不符拒传）；依赖/接口不可用安全降级 502，绝不发残缺写请求。"""
    import datetime as _dt
    import types

    data = request.get_json() or {}
    phone = (data.get("phone") or "").strip()
    password = data.get("password") or ""
    if not phone or not password:
        return jsonify({"error": "缺少账号/密码"}), 400
    # 城市+经纬度一致性校验（Neko 对齐）：城市留空 / ==默认占位「冰岛」/ 经纬度没填
    # → 直接拦，逼用户填真实城市+定位锚点，避免「默认城市当真实位置」的异地风控。
    from src.core.helpers import is_configured_location, location_block_reason, DEFAULT_CITY_PLACEHOLDER
    _city_chk = (data.get("city") or _load_dev_profile().get("city") or "").strip()
    _lat_chk = (data.get("anchor_lat") or _load_dev_profile().get("anchor_lat") or "").strip()
    _lng_chk = (data.get("anchor_lng") or _load_dev_profile().get("anchor_lng") or "").strip()
    if not is_configured_location(_city_chk, _lat_chk, _lng_chk):
        return jsonify({
            "error": "未配置城市/定位锚点：%s" % location_block_reason(_city_chk, _lat_chk, _lng_chk),
            "blocked_reason": "location_not_configured",
        }), 400
    try:
        from src.submit import platform_login, reference, SubmitFlow
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": "submit 依赖缺失: %s" % e}), 502

    try:
        uid = (data.get("uid") or "").strip()

        flow0, _dev_tag = _build_submit_device(uid or phone, data)
        client = flow0.client
        try:
            sess = platform_login(client, phone, password, log=logger.info)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": "登录失败（接口不可用）: %s" % e}), 502
        client.with_credentials(uid=sess["uid"], token=sess["token"],
                               unid=sess.get("unid"))

        # 参考记录：手动 rrid 优先，空则自动（达标）；不可用回退纯模型
        ref_rrid = (data.get("ref_rrid") or "").strip()
        anchor_spm = None
        try:
            if ref_rrid:
                anchor = reference.manual_reference(client, [int(ref_rrid)], log=logger.info)
            else:
                anchor = reference.auto_reference(client, log=logger.info)
            anchor_spm = getattr(anchor, "avg_step_freq", None) if getattr(anchor, "active", False) else None
        except Exception:  # noqa: BLE001
            anchor_spm = None

        # 生成点位（与 GUI 表单同口径）
        date_s = data.get("date") or ""
        distance = float(data.get("distance") or 0)
        if not date_s or distance <= 0:
            return jsonify({"error": "缺少日期/距离"}), 400
        args = types.SimpleNamespace(
            date=date_s, distance=distance,
            track=data.get("track_id") or "iceland_loop",
            pace=data.get("pace"),
            duration_min=float(data.get("duration_min") or 0),
            start_time=data.get("start_time") or "07:00",
            template=data.get("template_id"),
        )
        config = _parse_generate_request({
            "output_dir": "output", "include_track": True,
            "apply_correction": False, "enable_pace_fluctuation": True,
            "track_id": args.track,
            "device_preset": data.get("device_preset") or "android_redmi",
            "city": data.get("city") or "冰岛",
            "pace_profile": data.get("pace_profile") or "shape",
            # A/B/C/D 城市+经纬度一致：直接上传也带上请求里的锚点（没给则全局 _merge 补）
            "anchor_lat": data.get("anchor_lat"),
            "anchor_lng": data.get("anchor_lng"),
            "altitude_min": data.get("altitude_min"),
            "altitude_max": data.get("altitude_max"),
        })
        if args.duration_min > 0:
            _pace = round(args.duration_min / distance, 2)
            # 固定时长只锁均值/总时长，不锁波动；按配速形态保留每公里自然起伏
            _spread = max(0.05, _pace * 0.035)
            config.min_pace = round(_pace - _spread, 3)
            config.max_pace = round(_pace + _spread, 3)
            config.enable_pace_fluctuation = True
        # B1：直接提交也跟随全局设备配置（城市/海拔/参考/形态/输出，未显式给的补齐）
        _merge_global_profile(data, config)

        from main import _build_track_for_check
        from src.generation_engine import GenerationEngine

        engine = GenerationEngine(_config_manager)
        date_obj = _dt.datetime.strptime(args.date, "%Y-%m-%d").date()
        build = _build_track_for_check(args, engine, _template_manager, config,
                                       date_obj, cadence_anchor_spm=anchor_spm)
        if build is None:
            return jsonify({"error": "轨迹生成失败"}), 500
        points, total_dist, total_time, total_steps, start_ms, sb, tb, _tcx = build

        # 真提交流程：用与 flow0 相同的设备（外壳 + 自定义 device_id + 自定义系统/机型）
        _spreset, _sshell = _submit_device_spec(data)
        # 体重：表单显式给了优先，否则用全局设备配置（默认 68），进提交报文卡路里/功率
        _w_req = str(data.get("weight_kg") or "").strip()
        _w_prof = str(_load_dev_profile().get("weight_kg") or "").strip()
        _w = 68.0
        if _w_req:
            try:
                _w = float(_w_req)
            except ValueError:
                pass
        elif _w_prof:
            try:
                _w = float(_w_prof)
            except ValueError:
                pass
        flow = SubmitFlow(uid=uid or phone, allow_submit=bool(data.get("confirm", False)),
                          preset=_spreset, custom=_sshell, weight=_w)
        _dc2 = (data.get("device_custom") or "").strip()
        if _dc2:
            flow.device.device_id_override = _dc2
        flow.device.device_id_form = (data.get("device_id_form") or "raw").strip() or "raw"
        flow.client.with_credentials(uid=sess["uid"], token=sess["token"],
                                     unid=sess.get("unid"))
        res = flow.run(points, total_time, total_dist, total_steps,
                       start_ms, start_ms + total_time * 1000,
                       checkpoints=[], expected_interval_sec=5.0,
                       pace_range=(4.0, 10.0), step_range=(60, 250),
                       speed_buckets=sb, step_buckets=tb)
        return jsonify({
            "ok": res.ok,
            "dry_run": res.dry_run,
            "message": res.message,
            "blocked_reason": res.blocked_reason,
        })
    except Exception as e:  # noqa: BLE001
        logger.error("direct_submit 失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def submit_all():
    """POST /api/submit-all：批量上传某 job 生成的 N 天（多天/多日生成逐天上）。

    复用最近一次生成 job 的每条记录，按日期逐条登录→参考→生成点位→提交
    （默认 dry-run，confirm=True 才真提交；fail-closed，任一天数据不符即停）。
    单条走 /api/submit，多日才走这里。
    """
    import datetime as _dt
    import types

    data = request.get_json() or {}
    phone = (data.get("phone") or "").strip()
    password = data.get("password") or ""
    if not phone or not password:
        return jsonify({"error": "缺少账号/密码"}), 400
    job_id = (data.get("job_id") or "").strip()
    confirm = bool(data.get("confirm", False))

    # 取该 job 的生成结果（date/distance/duration）逐条提交
    results = _generation_jobs.get(job_id)
    if not results:
        return jsonify({"error": "未找到该 job 的生成记录，请重新生成后再上传"}), 400

    # 城市+经纬度一致性校验（同 /api/submit）
    from src.core.helpers import is_configured_location, location_block_reason
    _city_chk = (data.get("city") or _load_dev_profile().get("city") or "").strip()
    _lat_chk = (data.get("anchor_lat") or _load_dev_profile().get("anchor_lat") or "").strip()
    _lng_chk = (data.get("anchor_lng") or _load_dev_profile().get("anchor_lng") or "").strip()
    if not is_configured_location(_city_chk, _lat_chk, _lng_chk):
        return jsonify({
            "error": "未配置城市/定位锚点：%s" % location_block_reason(_city_chk, _lat_chk, _lng_chk),
            "blocked_reason": "location_not_configured",
        }), 400

    try:
        from src.submit import platform_login, reference, SubmitFlow
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": "submit 依赖缺失: %s" % e}), 502

    try:
        uid = (data.get("uid") or "").strip()
        flow0, _dev_tag = _build_submit_device(uid or phone, data)
        client = flow0.client
        try:
            sess = platform_login(client, phone, password, log=logger.info)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": "登录失败（接口不可用）: %s" % e}), 502
        client.with_credentials(uid=sess["uid"], token=sess["token"], unid=sess.get("unid"))

        # 参考记录（手动 rrid 优先 / 自动达标），整个批量共用一次
        ref_rrid = (data.get("ref_rrid") or "").strip()
        anchor_spm = None
        try:
            if ref_rrid:
                anchor = reference.manual_reference(client, [int(ref_rrid)], log=logger.info)
            else:
                anchor = reference.auto_reference(client, log=logger.info)
            anchor_spm = getattr(anchor, "avg_step_freq", None) if getattr(anchor, "active", False) else None
        except Exception:  # noqa: BLE001
            anchor_spm = None

        _spreset, _sshell = _submit_device_spec(data)
        _w_req = str(data.get("weight_kg") or "").strip()
        _w_prof = str(_load_dev_profile().get("weight_kg") or "").strip()
        _w = 68.0
        if _w_req:
            try:
                _w = float(_w_req)
            except ValueError:
                pass
        elif _w_prof:
            try:
                _w = float(_w_prof)
            except ValueError:
                pass

        from main import _build_track_for_check
        engine = GenerationEngine(_config_manager)

        total = len(results)
        ok_count = 0
        done = 0
        items = []
        for idx, result in enumerate(results):
            date_s = result.date.strftime("%Y-%m-%d")
            distance = result.distance_km
            duration_min = round(result.duration_seconds / 60.0, 1)
            base_cfg = {
                "output_dir": "output", "include_track": True,
                "apply_correction": False, "enable_pace_fluctuation": True,
                "track_id": data.get("track_id") or "iceland_loop",
                "device_preset": data.get("device_preset") or "android_redmi",
                "city": data.get("city") or "冰岛",
                "pace_profile": data.get("pace_profile") or "shape",
                "anchor_lat": data.get("anchor_lat"),
                "anchor_lng": data.get("anchor_lng"),
                "altitude_min": data.get("altitude_min"),
                "altitude_max": data.get("altitude_max"),
                "duration_min": duration_min,
                "start_time": data.get("start_time") or "07:00",
            }
            config = _parse_generate_request(base_cfg)
            if duration_min > 0:
                _pace = round(duration_min / distance, 2) if distance > 0 else 0
                _spread = max(0.05, _pace * 0.035)
                config.min_pace = round(_pace - _spread, 3)
                config.max_pace = round(_pace + _spread, 3)
                config.enable_pace_fluctuation = True
            _merge_global_profile(base_cfg, config)

            args = types.SimpleNamespace(
                date=date_s, distance=distance,
                track=data.get("track_id") or "iceland_loop",
                pace=None,
                duration_min=duration_min,
                start_time=data.get("start_time") or "07:00",
                template=data.get("template_id"),
            )
            date_obj = _dt.datetime.strptime(date_s, "%Y-%m-%d").date()
            build = _build_track_for_check(args, engine, _template_manager, config,
                                           date_obj, cadence_anchor_spm=anchor_spm)
            if build is None:
                items.append({"date": date_s, "ok": False, "message": "轨迹生成失败", "index": idx})
                continue
            points, total_dist, total_time, total_steps, start_ms, sb, tb, _tcx = build

            flow = SubmitFlow(uid=uid or phone, allow_submit=confirm,
                              preset=_spreset, custom=_sshell, weight=_w)
            _dc2 = (data.get("device_custom") or "").strip()
            if _dc2:
                flow.device.device_id_override = _dc2
            flow.client.with_credentials(uid=sess["uid"], token=sess["token"],
                                         unid=sess.get("unid"))
            res = flow.run(points, total_time, total_dist, total_steps,
                           start_ms, start_ms + total_time * 1000,
                           checkpoints=[], expected_interval_sec=5.0,
                           pace_range=(4.0, 10.0), step_range=(60, 250),
                           speed_buckets=sb, step_buckets=tb)
            if res.ok:
                ok_count += 1
            done += 1
            items.append({"date": date_s, "index": idx, "ok": res.ok,
                          "dry_run": res.dry_run, "message": res.message,
                          "blocked_reason": res.blocked_reason})
            # fail-closed：某天被拦（数据不符/风控）→ 停止后续，避免连环异常提交
            if (res.blocked_reason and not res.dry_run) or (not res.ok and not res.dry_run):
                items[-1]["stopped"] = True
                break

        return jsonify({
            "ok": ok_count == done and done > 0,
            "total": total, "submitted": done, "ok_count": ok_count,
            "dry_run": not confirm,
            "items": items,
            "message": "已提交 %d/%d 天（%s）" % (ok_count, total, "dry-run" if not confirm else "真提交"),
        })
    except Exception as e:  # noqa: BLE001
        logger.error("submit_all 失败: %s", e, exc_info=True)
        return jsonify({"error": str(e)}), 500


def _result_to_dict(result: GenerationResult) -> dict:
    """将生成结果转换为字典

    Args:
        result: 生成结果对象

    Returns:
        结果字典
    """
    return {
        "filename": os.path.basename(result.filepath),
        "date": result.date.strftime("%Y-%m-%d"),
        "distance_km": result.distance_km,
        "pace_min_per_km": result.pace_min_per_km,
        "duration_seconds": result.duration_seconds,
        "calories": result.calories,
    }


# ---------------------------------------------------------------------------
# 观察层 API（只读）：凭据经 ?phone=&password= 传入并落前端 localStorage；
# 服务端按手机号复用进程内会话。接口不可用 → 空结果（不报错、不崩）。
# ---------------------------------------------------------------------------

def _obs_creds():
    """从查询参数取 phone/password；缺 → (None, None)。"""
    return (request.args.get("phone") or "").strip(), (request.args.get("password") or "").strip()


def obs_login():
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone") or "").strip()
    password = str(data.get("password") or "")
    if not phone or not password:
        return jsonify({"ok": False, "error": "缺少手机号或密码"}), 400
    # B3：用 login_detail 拿真实失败原因（10121 多端锁 / 10175 账号密码错 / …）
    detail = web_observe.login_detail(phone, password)
    if not detail.get("ok"):
        return jsonify({"ok": False, "error": detail.get("error") or "登录失败"}), 401
    return jsonify({"ok": True, "uid": detail.get("uid"), "unid": detail.get("unid"), "token": detail.get("token")})


def obs_logout():
    data = request.get_json(silent=True) or {}
    server_ok = web_observe.logout(str(data.get("phone") or "").strip())
    return jsonify({"ok": True, "server_logout": server_ok})


def obs_records():
    phone, password = _obs_creds()
    return jsonify(web_observe.get_records(phone, password))


def obs_record_detail(rrid):
    phone, password = _obs_creds()
    return jsonify(web_observe.get_detail(phone, password, int(rrid)))


def obs_semester():
    phone, password = _obs_creds()
    return jsonify(web_observe.get_semester(phone, password) or {})


def obs_rank():
    phone, password = _obs_creds()
    kind = request.args.get("kind", "main")
    rtype = int(request.args.get("type", 1) or 1)
    sort = int(request.args.get("sort", 1) or 1)
    gender = int(request.args.get("gender", 1) or 1)
    date = request.args.get("date", "") or ""
    return jsonify(web_observe.get_rank(phone, password, kind, rtype, sort, gender, date))


def obs_cheat():
    phone, password = _obs_creds()
    return jsonify(web_observe.get_cheat(phone, password))


def obs_log():
    try:
        n = int(request.args.get("lines", 2000) or 2000)
    except ValueError:
        n = 2000
    return jsonify(web_observe.get_log_tail(n))


