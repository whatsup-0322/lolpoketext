from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import loltext_gui as gui


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = gui.WindowApp(Path(tmp.name)/"test.db")

    def test_menu_commands(self):
        menu = self.app.make_menu()
        items = [item for item in menu.items if item is not menu.SEPARATOR]
        self.assertEqual([i.text for i in items], ["打开主窗口","同步全部历史","打开玩家报告","退出"])
        for item in items:
            item(None)
        self.assertEqual([self.app.commands.get_nowait() for _ in items], ["show","sync","report","quit"])

    @patch("loltext_gui.discover_lcu")
    @patch("loltext_gui.LCUClient")
    def test_owner_and_export(self, client, discover):
        self.app.lol_dir = self.app.db_path.parent
        client.return_value.current_summoner = {"summonerId": 123}
        client.return_value.match_history.return_value = []
        self.app._sync()
        self.assertTrue(self.app.db_path.with_name("player_report.html").is_file())
        with gui.closing(gui.init_db(self.app.db_path)) as db:
            self.assertEqual(db.execute("select * from local_players").fetchall(),[("123",)])


    def test_tray_requires_shell_confirmation(self):
        from tray_status import registered
        self.assertFalse(registered((-2147467259,0,0,0,0)))
        self.assertFalse(registered((0,0,0,0,0)))
        self.assertTrue(registered((0,1600,1032,1632,1080)))

    def test_duplicate_restore(self):
        from tray_status import Instance
        with Instance(self.app.db_path) as first:
            self.assertTrue(first.primary)
            with Instance(self.app.db_path) as second:
                self.assertFalse(second.primary)
            self.assertTrue(first.restore_requested())
            self.assertFalse(first.restore_requested())

    def test_no_shell_keeps_accessible_menu_and_restore(self):
        from unittest.mock import Mock
        import tkinter as tk
        calls = []
        def check():
            root = self.app.root
            try:
                buttons = [b for bar in root.winfo_children() for b in bar.winfo_children()
                           if isinstance(b, tk.Button)]
                next(b for b in buttons if b["text"] == "迷你窗口").invoke()
                root.update_idletasks()
                calls.append((root.state(), root.mini.state()))
                root.mini.event_generate("<ButtonRelease-3>", x=4, y=4)
                root.update_idletasks()
                root.tray_popup.winfo_children()[0].invoke()
                root.after(150, finish)
            except Exception as e:
                calls.append(str(e))
                self.app.commands.put("quit")
        def finish():
            calls.append(self.app.root.state())
            self.app.commands.put("quit")
        def start():
            self.app._tray = Mock(menu=self.app.make_menu())
            self.app.commands.put("unavailable")
            self.app.root.after(180, check)
        with patch.object(self.app, "start_tray", start), patch.object(self.app, "_start", return_value=False), patch.object(self.app, "tray_available", return_value=False):
            self.app.run()
        self.assertEqual(calls, [("withdrawn", "normal"), "normal"])
