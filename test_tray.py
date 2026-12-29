import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import loltext_gui as gui


class TrayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = gui.TrayApp(Path(folder.name) / "test.db")
        self.app._tray = Mock()

    def run_action(self, callback):
        worker = callback(None, None)
        worker.join(5)
        self.assertFalse(worker.is_alive())
        message, title = self.app._tray.notify.call_args.args
        self.assertIn("loltext", title)
        return message

    @patch("loltext_gui.discover_lcu")
    @patch("loltext_gui.LCUClient")
    def test_manual_record_and_stats(self, client, discover):
        discover.assert_not_called()
        client.return_value.match_history.return_value = [{"gameId": 42}]
        client.return_value.match_detail.return_value = {
            "gameId": 42, "queueId": 420, "participants": [{
                "participantId": 1, "championId": 1, "teamId": 100,
                "player": {"summonerName": "Alice", "summonerId": 12},
                "stats": {"win": True},
            }],
        }
        self.assertIn("已记录", self.run_action(self.app._on_record))
        self.assertIn("跳过", self.run_action(self.app._on_record))
        self.assertIn("Alice", self.run_action(self.app._on_stats))

    def test_busy_and_recovery(self):
        release = threading.Event()

        def offline(directory=None):
            release.wait(3)
            raise RuntimeError("offline")

        with patch("loltext_gui.discover_lcu", offline):
            worker = self.app._on_record(None, None)
            self.assertIsNone(self.app._on_record(None, None))
            release.set()
            worker.join(5)
        self.assertIn("失败", self.app._tray.notify.call_args.args[0])
        self.assertIn("对局", self.run_action(self.app._on_stats))

    def test_window_results(self):
        app = gui.WindowApp(self.app.db_path)
        with patch("loltext_gui.discover_lcu", side_effect=RuntimeError("offline")):
            app._on_record(None, None).join(5)
        message, color = app.results.get_nowait()
        self.assertIn("offline", message)
        self.assertEqual(gui.COLOR_RED, color)
        app._on_stats(None, None).join(5)
        self.assertIn("对局", app.results.get_nowait()[0])

    def test_custom_directory(self):
        self.app.lol_dir = Path("test-client")
        with patch.object(gui, "discover_lcu", side_effect=RuntimeError) as discover:
            self.run_action(self.app._on_record)
            discover.assert_called_once_with(self.app.lol_dir)

    def test_optional_taskbar_filter(self):
        api = Mock()
        api.WM_TASKBARCREATED = 12
        api.ChangeWindowMessageFilterEx.side_effect = PermissionError()
        gui.allow_optional_taskbar_filter(api)
        api.ChangeWindowMessageFilterEx(1, 12, 1, None)
        with self.assertRaises(PermissionError):
            api.ChangeWindowMessageFilterEx(1, 13, 1, None)

    def test_startup_error(self):
        from requests.exceptions import ConnectionError
        with patch("loltext_gui.discover_lcu", side_effect=ConnectionError("unavailable")):
            self.assertIn("大厅", self.run_action(self.app._on_record))

    @patch("loltext_gui.discover_lcu")
    @patch("loltext_gui.LCUClient")
    def test_sync_all(self, client, discover):
        api = client.return_value
        api.match_history.side_effect = [[{"gameId": 42}], [{"gameId": 43}], []]
        api.match_detail.side_effect = lambda gid: {
            "gameId": gid, "queueId": 420, "participants": [{"championId": 1, "teamId": 100,
                "summonerId": "123", "summonerName": "Alice", "stats": {"win": True}}]}
        self.app.lol_dir = self.app.db_path.parent
        message, color = self.app._sync()
        self.assertIn("新增 2", message)
        self.assertIn("对局: 2", message)

    @patch("loltext_gui.local_ids",return_value=list(range(50,190)))
    @patch("loltext_gui.discover_lcu")
    @patch("loltext_gui.LCUClient")
    def test_recent_sync_independent_of_old_log_requests(self,client,discover,logs):
        api=client.return_value
        api.current_summoner={"summonerId":"1","puuid":"test-1"}
        api.match_history.side_effect=[[{"gameId":42}],[]]
        from test_postgame import sample
        api.match_detail.return_value=sample()
        message,_=self.app._sync()
        self.assertIn("新增 1",message)
        self.assertEqual(api.match_detail.call_count,1)
        self.assertTrue(self.app.db_path.with_name("encounters.html").exists())
