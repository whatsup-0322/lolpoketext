import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from lcu_tracker import init_db
from history_sync import sync_history


def detail(gid):
    return {"gameId": gid, "participants": [
        {"teamId": 100, "championId": 1, "win": True}
    ]}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.conn = init_db(Path(":memory:"))
        self.addCleanup(self.conn.close)
        self.client = Mock()
        self.client.match_detail.side_effect = detail

    def test_short_pages_overlap_and_db_duplicates(self):
        self.conn.execute("INSERT INTO matches(game_id) VALUES (3)")
        self.client.match_history.side_effect = [
            [{"gameid": "3"}, {"gameId": 2}],
            [{"gameId": 2}, {"gameId": 1}], []]
        progress = Mock()
        result = sync_history(self.client, self.conn, progress)
        self.assertEqual((result.seen, result.added, result.skipped, result.failed), (4, 2, 2, 0))
        self.assertEqual(self.client.match_detail.call_args_list, [call(2), call(1)])
        self.assertEqual(self.client.match_history.call_args_list,
                         [call(0, 20), call(2, 20), call(4, 20)])
        progress.assert_called_with(4, 2, 0)
        self.assertFalse(result.warning)

    def test_repeated_page(self):
        self.client.match_history.side_effect = [[{"gameId": 1}]] * 2
        result = sync_history(self.client, self.conn)
        self.assertEqual(result.seen, 1)
        self.assertTrue(result.warning)
        self.assertEqual(self.client.match_history.call_count, 2)

    @patch("time.sleep")
    def test_retry_and_partial_failure(self, sleep):
        self.client.match_history.side_effect = [
            TimeoutError(), [{"gameId": 1}, {}, {"gameId": 2}, {"gameId": 3}],
            TimeoutError(), TimeoutError(), TimeoutError()]
        self.client.match_detail.side_effect = [
            TimeoutError(), detail(1), detail(20), detail(3)]
        result = sync_history(self.client, self.conn)
        self.assertEqual((result.seen, result.added, result.failed), (4, 2, 2))
        self.assertTrue(result.warning)
        self.assertEqual(self.conn.execute("SELECT game_id FROM matches ORDER BY game_id").fetchall(),
                         [(1,), (3,)])

    def test_log_backfill_filters_account_and_retries_later(self):
        from history_sync import backfill, SyncResult
        self.client.current_summoner = {"puuid":"me"}
        def game(gid):
            if gid > 2:
                raise TimeoutError()
            return dict(detail(gid), participantIdentities=[
                {"participantId":1,"player":{"puuid":"me" if gid==1 else "other"}}])
        self.client.match_detail.side_effect = game
        result = SyncResult()
        backfill(self.client, self.conn, [1,2,3,4,5,6], result)
        self.assertEqual(self.conn.execute("SELECT game_id FROM matches").fetchall(), [(1,)])
        self.assertEqual(result.added,1)
        self.assertEqual(result.failed,3)
        self.assertIn("待",result.warning)
        self.client.match_detail.reset_mock()
        backfill(self.client, self.conn, [1,2,3,4,5,6], SyncResult())
        self.assertEqual(self.client.match_detail.call_args_list,[call(6)])

    def test_local_log_ids(self):
        from tempfile import TemporaryDirectory
        from history_sync import local_ids
        with TemporaryDirectory() as folder:
            base = Path(folder)/"Game/Logs/GameLogs/date"
            base.mkdir(parents=True)
            (base/"a_r3dlog.txt").write_bytes(b"GameID=123456789")
            (base/"b_r3dlog.txt").write_bytes(b"GameID=0")
            self.assertEqual(local_ids([Path(folder)]), [123456789])

    def test_many_pages_without_fixed_cap(self):
        all_games = [{"gameId": i} for i in range(1, 346)]
        self.client.match_history.side_effect = lambda start, count: all_games[start:start+count]
        result = sync_history(self.client, self.conn)
        self.assertEqual(result.added, 345)
        self.assertEqual(self.client.match_history.call_count, 19)
        self.assertEqual(sync_history(self.client, self.conn).skipped,345)
        self.assertEqual(self.client.match_detail.call_count,345)

    def test_http_message(self):
        from requests import HTTPError, Response
        response = Response()
        response.status_code = 400
        self.client.match_history.side_effect = HTTPError(response=response)
        self.assertIn("HTTP 400", sync_history(self.client, self.conn).warning)

    @patch("time.sleep")
    def test_other_account_excluded_during_cooldown(self, sleep):
        from history_sync import backfill, SyncResult
        self.client.current_summoner = {"puuid": "me"}
        self.client.match_detail.side_effect = lambda gid: dict(
            detail(gid), participantIdentities=[{"player": {"puuid": "other"}}])
        for now in (1000, 2000):
            with patch("time.time", return_value=now):
                result = SyncResult()
                backfill(self.client, self.conn, [1], result)
                self.assertFalse(result.warning)
        self.client.match_detail.assert_called_once_with(1)

    @patch("time.sleep")
    def test_retry_after_new_ids(self, sleep):
        from history_sync import backfill, SyncResult
        self.client.current_summoner = {"puuid": "me"}
        self.client.match_detail.side_effect = TimeoutError()
        with patch("time.time", return_value=1000):
            backfill(self.client, self.conn, [1, 2, 3, 4], SyncResult())
        self.client.match_detail.reset_mock()
        with patch("time.time", return_value=2000):
            backfill(self.client, self.conn, [1, 2, 3, 4], SyncResult())
        self.assertEqual(self.client.match_detail.call_args_list, [call(4), call(1), call(2)])

    @patch("time.sleep")
    def test_rate_limit_pauses_account(self, sleep):
        from history_sync import backfill, SyncResult
        from requests import HTTPError, Response
        self.client.current_summoner = {"puuid": "me"}
        response = Response()
        response.status_code = 429
        response.headers["Retry-After"] = "600"
        self.client.match_detail.side_effect = HTTPError(response=response)
        for now in (1000, 1500):
            with patch("time.time", return_value=now):
                result = SyncResult()
                backfill(self.client, self.conn, [1, 2, 3], result)
                self.assertIn("429", result.warning)
        self.client.match_detail.assert_called_once_with(1)

    def test_list_limit_stops_detail_and_log_requests(self):
        from requests import Response, HTTPError
        from history_sync import backfill
        response = Response()
        response.status_code = 429
        response.headers["Retry-After"] = "600"
        self.client.match_history.side_effect = HTTPError(response=response)
        with patch("time.sleep"), patch("time.time", return_value=123):
            for _ in range(2):
                result = sync_history(self.client, self.conn)
                backfill(self.client, self.conn, [2], result)
                self.assertIn("429", result.warning)
        self.client.match_history.assert_called_once()
        self.client.match_detail.assert_not_called()

    def test_detail_limit_stops_page(self):
        from requests import Response, HTTPError
        response = Response()
        response.status_code = 429
        self.client.match_history.side_effect = [[{"gameId":1},{"gameId":2}],[]]
        self.client.match_detail.side_effect = HTTPError(response=response)
        with patch("time.sleep"):
            result = sync_history(self.client,self.conn)
        self.assertEqual(result.seen,1)
        self.assertIn("429",result.warning)

    @patch("time.sleep")
    def test_missing_games_do_not_block_valid_history(self, sleep):
        from requests import HTTPError, Response
        from history_sync import backfill, SyncResult
        response = Response()
        response.status_code = 404
        self.client.current_summoner = {"puuid":"me"}
        self.client.match_detail.side_effect = [HTTPError(response=response)] * 4 + [
            dict(detail(5),participantIdentities=[{"player":{"puuid":"me"}}])]
        result = SyncResult()
        backfill(self.client,self.conn,[1,2,3,4,5],result)
        self.assertEqual(result.added,1)
        self.assertIn("404", result.warning)
        with patch("time.time", return_value=__import__('time').time()+600):
            second = SyncResult()
            backfill(self.client,self.conn,[1,2,3,4,5],second)
            self.assertEqual(second.seen,0)
            self.assertIn("404",second.warning)
