import unittest
from pathlib import Path

from lcu_tracker import init_db
from history_stats import format_stats


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = init_db(Path(":memory:"))
        self.addCleanup(self.db.close)

    def test_empty(self):
        self.assertIn("对局: 0 | 玩家: 0 | 英雄: 0", format_stats(self.db))

    def test_ids_names_and_anonymous_appearances(self):
        self.db.executemany("INSERT INTO matches(game_id, game_mode) VALUES (?, ?)",
                            [(1, "CLASSIC"), (2, "ARAM"), (3, "ARAM")])
        self.db.executemany("""
            INSERT INTO participants(game_id, summoner_id, summoner_name,
                champion_id, champion_name, team, win) VALUES (?, ?, ?, ?, ?, 'blue', ?)
        """, [
            (1, "a", "Old", 1, "旧名", 1),
            (2, "a", "Alice", 1, "安妮", 0),
            (3, "b", "Alice", 2, "安妮", 1),
            (1, None, "Unknown", 3, "英雄三", 1),
            (2, "0", "Unknown", 4, "英雄四", 0),
        ])
        self.db.execute("UPDATE matches SET queue_id=CASE WHEN game_id=1 THEN 420 ELSE 440 END")
        report = format_stats(self.db)
        for phrase in ("对局: 3 | 玩家: 2 | 英雄: 4", "无ID: 2人次",
                       "灵活排位 2局", "单双排 1局", "Alice 2局 1胜", "安妮 2次"):
            self.assertIn(phrase, report)
        self.assertNotIn("Unknown", report)

    def test_bounded_output(self):
        for i in range(15):
            self.db.execute("INSERT INTO matches(game_id, game_mode) VALUES (?, ?)",
                            (i, str(i) + "模式" * 30))
            self.db.execute("""
                INSERT INTO participants(game_id, summoner_id, summoner_name,
                    champion_id, champion_name, team, win) VALUES (?, ?, ?, ?, ?, 'red', 0)
            """, (i, str(i + 1), "名\n字" * 40, i + 1, "英雄" * 30))
        self.db.execute("UPDATE matches SET queue_id=420")
        lines = format_stats(self.db).splitlines()
        self.assertLessEqual(len(lines), 10)
        self.assertTrue(all(len(line) <= 42 for line in lines))
