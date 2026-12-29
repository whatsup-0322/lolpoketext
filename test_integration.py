import os
import runpy
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import loltext_gui as gui
from lcu_tracker import LockfileInfo


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "match_data.db"

    def test_frozen_default_database(self):
        with patch.dict(os.environ,USERPROFILE=str(self.db.parent)), patch.object(
            sys,"frozen",True,create=True
        ):
            for version in ("v1.4.0","next-version"):
                with patch.object(sys,"executable",str(self.db.parent/version/"loltext.exe")):
                    module=runpy.run_path(gui.__file__)
                    self.assertEqual(module["TrayApp"]().db_path,self.db.parent/".lolpoketext"/"match_data.db")

    def run_worker(self, app, callback):
        app._tray = Mock()
        thread = callback(None, None)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        app._tray.notify.assert_called_once()
        return app._tray.notify.call_args.args[0]

    def test_ten_players_and_repeat_after_restart(self):
        info = LockfileInfo("LeagueClient", 123, 4567, "dummy", "https")
        base = info.base_url + "/lol-match-history/v1/"
        history = base + "products/lol/current-summoner/matches?begIndex=0&endIndex=1"
        detail = base + "games/42"
        responses = {
            history: {"games": {"games": [{"gameId": 42}]}},
            detail: {
                "gameId": 42, "gameMode": "CLASSIC", "gameDuration": 1500,
                "participantIdentities": [
                    {"participantId": i, "player": {
                        "summonerId": 1000 + i, "summonerName": f"Player{i}"
                    }} for i in range(10, 0, -1)
                ],
                "queueId": 420, "participants": [
                    {"participantId": i, "championId": i,
                     "teamId": 100 if i <= 5 else 200,
                     "stats": {"win": i <= 5, "kills": i, "deaths": 2, "assists": 3}}
                    for i in range(1, 11)
                ],
            },
        }

        def get(url, **kwargs):
            response = Mock()
            response.json.return_value = responses[url]
            return response

        with patch.object(gui, "discover_lcu", return_value=info), patch(
            "lcu_tracker.requests.Session.get", side_effect=get
        ):
            for expected in ("10 人", "跳过"):
                app = gui.TrayApp(self.db)
                self.assertIn(expected, self.run_worker(app, app._on_record))
                with closing(sqlite3.connect(self.db)) as conn:
                    self.assertEqual(conn.execute(
                        "SELECT game_id, game_mode, game_duration FROM matches"
                    ).fetchall(), [(42, "CLASSIC", 1500)])
                    rows = conn.execute(
                        "SELECT game_id, summoner_name, summoner_id, champion_id, "
                        "team, win, kills, deaths, assists FROM participants ORDER BY champion_id"
                    ).fetchall()
                    self.assertEqual(rows, [
                        (42, f"Player{i}", str(1000 + i), i, "blue" if i <= 5 else "red",
                         int(i <= 5), i, 2, 3) for i in range(1, 11)
                    ])
            self.assertIn("对局: 1 | 玩家: 10", self.run_worker(app, app._on_stats))
