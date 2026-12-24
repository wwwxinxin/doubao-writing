"""本地桌面版启动入口。

第一阶段使用 FastAPI + 系统浏览器运行；后续可替换为 pywebview/Tauri 窗口。
PyInstaller 打包时以本文件为入口，数据库和 .env 会放在可执行文件同级目录。
"""

from __future__ import annotations

import os
import socket
import threading
import time
import webbrowser

import uvicorn

from app.config import settings
from app.main import app


def is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex((host, port)) == 0


def resolve_port(host: str, preferred_port: int) -> int:
    # 开发时可能已经启动了 8765；打包版避免直接崩溃，自动寻找后续可用端口。
    for offset in range(20):
        port = preferred_port + offset
        if not is_port_in_use(host, port):
            return port
    raise RuntimeError(f"端口 {preferred_port}-{preferred_port + 19} 均被占用")


def open_browser(url: str) -> None:
    time.sleep(1.2)
    webbrowser.open(url)


if __name__ == "__main__":
    settings.port = resolve_port(settings.host, settings.port)
    url = f"http://{settings.host}:{settings.port}"

    if os.environ.get("DOUBAO_NO_BROWSER") != "1":
        threading.Thread(target=open_browser, args=(url,), daemon=True).start()

    print(f"豆包写作本地服务已启动：{url}")
    print("关闭此窗口或按 Ctrl+C 可停止服务。")

    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )
