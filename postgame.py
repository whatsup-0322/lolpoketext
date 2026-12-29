"""Poll the observed session only. Never substitute the previous match."""
from lcu_tracker import parse_match, save_match


class Watch:
    def __init__(self):
        self.game = None
        self.playing = False
        self.pending = False
        self.attempts = 0
        self.status = "等待对局"

    def tick(self, client, db):
        phase = client.gameflow_phase
        active = phase in ("InProgress", "Reconnect")
        ended = phase in ("WaitingForStats", "PreEndOfGame", "EndOfGame")
        if active or (ended and not self.pending):
            session = client.gameflow_session or {}
            gid = int((session.get("gameData") or {}).get("gameId") or 0)
            if ended and not gid:
                return "暂未同步 · 无对局编号"
            if gid and gid != self.game:
                self.game = gid
                self.attempts = 0
                self.pending = True
            if active:
                self.playing = True
                self.status = "尚未结束" if gid else "暂未同步 · 无对局编号"
                if not gid:
                    self.game = None
                    self.pending = False
                return self.status
        if self.playing and not ended and phase not in ("Lobby", "Matchmaking", "ReadyCheck"):
            return self.status
        self.playing = False
        if not self.pending or not self.game:
            return self.status
        self.attempts += 1
        try:
            data = client.match_detail(self.game)
            parsed = parse_match(data)
            if parsed["game_id"] != self.game:
                raise ValueError("Wrong game")
            if parsed["queue_id"] not in (420,422,440,710):
                self.pending = False
                self.status = "本局不计入排位" if parsed["queue_id"] else "暂未同步 · 队列未知"
                return self.status
            me = client.current_summoner
            sid = str(me.get("summonerId") or me.get("puuid") or "")
            if sid in ("", "0") or not any(p["summoner_id"] == sid for p in parsed["participants"]):
                raise ValueError("Account mismatch")
            if len(parsed["participants"]) != 10:
                raise ValueError("Incomplete roster")
            save_match(db, parsed)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError):
            self.pending = self.attempts < 6
            self.status = (f"等待战绩 · {self.attempts}/6" if self.pending
                           else "暂未同步 · 请点击同步战绩")
            return self.status
        self.pending = False
        self.status = f"已保存 · 排位 {self.game} · 10 人"
        return self.status
