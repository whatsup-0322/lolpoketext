"""Local Python window launcher sharing the packaged app's database."""
from pathlib import Path
from loltext_gui import WindowApp
from tray_status import Instance

if __name__ == "__main__":
    path = Path(__file__).resolve().parent / "dist" / "match_data.db"
    with Instance(path) as instance:
        if instance.primary:
            app = WindowApp(path)
            app.instance = instance
            app.run()
