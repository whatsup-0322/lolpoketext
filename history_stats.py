"""Compact global match history for the tray display."""

import sqlite3


def _label(value, limit=18):
    text = " ".join(value.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def format_stats(conn: sqlite3.Connection) -> str:
    games = conn.execute("SELECT COUNT(*) FROM ranked_matches").fetchone()[0]
    known = "TRIM(COALESCE(summoner_id, '')) NOT IN ('', '0')"
    players, heroes, anonymous = conn.execute(f"""
        SELECT COUNT(DISTINCT CASE WHEN {known} THEN summoner_id END),
               COUNT(DISTINCT champion_id), COUNT(*) FILTER (WHERE NOT ({known}))
        FROM ranked_participants
    """).fetchone()
    lines = [f"排位对局: {games} | 玩家: {players} | 英雄: {heroes}"]
    if anonymous:
        lines.append(f"无ID: {anonymous}人次（未计入玩家数）")

    modes = conn.execute("""
        SELECT CASE queue_id WHEN 440 THEN '灵活排位' WHEN 710 THEN '五人排位' ELSE '单双排' END, COUNT(*) AS n
        FROM ranked_matches GROUP BY 1 ORDER BY n DESC, 1 LIMIT 3
    """)
    for mode, count in modes:
        lines.append(f"模式  {_label(mode)} {count}局")

    # SQLite takes the ungrouped name from the row with MAX(id), the latest insert.
    frequent = conn.execute(f"""
        SELECT summoner_name, COUNT(DISTINCT game_id) AS n,
               COUNT(DISTINCT CASE WHEN win THEN game_id END), MAX(id)
        FROM ranked_participants WHERE {known}
        GROUP BY summoner_id ORDER BY n DESC, summoner_id LIMIT 3
    """)
    for name, count, wins, _ in frequent:
        lines.append(f"常见玩家  {_label(name)} {count}局 {wins}胜")

    popular = conn.execute("""
        SELECT champion_name, COUNT(*) AS n, MAX(id)
        FROM ranked_participants GROUP BY champion_id ORDER BY n DESC, champion_id LIMIT 2
    """)
    for name, count, _ in popular:
        lines.append(f"热门英雄  {_label(name)} {count}次")
    return "\n".join(_label(line, 42) for line in lines)
