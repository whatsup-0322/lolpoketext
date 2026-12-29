"""Offline Riot Data Dragon portraits, 16.24.1 zh_CN."""
import base64
from functools import lru_cache
from html import escape
import json
from pathlib import Path

ROOT = Path(__file__).with_name("portraits")
INDEX = json.loads((ROOT/"index.json").read_text(encoding="utf8"))


@lru_cache(maxsize=6)
def sheet(file):
    from PIL import Image
    return Image.open(ROOT/file).convert("RGBA")


def photo(name,master,size=30):
    from PIL import ImageTk
    if name not in INDEX:
        return ""
    file,x,y = INDEX[name]
    return ImageTk.PhotoImage(sheet(file).crop((x,y,x+48,y+48)).resize((size,size)), master=master)


def css():
    rules = [".face{display:inline-block;width:24px;height:24px;border-radius:5px;vertical-align:middle;margin-right:7px;background-repeat:no-repeat}"]
    for file in sorted({info[0] for info in INDEX.values()}):
        data = base64.b64encode((ROOT/file).read_bytes()).decode()
        rules.append(f".{file[:-4]}{{background-image:url(data:image/png;base64,{data});background-size:{sheet(file).width//2}px auto}}")
    return "<style>"+"".join(rules)+"</style>"


def hero(name):
    if name not in INDEX:
        return escape(str(name))
    file,x,y=INDEX[name]
    return f'<i class="face {file[:-4]}" style="background-position:-{x//2}px -{y//2}px"></i>'+escape(name)
