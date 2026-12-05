"""Identify timed runs and compare their telemetry on the same route."""
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
import json
import math
from pathlib import Path
from statistics import mean


RACE_FIELDS = ('elapsed_seconds', 'position_x_m', 'position_z_m', 'speed_mps', 'race_position',
               'current_race_time_s', 'current_lap_s', 'last_lap_s', 'lap', 'distance_m',
               'throttle', 'brake', 'car_ordinal', 'rpm', 'steering',
               'tire_slip_ratio_front_left', 'tire_slip_ratio_front_right',
               'tire_slip_ratio_rear_left', 'tire_slip_ratio_rear_right')
POINTS = 121


@dataclass(frozen=True)
class Spot:
    x: float
    z: float
    t: float
    mph: float
    throttle: float
    brake: float
    rpm: float = 0
    steering: float = 0
    slip: float = 0


@dataclass(frozen=True)
class Run:
    session: str
    date: str
    car: int
    elapsed: float
    length: float
    path: tuple
    verdict: str

    @property
    def key(self):
        return f'{self.session}/{self.path[0].t:.3f}'

    @property
    def peak(self):
        return max(point.mph for point in self.path)


@dataclass(frozen=True)
class Corner:
    number: int
    start: int
    turn: int
    end: int
    delta: float
    apex_mph: float
    best_apex_mph: float
    exit_mph: float
    best_exit_mph: float
    brake_pct: float
    best_brake_pct: float


def distance(a, b):
    return math.hypot(b.x - a.x, b.z - a.z)


def matched_point(run, seconds):
    absolute = run.path[0].t + seconds
    index = min(len(run.path) - 1, max(0, bisect_right(run.path, absolute, key=lambda p: p.t) - 1))
    following = min(index + 1, len(run.path) - 1)
    a, b = run.path[index], run.path[following]
    ratio = max(0, min(1, (absolute - a.t) / (b.t - a.t))) if b.t > a.t else 0
    return index, following, ratio


def packet_spot(packet):
    return Spot(packet['position_x_m'], packet['position_z_m'], packet['elapsed_seconds'],
                packet['speed_mps'] * 2.2369362921, packet['throttle'] / 255, packet['brake'] / 255,
                packet.get('rpm', 0), packet.get('steering', 0) / 127,
                max(abs(packet.get(field, 0)) for field in RACE_FIELDS if field.startswith('tire_slip_ratio_')))


def build_run(session, points, verdict, elapsed=None, car=None):
    if len(points) < 5 or points[-1].t - points[0].t < 4:
        return None
    spots, progress = [points[0]], [0.0]
    for point in points[1:]:
        step = distance(spots[-1], point)
        if step >= 0.3:
            spots.append(point)
            progress.append(progress[-1] + step)
    length = progress[-1]
    if length < 75:
        return None
    path, right = [], 1
    for index in range(POINTS):
        target = length * index / (POINTS - 1)
        while progress[right] < target and right < len(spots) - 1:
            right += 1
        a, b = spots[right - 1], spots[right]
        weight = (target - progress[right - 1]) / (progress[right] - progress[right - 1])
        path.append(Spot(*(getattr(a, field) * (1 - weight) + getattr(b, field) * weight
                           for field in ('x', 'z', 't', 'mph', 'throttle', 'brake', 'rpm', 'steering', 'slip'))))
    return Run(session['id'], session['started_at'], car if car is not None else session['car_ordinal'],
               elapsed or points[-1].t - points[0].t, length, tuple(path), verdict)


def extract_runs(session, packets):
    """Use grid positions and running lap clocks to distinguish events from cruising."""
    chunks, current = [], []
    for packet in packets:
        during_event = packet['race_position'] > 0 or packet['current_lap_s'] > 0
        if current:
            previous = current[-1]
            gap = packet['elapsed_seconds'] - previous['elapsed_seconds']
            restarted = packet['current_race_time_s'] + 1.5 < previous['current_race_time_s']
            jumped = distance(packet_spot(previous), packet_spot(packet)) > 220
            if gap > 2.5 or restarted or jumped or not during_event:
                chunks.append((current, packet if not restarted and not jumped else None))
                current = []
        if during_event:
            current.append(packet)
    if current:
        chunks.append((current, None))

    for chunk, following in chunks:
        start = 0
        confirmed = False
        for index, (before, after) in enumerate(pairwise(chunk), 1):
            new_lap = after['lap'] > before['lap']
            final_lap = (after['last_lap_s'] > 0 and after['last_lap_s'] != before['last_lap_s']
                         and after['current_lap_s'] + 1 < before['current_lap_s'])
            if new_lap or final_lap:
                opening = chunk[start]
                if opening['current_lap_s'] <= 2.5 and after['last_lap_s'] > 0:
                    run = build_run(session, [packet_spot(p) for p in chunk[start:index+1]], 'Timed lap',
                                    elapsed=after['last_lap_s'], car=opening['car_ordinal'])
                    if run:
                        yield run
                confirmed = True
                start = index
        if not confirmed:
            driving = [packet for packet in chunk if packet['current_race_time_s'] > 0]
            if len(driving) < 5:
                continue
            finish = (following is not None and following['race_position'] == 0
                      and driving[-1]['distance_m'] > 100
                      and following['distance_m'] < 12
                      and distance(packet_spot(driving[-1]), packet_spot(following)) < 80)
            run = build_run(session, [packet_spot(p) for p in driving],
                            'Finish detected' if finish else 'Finish unconfirmed',
                            car=driving[0]['car_ordinal'])
            if run:
                yield run


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).with_name('fh6_tracks.json')
    try:
        return json.loads(path.read_text(encoding='utf-8'))['routes']
    except (OSError, ValueError, KeyError):
        return ()


def identify_course(run, routes=None):
    """Suggest a catalog name only when the start and both map dimensions agree."""
    routes = catalog() if routes is None else routes
    xs, zs = [p.x for p in run.path], [p.z for p in run.path]
    span = (max(xs) - min(xs), max(zs) - min(zs))
    loop = distance(run.path[0], run.path[-1]) < 100
    candidates = []
    for route in routes:
        dx = math.hypot(run.path[0].x - route['start'][0], run.path[0].z - route['start'][1])
        if dx > 95 or loop != (route['kind'] == 'circuit'):
            continue
        errors = [abs(measured - expected) / max(250, expected)
                  for measured, expected in zip(span, route['span'])]
        if max(errors) <= 0.20:
            candidates.append((dx / 95 + sum(errors) * 3, route['name']))
    candidates.sort()
    if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 0.25):
        return candidates[0][1]
    return None


def same_course(a, b):
    if abs(a.length - b.length) > max(a.length, b.length) * 0.16:
        return False
    separation = [distance(left, right) for left, right in zip(a.path, b.path)]
    return (separation[0] <= 100 and separation[-1] <= 100 and mean(separation) <= 45
            and sorted(separation)[int(len(separation) * 0.90)] <= 75)


def corner_comparison(attempt, reference):
    """Compare matched distance windows around bends on the reference line."""
    bends = []
    for index in range(4, POINTS - 4):
        a, b, c = (reference.path[index + offset] for offset in (-3, 0, 3))
        ab, bc = (b.x - a.x, b.z - a.z), (c.x - b.x, c.z - b.z)
        angle = abs(math.atan2(ab[0] * bc[1] - ab[1] * bc[0], ab[0] * bc[0] + ab[1] * bc[1]))
        if angle >= math.radians(25):
            bends.append((angle, index))
    selected = []
    for _, index in sorted(bends, reverse=True):
        if all(abs(index - existing) >= 7 for existing in selected):
            selected.append(index)
    results = []
    for number, index in enumerate(sorted(selected), 1):
        start, end = index - 3, index + 3
        a, b = attempt.path[start:end+1], reference.path[start:end+1]
        results.append(Corner(number, start, index, end,
                              (a[-1].t - a[0].t) - (b[-1].t - b[0].t),
                              min(p.mph for p in a), min(p.mph for p in b),
                              a[-1].mph, b[-1].mph,
                              100 * max(p.brake for p in a), 100 * max(p.brake for p in b)))
    return results


def sector_comparison(attempt, reference):
    points = (0, POINTS // 3, POINTS * 2 // 3, POINTS - 1)
    return [(first, last, (attempt.path[last].t - attempt.path[first].t)
             - (reference.path[last].t - reference.path[first].t)) for first, last in pairwise(points)]


def input_share(run):
    """Return shares of recorded time at full throttle, braking, and coasting."""
    gauges = [0.0, 0.0, 0.0]
    for a, b in pairwise(run.path):
        seconds = b.t - a.t
        throttle, brake = (a.throttle+b.throttle)/2, (a.brake+b.brake)/2
        if brake >= 0.05:
            gauges[1] += seconds
        elif throttle >= 0.95:
            gauges[0] += seconds
        elif throttle < 0.05:
            gauges[2] += seconds
    length = max(0.01, run.path[-1].t - run.path[0].t)
    return tuple(value / length for value in gauges)


class RaceHistory:
    def __init__(self, recorder):
        self.recorder = recorder
        self.index = {}
        with recorder.lock, recorder.db:
            recorder.db.execute('CREATE TABLE IF NOT EXISTS race_names (run TEXT PRIMARY KEY, name TEXT NOT NULL)')
            recorder.db.execute('CREATE TABLE IF NOT EXISTS race_manual (session TEXT PRIMARY KEY REFERENCES sessions(id))')

    def add_drive(self, session_id):
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('INSERT OR IGNORE INTO race_manual VALUES (?)', (session_id,))

    def rename(self, run, name):
        name = ' '.join(name.split())[:80]
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('INSERT OR REPLACE INTO race_names VALUES (?, ?)', (run.key, name))

    def groups(self, sessions):
        with self.recorder.lock:
            names = dict(self.recorder.db.execute('SELECT run, name FROM race_names'))
            manual = {row[0] for row in self.recorder.db.execute('SELECT session FROM race_manual')}
        groups, candidates = [], []
        for session in reversed(sessions):
            session_id = session['id']
            if session_id not in self.index:
                packets = self.recorder.telemetry_samples(session_id, fields=RACE_FIELDS)
                self.index[session_id] = list(extract_runs(session, packets))
            runs = self.index[session_id]
            if not runs and session['point_count'] >= 5:
                candidates.append(session)
            for run in runs:
                self._group(groups, run)
        for session in sorted(candidates, key=lambda item: item['id'] not in manual):
            if not groups and session['id'] not in manual:
                continue
            detail = self.recorder.detail(session['id'])
            if detail is None:
                continue
            points = [Spot(p['x'], p['z'], p['elapsed_seconds'], p['speed_mph'],
                           p['throttle'] / 255, p['brake'] / 255) for p in detail['points']]
            if any(distance(a, b) > 220 or b.t - a.t > 2.5 for a, b in pairwise(points)):
                continue
            run = build_run(session, points, 'Saved drive')
            if run and (session['id'] in manual or any(same_course(run, group[0]) for group in groups)):
                self._group(groups, run)
        return [(next((names[r.key] for r in group if names.get(r.key)), '') or identify_course(group[0])
                 or f'Route {number}', sorted(group, key=lambda r: (r.date, r.path[0].t), reverse=True))
                for number, group in enumerate(groups, 1)]

    @staticmethod
    def _group(groups, run):
        for group in groups:
            if same_course(group[0], run):
                group.append(run)
                return
        groups.append([run])
