"""No desktop input, network, real account data or visible windows."""
from contextlib import closing
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageFont
from hero_icons import INDEX, photo
from lcu_tracker import init_db, save_match, parse_match
from pyke_view import open_book
from pyke import records
from player_report import export_report


def widgets(parent, cls):
    for child in parent.winfo_children():
        if isinstance(child, cls):
            yield child
        yield from widgets(child, cls)


def run():
    root=tk.Tk()
    root.withdraw()
    errors=[]
    root.report_callback_exception=lambda typ,exc,tb: errors.append(str(exc))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"demo.db"
            image=Path(tmp)/"选人示例.png"
            im=Image.new("RGB",(650,240),"#0f2232")
            ImageDraw.Draw(im).text((50,36),"海风#1002",font=ImageFont.truetype("msyh.ttc",40),fill="white")
            im.save(image)
            with closing(init_db(path)) as db:
                db.executescript("CREATE TABLE local_players(summoner_id TEXT PRIMARY KEY); INSERT INTO local_players VALUES ('1');")
                for game in (42,43):
                    players=[dict(teamId=100 if i<6 else 200,championId=i,summonerId=i,
                                  gameName="海风" if i==2 else f"Demo{i}",tagLine=str(1000+i),
                                  stats=dict(kills=i,deaths=2,assists=1,win=i<6)) for i in range(1,11)]
                    save_match(db,parse_match(dict(gameId=game,gameMode="CLASSIC",queueId=420,gameDuration=1600,participants=players)))
            def choices():
                with closing(init_db(path)) as db:
                    rows=records(db)
                    assert len(rows)==20
                    return sorted(r["id"] for r in rows if r["picked"])
            def open_hidden():
                nonlocal_win=open_book(root,path,hidden=True,picker=lambda **_:str(image))
                root.update()
                assert not nonlocal_win.winfo_ismapped()
                return nonlocal_win
            win=open_hidden()
            def press(name):
                b=next(b for b in widgets(win,ttk.Button) if b["text"]==name)
                b.invoke()
                root.update()
                assert not errors,errors
            def select(i):
                tree.selection_set(str(i))
                root.update()
            tree,marks,all_rows,hits,public=widgets(win,ttk.Treeview)
            assert len(tree.get_children())==10
            select(11)
            press("记入派克名单")
            assert choices()==[]
            select(12)
            press("记入派克名单")
            assert choices()==[12]
            tree.selection_set("13","14")
            root.update()
            press("记入派克名单")
            assert choices()==[12,13,14]
            select(12)
            press("撤销选中")
            assert choices()==[13,14]
            select(13)
            win.note_entry.insert(0,"上次配合很好")
            press("保存备注")
            win=open_hidden()
            tree,marks,all_rows,hits,public=widgets(win,ttk.Treeview)
            tabs=next(widgets(win,ttk.Notebook))
            tabs.select(1)
            root.update()
            assert len(marks.get_children())==2 and marks.exists("g13") and marks.exists("g14"),errors
            assert win.pyke_face and win.mark_totals.get() == "名单 2 人   ·   重复点名 0 人   ·   有备注 1 人"
            win.mark_filters["有备注"].invoke()
            root.update()
            assert len(marks.get_children()) == 1 and marks.exists("g13")
            win.mark_filters["重复点名"].invoke()
            root.update()
            assert not marks.get_children()
            assert win.profile.heading.get() == "暂无匹配玩家"
            win.mark_filters["全部"].invoke()
            root.update()
            assert len(marks.get_children()) == 2
            search_box=next(widgets(tabs.nametowidget(tabs.tabs()[1]),ttk.Entry))
            search_box.insert(0,"配合")
            root.update()
            assert len(marks.get_children())==1 and marks.exists("g13")
            export_report(path)
            for file in ("encounters.html","player_report.html"):
                assert "上次配合很好" not in path.with_name(file).read_text(encoding="utf8")
            marks.selection_set("g13")
            root.update()
            assert "上次配合很好" in win.note_preview.get()
            assert win.profile.heading.get().startswith("Demo3")
            assert "上次配合很好" in win.profile.note.get()
            assert win.profile.game.get().startswith("#")
            win.profile.open.invoke()
            root.update()
            assert tabs.index("current")==0 and tree.exists("13"),errors
            tabs.select(1)
            root.update()
            assert win.profile.heading.get().startswith("Demo3")
            assert not errors,errors
            root.live_state=("选人阶段","1",[("Demo3#1003","3","队友"),("新玩家#123","88","队友")])
            tabs.select(4)
            root.update()

            group=public.get_children()
            assert len(group)==2 and len(public.get_children(group[0]))==2,errors
            assert "点名 1 次" in str(public.item(group[0],"values"))
            assert "上次配合很好" in win.note_preview.get()
            public.selection_set(group[0])
            root.update()
            assert "上次配合很好" in win.note_preview.get()
            assert all(public.item(k,"image") for k in public.get_children(group[0]))
            tabs.select(3)
            root.update()
            box=next(widgets(tabs.nametowidget(tabs.tabs()[3]),tk.Text))
            assert "Demo3#1003" in box.get("1.0","end")
            assert set(hits.get_children())=={"g3","g13"}
            tabs.select(4)
            root.update()
            root.live_state=("等待进入选人",None,[])
            win.update_live()
            assert not public.get_children()
            tabs.select(0)
            root.update()
            press("清空本局")
            assert not choices()
            assert all(tree.item(i,"image") and tree.item(i,"text") for i in tree.get_children())
            for name in INDEX:
                icon=photo(name,win)
                assert icon.width()==30 and icon.height()==30
            tabs.select(3)
            root.update()
            press("选择选人截图")
            until=time.monotonic()+15
            while not hits.get_children() and time.monotonic()<until:
                time.sleep(.05)
                root.update()
            assert set(hits.get_children())=={"g2","g12"}, (errors,next(widgets(tabs.nametowidget(tabs.tabs()[3]),tk.Text)).get("1.0","end"),[w["text"] for w in widgets(win,tk.Label)])
            assert all(hits.item(i,"image") and hits.item(i,"text")=="奥拉夫" for i in hits.get_children())
            assert not errors,errors
            captures=[]
            def capture():
                captures.append(True)
                return Image.open(image)
            win=open_book(root,path,scan=True,hidden=True,capture=capture,
                          picker=lambda **_: (_ for _ in ()).throw(AssertionError("file picker opened")))
            tree,marks,all_rows,hits,public=widgets(win,ttk.Treeview)
            until=time.monotonic()+15
            while not hits.get_children() and time.monotonic()<until:
                root.update()
                time.sleep(.05)
            assert captures==[True] and set(hits.get_children())=={"g2","g12"},errors
            root.live_state=("游戏中","1",[("Demo3#1003","3","队友")])
            def unavailable():
                raise RuntimeError("窗口隐藏")
            win=open_book(root,path,scan=True,hidden=True,capture=unavailable)
            hits=list(widgets(win,ttk.Treeview))[3]
            for _ in range(15):
                root.update()
                time.sleep(.05)
            assert set(hits.get_children())=={"g3","g13"},errors
            assert not errors,errors
            export_report(path)
            from player_report import report_data
            from report_view import show_report
            with closing(init_db(path)) as db:
                show_report(root,report_data(db),path.parent,hidden=True)
            report=root.report_window
            next(widgets(report,ttk.Notebook)).select(1)
            root.update()
            detail=list(widgets(report,ttk.Treeview))[1]
            assert detail.get_children() and not report.winfo_ismapped() and not errors,errors
            assert all(detail.item(i,"image") and detail.item(i,"text") for i in detail.get_children())
            for file in ("encounters.html","player_report.html"):
                html=path.with_name(file).read_text(encoding="utf8")
                assert "data:image/png;base64" in html and 'class="face ' in html
            return f"PASS | mark, change, reopen, undo | {len(INDEX)} portraits | live roster + nominations | OCR 2 matches | HTML x2"
    finally:
        root.destroy()


if __name__=="__main__":
    print(run())

