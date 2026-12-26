"""
LaserTrace AI Studio (EzCad2 激光雕刻专版) — 独立桌面软件启动器
双击 EXE 后自动完成：
1. 检测单实例与可用本地端口，后台静默启动高精度矢量化计算核心（完全离线、免装 Python）
2. 自动以无地址栏独立软件窗口模式 (Edge/Chrome App Mode) 弹出主工作台界面
3. 提供轻量桌面服务控制器（支持一键重开主窗口、一键打开 [.AI 导出文件] 目录、安全彻底退出）
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import messagebox

from app import app, get_export_archive_dir, get_resource_dir


def enable_high_dpi() -> None:
    if sys.platform.startswith("win"):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def is_lasertrace_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.6) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("app") == "LaserTrace_EzCad2_AI_Studio"
    except Exception:
        return False
    return False


def find_available_port(start_port: int = 5050, max_tries: int = 30) -> int:
    for p in range(start_port, start_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start_port


def find_chromium_browser() -> str | None:
    """查找 Windows 10/11 自带 Edge 或 Chrome，用于以原生桌面软件窗口 (--app) 打开。"""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def open_studio_window(url: str) -> None:
    browser_exe = find_chromium_browser()
    if browser_exe:
        try:
            subprocess.Popen(
                [
                    browser_exe,
                    f"--app={url}",
                    "--window-size=1460,920",
                    "--disable-extensions",
                ],
                close_fds=True,
            )
            return
        except Exception:
            pass
    webbrowser.open(url)


def wait_and_launch_ui(url: str, port: int) -> None:
    for _ in range(50):
        if is_lasertrace_running(port):
            open_studio_window(url)
            return
        time.sleep(0.12)
    open_studio_window(url)


def run_flask_server(port: int) -> None:
    import logging
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)
    app.run(
        host="127.0.0.1",
        port=port,
        debug=False,
        use_reloader=False,
        threaded=True,
        load_dotenv=False,
    )


def build_control_window(url: str, port: int) -> None:
    root = tk.Tk()
    root.title("LaserTrace AI Studio — EzCad2 转换服务控制器")
    root.configure(bg="#0f172a")
    root.resizable(False, False)

    ico_path = os.path.join(get_resource_dir(), "app_icon.ico")
    if os.path.exists(ico_path):
        try:
            root.iconbitmap(ico_path)
        except Exception:
            pass

    w, h = 440, 255
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    root.geometry(f"{w}x{h}+{sw - w - 36}+{sh - h - 86}")

    # 标题栏
    lbl_title = tk.Label(
        root,
        text="LaserTrace AI Studio (EzCad2 专版)",
        font=("Microsoft YaHei UI", 13, "bold"),
        fg="#f8fafc",
        bg="#0f172a",
    )
    lbl_title.pack(pady=(16, 4))

    lbl_status = tk.Label(
        root,
        text=f"● 本地离线矢量化引擎运行中  |  端口: {port}",
        font=("Microsoft YaHei UI", 9),
        fg="#34d399",
        bg="#0f172a",
    )
    lbl_status.pack(pady=(0, 14))

    btn_frame = tk.Frame(root, bg="#0f172a")
    btn_frame.pack(fill="x", padx=28)

    btn_open = tk.Button(
        btn_frame,
        text="🖥  打开主软件工作台界面",
        font=("Microsoft YaHei UI", 10, "bold"),
        fg="#ffffff",
        bg="#2563eb",
        activebackground="#1d4ed8",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=8,
        command=lambda: open_studio_window(url),
    )
    btn_open.pack(fill="x", pady=4)

    def open_archive():
        out_dir = get_export_archive_dir()
        try:
            os.startfile(out_dir)
        except Exception as e:
            messagebox.showinfo("导出目录", f"导出文件保存在:\n{out_dir}\n({e})")

    btn_folder = tk.Button(
        btn_frame,
        text="📂  打开 [.AI 导出文件] 文件夹",
        font=("Microsoft YaHei UI", 10),
        fg="#e2e8f0",
        bg="#1e293b",
        activebackground="#334155",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=7,
        command=open_archive,
    )
    btn_folder.pack(fill="x", pady=4)

    def quit_app():
        root.destroy()
        os._exit(0)

    btn_quit = tk.Button(
        btn_frame,
        text="✖  彻底退出并关闭软件",
        font=("Microsoft YaHei UI", 9),
        fg="#fca5a5",
        bg="#1e293b",
        activebackground="#7f1d1d",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=6,
        command=quit_app,
    )
    btn_quit.pack(fill="x", pady=(6, 0))

    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.mainloop()


def run_self_test() -> int:
    """打包后自动化自检模式：验证所有动态链接库、模板静态文件、描摹算法与 .AI 导出 100% 正常。"""
    import io
    from core.sample_generator import generate_sample_image

    client = app.test_client()
    r_home = client.get("/")
    assert r_home.status_code == 200 and len(r_home.data) > 5000, "首页模板加载失败"

    sample = generate_sample_image("font_plate")
    r_tr = client.post(
        "/api/trace",
        data={"image": (io.BytesIO(sample), "selftest.png"), "target_width_mm": "50"},
        content_type="multipart/form-data",
    )
    assert r_tr.status_code == 200, f"描摹接口异常: {r_tr.data}"
    job_id = r_tr.get_json()["job_id"]

    r_ai = client.get(f"/api/download/{job_id}/ai")
    assert r_ai.status_code == 200 and r_ai.data.startswith(b"%!PS-Adobe-3.0"), ".AI 导出内容异常"
    print("SELF_TEST_PASSED_OK")
    return 0


def main() -> None:
    if "--self-test" in sys.argv:
        sys.exit(run_self_test())

    enable_high_dpi()
    get_export_archive_dir()

    # 若已在运行，直接唤醒主界面窗口，避免重复启动
    if is_lasertrace_running(5050):
        open_studio_window("http://127.0.0.1:5050")
        return

    port = find_available_port(5050)
    url = f"http://127.0.0.1:{port}"

    server_thread = threading.Thread(target=run_flask_server, args=(port,), daemon=True)
    server_thread.start()

    launcher_thread = threading.Thread(target=wait_and_launch_ui, args=(url, port), daemon=True)
    launcher_thread.start()

    build_control_window(url, port)


if __name__ == "__main__":
    main()
