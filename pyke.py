"""Private ranked nominations and local screenshot lookup."""
from datetime import datetime
from pathlib import Path
import re
import asyncio
import unicodedata


CHOICES = """CREATE TABLE IF NOT EXISTS pyke_choices(
    owner TEXT NOT NULL, game_id INTEGER NOT NULL REFERENCES matches(game_id),
    player INTEGER NOT NULL REFERENCES participants(id), PRIMARY KEY(owner,game_id,player))"""


def ensure_choices(db):
    db.execute(CHOICES)
    if not any(r[1]=="player" and r[5] for r in db.execute("PRAGMA table_info(pyke_choices)")):
        db.execute("SAVEPOINT multi_pick")
        try:
            db.execute("ALTER TABLE pyke_choices RENAME TO pyke_choices_v120")
            db.execute(CHOICES)
            db.execute("INSERT INTO pyke_choices SELECT owner,game_id,player FROM pyke_choices_v120")
            db.execute("DROP TABLE pyke_choices_v120")
        except Exception:
            db.execute("ROLLBACK TO multi_pick")
            raise
        finally:
            db.execute("RELEASE multi_pick")
    if not any(r[1]=="note" for r in db.execute("PRAGMA table_info(pyke_choices)")):
        db.execute("ALTER TABLE pyke_choices ADD COLUMN note TEXT NOT NULL DEFAULT ''")


def records(db):
    ensure_choices(db)
    owners = set()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='local_players'").fetchone():
        owners = {str(x[0]) for x in db.execute("SELECT summoner_id FROM local_players") if x[0] and x[0]!='0'}
    marks = {
        (a,b,c):n for a,b,c,n in db.execute("SELECT owner,game_id,player,note FROM pyke_choices")}
    cur = db.execute("""SELECT p.*, m.started_ms,m.game_duration,m.queue_id FROM ranked_participants p
      JOIN matches m USING(game_id) ORDER BY m.started_ms DESC,p.game_id DESC,p.team,p.id""")
    keys = [d[0] for d in cur.description]
    rows = [dict(zip(keys,r)) for r in cur]
    mine = {}
    for r in rows:
        if r["summoner_id"] in owners:
            mine.setdefault(r["game_id"],[]).append(r)
    for r in rows:
        gid,sid = r["game_id"],r["summoner_id"]
        candidates = mine.get(gid,[])
        me = candidates[0] if len(candidates)==1 else None
        owner = me["summoner_id"] if me else None
        r.update(note=marks.get((owner,gid,r["id"]),""), owner=owner, self_player=sid in owners, picked=(owner,gid,r["id"]) in marks,
                 identity=sid if sid and sid.strip() not in ("","0") else ("row",r["id"]),
                 stamp=datetime.fromtimestamp(r["started_ms"]/1000).strftime("%Y-%m-%d %H:%M") if r["started_ms"] else "时间未知",
                 kda="/".join(str(r[k]) if r[k] is not None else "—" for k in ("kills","deaths","assists")),
                 side="本人" if sid in owners else "未知" if not me else "队友" if r["team"]==me["team"] else "对手",
                 outcome="我方结果未知" if not me or (r["game_duration"] or 0)<300 else "我方胜" if me["win"] else "我方负")
    return rows


def choose(db,gid,player,*,remove=False):
    with db:
        db.execute("BEGIN IMMEDIATE")
        game = {r["id"]:r for r in records(db) if r["game_id"]==gid}
        if not game or not (owner:=next(iter(game.values()))["owner"]):
            raise ValueError("本局无法唯一识别本人，不能点名")
        if player is None:
            db.execute("DELETE FROM pyke_choices WHERE owner=? AND game_id=?",(owner,gid))
            return
        players = {player} if isinstance(player,int) else set(player)
        if any(pid not in game or game[pid]["self_player"] for pid in players):
            raise ValueError("请选择本局除自己之外的玩家")
        sql = ("DELETE FROM pyke_choices WHERE owner=? AND game_id=? AND player=?" if remove
               else "INSERT OR IGNORE INTO pyke_choices(owner,game_id,player) VALUES(?,?,?)")
        db.executemany(sql, ((owner,gid,pid) for pid in players))


def save_note(db, gid, player, text):
    note = text.strip()
    if len(note) > 120:
        raise ValueError("备注最多 120 个字")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = next((r for r in records(db) if r["id"] == player and r["game_id"] == gid), None)
        if not row or not row["picked"]:
            raise ValueError("请先在本局点名这位玩家")
        db.execute("UPDATE pyke_choices SET note=? WHERE owner=? AND game_id=? AND player=?",
                   (note,row["owner"],gid,player))


def norm(text):
    return "".join(unicodedata.normalize("NFKC",text).casefold().split())


def lookup(rows,text):
    names = {norm(line) for line in text.splitlines() if norm(line)}
    names.update(norm(token) for token in re.findall(r"[\w]+[#＃][\w]+",text))
    hit = set()
    for row in rows:
        s = norm(row["summoner_name"])
        if not row["self_player"] and s not in ("unknown","") and (s in names or s.partition("#")[0] in names):
            hit.add(row["identity"])
    return [r for r in rows if r["identity"] in hit and not r["self_player"]]


def recognize(path):
    from PIL import Image, ImageOps
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.storage.streams import DataWriter
    import winrt.windows.foundation.collections
    import winrt.windows.globalization
    engine = OcrEngine.try_create_from_user_profile_languages()
    if not engine:
        raise RuntimeError("请安装 Windows OCR 语言组件")
    with (path if isinstance(path, Image.Image) else Image.open(path)) as im:
        if im.width*im.height>32000000:
            raise ValueError("图片过大，请裁剪至玩家列表")
        im = ImageOps.exif_transpose(im).convert("L")
        scale = min(2, OcrEngine.max_image_dimension/max(im.size))
        im = im.resize(tuple(max(1,int(n*scale)) for n in im.size))
        if im.resize((1,1)).getpixel((0,0))<125:
            im = ImageOps.invert(im)
        writer = DataWriter()
        writer.write_bytes(im.tobytes())
        with SoftwareBitmap(BitmapPixelFormat.GRAY8,im.width,im.height) as bitmap:
            bitmap.copy_from_buffer(writer.detach_buffer())
            async def run():
                result = await engine.recognize_async(bitmap)
                return "\n".join(line.text for line in result.lines)
            return asyncio.run(run())


def capture_client():
    """Capture a visible LeagueClientUx HWND only. Never fall back to the desktop."""
    import ctypes as ct
    from ctypes import wintypes as w
    import psutil
    from PIL import ImageGrab
    api=ct.windll.user32
    candidates=[]
    def valid(hwnd):
        pid=w.DWORD()
        api.GetWindowThreadProcessId(w.HWND(hwnd),ct.byref(pid))
        try:
            return (api.IsWindowVisible(w.HWND(hwnd)) and not api.IsIconic(w.HWND(hwnd))
                    and psutil.Process(pid.value).name().casefold()=="leagueclientux.exe")
        except psutil.Error:
            return False

    @ct.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    def collect(hwnd,_):
        rect=w.RECT()
        if (api.GetClientRect(w.HWND(hwnd),ct.byref(rect)) and rect.right>=640
                and rect.bottom>=360 and valid(hwnd)):
            candidates.append((rect.right*rect.bottom,hwnd))
        return True
    api.EnumWindows(collect,0)
    if not candidates:
        raise RuntimeError("请先打开英雄联盟客户端并取消最小化，再点击截图")
    hwnd=max(candidates)[1]
    if not hwnd or not valid(hwnd):
        raise RuntimeError("客户端窗口已变化，请重试")
    image=ImageGrab.grab(window=hwnd)
    if not valid(hwnd) or all(hi-lo<8 for lo,hi in image.getextrema()):
        image.close()
        raise RuntimeError("未获取有效客户端画面，请使用公开 ID 或手动选图")
    return image
