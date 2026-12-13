"""Record and retrieve local Forza telemetry sessions."""
import math
import socket
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telemetry import parse_packet

ROOT = Path(__file__).resolve().parent
MPH_PER_MPS = 2.2369362921
WRITE_INTERVAL = 0.1
MAX_BATCH = 64
# Forza keeps sending data while paused or in menus, just marked "not driving". A pause that long or shorter
# stays part of the same drive. With no data at all (game closed, Data Out off) a drive ends after idle_seconds.
PAUSE_SECONDS = 15 * 60


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class Recorder:
    def __init__(self, db_path, interval=0.2, auto_record=False, idle_seconds=45, *, batch_writes=False):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS sessions (
          id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT,
          car_ordinal INTEGER
        );
        CREATE TABLE IF NOT EXISTS points (
          session_id TEXT NOT NULL REFERENCES sessions(id), elapsed_seconds REAL NOT NULL,
          x REAL NOT NULL, z REAL NOT NULL, speed_mph REAL NOT NULL,
          gear INTEGER NOT NULL, throttle REAL NOT NULL, brake REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS points_by_session ON points(session_id, elapsed_seconds);
        CREATE TABLE IF NOT EXISTS telemetry_packets (
          session_id TEXT NOT NULL REFERENCES sessions(id), elapsed_seconds REAL NOT NULL,
          packet BLOB NOT NULL
        );
        CREATE INDEX IF NOT EXISTS telemetry_by_session ON telemetry_packets(session_id, elapsed_seconds);
        CREATE TABLE IF NOT EXISTS music_events (
          session_id TEXT NOT NULL REFERENCES sessions(id), elapsed_seconds REAL NOT NULL,
          observed_at TEXT NOT NULL, state TEXT NOT NULL, title TEXT NOT NULL,
          artist TEXT NOT NULL, source TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS music_by_session ON music_events(session_id, elapsed_seconds);
        CREATE TABLE IF NOT EXISTS video_offsets (
          session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
          start_seconds REAL NOT NULL, duration_seconds REAL
        );
        ''')
        if 'duration_seconds' not in {row[1] for row in self.db.execute('PRAGMA table_info(video_offsets)')}:
            self.db.execute('ALTER TABLE video_offsets ADD COLUMN duration_seconds REAL')
        # Close sessions left open by an unexpected shutdown at the last saved sample.
        incomplete = self.db.execute('''SELECT s.id, s.started_at, COALESCE(MAX(p.elapsed_seconds), 0)
            FROM sessions s LEFT JOIN points p ON p.session_id=s.id
            WHERE s.ended_at IS NULL GROUP BY s.id''').fetchall()
        for session_id, started_at, elapsed in incomplete:
            try:
                ended_at = (datetime.fromisoformat(started_at) + timedelta(seconds=elapsed)).isoformat()
            except (ValueError, TypeError, OverflowError):
                ended_at = started_at
            self.db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (ended_at, session_id))
        self.db.commit()
        self.interval = interval
        self.batch_writes = batch_writes
        self._pending = []
        self._pending_since = None
        self.auto_record = auto_record
        self.idle_seconds = idle_seconds
        self.auto_paused = False
        self.automatic_session = False
        self.last_music = None
        self.session_id = None
        self.started_monotonic = None
        self.last_saved = None
        self.active_driving = 0.0
        self.latest = None
        self.latest_packet = None
        self.last_packet = None
        self.last_signal = None
        self.keep_alive = lambda: False  # The desktop service says when a video is recording.
        self.receiver_error = None
        self.storage_error = None
        self.forward_error = None
        self._completed_summaries = {}

    def start(self, automatic=False, current=None):
        with self.lock:
            if self.session_id:
                raise ValueError('A recording is already in progress')
            session_id = uuid.uuid4().hex
            self.db.execute('INSERT INTO sessions(id, started_at) VALUES (?, ?)', (session_id, now_iso()))
            self.db.commit()
            self.session_id = session_id
            self.started_monotonic = time.monotonic() if current is None else current
            self.automatic_session = automatic
            self.last_music = None
            self.last_saved = None
            self.active_driving = 0.0
            return session_id

    def stop(self, pause_auto=True):
        with self.lock:
            if not self.session_id:
                raise ValueError('No recording is in progress')
            session_id = self.session_id
            self._flush_samples()
            self.db.execute('UPDATE sessions SET ended_at=? WHERE id=?', (now_iso(), session_id))
            self.db.commit()
            self.session_id = None
            self.automatic_session = False
            self.auto_paused = self.auto_record and pause_auto
            return session_id

    def accept(self, packet, current=None):
        data = parse_packet(packet)
        current = time.monotonic() if current is None else current
        if not data['active']:
            with self.lock:
                self.last_signal = current
                self.tick(current)
            return
        point = {'x': data['position_x_m'], 'z': data['position_z_m'],
                 'speed_mph': data['speed_mps'] * MPH_PER_MPS, 'gear': data['gear'],
                 'throttle': data['throttle'], 'brake': data['brake'], 'rpm': data['rpm']}
        with self.lock:
            self.tick(current)
            self.last_packet = self.last_signal = current
            self.latest = point
            self.latest_packet = data
            if self.auto_record and not self.session_id and not self.auto_paused:
                self.start(automatic=True, current=current)
            timed_event = data['race_position'] > 0 or data['current_lap_s'] > 0
            interval = min(self.interval, 0.05) if timed_event else self.interval
            if not self.session_id or (interval and self.last_saved is not None and current - self.last_saved < interval):
                return
            elapsed = max(0.0, current - self.started_monotonic)
            row = (self.session_id, elapsed, point['x'], point['z'], point['speed_mph'],
                   point['gear'], point['throttle'], point['brake'])
            if not self._pending:
                self._pending_since = current
            self._pending.append((row, bytes(packet), data['car_ordinal']))
            if not self.batch_writes or len(self._pending) >= MAX_BATCH:
                self._flush_samples()
            if self.last_saved is not None and current - self.last_saved <= 2:
                self.active_driving += max(0.0, current - self.last_saved)
            self.last_saved = current

    def _flush_samples(self):
        if not self._pending:
            return
        with self.db:
            self.db.executemany('INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                                (row for row, _, _ in self._pending))
            self.db.executemany('INSERT INTO telemetry_packets VALUES (?, ?, ?)',
                                ((row[0], row[1], packet) for row, packet, _ in self._pending))
            first, _, car = self._pending[0]
            self.db.execute('UPDATE sessions SET car_ordinal=? WHERE id=? AND car_ordinal IS NULL', (car, first[0]))
        self._pending.clear()
        self._pending_since = None

    def record_music(self, media, current=None):
        if not isinstance(media, dict):
            return
        if media.get('state') in ('idle', 'stopped'):
            with self.lock:
                self.last_music = None
            return
        if media.get('state') not in ('playing', 'paused'):
            return
        title = str(media.get('title') or '').strip()[:512]
        if not title:
            return
        artist = str(media.get('artist') or '').strip()[:512]
        source = str(media.get('source') or '').strip()[:512]
        state = media['state']
        key = (title, artist, source, state)
        with self.lock:
            if not self.session_id or key == self.last_music:
                return
            observed = str(media.get('observed_at') or now_iso())[:64]
            current = time.monotonic() if current is None else current
            elapsed = max(0.0, current - self.started_monotonic)
            self.db.execute('INSERT INTO music_events VALUES (?, ?, ?, ?, ?, ?, ?)',
                            (self.session_id, elapsed, observed, state, title, artist, source))
            self.db.commit()
            self.last_music = key

    def tick(self, current=None):
        current = time.monotonic() if current is None else current
        with self.lock:
            if self._pending_since is not None and current - self._pending_since >= WRITE_INTERVAL:
                self._flush_samples()
            if self.last_packet is None:
                return
            quiet = current - self.last_packet  # Not driving: paused, in a menu, or no data at all.
            silent = current - max(self.last_packet, self.last_signal or 0)  # No data at all.
            if self.session_id and self.automatic_session:
                # Paused or in a menu: the game is still sending, so allow a longer break. While a video is
                # recording, the drive also waits out a short loss of data instead of cutting the video.
                limit = PAUSE_SECONDS if self.keep_alive() else self.idle_seconds
                if silent < limit and quiet < PAUSE_SECONDS:
                    return
                self.stop(pause_auto=False)
            elif quiet < self.idle_seconds:
                return
            # A break after "Stop drive" switches auto-record back on for the next drive.
            self.auto_paused = False
            self.last_packet = None
            self.latest = None

    def status(self, detailed=False):
        with self.lock:
            receiving = self.last_packet is not None and time.monotonic() - self.last_packet < 3
            latest = self.latest if receiving else None
            if detailed and latest is not None:
                latest = {**self.latest_packet, **latest}
            return {'receiving': receiving, 'recording': bool(self.session_id),
                    'latest': latest, 'active_driving_seconds': self.active_driving if self.session_id else 0.0,
                    'session_id': self.session_id, 'receiver_error': self.receiver_error, 'storage_error': self.storage_error,
                    'auto_paused': self.auto_paused, 'forward_error': self.forward_error}

    def capture_offset(self, session_id):
        return max(0.0, time.monotonic() - self.session_origin(session_id))

    def session_origin(self, session_id):
        with self.lock:
            if session_id != self.session_id or self.started_monotonic is None:
                raise ValueError('Start a drive before recording video')
            return self.started_monotonic

    def video_offset(self, session_id):
        span = self.video_span(session_id)
        return span[0] if span else None

    def video_span(self, session_id):
        with self.lock:
            return self.db.execute('SELECT start_seconds, duration_seconds FROM video_offsets WHERE session_id=?',
                                   (session_id,)).fetchone()

    def set_video_offset(self, session_id, seconds):
        if not math.isfinite(seconds):
            raise ValueError('The clip start time must be a finite number')
        with self.lock, self.db:
            self.db.execute('''INSERT INTO video_offsets(session_id, start_seconds) VALUES (?, ?)
                ON CONFLICT(session_id) DO UPDATE SET start_seconds=excluded.start_seconds''', (session_id, seconds))

    def set_video_capture(self, session_id, origin, capture):
        offset = max(0.0, capture.started_at - origin)
        duration = capture.duration if capture.duration and math.isfinite(capture.duration) else None
        with self.lock, self.db:
            self.db.execute('''INSERT INTO video_offsets VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET start_seconds=excluded.start_seconds,
                    duration_seconds=excluded.duration_seconds''', (session_id, offset, duration))

    def delete_session(self, session_id):
        """Permanently remove a finished drive and everything recorded with it."""
        with self.lock:
            if session_id == self.session_id:
                raise ValueError('Stop recording this drive before deleting it.')
            if not self.db.execute('SELECT 1 FROM sessions WHERE id=?', (session_id,)).fetchone():
                raise ValueError('Drive not found.')
            tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            with self.db:
                for table in ('points', 'telemetry_packets', 'music_events', 'drive_memories', 'video_offsets'):
                    if table in tables:
                        self.db.execute(f'DELETE FROM {table} WHERE session_id=?', (session_id,))
                if 'race_manual' in tables:
                    self.db.execute('DELETE FROM race_manual WHERE session=?', (session_id,))
                if 'race_names' in tables:
                    # Attempt keys are "<drive id>/<seconds>"; the id is hex, so no LIKE wildcards.
                    self.db.execute('DELETE FROM race_names WHERE run LIKE ?', (session_id + '/%',))
                self.db.execute('DELETE FROM sessions WHERE id=?', (session_id,))
            self._completed_summaries.pop(session_id, None)

    def _summary(self, row):
        key, started, ended, car = row
        cached = self._completed_summaries.get(key)
        if cached is not None:
            return dict(cached)
        previous = None
        count = 0
        distance = elapsed = peak = driving = speed_integral = speed_sum = 0.0
        for elapsed, x, z, mph in self.db.execute(
                'SELECT elapsed_seconds,x,z,speed_mph FROM points WHERE session_id=? ORDER BY elapsed_seconds', (key,)):
            count += 1
            speed_sum += mph
            peak = max(peak, mph)
            if previous and elapsed - previous[0] <= 2:
                gap = elapsed - previous[0]
                driving += gap
                speed_integral += gap * (mph + previous[3]) / 2
                step = math.hypot(x - previous[1], z - previous[2])
                if step <= 250:
                    distance += step
            previous = (elapsed, x, z, mph)
        average = speed_integral / driving if driving else speed_sum / count if count else None
        summary = dict(id=key, started_at=started, ended_at=ended, car_ordinal=car, point_count=count,
                       duration_seconds=round(elapsed, 1), driving_seconds=round(driving, 1), max_speed_mph=round(peak, 1),
                       distance_miles=round(distance / 1609.344, 2), average_mph=average)
        if ended:
            self._completed_summaries[key] = dict(summary)
        return summary

    def sessions(self, *, completed_only=False):
        with self.lock:
            if not completed_only:
                self._flush_samples()
            where = 'WHERE ended_at IS NOT NULL' if completed_only else ''
            rows = self.db.execute(f'SELECT id,started_at,ended_at,car_ordinal FROM sessions {where} ORDER BY started_at DESC')
            return [self._summary(row) for row in rows]

    def _sample_rows(self, session_id, table, columns, bounds=None, max_rows=None):
        where = 'session_id=?'
        params = (session_id,)
        if bounds is not None:
            where += ' AND elapsed_seconds BETWEEN ? AND ?'
            params += tuple(bounds)
        if max_rows is not None:
            count, = self.db.execute(f'SELECT COUNT(*) FROM {table} WHERE {where}', params).fetchone()
            if count > max_rows:
                stride = math.ceil((count - 1) / (max_rows - 1))
                return self.db.execute(f'''SELECT {columns} FROM (
                    SELECT {columns}, ROW_NUMBER() OVER (ORDER BY elapsed_seconds, rowid) AS sample_number
                    FROM {table} WHERE {where})
                    WHERE (sample_number - 1) % ? = 0 OR sample_number = ? ORDER BY sample_number''',
                    (*params, stride, count)).fetchall()
        return self.db.execute(f'SELECT {columns} FROM {table} WHERE {where} ORDER BY elapsed_seconds, rowid', params).fetchall()

    def route_points(self, session_id, *, bounds=None, max_points=None):
        fields = ('elapsed_seconds', 'x', 'z', 'speed_mph', 'gear', 'throttle', 'brake')
        with self.lock:
            if session_id == self.session_id:
                self._flush_samples()
            rows = self._sample_rows(session_id, 'points', ','.join(fields), bounds, max_points)
        return [dict(zip(fields, row)) for row in rows]

    def detail(self, session_id, *, max_points=None):
        if not isinstance(session_id, str) or not len(session_id) == 32 or any(c not in '0123456789abcdef' for c in session_id):
            return None
        with self.lock:
            if session_id == self.session_id:
                self._flush_samples()
            row = self.db.execute('SELECT id,started_at,ended_at,car_ordinal FROM sessions WHERE id=?', (session_id,)).fetchone()
            if not row:
                return None
            session = self._summary(row)
            music_rows = self.db.execute('''SELECT elapsed_seconds, observed_at, state, title, artist, source
                                            FROM music_events WHERE session_id=? ORDER BY elapsed_seconds''', (session_id,)).fetchall()
            music_fields = ('elapsed_seconds', 'observed_at', 'state', 'title', 'artist', 'source')
            return {'session': session, 'points': self.route_points(session_id, max_points=max_points),
                    'music': [dict(zip(music_fields, row)) for row in music_rows]}

    def close(self):
        with self.lock:
            if self.session_id:
                self.stop(pause_auto=False)
            self.db.close()

    def telemetry_samples(self, session_id, fields=None, *, bounds=None, max_samples=None):
        return list(self.iter_telemetry_samples(session_id, fields, bounds=bounds, max_samples=max_samples))

    def iter_telemetry_samples(self, session_id, fields=None, *, bounds=None, max_samples=None):
        """Decode saved packets, optionally retaining only the requested fields."""
        if not isinstance(session_id, str) or len(session_id) != 32 or any(c not in '0123456789abcdef' for c in session_id):
            return
        with self.lock:
            if session_id == self.session_id:
                self._flush_samples()
            rows = self._sample_rows(session_id, 'telemetry_packets', 'elapsed_seconds,packet', bounds, max_samples)
        for elapsed, packet in rows:
            try:
                sample = parse_packet(packet)
            except (ValueError, TypeError):
                continue
            sample['elapsed_seconds'] = elapsed
            yield sample if fields is None else {field: sample[field] for field in fields}

    def telemetry_at(self, session_id, elapsed_seconds):
        """Read the recorded telemetry sample closest to a replay position."""
        if not isinstance(session_id, str) or len(session_id) != 32 or any(c not in '0123456789abcdef' for c in session_id):
            return None
        with self.lock:
            if session_id == self.session_id:
                self._flush_samples()
            before = self.db.execute('''SELECT elapsed_seconds,packet FROM telemetry_packets
                WHERE session_id=? AND elapsed_seconds<=? ORDER BY elapsed_seconds DESC LIMIT 1''',
                (session_id, elapsed_seconds)).fetchone()
            after = self.db.execute('''SELECT elapsed_seconds,packet FROM telemetry_packets
                WHERE session_id=? AND elapsed_seconds>=? ORDER BY elapsed_seconds LIMIT 1''',
                (session_id, elapsed_seconds)).fetchone()
            row = min((entry for entry in (before, after) if entry is not None),
                      key=lambda entry: abs(entry[0] - elapsed_seconds), default=None)
        if row is None:
            return None
        sample = parse_packet(row[1])
        sample['elapsed_seconds'] = row[0]
        return sample


def listen(recorder, port, stop_event, bound_socket=None, forward_to=None):
    """Receive telemetry, optionally forwarding each datagram to ``(host, port)``.

    Forwarding uses the bound socket so packets retain the local receiver as
    their source. Invalid packets are still forwarded for transparent relays.
    """
    try:
        with bound_socket or socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            if recorder.batch_writes:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
            if bound_socket is None:
                sock.bind(('127.0.0.1', port))
            sock.settimeout(WRITE_INTERVAL if recorder.batch_writes else 0.5)
            while not stop_event.is_set():
                try:
                    payload, _ = sock.recvfrom(4096)
                    received_at = time.monotonic()
                    destination = forward_to() if callable(forward_to) else forward_to
                    if destination is not None:
                        try:
                            sock.sendto(payload, destination)
                            with recorder.lock:
                                recorder.forward_error = None
                        except OSError as exc:
                            with recorder.lock:
                                recorder.forward_error = str(exc)
                    try:
                        recorder.accept(payload, current=received_at)
                        if recorder.storage_error:
                            with recorder.lock:
                                recorder.storage_error = None
                    except (ValueError, TypeError, OverflowError):
                        continue
                    except sqlite3.Error as exc:
                        # Saving failed (disk full, database busy). Unsaved samples stay queued and are retried
                        # with the next packet, so keep listening instead of closing the port.
                        with recorder.lock:
                            recorder.storage_error = f'Could not save telemetry: {exc}'
                        continue
                except socket.timeout:
                    recorder.tick()
                    continue
    except (OSError, sqlite3.Error) as exc:
        with recorder.lock:
            recorder.receiver_error = str(exc)


def demo_packet(sample_index=0):
    """Create a valid synthetic FH6 packet for previewing recorder behavior."""
    import struct
    from telemetry import PACKET_SIZE

    packet = bytearray(PACKET_SIZE)
    struct.pack_into('<iI', packet, 0, 1, int(sample_index * 50) & 0xffffffff)
    struct.pack_into('<3f', packet, 8, 9000.0, 900.0, 4500.0)
    struct.pack_into('<24f', packet, 20, *([0.0] * 24))
    struct.pack_into('<5i', packet, 212, 123, 1, 700, 0, 6)
    struct.pack_into('<I', packet, 232, 0)
    struct.pack_into('<2f', packet, 236, 0.0, 0.0)
    struct.pack_into('<4f', packet, 244, float(sample_index), 0.0, 0.0, 30.0)
    struct.pack_into('<2f', packet, 260, 100000.0, 250.0)
    struct.pack_into('<4f', packet, 268, *([80.0] * 4))
    struct.pack_into('<3f', packet, 284, 0.0, 0.8, float(sample_index))
    struct.pack_into('<4f', packet, 296, 0.0, 0.0, 0.0, 0.0)
    struct.pack_into('<HBBBBBBb', packet, 312, 1, 1, 0, 0, 0, 0, 3, 0)
    return bytes(packet)


def run_demo(recorder, stop_event, interval=0.05):
    """Feed a moving synthetic drive until ``stop_event`` is set."""
    index = 0
    while not stop_event.is_set():
        recorder.accept(demo_packet(index))
        index += 1
        stop_event.wait(interval)


