"""自动同步对局并展示本地统计。"""

from __future__ import annotations

import argparse
import sqlite3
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

from storage import default_db, prepare
DB_PATH = default_db()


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
        self._history_request = threading.Event()
        self.sync_ok = False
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
        self.sync_ok = False
        message, color = self._collect()
        try:
            export_report(self.db_path)
        except (OSError, sqlite3.Error):
            return message+"\n报告写入失败，请检查数据目录权限。", COLOR_YELLOW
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
            self.sync_ok = bool(result.seen and not result.failed and not result.paused)
            if self.sync_ok:
                self._history_request.set()
            summary = (f"最近战绩 {result.seen}   新增 {result.added}   已有 {result.skipped}   "
                       f"失败 {result.failed}")
            if not result.seen:
                summary += "\n暂未读取到战绩，已保留本地记录。"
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

    def _open_encounters(self):
        import os
        with closing(init_db(self.db_path)):
            pass
        page = export_report(self.db_path).with_name("encounters.html")
        os.startfile(str(page))
        return self._stats()

    def _open_report(self):
        with closing(init_db(self.db_path)) as conn:
            data = report_data(conn)
        export_report(self.db_path)
        self.commands.put(("view", data))
        return self._stats()

    def _history_loop(self):
        import sqlite3
        from history_sync import SyncResult
        from lcu_tracker import recover_times
        while not self._stop.is_set():
            if not self._history_request.wait(1):
                continue
            self._history_request.clear()
            try:
                client=LCUClient(discover_lcu(self.lol_dir))
                with closing(init_db(self.db_path)) as db:
                    roots=[self.lol_dir] if self.lol_dir else DEFAULT_LOL_DIRS
                    result=SyncResult()
                    before=db.total_changes
                    recover_queues(db,client)
                    backfill(client,db,local_ids(roots),result)
                    if not result.paused:
                        recover_times(db,client)
                    if db.total_changes!=before and not self._stop.is_set():
                        export_report(self.db_path)
                        self.commands.put("history_updated")
            except (OSError,RuntimeError,ValueError,sqlite3.Error):
                self.commands.put("history_pending")

    def _watch_public(self):
        from public_team import read_public, match_history
        from pyke import records
        import sqlite3
        client = previous = None
        while not self._stop.wait(4):
            try:
                if client is None:
                    client = LCUClient(discover_lcu(self.lol_dir))
                state = read_public(client,client.gameflow_phase)
                phase,owner,players = state
                summary = phase
                if players:
                    with closing(init_db(self.db_path)) as db:
                        rows = records(db)
                    matches = [match_history(rows,p,owner) for p in players]
                    seen = sum(bool(m) for m in matches)
                    marked = sum(any(r["picked"] for r in m) for m in matches)
                    lines=[f"{target[0]}  ·  "+(f"相遇 {len(history)} 次  ·  {history[0]['champion_name']}" if history else "无明确匹配")
                           +("  ·  派克名单" if any(r["picked"] for r in history) else "")
                           for target,history in zip(players,matches) if target[2]=="队友"]
                    summary += f" · 公开 {len(players)} 人 · 曾相遇 {seen} 人 · 派克名单 {marked} 人"
            except (OSError,ValueError,TypeError,RuntimeError,KeyError,AttributeError,sqlite3.Error):
                client = None
                summary = "等待公开玩家信息"
                state = (summary,None,[])
            payload = ("live",state,summary,"\n".join(lines) if state[2] else "")
            if payload != previous:
                self.commands.put(payload)
                previous = payload

    def _watch_games(self):
        from postgame import Watch
        import sqlite3
        watcher = Watch()
        client = None
        while not self._stop.wait(5):
            try:
                if client is None:
                    client = LCUClient(discover_lcu(self.lol_dir))
                with closing(init_db(self.db_path)) as db:
                    before = watcher.pending
                    message = watcher.tick(client, db)
                    if message.startswith("已保存") and (before or message != self._last_saved):
                        remember_local_player(db, client)
                        self._last_saved = message
                        self.commands.put("refresh_history")
            except (OSError, RuntimeError, ValueError, AttributeError, TypeError, sqlite3.Error):
                client = None
                message = "暂未同步 · 等待重连"
            self.commands.put(("game_status", message))

    def run(self, *, hidden=False):
        import tkinter as tk
        from theme import apply_theme, action, INK, PANEL, MINT, MUTED, TEXT, FONT
        from pyke_view import open_book
        root = self.root = tk.Tk()
        if hidden:
            root.withdraw()
        apply_theme(root)
        root.title("loltext · 对局记录器")
        root.iconbitmap(str(ICON_FILE))
        root.configure(bg=INK)
        font = FONT
        root.live_state = ("等待客户端", None, [])
        rail = tk.Frame(root, bg=PANEL, padx=14, pady=18)
        rail.pack(side="left", fill="y")
        body = tk.Frame(root, bg=INK, padx=20, pady=18)
        body.pack(fill="both", expand=True)

        def label(parent, text, size=9, color=MUTED, bold=False, space=2):
            item = tk.Label(parent, text=text, bg=parent["bg"], fg=color, anchor="w",
                            font=(font, size, "bold" if bold else "normal"), justify="left")
            item.pack(fill="x", pady=space)
            return item

        label(rail, "◈  loltext", 17, MINT, True)
        label(rail, "选人助手", space=(22, 4))
        for caption, mode in (("一键截图查人", "scan"), ("本局玩家", "live"),
                              ("对局回看", "history"), ("派克名单", "marks")):
            if mode == "history":
                label(rail, "赛后复盘", space=(18, 4))
            btn = action(rail, caption, lambda m=mode: open_book(
                root, self.db_path, scan=m=="scan", live=m=="live", marks=m=="marks"),
                mode=="scan")
            btn.configure(anchor="w")
            btn.pack(fill="x", pady=2)
        label(body, "排位战绩", 17, TEXT, True)
        hint = label(body, "每 5 分钟自动同步   ·   报告保存在本机")
        strip = tk.Frame(body, bg=PANEL, padx=14, pady=7)
        strip.pack(fill="x", pady=(16, 0))
        live_status = label(strip, "自动查人 · 等待客户端", 10, MINT, True)
        live_names = label(strip, "", 9, TEXT)
        live_names.pack_forget()
        game_status = label(strip, "等待客户端")
        status = tk.Label(body, text="正在读取本地战绩…", font=(font,10), bg=INK,
                          fg=TEXT, anchor="nw", justify="left", width=54, height=13)
        status.pack(fill="both", expand=True, pady=14)
        status.bind("<Configure>", lambda e: status.configure(wraplength=max(100,e.width-8)))
        bar = tk.Frame(body, bg=INK)
        bar.pack(fill="x")
        footer = label(body, "正在启动托盘…", space=(10,0))
        ready = False

        def submit(action, title):
            if self._start(action, title):
                for widget in actions:
                    widget.configure(state="disabled")
                status.configure(text=f"正在{title}…", fg="#63e3c4")

        def show():
            mini.withdraw()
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
            popup.configure(bg="#0c141b", padx=5, pady=5)

            def choose(item):
                popup.destroy()
                item(self._tray)

            menu = self._tray.menu if self._tray else self.make_menu()
            for item in menu.items:
                if item is menu.SEPARATOR:
                    tk.Frame(popup, bg="#365169", height=1).pack(fill="x", pady=3)
                    continue
                tk.Button(popup, text=item.text, command=lambda i=item: choose(i),
                          anchor="w", relief="flat", width=17, padx=15, pady=6,
                          bg="#15232c", fg="#63e3c4" if item.default else "#e3edf5",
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

        mini = root.mini = tk.Toplevel(root)
        mini.withdraw()
        mini.title("loltext · 迷你窗口")
        mini.iconbitmap(str(ICON_FILE))
        mini.resizable(False, False)
        mini.geometry("-16-72")
        mini.protocol("WM_DELETE_WINDOW", show)
        tk.Button(mini, text="打开主窗口   ·   右键菜单", command=show,
                  bg="#15232c", fg="#63e3c4", relief="flat", padx=15, pady=9,
                  font=(font, 10, "bold")).pack()
        mini.bind("<ButtonRelease-3>", lambda event: show_menu())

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
            if not present and root.state() == "withdrawn" and mini.state() == "withdrawn":
                show()
            root.after(5000, watch_tray)

        def hide():
            report = getattr(root, "report_window", None)
            if report and report.winfo_exists():
                report.destroy()
            if ready and self.tray_available():
                root.withdraw()
            else:
                self.commands.put("unavailable")
                mini.deiconify()
                mini.state("normal")
                mini.lift()
                root.withdraw()

        def poll():
            nonlocal ready
            if self.instance and self.instance.restore_requested():
                show()
            while not self.commands.empty():
                action = self.commands.get_nowait()
                if isinstance(action,tuple) and action[0]=="live":
                    root.live_state = action[1]
                    live_status.configure(text=action[2])
                    live_names.configure(text=action[3],justify="left",wraplength=max(280,strip.winfo_width()-32))
                    if action[3]:
                        live_names.pack(before=game_status,anchor="w")
                    else:
                        live_names.pack_forget()
                    book = getattr(root,"book",None)
                    if book and book.winfo_exists():
                        book.update_live()
                    continue
                if action in ("history_updated","history_pending"):
                    hint.configure(text="历史补查完成，报告已更新" if action=="history_updated" else "历史补查暂不可用，将自动重试")
                    continue
                if action == "refresh_history":
                    if not self._busy.locked():
                        submit(self._sync, "更新排位报告")
                    continue
                if isinstance(action, tuple) and action[0] == "game_status":
                    game_status.configure(text=action[1])
                    continue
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
                                     else "系统托盘不可用   ·   可缩至右下角迷你窗口，右键打开菜单")
                    minimize.configure(text="收至托盘" if ready else "迷你窗口")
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
                hint.configure(text=time.strftime("%H:%M:%S") + "   ·   每 5 分钟同步   ·   玩家报告保存在用户数据目录")
                for widget in actions:
                    widget.configure(state="normal")
            root.after(80, poll)

        def button(text, command, primary=False):
            if text in ("退出", "迷你窗口"):
                widget = action(rail, text, command)
                widget.pack(side="bottom", fill="x")
                return widget
            widget = action(bar, text, command, primary)
            widget.pack(side="left", expand=True, fill="x", padx=3)
            return widget

        def automatic():
            submit(self._sync, "同步历史战绩")
            root.after(300000, automatic)

        actions = [button("相遇记录", lambda: submit(self._open_encounters, "打开相遇记录")),
                   button("打开玩家报告", lambda: submit(self._open_report, "打开报告")),
                   button("同步战绩", lambda: submit(self._sync, "同步战绩"), True)]
        minimize = button("迷你窗口", hide)
        button("退出", quit_app)
        root.protocol("WM_DELETE_WINDOW", hide)
        if hidden:
            return
        self.start_tray()
        root.after(80, poll)
        root.after(1500, watch_tray)
        self._last_saved = None
        threading.Thread(target=self._history_loop,daemon=True).start()
        threading.Thread(target=self._watch_public, daemon=True).start()
        threading.Thread(target=self._watch_games, daemon=True).start()
        root.after(100, automatic)
        root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--lol-dir", type=Path)
    parser.add_argument("--self-test", action="store_true", help="在临时库中执行隐藏窗口自测")
    parser.add_argument("--prepare-data", action="store_true", help="初始化共享数据库后退出")
    parser.add_argument("--check-sync",action="store_true",help="只读检查客户端与本地数据库，临时库验证写入")
    parser.add_argument("--sync-now",action="store_true",help="同步最近战绩，更新报告并退出")
    args = parser.parse_args()
    if args.sync_now:
        stage=20
        try:
            prepare(DB_PATH)
            app=WindowApp()
            app.lol_dir=args.lol_dir
            stage=21
            message,color=app._collect()
            stage=22
            export_report(DB_PATH)
            if not app.sync_ok:
                sys.exit(23)
        except Exception:
            sys.exit(stage)
        sys.exit(0)
    if args.check_sync:
        import sqlite3, tempfile
        stage=10
        try:
            c=LCUClient(discover_lcu(args.lol_dir))
            stage=11
            me=c.current_summoner
            stage=12
            history=c.match_history(0,20)
            stage=13
            first=parse_match(c.match_detail(history[0]["gameId"]))
            stage=14
            with closing(sqlite3.connect(DB_PATH.as_uri()+"?mode=ro",uri=True)) as source:
                source.execute("SELECT count(*) FROM ranked_matches").fetchone()
                stage=15
                with tempfile.TemporaryDirectory() as tmp:
                    path=Path(tmp)/"test.db"
                    with closing(init_db(path)) as db:
                        save_match(db,first)
                        stage=16
                        result=sync_history(c,db)
                        if result.failed or not result.seen:
                            sys.exit(16)
                    stage=17
                    export_report(path)
        except Exception:
            sys.exit(stage)
        sys.exit(0)
    if args.self_test:
        try:
            from smoke_pyke import run
            result = run()
            if sys.stdout:
                print(result)
        except Exception:
            import traceback
            import tempfile
            Path(tempfile.gettempdir(), "loltext-self-test-error.log").write_text(
                traceback.format_exc(), encoding="utf8")
            sys.exit(1)
        sys.exit(0)
    try:
        prepare(DB_PATH)
    except (OSError,sqlite3.Error) as exc:
        if args.prepare_data:
            sys.exit(20)
        from tkinter import messagebox
        messagebox.showerror("数据目录不可用",f"无法打开数据库或创建写入日志。请检查数据目录权限。\n{DB_PATH}\n{exc}")
        sys.exit(20)
    if args.prepare_data:
        sys.exit(0)
    with Instance(DB_PATH) as instance:
        if instance.primary:
            app = WindowApp()
            app.instance = instance
            app.lol_dir = args.lol_dir
            app.run()

