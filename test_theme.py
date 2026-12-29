import unittest
from loltext_gui import WindowApp

class DashboardTest(unittest.TestCase):
    def test_hidden_dashboard(self):
        app = WindowApp()
        app.run(hidden=True)
        root = app.root
        self.addCleanup(root.destroy)
        root.update_idletasks()
        def walk(parent):
            for child in parent.winfo_children():
                yield child
                yield from walk(child)
        buttons = {w["text"]: w for w in walk(root) if w.winfo_class()=="Button"}
        self.assertTrue({"一键截图查人","本局玩家","派克名单","同步战绩","退出"} <= buttons.keys())
        self.assertEqual(root.state(), "withdrawn")
        self.assertLess(root.winfo_reqheight(), root.winfo_screenheight())
