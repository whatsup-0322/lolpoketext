"""Shared per-user store. Import old databases read-only, once per installation."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys


def default_db():
    folder=Path.home()/".lolpoketext"
    config=folder/"data-dir.txt"
    if config.is_file():
        folder=Path(config.read_text(encoding="utf-8-sig").strip())
        if not folder.is_absolute() or len(folder.drive)!=2 or not folder.is_dir():
            raise ValueError("共享数据目录不可用，请检查 data-dir.txt，避免创建空库")
    return folder/"match_data.db"


def legacy_paths():
    folder = Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().parent
    dist = folder/"dist"
    if folder.name.lower()=="loltext" and folder.parent.name.startswith("v") and folder.parent.parent.name=="dist":
        dist = folder.parent.parent
    elif folder.name=="dist":
        dist = folder
    return [folder/"match_data.db",dist/"match_data.db",*sorted(dist.glob("v*/loltext/match_data.db"))]


def import_one(db, source):
    source.row_factory=sqlite3.Row
    source.execute("BEGIN")
    if source.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
        raise ValueError("旧数据库完整性检查失败")
    tables={r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "local_players" in tables:
        db.executemany("INSERT OR IGNORE INTO local_players VALUES(?)",
                       source.execute("SELECT summoner_id FROM local_players WHERE summoner_id IS NOT NULL"))
    for row in source.execute("SELECT * FROM matches"):
        m=dict(row)
        db.execute("""INSERT INTO matches(game_id,recorded_at,game_mode,game_duration,queue_id,started_ms)
            VALUES(?,?,?,?,?,?) ON CONFLICT(game_id) DO UPDATE SET
            recorded_at=min(matches.recorded_at,excluded.recorded_at),
            game_mode=coalesce(nullif(matches.game_mode,''),excluded.game_mode),
            game_duration=coalesce(nullif(matches.game_duration,0),excluded.game_duration),
            queue_id=coalesce(matches.queue_id,excluded.queue_id),
            started_ms=coalesce(matches.started_ms,excluded.started_ms)""",
            (m["game_id"],m["recorded_at"],m.get("game_mode"),m.get("game_duration"),m.get("queue_id"),m.get("started_ms")))
    mapping={}
    used=set()
    for row in source.execute("SELECT * FROM participants ORDER BY id"):
        p=dict(row)
        gid,sid=p["game_id"],p["summoner_id"]
        if sid and str(sid).strip() not in ("","0"):
            existing=db.execute("SELECT id FROM participants WHERE game_id=? AND summoner_id=?",(gid,sid)).fetchone()
        else:
            # Compare only within this game. Never combine anonymous players across games.
            candidates=db.execute("""SELECT id FROM participants WHERE game_id=? AND
                coalesce(trim(summoner_id),'') IN ('','0') AND team=? AND champion_id=? AND summoner_name=?""",
                (gid,p["team"],p["champion_id"],p["summoner_name"]))
            existing=next((x for x in candidates if x[0] not in used),None)
        if existing:
            pid=existing[0]
            db.execute("""UPDATE participants SET subteam_id=coalesce(subteam_id,?),
                       placement=coalesce(placement,?) WHERE id=?""",(p.get("subteam_id"),p.get("placement"),pid))
        else:
            columns="game_id summoner_name summoner_id champion_id champion_name team win kills deaths assists subteam_id placement".split()
            pid=db.execute("INSERT INTO participants("+",".join(columns)+") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           [p.get(k) for k in columns]).lastrowid
        used.add(pid)
        mapping[gid,p["id"]]=pid
    if "pyke_choices" in tables:
        for row in source.execute("SELECT * FROM pyke_choices"):
            owner,gid,old=row["owner"],row["game_id"],row["player"]
            key=(owner,gid,mapping[gid,old])
            note=(dict(row).get("note") or "").strip()
            db.execute("INSERT OR IGNORE INTO pyke_choices(owner,game_id,player) VALUES(?,?,?)",key)
            if note:
                old_note=db.execute("SELECT note FROM pyke_choices WHERE owner=? AND game_id=? AND player=?",key).fetchone()[0]
                if note!=old_note and note not in old_note.split(" · "):
                    merged=" · ".join(filter(None,(old_note,note)))
                    db.execute("UPDATE pyke_choices SET note=? WHERE owner=? AND game_id=? AND player=?",(merged,*key))


def merge(path, files):
    from lcu_tracker import init_db
    from pyke import ensure_choices
    with closing(init_db(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        ensure_choices(db)
        db.execute("CREATE TABLE IF NOT EXISTS local_players(summoner_id TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS storage_upgrades(name TEXT PRIMARY KEY)")
        if db.execute("SELECT 1 FROM storage_upgrades WHERE name='shared-v1'").fetchone():
            return
        for file in dict.fromkeys(Path(f).resolve() for f in files):
            if file==path.resolve() or not file.is_file():
                continue
            with closing(sqlite3.connect(file.as_uri()+"?mode=ro",uri=True)) as source:
                import_one(db,source)
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("名单或战绩关联错误，合并已回滚")
        db.execute("INSERT INTO storage_upgrades VALUES('shared-v1')")


def prepare(path, files=None):
    merge(path,legacy_paths() if files is None else files)
    return path
