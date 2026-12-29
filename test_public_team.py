import unittest
from public_team import visible_team, match_history, in_game


class PublicTests(unittest.TestCase):
    def test_only_visible(self):
        p=dict(nameVisibilityType="VISIBLE",gameName="Sea",tagLine="CN",summonerId=2)
        data=dict(localPlayerCellId=1,myTeam=[dict(p,cellId=1),dict(p,cellId=2),
            dict(p,cellId=3,nameVisibilityType="HIDDEN"),dict(p,cellId=4,nameVisibilityType=None),
            dict(p,cellId=5,gameName="")],theirTeam=[p])
        self.assertEqual(visible_team(data),[("Sea#CN","2","队友")])

    def test_stable_id_dedup_and_marks(self):
        r=dict(summoner_name="Old#CN",summoner_id="2",game_id=4,picked=True,self_player=False,owner="1")
        rows=[r,r,dict(r,game_id=5,picked=False),dict(r,summoner_id="3")]
        result=match_history(rows,("New#CN","2","队友"),"1")
        self.assertEqual([x["game_id"] for x in result],[4,5])
        self.assertEqual(sum(x["picked"] for x in result),1)
        self.assertFalse(match_history(rows,("Old#CN","4","队友"),"1"))
        self.assertFalse(match_history(rows,("Old#CN",None,"队友"),"1"))
        self.assertFalse(match_history(rows,("New#CN","2","队友"),"9"))

    def test_live(self):
        self.assertEqual(in_game([dict(riotId="Me#CN",team="ORDER"),dict(riotId="A#CN",team="CHAOS"),
            dict(riotId="hidden",team="ORDER")],"Me#CN"),[("A#CN",None,"对手")])

    def test_disconnect_clears_then_reconnects(self):
        from unittest.mock import Mock,patch
        from loltext_gui import WindowApp
        app=WindowApp()
        app._stop=Mock()
        app._stop.wait.side_effect=[False,False,False,True]
        client=Mock(gameflow_phase="ChampSelect",current_summoner={"summonerId":1})
        client._get.side_effect=[{"myTeam":[]},ConnectionError(),{"myTeam":[]}]
        with patch("loltext_gui.discover_lcu",return_value=None),patch("loltext_gui.LCUClient",return_value=client):
            app._watch_public()
        states=[app.commands.get_nowait()[1] for _ in range(3)]
        self.assertEqual(states[0],states[2])
        self.assertEqual(states[1],("等待公开玩家信息",None,[]))

    def test_no_matching_partial_names(self):
        rows=[dict(summoner_name="Sea",summoner_id="3",game_id=1,self_player=False,owner="1")]
        self.assertFalse(match_history(rows,("Sea",None,"队友"),"1"))
