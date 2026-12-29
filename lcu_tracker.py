r"""
lcu_tracker.py — 英雄联盟对局自动记录器
基于 LCU API（参考 LeagueAkari / ARAM_catch_him），默认手动保存
所有人的召唤师 ID、胜负、使用英雄到 SQLite。

用法：
    python lcu_tracker.py              # 抓取最近一局（手动触发）
    python lcu_tracker.py --daemon     # 自动监控模式（打完自动记录）

国服兼容：
    - WeGame 启动的客户端有时提权，lockfile 可能读不到
    - 自动回退到从 LeagueClientUx.log 提取端口和 token
    - 也支持手动指定 LOL 安装目录：python lcu_tracker.py --lol-dir "D:\WeGameApps\英雄联盟"
"""

from __future__ import annotations

import argparse
import base64
import logging
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import psutil
import requests
import urllib3

from champions import CHAMPION_MAP

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── 日志 ──────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("lcu_tracker")

# ── LCU 连接 ────────────────────────────────────────

LCU_LOCKFILE_NAME = "lockfile"
LCU_LOG_NAME = "LeagueClientUx.log"
DEFAULT_LOL_DIRS = [
    # 腾讯 WeGame 默认路径
    Path("D:/WeGameApps/英雄联盟"),
    Path("C:/WeGameApps/英雄联盟"),
    Path("E:/WeGameApps/英雄联盟"),
    # 外服 Riot 默认路径
    Path("C:/Riot Games/League of Legends"),
    Path("D:/Riot Games/League of Legends"),
]


@dataclass(frozen=True)
class LockfileInfo:
    """lockfile 的内容: LeagueClient:pid:port:password:https"""
    name: str       # "LeagueClient"
    pid: int
    port: int
    password: str = field(repr=False)   # remoting-auth-token
    protocol: str   # "https"

    @property
    def base_url(self) -> str:
        return f"{self.protocol}://127.0.0.1:{self.port}"

    @property
    def auth_header(self) -> dict[str, str]:
        raw = f"riot:{self.password}"
        encoded = base64.b64encode(raw.encode()).decode()
        return {"Authorization": f"Basic {encoded}"}


class LCUClient:
    """LCU API 客户端"""

    def __init__(self, lockfile: LockfileInfo):
        self._base = lockfile.base_url
        self._auth = lockfile.auth_header
        self._session = requests.Session()
        self._session.headers.update(self._auth)
        self._session.verify = False
        self._session.trust_env = False

    def _get(self, path: str) -> Any:
        url = f"{self._base}{path}"
        try:
            r = self._session.get(url, timeout=(3, 9))
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            log.warning(f"LCU API 请求失败: {path} — {e}")
            raise

    # ── gameflow ──
    @property
    def gameflow_phase(self) -> str:
        return self._get("/lol-gameflow/v1/gameflow-phase")

    @property
    def gameflow_session(self) -> dict:
        return self._get("/lol-gameflow/v1/session")

    # ── 当前召唤师 ──
    @property
    def current_summoner(self) -> dict:
        return self._get("/lol-summoner/v1/current-summoner")

    # ── 战绩 ──
    def match_history(self, start: int = 0, count: int = 20) -> list[dict]:
        """获取最近对局列表"""
        data = self._get(
            f"/lol-match-history/v1/products/lol/current-summoner/matches"
            f"?begIndex={start}&endIndex={start + count}"
        )
        return data.get("games", {}).get("games", [])

    def match_detail(self, game_id: int) -> dict:
        """获取对局详情（10 人数据）"""
        return self._get(f"/lol-match-history/v1/games/{game_id}")

    def match_detail_by_match(self, match: dict) -> dict:
        """从上一步 match_history 返回的 dict 中获取详情（不同客户端版本字段名可能不同）"""
        game_id = match.get("gameId") or match.get("gameid")
        if not game_id:
            raise ValueError(f"match 中没有 gameId: {list(match.keys())}")
        return self.match_detail(game_id)


# ── lockfile 发现 ────────────────────────────────────

def _find_lockfile_in_dir(game_dir: Path) -> Optional[Path]:
    """在给定目录及其子目录中搜索 lockfile"""
    if not game_dir.exists():
        return None
    # 1. 直接在目录根
    candidate = game_dir / LCU_LOCKFILE_NAME
    if candidate.exists():
        return candidate
    # 2. 在 LeagueClient 子目录
    candidate = game_dir / "LeagueClient" / LCU_LOCKFILE_NAME
    if candidate.exists():
        return candidate
    # 3. 递归搜索（深度 2）
    for p in game_dir.rglob(LCU_LOCKFILE_NAME):
        if p.is_file():
            # 检查是否在 LeagueClient 相关目录
            parts = p.parts
            for part in parts:
                if "league" in part.lower() or "client" in part.lower():
                    return p
    return None


def _parse_lockfile(path: Path) -> Optional[LockfileInfo]:
    """解析 lockfile"""
    try:
        text = path.read_text(encoding="utf-8").strip()
        parts = text.split(":")
        if len(parts) >= 5:
            return LockfileInfo(parts[0], int(parts[1]), int(parts[2]), parts[3], parts[4])
    except Exception:
        pass
    return None


def _extract_from_log(log_path: Path) -> Optional[LockfileInfo]:
    """从 LeagueClientUx.log 中提取端口和 token（国服 WeGame 回退方案）"""
    if not log_path.exists():
        return None
    try:
        with log_path.open(encoding="utf-8", errors="ignore") as stream:
            text = stream.read(1024 * 1024)
    except Exception:
        return None

    port_match = re.search(r"--app-port=(\d+)", text)
    token_match = re.search(r"--remoting-auth-token=(\S+)", text)

    if port_match and token_match:
        port = int(port_match.group(1))
        token = token_match.group(1).rstrip('"\'')
        return LockfileInfo("LeagueClient", 0, port, token, "https")

    return None


def _find_log_in_dir(game_dir: Path) -> Optional[Path]:
    """在给定目录中搜索 LeagueClientUx.log"""
    if not game_dir.exists():
        return None
    # WeGame writes the client PID and timestamp in the UX log filename.
    for folder in (game_dir / "LeagueClient", game_dir):
        latest = max(folder.glob("*_LeagueClientUx.log"), default=None)
        if latest:
            match = re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}_\d+_(\d+)_LeagueClientUx.log", latest.name)
            if match and psutil.pid_exists(int(match[1])):
                return latest
    # 常见位置
    candidates = [
        game_dir / "LeagueClient" / "Logs" / "LeagueClient Logs" / LCU_LOG_NAME,
        game_dir / "Logs" / LCU_LOG_NAME,
    ]
    for c in candidates:
        if c.exists():
            return c
    # 递归
    for p in game_dir.rglob(LCU_LOG_NAME):
        if p.is_file():
            return p
    return None


def from_running_client(processes, lol_dir=None):
    """Use only the active game client, never Riot launcher parameters."""
    for proc in processes:
        try:
            name = proc.info.get("name") or proc.name()
            if not name or name.lower() != "leagueclientux.exe":
                continue
            if lol_dir and not Path(proc.exe()).resolve().is_relative_to(lol_dir.resolve()):
                continue
            args = dict(arg.split("=", 1) for arg in proc.cmdline()
                        if arg.startswith(("--app-port=", "--remoting-auth-token=")))
            port = int(args["--app-port"])
            token = args["--remoting-auth-token"].strip('"')
            if 0 < port <= 65535 and token:
                return LockfileInfo("LeagueClient", proc.pid, port, token, "https")
        except (psutil.Error, OSError, ValueError, KeyError):
            continue
    return None


def discover_lcu(lol_dir: Optional[Path] = None) -> LockfileInfo:
    """
    发现 LCU 连接信息。
    优先运行中的客户端，再检查安装目录。
    """
    active = from_running_client(psutil.process_iter(["name"]), lol_dir)
    if active:
        return active
    search_dirs = [lol_dir] if lol_dir else DEFAULT_LOL_DIRS

    for d in search_dirs:
        lf_path = _find_lockfile_in_dir(d)
        if lf_path:
            info = _parse_lockfile(lf_path)
            if info:
                log.info(f"从 lockfile 连接: {lf_path}")
                return info

        log_path = _find_log_in_dir(d)
        if log_path:
            info = _extract_from_log(log_path)
            if info:
                log.info(f"从 log 提取连接信息: {log_path}")
                return info

    raise RuntimeError(
        "找不到 LCU 连接信息。请确认英雄联盟客户端正在运行，"
        "或用 --lol-dir 指定安装目录。"
    )


# ── 英雄名称映射 ────────────────────────────────────
def champion_name(champion_id: int) -> str:
    return CHAMPION_MAP.get(champion_id, f"英雄#{champion_id}")


# ── 数据库 ──────────────────────────────────────────

def init_db(db_path: Path) -> sqlite3.Connection:
    """初始化 SQLite 数据库"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS matches (
            game_id        INTEGER NOT NULL,
            recorded_at    TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
            game_mode      TEXT,
            game_duration  INTEGER,  -- 秒
            PRIMARY KEY (game_id)
        );

        CREATE TABLE IF NOT EXISTS participants (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id        INTEGER NOT NULL,
            summoner_name  TEXT    NOT NULL,
            summoner_id    TEXT,         -- summonerId / puuid
            champion_id    INTEGER NOT NULL,
            champion_name  TEXT    NOT NULL,
            team           TEXT    NOT NULL CHECK (team IN ('blue', 'red')),
            win            INTEGER NOT NULL CHECK (win IN (0, 1)),
            kills          INTEGER,
            deaths         INTEGER,
            assists        INTEGER,
            FOREIGN KEY (game_id) REFERENCES matches(game_id),
            UNIQUE(game_id, summoner_id, champion_id)
        );

        CREATE INDEX IF NOT EXISTS idx_participants_name
            ON participants(summoner_name);
        CREATE INDEX IF NOT EXISTS idx_participants_champion
            ON participants(champion_name);
    """)
    if "started_ms" not in {r[1] for r in conn.execute("PRAGMA table_info(matches)")}:
        conn.execute("ALTER TABLE matches ADD COLUMN started_ms INTEGER")
    if "queue_id" not in {r[1] for r in conn.execute("PRAGMA table_info(matches)")}:
        conn.execute("ALTER TABLE matches ADD COLUMN queue_id INTEGER")
    conn.executescript("""
        CREATE VIEW IF NOT EXISTS ranked_matches AS
        SELECT * FROM matches WHERE queue_id IN (420,422,440,710);
        CREATE VIEW IF NOT EXISTS ranked_participants AS
        SELECT p.* FROM participants p INNER JOIN ranked_matches m USING(game_id);
    """)
    # Upgrade existing databases in place without rewriting old matches.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(participants)")}
    for name in ("subteam_id", "placement"):
        if name not in columns:
            conn.execute(f"ALTER TABLE participants ADD COLUMN {name} INTEGER")
    conn.commit()
    return conn


# ── 对局数据解析 ────────────────────────────────────

def queue_number(data):
    for key in ("queueId", "queue_id", "queueid"):
        value = str(data.get(key))
        if value.isdecimal() and len(value) < 10:
            return int(value)
    return None


def recover_queues(conn, client, progress=None):
    """Classify legacy games only by verified LCU details. Leave unknowns out of reports."""
    pending = conn.execute("SELECT game_id FROM matches WHERE queue_id IS NULL ORDER BY game_id DESC").fetchall()
    failures = 0
    for index, (gid,) in enumerate(pending, 1):
        try:
            detail = client.match_detail(gid)
            q = queue_number(detail)
            if q is None or int(detail.get("gameId") or detail.get("gameid") or 0) != gid:
                raise ValueError("Missing queue or mismatched detail")
            with conn:
                conn.execute("UPDATE matches SET queue_id=? WHERE game_id=?", (q, gid))
            failures = 0
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            failures += 1
            if failures >= 3 or getattr(getattr(exc, "response", None), "status_code", 0) == 429:
                break
        if progress:
            progress(index, len(pending))
        time.sleep(0.12)


def match_time(data):
    for field in ("gameStartTimestamp", "gameCreation"):
        value = data.get(field)
        if str(value).isdecimal() and len(str(value)) == 13:
            ms = int(value)
            if 1230768000000 <= ms <= (time.time()+300)*1000:
                return ms
    return None


def recover_times(conn, client):
    """Backfill a bounded batch without replacing a verified timestamp."""
    pending = conn.execute("""SELECT game_id FROM ranked_matches
        WHERE started_ms IS NULL ORDER BY game_id DESC LIMIT 20""").fetchall()
    for (gid,) in pending:
        try:
            detail = client.match_detail(gid)
            ms = match_time(detail)
            if ms and int(detail.get("gameId") or detail.get("gameid") or 0) == gid:
                with conn:
                    conn.execute("UPDATE matches SET started_ms=? WHERE game_id=? AND started_ms IS NULL",
                                 (ms, gid))
        except (OSError, ValueError, AttributeError, TypeError, RuntimeError) as exc:
            if getattr(getattr(exc, "response", None), "status_code", None) != 404:
                break
        time.sleep(0.2)


def parse_match(match_data: dict) -> dict:
    """Normalize a match detail, joining player identities by participant ID."""
    def number(value):
        if not str(value).isdecimal() or int(value) <= 0:
            raise ValueError(f"Invalid match field: {value!r}")
        return int(value)

    def result(value):
        key = str(value).strip().lower()
        if key in ("win", "true", "1", "victory"):
            return 1
        if key in ("fail", "loss", "lose", "false", "0", "defeat"):
            return 0
        raise ValueError(f"Invalid win value: {value!r}")

    if not isinstance(match_data, dict):
        raise ValueError("Missing match detail")
    game_id = number(match_data.get("gameId") or match_data.get("gameid"))
    rows = match_data.get("participants")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Missing participants")

    mode = match_data.get("gameMode") or match_data.get("game_type", "")
    if len(match_data.get("participantIdentities") or []) > len(rows):
        raise ValueError("对局详情不完整，请稍后重试")
    if mode in ("CLASSIC", "ARAM") and len(rows) != 10 and match_data.get("gameType") != "CUSTOM_GAME":
        raise ValueError("常规对局不足或超过 10 人，请确认战绩已更新")
    identities = {
        str(entry["participantId"]): entry.get("player") or entry
        for entry in match_data.get("participantIdentities") or []
        if isinstance(entry, dict) and entry.get("participantId") is not None
    }
    team_win = {
        str(t.get("teamId") or t.get("teamid") or t.get("team_id")): t.get("win")
        for t in match_data.get("teams") or [] if isinstance(t, dict)
    }
    participants = []
    for p in rows:
        if not isinstance(p, dict):
            raise ValueError("Invalid participant")
        identity = identities.get(str(p.get("participantId")), {})
        nested = p.get("player") or {}
        stats = p.get("stats") or {}
        if not all(isinstance(obj, dict) for obj in (identity, nested, stats)):
            raise ValueError("Invalid player or stats")
        player = {**p, **nested, **identity}
        name = player.get("gameName") or player.get("riotIdGameName")
        tag = player.get("tagLine") or player.get("riotIdTagline")
        if name and tag:
            name = f"{name}#{tag}"
        name = name or player.get("summonerName") or player.get("summoner_name") or "Unknown"
        sid = player.get("summonerId") or player.get("summoner_id")
        if not sid or str(sid).strip() in ("", "0"):
            sid = player.get("puuid")
        champion = number(player.get("championId") or player.get("champion_id"))
        tid = str(player.get("teamId") or player.get("teamid") or player.get("team_id"))
        if tid not in ("100", "200"):
            raise ValueError(f"Invalid team: {tid}")
        win = next((obj["win"] for obj in (p, stats, nested, identity)
                    if obj.get("win") is not None), team_win.get(tid))
        if mode == "CLASSIC" and queue_number(match_data) in (420, 422, 440, 710):
            values = [stats.get(key, player.get(key)) for key in ("kills", "deaths", "assists")]
            if name == "Unknown" or any(type(v) is not int or v < 0 for v in values):
                raise ValueError("Incomplete ranked player")
        participants.append({
            "summoner_name": name,
            "summoner_id": str(sid) if sid else None,
            "champion_id": champion,
            "champion_name": champion_name(champion),
            "team": "blue" if tid == "100" else "red",
            "win": result(win),
            "subteam_id": stats.get("playerSubteamId") or None,
            "placement": stats.get("subteamPlacement") or None,
            **{key: stats.get(key, player.get(key, 0)) for key in ("kills", "deaths", "assists")},
        })

    return {
        "game_id": game_id,
        "game_mode": mode,
        "started_ms": match_time(match_data),
        "queue_id": queue_number(match_data),
        "duration": match_data.get("gameDuration") or match_data.get("game_length", 0),
        "participants": participants,
    }


def save_match(conn: sqlite3.Connection, parsed: dict) -> int:
    """Insert the entire match atomically. Return zero for a repeated game."""
    if not parsed.get("participants") or int(parsed.get("game_id") or 0) <= 0:
        raise ValueError("Invalid or empty match")
    with conn:
        cursor = conn.execute(
            """INSERT INTO matches (game_id, game_mode, game_duration, queue_id, started_ms)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT(game_id) DO NOTHING""",
            (parsed["game_id"], parsed["game_mode"], parsed["duration"], parsed.get("queue_id"), parsed.get("started_ms")),
        )
        if cursor.rowcount == 0:
            if parsed.get("started_ms"):
                conn.execute("UPDATE matches SET started_ms=? WHERE game_id=? AND started_ms IS NULL",
                             (parsed["started_ms"],parsed["game_id"]))
            return 0
        conn.executemany(
            """INSERT INTO participants
               (game_id, summoner_name, summoner_id, champion_id, champion_name,
                team, win, kills, deaths, assists, subteam_id, placement)
               VALUES (:game_id, :summoner_name, :summoner_id, :champion_id, :champion_name,
                       :team, :win, :kills, :deaths, :assists, :subteam_id, :placement)""",
            ({**p, "game_id": parsed["game_id"]} for p in parsed["participants"]),
        )
    return len(parsed["participants"])


# ── 统计查询 ─────────────────────────────────────────

def print_stats(conn: sqlite3.Connection):
    """打印统计汇总"""
    cur = conn.execute("SELECT COUNT(*) FROM ranked_matches")
    total_matches = cur.fetchone()[0]

    cur = conn.execute("SELECT COUNT(DISTINCT summoner_name) FROM ranked_participants")
    total_players = cur.fetchone()[0]

    cur = conn.execute("SELECT COUNT(DISTINCT champion_name) FROM ranked_participants")
    total_champions = cur.fetchone()[0]

    print(f"\n── 排位统计 ──")
    print(f"  已记录对局: {total_matches}")
    print(f"  遇到过的玩家: {total_players}")
    print(f"  出现过的英雄: {total_champions}")

    # 常遇到的玩家 Top 10
    cur = conn.execute("""
        SELECT summoner_name, COUNT(*) as cnt
        FROM ranked_participants
        GROUP BY summoner_name
        ORDER BY cnt DESC
        LIMIT 10
    """)
    print(f"\n  【最常遇到的玩家】")
    for row in cur.fetchall():
        print(f"    {row[0]:20s}  {row[1]} 次")

    # 最常见的英雄 Top 10
    cur = conn.execute("""
        SELECT champion_name, COUNT(*) as cnt
        FROM ranked_participants
        GROUP BY champion_name
        ORDER BY cnt DESC
        LIMIT 10
    """)
    print(f"\n  【最常出现的英雄】")
    for row in cur.fetchall():
        print(f"    {row[0]:12s}  {row[1]} 次")


# ── 主循环 ──────────────────────────────────────────

def run_once(client: LCUClient, conn: sqlite3.Connection, verbose: bool = True):
    """抓取最近一局对局并存储"""
    matches = client.match_history(0, 1)
    if not matches:
        log.info("暂无对局记录")
        return

    latest = matches[0]
    game_id = latest.get("gameId") or latest.get("gameid")
    if not game_id:
        log.warning("无法获取 gameId")
        return

    # 检查是否已经记录过
    cur = conn.execute("SELECT 1 FROM matches WHERE game_id = ?", (game_id,))
    if cur.fetchone():
        if verbose:
            log.info(f"对局 {game_id} 已记录，跳过")
        return

    log.info(f"正在抓取对局 {game_id} ...")
    detail = client.match_detail(game_id)
    parsed = parse_match(detail)
    count = save_match(conn, parsed)

    if count > 0 and verbose:
        log.info(f"已记录对局 {game_id}，{count} 名玩家")
        for p in parsed["participants"]:
            mark = "胜" if p["win"] else "负"
            log.info(f"  {mark} {p['summoner_name']:16s} {p['champion_name']:10s} "
                     f"{p['kills']}/{p['deaths']}/{p['assists']}")


def run_daemon(client: LCUClient, conn: sqlite3.Connection, poll_interval: float = 5.0):
    """常驻监控，检测对局结束并自动记录"""
    log.info("开始监控对局状态... (Ctrl+C 退出)")
    log.info(f"轮询间隔: {poll_interval}s")

    last_phase: Optional[str] = None
    recorded_ids: set[int] = set()

    # 加载已记录的 game_id
    for row in conn.execute("SELECT game_id FROM matches"):
        recorded_ids.add(row[0])

    while True:
        try:
            phase = client.gameflow_phase
        except Exception:
            log.debug("无法连接 LCU，等待客户端启动...")
            time.sleep(poll_interval)
            continue

        # 检测对局结束: InProgress → WaitingForStats
        if last_phase == "InProgress" and phase in ("WaitingForStats", "PreEndOfGame"):
            log.info("检测到对局结束，等待结算数据...")
            time.sleep(3)  # 给客户端一点时间生成结算数据

            try:
                matches = client.match_history(0, 3)
                for m in matches:
                    gid = m.get("gameId") or m.get("gameid")
                    if gid and gid not in recorded_ids:
                        detail = client.match_detail(gid)
                        parsed = parse_match(detail)
                        count = save_match(conn, parsed)
                        recorded_ids.add(gid)
                        log.info(f"已记录对局 {gid}，{count} 名玩家")
                        print_stats(conn)
            except Exception as e:
                log.error(f"抓取对局数据失败: {e}")

        if phase != last_phase:
            log.debug(f"gameflow: {last_phase} → {phase}")

        last_phase = phase
        time.sleep(poll_interval)


# ── 入口 ────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="英雄联盟对局自动记录器")
    parser.add_argument("--lol-dir", type=Path, help="LOL 安装目录")
    parser.add_argument("--db", type=Path, default=None,
                        help="SQLite 数据库路径 (默认: 当前用户共享数据库)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="手动记录最近一局（默认）")
    mode.add_argument("--daemon", action="store_true", help="自动监控模式（打完自动记录）")
    parser.add_argument("--interval", type=float, default=5.0,
                        help="轮询间隔秒数，仅 --daemon 模式有效 (默认: 5)")
    parser.add_argument("--stats", action="store_true", help="打印统计后退出")
    args = parser.parse_args()

    if args.db is None:
        from storage import default_db, prepare
        args.db = prepare(default_db())
    conn = init_db(args.db)
    try:
        if args.stats:
            print_stats(conn)
            return
        client = LCUClient(discover_lcu(args.lol_dir))
        if args.daemon:
            run_daemon(client, conn, args.interval)
        else:
            run_once(client, conn)
    except KeyboardInterrupt:
        log.info("已退出")
    except (RuntimeError, ValueError, requests.RequestException, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
