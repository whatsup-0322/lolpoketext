"""Read only explicitly public names. Never resolve a concealed slot."""
import requests


def visible_team(session):
    local = session.get("localPlayerCellId")
    result = []
    for p in session.get("myTeam") or []:
        if p.get("nameVisibilityType") != "VISIBLE" or p.get("cellId") == local:
            continue
        name, tag = p.get("gameName"), p.get("tagLine")
        if not name or not tag:
            continue
        sid = str(p.get("summonerId") or "")
        result.append((f"{name}#{tag}",sid if sid.isdecimal() and int(sid)>0 else None,"队友"))
    return result


def in_game(players, me):
    team = next((p.get("team") for p in players if p.get("riotId")==me),None)
    if not team:
        return []
    result=[]
    for p in players:
        name = p.get("riotId") or ""
        if name == me or not all(name.partition("#")) or p.get("isBot"):
            continue
        result.append((name,None,"队友" if team==p.get("team") else "对手"))
    return result


def match_history(rows, target, owner):
    name,sid,_=target
    if not owner:
        return []
    if not sid:
        if not all(name.partition("#")):
            return []
        ids={r["summoner_id"] for r in rows if r["owner"]==owner and
             r["summoner_name"].casefold()==name.casefold() and r["summoner_id"] not in (None,"","0")}
        if len(ids)!=1:
            return []
        sid=ids.pop()
    games={}
    for r in rows:
        if not r["self_player"] and r["owner"]==owner and r["summoner_id"]==sid:
            games.setdefault(r["game_id"],r)
    return list(games.values())


def read_public(client, phase):
    if phase not in ("ChampSelect","InProgress","Reconnect","GameStart"):
        return "等待进入选人",None,[]
    me=client.current_summoner
    owner=str(me.get("summonerId") or me.get("puuid") or "")
    if phase=="ChampSelect":
        players=visible_team(client._get("/lol-champ-select/v1/session"))
        return "选人阶段",owner,[p for p in players if p[1]!=owner]
    with requests.Session() as session:
        session.trust_env=False
        response=session.get("https://127.0.0.1:2999/liveclientdata/playerlist",
                             verify=False,timeout=(1,2),allow_redirects=False)
        response.raise_for_status()
        players=in_game(response.json(),f"{me.get('gameName')}#{me.get('tagLine')}")
    return "游戏中",owner,players
