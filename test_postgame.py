"""R1 合成排位重放。结束后仅完整战绩入库，迟到则重试，同局只记一次。"""
import unittest
from unittest.mock import Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from lcu_tracker import init_db, parse_match


def sample():
    return dict(gameId=42, gameMode="CLASSIC", queueId=420, gameDuration=1500,
                participantIdentities=[dict(participantId=i, player=dict(
                    summonerId=i, summonerName=f"Demo{i}", puuid=f"test-{i}"))
                    for i in range(10, 0, -1)],
                participants=[dict(participantId=i, championId=i,
                    teamId=100 if i<=5 else 200,
                    stats=dict(kills=i, deaths=2, assists=3, win=i<=5))
                    for i in range(1,11)])


class Replay(unittest.TestCase):
    def test_complete(self):
        players = parse_match(sample())["participants"]
        self.assertEqual(len(players), 10)
        self.assertEqual(players[0]["summoner_name"], "Demo1")
        self.assertEqual(sum(p["win"] for p in players), 5)

    def test_missing_stat(self):
        data = sample()
        del data["participants"][0]["stats"]["kills"]
        with self.assertRaises(ValueError):
            parse_match(data)

    def test_late_and_duplicate(self):
        from postgame import Watch
        client = Mock(gameflow_phase="InProgress", gameflow_session={"gameData":{"gameId":42}},
                      current_summoner={"summonerId":1,"puuid":"test-1"})
        client.match_detail.side_effect = [{}, sample()]
        with TemporaryDirectory() as folder:
            db = init_db(Path(folder)/"test.db")
            try:
                w = Watch()
                w.tick(client,db)
                client.gameflow_phase="EndOfGame"
                self.assertIn("等待战绩", w.tick(client,db))
                self.assertEqual(db.execute("select count(*) from matches").fetchone()[0],0)
                self.assertIn("已保存", w.tick(client,db))
                w.tick(client,db)
                self.assertEqual(client.match_detail.call_count,2)
                self.assertEqual(db.execute("select count(*) from participants").fetchone()[0],10)
            finally:
                db.close()

    def test_retry_limit_and_disconnect(self):
        from postgame import Watch
        c = Mock(gameflow_phase="EndOfGame", gameflow_session={"gameData":{"gameId":42}})
        c.match_detail.side_effect = OSError()
        w = Watch()
        for _ in range(9):
            msg = w.tick(c,None)
        self.assertEqual(c.match_detail.call_count,6)
        self.assertIn("暂未同步",msg)
        c.gameflow_phase="InProgress"
        c.gameflow_session={}
        w.tick(c,None)
        c.gameflow_phase="EndOfGame"
        c.gameflow_session={"gameData":{"gameId":43}}
        self.assertIn("等待战绩",w.tick(c,None))
        c.match_detail.assert_called_with(43)
