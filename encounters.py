"""Local-only encounter index. No remote assets or player data in scripts."""
from datetime import datetime
from hero_icons import css, hero
from html import escape
from itertools import groupby


def render_index(db):
    local = set()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='local_players'").fetchone():
        local = {r[0] for r in db.execute("SELECT summoner_id FROM local_players") if r[0]}
    column = "m.started_ms" if any(r[1]=="started_ms" for r in db.execute("PRAGMA table_info(matches)")) else "NULL"
    rows = db.execute(f"""SELECT p.*, {column} AS start_time, m.game_duration, m.queue_id
        FROM ranked_participants p JOIN matches m USING(game_id)
        ORDER BY start_time DESC, p.game_id DESC, p.id""")
    people = {}
    count = timed = 0
    for gid, group in groupby(rows, lambda row: row["game_id"]):
        match = list(group)
        count += 1
        ms = match[0]["start_time"]
        timed += bool(ms)
        stamp = datetime.fromtimestamp(ms/1000).strftime("%Y-%m-%d %H:%M:%S") if ms else "时间未知"
        owners = [r for r in match if r["summoner_id"] in local]
        me = owners[0] if len(owners)==1 else None
        for row in match:
            sid = row["summoner_id"]
            if sid in local:
                continue
            key = sid if sid and sid.strip() not in ("", "0") else ("row", row["id"])
            games = people.setdefault(key, {})
            result, side = "我方结果未知", "关系未知"
            if me is not None:
                side = "队友" if me["team"] == row["team"] else "对手"
                if (row["game_duration"] or 0) >= 300 and me["win"] in (0,1):
                    result = "我方胜" if me["win"] else "我方负"
            mode = {420:"单双排",440:"灵活排位"}.get(row["queue_id"],"排位")
            kda = "/".join(str(row[k]) if row[k] is not None else "—" for k in ("kills","deaths","assists"))
            games.setdefault(gid,(f"#{gid}",stamp,mode,row["summoner_name"],row["champion_name"],kda,side,result))
    cards = []
    for games in sorted(people.values(), key=len, reverse=True):
        first = next(iter(games.values()))
        wins = sum(r[-1]=="我方胜" for r in games.values())
        losses = sum(r[-1]=="我方负" for r in games.values())
        badge = "<b>重复相遇</b>" if len(games)>1 else ""
        body = "".join("<tr>"+"".join(f"<td>{hero(v) if i==4 else escape(str(v))}</td>" for i,v in enumerate(r))+"</tr>" for r in games.values())
        cards.append(f"""<details><summary><strong>{escape(str(first[3]))}</strong>{badge}
        <span>相遇 {len(games)} 次</span><span>我方 {wins} 胜 {losses} 负</span></summary>
        <div><table><thead><tr><th>对局编号</th><th>开局时间</th><th>排位</th><th>当局昵称</th>
        <th>英雄</th><th>K / D / A</th><th>关系</th><th>我方结果</th></tr></thead><tbody>{body}</tbody></table></div></details>""")
    return HEAD + css() + f"""<p>{count} 局排位　·　{len(people)} 条玩家记录　·　已确认 {timed} 局时间</p>
    <input type="search" placeholder="搜索昵称、英雄或对局编号" aria-label="搜索相遇记录">
    <label><input type="checkbox"> 只看重复相遇</label>
    <p>点击玩家展开逐局记录。时间按本机时区显示。身份不明或不足 5 分钟的对局不计胜负。</p>
    <output></output></header>""" + "".join(cards) + SCRIPT


HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>相遇记录 · loltext</title>
<style>
body{max-width:1080px;margin:auto;padding:0 4% 50px;background:#0e1c29;color:#e2edf4;font:15px/1.6 "Microsoft YaHei",sans-serif}
header{position:sticky;top:0;background:#0e1c29;padding:20px 0 10px}
h1{margin:0;color:#f0cf91}p,output{color:#a9c2d7;font-size:14px}
input[type=search]{width:60%;background:#192f42;border:1px solid #486478;border-radius:6px;color:white;padding:12px;margin-right:12px}
details{background:#192e40;margin:7px 0;border-radius:8px}
summary{cursor:pointer;padding:14px}summary:hover,details[open] summary{background:#25445c}
span{margin-left:24px;display:inline-block}strong{display:inline-block;min-width:220px}b{color:#77dfcb;font-size:13px}
div{overflow:auto}table{width:100%;white-space:nowrap;text-align:left;border-collapse:collapse}
td,th{padding:10px;border-top:1px solid #30495c}th{color:#edcc90}
</style><header><h1>相遇记录</h1>"""
SCRIPT = """<script>
const [search,repeat]=document.querySelectorAll('input');
const cards=Array.from(document.querySelectorAll('details'),d=>[d,d.textContent.toLowerCase(),!!d.querySelector('b')]);
function filter(){
 let n=0;
 for(const [card,text,again] of cards){
  card.hidden=(repeat.checked&&!again)||!text.includes(search.value.trim().toLowerCase());
  if(!card.hidden)n++;
 }
 document.querySelector('output').textContent=n?'显示 '+n+' 条':'没有符合条件的玩家';
}
search.oninput=repeat.onchange=filter;filter();
</script></html>"""
