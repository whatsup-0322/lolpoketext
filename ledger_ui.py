"""Hand-drawn harbour masthead and selection inspector for the local ledger."""
import tkinter as tk
from tkinter import ttk
from hero_icons import photo
from theme import INK, MINT, MUTED, TEXT, FONT

GOLD = "#ffd494"
DEEP = "#10232d"


class Harbour(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, height=106, background=DEEP, highlightthickness=0)
        self.stats = (0, 0, 0)
        self.face = photo("派克", self, size=52)
        self.bind("<Configure>", lambda event: self.paint(event.width))

    def update_stats(self, count, repeats, notes):
        self.stats = count, repeats, notes
        self.paint(self.winfo_width())

    def paint(self, w):
        if w < 100:
            return
        self.delete("all")
        x = (w - 60) // 2
        for radius, colour in [(132,"#112c37"),(103,"#123640"),(78,"#15424a"),(57,"#20555a")]:
            self.create_oval(x-radius,49-radius,x+radius,49+radius,fill=colour,outline="")
        self.create_oval(x-34,16,x+34,84,fill="#88d8c3",outline="")
        for dx, y, length in [(-75,36,64),(15,29,68),(-96,49,94),(8,55,79)]:
            self.create_polygon(x+dx,y,x+dx+length,y-2,x+dx+length*.55,y+2,fill="#508e8a")
        for side in (-1,1):
            def ridge(points, colour):
                self.create_polygon(*[v for dx,y in points for v in (x+side*dx,y)],fill=colour)
            ridge([(0,82),(41,57),(48,64),(95,37),(156,76),(208,85)],"#1b4149")
            ridge([(18,84),(83,62),(110,68),(130,56),(190,85)],"#0d202b")
        self.create_rectangle(0,81,w,106,fill="#0b1d29",outline="")
        for i, width in enumerate([42,28,46,34,21,13]):
            self.create_line(x-width+i*2,83+i*4,x+width,83+i*4,fill="#397172")
        # Two sails, mast, hull and pennant.
        dark = "#071820"
        self.create_polygon(x-45,74,x+30,74,x+16,83,x-30,83,fill=dark)
        self.create_line(x-6,19,x-6,76,fill=dark,width=2)
        self.create_polygon(x-9,30,x-12,69,x-41,70,fill=dark)
        self.create_polygon(x-3,32,x+26,69,x-3,65,fill=dark)
        self.create_polygon(x-6,19,x-27,23,x-6,26,fill=GOLD)
        self.create_rectangle(0,0,4,106,fill=MINT,outline="")
        self.create_rectangle(21,25,77,81,outline="#589e96",width=2)
        self.create_image(49,53,image=self.face)
        self.create_text(94,37,text="派克名单",fill=TEXT,font=(FONT,18,"bold"),anchor="w")
        self.create_text(95,71,text="排位手记   /   本地档案",fill=MUTED,font=(FONT,9),anchor="w")
        step = min(105, w//10)
        for i,(name,value,colour) in enumerate(zip(("名单人数","重复点名","有备注"),self.stats,(TEXT,GOLD,MINT))):
            mid = w - 14 - (2.5-i)*step
            self.create_rectangle(mid-step/2,17,mid+step/2,89,fill=DEEP,outline="")
            if i:
                self.create_line(mid-step/2,31,mid-step/2,76,fill="#27424a")
            self.create_text(mid,39,text=str(value),font=("Segoe UI",19,"bold"),fill=colour)
            self.create_text(mid,72,text=name,font=(FONT,9),fill=MUTED)


class Profile(tk.Frame):
    def __init__(self, parent, jump):
        super().__init__(parent, bg=DEEP, width=268, padx=16, pady=12)
        self.pack_propagate(False)
        self.heading, self.hero, self.score, self.game, self.note = [tk.StringVar(self) for _ in range(5)]
        def label(value, size=9, colour=MUTED, bold=False, gap=2):
            source = {"text":value} if isinstance(value,str) else {"textvariable":value}
            widget = tk.Label(self, **source, font=(FONT,size,"bold" if bold else "normal"), bg=DEEP,
                     fg=colour, anchor="w", justify="left", wraplength=228)
            widget.pack(fill="x",pady=gap)
            return widget
        self.open = ttk.Button(self,text="回看这局   →",command=jump,style="Accent.TButton")
        self.open.pack(side="bottom",fill="x",pady=(8,0))
        self.caption = label("玩家档案",9,MINT,True)
        self.name_label = label(self.heading,13,TEXT,True)
        self.strip = tk.Canvas(self,height=6,bg="#253840",highlightthickness=0)
        self.strip.pack(fill="x",pady=(7,4))
        label(self.score)
        self.rule = tk.Frame(self,height=1,bg="#28404b")
        self.rule.pack(fill="x",pady=10)
        self.face = tk.Label(self,bg=DEEP,fg=TEXT,anchor="w",compound="left",
                             textvariable=self.hero,font=(FONT,10,"bold"))
        self.face.pack(fill="x")
        label(self.game,9,MUTED,gap=5)
        self.note_title = label("私人备注",9,GOLD,True)
        self.memo = tk.Text(self,bg=DEEP,fg=TEXT,wrap="char",relief="flat",font=(FONT,10),
                            spacing2=3,highlightthickness=0,height=3,width=1)
        self.memo.pack(fill="both",expand=True)
        self.clear()
        self.compact = None
        self.bind("<Configure>", self.fit)

    def fit(self, event):
        compact = event.height < 355
        if compact == self.compact:
            return
        self.compact = compact
        self.configure(pady=3 if compact else 12)
        self.rule.pack_configure(pady=1 if compact else 10)
        self.name_label.configure(font=(FONT,10 if compact else 13,"bold"))
        if compact:
            self.caption.pack_forget()
            self.note_title.pack_forget()
        else:
            self.caption.pack(before=self.name_label,fill="x",pady=2)
            self.note_title.pack(before=self.memo,fill="x",pady=2)

    def clear(self):
        self.heading.set("暂无匹配玩家")
        self.score.set("试试切换筛选或清空搜索")
        self.hero.set("")
        self.game.set("")
        self.face.configure(image="")
        self.strip.delete("all")
        self.set_note("")
        self.open.configure(state="disabled")

    def set_note(self, value):
        self.note.set(value)
        self.memo.configure(state="normal")
        self.memo.delete("1.0","end")
        self.memo.insert("1.0",value)
        self.memo.configure(state="disabled")

    def show(self, group, row, image):
        self.heading.set(row["summoner_name"])
        wins = sum(r["outcome"]=="我方胜" for r in group)
        losses = sum(r["outcome"]=="我方负" for r in group)
        self.score.set(f'点名 {len(group)} 次    ·    我方 {wins} 胜 {losses} 负')
        self.strip.delete("all")
        for i,r in enumerate(group[:24]):
            step = 236/min(24,len(group))
            colour = {"我方胜":MINT,"我方负":"#f08c85"}.get(r["outcome"],"#516875")
            self.strip.create_rectangle(i*step,0,(i+1)*step-1,6,fill=colour,outline="")
        self.face.configure(image=image)
        self.hero.set(f'  {row["champion_name"]}   {row["kda"]}')
        self.game.set(f'#{row["game_id"]}   ·   {row["side"]}\n{row["stamp"]}   {row["outcome"]}')
        self.set_note(row["note"] or "这局没有备注")
        self.open.configure(state="normal")
