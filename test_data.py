import sqlite3
import unittest
from pathlib import Path

from lcu_tracker import init_db, parse_match, save_match


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "gameid": "123",
            "participants": [
                {"participantId": 1, "championId": 1, "teamid": "100", "kills": 3},
                {"participantId": 2, "championId": 1, "teamId": 200,
                 "stats": {"win": "Fail", "deaths": 4}},
            ],
            "teams": [{"teamId": 100, "win": "WIN"}],
        }

    def test_identity_join(self):
        self.data["participantIdentities"] = [
            {"participantId": 2, "player": {"summonerName": "B"}},
            {"participantId": "1", "player": {"gameName": "A", "tagLine": "CN", "puuid": "abc"}},
        ]
        a, b = parse_match(self.data)["participants"]
        self.assertEqual((a["summoner_name"], a["summoner_id"], b["summoner_name"]),
                         ("A#CN", "abc", "B"))

    def test_result_and_stats(self):
        a, b = parse_match(self.data)["participants"]
        self.assertEqual((a["team"], a["win"], a["kills"]), ("blue", 1, 3))
        self.assertEqual((b["win"], b["deaths"]), (0, 4))

    def test_invalid_detail(self):
        for data in ({}, {"gameId": 1}, {"gameId": 1, "participants": [{}]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_match(data)

    def test_mirror_and_repeat(self):
        conn = init_db(Path(":memory:"))
        self.addCleanup(conn.close)
        parsed = parse_match(self.data)
        self.assertEqual(save_match(conn, parsed), 2)
        self.assertEqual(conn.execute("SELECT count(*) FROM participants").fetchone()[0], 2)
        self.assertEqual(save_match(conn, parsed), 0)

    def test_rollback(self):
        conn = init_db(Path(":memory:"))
        self.addCleanup(conn.close)
        parsed = parse_match(self.data)
        parsed["participants"][1]["team"] = "invalid"
        with self.assertRaises(sqlite3.IntegrityError):
            save_match(conn, parsed)
        self.assertEqual(conn.execute("SELECT count(*) FROM matches").fetchone()[0], 0)

    def test_partial_standard_match(self):
        with self.assertRaises(ValueError):
            parse_match(dict(self.data, gameMode="CLASSIC"))
        with self.assertRaises(ValueError):
            parse_match(dict(self.data, participantIdentities=[{}, {}, {}]))

    def test_arena_placement(self):
        self.data["gameMode"] = "CHERRY"
        self.data["participants"][0]["stats"] = {"playerSubteamId": 4, "subteamPlacement": 2, "win": True}
        conn = init_db(Path(":memory:"))
        self.addCleanup(conn.close)
        save_match(conn, parse_match(self.data))
        self.assertEqual(conn.execute("SELECT subteam_id, placement, win FROM participants ORDER BY id").fetchall(),
                         [(4, 2, 1), (None, None, 0)])
