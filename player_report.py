"""Offline player encounter report."""
import sqlite3
from hero_icons import hero, css
from contextlib import closing
from fractions import Fraction
from html import escape
from itertools import groupby
from pathlib import Path
from string import Template
from tempfile import NamedTemporaryFile


def _score(row):
    return Fraction((row["kills"] or 0) + (row["assists"] or 0), max(1, row["deaths"] or 0))


def report_data(conn):
    conn.row_factory = sqlite3.Row
    local = set()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='local_players'").fetchone():
        local = {r[0] for r in conn.execute("SELECT summoner_id FROM local_players") if r[0]}
    players = {}
    details = []
    games = 0
    rows = conn.execute("SELECT * FROM ranked_participants ORDER BY game_id DESC, id")
    for gid, group in groupby(rows, key=lambda r: r["game_id"]):
        games += 1
        match = list(group)
        lowest = min(map(_score, match))
        for row in match:
            sid = row["summoner_id"]
            name = row["summoner_name"]
            worst = _score(row) == lowest
            if worst:
                side = "蓝方" if row["team"] == "blue" else "红方"
                if row["subteam_id"]:
                    side = f'第 {row["subteam_id"]} 队'
                outcome = "胜" if row["win"] else "负"
                kda = "/".join(str(row[key] or 0) for key in ("kills", "deaths", "assists"))
                details.append((gid, name, f"{side} · {outcome}", row["champion_name"],
                                kda, f"{float(lowest):.2f}"))
            if sid in local:
                continue
            key = sid or ("unknown", row["id"])
            label, encounters, wins, lows = players.setdefault(key, (name, set(), set(), set()))
            encounters.add(gid)
            if row["win"]:
                wins.add(gid)
            if worst:
                lows.add(gid)

    summary = []
    for label, encounters, wins, lows in sorted(players.values(), key=lambda x: (-len(x[1]), x[0])):
        summary.append((label, len(encounters), len(wins), f"{len(wins)/len(encounters):.1%}", len(lows)))
    return games, bool(local), summary, details


def _table(rows, marked):
    for row in rows:
        cells = []
        for i, value in enumerate(row):
            text = hero(value) if len(row)==6 and i==3 else escape(str(value))
            if i in marked and value:
                text = f"<mark>{text}</mark>"
            cells.append(f"<td>{text}</td>")
        yield "<tr>" + "".join(cells) + "</tr>"


def _render(conn):
    games, local, summary, details = report_data(conn)
    note = "已排除已识别的本机账号。" if local else "未识别本机账号，相遇列表可能包含本人。"
    return _PAGE.substitute(portraits=css(),count=len(summary), total=games, note=note,
                            summary="".join(_table(summary, {4})), details="".join(_table(details, {1,5})))


def export_report(db_path: Path) -> Path:
    from encounters import render_index
    output = db_path.with_name("player_report.html")
    index = db_path.with_name("encounters.html")
    if db_path.resolve() in (index.resolve(), output.resolve()):
        raise ValueError("数据库路径与报告路径冲突")
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        html = _render(conn)
        page = render_index(conn)
    _write_page(index, page)
    return _write_page(output, html)


def _write_page(output, html):
    with NamedTemporaryFile(dir=output.parent, delete=False, mode="w", encoding="utf8") as f:
        temp = Path(f.name)
        try:
            f.write(html)
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return output


_PAGE = Template("""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
$portraits<title>排位玩家相遇记录 · LoLText</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:32px 5%;max-width:1150px;background:#101925;color:#edf4fb;font:15px/1.6 "Microsoft YaHei",sans-serif}
a{color:#60e2cd;margin-right:22px}header{border-top:3px solid #60e2cd;padding:22px 0}b{color:#60e2cd;letter-spacing:2px}
h1,h2{margin:8px 0}p{color:#aec1d4;margin:6px 0 16px}
input,section{background:#192637;border:1px solid #34475e;border-radius:12px;color:inherit}
input{width:100%;padding:14px;font:inherit}input:focus{outline:2px solid #60e2cd}
section{overflow:auto;max-height:65vh;margin-bottom:36px}
table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:11px 16px;border-bottom:1px solid #29394b}
td:first-child,th:first-child{text-align:left}
th{position:sticky;top:0;background:#25374d;color:#c5d9ef}tr:hover{background:#20354a}
mark{background:#503343;color:#ffbdad;padding:3px 9px;border-radius:7px}
</style>
<header><b>LOLTEXT　/　战绩档案</b><h1>排位玩家相遇记录</h1>
<p>共 $total 场对局 · $count 名玩家　$note</p>
<p><a href="encounters.html">相遇记录 · 逐局查看</a><a href="#encounters">相遇清单</a><a href="#lowest">逐场最低 KDA ↓</a></p>
<input type="search" placeholder="搜索玩家、对局编号或英雄" aria-label="搜索记录"></header>
<h2 id="encounters">相遇次数</h2><p>按玩家 ID 合并，显示编号最大一局的昵称。缺少 ID 时逐条列出。胜场和胜率按该玩家的战绩计算。</p>
<section><table><thead><tr><th>玩家</th><th>相遇</th><th>胜场</th><th>胜率</th><th>全场最低 KDA 次数</th></tr></thead>
<tbody>$summary</tbody></table></section>
<h2 id="lowest">逐场最低 KDA</h2><p>全场所有人（含本人）按（击杀 + 助攻）÷ max(1, 死亡) 比较，并列最低全部列出。该指标不代表综合表现。</p>
<section id="games"><table><thead><tr><th>对局编号</th><th>玩家</th><th>阵营 · 结果</th><th>英雄</th><th>击杀/死亡/助攻</th><th>KDA</th></tr></thead>
<tbody>$details</tbody></table></section>
<script>
const rows = Array.from(document.querySelectorAll('tbody tr'), row => [row,row.textContent.toLowerCase()]);
document.querySelector('input').addEventListener('input', event => {
 const term = event.target.value.trim().toLowerCase();
 for (const [row,text] of rows) row.hidden = !text.includes(term);
});
</script></html>""")
