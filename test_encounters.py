import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from lcu_tracker import init_db,parse_match,save_match
from test_postgame import sample
from player_report import export_report

class Encounters(unittest.TestCase):
    def test_replay(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"data.db"
            c=init_db(path)
            try:
                g=sample()
                save_match(c,parse_match(g))
                g["gameCreation"]=1700000000000
                self.assertEqual(save_match(c,parse_match(g)),0)
                self.assertEqual(c.execute("select started_ms from matches").fetchone()[0],1700000000000)
                g["gameId"]=43
                g.pop("gameCreation")
                g["participantIdentities"][-1]["player"]["summonerName"]="<new>"
                save_match(c,parse_match(g))
                export_report(path)
                page=path.with_name("encounters.html").read_text(encoding="utf8")
                for value in ("&lt;new&gt;","重复相遇","时间未知","#42","#43","2023-11"):
                    self.assertIn(value,page)
                self.assertNotIn("<new>",page)
            finally:
                c.close()

    def test_legacy_times_require_matching_id(self):
        from unittest.mock import Mock
        from lcu_tracker import recover_times
        db=init_db(Path(":memory:"))
        self.addCleanup(db.close)
        db.executemany("insert into matches(game_id,queue_id) values (?,420)",[(1,),(2,)])
        client=Mock()
        client.match_detail.side_effect=lambda gid:dict(gameId=2,gameCreation=1700000000000)
        recover_times(db,client)
        self.assertEqual(db.execute("select started_ms from matches order by game_id").fetchall(),[(None,),(1700000000000,)])
