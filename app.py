#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""codex007 - Web应用入口

作者: 猫娘幽浮喵
"""

import json
import logging
import os
import sys

try:
    from flask import Flask
except ImportError:
    print("错误: Flask 未安装。请运行: pip install flask")
    sys.exit(1)

from src.paths import get_config_dir
from web.routes import create_app


def load_web_config() -> tuple[str, int]:
    """从配置文件加载Web服务配置

    Returns:
        (host, port) 元组
    """
    config_path = os.path.join(get_config_dir(), "default_settings.json")
    if os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)
        host = config.get("web_host", "127.0.0.1")
        port = config.get("web_port", 5000)
        expose = bool(config.get("web_expose", False))
        # 安全闸门：只有显式对外公开(web_expose=true)才允许绑非本机地址；
        # 否则即便配置写了 0.0.0.0 也强制回落 127.0.0.1，避免误暴露到局域网。
        local = host in ("127.0.0.1", "localhost", "::1")
        if not expose and not local:
            logging.warning(
                "web_host=%s 但 web_expose=false，强制回落 127.0.0.1（不对外）", host
            )
            host = "127.0.0.1"
        elif expose and not local:
            logging.warning(
                "⚠ web 已对外公开（web_host=%s），局域网可见；已启用访问令牌 + 限流",
                host,
            )
        logging.info("Web配置已加载: host=%s, port=%d, expose=%s", host, port, expose)
        return host, port
    return "127.0.0.1", 5000


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    app = create_app()
    host, port = load_web_config()

    print("=" * 50)
    print("codex007 - Web界面")
    print(f"局域网访问 http://<本机IP>:{port}")
    print(f"本机访问 http://127.0.0.1:{port}")
    print("按 Ctrl+C 停止服务器")
    print("=" * 50)

    # debug 一律关闭（Werkzeug 调试器可被远程利用开 shell，绝不能开）；
    # use_reloader=False 防止多次生成后因文件句柄/内存累积导致进程崩溃
    app.run(debug=False, host=host, port=port, use_reloader=False)


if __name__ == "__main__":
    main()
