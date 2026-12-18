"""Independent, read-only SQLite audit. Prints aggregate counts only."""

import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from fractions import Fraction
from pathlib import Path


def summarize(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        games = {gid: [] for gid, in db.execute("SELECT game_id FROM ranked_matches")}
        has_local = bool(db.execute("PRAGMA table_info(local_players)").fetchall())
        local = {str(sid) for sid, in db.execute(
            "SELECT summoner_id FROM local_players"
        )} if has_local else set()
        players = defaultdict(set)
        anonymous = 0
        for gid, sid, k, d, a in db.execute(
            "SELECT game_id, summoner_id, kills, deaths, assists FROM ranked_participants"
        ):
            sid = str(sid or "").strip()
            if sid and sid != "0":
                players[sid].add(gid)
            else:
                anonymous += 1
            score = None if None in (k, d, a) else Fraction(k + a, max(1, d))
            games[gid].append((sid, score))

    lowest = Counter()
    ties = incomplete = lowest_rows = 0
    for rows in games.values():
        if not rows or any(score is None for _, score in rows):
            incomplete += 1
            continue
        minimum = min(score for _, score in rows)
        bottom = [sid for sid, score in rows if score == minimum]
        ties += len(bottom) > 1
        lowest_rows += len(bottom)
        lowest.update({sid for sid in bottom if sid in players})

    encounters = Counter(len(ids) for sid, ids in players.items() if sid not in local)
    return {
        "matches": len(games),
        "participants": sum(map(len, games.values())),
        "players": len(players),
        "anonymous_appearances": anonymous,
        "local_table_present": has_local,
        "local_players_in_matches": len(local.intersection(players)),
        "encounter_players": sum(encounters.values()),
        "repeat_encounter_players": sum(n for count, n in encounters.items() if count > 1),
        "players_by_encounter_count": dict(sorted(encounters.items())),
        "matches_without_complete_kda": incomplete,
        "matches_with_tied_lowest": ties,
        "lowest_kda_appearances": lowest_rows,
        "lowest_kda_players": len(lowest),
        "players_by_lowest_count": dict(sorted(Counter(lowest.values()).items())),
    }


if __name__ == "__main__":
    print(json.dumps(summarize(Path(__file__).parent / "dist" / "match_data.db"), indent=2))
