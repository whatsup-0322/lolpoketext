import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from test_postgame import sample
from lcu_tracker import init_db,parse_match,save_match
from pyke import choose,records,save_note
from storage import merge,default_db,prepare


class MigrationTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.dst=self.root/"shared.db"

    def source(self,i,note):
        path=self.root/f"old{i}.db"
        with closing(init_db(path)) as c:
            c.executescript("CREATE TABLE local_players(summoner_id TEXT PRIMARY KEY); INSERT INTO local_players VALUES ('1');")
            g=sample()
            if i:
                g["participants"].reverse()
                g["gameCreation"]=1700000000000
            save_match(c,parse_match(g))
            pid=c.execute("SELECT id FROM participants WHERE summoner_id='2'").fetchone()[0]
            choose(c,42,pid)
            save_note(c,42,pid,note)
        return path

    def test_merge_row_ids_notes_and_restart(self):
        files=[self.source(i,n) for i,n in enumerate(("备注甲","备注乙","备注甲",""))]
        merge(self.dst,files)
        with closing(init_db(self.dst)) as c:
            rows=records(c)
            self.assertEqual(len(rows),10)
            marked=[r for r in rows if r["picked"]]
            self.assertEqual(len(marked),1)
            self.assertEqual(marked[0]["summoner_id"],"2")
            self.assertEqual(marked[0]["note"],"备注甲 · 备注乙")
            self.assertEqual(rows[0]["started_ms"],1700000000000)
            choose(c,42,None)
        merge(self.dst,files)
        with closing(init_db(self.dst)) as c:
            self.assertFalse(any(r["picked"] for r in records(c)))

    def test_new_location(self):
        with patch.dict("os.environ",USERPROFILE=str(self.root)):
            self.assertEqual(default_db(),self.root/".lolpoketext"/"match_data.db")
            prepare(default_db(),[self.source(1,"文字")])
            prepare(default_db(),[])
            with closing(init_db(default_db())) as c:
                self.assertEqual(sum(r["picked"] for r in records(c)),1)

    def test_corrupt_source_rolls_back(self):
        bad=self.root/"bad.db"
        bad.write_bytes(b"not sqlite")
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            merge(self.dst,[self.source(0,""),bad])
        with closing(init_db(self.dst)) as c:
            self.assertEqual(c.execute("select count(*) from matches").fetchone()[0],0)
    def test_custom_shared_folder(self):
        with patch.dict("os.environ",USERPROFILE=str(self.root)):
            pref=self.root/".lolpoketext"/"data-dir.txt"
            pref.parent.mkdir()
            shared=self.root/"data"
            shared.mkdir()
            pref.write_text(str(shared),encoding="utf8")
            self.assertEqual(default_db(),shared/"match_data.db")
