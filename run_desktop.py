"""豆包写作本地桌面版启动入口。

默认启动本机 FastAPI 服务，并用 pywebview（Windows WebView2）打开独立桌面窗口；
如果系统没有 WebView2、pywebview 启动失败，或设置了 DOUBAO_USE_BROWSER=1，
则回退到系统默认浏览器。

环境变量：
- DOUBAO_NO_BROWSER=1：只启动本地服务，不打开窗口或浏览器（用于后台服务/自动化测试）。
- DOUBAO_USE_BROWSER=1：强制使用系统浏览器打开。
- DOUBAO_WEBVIEW_AUTOCLOSE_MS：测试用，桌面窗口打开后自动关闭的毫秒数。
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

_LOG_STREAM = None


def _setup_frozen_logging() -> None:
    """Windowed exe 没有控制台时，把 stdout/stderr 写到 data/logs/desktop.log。"""
    global _LOG_STREAM
    if not getattr(sys, "frozen", False):
        return
    try:
        log_dir = BASE_DIR / "data" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "desktop.log"
        if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
            backup = log_path.with_name("desktop.log.1")
            try:
                if backup.exists():
                    backup.unlink()
                log_path.replace(backup)
            except OSError:
                pass
        stream = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
        _LOG_STREAM = stream
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
    except Exception:
        # 日志初始化失败不应阻止应用启动。
        pass


_setup_frozen_logging()

import uvicorn  # noqa: E402

from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402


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


def wait_for_server(host: str, port: int, thread: threading.Thread, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    health_url = f"http://{host}:{port}/api/health"
    while time.time() < deadline:
        if not thread.is_alive():
            return False
        try:
            with socket.create_connection((host, port), timeout=0.3):
                pass
            try:
                with urllib.request.urlopen(health_url, timeout=1.0) as response:
                    if response.status >= 200:
                        return True
            except Exception:
                # 端口已监听但健康检查暂未返回时，稍后重试；超过宽限期才判定失败。
                if time.time() + 3.0 >= deadline:
                    return True
        except OSError:
            pass
        time.sleep(0.25)
    return False


def has_webview2_runtime() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg

        keys = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        )
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path) as key:
                    version, _ = winreg.QueryValueEx(key, "pv")
                    if str(version).strip():
                        return True
            except OSError:
                continue
    except Exception:
        return False
    return False


def show_error(message: str) -> None:
    print(f"[豆包写作] {message}", file=sys.stderr)
    if os.name == "nt" and getattr(sys, "frozen", False):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message[:2000], "豆包写作", 0x10)
        except Exception:
            pass


def open_desktop_window(url: str) -> bool:
    if os.name != "nt":
        return False
    if not has_webview2_runtime():
        print("[豆包写作] 未检测到 Microsoft Edge WebView2 Runtime，回退系统浏览器。")
        return False
    try:
        import webview
    except Exception as exc:
        print(f"[豆包写作] pywebview 不可用，回退系统浏览器：{exc}")
        return False

    storage_dir = BASE_DIR / "data" / "webview"
    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        storage_dir = None

    window = webview.create_window(
        "豆包写作",
        url,
        width=1360,
        height=900,
        min_size=(1024, 680),
        background_color="#f6f1e7",
        text_select=True,
    )

    start_kwargs = {
        "gui": "edgechromium",
        "debug": False,
        "private_mode": False,
    }
    if storage_dir is not None:
        start_kwargs["storage_path"] = str(storage_dir)

    auto_close_ms = 0
    try:
        auto_close_ms = int(os.environ.get("DOUBAO_WEBVIEW_AUTOCLOSE_MS", "0"))
    except ValueError:
        auto_close_ms = 0

    def _auto_close(win) -> None:
        time.sleep(max(auto_close_ms, 0) / 1000.0)
        try:
            win.destroy()
        except Exception:
            pass

    try:
        if auto_close_ms > 0:
            webview.start(_auto_close, window, **start_kwargs)
        else:
            webview.start(**start_kwargs)
        return True
    except Exception:
        print("[豆包写作] 桌面窗口启动失败，回退系统浏览器。")
        traceback.print_exc()
        return False


def main() -> int:
    port = resolve_port(settings.host, settings.port)
    url = f"http://{settings.host}:{port}"

    if os.environ.get("DOUBAO_NO_BROWSER") == "1":
        print(f"豆包写作本地服务已启动：{url}")
        uvicorn.run(app, host=settings.host, port=port, log_level="info")
        return 0

    config = uvicorn.Config(app, host=settings.host, port=port, log_level="info")
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, name="doubao-uvicorn", daemon=True)
    server_thread.start()

    if not wait_for_server(settings.host, port, server_thread):
        server.should_exit = True
        server_thread.join(timeout=3)
        show_error("本地服务启动失败，请查看 data/logs/desktop.log 或是否有端口/环境配置问题。")
        return 1

    print(f"豆包写作本地服务已启动：{url}")

    use_browser = os.environ.get("DOUBAO_USE_BROWSER") == "1"
    window_opened = False
    if not use_browser:
        window_opened = open_desktop_window(url)

    try:
        if not window_opened:
            print("[豆包写作] 使用系统浏览器打开。")
            threading.Thread(target=open_browser, args=(url,), daemon=True).start()
            while server_thread.is_alive():
                server_thread.join(timeout=0.5)
        else:
            print("[豆包写作] 桌面窗口已关闭，正在退出本地服务。")
    except KeyboardInterrupt:
        print("[豆包写作] 收到退出信号，正在停止本地服务。")
    finally:
        server.should_exit = True
        server_thread.join(timeout=3)
        if _LOG_STREAM is not None:
            try:
                _LOG_STREAM.close()
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())