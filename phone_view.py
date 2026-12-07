"""Opt-in, read-only Forza live instruments for devices on the local network."""
import hmac
import http.server
import json
from pathlib import Path
import secrets
import socket
import threading
import time
import urllib.parse


_FRAME_SECONDS = 1 / 30
_HEARTBEAT_SECONDS = 1
_MAX_STREAMS = 8
_WHEELS = ('front_left', 'front_right', 'rear_left', 'rear_right')
_CHANNELS = (
    'timestamp_ms', 'speed_mph', 'speed_mps', 'gear', 'rpm', 'rpm_max', 'throttle',
    'brake', 'steering', 'clutch', 'handbrake', 'acceleration_x_mps2',
    'acceleration_z_mps2', 'power_w', 'torque_nm', 'boost_psi', 'fuel', 'lap',
    'race_position', 'current_lap_s', 'last_lap_s', 'best_lap_s',
) + tuple(f'{field}_{wheel}' for field in (
    'tire_temperature', 'tire_combined_slip', 'suspension_travel_m',
) for wheel in _WHEELS)
_PAGE = Path(__file__).with_name('phone_dashboard.html')


class PhoneView:
    def __init__(self, recorder):
        self.recorder = recorder
        self.secret = secrets.token_urlsafe(32)
        self.page = _PAGE.read_bytes()
        self.closed = threading.Event()
        self.changed = threading.Condition()
        self.clients = 0
        self.version = 0
        self.frame = None
        self.server = self._server()
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.1}, daemon=True, name='vroom-phone')
        self.publisher = threading.Thread(target=self._publish, daemon=True, name='vroom-phone-live')

    def _snapshot(self):
        latest = self.recorder.status(detailed=True)['latest']
        sample = None if latest is None else {name: latest[name] for name in _CHANNELS if name in latest}
        return json.dumps({'latest': sample}, separators=(',', ':'), allow_nan=False).encode('ascii')

    def _publish(self):
        previous = None
        published_at = 0
        while not self.closed.is_set():
            with self.changed:
                self.changed.wait_for(lambda: self.clients or self.closed.is_set())
            if self.closed.is_set():
                return
            started = time.monotonic()
            snapshot = self._snapshot()
            with self.changed:
                if self.clients and (self.frame is None or snapshot != previous
                                     or started - published_at >= _HEARTBEAT_SECONDS):
                    self.frame = b'data: ' + snapshot + b'\n\n'
                    self.version += 1
                    self.changed.notify_all()
                    previous = snapshot
                    published_at = started
            self.closed.wait(max(0, _FRAME_SECONDS - (time.monotonic() - started)))

    def _next_frame(self, version):
        with self.changed:
            self.changed.wait_for(
                lambda: self.closed.is_set() or (self.frame is not None and self.version != version),
                timeout=_HEARTBEAT_SECONDS,
            )
            if self.closed.is_set() or self.version == version:
                return version, None
            return self.version, self.frame

    def _add_client(self):
        with self.changed:
            if self.closed.is_set() or self.clients >= _MAX_STREAMS:
                return False
            self.clients += 1
            self.changed.notify_all()
            return True

    def _remove_client(self):
        with self.changed:
            self.clients -= 1
            if not self.clients:
                self.frame = None

    def _server(self):
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def setup(self):
                super().setup()
                self.connection.settimeout(5)
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

            def respond(self, content_type, length=None):
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Connection', 'close')
                self.close_connection = True
                if length is not None:
                    self.send_header('Content-Length', str(length))

            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                supplied = urllib.parse.parse_qs(url.query).get('token', [''])[0]
                if url.path not in ('/', '/data', '/stream') or not hmac.compare_digest(
                        supplied.encode('utf-8'), owner.secret.encode('ascii')):
                    self.send_error(404)
                    return
                try:
                    if url.path == '/stream':
                        self.stream()
                        return
                    if url.path == '/':
                        self.respond('text/html; charset=utf-8', len(owner.page))
                        self.send_header('Content-Security-Policy',
                                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                         "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
                        self.end_headers()
                        self.wfile.write(owner.page)
                    else:
                        data = owner._snapshot()
                        self.respond('application/json', len(data))
                        self.end_headers()
                        self.wfile.write(data)
                except OSError:
                    # The browser can leave the page during any of these writes.
                    self.close_connection = True

            def stream(self):
                if not owner._add_client():
                    self.send_error(503, 'Live stream is busy')
                    return
                try:
                    self.respond('text/event-stream; charset=utf-8')
                    self.end_headers()
                    self.wfile.write(b'retry: 1000\n\n')
                    version = -1
                    while not owner.closed.is_set():
                        version, frame = owner._next_frame(version)
                        if frame is not None:
                            self.wfile.write(frame)
                finally:
                    owner._remove_client()

            def log_message(self, *args):
                pass

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
            block_on_close = False

        return Server(('0.0.0.0', 0), Handler)

    def start(self):
        self.thread.start()
        self.publisher.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1', 80))
                host = probe.getsockname()[0]
        except OSError:
            self.close()
            raise
        return f'http://{host}:{self.server.server_port}/?token={self.secret}'

    def close(self):
        self.closed.set()
        with self.changed:
            self.changed.notify_all()
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join(timeout=2)
        self.server.server_close()
        if self.publisher.is_alive():
            self.publisher.join(timeout=2)
