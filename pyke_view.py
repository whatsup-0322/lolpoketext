import threading
import tkinter as tk
from tkinter import ttk, filedialog
from contextlib import closing
from queue import Queue, Empty
from lcu_tracker import init_db
from pyke import records, choose, lookup, recognize, save_note, capture_client
from hero_icons import photo
from public_team import match_history


def open_book(root, path, scan=False, *, live=False, marks=False, hidden=False, capture=capture_client, picker=filedialog.askopenfilename):
    previous = getattr(root,"book",None)
    if previous and previous.winfo_exists():
        previous.destroy()
    win = root.book = tk.Toplevel(root)
    if hidden:
        win.withdraw()
    from theme import apply_theme, FONT, INK, PANEL, MINT, TEXT, MUTED
    apply_theme(win)
    win.title("loltext · 派克名单")
    from ledger_ui import Harbour, Profile
    win.geometry(f"{min(1170,win.winfo_screenwidth()-50)}x{min(795,win.winfo_screenheight()-90)}")
    win.minsize(780,560)
    win.configure(bg=INK,padx=16,pady=12)
    header = Harbour(win)
    header.pack(fill="x", pady=(0,8))
    win.pyke_face = header.face
    totals = win.mark_totals = tk.StringVar(master=win)
    status = tk.StringVar()
    tk.Label(win,textvariable=status,bg="#0c141b",fg="#d8e6ef",anchor="w").pack(side="bottom",fill="x",pady=(10,0))
    preview = win.note_preview = tk.StringVar(master=win)
    note_label = tk.Label(win,textvariable=preview,bg="#0c141b",fg="#63e3c4",anchor="w",
             justify="left",wraplength=730)
    note_label.pack(side="bottom",fill="x")
    tabs = ttk.Notebook(win)
    tabs.pack(fill="both",expand=True)
    pages=[]
    for label in ("本局与历史","派克名单","相遇记录","选人截图","本局玩家"):
        frame=ttk.Frame(tabs,padding=10)
        tabs.add(frame,text="  "+label+"  ")
        pages.append(frame)
    style=ttk.Style(win)
    style.configure("Ledger.TNotebook",tabmargins=0,borderwidth=0)
    style.configure("Ledger.TNotebook.Tab",padding=(15,9),background=INK,foreground=MUTED,
                    bordercolor=INK,lightcolor=INK,darkcolor=INK)
    style.configure("Book.Vertical.TScrollbar",background="#365463",troughcolor=INK,arrowcolor=MUTED,
                    bordercolor=INK,lightcolor=INK,darkcolor=INK,arrowsize=12)
    style.map("Book.Vertical.TScrollbar",background=[("active","#497685"),("!active","#365463")])
    style.map("Ledger.TNotebook.Tab",padding=[("selected",(15,9)),("!selected",(15,9))],
              lightcolor=[("selected",MINT),("!selected",INK)],
              bordercolor=[("selected","#163b39"),("!selected",INK)],
              expand=[("selected",(0,0,0,0)),("!selected",(0,0,0,0))],background=[("selected","#163b39"),("active",PANEL)],
              foreground=[("selected",MINT),("active",TEXT)])
    tabs.configure(style="Ledger.TNotebook")
    style.configure("Accent.TButton", background=MINT, foreground=INK)
    style.map("Accent.TButton", background=[("disabled",PANEL),("active","#9cf3df"),("!disabled",MINT)],
              foreground=[("disabled",MUTED),("!disabled",INK)])
    style.configure("Book.Treeview.Heading", background="#1d3340", foreground="#c3d7df", padding=(4,8))
    style.configure("Book.Treeview",rowheight=40,font=("Microsoft YaHei UI",10),
                    background="#15232c",fieldbackground="#15232c",foreground="#eef5fb")
    style.map("Book.Treeview",background=[("selected","#23595a")])
    def bar(page):
        f=ttk.Frame(page)
        f.pack(fill="x",pady=(0,8))
        return f
    def button(f,text,fn):
        b=ttk.Button(f,text=text,command=fn,
                     style="Accent.TButton" if text in ("记入派克名单","一键截图查人") else "TButton")
        b.pack(side="left",padx=3)
        return b
    def table(page,cols):
        f=ttk.Frame(page)
        f.pack(fill="both",expand=True)
        tree=ttk.Treeview(f,columns=[n for n,w in cols[1:]],style="Book.Treeview",selectmode="browse")
        for i,(name,width) in enumerate(cols):
            key=name if i else "#0"
            tree.heading(key,text=name)
            tree.column(key,width=width,minwidth=55,anchor="w" if not i else "center")
        tree.tag_configure("picked",foreground="#ffcf72",background="#302a21")
        tree.tag_configure("player",background="#1a303b",foreground=TEXT,font=(FONT,10,"bold"))
        tree.tag_configure("repeat",background="#302a21",foreground="#ffcf72",font=(FONT,10,"bold"))
        scroll=ttk.Scrollbar(f,command=tree.yview,style="Book.Vertical.TScrollbar")
        scroll.pack(side="right",fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both",expand=True)
        return tree

    top=bar(pages[0])
    games=ttk.Combobox(top,state="readonly",width=40)
    games.pack(side="left",padx=3)
    button(top,"刷新",lambda:refresh())
    mark=button(top,"记入派克名单",lambda:change("add"))
    undo=button(top,"撤销选中",lambda:change("remove"))
    clear=button(top,"清空本局",lambda:change("clear"))
    button(top,"跳过",lambda:load_game())
    editor=bar(pages[0])
    ttk.Label(editor,text="私人备注").pack(side="left")
    draft=tk.StringVar(master=win)
    entry=win.note_entry=ttk.Entry(editor,textvariable=draft)
    entry.pack(side="left",fill="x",expand=True,padx=8)
    save=button(editor,"保存备注",lambda:commit_note())
    ttk.Label(editor,text="选中一位已点名玩家 · 最多 120 字").pack(side="left",padx=5)
    roster=table(pages[0],[("英雄",150),("玩家",225),("阵营",85),("关系",85),("K/D/A",100),("结果",90),("点名",90)])
    roster.configure(selectmode="extended")
    mode = tk.StringVar(master=win, value="全部")
    filters = win.mark_filters = {}
    def filter_marks(value):
        mode.set(value)
        for name, widget in filters.items():
            widget.configure(style="Accent.TButton" if value == name else "TButton")
        grouped(0)

    filters_bar = bar(pages[1])
    for name in ("全部", "重复点名", "有备注"):
        filters[name] = button(filters_bar, name, lambda value=name: filter_marks(value))
    filters["全部"].configure(style="Accent.TButton")
    ttk.Label(filters_bar, text="金色为多局点名  ·  点击玩家查看备注", foreground=MUTED).pack(side="right")
    widgets=[]
    profiles = {}
    selected_row = None
    for page in pages[1:3]:
        tools=bar(page)
        query=tk.StringVar()
        ttk.Label(tools,text="搜索玩家、英雄或备注").pack(side="left")
        field = ttk.Entry(tools,textvariable=query,width=18)
        field.pack(side="left",padx=8,expand=True,fill="x")
        page.search_field = field
        field.bind("<Escape>", lambda event,q=query:q.set(""))
        button(tools,"清空",lambda q=query:q.set(""))
        if page == pages[1]:
            profile = win.profile = Profile(page, lambda:jump())
            profile.pack(side="right",fill="y",padx=(12,0))
        else:
            button(tools,"回到选中对局",lambda:jump())
        tree=table(page,[("玩家 / 当局英雄",240),("次数 / 对局编号",140),("时间",150),("关系",110),("我方结果",130),("K/D/A",100)])
        if page == pages[1]:
            tree.configure(displaycolumns=("次数 / 对局编号","时间","我方结果"))
            tree.column("#0",width=245,minwidth=145)
            tree.column("次数 / 对局编号",width=135,minwidth=90)
            tree.column("时间",width=145,minwidth=70)
            tree.column("我方结果",width=110,minwidth=80)
            def resize(event):
                cols = ["次数 / 对局编号","时间","我方结果"]
                tree_widget = event.widget
                shown = [cols[0]] if event.width < 510 else cols[:2] if event.width < 640 else cols
                if tuple(tree_widget["displaycolumns"]) != tuple(shown):
                    tree_widget.configure(displaycolumns=shown)
            tree.bind("<Configure>",resize)
        widgets.append((query,tree))
    def focus_search(event):
        page = pages[tabs.index("current")]
        if hasattr(page, "search_field"):
            page.search_field.focus_set()
            page.search_field.selection_range(0,"end")
            return "break"
    win.bind("<Control-f>", focus_search)
    scanbar=bar(pages[3])
    direct=button(scanbar,"一键截图查人",lambda:pick(True))
    upload=button(scanbar,"选择选人截图",lambda:pick())
    button(scanbar,"查相遇记录",lambda:search())
    ttk.Label(scanbar,text="仅本地识别 · 每行一个昵称或昵称#标签，可修改识别结果").pack(side="left",padx=8)
    names=tk.Text(pages[3],bg=PANEL,fg=TEXT,insertbackground=MINT,relief="flat",padx=12,pady=8,height=6,font=("Microsoft YaHei UI",11))
    names.pack(fill="x",pady=(0,8))
    hits=table(pages[3],[("英雄",145),("历史昵称",195),("编号",135),("时间",145),("关系",70),("我方结果",105),("K/D/A",95)])
    livebar=bar(pages[4])
    button(livebar,"截图或手动查询",lambda:tabs.select(3))
    ttk.Label(livebar,text="只显示公开 ID · 展开查看历史英雄与战绩，双击明细回看原局").pack(side="left",padx=8)
    public=table(pages[4],[("玩家 / 历史英雄",230),("本局 / 历史",105),("相遇 / 时间",160),("派克名单",120),("我方战绩",125),("K/D/A",105)])
    rows=[]
    ids=[]
    icons={}
    def icon(r):
        name=r["champion_name"]
        if name not in icons:
            icons[name]=photo(name,win)
        return icons[name]

    def load_game(*_):
        preview.set("")
        set_editor(None)
        roster.delete(*roster.get_children())
        selected=games.current()
        group=[r for r in rows if selected>=0 and r["game_id"]==ids[selected]]
        picked=sum(r["picked"] for r in group)
        for r in group:
            roster.insert("","end",iid=str(r["id"]),image=icon(r),text="  "+r["champion_name"],
                values=(r["summoner_name"],"蓝方" if r["team"]=="blue" else "红方",r["side"],r["kda"],
                        r["outcome"],"有备注" if r["note"] else "已点名" if r["picked"] else ""),tags=("picked",) if r["picked"] else ())
        mark.configure(state="disabled")
        undo.configure(state="disabled")
        clear.configure(state="normal" if picked else "disabled")
        status.set(f"本局已点名 {picked} 人 · 可逐个追加，或按 Ctrl / Shift 多选 · 金色为已点名" if group and group[0]["owner"] else
                   "暂无排位战绩" if not group else "无法唯一识别本人，本局仅供查看")

    def targets():
        selected=set(roster.selection())
        return [r for r in rows if str(r["id"]) in selected and r["owner"] and not r["self_player"]]

    def set_editor(row):
        draft.set(row["note"] if row else "")
        for widget in (entry,save):
            widget.configure(state="normal" if row else "disabled")

    def commit_note():
        selected=targets()
        if len(selected)!=1:
            return
        row=selected[0]
        try:
            with closing(init_db(path)) as db:
                save_note(db,row["game_id"],row["id"],draft.get())
        except ValueError as exc:
            status.set(str(exc))
            return
        saved=bool(draft.get().strip())
        refresh(row["game_id"])
        roster.selection_set(str(row["id"]))
        status.set("已保存本局备注" if saved else "已清除本局备注")

    def select(*_):
        selected=targets()
        set_editor(selected[0] if len(roster.selection())==len(selected)==1 and selected[0]["picked"] else None)
        mark.configure(state="normal" if any(not r["picked"] for r in selected) else "disabled")
        undo.configure(state="normal" if any(r["picked"] for r in selected) else "disabled")

    def change(action):
        gid=ids[games.current()]
        players=None if action=="clear" else [r["id"] for r in targets()]
        with closing(init_db(path)) as db:
            try:
                choose(db,gid,players,remove=action=="remove")
            except ValueError as e:
                status.set(str(e))
                return
        refresh(gid)

    def grouped(idx):
        preview.set("")
        nonlocal selected_row
        if idx == 0:
            profiles.clear()
            selected_row = None
            profile.clear()
        q,tree=widgets[idx]
        tree.delete(*tree.get_children())
        groups={}
        for r in rows:
            if r["self_player"] or (idx==0 and not r["picked"]):
                continue
            groups.setdefault(r["identity"],{}).setdefault(r["game_id"],r)
        key=q.get().strip().casefold()
        for group in sorted(groups.values(),key=len,reverse=True):
            items=list(group.values())
            has_note = any(r["note"] for r in items)
            if idx == 0 and ((mode.get()=="重复点名" and len(items)<2) or
                             (mode.get()=="有备注" and not has_note)):
                continue
            if key and not any(key in (r["summoner_name"]+" "+r["champion_name"]+" "+r["note"]).casefold() for r in items):
                continue
            n=len(items)
            wins=sum(r["outcome"]=="我方胜" for r in items)
            losses=sum(r["outcome"]=="我方负" for r in items)
            parent=tree.insert("","end",text="  "+items[0]["summoner_name"] + ("  ·  有备注" if has_note else ""),tags=("repeat" if not idx and n>=2 else "player",),
                values=(f"{n} 次","",
                ("重复相遇" if idx else "重复点名") if n>=2 else "",f"{wins} 胜 {losses} 负" if wins+losses else "我方结果未知"),open=bool(key))
            if not idx:
                profiles[parent] = items
                tree.item(parent,image=icon(items[0]))
                tree.set(parent,"时间",items[0]["stamp"])
            for r in items:
                tree.insert(parent,"end",iid="g"+str(r["id"]),image=icon(r),text="  "+r["champion_name"],
                    values=("#"+str(r["game_id"]),r["stamp"],r["side"],r["outcome"],r["kda"]))
        count = len(tree.get_children())
        if not idx and count:
            first = tree.get_children()[0]
            tree.selection_set(first)
            tree.focus(first)
            inspect_player(tree,first)
        status.set(f"显示 {count} / {len(groups)} 人   ·   Ctrl + F 搜索   ·   双击对局回看全员" if count else
                   "没有符合条件的玩家，请切换筛选或清空搜索。" if groups or key else
                   "还没有点名记录，请在「本局与历史」选择玩家并记入派克名单。" if not idx else "暂无相遇记录")

    def inspect_player(tree,item):
        nonlocal selected_row
        group = profiles.get(tree.parent(item) or item)
        if not group:
            return
        key = widgets[0][0].get().strip().casefold()
        if tree.parent(item):
            selected_row = next(r for r in group if "g"+str(r["id"]) == item)
        else:
            selected_row = next((r for r in group if key and key in
                (r["champion_name"]+" "+r["note"]).casefold()),group[0])
        profile.show(group,selected_row,icon(selected_row))

    def jump(*_):
        idx=tabs.index("current")
        tree=public if idx==4 else hits if idx==3 else widgets[idx-1][1]
        if idx==1 and tree.selection() and selected_row:
            inspect_player(tree,tree.selection()[0])
            games.current(ids.index(selected_row["game_id"]))
            tabs.select(0)
            load_game()
            return
        if tree.selection() and tree.selection()[0].startswith("g"):
            rid=int(tree.selection()[0][1:].split("_")[0])
            gid=next(r["game_id"] for r in rows if r["id"]==rid)
            games.current(ids.index(gid))
            tabs.select(0)
            load_game()

    auto_value=""
    def fill_ids():
        nonlocal auto_value
        if auto_value is None or names.get("1.0","end-1c")!=auto_value:
            return
        players=getattr(root,"live_state",("",None,[]))[2]
        auto_value="\n".join(p[0] for p in players)
        names.delete("1.0","end")
        names.insert("1.0",auto_value)

    def search():
        preview.set("")
        hits.delete(*hits.get_children())
        text=names.get("1.0","end-1c")
        if auto_value and text==auto_value:
            _,owner,players=root.live_state
            matches=list({r["id"]:r for p in players for r in match_history(rows,p,owner)}.values())
        else:
            matches=lookup(rows,text)
        for r in matches:
            hits.insert("","end",iid="g"+str(r["id"]),text=r["champion_name"],image=icon(r),
                values=(r["summoner_name"],"#"+str(r["game_id"]),r["stamp"],r["side"],r["outcome"],r["kda"]))
        status.set(f"找到 {len(matches)} 条历史记录 · 昵称可能重名，请核对标签。双击回看原局。" if matches else
                   "未匹配到历史记录 · 请核对识别文字，匿名或隐藏 ID 无法识别")

    def pick(instant=False):
        nonlocal auto_value
        file=None if instant else picker(parent=win,title="选择选人截图",filetypes=[("截图","*.png *.jpg *.jpeg *.bmp *.webp")])
        if not instant and not file:
            return
        auto_value=None
        direct.configure(state="disabled")
        upload.configure(state="disabled")
        status.set("正在本机识别截图…")
        names.delete("1.0","end")
        hits.delete(*hits.get_children())
        result=Queue()
        def worker():
            try:
                result.put(recognize(capture() if instant else file))
            except Exception as exc:
                result.put(exc)
        def done():
            nonlocal auto_value
            try:
                text=result.get_nowait()
            except Empty:
                win.after(100,done)
                return
            direct.configure(state="normal")
            upload.configure(state="normal")
            if instant and (isinstance(text,Exception) or not lookup(rows,text)) and getattr(root,"live_state",("",None,[]))[2]:
                auto_value=""
                fill_ids()
                search()
                status.set("已自动使用客户端公开 ID · "+status.get())
                return
            if isinstance(text,Exception):
                status.set(str(text) if isinstance(text,(ValueError,RuntimeError)) else "识别失败，请检查客户端画面、OCR 组件或手动输入 ID")
                return
            names.insert("1.0",text)
            search()
        threading.Thread(target=worker,daemon=True).start()
        done()

    def refresh(gid=None):
        with closing(init_db(path)) as db:
            rows[:]=records(db)
        marked, noted = {}, set()
        for row in rows:
            if row["picked"] and not row["self_player"]:
                marked.setdefault(row["identity"], set()).add(row["game_id"])
                if row["note"]:
                    noted.add(row["identity"])
        repeated = sum(len(games_seen)>1 for games_seen in marked.values())
        header.update_stats(len(marked), repeated, len(noted))
        totals.set(f"名单 {len(marked)} 人   ·   重复点名 {repeated} 人   ·   有备注 {len(noted)} 人")
        labels={r["game_id"]:f'{r["stamp"]}   #{r["game_id"]}   {r["outcome"]}' for r in rows}
        ids[:]=labels
        games.configure(values=list(labels.values()))
        if ids:
            games.current(ids.index(gid) if gid in ids else 0)
        load_game()

    def update_live():
        if tabs.index("current")==3 and auto_value is not None:
            fill_ids()
            search()
            return
        if tabs.index("current")!=4:
            return
        phase,owner,players=getattr(root,"live_state",("等待客户端",None,[]))
        preview.set("")
        public.delete(*public.get_children())
        if not players:
            status.set(phase+" · 暂无公开玩家，自动等待更新，也可手动查询")
            return
        with closing(init_db(path)) as db:
            rows[:]=records(db)
        first_note=None
        for i,target in enumerate(players):
            name,sid,side=target
            history=match_history(rows,target,owner)
            marked=sum(r["picked"] for r in history)
            wins=sum(r["outcome"]=="我方胜" for r in history)
            losses=sum(r["outcome"]=="我方负" for r in history)
            group=public.insert("","end",text=name,values=(side,
                f"相遇 {len(history)} 次" if history else "无明确匹配",
                f"点名 {marked} 次" if marked else "—",
                f"{wins} 胜 {losses} 负" if wins+losses else "—"),
                tags=("picked",) if marked else ())
            if first_note is None and any(r["note"] for r in history):
                first_note=group
            for r in history:
                public.insert(group,"end",iid=f'g{r["id"]}_{i}',image=icon(r),text="  "+r["champion_name"],
                              values=(r["side"],r["stamp"],"已点名" if r["picked"] else "—",r["outcome"],r["kda"]))
        if first_note is not None:
            public.selection_set(first_note)
            public.see(first_note)
        status.set(f"{phase} · {len(players)} 位公开玩家 · 金色为曾点名玩家 · 无账号编号时按完整昵称和标签唯一匹配")
    win.update_live=update_live

    def show_note(event):
        tree=event.widget
        if not tree.selection():
            return
        item=tree.selection()[0]
        if tree == widgets[0][1]:
            inspect_player(tree,item)
        children=tree.get_children(item) or (item,)
        selected_ids={int(k[1:].split("_")[0]) for k in children if k.startswith("g")}
        row=next((r for r in rows if r["id"] in selected_ids and r["note"]),None)
        preview.set(f'{row["summoner_name"]} · #{row["game_id"]} · {row["champion_name"]}  |  {row["note"]}' if row else "暂无备注")

    def switch(*_):
        preview.set("")
        i=tabs.index("current")
        if i==1:
            note_label.pack_forget()
        elif not note_label.winfo_manager():
            note_label.pack(side="bottom",fill="x",before=tabs)
        if i==0:
            load_game()
        elif i==4:
            update_live()
        elif i==3:
            if auto_value is not None:
                fill_ids()
                search()
        else:
            grouped(i-1)

    for tree in (public,hits,widgets[0][1],widgets[1][1]):
        tree.bind("<<TreeviewSelect>>",show_note)
    games.bind("<<ComboboxSelected>>",load_game)
    roster.bind("<<TreeviewSelect>>",select)
    for i,(query,tree) in enumerate(widgets):
        query.trace_add("write",lambda *_,i=i:grouped(i))
        tree.bind("<Double-1>",jump)
        def expand(event,t=tree):
            item=t.identify_row(event.y)
            if item and not t.parent(item) and "indicator" not in t.identify_element(event.x,event.y):
                t.item(item,open=not t.item(item,"open"))
        tree.bind("<ButtonRelease-1>",expand)
    public.bind("<Double-1>",jump)
    hits.bind("<Double-1>",jump)
    tabs.bind("<<NotebookTabChanged>>",switch)
    refresh()
    tabs.select(4 if live else 3 if scan else 1 if marks else 0)
    if scan:
        win.after_idle(lambda:pick(True))
    return win
