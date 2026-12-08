"""Identify official race attempts and compare their recorded telemetry."""
from bisect import bisect_left, bisect_right
from contextlib import closing
from dataclasses import dataclass, replace
import sqlite3
from datetime import date, datetime, timedelta
from functools import lru_cache
from itertools import pairwise
import json
import math
from pathlib import Path
from statistics import mean


RACE_FIELDS = ('elapsed_seconds', 'position_x_m', 'position_z_m', 'speed_mps', 'race_position',
               'current_race_time_s', 'current_lap_s', 'last_lap_s', 'lap', 'distance_m',
               'throttle', 'brake', 'car_ordinal', 'rpm', 'steering', 'car_class', 'car_performance_index',
               'tire_slip_ratio_front_left', 'tire_slip_ratio_front_right',
               'tire_slip_ratio_rear_left', 'tire_slip_ratio_rear_right')
POINTS = 121
GRID_RADIUS = 45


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
    race_time: float | None = None


@dataclass(frozen=True)
class Run:
    session: str
    date: str
    car: int
    elapsed: float
    length: float
    path: tuple
    verdict: str
    start_seconds: float = 0
    end_seconds: float = 0
    started_at: str = ''
    ended_at: str = ''
    status: str = 'incomplete'
    race_id: str | None = None
    comparable: bool = False
    first_timed_sample: float | None = None
    start_seen: bool = False
    finish_transition: bool = False
    car_class: int | None = None
    performance_index: int | None = None

    @property
    def key(self):
        timestamp = self.first_timed_sample if self.first_timed_sample is not None else self.start_seconds
        return f'{self.session}/{timestamp:.3f}'

    @property
    def peak(self):
        return max((point.mph for point in self.path), default=0)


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
    brake_delta_m: float | None = None
    throttle_delta_m: float | None = None


def distance(a, b):
    return math.hypot(b.x - a.x, b.z - a.z)


def clock(spot):
    return spot.t if spot.race_time is None else spot.race_time


def matched_point(run, seconds):
    absolute = clock(run.path[0]) + seconds
    index = min(len(run.path) - 1, max(0, bisect_right(run.path, absolute, key=clock) - 1))
    following = min(index + 1, len(run.path) - 1)
    a, b = clock(run.path[index]), clock(run.path[following])
    ratio = max(0, min(1, (absolute - a) / (b - a))) if b > a else 0
    return index, following, ratio


def packet_spot(packet, race_time=None):
    return Spot(packet['position_x_m'], packet['position_z_m'], packet['elapsed_seconds'],
                packet['speed_mps'] * 2.2369362921, packet['throttle'] / 255, packet['brake'] / 255,
                packet.get('rpm', 0), packet.get('steering', 0) / 127,
                max(abs(packet.get(field, 0)) for field in RACE_FIELDS if field.startswith('tire_slip_ratio_')),
                race_time)


def build_run(session, points, verdict, elapsed=None, car=None, *, short=False):
    if not points or (not short and (len(points) < 5 or points[-1].t - points[0].t < 4)):
        return None
    spots, progress = [points[0]], [0.0]
    for point in points[1:]:
        step = distance(spots[-1], point)
        if step >= 0.3:
            spots.append(point)
            progress.append(progress[-1] + step)
    length = progress[-1]
    if length < 75 and not short:
        return None
    path = spots
    if length >= 75:
        path, right = [], 1
        for index in range(POINTS):
            target = length * index / (POINTS - 1)
            while progress[right] < target and right < len(spots) - 1:
                right += 1
            a, b = spots[right - 1], spots[right]
            weight = (target - progress[right - 1]) / (progress[right] - progress[right - 1])
            path.append(Spot(*(getattr(a, field) * (1 - weight) + getattr(b, field) * weight
                               for field in ('x', 'z', 't', 'mph', 'throttle', 'brake', 'rpm', 'steering', 'slip')),
                             race_time=clock(a) * (1 - weight) + clock(b) * weight
                             if a.race_time is not None else None))
        path[-1] = points[-1]
    return Run(session['id'], session['started_at'], car if car is not None else session['car_ordinal'],
               elapsed if elapsed is not None else points[-1].t - points[0].t,
               length, tuple(path), verdict, points[0].t, points[-1].t)


def packet_distance(a, b):
    return math.hypot(a['position_x_m'] - b['position_x_m'], a['position_z_m'] - b['position_z_m'])


def event_chunks(packets):
    current = []
    for packet in packets:
        # The general race clock also runs in free roam.
        during_event = packet['race_position'] > 0 or packet['current_lap_s'] > 0
        if current:
            previous = current[-1]
            first = current[0]
            timer = packet['current_race_time_s']
            drop = previous['current_race_time_s'] - timer
            at_grid = packet_distance(first, packet) <= GRID_RADIUS
            same_car = packet['car_ordinal'] == previous['car_ordinal']
            reset = during_event and timer <= 1.5 and (
                drop > 1.5 or (at_grid and timer <= 0.05 and drop > 0.1))
            # A resumed race can have many seconds without a packet. Clock resets at the
            # starting grid mark restarts without splitting pauses or normal lap changes.
            if not during_event or reset or not same_car:
                restarted = reset and at_grid and same_car and first['current_race_time_s'] <= 2.5
                yield current, packet, restarted
                current = []
        if during_event:
            current.append(packet)
    if current:
        yield current, None, False


def drive_time(session, seconds):
    return (datetime.fromisoformat(session['started_at']) + timedelta(seconds=seconds)).isoformat()


def results_screen(chunk, first_timed):
    """Return the index of the last racing packet when a chunk ends on the results screen.

    Crossing the line raises the lap counter and posts the final lap time while the lap
    timer stops at zero; the race clock keeps running until "race again" resets it at
    the grid. A mid-race restart never shows that stopped timer with a new lap count.
    """
    closing = chunk[-1]
    if not (closing['last_lap_s'] > 0 and closing['current_lap_s'] <= 0.05
            and closing['lap'] > chunk[first_timed]['lap']):
        return None
    index = len(chunk) - 1
    while index > first_timed and chunk[index]['lap'] == closing['lap'] and chunk[index]['current_lap_s'] <= 0.05:
        index -= 1
    last = chunk[index]
    if index <= first_timed or last['lap'] >= closing['lap']:
        return None
    if closing['current_race_time_s'] + 0.1 < last['current_race_time_s'] - last['current_lap_s'] + closing['last_lap_s']:
        return None
    return index


def extract_runs(session, packets):
    """Return one attempt per observed race clock cycle, including partial restarts."""
    for chunk, following, restarted in event_chunks(packets):
        first_timed = next((i for i, p in enumerate(chunk) if p['current_race_time_s'] > 0), None)
        if first_timed is None:
            continue
        finished_at = results_screen(chunk, first_timed)
        finish_clock = None
        if finished_at is not None:
            # Drop the results-screen packets: the attempt ends at the line, not at the reset.
            last, results = chunk[finished_at], chunk[-1]
            finish_clock = last['current_race_time_s'] - last['current_lap_s'] + results['last_lap_s']
            chunk, restarted = chunk[:finished_at + 1], False
        opening, closing = chunk[first_timed], chunk[-1]
        start = opening['elapsed_seconds']
        first_clock = opening['current_race_time_s']
        start_seen = first_timed != 0 or first_clock <= 0.5
        if start_seen:
            # Reconstruct race-clock zero only within the observed start sample interval.
            lower = chunk[first_timed - 1]['elapsed_seconds'] if first_timed else max(0, start - 0.5)
            start = max(lower, start - first_clock)
        elapsed = 0.0
        points = []
        if first_timed:
            points.append(replace(packet_spot(chunk[first_timed - 1], 0), t=start))
        elif start_seen and first_clock > 0:
            points.append(replace(packet_spot(opening, 0), t=start))
        for packet in chunk[first_timed:]:
            elapsed = max(elapsed, packet['current_race_time_s'] - (0 if start_seen else first_clock))
            points.append(packet_spot(packet, elapsed))
        if finish_clock is not None:
            elapsed = max(elapsed, finish_clock - (0 if start_seen else first_clock))
        finish_transition = finish_clock is not None or (
            not restarted and following is not None and following['race_position'] == 0
            and following['current_lap_s'] == 0 and closing['distance_m'] > 100
            and following['distance_m'] < 12 and packet_distance(closing, following) < 80)
        verdict = 'Restarted' if restarted else 'Finish unconfirmed'
        run = build_run(session, points, verdict, elapsed=elapsed, car=opening['car_ordinal'], short=True)
        end = closing['elapsed_seconds']
        yield replace(run, start_seconds=start, end_seconds=end, started_at=drive_time(session, start),
                      ended_at=drive_time(session, end), date=drive_time(session, start),
                      status='restarted' if restarted else 'incomplete', start_seen=start_seen,
                      finish_transition=finish_transition, first_timed_sample=opening['elapsed_seconds'],
                      car_class=opening.get('car_class'), performance_index=opening.get('car_performance_index'))


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).with_name('fh6_tracks.json')
    try:
        return json.loads(path.read_text(encoding='utf-8'))['routes']
    except (OSError, ValueError, KeyError):
        return ()


def match_course(run, routes=None):
    """Match a catalog route only when the grid and both map dimensions agree."""
    routes = catalog() if routes is None else routes
    if len(run.path) != POINTS:
        return None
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
            candidates.append((dx / 95 + sum(errors) * 3, route))
    candidates.sort(key=lambda candidate: candidate[0])
    if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 0.25):
        return candidates[0][1]
    return None


def identify_course(run, routes=None):
    match = match_course(run, routes)
    return match['name'] if match else None


def same_course(a, b):
    if len(a.path) != POINTS or len(b.path) != POINTS or abs(a.length - b.length) > max(a.length, b.length) * 0.16:
        return False
    separation = [distance(left, right) for left, right in zip(a.path, b.path)]
    return (separation[0] <= 100 and separation[-1] <= 100 and mean(separation) <= 45
            and sorted(separation)[int(len(separation) * 0.90)] <= 75)


def input_position(run, samples, start, end, field, threshold):
    """Estimate where an input first rose past its threshold along the sampled path."""
    timestamp = lambda sample: sample['elapsed_seconds']
    first = bisect_left(samples, run.path[start].t, key=timestamp)
    last = bisect_right(samples, run.path[end].t, key=timestamp)
    for index in range(max(1, first), last):
        before, after = samples[index - 1], samples[index]
        a, b = before[field], after[field]
        dt = timestamp(after) - timestamp(before)
        if not (a < threshold <= b and 0 < dt <= 0.6):
            continue
        time = timestamp(before) + dt * (threshold - a) / (b - a)
        if time < run.path[start].t:
            continue
        left = min(len(run.path) - 2, max(start, bisect_right(run.path, time, key=lambda point: point.t) - 1))
        a, b = run.path[left].t, run.path[left + 1].t
        return left + ((time - a) / (b - a) if b > a else 0)
    return None


def compatible_references(run, runs):
    if run is None or not run.comparable:
        return []
    return [other for other in runs if other.key != run.key and other.comparable
            and other.race_id == run.race_id and same_course(run, other)]


def corner_comparison(attempt, reference, attempt_samples=(), reference_samples=()):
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

    def input_delta(start, end, field, threshold):
        position = input_position(attempt, attempt_samples, start, end, field, threshold)
        baseline = input_position(reference, reference_samples, start, end, field, threshold)
        return None if position is None or baseline is None else (position - baseline) * reference.length / (POINTS - 1)

    for number, index in enumerate(sorted(selected), 1):
        start, end = index - 3, index + 3
        a, b = attempt.path[start:end+1], reference.path[start:end+1]
        results.append(Corner(number, start, index, end,
                              (clock(a[-1]) - clock(a[0])) - (clock(b[-1]) - clock(b[0])),
                              min(p.mph for p in a), min(p.mph for p in b),
                              a[-1].mph, b[-1].mph,
                              100 * max(p.brake for p in a), 100 * max(p.brake for p in b),
                              input_delta(start, index, 'brake', 20), input_delta(index, end, 'throttle', 191)))
    return results


def sector_comparison(attempt, reference):
    points = (0, POINTS // 3, POINTS * 2 // 3, POINTS - 1)
    return [(first, last, (clock(attempt.path[last]) - clock(attempt.path[first]))
             - (clock(reference.path[last]) - clock(reference.path[first]))) for first, last in pairwise(points)]


def input_share(run):
    """Return shares of recorded time at full throttle, braking, and coasting."""
    gauges = [0.0, 0.0, 0.0]
    for a, b in pairwise(run.path):
        seconds = clock(b) - clock(a)
        throttle, brake = (a.throttle+b.throttle)/2, (a.brake+b.brake)/2
        if brake >= 0.05:
            gauges[1] += seconds
        elif throttle >= 0.95:
            gauges[0] += seconds
        elif throttle < 0.05:
            gauges[2] += seconds
    length = max(0.01, clock(run.path[-1]) - clock(run.path[0])) if run.path else 1
    return tuple(value / length for value in gauges)


def extract_laps(session, packets):
    """Retain individual timed laps for the live pace reference."""
    for chunk, _, _ in event_chunks(packets):
        start = 0
        for index, (before, after) in enumerate(pairwise(chunk), 1):
            new_lap = after['lap'] > before['lap']
            new_time = (after['last_lap_s'] != before['last_lap_s']
                        and after['current_lap_s'] + 1 < before['current_lap_s'])
            if new_lap or new_time:
                opening = chunk[start]
                if opening['current_lap_s'] <= 2.5 and after['last_lap_s'] > 0:
                    run = build_run(session, [packet_spot(p) for p in chunk[start:index + 1]], 'Timed lap',
                                    elapsed=after['last_lap_s'], car=opening['car_ordinal'])
                    if run:
                        yield run
                start = index


# Bump when extract_runs, extract_laps or build_run change, so saved results are worked out again.
EXTRACT_VERSION = 1


def run_to_json(run):
    fields = {name: getattr(run, name) for name in Run.__dataclass_fields__ if name != 'path'}
    fields['path'] = [[getattr(spot, name) for name in Spot.__dataclass_fields__] for spot in run.path]
    return fields


def run_from_json(value):
    return Run(**dict(value, path=tuple(Spot(*spot) for spot in value['path'])))


class RunStore:
    """Races found in each finished drive, saved so vroom doesn't re-read every drive after each start.

    Finding races means decoding every recorded packet of every drive, which takes seconds per drive.
    A finished drive never changes, so the answer is saved once, next to the race engineer's other results.
    """

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS race_runs (session TEXT NOT NULL, kind TEXT NOT NULL,
                version INTEGER NOT NULL, ended_at TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(session, kind))''')

    def load(self, session, kind):
        try:
            with closing(sqlite3.connect(self.path)) as db:
                row = db.execute('SELECT version, ended_at, payload FROM race_runs WHERE session=? AND kind=?',
                                 (session['id'], kind)).fetchone()
            if row and row[0] == EXTRACT_VERSION and row[1] == session['ended_at']:
                return tuple(run_from_json(item) for item in json.loads(row[2]))
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            pass
        return None

    def save(self, session, kind, runs):
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('INSERT OR REPLACE INTO race_runs VALUES (?, ?, ?, ?, ?)', (
                    session['id'], kind, EXTRACT_VERSION, session['ended_at'],
                    json.dumps([run_to_json(run) for run in runs], allow_nan=False)))
        except (sqlite3.Error, ValueError):
            pass  # Only a speed-up: next time it is worked out again.

    def forget(self, session_id):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DELETE FROM race_runs WHERE session=?', (session_id,))


class RaceHistory:
    def __init__(self, recorder, store_path=None):
        self.recorder = recorder
        self.attempt_index = {}
        self.lap_index = {}
        self.store = RunStore(store_path) if store_path else None
        with recorder.lock, recorder.db:
            recorder.db.execute('CREATE TABLE IF NOT EXISTS race_names (run TEXT PRIMARY KEY, name TEXT NOT NULL)')
            recorder.db.execute('''CREATE TABLE IF NOT EXISTS historical_times (
                race_id TEXT NOT NULL, car TEXT NOT NULL, source TEXT NOT NULL, elapsed REAL NOT NULL,
                event_date TEXT NOT NULL, PRIMARY KEY(race_id, car, source, elapsed, event_date))''')

    def historical_times(self):
        with self.recorder.lock:
            rows = self.recorder.db.execute('''SELECT race_id, car, source, elapsed, event_date
                FROM historical_times ORDER BY event_date DESC, elapsed, race_id''').fetchall()
        return [dict(race_id=race_id, car=car, source=source, elapsed=elapsed, date=event_date or None)
                for race_id, car, source, elapsed, event_date in rows]

    def save_historical_time(self, race_id, car, source, elapsed, event_date):
        if not any(race_id == route['id'] for route in self.routes()) or source not in ('rivals', 'race'):
            raise ValueError('Choose a course and result type.')
        if type(elapsed) not in (int, float) or not 0.001 <= elapsed <= 36000:
            raise ValueError('Enter a finish time between zero and ten hours.')
        if not isinstance(car, str) or len(car.strip()) > 120:
            raise ValueError('Enter a car name up to 120 characters.')
        elapsed = round(elapsed, 3)
        car = car.strip()
        if event_date:
            try:
                event_date = date.fromisoformat(event_date).isoformat()
            except (TypeError, ValueError) as error:
                raise ValueError('Enter a valid date or leave it blank.') from error
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('INSERT OR IGNORE INTO historical_times VALUES (?, ?, ?, ?, ?)',
                                     (race_id, car, source, elapsed, event_date or ''))
        return self.historical_times()

    def _runs(self, session, cache, extract):
        session_id = session['id']
        if session_id in cache:
            return cache[session_id]
        finished = bool(session.get('ended_at'))
        runs = self.store.load(session, extract.__name__) if finished and self.store else None
        if runs is None:
            packets = self.recorder.telemetry_samples(session_id, fields=RACE_FIELDS)
            runs = tuple(extract(session, packets))
            if finished and self.store:
                self.store.save(session, extract.__name__, runs)
        if finished:
            cache[session_id] = runs
        return runs

    def forget(self, session_id):
        self.attempt_index.pop(session_id, None)
        self.lap_index.pop(session_id, None)
        if self.store:
            self.store.forget(session_id)

    def laps(self, sessions):
        return [run for session in sessions for run in self._runs(session, self.lap_index, extract_laps)]

    def _names(self):
        with self.recorder.lock:
            return dict(self.recorder.db.execute('SELECT run, name FROM race_names'))

    @staticmethod
    def routes():
        return sorted((dict(id=route['key'], name=route['name']) for route in catalog()),
                      key=lambda route: route['name'].casefold())

    def rename(self, run, route_id):
        route = next((item for item in catalog() if item['key'] == route_id), None)
        if route is None:
            raise ValueError('Choose an official race from the catalog.')
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('INSERT OR REPLACE INTO race_names VALUES (?, ?)', (run.key, route['name']))

    def candidates(self, session, names=None):
        names = self._names() if names is None else names
        by_name = {route['name']: route for route in catalog()}
        attempts = []
        for run in self._runs(session, self.attempt_index, extract_runs):
            matched = match_course(run) if run.start_seen else None
            route = by_name.get(names.get(run.key)) or matched
            if route:
                run = replace(run, race_id=route['key'])
            if run.finish_transition and route == matched and matched:
                run = replace(run, status='finished', verdict='Finish detected', comparable=True)
            attempts.append(run)

        # Consecutive clock resets at the same grid connect short attempts to a
        # larger fingerprint. Conflicting evidence leaves the short runs unassigned.
        chain_start = 0
        for index, run in enumerate(attempts, 1):
            if run.status == 'restarted' and index < len(attempts):
                continue
            race_ids = {attempt.race_id for attempt in attempts[chain_start:index] if attempt.race_id}
            if len(race_ids) == 1:
                race_id = race_ids.pop()
                for offset in range(chain_start, index):
                    attempts[offset] = replace(attempts[offset], race_id=race_id)
            chain_start = index
        return attempts

    def named_groups(self, sessions, *, unknown=None):
        names, groups = self._names(), {}
        for session in sessions:
            for attempt in self.candidates(session, names):
                if attempt.race_id:
                    groups.setdefault(attempt.race_id, []).append(attempt)
                elif unknown is not None:
                    unknown.append(attempt)
        return {key: sorted(runs, key=lambda run: run.started_at, reverse=True) for key, runs in groups.items()}

    def groups(self, sessions):
        groups = self.named_groups(sessions)
        return [(route['name'], groups[route['id']]) for route in self.routes() if route['id'] in groups]

    def moments(self, session):
        names = {route['id']: route['name'] for route in self.routes()}
        moments = []
        for run in self.candidates(session):
            if run.race_id:
                name = names[run.race_id]
                moments.extend((dict(time=run.start_seconds, label=f'{name} start'),
                                dict(time=run.end_seconds, label=f'{name} end', detail=run.verdict)))
        return moments
