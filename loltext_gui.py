"""自动同步对局并展示本地统计。"""

from __future__ import annotations

import argparse
from tray_status import Instance, rect, registered
from player_report import export_report, report_data
import queue
import time
import sys
import threading
from contextlib import closing
from pathlib import Path

from requests.exceptions import ConnectionError, HTTPError, Timeout

from history_stats import format_stats
from history_sync import sync_history, local_ids, backfill
from lcu_tracker import recover_queues, DEFAULT_LOL_DIRS, LCUClient, discover_lcu, init_db, parse_match, save_match

ENTRY = Path(sys.executable if getattr(sys, "frozen", False) else __file__)
DB_PATH = ENTRY.resolve().with_name("match_data.db")


# ── 系统托盘图标 ───────────────────────────────────

ICON_FILE = Path(__file__).resolve().with_name("loltext.ico")
COLOR_GRAY   = (80, 80, 90)     # 初始状态
COLOR_YELLOW = (200, 170, 110)  # 没有新增记录
COLOR_GREEN  = (80, 180, 100)   # 刚记录完
COLOR_RED    = (200, 80, 80)    # 出错

def remember_local_player(conn, client):
    try:
        player = client.current_summoner
    except (OSError, ValueError):
        return
    if not isinstance(player, dict):
        return
    sid = player.get("summonerId") or player.get("puuid")
    if sid and str(sid) != "0":
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS local_players (summoner_id TEXT PRIMARY KEY)")
            conn.execute("INSERT OR IGNORE INTO local_players VALUES (?)", (str(sid),))


def allow_optional_taskbar_filter(api):
    """Keep the OS filter unchanged if Windows denies Explorer restart notifications."""
    change_filter = api.ChangeWindowMessageFilterEx

    def optional(hwnd, message, action, info):
        try:
            return change_filter(hwnd, message, action, info)
        except PermissionError:
            if message != api.WM_TASKBARCREATED:
                raise
            return False

    api.ChangeWindowMessageFilterEx = optional


class TrayApp:
    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        self.lol_dir = None
        self._busy = threading.Lock()
        self._stop = threading.Event()
        self._tray = None
        self._icons = {}

    def _record(self):
        client = LCUClient(discover_lcu(self.lol_dir))
        matches = client.match_history(0, 1)
        if not matches:
            return "暂无对局记录", COLOR_YELLOW
        gid = matches[0].get("gameId") or matches[0].get("gameid")
        if not gid:
            raise ValueError("缺少对局 ID")
        parsed = parse_match(client.match_detail(gid))
        with closing(init_db(self.db_path)) as conn:
            count = save_match(conn, parsed)
        if not count:
            return f"对局 {gid} 已记录，跳过", COLOR_YELLOW
        return f"已记录对局 {gid}，{count} 人", COLOR_GREEN

    def _preview(self, stats):
        pass

    def _progress(self, seen, added, failed):
        pass

    def _sync(self):
        message, color = self._collect()
        export_report(self.db_path)
        return message, color

    def _collect(self):
        with closing(init_db(self.db_path)) as conn:
            try:
                client = LCUClient(discover_lcu(self.lol_dir))
            except RuntimeError:
                return "未连接客户端，稍后自动重试。\n" + format_stats(conn), COLOR_RED
            remember_local_player(conn, client)
            self._preview(format_stats(conn))
            result = sync_history(client, conn, self._progress)
            if not result.paused:
                recover_queues(conn, client)
            roots = [self.lol_dir] if self.lol_dir else DEFAULT_LOL_DIRS
            backfill(client, conn, local_ids(roots), result, self._progress)
            summary = (f"同步扫描 {result.seen}   新增 {result.added}   跳过 {result.skipped}   "
                       f"失败 {result.failed}")
            unknown = conn.execute("SELECT COUNT(*) FROM matches WHERE queue_id IS NULL").fetchone()[0]
            if unknown:
                summary += f"\n{unknown} 局队列未确认，暂不计入排位统计。"
            if result.warning:
                summary += "\n" + result.warning
            return summary + "\n\n" + format_stats(conn), COLOR_YELLOW if result.warning else COLOR_GREEN

    def _on_sync(self, icon, item):
        return self._start(self._sync, "同步历史")

    def _stats(self):
        with closing(init_db(self.db_path)) as conn:
            return format_stats(conn), None

    def _work(self, action, title):
        try:
            try:
                message, color = action()
            except (ConnectionError, Timeout):
                message, color = "客户端尚未就绪，请进入大厅并等待战绩加载后重试。", COLOR_RED
            except HTTPError as exc:
                code = exc.response.status_code if exc.response is not None else "?"
                message, color = f"客户端请求失败（HTTP {code}），请确认已登录且战绩可见。", COLOR_RED
            except Exception as exc:
                message, color = f"{title}失败：{exc}", COLOR_RED
            self._report(message, color, title)
        finally:
            self._busy.release()

    def _report(self, message, color, title):
        tray = self._tray
        if tray:
            if color in self._icons:
                tray.icon = self._icons[color]
            tray.notify(message, f"loltext — {title}")

    def _start(self, action, title):
        if not self._busy.acquire(blocking=False):
            return None
        worker = threading.Thread(target=self._work, args=(action, title), daemon=True)
        try:
            worker.start()
        except Exception:
            self._busy.release()
            raise
        return worker

    def _on_record(self, icon, item):
        return self._start(self._record, "记录")

    def _on_stats(self, icon, item):
        return self._start(self._stats, "统计")

class WindowApp(TrayApp):
    def __init__(self, db_path=DB_PATH):
        super().__init__(db_path)
        self.instance = None
        self.commands = queue.Queue()
        self.results = queue.Queue()
        self.progress = queue.Queue()
        self.preview = ""

    def _preview(self, stats):
        self.preview = "\n\n同步前的本地统计\n" + stats
        self.progress.put("正在获取客户端历史列表…" + self.preview)

    def _progress(self, seen, added, failed):
        self.progress.put(f"已扫描 {seen} 局    新增 {added} 局    失败 {failed} 局" + self.preview)

    def _report(self, message, color, title):
        self.results.put((message, color))

    def make_menu(self):
        from pystray import Menu, MenuItem

        def item(label, action, default=False):
            return MenuItem(label, lambda icon, entry: self.commands.put(action), default=default)

        return Menu(item("打开主窗口", "show", True),
                    item("同步全部历史", "sync"),
                    item("打开玩家报告", "report"),
                    Menu.SEPARATOR, item("退出", "quit"))

    def start_tray(self):
        from PIL import Image
        import pystray
        from pystray._win32 import win32
        original = win32.ChangeWindowMessageFilterEx
        allow_optional_taskbar_filter(win32)
        commands = self.commands

        class DesktopIcon(pystray.Icon):
            def _message(icon, code, flags, **kwargs):
                import ctypes
                data = win32.NOTIFYICONDATAW(
                    cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW),
                    hWnd=icon._hwnd, uID=1, uFlags=flags, **kwargs)
                ok = win32.Shell_NotifyIcon(code, data)
                if code == win32.NIM_ADD and not ok and not registered(rect(icon._hwnd, 1)):
                    raise OSError("Windows 未注册托盘图标")
                return ok


            def _on_notify(icon, wparam, lparam):
                if lparam == win32.WM_RBUTTONUP:
                    commands.put("menu")
                    return 0
                return super()._on_notify(wparam, lparam)

        with Image.open(ICON_FILE) as image:
            self._tray = DesktopIcon("loltext", image.convert("RGBA"), "loltext · 对局记录器", self.make_menu())

        def ready(icon):
            try:
                icon.visible = True
                self.commands.put("ready" if self.tray_available() else "unavailable")
            except Exception:
                self.commands.put("unavailable")

        def run():
            try:
                self._tray.run(setup=ready)
            except Exception:
                self.commands.put("unavailable")
            finally:
                win32.ChangeWindowMessageFilterEx = original

        threading.Thread(target=run, daemon=True).start()

    def tray_available(self):
        return bool(self._tray and self._tray._hwnd and registered(rect(self._tray._hwnd, 1)))

    def _open_report(self):
        with closing(init_db(self.db_path)) as conn:
            data = report_data(conn)
        export_report(self.db_path)
        self.commands.put(("view", data))
        return self._stats()

    def run(self):
        import tkinter as tk
        root = self.root = tk.Tk()
        root.title("loltext · 对局记录器")
        root.iconbitmap(str(ICON_FILE))
        root.configure(bg="#101e2b", padx=24, pady=22)
        root.resizable(False, False)
        font = "Microsoft YaHei UI"
        def label(text, size, color, bold=False):
            result = tk.Label(root, text=text, font=(font, size, "bold" if bold else "normal"),
                              bg="#101e2b", fg=color)
            result.pack(anchor="w")
            return result

        label("loltext    /    排位战绩", 16, "#edcc90", True)
        hint = label("每 5 分钟同步一次   ·   报告自动保存在程序目录", 9, "#abbfd0")
        status = tk.Label(root, text="正在读取本地战绩…", font=(font, 10), bg="#192e40",
                          fg="#e3edf5", anchor="nw", justify="left", padx=15, pady=14,
                          width=62, height=16, wraplength=530)
        status.pack(fill="x", pady=14)
        footer = label("正在启动托盘…", 9, "#a9c2d7")
        bar = tk.Frame(root,bg="#101e2b")
        bar.pack(fill="x",pady=(14,0))
        ready = False

        def submit(action, title):
            if self._start(action, title):
                for widget in actions:
                    widget.configure(state="disabled")
                status.configure(text=f"正在{title}…", fg="#edcc90")

        def show():
            root.deiconify()
            root.state("normal")
            root.lift()
            root.focus_force()

        def show_menu():
            previous = getattr(root, "tray_popup", None)
            if previous and previous.winfo_exists():
                previous.destroy()
            popup = root.tray_popup = tk.Toplevel(root)
            popup.title("loltext · 托盘菜单")
            popup.attributes("-topmost", True)
            popup.resizable(False, False)
            popup.configure(bg="#101e2b", padx=5, pady=5)

            def choose(item):
                popup.destroy()
                item(self._tray)

            menu = self._tray.menu
            for item in menu.items:
                if item is menu.SEPARATOR:
                    tk.Frame(popup, bg="#365169", height=1).pack(fill="x", pady=3)
                    continue
                tk.Button(popup, text=item.text, command=lambda i=item: choose(i),
                          anchor="w", relief="flat", width=17, padx=15, pady=6,
                          bg="#192e40", fg="#edcc90" if item.default else "#e3edf5",
                          activebackground="#30546b", activeforeground="white",
                          font=(font,10), cursor="hand2").pack(fill="x")
            popup.update_idletasks()
            x, y = root.winfo_pointerxy()
            x = max(0, min(x-20, popup.winfo_screenwidth()-popup.winfo_reqwidth()-15))
            y = max(0, y-popup.winfo_reqheight()-42)
            popup.geometry(f"+{x}+{y}")
            popup.bind("<Escape>", lambda e: popup.destroy())
            popup.focus_force()

            def dismiss():
                if popup.winfo_exists() and popup.focus_displayof() is None:
                    popup.destroy()
            popup.bind("<FocusOut>", lambda e: root.after(150,dismiss))

        def quit_app():
            self._stop.set()
            if self._tray:
                try:
                    self._tray.visible = False
                finally:
                    self._tray.stop()
            root.destroy()

        def watch_tray():
            if self._stop.is_set():
                return
            present = self.tray_available()
            if not present and self._tray and self._tray._hwnd:
                try:
                    self._tray.visible = False
                    self._tray.visible = True
                    present = self.tray_available()
                except OSError:
                    pass
            if present != ready:
                self.commands.put("ready" if present else "unavailable")
            if not present and root.state() == "withdrawn":
                show()
            root.after(5000, watch_tray)

        def hide():
            if ready and self.tray_available():
                report = getattr(root, "report_window", None)
                if report and report.winfo_exists():
                    report.destroy()
                root.withdraw()
            else:
                self.commands.put("unavailable")
                root.iconify()

        def poll():
            nonlocal ready
            if self.instance and self.instance.restore_requested():
                show()
            while not self.commands.empty():
                action = self.commands.get_nowait()
                if isinstance(action, tuple):
                    from report_view import show_report
                    show_report(root, action[1], self.db_path.parent)
                    continue
                if action == "quit":
                    quit_app()
                    return
                if action in ("ready", "unavailable"):
                    ready = action == "ready"
                    footer.configure(text="已注册系统托盘   ·   图标可能在 ∧ 中   ·   再次启动可恢复窗口" if ready
                                     else "Windows 未确认托盘图标，改为最小化到任务栏")
                    minimize.configure(text="收至托盘" if ready else "最小化")
                elif action == "menu":
                    show_menu()
                elif action == "show":
                    show()
                elif action == "sync":
                    show()
                    submit(self._sync, "同步战绩")
                elif action == "report":
                    show()
                    submit(self._open_report, "打开报告")
            while not self.progress.empty():
                status.configure(text=self.progress.get_nowait())
            while not self.results.empty():
                message, color = self.results.get_nowait()
                status.configure(text=message, fg="#ffaaa9" if color == COLOR_RED else "#e3edf5")
                hint.configure(text=time.strftime("%H:%M:%S") + "   ·   每 5 分钟同步   ·   玩家报告保存在程序目录")
                for widget in actions:
                    widget.configure(state="normal")
            root.after(80, poll)

        def button(text, command, primary=False):
            widget = tk.Button(bar, text=text, command=command, relief="flat", cursor="hand2",
                               font=(font, 10, "bold"), padx=10, pady=7,
                               bg="#edcc90" if primary else "#254259",
                               fg="#101e2b" if primary else "#e3edf5")
            widget.pack(side="left", expand=True, fill="x", padx=3)
            return widget

        def automatic():
            submit(self._sync, "同步历史战绩")
            root.after(300000, automatic)

        actions = [button("打开玩家报告", lambda: submit(self._open_report, "打开报告"), True),
                   button("同步战绩", lambda: submit(self._sync, "同步战绩"))]
        minimize = button("最小化", hide)
        button("退出", quit_app)
        root.protocol("WM_DELETE_WINDOW", hide)
        self.start_tray()
        root.after(80, poll)
        root.after(1500, watch_tray)
        root.after(100, automatic)
        root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--lol-dir", type=Path)
    args = parser.parse_args()
    with Instance(DB_PATH) as instance:
        if instance.primary:
            app = WindowApp()
            app.instance = instance
            app.lol_dir = args.lol_dir
            app.run()

