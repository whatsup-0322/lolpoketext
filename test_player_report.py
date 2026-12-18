import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lcu_tracker import init_db
from player_report import export_report


class ReportTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "matches.db"
        conn = init_db(self.db)
        self.addCleanup(conn.close)
        self.conn = conn
        conn.executemany("INSERT INTO matches(game_id) VALUES (?)", [(101,), (102,)])
        conn.executemany("""INSERT INTO participants
            (game_id,summoner_name,summoner_id,champion_id,champion_name,team,win,kills,deaths,assists)
            VALUES (?,?,?,1,'Annie','blue',1,?,?,?)""",
            [(101,"Self","self",1,0,0), (101,"Old","a",2,2,0),
             (101,"Other","b",3,1,0), (102,"<script>","a",0,3,1),
             (102,"Other","c",0,1,3)])
        conn.execute("UPDATE matches SET queue_id=420")
        conn.commit()

    def test_ties_and_self_filter(self):
        self.conn.execute("CREATE TABLE local_players(summoner_id TEXT PRIMARY KEY)")
        self.conn.execute("INSERT INTO local_players VALUES ('self')")
        self.conn.commit()
        output = export_report(self.db)
        self.assertEqual(output, self.db.with_name("player_report.html"))
        html = output.read_text(encoding="utf8")
        players, games = html.split('id="games"')
        self.assertNotIn("Self", players)
        self.assertIn("Self", games)
        self.assertEqual(games.count("Annie"), 3)
        self.assertIn("1/0/0", games)
        self.assertIn("101", games)
        self.assertIn("102", games)
        self.assertNotIn("Other", games)
        self.assertIn("&lt;script&gt;", players)
        self.assertLess(players.index("&lt;script&gt;"), players.index("Other"))
        self.assertEqual(players.count("Other"), 2)
        self.assertIn("<td>2</td><td>2</td>", players)

    def test_optional_local_table_and_replace(self):
        output = export_report(self.db)
        self.assertIn("Self", output.read_text(encoding="utf8").split('id="games"')[0])
        self.conn.execute("DELETE FROM participants")
        self.conn.commit()
        export_report(self.db)
        self.assertNotIn("Self", output.read_text(encoding="utf8"))

    def test_replace_failure_preserves_existing_report(self):
        from unittest.mock import patch
        output = self.db.with_name("player_report.html")
        output.write_text("previous", encoding="utf8")
        before = set(self.db.parent.iterdir())
        with patch.object(Path, "replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
            export_report(self.db)
        self.assertEqual(output.read_text(encoding="utf8"), "previous")
        self.assertEqual(set(self.db.parent.iterdir()), before)

    def test_viewer_rows(self):
        from player_report import report_data
        games, local, summary, details = report_data(self.conn)
        self.assertEqual((games,len(summary),len(details)),(2,4,3))
        self.assertEqual(summary[0],("<script>",2,2,"100.0%",2))
