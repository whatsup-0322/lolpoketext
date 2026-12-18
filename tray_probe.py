"""Interactive component harness for environments where the shell tray is not targetable."""
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import Image, ImageTk
from pystray._win32 import win32
from loltext_gui import WindowApp

class Probe(WindowApp):
    def start_tray(self):
        super().start_tray()
        panel = tk.Toplevel(self.root)
        panel.title("loltext · 托盘事件测试")
        panel.geometry("360x220+660+180")
        panel.configure(bg="#192e40")
        icon = ImageTk.PhotoImage(self._tray.icon.resize((48,48)))
        button = tk.Label(panel,image=icon,bg="#192e40")
        button.image=icon
        button.pack(side="bottom",pady=12)
        tk.Label(panel,text="测试入口 · 右键调用托盘处理器",bg="#192e40",fg="white").pack()
        for key, msg in (("<ButtonRelease-3>",win32.WM_RBUTTONUP),("<ButtonRelease-1>",win32.WM_LBUTTONUP)):
            button.bind(key,lambda event, m=msg:self._tray._on_notify(0,m))

if __name__ == "__main__":
    with TemporaryDirectory() as tmp, patch("loltext_gui.discover_lcu",side_effect=RuntimeError):
        Probe(Path(tmp)/"temp.db").run()
