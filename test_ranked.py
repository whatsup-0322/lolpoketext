from pathlib import Path
import unittest
from unittest.mock import Mock
from lcu_tracker import init_db, parse_match, save_match
from history_stats import format_stats
from player_report import report_data

class RankedTest(unittest.TestCase):
    def test_ranked_only(self):
        db=init_db(Path(":memory:"))
        self.addCleanup(db.close)
        for i, q in enumerate([420,"440",422,710,430,700,1750,None],1):
            save_match(db,parse_match({"gameId":i,"queueId":q,"participants":[
                {"championId":i,"teamId":100,"win":True,"summonerName":f"user{i}","summonerId":i}]}))
        self.assertEqual(db.execute("select count(*) from matches").fetchone()[0],8)
        self.assertIn("对局: 4 | 玩家: 4 | 英雄: 4",format_stats(db))
        games,_,players,detail=report_data(db)
        self.assertEqual((games,len(players),len(detail)),(4,4,4))
        self.assertEqual({r[0] for r in detail},{1,2,3,4})

    def test_restore_only_matching_detail(self):
        from lcu_tracker import recover_queues
        db = init_db(Path(":memory:"))
        self.addCleanup(db.close)
        db.executemany("INSERT INTO matches(game_id) VALUES (?)",[(1,),(2,),(3,)])
        client = Mock()
        client.match_detail.side_effect = lambda gid: {1:{"gameId":1,"queueId":420},
            2:{"gameId":2,"queueId":430},3:{"gameId":99,"queueId":440}}[gid]
        recover_queues(db,client)
        self.assertEqual(db.execute("select game_id from ranked_matches").fetchall(), [(1,)])
        self.assertIsNone(db.execute("select queue_id from matches where game_id=3").fetchone()[0])
