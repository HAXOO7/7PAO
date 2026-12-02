#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用工具函数

作者: 猫娘幽浮喵
功能: 提供配速、时长、卡路里、开始时间等计算工具
"""

import random
import datetime
import logging

logger = logging.getLogger(__name__)


def generate_pace(min_pace: float, max_pace: float) -> float:
    """生成随机配速（分钟/公里）

    Args:
        min_pace: 最快配速（分钟/公里）
        max_pace: 最慢配速（分钟/公里）

    Returns:
        配速（分钟/公里）
    """
    return round(random.uniform(min_pace, max_pace), 2)


def calculate_duration(distance_km: float, pace_min_per_km: float) -> float:
    """根据距离和配速计算运动时间

    Args:
        distance_km: 距离（公里）
        pace_min_per_km: 配速（分钟/公里）

    Returns:
        运动时间（秒）
    """
    total_minutes = distance_km * pace_min_per_km
    return round(total_minutes * 60, 0)


def calculate_calories(distance_km: float, duration_seconds: float,
                       calories_per_km: float = 60.0) -> int:
    """估算消耗的卡路里

    简单计算：每公里约消耗 calories_per_km 卡路里，根据时间微调

    Args:
        distance_km: 距离（公里）
        duration_seconds: 运动时间（秒）
        calories_per_km: 每公里基础消耗（默认60）

    Returns:
        卡路里数
    """
    base_calories = distance_km * calories_per_km
    time_factor = 1.0 + (duration_seconds / 3600 - 0.5) * 0.1
    return int(base_calories * time_factor)


def official_kcal(weight: float, total_time: int, total_dis: float) -> int:
    """官方卡路里（Neko calorie.rs 对齐）。

    MET(配速 p 分/km) 分段：p<10 → 33/p+4.1；10≤p<12 → 102/p−3.7；p≥12 → 33.6/p+1；
    无位移 12。calorie = 体重 × MET × 时长(h)。MET 按 0.1 粒度取整。
    """
    km = total_dis / 1000.0
    if km <= 0:
        met = 12.0
    else:
        pace = (total_time / 60.0) / km
        if pace < 10.0:
            met = 33.0 / pace + 4.1
        elif pace < 12.0:
            met = 102.0 / pace - 3.7
        else:
            met = 33.6 / pace + 1.0
    met = round(met * 10.0) / 10.0
    return int(round(weight * met * (total_time / 3600.0)))


def official_power(weight: float, total_dis: float, total_time: int) -> int:
    """官方兜底功率（瓦）。Neko calorie.rs 对齐：avgPower = 1.1 × 体重 × v(m/s)。"""
    if total_time <= 0:
        return 0
    v = total_dis / total_time  # m/s
    return int(round(1.1 * weight * v))
def generate_start_time(date: datetime.date,
                        time_range: tuple[str, str] = ("06:00", "08:00")) -> datetime.datetime:
    """生成随机开始时间

    在指定的时间范围（精确到分钟）内随机生成一个开始时间。

    Args:
        date: 日期
        time_range: 开始时间范围（"HH:MM" 格式）

    Returns:
        随机开始时间
    """
    start_time = datetime.datetime.strptime(time_range[0], "%H:%M")
    end_time = datetime.datetime.strptime(time_range[1], "%H:%M")

    # 将时间转换为当天的分钟数以便随机
    start_minutes = start_time.hour * 60 + start_time.minute
    end_minutes = end_time.hour * 60 + end_time.minute

    total_minutes = random.randint(start_minutes, end_minutes)
    hour = total_minutes // 60
    minute = total_minutes % 60
    second = random.randint(0, 59)

    return datetime.datetime.combine(date, datetime.time(hour, minute, second))


# 城市默认占位值：提交校验时，城市==这个 视为「没认真填」，和空值一样拦截
# （对齐 Neko：默认城市「大连市」被禁用，必须改真实城市才能提交）。
DEFAULT_CITY_PLACEHOLDER = "冰岛"


def is_configured_location(city: str, lat, lng) -> bool:
    """城市+经纬度是否已配置成「真实位置」（Neko has_unconfigured_default_location 的反义）。

    判定为「未配置/不能用」的情况（任一成立即 False）：
      1. 城市为空
      2. 城市 == 默认占位「冰岛」
      3. 经纬度任一为空（必填）
      4. 经纬度超出合法范围
    全都不成立才返回 True（允许提交/生成）。
    """
    c = (city or "").strip()
    if not c:
        return False
    if c == DEFAULT_CITY_PLACEHOLDER:
        return False
    if lat in (None, "") or lng in (None, ""):
        return False
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
        return False
    return True


def location_block_reason(city: str, lat, lng) -> str:
    """未配置城市/经纬度时，给提交拦截用的中文原因（对齐 Neko 报错文案）。"""
    c = (city or "").strip()
    if not c:
        return "缺少城市：请填写本次跑步所在城市（不能留空，也不能用默认「冰岛」）"
    if c == DEFAULT_CITY_PLACEHOLDER:
        return "城市仍是默认占位「冰岛」：请改成真实城市再提交（对齐 Neko：默认城市禁止用作真实位置）"
    if lat in (None, "") or lng in (None, ""):
        return "缺少经纬度：请填写起点纬度/经度（必填，不能空）"
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        return "经纬度格式错误：需填数字（纬度 -90~90，经度 -180~180）"
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
        return "经纬度超出范围：纬度 -90~90，经度 -180~180"
    return ""
