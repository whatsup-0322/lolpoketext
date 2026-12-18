import unittest
import subprocess
import sys
import lcu_tracker as tracker

class ReleaseTests(unittest.TestCase):
    def test_names(self):
        self.assertGreaterEqual(len(tracker.CHAMPION_MAP), 170)
        self.assertEqual(tracker.champion_name(1), "安妮")
        self.assertEqual(tracker.champion_name(999999), "英雄#999999")

    def test_legacy_flag(self):
        result = subprocess.run([sys.executable, tracker.__file__, "--once", "--stats", "--db", ":memory:"], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_process_discovery(self):
        from unittest.mock import Mock
        from pathlib import Path
        proc = Mock(pid=123)
        proc.info = {"name": "LeagueClientUx.exe"}
        proc.exe.return_value = "E:/Games/LeagueClient/LeagueClientUx.exe"
        proc.cmdline.return_value = ["app", "--riotclient-app-port=4444", "--app-port=5555",
                                     "--remoting-auth-token=dummy"]
        info = tracker.from_running_client([proc], Path("E:/Games"))
        self.assertEqual(info.port, 5555)
        self.assertNotIn("dummy", repr(info))
        self.assertIsNone(tracker.from_running_client([proc], Path("D:/Games")))

    def test_process_name_when_snapshot_unavailable(self):
        from unittest.mock import Mock
        proc = Mock(pid=123)
        proc.info = {"name":None}
        proc.name.return_value = "LeagueClientUx.exe"
        proc.cmdline.return_value = ["--app-port=4444","--remoting-auth-token=demo"]
        self.assertEqual(tracker.from_running_client([proc]).port,4444)

    def test_timestamped_ux_log(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        with TemporaryDirectory() as root:
            folder = Path(root) / "LeagueClient"
            folder.mkdir()
            (folder / "lockfile").touch()
            old = folder / "2025-09-01T00-00-00_1_123_LeagueClientUx.log"
            new = folder / "2026-12-18T14-00-00_1_456_LeagueClientUx.log"
            old.write_text("--app-port=4444 --remoting-auth-token=old")
            new.write_text("--app-port=5555 --remoting-auth-token=active")
            with patch.object(tracker.psutil, "process_iter", return_value=[]), patch.object(
                tracker.psutil, "pid_exists", side_effect=lambda pid: pid == 456
            ):
                self.assertEqual(tracker.discover_lcu(Path(root)).port,5555)
                new.write_text("")
                with self.assertRaises(RuntimeError):
                    tracker.discover_lcu(Path(root))
