"""Incremental import of available LCU match history."""

import sqlite3
import time
from dataclasses import dataclass

from lcu_tracker import parse_match, save_match, match_time


@dataclass
class SyncResult:
    seen: int = 0
    added: int = 0
    skipped: int = 0
    failed: int = 0
    warning: str = ""
    paused: bool = False


def _limit(conn, result, exc=None):
    """Honor a history service cooldown across UI refreshes and restarts."""
    if exc is None:
        conn.execute("CREATE TABLE IF NOT EXISTS history_pause (id INTEGER PRIMARY KEY, until_ts INTEGER)")
        row = conn.execute("SELECT until_ts FROM history_pause WHERE id=1").fetchone()
        if not row or row[0] <= time.time():
            return False
    else:
        response = getattr(exc, "response", None)
        if getattr(response, "status_code", None) != 429:
            return False
        value = response.headers.get("Retry-After", "")
        delay = max(1, int(value)) if value.isdecimal() and len(value) <= 9 else 300
        with conn:
            conn.execute("INSERT OR REPLACE INTO history_pause VALUES (1, ?)", (time.time()+delay,))
    result.warning = "客户端暂时限流（HTTP 429），稍后自动继续。"
    result.paused = True
    return True


def _fetch(method, *args):
    for attempt in range(3):
        try:
            return method(*args)
        except OSError as exc:
            response = getattr(exc, "response", None)
            if response is not None and response.status_code < 500 and response.status_code != 408:
                raise
            if attempt == 2:
                raise
            time.sleep(0.5 * (attempt + 1))


def _game_id(row):
    if isinstance(row, dict):
        value = str(row.get("gameId") or row.get("gameid"))
        if len(value) <= 19 and value.isdecimal() and 0 < int(value) < 2**63:
            return int(value)
    return None


def sync_history(client, conn, progress=None) -> SyncResult:
    """Count every returned row once per distinct page, including skipped rows."""
    result = SyncResult()
    if _limit(conn, result):
        return result
    pages = set()
    while True:
        try:
            rows = _fetch(client.match_history, result.seen, 20)
            if not isinstance(rows, list):
                raise ValueError("Invalid history page")
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError) as exc:
            if _limit(conn, result, exc):
                break
            code = getattr(getattr(exc, "response", None), "status_code", None)
            reason = f"HTTP {code}" if code else "连接或数据异常"
            result.warning = f"战绩列表暂不可用（{reason}），已保留已有记录。"
            break
        if not rows:
            break
        ids = tuple(map(_game_id, rows))
        if ids in pages:
            result.warning = "列表已返回重复页，已停止翻页。"
            break
        pages.add(ids)
        for gid, listing in zip(ids, rows):
            result.seen += 1
            try:
                if gid is None:
                    raise ValueError("Missing game ID")
                if conn.execute("SELECT 1 FROM matches WHERE game_id=?", (gid,)).fetchone():
                    if match_time(listing):
                        with conn:
                            conn.execute("UPDATE matches SET started_ms=? WHERE game_id=? AND started_ms IS NULL",
                                         (match_time(listing), gid))
                    result.skipped += 1
                else:
                    parsed = parse_match(_fetch(client.match_detail, gid))
                    parsed["started_ms"] = parsed.get("started_ms") or match_time(listing)
                    if parsed["game_id"] != gid:
                        raise ValueError("Mismatched game ID")
                    if save_match(conn, parsed):
                        result.added += 1
                    else:
                        result.skipped += 1
            except (OSError, ValueError, TypeError, AttributeError, RuntimeError,
                    KeyError, OverflowError, sqlite3.Error) as exc:
                result.failed += 1
                if _limit(conn, result, exc):
                    return result
                result.warning = f"部分对局同步失败（{type(exc).__name__}），可稍后重试。"
            if progress is not None:
                progress(result.seen, result.added, result.failed)
    return result


def local_ids(roots):
    """Read only the GameID field in game log headers, newest first."""
    import re
    ids = {}
    for root in roots:
        folder = root / "Game/Logs/GameLogs"
        for path in sorted(folder.glob("*/*r3dlog.txt"), reverse=True):
            try:
                with path.open("rb") as handle:
                    match = re.search(rb"\bGameID=(\d{6,18})\b", handle.read(200000))
                if match and int(match[1]):
                    ids[int(match[1])] = None
            except OSError:
                continue
    return list(ids)


def backfill(client, conn, ids, result, progress=None):
    """Look up local candidates in LCU. Never infer results from the log."""
    if result.paused:
        return
    import hashlib
    known = {row[0] for row in conn.execute("SELECT game_id FROM matches")}
    pending = [gid for gid in dict.fromkeys(ids) if gid not in known]
    if not pending:
        return
    try:
        me = client.current_summoner.get("puuid")
    except (OSError, ValueError, AttributeError):
        me = None
    if not me:
        result.warning += " 无法确认当前账号，暂停补录。"
        return
    account = hashlib.sha256(me.encode()).hexdigest()
    conn.execute("""CREATE TABLE IF NOT EXISTS history_retry (
        account TEXT, game_id INTEGER, retry_at INTEGER,
        PRIMARY KEY (account, game_id))""")
    now = int(time.time())
    if "other_account" not in {r[1] for r in conn.execute("PRAGMA table_info(history_retry)")}:
        with conn:
            conn.execute("ALTER TABLE history_retry ADD COLUMN other_account INTEGER DEFAULT 0")
            # Legacy rows did not distinguish timeouts from account mismatches.
            conn.execute("UPDATE history_retry SET retry_at=min(retry_at, ?)", (now + 300,))
    if "missing" not in {r[1] for r in conn.execute("PRAGMA table_info(history_retry)")}:
        conn.execute("ALTER TABLE history_retry ADD COLUMN missing INTEGER DEFAULT 0")
    unavailable = set()
    retries = {}
    for gid, due, other, missing in conn.execute(
            "SELECT game_id, retry_at, other_account, missing FROM history_retry WHERE account=?", (account,)):
        if other and due > now:
            known.add(gid)
        if missing and due > now and gid not in known:
            unavailable.add(gid)
        retries[gid] = due
    # Game IDs are positive. Zero reserves an account-wide rate limit.
    if retries.get(0, 0) > now:
        result.warning += " HTTP 429，日志补录暂时限流。"
        return
    pending.sort(key=lambda gid: retries.get(gid, -1))
    # Prefer IDs not yet tried. Do not hammer an unavailable history service.
    failures = 0
    for gid in pending:
        if gid in known or retries.get(gid, 0) > now:
            continue
        missing = False
        other = False
        limited = False
        result.seen += 1
        if progress:
            progress(result.seen, result.added, result.failed)
        try:
            data = client.match_detail(gid)
            if _game_id(data) != gid:
                raise ValueError("Unexpected game ID")
            players = [row.get("player") or row for row in data.get("participantIdentities") or []]
            if not any(p.get("puuid") for p in players):
                raise ValueError("Missing identities")
            if any(p.get("puuid") == me for p in players):
                parsed = parse_match(data)
                if save_match(conn, parsed):
                    result.added += 1
                else:
                    result.skipped += 1
                known.add(gid)
                delay = 0
            else:
                if not all(p.get("puuid") for p in players):
                    raise ValueError("Incomplete identities")
                result.skipped += 1
                known.add(gid)
                other = True
                delay = 86400
            failures = 0
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, sqlite3.IntegrityError) as exc:
            result.failed += 1
            failures += 1
            delay = 300
            response = getattr(exc, "response", None)
            if getattr(response, "status_code", None) == 404:
                unavailable.add(gid)
                missing = True
                failures = 0
                delay = 86400
                result.failed -= 1
                result.skipped += 1
            elif getattr(response, "status_code", None) == 429:
                limited = True
                seconds = str(getattr(response, "headers", {}).get("Retry-After", ""))
                if seconds.isdecimal() and len(seconds) <= 9:
                    delay = max(1, int(seconds))
                result.warning += " HTTP 429，日志补录暂时限流。"
        with conn:
            due = int(time.time()) + delay
            conn.executemany(
                "INSERT OR REPLACE INTO history_retry (account, game_id, retry_at, other_account, missing) VALUES (?,?,?,?,?)",
                [(account, key, due, other, missing) for key in ([gid, 0] if limited else [gid])])
        if limited or failures >= 3:
            break
        time.sleep(0.15)
    absent = len(unavailable.intersection(pending))
    if absent:
        result.warning += ("\n" if result.warning else "") + f"{absent} 局暂无详情（HTTP 404），24 小时后重试。"
    remaining = sum(gid not in known and gid not in unavailable for gid in pending)
    if remaining:
        if result.warning:
            result.warning += "\n"
        result.warning += f"日志中另有 {remaining} 个编号待核实，将自动继续尝试。"
