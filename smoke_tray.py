"""Windows smoke test using the app's own real menu callbacks, without mouse input."""
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
import loltext_gui as gui

class Check(gui.WindowApp):
    def start_tray(self):
        super().start_tray()
        def exercise():
            print("Windows registered:", self.tray_available())
            if not self.tray_available():
                self.commands.put("quit")
                return
            self.ready = True
            items = [item for item in self._tray.menu.items if item is not self._tray.menu.SEPARATOR]
            items[0](self._tray)
            items[-1](self._tray)
        threading.Timer(2, exercise).start()

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, patch.object(gui,"discover_lcu",side_effect=RuntimeError):
        app = Check(Path(folder)/"test.db")
        app.run()
        assert app.ready and app._stop.is_set() and not app._tray.visible
        print("Windows tray ready, show and quit callbacks passed")
