#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""设备身份预设（稳定机型 + 平台可切换）。

对齐 Neko HAXOO7/runOO7 · crypto/header.rs + api/model.rs：
- 平台不再写死 Android；可切 iOS（SWCampus/7.3.40 iPhone）或真实 Android 机型。
- device_id / MAC / android_id 仍由账号 scope 确定性派生（同账号恒定，避免 10121）。
- 安装时间按平台惯例（iOS 3 天 / Android 90 天前），不逐请求漂移。

预设只是「静态机型外壳」；真正的设备一致性靠持久化 device_id。
核心目标：安全稳定不异常。
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class DevicePreset:
    """一套稳定的设备外壳。"""
    preset: str
    platform: str            # "ios" | "android"
    app_version: str
    device_name: str         # 机型（服务端 deviceName 字段）
    os_version: str
    user_agent: str
    physic_pixel: str
    logic_pixel: str
    cpu_model: str
    install_days: int        # 安装时间惯例（iOS 3 / Android 90）


# 稳定预设（真实机型口径，UA 与 Neko 对齐）
PRESETS = {
    "ios_iphone15": DevicePreset(
        "ios_iphone15", "ios", "7.4.21", "iPhone", "18.1",
        "SWCampus/7.4.21 (iPhone; iOS 18.1; Scale/3.00)",
        "1290x2796", "430x932", "arm64-e", 3),
    "ios_iphone14": DevicePreset(
        "ios_iphone14", "ios", "7.4.21", "iPhone", "17.5",
        "SWCampus/7.4.21 (iPhone; iOS 17.5; Scale/3.00)",
        "1179x2556", "393x873", "arm64-e", 3),
    "ios_iphone13mini": DevicePreset(
        "ios_iphone13mini", "ios", "7.4.21", "iPhone", "17.0",
        "SWCampus/7.4.21 (iPhone; iOS 17.0; Scale/3.00)",
        "1242x2688", "375x812", "arm64e", 3),
    "android_redmi": DevicePreset(
        "android_redmi", "android", "7.4.21", "22081212C", "14",
        "Mozilla/5.0 (Linux; Android 14; 22081212C Build/UKQ1.231003.002) "
        "AppleWebKit/537.36 SWCampus/7.4.21",
        "1080x2400", "393x873", "arm64-v8a", 90),
    "android_xiaomi13": DevicePreset(
        "android_xiaomi13", "android", "7.4.21", "Xiaomi 13", "14",
        "Mozilla/5.0 (Linux; Android 14; Xiaomi 13 Build/SKQ1.240111.001) "
        "AppleWebKit/537.36 SWCampus/7.4.21",
        "1080x2400", "393x873", "arm64-v8a", 90),
    "android_oppo": DevicePreset(
        "android_oppo", "android", "7.4.21", "OPPO A96", "14",
        "Mozilla/5.0 (Linux; Android 14; OPPO A96 Build/UKQ1.240111.001) "
        "AppleWebKit/537.36 SWCampus/7.4.21",
        "1080x2412", "412x914", "arm64-v8a", 90),
}

# 默认建议（安全稳定，不异常）：真实 Android 机型
DEFAULT_PRESET = "android_redmi"


def list_presets() -> list:
    return sorted(PRESETS)


def get_preset(name: str) -> DevicePreset:
    return PRESETS[name] if name in PRESETS else PRESETS[DEFAULT_PRESET]


def custom_preset(preset: str, app_version: str = "7.4.21",
                 device_name: str = "Android Device", os_version: str = "14",
                 user_agent: str = "okhttp/4.12.0",
                 physic_pixel: str = "1080x2400", logic_pixel: str = "393x873",
                 cpu_model: str = "arm64-v8a", install_days: int = 90) -> DevicePreset:
    return DevicePreset(preset, "android", app_version, device_name, os_version,
                        user_agent, physic_pixel, logic_pixel, cpu_model, install_days)


def build_shell(platform: str, model: str, brand: str = "", os_version: str = "14",
               physic_pixel: str = None, logic_pixel: str = None,
               cpu_model: str = None, app_version: str = "7.4.21") -> DevicePreset:
    """GUI 自定义外壳：系统(ios/android) + 机型 + 品牌 + 系统版本 + 可选分辨率/CPU。

    留空项按平台惯例推导（iOS 走 arm64e + 像素推断，Android 走 arm64-v8a + 90 天安装）。
    核心仍是 device_id 持久化（按账号 scope）；外壳只是机型描述，安全稳定不异常。
    """
    plat = (platform or "").lower().strip()
    is_ios = plat.startswith("ios") or plat == "iphone" or plat.startswith("ipad")
    if is_ios:
        cpu = cpu_model or "arm64e"
        install_days = 3
        ua = "SWCampus/%s (iPhone; iOS %s; Scale/3.00)" % (app_version, os_version or "17.0")
    else:
        cpu = cpu_model or "arm64-v8a"
        install_days = 90
        ua = ("Mozilla/5.0 (Linux; Android %s; %s Build/UKQ1.231003.002) "
              "AppleWebKit/537.36 SWCampus/%s" % (os_version or "14", model or "Android Device", app_version))
    device_name = (brand + (" " + model if brand and model else "")) or model or ("iPhone" if is_ios else "Android Device")
    pp = physic_pixel or ("1179x2556" if is_ios else "1080x2400")
    lp = logic_pixel or ("393x873" if is_ios else "393x873")
    return DevicePreset(
        "custom", "ios" if is_ios else "android", app_version,
        device_name, os_version or ("17.0" if is_ios else "14"),
        ua, pp, lp, cpu, install_days,
    )
