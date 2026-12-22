"""Isaac Sim 화면을 CellSync 웹 '공장 지도'로 실시간 송출한다 (시뮬레이션 PC에서 실행).

    python3 cast.py          # 브라우저가 열리면 '송출 시작' → Isaac Sim 창 선택

브라우저가 고른 창을 WebRTC로 시청자에게 직접 보낸다. 이 프로그램은 송출 페이지를 띄우고,
연결 정보(SDP)를 웹 서버(Django)와 주고받는다. Isaac Sim과 관제 코드는 건드리지 않는다.
설정은 웹 브리지와 같은 simulation/.env 의 CELLSYNC_URL, CELLSYNC_TOKEN. 추가 설치는 필요 없다.
"""
import argparse
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from factory_twin.bridge import load_env

HERE = Path(__file__).resolve().parent
POLL_SEC = 1.0


def lan_ip(server_host: str) -> str:
    """시청자가 접속할 이 PC의 IP: 웹 서버로 나갈 때 쓰는 주소."""
    for host in (server_host, "8.8.8.8"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.connect((host, 9))          # UDP라 실제로 보내지는 않는다
                ip = s.getsockname()[0]
            except OSError:
                continue
        if not ip.startswith("127."):
            return ip
    return "127.0.0.1"


def expose_ip(sdp: str, ip: str) -> str:
    """브라우저가 가린 주소(xxxx.local)를 실제 IP로 바꾼다. 교내망에서는 .local 이름을 못 찾는 일이 많다."""
    return re.sub(r"(?m)^(a=candidate:(?:\S+ ){4})\S+\.local ", rf"\g<1>{ip} ", sdp)


def make_handler(base: str, token: str, ip: str, port: int):
    origins = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}

    def call_web(path: str, body: dict):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": f"Token {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            hint = {400: "웹 서버의 DJANGO_ALLOWED_HOSTS에 서버 IP가 있는지 확인하세요.",
                    401: "CELLSYNC_TOKEN이 틀립니다.", 403: "sim-bridge 계정의 토큰이 아닙니다.",
                    404: "시청 요청이 만료됐거나 웹 서버 코드가 예전 버전입니다."}.get(e.code, "")
            return e.code, {"error": f"웹 서버 응답 {e.code}. {hint}"}
        except (OSError, ValueError) as e:
            return 502, {"error": f"웹 서버({base})에 연결하지 못했습니다: {e}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/":
                return self._send(404, b"", "text/plain")
            self._send(200, (HERE / "cast.html").read_bytes(), "text/html; charset=utf-8")

        def do_POST(self):
            if self.headers.get("Origin") not in origins:      # 다른 웹사이트가 부르는 것을 막는다
                return self._send(403, b"{}", "application/json")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                return self._send(400, b"{}", "application/json")
            if self.path == "/poll":
                if body.pop("wait", False):
                    time.sleep(POLL_SEC)      # 창이 가려지면 브라우저 타이머가 느려져서 간격은 여기서 잡는다
                code, out = call_web("/api/sim/stream/", body)
            elif self.path == "/answer":
                offer_id = urllib.parse.quote(str(body.get("id", "")), safe="")
                code, out = call_web(f"/api/sim/stream/offers/{offer_id}/", {"sdp": expose_ip(body.get("sdp", ""), ip)})
            else:
                code, out = 404, {}
            # 204에는 본문을 붙일 수 없어 성공은 모두 200으로 돌려준다
            self._send(200 if code < 300 else code, json.dumps(out).encode(), "application/json")

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--ip", default="", help="시청자가 접속할 이 PC의 IP (자동 감지가 틀릴 때만)")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    env = {**load_env(HERE / ".env"), **{k: v for k, v in os.environ.items() if k.startswith("CELLSYNC_")}}
    token = env.get("CELLSYNC_TOKEN")
    if not token:
        sys.exit("CELLSYNC_TOKEN이 없습니다. 웹 서버에서 python manage.py bridge_token 을 실행해 simulation/.env에 적으세요.")
    base = env.get("CELLSYNC_URL", "http://127.0.0.1:8000").rstrip("/")
    ip = args.ip or lan_ip(urllib.parse.urlsplit(base).hostname or "8.8.8.8")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(base, token, ip, args.port))
    server.daemon_threads = True
    url = f"http://localhost:{args.port}"
    print(f"[cast] 웹 서버 {base} · 이 PC {ip}\n[cast] 송출 페이지 {url} (끝내기: Ctrl+C)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
