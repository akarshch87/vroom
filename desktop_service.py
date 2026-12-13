"""Local telemetry and media service used by the Electron window over stdio."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
import json
import math
from pathlib import Path
import re
import sqlite3
import struct
import sys
import threading
import time

from analysis_tools import garage_summary, lap_summary
from garage import Garage
from instance import InstanceLock
from library import Backups, prepare as prepare_library
from memories import Memories
from music import MusicMonitor
from phone_view import PhoneView
from engineer_ai import EngineerAI
from race_engineer import IDEAL, Engineer, unknown_groups
from race_export import export_ghost
from race_history import RaceHistory, compatible_references, corner_comparison, input_share, sector_comparison
from recorder import Recorder, listen
from recording_storage import RecordingStorage
from replay_map import ReplayMap, validate_bounds
from spotify_link import Spotify
import startup
from video_library import VideoLibrary, find_ffmpeg


DRIVE_ID = re.compile(r'^[0-9a-f]{32}$')
OVERVIEW_SAMPLES = 60000
ENGINEER_METHODS = frozenset(('raceEngineer', 'raceOverview'))
# Language model calls can take many seconds. They get their own thread so reviews stay responsive,
# and neither thread touches UDP ingestion, which runs on the recorder's receiver thread.
AI_METHODS = frozenset(('raceEngineerAsk', 'engineerAi', 'engineerAiSet'))
OUTPUT_LOCK = threading.Lock()
MAX_REPLAY_WINDOW = 100
WHEELS = ('front_left', 'front_right', 'rear_left', 'rear_right')
DETAIL_FIELDS = (
    'elapsed_seconds', 'speed_mps', 'rpm', 'rpm_max', 'power_w', 'torque_nm', 'boost_psi',
    'steering', 'throttle', 'brake', 'gear', 'clutch', 'handbrake', 'best_lap_s', 'lap', 'race_position',
    'acceleration_x_mps2', 'acceleration_z_mps2', 'current_lap_s', 'current_race_time_s',
) + tuple(f'{field}_{wheel}' for field in (
    'tire_temperature', 'tire_slip_ratio', 'tire_slip_angle', 'tire_combined_slip', 'suspension_travel_m'
) for wheel in WHEELS)


def drive_id(value):
    if not isinstance(value, str) or not DRIVE_ID.fullmatch(value):
        raise ValueError('Choose a saved drive.')
    return value


class DesktopService:
    def __init__(self, directory, port, home=None):
        self.directory = directory
        # The folder vroom.exe lives in. It differs from the library once the library moved out of the code folder.
        self.home = home or directory
        self.backups = Backups(directory)
        self.next_backup_check = 0
        self.leftovers_checked = False
        self.recorder = Recorder(directory / 'drivebook.sqlite3', interval=0, auto_record=True, batch_writes=True)
        self.recorder.keep_alive = lambda: self.capture is not None
        self.memories = Memories(self.recorder)
        self.garage = Garage(self.recorder)
        self.history = RaceHistory(self.recorder, directory / 'race-engineer.sqlite3')
        self.overviews = {}
        self.overview_lock = threading.Lock()
        self.engineer = Engineer(directory)
        self.engineer_ai = EngineerAI(directory)
        self.review_lock = threading.Lock()
        self.last_review = None
        self.maps = ReplayMap(self.recorder)
        self.cancel = threading.Event()
        self.port = port
        self.forward_port = None
        self.ffmpeg = find_ffmpeg()
        self.recording_storage = RecordingStorage(directory)
        self.video = VideoLibrary(directory / 'videos', ffmpeg_finder=lambda: self.ffmpeg,
                                  storage=self.recording_storage)
        self.capture = None
        self.capture_origin = None
        self.saving = False
        self.capture_task = None
        self.archive_state = None
        self.archive_task = None
        self.retry_archive_at = 0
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
            # One failed step (a locked database, a missing Drive folder) must not stop the others for good.
            try:
                self.maintain_once()
            except Exception as error:  # noqa: BLE001 - keep the loop alive and say what happened.
                self.notice = f'Background task failed: {error}'

    def maintain_once(self):
        self.recorder.record_music(self.monitor.snapshot())
        if not self.leftovers_checked:
            self.leftovers_checked = True
            self.recover_videos()
        with self.recorder.lock:
            if self.capture and not self.saving and (
                    self.capture != self.recorder.session_id or not self.video.is_recording):
                self.stop_video()
        if time.monotonic() >= self.retry_archive_at:
            self.retry_archive_at = time.monotonic() + 20
            self.archive_recordings(manual=False)
        if time.monotonic() >= self.next_backup_check:
            self.next_backup_check = time.monotonic() + 600
            self.backups.start_if_due()

    def recover_videos(self):
        """Repair videos that were cut off when vroom or Windows stopped mid-recording, and attach them to their drives."""
        sessions = {row['id']: row for row in self.completed()}
        repaired = 0
        for session_id, staging, created in self.video.leftovers():
            session = sessions.get(session_id)
            if session is None or session_id == self.capture:
                continue  # Its drive was deleted, or it's still recording: leave the file alone.
            path = self.video.directory / f'{session_id}.mp4'
            if not self.video.finalize(staging, path):
                continue
            try:
                offset = created - datetime.fromisoformat(session['started_at']).timestamp()
                offset = min(max(0.0, offset), session['duration_seconds'])
            except (ValueError, TypeError, OverflowError):
                offset = 0.0
            self.recorder.set_video_offset(session_id, offset)
            if self.recording_storage.automatic:
                self.recording_storage.queue(path)
            repaired += 1
        if repaired:
            self.notice = f'Recovered {repaired} video{"s" if repaired > 1 else ""} cut off by a crash'

    def state(self):
        with self.recorder.lock:
            status = self.recorder.status(detailed=True)
            session, saving = self.capture, self.saving
            capture = self.video.capture_info(session) if session and not saving else None
        return dict(status, port=self.port, capture=session, saving=saving,
                    capture_profile=capture.profile if capture else None,
                    capture_fps=round(capture.frames / capture.duration, 1)
                    if capture and capture.duration and capture.duration >= 1 else None,
                    ffmpeg=bool(self.ffmpeg), now_playing=self.monitor.snapshot(),
                    spotify='connecting' if self.connecting else 'connected' if self.spotify else 'disconnected',
                    notice=self.notice, phone_url=self.phone_url, forward_port=self.forward_port,
                    export=self.export, archive=self.archive_state)

    def completed(self):
        return self.recorder.sessions(completed_only=True)

    def sessions(self):
        names = self.garage.names()
        return [dict(row, **self.memories.get(row['id']), car=names.get(str(row['car_ordinal'])),
                     video=row['id'] != self.capture and self.video.has_video(row['id']))
                for row in self.completed()]

    def detail(self, key, *, max_samples=None):
        key = drive_id(key)
        detail = self.recorder.detail(key, max_points=max_samples)
        if not detail:
            raise ValueError('Drive not found.')
        telemetry = self.recorder.telemetry_samples(key, fields=DETAIL_FIELDS, max_samples=max_samples)
        session = detail['session']
        path = self.video.clip_path(key) if self.capture != key else None
        offset, duration = (self.recorder.video_span(key) if path else None) or (None, None)
        windowed = max_samples is not None and session['point_count'] > max_samples
        fields = ('elapsed_seconds', 'lap', 'current_lap_s', 'best_lap_s', 'speed_mps', 'power_w')
        all_samples = self.recorder.iter_telemetry_samples(key, fields) if windowed else telemetry
        peak_watts = 0.0
        best_lap = None

        def observations():
            nonlocal peak_watts, best_lap
            for sample in all_samples:
                peak_watts = max(peak_watts, sample['power_w'])
                best = sample['best_lap_s']
                if best > 0 and (best_lap is None or best < best_lap):
                    best_lap = best
                yield sample

        laps = lap_summary(observations())
        summary = dict(average_mph=session['average_mph'], best_lap_s=best_lap,
                       peak_hp=peak_watts / 745.699872 if peak_watts > 0 else None)
        return dict(detail, telemetry=telemetry, detail_windowed=windowed, summary=summary,
                    laps=laps, moments=self.history.moments(session), **self.memories.get(key),
                    clip={'offset': self.video.estimated_start(path, session) if offset is None else offset,
                          'estimated': offset is None, 'duration': duration} if path else None)

    def packed_drive(self, key):
        return self.pack_replay(self.detail(key, max_samples=OVERVIEW_SAMPLES))

    def replay_window(self, key, start, end):
        key = drive_id(key)
        if not all(type(value) in (int, float) and math.isfinite(value) for value in (start, end)) or not 0 <= start < end <= start + MAX_REPLAY_WINDOW:
            raise ValueError('Choose a valid replay window.')
        bounds = (start, end)
        return self.pack_replay(dict(start=start, end=end, points=self.recorder.route_points(key, bounds=bounds),
                                    telemetry=self.recorder.telemetry_samples(key, fields=DETAIL_FIELDS, bounds=bounds)))

    @staticmethod
    def pack_replay(detail):
        # The field names would otherwise repeat for every sample of a long drive.
        for name in ('telemetry', 'points'):
            records = detail[name]
            fields = list(records[0]) if records else []
            detail[name] = {'fields': fields, 'rows': [[record[field] for field in fields] for record in records]}
        return detail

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
            origin = self.recorder.session_origin(session)
        try:
            self.video.start(session)
        except (OSError, ValueError, RuntimeError):
            with self.recorder.lock:
                if created and self.recorder.session_id == session:
                    self.recorder.stop(pause_auto=False)
            raise
        with self.recorder.lock:
            info = self.video.capture_info(session)
            self.capture = session
            self.capture_origin = origin
            self.notice = f'{info.profile} · {info.target_fps} fps target'

    def stop_video(self):
        if not self.capture or self.saving:
            return
        session, origin = self.capture, self.capture_origin
        self.saving = True

        def finish():
            queued = False
            try:
                path = self.video.stop()
                info = self.video.capture_info(session)
                self.recorder.set_video_capture(session, origin, info)
                if self.recording_storage.automatic:
                    self.recording_storage.queue(path)
                    queued = True
                rate = f' · {info.frames / info.duration:.1f} fps' if info.duration else ''
                self.notice = self.video.problem or f'Video saved{rate}'
            except (OSError, RuntimeError, sqlite3.Error) as error:
                self.notice = str(error)
            finally:
                with self.recorder.lock:
                    self.capture = None
                    self.capture_origin = None
                    self.saving = False
                    if queued:
                        self.retry_archive_at = 0

        self.capture_task = threading.Thread(target=finish, daemon=True)
        self.capture_task.start()

    def race_clip_span(self, session):
        key = session['id']
        path = self.video.clip_path(key) if self.capture != key else None
        if path:
            span = self.recorder.video_span(key)
            return span if span is not None else (self.video.estimated_start(path, session), None)
        return None

    @staticmethod
    def race_candidate(run):
        return dict(key=run.key, race_id=run.race_id, start_seconds=run.start_seconds, end_seconds=run.end_seconds,
                    started_at=run.started_at, ended_at=run.ended_at, status=run.status)

    def race_groups(self, sessions):
        unknown = []
        groups = self.history.named_groups(sessions, unknown=unknown)
        return dict(groups, **unknown_groups(unknown))

    def races(self):
        sessions = self.completed()
        groups = self.race_groups(sessions)
        tracked = {run.session for runs in groups.values() for run in runs}
        clips = {session['id']: self.race_clip_span(session) for session in sessions if session['id'] in tracked}
        car_names = self.garage.names()

        def serialize(run, number):
            span = clips[run.session]
            video = span is not None and span[0] <= run.end_seconds and (
                span[1] is None or run.start_seconds <= span[0] + span[1])
            return dict(self.race_candidate(run), session=run.session, date=run.date, car=run.car,
                        car_name=car_names.get(str(run.car)), number=number, video=video, telemetry=True,
                        performance_index=run.performance_index, car_class=run.car_class,
                        elapsed=run.elapsed, length=run.length, verdict=run.verdict, peak=run.peak,
                        comparable=run.comparable, inputs=input_share(run), path=[asdict(point) for point in run.path])

        names = {route['id']: route['name'] for route in self.history.routes()}
        return [dict(id=key, name=names.get(key, f'Recorded course · {runs[-1].started_at[:10]} · {runs[-1].length / 1000:.1f} km'),
                     runs=[serialize(run, len(runs) - i) for i, run in enumerate(runs)])
                for key, runs in groups.items()]

    def _race_candidates(self, key):
        key = drive_id(key)
        session = next((session for session in self.completed() if session['id'] == key), None)
        if session is None:
            raise ValueError('Choose a saved drive.')
        return self.history.candidates(session)

    def race_candidates(self, key):
        return [self.race_candidate(run) for run in self._race_candidates(key)]

    def race_lap_references(self):
        car_names = self.garage.names()
        return [dict(car=run.car, car_name=car_names.get(str(run.car)), elapsed=run.elapsed,
                     path=[dict(x=point.x, z=point.z, t=point.t) for point in run.path])
                for run in self.history.laps(self.completed())]

    def race_name(self, key, route_id):
        if not isinstance(key, str):
            raise ValueError('Choose a detected race attempt.')
        run = next((run for run in self._race_candidates(key.split('/', 1)[0]) if run.key == key), None)
        if run is None:
            raise ValueError('Choose a detected race attempt.')
        self.history.rename(run, route_id)
        return dict(key=key, race_id=route_id)

    def race_references(self, attempt):
        for group in self.race_groups(self.completed()).values():
            run = next((item for item in group if item.key == attempt), None)
            if run and not run.comparable and run.race_id:
                # A restart has no finish of its own, but the finished attempts on the same
                # course still map it, so the corners it reached can be compared.
                return run, [item for item in group if item.comparable and item.key != run.key]
            if run:
                return run, compatible_references(run, group)
        return None, []

    def race_engineer(self, attempt, reference=None, scope='car'):
        if scope not in ('car', 'class', 'all'):
            raise ValueError('Choose car, class, or all vehicles.')
        run, alternatives = self.race_references(attempt)
        if run is None:
            raise ValueError('Choose a recorded race.')
        if reference is not None and reference != IDEAL and all(item.key != reference for item in alternatives):
            raise ValueError('Choose a compatible recorded attempt.')
        train = self.recorder.session_id is None
        key = (run, tuple(alternatives), reference, scope, train)
        with self.review_lock:
            if self.last_review is None or self.last_review[0] != key:
                self.last_review = key, self.engineer.review(run, alternatives, reference, scope, allow_training=train)
            return self.last_review[1]

    def race_overview(self, attempt):
        """Every finish and restart on the course of this attempt, for the race overview."""
        for group in self.race_groups(self.completed()).values():
            run = next((item for item in group if item.key == attempt), None)
            if run is None:
                continue
            if not run.race_id:
                return dict(status='This attempt isn\'t matched to a course yet.')
            peers = [item for item in group if item.comparable or (item.status == 'restarted' and item.race_id)]
            # Only worked out again when an attempt on this course is added, removed or changes.
            key = (run.race_id, tuple(sorted((item.key, item.status, item.end_seconds, item.comparable) for item in peers)))
            # vroomie's thread and the screens' thread both ask for this: one works it out, the other waits for it.
            with self.overview_lock:
                if key not in self.overviews:
                    if len(self.overviews) > 8:
                        self.overviews.clear()
                    self.overviews[key] = self.engineer.overview(peers)
                return self.overviews[key]
        raise ValueError('Choose a recorded race.')

    def race_engineer_ask(self, attempt, reference, scope, question, history=None, view=None):
        # vroomie gets the view the driver is looking at: All runs (every run on the course) or One run (this run vs its ghost).
        review = self.race_engineer(attempt, reference, scope)
        if not review.get('status'):
            overview = self.race_overview(attempt)
            review = dict(review, view='all' if view == 'all' else 'one', overview=None if overview.get('status') else overview)
        return self.engineer_ai.ask(review, question, history or [])

    def comparison_pair(self, attempt, reference):
        run, alternatives = self.race_references(attempt)
        other = next((item for item in alternatives if item.key == reference), None)
        if other is None:
            raise ValueError('Choose two finished attempts with matching routes.')
        return run, other

    def compare(self, attempt, reference):
        run, other = self.comparison_pair(attempt, reference)
        fields = ('elapsed_seconds', 'brake', 'throttle')
        attempt_samples = self.recorder.telemetry_samples(run.session, fields=fields)
        reference_samples = attempt_samples if run.session == other.session else self.recorder.telemetry_samples(other.session, fields=fields)
        return {'corners': [asdict(corner) for corner in corner_comparison(run, other, attempt_samples, reference_samples)],
                'sectors': sector_comparison(run, other)}

    def start_export(self, path, title, attempt, reference):
        if self.export and self.export['state'] == 'running':
            raise ValueError('A ghost export is already running.')
        run, other = self.comparison_pair(attempt, reference)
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
            startup.set_enabled(self.home, bool(enabled))
        return startup.enabled(self.home)

    def custom_map(self):
        record = self.maps.load()
        if record:
            return {'src': 'data:image/png;base64,' + base64.b64encode(record[0]).decode('ascii'),
                    'bounds': record[1:]}

    def set_recording_storage(self, folder):
        with self.recorder.lock:
            if self.capture or self.saving:
                raise ValueError('Wait for the video to finish saving before changing where recordings go.')
            if self.archive_task and self.archive_task.is_alive():
                raise ValueError('Wait for existing recordings to finish archiving before changing the folder.')
            return self.recording_storage.select(folder)

    def configure_recording_storage(self, remote, automatic):
        with self.recorder.lock:
            if self.capture or self.saving or self.archive_task and self.archive_task.is_alive():
                raise ValueError('Wait for recording or syncing to finish before changing storage settings.')
            return self.recording_storage.configure(remote, automatic)

    def archive_recordings(self, manual=True):
        with self.recorder.lock:
            if self.cancel.is_set() or self.archive_task and self.archive_task.is_alive():
                return
            storage = self.recording_storage
            if not storage.destination or not storage.remote or not storage.destination.is_dir():
                if manual:
                    raise ValueError('Choose a reachable Drive folder and configure verification first.')
                return
            folder = self.directory / 'videos'
            if not manual and not any(storage.queued(path) for path in folder.glob('*.mp4')):
                return
            self.archive_state = {'state': 'running', 'phase': 'queued', 'total': 0, 'done': 0, 'archived': 0}
            self.archive_task = threading.Thread(target=self.transfer_recordings, args=(manual, folder), daemon=True)
            self.archive_task.start()

    def transfer_recordings(self, manual, folder):
        storage = self.recording_storage
        done = archived = waiting = total = 0
        last_error = None
        try:
            sessions = {row['id']: row for row in self.completed()}
            pending = [path for path in sorted(folder.glob('*.mp4')) if DRIVE_ID.fullmatch(path.stem)
                       and path.stem != self.capture and (path.stem in sessions if manual else storage.queued(path))]
            total = len(pending)
            if manual:
                for path in pending:
                    storage.queue(path)
            for path in pending:
                if self.cancel.is_set():
                    return
                key = path.stem

                def progress(phase, transferred, size):
                    self.archive_state = dict(state='running', phase=phase, total=total, done=done,
                                              archived=archived, transferred=transferred, size=size)

                try:
                    estimated = None
                    if key in sessions and self.recorder.video_offset(key) is None:
                        estimated = self.video.estimate_start(path, sessions[key])
                    result = self.video.archive(key, path, estimated_offset=estimated, cancel=self.cancel, progress=progress)
                    archived += result is not None
                    waiting += result is None
                except (OSError, RuntimeError, sqlite3.Error) as error:
                    last_error = str(error)
                done += 1
        except (OSError, sqlite3.Error) as error:
            last_error = str(error)
        finally:
            self.retry_archive_at = time.monotonic() + 20
            self.archive_state = dict(state='done', total=total, done=done, archived=archived, waiting=waiting,
                                      message=last_error)

    def delete_drive(self, key):
        """Permanently delete a saved drive and its video. The window asks for confirmation first."""
        key = drive_id(key)
        with self.recorder.lock:
            if key == self.recorder.session_id or key == self.capture:
                raise ValueError('This drive is still recording. Stop it before deleting.')
            if self.archive_task and self.archive_task.is_alive():
                raise ValueError('Videos are uploading. Try again when that finishes.')
            # The video goes first: if Windows has it open, nothing else is removed and you can retry.
            self.video.delete(key)
            self.recorder.delete_session(key)
        self.history.forget(key)
        self.overviews.clear()
        with self.review_lock:
            self.last_review = None
            self.engineer.forget(key)
        return True

    def clip_directory(self, key):
        key = drive_id(key)
        path = self.video.clip_path(key) if self.capture != key else None
        return str(path.parent) if path else None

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
            'state': self.state, 'sessions': self.sessions, 'drive': self.detail, 'drivePacked': self.packed_drive, 'driveWindow': self.replay_window,
            'record': self.record, 'video': self.toggle_video, 'races': self.races, 'compare': self.compare,
            'raceEngineer': self.race_engineer, 'raceOverview': self.race_overview, 'raceEngineerAsk': self.race_engineer_ask,
            'engineerAi': lambda refresh=False: self.engineer_ai.status(bool(refresh)),
            'engineerAiSet': self.engineer_ai.save,
            'telemetry': lambda key, seconds: self.recorder.telemetry_at(drive_id(key), float(seconds)),
            'memory': lambda key, changes: self.memories.save(drive_id(key), **changes),
            'sync': lambda key, seconds: self.recorder.set_video_offset(drive_id(key), float(seconds)),
            'garage': lambda: garage_summary(self.completed(), self.garage.names()),
            'carName': self.garage.rename, 'raceCatalog': self.history.routes,
            'raceName': self.race_name, 'raceCandidates': self.race_candidates,
            'raceLapReferences': self.race_lap_references,
            'raceReferences': lambda key: [run.key for run in self.race_references(key)[1]],
            'historicalTimes': self.history.historical_times, 'saveHistoricalTime': self.history.save_historical_time,
            'raceExport': self.start_export, 'phone': self.phone_toggle, 'forward': self.forward,
            'phoneUrl': lambda: self.phone_url,
            'map': self.custom_map, 'mapImport': self.import_map, 'mapClear': self.maps.clear,
            'spotify': self.spotify_connect,
            'startup': self.start_with_windows,
            'recordingStorage': self.recording_storage.status, 'recordingStorageSet': self.set_recording_storage,
            'configureRecordingStorage': self.configure_recording_storage,
            'clipDirectory': self.clip_directory, 'archiveRecordings': self.archive_recordings,
            'deleteDrive': self.delete_drive,
            'spotifyControl': lambda action: self.spotify.control(action) if self.spotify else None,
        }
        return routes[method](*params)

    def close(self):
        self.cancel.set()
        if self.archive_task:
            self.archive_task.join(1)
        self.receiver.join(2)
        self.maintenance.join(2)
        with self.recorder.lock:
            self.stop_video()
        if self.capture_task:
            self.capture_task.join(19)
        try:
            self.video.close()
        finally:
            if self.phone:
                self.phone.close()
            self.monitor.close()
            self.recorder.close()


def send(message):
    wire = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    with OUTPUT_LOCK:
        print(wire, flush=True)


def reply(service, request):
    try:
        result = service.dispatch(request['method'], request.get('params', []))
        send({'id': request['id'], 'result': result})
    except Exception as error:
        send({'id': request.get('id'), 'error': str(error) or error.__class__.__name__})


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
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='race-engineer')
    ai_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='race-engineer-ai')
    try:
        try:
            library = prepare_library(args.data_dir)
        except (OSError, sqlite3.Error) as error:
            send({'fatal': f'vroom could not move your drive library ({error}). Nothing was deleted. Your drives are still in {args.data_dir}.'})
            return
        service = DesktopService(library, args.port, home=args.data_dir)
        send({'ready': True})
        for line in sys.stdin:
            request = None
            try:
                request = json.loads(line)
                if request['method'] == 'quit':
                    break
                if request['method'] in ENGINEER_METHODS:
                    worker.submit(reply, service, request)
                elif request['method'] in AI_METHODS:
                    ai_worker.submit(reply, service, request)
                else:
                    reply(service, request)
            except Exception as error:
                send({'id': request.get('id') if isinstance(request, dict) else None,
                      'error': str(error) or error.__class__.__name__})
    finally:
        try:
            ai_worker.shutdown(wait=False, cancel_futures=True)
            worker.shutdown(wait=True, cancel_futures=True)
            if service:
                service.close()
        finally:
            lock.close()


if __name__ == '__main__':
    main()
