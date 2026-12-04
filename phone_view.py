"""Opt-in read-only live display for devices on the local network."""
import hmac
import http.server
import json
import secrets
import socket
import threading
import urllib.parse

PAGE = b'''<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<title>vroom</title><style>body{background:#0c1112;color:#edf3ed;font:20px system-ui;margin:10vw}strong{font-size:4rem;color:#c9ed78}</style>
<h1>vroom</h1><strong id="speed">--</strong><p>mph</p><p id="gear">Waiting for game</p>
<script>async function refresh(){try{let r=await fetch('/data'+location.search,{cache:'no-store'});let s=await r.json();document.getElementById('speed').textContent=s.latest?Math.round(s.latest.speed_mph):'--';document.getElementById('gear').textContent=s.latest?'Gear '+s.latest.gear:'Waiting for game'}catch(e){document.getElementById('gear').textContent='Disconnected'}}setInterval(refresh,1000);refresh()</script>'''


class PhoneView:
    def __init__(self, recorder):
        self.recorder = recorder
        self.secret = secrets.token_urlsafe(32)
        owner = self
        class Handler(http.server.BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)
            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                supplied = urllib.parse.parse_qs(url.query).get('token', [''])[0]
                if url.path not in ('/', '/data') or not hmac.compare_digest(supplied, owner.secret):
                    self.send_error(404)
                    return
                status = owner.recorder.status() if url.path == '/data' else None
                data = PAGE if status is None else json.dumps({'latest': status.get('latest')}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8' if url.path == '/' else 'application/json')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *args):
                pass
        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
            block_on_close = False
        self.server = Server(('0.0.0.0', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name='vroom-phone')

    def start(self):
        self.thread.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1', 80))
                host = probe.getsockname()[0]
        except OSError:
            self.close()
            raise
        return f'http://{host}:{self.server.server_port}/?token={self.secret}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
