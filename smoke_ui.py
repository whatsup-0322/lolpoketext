"""Launch a staged EXE against synthetic localhost data for manual UI checks."""
import json
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if "/games/" in self.path:
            payload = {"gameId": int(self.path.rsplit("/",1)[1]), "gameMode": "CLASSIC", "queueId": 420, "participants": [
                {"participantId": i, "championId": i, "teamId": 100 if i <= 5 else 200,
                 "stats": {"win": i <= 5, "kills": i, "deaths": 2, "assists": 3}}
                for i in range(1, 11)], "participantIdentities": [
                {"participantId": i, "player": {"summonerId": i, "gameName": f"Player{i}", "tagLine": "TEST"}}
                for i in range(10, 0, -1)]}
        elif "/matches?" in self.path:
            start = int(self.path.split("begIndex=")[1].split("&")[0])
            games = [{"gameId": i} for i in range(1,46)]
            payload = {"games": {"games": games[start:start+20]}}
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

if __name__ == "__main__":
    exe = Path(__file__).resolve().parent / "build/stage/loltext/loltext.exe"
    with tempfile.TemporaryDirectory() as folder, HTTPServer(("127.0.0.1", 0), Fixture) as server:
        Path(folder, "lockfile").write_text(f"LeagueClient:1:{server.server_port}:dummy:http")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        subprocess.run([exe, "--window", "--lol-dir", folder], check=True)
        server.shutdown()
