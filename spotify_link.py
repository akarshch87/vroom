"""Explicit Spotify PKCE sign in; tokens are held in memory only."""
import base64
import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

REDIRECT = 'http://127.0.0.1:8765/callback'
SCOPES = 'user-read-playback-state user-read-currently-playing user-modify-playback-state'


class Spotify:
    def __init__(self, client_id):
        self.client_id = client_id.strip()
        if not self.client_id or not self.client_id.isalnum():
            raise ValueError('Enter a valid Spotify client ID')
        self.token = None
        self.refresh_token = None
        self.expiry = 0
        self.lock = threading.RLock()

    def _token_request(self, payload):
        payload['client_id'] = self.client_id
        request = urllib.request.Request('https://accounts.spotify.com/api/token',
            data=urllib.parse.urlencode(payload).encode(), headers={'Content-Type': 'application/x-www-form-urlencoded'})
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.load(response)
        with self.lock:
            self.token = data['access_token']
            self.refresh_token = data.get('refresh_token', self.refresh_token)
            self.expiry = time.monotonic() + int(data.get('expires_in', 3600)) - 60

    def connect(self, timeout=180):
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        state = secrets.token_urlsafe(24)
        result = {}
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlparse(self.path)
                if url.path != '/callback':
                    self.send_error(404)
                    return
                values = urllib.parse.parse_qs(url.query)
                valid = secrets.compare_digest(values.get('state', [''])[0], state)
                if valid:
                    result['code'] = values.get('code', [''])[0]
                    result['error'] = values.get('error', [''])[0]
                self.send_response(200 if valid else 400)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.end_headers()
                self.wfile.write(b'You can close this tab and return to vroom.' if valid else b'Invalid response.')
            def log_message(self, *args):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 8765), Handler)
        server.timeout = 1
        query = urllib.parse.urlencode({'client_id': self.client_id, 'response_type': 'code', 'redirect_uri': REDIRECT,
            'scope': SCOPES, 'state': state, 'code_challenge_method': 'S256', 'code_challenge': challenge})
        try:
            if not webbrowser.open('https://accounts.spotify.com/authorize?' + query):
                raise RuntimeError('Could not open Spotify sign in')
            deadline = time.monotonic() + timeout
            while not result and time.monotonic() < deadline:
                server.handle_request()
        finally:
            server.server_close()
        if not result.get('code'):
            raise RuntimeError('Spotify sign in was cancelled or timed out')
        self._token_request({'grant_type': 'authorization_code', 'code': result['code'],
                             'redirect_uri': REDIRECT, 'code_verifier': verifier})

    def _request(self, endpoint, method='GET'):
        with self.lock:
            if not self.token:
                raise RuntimeError('Spotify is not connected')
            if time.monotonic() >= self.expiry and self.refresh_token:
                self._token_request({'grant_type': 'refresh_token', 'refresh_token': self.refresh_token})
            token = self.token
        request = urllib.request.Request('https://api.spotify.com/v1/me/player' + endpoint,
            headers={'Authorization': 'Bearer ' + token}, method=method)
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.load(response) if response.status != 204 else None

    def now_playing(self):
        try:
            value = self._request('/currently-playing')
            item = value.get('item') if value else None
            if not item:
                return {'state': 'idle'}
            return {'state': 'playing' if value.get('is_playing') else 'paused',
                    'title': item.get('name', ''),
                    'artist': ', '.join(a.get('name', '') for a in item.get('artists', [])), 'source': 'Spotify'}
        except (OSError, ValueError, KeyError, RuntimeError, urllib.error.URLError):
            return {'state': 'unavailable', 'error': 'Spotify unavailable'}

    def control(self, action):
        endpoints = {'play': ('/play', 'PUT'), 'pause': ('/pause', 'PUT'), 'next': ('/next', 'POST'), 'previous': ('/previous', 'POST')}
        if action not in endpoints:
            raise ValueError('Invalid playback action')
        return self._request(*endpoints[action])
