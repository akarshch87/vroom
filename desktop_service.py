"""Local telemetry and media service used by the Electron window over stdio."""
import argparse
import base64
from dataclasses import asdict
import json
from pathlib import Path
import re
import struct
import sys
import threading

from analysis_tools import garage_summary, replay_summary, lap_summary
from garage import Garage
from instance import InstanceLock
from memories import Memories
from music import MusicMonitor
from phone_view import PhoneView
from race_export import export_ghost
from race_history import RaceHistory, corner_comparison, input_share, sector_comparison
from recorder import Recorder, listen
from replay_map import ReplayMap, validate_bounds
from spotify_link import Spotify
import startup
from video_library import VideoLibrary, find_ffmpeg


DRIVE_ID = re.compile(r'^[0-9a-f]{32}$')
WHEELS = ('front_left', 'front_right', 'rear_left', 'rear_right')
DETAIL_FIELDS = (
    'elapsed_seconds', 'speed_mps', 'rpm', 'rpm_max', 'power_w', 'torque_nm', 'boost_psi',
    'steering', 'clutch', 'handbrake', 'best_lap_s', 'lap', 'race_position',
    'acceleration_x_mps2', 'acceleration_z_mps2', 'current_lap_s',
) + tuple(f'{field}_{wheel}' for field in (
    'tire_temperature', 'tire_slip_ratio', 'tire_slip_angle', 'suspension_travel_m'
) for wheel in WHEELS)


def drive_id(value):
    if not isinstance(value, str) or not DRIVE_ID.fullmatch(value):
        raise ValueError('Choose a saved drive.')
    return value


class DesktopService:
    def __init__(self, directory, port):
        self.directory = directory
        self.recorder = Recorder(directory / 'drivebook.sqlite3', auto_record=True)
        self.memories = Memories(self.recorder)
        self.garage = Garage(self.recorder)
        self.history = RaceHistory(self.recorder)
        self.maps = ReplayMap(self.recorder)
        self.cancel = threading.Event()
        self.port = port
        self.forward_port = None
        self.ffmpeg = find_ffmpeg()
        self.video = VideoLibrary(directory / 'videos', ffmpeg_finder=lambda: self.ffmpeg)
        self.capture = None
        self.saving = False
        self.capture_task = None
        self.notice = None
        self.phone = None
        self.phone_url = None
        self.spotify = None
        self.connecting = False
        self.export = None
        self.monitor = MusicMonitor()
        self.monitor.start()
        self.receiver = threading.Thread(target=listen, args=(self.recorder, port, self.cancel),
                                         kwargs={'forward_to': self.forward_to}, daemon=True)
        self.receiver.start()
        self.maintenance = threading.Thread(target=self.maintain, daemon=True)
        self.maintenance.start()

    def forward_to(self):
        return ('127.0.0.1', self.forward_port) if self.forward_port else None

    def maintain(self):
        while not self.cancel.wait(0.25):
            self.recorder.record_music(self.monitor.snapshot())
            with self.recorder.lock:
                if self.capture and self.capture != self.recorder.session_id and not self.saving:
                    self.stop_video()

    def state(self):
        status = self.recorder.status(detailed=True)
        return dict(status, port=self.port, capture=self.capture, saving=self.saving,
                    ffmpeg=bool(self.ffmpeg), now_playing=self.monitor.snapshot(),
                    spotify='connecting' if self.connecting else 'connected' if self.spotify else 'disconnected',
                    notice=self.notice, phone_url=self.phone_url, forward_port=self.forward_port,
                    export=self.export)

    def completed(self):
        return [row for row in self.recorder.sessions() if row['ended_at']]

    def sessions(self):
        names = self.garage.names()
        return [dict(row, **self.memories.get(row['id']), car=names.get(str(row['car_ordinal'])),
                     video=row['id'] != self.capture and self.video.has_video(row['id']))
                for row in self.completed()]

    def detail(self, key):
        key = drive_id(key)
        detail = self.recorder.detail(key)
        if not detail:
            raise ValueError('Drive not found.')
        telemetry = self.recorder.telemetry_samples(key, fields=DETAIL_FIELDS)
        session = detail['session']
        path = self.video.clip_path(key) if self.capture != key else None
        offset = self.recorder.video_offset(key) if path else None
        return dict(detail, telemetry=telemetry, summary=replay_summary(detail['points'], telemetry),
                    laps=lap_summary(telemetry), **self.memories.get(key),
                    clip={'offset': self.video.estimate_start(path, session) if offset is None else offset,
                          'estimated': offset is None} if path else None)

    def record(self):
        if self.recorder.status()['recording']:
            with self.recorder.lock:
                if self.capture and not self.saving:
                    self.stop_video()
                return self.recorder.stop()
        if self.recorder.status()['receiver_error']:
            raise ValueError('Telemetry port is unavailable. Close the other recorder and reopen vroom.')
        self.recorder.start()
        return None

    def toggle_video(self):
        with self.recorder.lock:
            if self.saving:
                return
            if self.capture:
                self.stop_video()
                return
            if not self.ffmpeg:
                raise ValueError('Install FFmpeg to capture gameplay.')
            session = self.recorder.session_id
            created = session is None
            session = session or self.recorder.start()
            try:
                offset = self.recorder.capture_offset(session)
                self.video.start(session)
            except (OSError, ValueError, RuntimeError):
                if created:
                    self.recorder.stop(pause_auto=False)
                raise
            self.capture = session
            self.recorder.set_video_offset(session, offset)

    def stop_video(self):
        self.saving = True

        def finish():
            try:
                self.video.stop()
            except (OSError, RuntimeError) as error:
                self.notice = f'Video capture: {error}'
            finally:
                with self.recorder.lock:
                    self.capture = None
                    self.saving = False

        self.capture_task = threading.Thread(target=finish, daemon=True)
        self.capture_task.start()

    def race_groups(self):
        return self.history.groups(self.completed())

    def races(self):
        names = self.garage.names()
        return [{'id': attempts[-1].key, 'name': name,
                 'runs': [dict(asdict(run), key=run.key, peak=run.peak, car_name=names.get(str(run.car)),
                               inputs=input_share(run)) for run in attempts]}
                for name, attempts in self.race_groups()]

    def race_lookup(self):
        return {run.key: run for _, runs in self.race_groups() for run in runs}

    def compare(self, attempt, reference):
        runs = self.race_lookup()
        run, other = runs[attempt], runs[reference]
        return {'corners': [asdict(corner) for corner in corner_comparison(run, other)],
                'sectors': sector_comparison(run, other)}

    def start_export(self, path, title, attempt, reference):
        if self.export and self.export['state'] == 'running':
            raise ValueError('A ghost export is already running.')
        runs = self.race_lookup()
        run, other = runs[attempt], runs[reference]
        destination = Path(path)
        if destination.suffix.lower() != '.mp4':
            raise ValueError('Choose an MP4 file.')
        self.export = {'state': 'running'}

        def finish():
            try:
                export_ghost(destination, title, run, other, cancel=self.cancel)
                self.export = {'state': 'done', 'name': destination.name}
            except (OSError, ValueError, RuntimeError) as error:
                self.export = {'state': 'error', 'message': str(error)}

        threading.Thread(target=finish, daemon=True).start()

    def spotify_connect(self, client_id):
        if self.connecting:
            return
        spotify = Spotify(client_id)
        self.connecting = True
        self.notice = None

        def connect():
            try:
                spotify.connect()
                self.spotify = spotify
                self.monitor.fetch = spotify.now_playing
            except Exception as error:
                self.notice = f'Spotify: {error}'
            finally:
                self.connecting = False

        threading.Thread(target=connect, daemon=True).start()

    def phone_toggle(self):
        if self.phone:
            self.phone.close()
            self.phone = self.phone_url = None
        else:
            phone = PhoneView(self.recorder)
            self.phone_url = phone.start()
            self.phone = phone
        return self.phone_url

    def forward(self, port):
        if port is not None and (type(port) is not int or not 1 <= port <= 65535 or port == self.port):
            raise ValueError('Enter a different UDP port from 1 to 65535.')
        self.forward_port = port

    def start_with_windows(self, enabled=None):
        if enabled is not None:
            startup.set_enabled(self.directory, bool(enabled))
        return startup.enabled(self.directory)

    def custom_map(self):
        record = self.maps.load()
        if record:
            return {'src': 'data:image/png;base64,' + base64.b64encode(record[0]).decode('ascii'),
                    'bounds': record[1:]}

    def import_map(self, path, bounds):
        with Path(path).open('rb') as source:
            data = source.read(12 * 1024 * 1024 + 1)
        if (len(data) < 24 or len(data) > 12 * 1024 * 1024 or data[:8] != b'\x89PNG\r\n\x1a\n'
                or data[12:16] != b'IHDR'):
            raise ValueError('Choose a PNG up to 12 MB.')
        width, height = struct.unpack_from('>2I', data, 16)
        if not width or not height or width * height > 24_000_000:
            raise ValueError('Choose an image with at most 24 million pixels.')
        self.maps.save(data, validate_bounds(bounds))
        return self.custom_map()

    def dispatch(self, method, params):
        routes = {
            'state': self.state, 'sessions': self.sessions, 'drive': self.detail,
            'record': self.record, 'video': self.toggle_video, 'races': self.races, 'compare': self.compare,
            'telemetry': lambda key, seconds: self.recorder.telemetry_at(drive_id(key), float(seconds)),
            'memory': lambda key, changes: self.memories.save(drive_id(key), **changes),
            'sync': lambda key, seconds: self.recorder.set_video_offset(drive_id(key), float(seconds)),
            'garage': lambda: garage_summary(self.completed(), self.garage.names()),
            'carName': self.garage.rename, 'raceAdd': lambda key: self.history.add_drive(drive_id(key)),
            'raceName': lambda key, name: self.history.rename(self.race_lookup()[key], name),
            'raceExport': self.start_export, 'phone': self.phone_toggle, 'forward': self.forward,
            'map': self.custom_map, 'mapImport': self.import_map, 'mapClear': self.maps.clear,
            'spotify': self.spotify_connect,
            'startup': self.start_with_windows,
            'spotifyControl': lambda action: self.spotify.control(action) if self.spotify else None,
        }
        return routes[method](*params)

    def close(self):
        self.cancel.set()
        self.receiver.join(2)
        self.maintenance.join(2)
        if self.capture_task:
            self.capture_task.join(17)
        try:
            self.video.close()
        finally:
            if self.phone:
                self.phone.close()
            self.monitor.close()
            self.recorder.close()


def send(message):
    print(json.dumps(message, ensure_ascii=True, allow_nan=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', required=True, type=Path)
    parser.add_argument('--port', type=int, default=5301)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Choose a valid UDP port.')
    args.data_dir.mkdir(parents=True, exist_ok=True)
    lock = InstanceLock(args.data_dir / 'drivebook.lock')
    if not lock.acquire():
        send({'fatal': 'This drive library is open in another vroom window. Quit that window, then reopen vroom.'})
        return
    service = None
    try:
        service = DesktopService(args.data_dir, args.port)
        send({'ready': True})
        for line in sys.stdin:
            request = None
            try:
                request = json.loads(line)
                if request['method'] == 'quit':
                    break
                result = service.dispatch(request['method'], request.get('params', []))
                send({'id': request['id'], 'result': result})
            except Exception as error:
                send({'id': request.get('id') if isinstance(request, dict) else None,
                      'error': str(error) or error.__class__.__name__})
    finally:
        try:
            if service:
                service.close()
        finally:
            lock.close()


if __name__ == '__main__':
    main()
