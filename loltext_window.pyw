"""Local Python window launcher sharing the packaged app's database."""
from storage import default_db, prepare
from loltext_gui import WindowApp
from tray_status import Instance

if __name__ == "__main__":
    path = prepare(default_db())
    with Instance(path) as instance:
        if instance.primary:
            app = WindowApp(path)
            app.instance = instance
            app.run()
