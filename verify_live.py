"""Read the latest LCU detail twice and verify persistence without touching user data."""
import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from lcu_tracker import LCUClient, discover_lcu, init_db, parse_match, save_match


def verify(directory):
    client = LCUClient(discover_lcu(directory))
    print("phase", client.gameflow_phase)
    games = client.match_history(0, 1)
    if not games:
        raise RuntimeError("No recent matches returned")
    game = games[0]
    gid = game.get("gameId") or game.get("gameid")
    detail = client.match_detail(gid)
    print("mode", detail.get("gameMode"), "participants", len(detail.get("participants") or []),
          "identities", len(detail.get("participantIdentities") or []))
    for key in ("participants", "participantIdentities"):
        entries = detail.get(key) or []
        if entries:
            print(key, sorted(entries[0]), "player fields", sorted(entries[0].get("player") or {}))
    data = parse_match(detail)
    assert int(gid) == data["game_id"]
    players = data["participants"]
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "verify.db"
        with closing(init_db(db)) as conn:
            assert save_match(conn, data) == len(players)
        with closing(init_db(db)) as conn:
            assert save_match(conn, parse_match(client.match_detail(gid))) == 0
            assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
            rows = conn.execute("SELECT summoner_name,champion_id,team,win,kills,deaths,assists FROM participants ORDER BY id").fetchall()
            assert rows == [tuple(p[k] for k in ("summoner_name","champion_id","team","win","kills","deaths","assists")) for p in players]
            print("verified",len(rows),"wins",sum(p["win"] for p in players),
                  "blue",sum(p["team"] == "blue" for p in players),
                  "missing_names",sum(p["summoner_name"] == "Unknown" for p in players),
                  "missing_ids",sum(not p["summoner_id"] for p in players),
                  "unknown_champions",sum(p["champion_name"].startswith("英雄#") for p in players))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lol-dir", type=Path)
    verify(parser.parse_args().lol_dir)
