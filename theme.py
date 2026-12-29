"""Shared desktop palette and controls."""
from tkinter import ttk, Button

INK = "#0c141b"
PANEL = "#15232c"
MINT = "#63e3c4"
TEXT = "#eef6f6"
MUTED = "#a5bbc2"
FONT = "Microsoft YaHei UI"


def apply_theme(window):
    style = ttk.Style(window)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure(".", background=INK, foreground=TEXT, font=(FONT, 10),
                    bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL,
                    fieldbackground=PANEL, insertcolor=TEXT)
    style.configure("TNotebook", borderwidth=0)
    for name in ("TButton", "TNotebook.Tab", "Treeview.Heading"):
        style.configure(name, padding=(12, 7), background="#203541",
                        foreground=TEXT, borderwidth=0, font=(FONT, 10, "bold"))
        style.map(name, background=[("selected", MINT), ("active", "#315465")],
                  foreground=[("disabled", MUTED), ("selected", INK), ("active", "white")])
    style.configure("TEntry", padding=6)
    style.configure("Treeview", borderwidth=0)
    style.map("Treeview", foreground=[("selected", "white")])


def action(parent, caption, command, primary=False):
    button = Button(parent, text=caption, command=command, relief="flat", bd=0,
                    cursor="hand2", font=(FONT, 10, "bold"), padx=14, pady=9,
                    bg=MINT if primary else PANEL, fg=INK if primary else TEXT,
                    activebackground="#9cf3df" if primary else "#294851",
                    activeforeground=INK if primary else TEXT, disabledforeground="#8497a3")
    button.bind("<Enter>", lambda e: button.configure(relief="ridge", bg=button["activebackground"]))
    button.bind("<Leave>", lambda e: button.configure(relief="flat", bg=MINT if primary else PANEL))
    return button
