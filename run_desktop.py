"""本地桌面版启动入口。

第一阶段使用 FastAPI + 系统浏览器运行；后续可替换为 pywebview/Tauri 窗口，
或使用 PyInstaller 打包成 Windows 可执行文件。
"""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from app.config import settings


def open_browser() -> None:
    time.sleep(1.2)
    url = f"http://127.0.0.1:{settings.port}"
    webbrowser.open(url)


if __name__ == "__main__":
    threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level="info",
    )
