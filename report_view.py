"""Searchable offline report viewer."""
import os
import tkinter as tk
from tkinter import ttk


def show_report(root, data, directory, *, hidden=False):
    from hero_icons import photo
    games, local, summary, details = data
    existing = getattr(root, "report_window", None)
    if existing and existing.winfo_exists():
        existing.destroy()
    win = root.report_window = tk.Toplevel(root)
    if hidden:
        win.withdraw()
    win.icons = {}
    from theme import apply_theme
    apply_theme(win)
    win.title("loltext · 玩家报告")
    win.configure(bg="#0c141b", padx=18, pady=16)
    win.geometry("810x555")
    win.minsize(650, 400)
    font = "Microsoft YaHei UI"
    style = ttk.Style(win)
    style.configure("Report.Treeview", font=(font, 10), rowheight=29,
                    background="#15232c", foreground="#e5eef4", fieldbackground="#15232c")
    style.map("Report.Treeview", background=[("selected","#23595a")])
    title = tk.Label(win, text=f"排位报告    /    {games} 局    ·    {len(summary)} 名相遇玩家",
                     font=(font, 14, "bold"), fg="#63e3c4", bg="#0c141b")
    title.pack(anchor="w")
    tools = tk.Frame(win,bg="#0c141b")
    tools.pack(fill="x", pady=12)
    term = tk.StringVar()
    tabs = ttk.Notebook(win)
    tabs.pack(fill="both", expand=True)
    tables = []
    for text, headers, widths in [
        ("相遇清单", ("玩家", "相遇次数", "胜场", "胜率", "最低 KDA 次数"),(245,100,90,100,145)),
        ("逐局最低 KDA", ("对局编号", "玩家", "阵营 · 结果", "击杀/死亡/助攻", "KDA"),(120,165,100,116,65))]:
        panel = tk.Frame(tabs)
        tabs.add(panel, text="  "+text+"  ")
        tree = ttk.Treeview(panel, columns=headers, show="headings", style="Report.Treeview")
        if tables:
            tree.configure(show="tree headings")
            tree.heading("#0",text="英雄")
            tree.column("#0",width=145)
        for header, width in zip(headers,widths):
            tree.heading(header,text=header)
            tree.column(header,width=width,anchor="center")
        tree.tag_configure("low",foreground="#ffb4a2",background="#482d3b")
        scroll = ttk.Scrollbar(panel,command=tree.yview)
        scroll.pack(side="right",fill="y")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill="both",expand=True)
        tables.append(tree)

    note = tk.Label(win, font=(font,9), bg="#0c141b",fg="#c6d6e3",anchor="w")
    note.pack(fill="x", pady=(12,0))

    def update(*_):
        idx = tabs.index("current")
        tree = tables[idx]
        tree.delete(*tree.get_children())
        key = term.get().strip().casefold()
        for row in (details if idx else summary):
            if key in " ".join(map(str,row)).casefold():
                if idx:
                    name=row[3]
                    if name not in win.icons:
                        win.icons[name]=photo(name,win,24)
                    tree.insert("", "end",text=name,image=win.icons[name],
                                values=(*row[:3],*row[4:]),tags=("low",))
                else:
                    tree.insert("", "end", values=row, tags=("low",) if row[-1] else ())
        legend = ("全场含本人，并列均标记。KDA = (击杀 + 助攻) / max(1, 死亡)，仅供参考。"
                  if idx else ("已排除本机账号。" if local else "未识别本机账号。") + "红色表示曾出现全场最低 KDA。")
        note.configure(text=f"显示 {len(tree.get_children())} 条    ·    {legend}")

    tk.Label(tools,text="搜索",font=(font,10),bg="#0c141b",fg="#e5eef4").pack(side="left")
    entry = ttk.Entry(tools,textvariable=term,font=(font,11))
    entry.pack(side="left",fill="x",expand=True,padx=10)
    ttk.Button(tools,text="清空",command=lambda:term.set("")).pack(side="left")
    ttk.Button(tools,text="打开报告所在目录",command=lambda:os.startfile(str(directory))).pack(side="left",padx=(8,0))
    tabs.bind("<<NotebookTabChanged>>",update)
    term.trace_add("write",update)
    update()
    if not hidden:
        entry.focus_set()
