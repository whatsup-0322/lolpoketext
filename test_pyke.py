import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from lcu_tracker import init_db,parse_match,save_match
from test_postgame import sample
from pyke import choose,records,lookup

class TestPyke(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"test.db"
        self.db=init_db(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE local_players(summoner_id TEXT PRIMARY KEY); INSERT INTO local_players VALUES ('1');")
        for gid in (42,43):
            g=sample()
            g["gameId"]=gid
            for i in (2,3):
                g["participantIdentities"][-i]["player"].update(gameName="海风",tagLine=str(1000+i))
            save_match(self.db,parse_match(g))

    def test_change_undo(self):
        db=self.db
        self.assertFalse(any(r["picked"] for r in records(db)))
        with self.assertRaises(ValueError): choose(db,42,1)
        with self.assertRaises(ValueError): choose(db,42,12)
        choose(db,42,2)
        choose(db,43,12)
        choose(db,42,3)
        other=init_db(self.path)
        self.addCleanup(other.close)
        self.assertEqual({r["id"] for r in records(other) if r["picked"]},{2,3,12})
        choose(db,42,None)
        self.assertEqual([r["id"] for r in records(db) if r["picked"]],[12])
        self.assertEqual(len(records(db)),20)

    def test_upgrade_and_batch(self):
        db=self.db
        db.executescript("""CREATE TABLE pyke_choices(owner TEXT, game_id INTEGER, player INTEGER,
            PRIMARY KEY(owner,game_id)); INSERT INTO pyke_choices VALUES('1',42,2);""")
        choose(db,42,[3,4,4])
        choose(db,42,2)
        with self.assertRaises(ValueError):
            choose(db,42,[5,1])
        self.assertEqual([r["id"] for r in records(db) if r["picked"]],[2,3,4])
        choose(db,42,[2,4],remove=True)
        self.assertEqual([r["id"] for r in records(db) if r["picked"]],[3])

    def test_ocr_matches(self):
        rows=records(self.db)
        self.assertEqual(len(lookup(rows,"海 风 ＃ 1002")),2)
        self.assertEqual(len(lookup(rows,"海风")),4)
        self.assertEqual(len(lookup(rows,"海风#9999")),0)
        self.assertFalse(lookup(rows,"Demo1"))
        self.assertFalse(lookup(rows,"海"))

    def test_private_notes(self):
        from pyke import save_note
        db=self.db
        choose(db,42,[2,3])
        choose(db,43,12)
        save_note(db,42,2,"  上次玩奥拉夫  ")
        save_note(db,43,12,"另一局")
        choose(db,42,2)
        with self.assertRaises(ValueError): save_note(db,42,4,"未点名")
        with self.assertRaises(ValueError): save_note(db,42,2,"a"*121)
        other=init_db(self.path)
        self.addCleanup(other.close)
        def notes():
            return {r["id"]:r["note"] for r in records(other) if r["picked"]}
        self.assertEqual(notes(),{2:"上次玩奥拉夫",3:"",12:"另一局"})
        save_note(db,42,2,"更新")
        self.assertEqual(notes()[2],"更新")
        choose(db,42,2,remove=True)
        choose(db,42,2)
        self.assertEqual(notes(),{2:"",3:"",12:"另一局"})
