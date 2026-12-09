"""Race Engineer orchestration, local persistence and ground-truth debriefs."""
from bisect import bisect_left, bisect_right
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
import json
import re
import sqlite3
from dataclasses import replace

from race_geometry import VERSION, TrackMatcher, geometry
from race_history import same_course
from race_models import MIN_RUNS, MODEL_VERSION, extract_features, outliers, predict, train
from race_performance import (PACKET_FIELDS, driver_history, turn_progress, observations, split_measurements, stitched, theoretical, timing_rows, vehicle_stats)
from telemetry import parse_packet


IDEAL = 'ideal'  # reference key for your best section of every part of the track, joined into one lap
SLOWER_BY = .08  # seconds over the model's estimate before a corner counts as slower than expected
ANALYSIS_VERSION = 12  # 12: g peaks must hold 0.3 s (old drives save ~5 readings a second). 11: 0.1 s. 10: 10: g-force peaks ignore one-packet spikes; stitched lap clock starts with yours. 9: 9: straights use the end-line speed as exit speed. 8: brake onset searched back to the previous turn's apex (main zone); gas_speed (exit speed back on the gas).


def signature(*parts):
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:24]


def read_samples(path, run):
    # A separate read-only WAL connection avoids taking the recorder write lock.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        for clock, packet in db.execute('''SELECT elapsed_seconds,packet FROM telemetry_packets
            WHERE session_id=? AND elapsed_seconds BETWEEN ? AND ? ORDER BY elapsed_seconds''',
            (run.session, run.start_seconds, run.end_seconds)):
            try:
                raw = parse_packet(packet)
            except (ValueError, TypeError):
                continue
            raw['elapsed_seconds'] = clock
            yield {key: raw[key] for key in PACKET_FIELDS}


class Engineer:
    def __init__(self, directory):
        self.source = (directory / 'drivebook.sqlite3').resolve()
        self.cache = directory / 'race-engineer.sqlite3'

    def connection(self):
        db = sqlite3.connect(self.cache)
        db.executescript('''
            CREATE TABLE IF NOT EXISTS geometry (id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS analysis (id TEXT PRIMARY KEY, track TEXT NOT NULL, run TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS models (id TEXT PRIMARY KEY, track TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS features (track TEXT, version INTEGER, attempt TEXT, corner INTEGER, payload TEXT NOT NULL,
                PRIMARY KEY(track, version, attempt, corner));
        ''')
        return db

    @lru_cache(maxsize=2)
    def packets(self, run):
        return observations(run, read_samples(self.source, run))

    def course(self, db, run, peers):
        # Keep the oldest credible line as a stable anchor across driving sessions.
        for source in sorted((item for item in (run, *peers) if item.comparable or item.finish_transition),
                             key=lambda item: (not item.comparable, item.started_at, item.key)):
            key = signature(VERSION, source.key, source.race_id)
            saved = db.execute('SELECT payload FROM geometry WHERE id=?', (key,)).fetchone()
            if saved:
                return json.loads(saved[0])
            samples, _ = self.packets(source)
            try:
                track = geometry(samples)
            except ValueError:
                continue
            check = TrackMatcher(track).align(samples, source.elapsed, True)
            if not check['valid']:
                continue
            track.update(id=key, version=VERSION, source=source.key)
            db.execute('INSERT OR IGNORE INTO geometry VALUES (?, ?, ?)', (key, VERSION, json.dumps(track)))
            return track
        return None

    def forget(self, session_id):
        """Drop cached analysis of a deleted drive, including any course mapped from it."""
        prefix = session_id + '/%'
        with closing(self.connection()) as db, db:
            db.execute('DELETE FROM analysis WHERE run LIKE ?', (prefix,))
            db.execute('DELETE FROM features WHERE attempt LIKE ?', (prefix,))
            for key, payload in db.execute('SELECT id, payload FROM geometry').fetchall():
                if str(json.loads(payload).get('source', '')).startswith(session_id + '/'):
                    db.execute('DELETE FROM geometry WHERE id=?', (key,))
        self.packets.cache_clear()

    def analyze(self, db, track, matcher, run):
        key = signature(ANALYSIS_VERSION, track['id'], run.key, run.comparable, run.end_seconds)
        cached = db.execute('SELECT payload FROM analysis WHERE id=?', (key,)).fetchone()
        if cached:
            return json.loads(cached[0])
        samples, config = self.packets(run)
        aligned = matcher.align(samples, run.elapsed, run.comparable)
        route = [[p['clock'], p['position_x_m'], p['position_z_m'], p['speed_mps'], p['elapsed_seconds'],
                  p['brake'], p['throttle'], p['steering'], p['line_error']] if p is not None else None for p in aligned['points']]
        time = [p['elapsed_seconds'] for p in samples]
        splits, bounds = [], []
        for sector in track['sectors']:
            a, b = sector['start'], sector['end']
            bounds.append([a, b])
            if not route or not route[a] or not route[b]:
                splits.append(None)
                continue
            corner = track['corners'][sector['corner'] - 1] if sector['corner'] else None
            low = bisect_left(time, route[a][4])
            high = bisect_right(time, route[b][4])
            # Braking for this turn can't start before the previous turn's tightest point.
            floor = max((c['apex'] for c in track['corners'] if c['apex'] < a), default=None)
            splits.append(split_measurements(track, aligned, a, b, corner['apex'] if corner else None, samples[low:high], floor))
        result = dict(key=run.key, date=run.started_at, session=run.session, config=config, elapsed=run.elapsed,
                      route=route, splits=splits, bounds=bounds, coverage=aligned['coverage'],
                      valid=aligned['valid'] and config is not None, vehicle=vehicle_stats(samples))
        db.execute('INSERT OR REPLACE INTO analysis VALUES (?, ?, ?, ?)', (key, track['id'], run.key, json.dumps(result)))
        return result

    def models(self, db, track, attempts, current, allow_training):
        rows = list(extract_features(track, attempts))
        db.executemany('INSERT OR REPLACE INTO features VALUES (?, ?, ?, ?, ?)',
                       ((track['id'], MODEL_VERSION, row['attempt'], row['corner'], json.dumps(row)) for row in rows))
        # Learn only from runs before the selected one, so it never sees the run it's judging.
        past = [row for row in rows if row['date'] < current['date'] and row['attempt'] != current['key']]
        key = signature(track['id'], MODEL_VERSION, ANALYSIS_VERSION, sorted({row['attempt'] for row in past}))
        cached = db.execute('SELECT payload FROM models WHERE id=?', (key,)).fetchone()
        if not cached and not allow_training:
            return dict(version=MODEL_VERSION, available=len(rows), rows=len(past),
                        runs=len({row['attempt'] for row in past}), needed_runs=MIN_RUNS,
                        status='training deferred during recording',
                        validation=None, clusters=None, anomalies=[], predictions=[])
        model = json.loads(cached[0]) if cached else train(past)
        if not cached:
            db.execute('INSERT OR IGNORE INTO models VALUES (?, ?, ?)', (key, track['id'], json.dumps(model)))
        selected = [row for row in rows if row['attempt'] == current['key']]
        result = {k: value for k, value in model.items() if k != 'model'}
        result['available'] = len(rows)
        result['anomalies'] = outliers(past, selected)
        supported = {(r['corner'], r['car_class'], r['pi']) for r in past}
        result['predictions'] = []
        result['needed_runs'] = MIN_RUNS
        if model['model']:
            for row in selected:
                if (row['corner'], row['car_class'], row['pi']) not in supported:
                    continue
                seconds, drivers = predict(model['model'], row)
                # Only corners that really took longer belong under "took longer than expected".
                if row['seconds'] - seconds < SLOWER_BY:
                    continue
                result['predictions'].append(dict(corner=row['corner'], seconds=seconds, measured=row['seconds'],
                    largest_effect=max(drivers, key=lambda key: abs(drivers[key])), start=row['start']))
        return result

    def review(self, run, alternatives, reference, scope, *, allow_training=True):
        with closing(self.connection()) as db, db:
            track = self.course(db, run, alternatives)
            if not track:
                return dict(status='A reference route needs an observed start and finish with enough telemetry.')
            matcher = TrackMatcher(track)
            analyses = [self.analyze(db, track, matcher, attempt) for attempt in (run, *alternatives)]
            current = analyses[0]
            ideal = theoretical(analyses, scope, current['config'])
            # 'ideal' races your best section of every part of the track, stitched into one lap.
            baseline = (stitched(analyses, ideal, current) if reference == IDEAL
                        else next((attempt for attempt in analyses[1:] if attempt['key'] == reference), None))
            splits = list(timing_rows(track, current, baseline))
            valid = current['valid'] and baseline and baseline['valid']
            finish = current['elapsed'] - baseline['elapsed'] if valid else None
            residual = finish - sum(s['delta'] for s in splits if s['delta'] is not None) if finish is not None else None
            profile = driver_history(analyses, track)
            profile['progress'] = turn_progress(analyses, track, current['config'])
            models = self.models(db, track, analyses, current, allow_training)
        active = current['route']
        previous = baseline['route'] if baseline else []
        curve = [a[0] - b[0] if a and b else None for a, b in zip(active, previous)]
        overview = dict(status=None, track=track, current=active, reference=previous, attempt=run.key,
                        comparison=baseline['key'] if baseline else None, config=current['config'],
                        reference_config=baseline['config'] if baseline else None,
                        vehicle=current['vehicle'], reference_vehicle=baseline['vehicle'] if baseline else None,
                        coverage=current['coverage'], reference_coverage=baseline['coverage'] if baseline else None,
                        finish=finish, residual=residual, elapsed=current['elapsed'], curve=curve, splits=splits,
                        current_valid=bool(current['valid']), reference_valid=bool(baseline and baseline['valid']),
                        ideal=ideal, profile=profile, models=models)
        overview['debrief'] = answer(overview, '')
        return overview


    def overview(self, attempts):
        """Every attempt on one course, measured corner by corner on the same geometry.

        Restarts count up to the last corner they drove all the way through. The response is per-split
        lists of measurements (one row per attempt), so the screens can show spread, typical and best.
        """
        attempts = sorted(attempts, key=lambda item: (item.started_at, item.key))
        if not attempts:
            return dict(status='No recorded attempts on this course yet.')
        with closing(self.connection()) as db, db:
            track = self.course(db, attempts[0], attempts[1:])
            if not track:
                return dict(status='A reference route needs an observed start and finish with enough telemetry.')
            matcher = TrackMatcher(track)
            analyses = [self.analyze(db, track, matcher, attempt) for attempt in attempts]
        keep = ('seconds', 'entry_speed', 'min_speed', 'exit_speed', 'gas_speed', 'brake_at', 'brake_carried', 'throttle_at', 'flat_out', 'slip_ratio',
                'slip_angle', 'corrections', 'collision', 'lockup', 'start')
        runs = [dict(key=run.key, number=i + 1, date=run.started_at, session=run.session, status=run.status, car=run.car,
                     elapsed=run.elapsed if run.comparable else None, start=run.start_seconds, config=analysis['config'])
                for i, (run, analysis) in enumerate(zip(attempts, analyses))]
        splits = []
        for i, sector in enumerate(track['sectors']):
            rows = []
            for run_index, analysis in enumerate(analyses):
                metrics = analysis['splits'][i] if i < len(analysis['splits']) else None
                if metrics and metrics['valid']:
                    rows.append(dict({key: metrics.get(key) for key in keep}, run=run_index))
            splits.append(dict(number=i + 1, corner=sector['corner'], start=sector['start'], end=sector['end'], rows=rows))
        # The map draws the fastest finish's own line, so speed colours are real.
        finished = [(run, analysis) for run, analysis in zip(attempts, analyses) if run.comparable and analysis['valid']]
        best = min(finished, key=lambda item: item[0].elapsed) if finished else None
        last_split = {}
        for run, analysis in zip(attempts, analyses):
            if run.status == 'restarted':
                done = [i for i, metrics in enumerate(analysis['splits']) if metrics and metrics['valid']]
                if done:
                    last_split[run.key] = done[-1] + 1
        return dict(status=None, track=track, runs=runs, splits=splits, restarted_after=last_split,
                    best=best[0].key if best else None, route=best[1]['route'] if best else None)


def unknown_groups(attempts):
    groups = []
    for run in sorted(attempts, key=lambda item: (item.started_at, item.key)):
        if not run.start_seen or not run.finish_transition:
            continue
        group = next((group for group in groups if same_course(group[0], run)), None)
        if group is None:
            groups.append([run])
        else:
            group.append(run)
    result = {}
    for group in groups:
        route_id = 'recorded-' + signature(group[0].key)
        confirmed = len(group) >= 2
        result[route_id] = [replace(run, race_id=route_id, comparable=confirmed,
                                    status='finished' if confirmed else run.status,
                                    verdict='Matching finish observed' if confirmed else run.verdict)
                            for run in reversed(group)]
    return result


def split_label(row):
    """Corners are T1, T2...; the straights between them S1, S2... (numbered by split)."""
    return f"T{row['corner']}" if row['corner'] else f"S{row['number']}"


def choose_topic(question):
    text = question.casefold()
    numbered = re.search(r'(?:turn|corner)\s*#?\s*(\d{1,4})|\bt(\d{1,3})\b', text)
    if numbered:
        return 'corner', int(numbered[1] or numbered[2])
    for topic, words in (('ideal', ('theoretical', 'sector best', 'ideal', 'ghost')),
                         ('history', ('history', 'progress', 'trend', 'have i improved', 'recurring', 'repeat', 'mistake', 'pattern')),
                         ('gains', ('gain', 'strongest', 'improved', 'faster')),
                         ('telemetry', ('telemetry', 'brak', 'throttle', 'slip', 'steer', 'line'))):
        if any(word in text for word in words):
            return topic, None
    if not question.strip() or any(word in text for word in ('lose', 'lost', 'loss', 'slow', 'improv', 'why', 'debrief', 'focus')):
        return 'losses', None
    return 'help', None


def answer(review, question):
    """Deterministic debrief. Used on the Overview and whenever no AI model is available."""
    if review.get('status'):
        return dict(text=review['status'], evidence=[], provider='On-device')
    if not isinstance(question, str) or len(question) > 500:
        raise ValueError('Enter a question up to 500 characters.')
    topic, number = choose_topic(question)
    rows = [s for s in review['splits'] if s['current'] and s['current']['valid']]
    comparison = [row for row in rows if row['delta'] is not None]
    selected = []
    text = ''
    if topic == 'corner':
        selected = [r for r in rows if r['corner'] == number]
        text = f'T{number} has no usable telemetry in this attempt.'
    elif topic == 'history':
        profile = review['profile']
        trend = next((item for item in profile['trends'] if item['config'] == review['config']), None)
        text = (f"This setup has {trend['count']} aligned attempts. First to latest: {trend['first']:.2f} s to {trend['latest']:.2f} s."
                if trend else f"{profile['count']} aligned finishes for this route.")
        progress = profile.get('progress')
        gains = sorted((t for t in (progress or {}).get('turns', []) if t['first_to_best_s'] is not None and t['first_to_best_s'] < -.02),
                       key=lambda t: t['first_to_best_s'])[:4]
        if gains:
            text += ' Biggest gains from your first run to your best: ' + ', '.join(
                f"T{t['turn']} {t['first_to_best_s']:+.2f} s" for t in gains) + '.'
        if profile['patterns']:
            pattern = profile['patterns'][0]
            turns = ', '.join(f"T{turn['corner']}" for turn in pattern.get('turns', [])[:6])
            text += f" Habit: {pattern['label'].lower()} than your fastest run, at {pattern['occurrences']} turns ({turns})."
        else:
            text += ' More comparable attempts are needed to identify a recurring pattern.'
    elif topic == 'ideal':
        ideal = review['ideal']
        text = f"The best eligible sectors total {ideal['raw']:.2f} s." if ideal else 'No complete set of eligible sectors is available yet.'
        if ideal and ideal['estimate'] is not None:
            text += f" With compatible handoffs, the synthetic ghost runs {ideal['estimate']:.2f} s."
    elif topic in ('gains', 'losses', 'telemetry'):
        if topic == 'gains':
            selected = sorted((row for row in comparison if row['delta'] < -.04), key=lambda row: row['delta'])[:3]
        else:
            selected = sorted((row for row in comparison if row['delta'] > .04), key=lambda row: -row['delta'])[:3]
        if not selected and not comparison:
            text = 'Choose a comparable attempt to measure time gain or loss. The corner and sector telemetry is available below.'
        elif not selected:
            text = 'No split in the selected direction differed by more than 0.04 s.'
    else:
        text = 'Ask about time loss, a numbered turn, telemetry, the theoretical best, or your race history.'
    evidence = []
    for row in selected:
        label = split_label(row)
        gap = f"{row['delta']:+.2f} s relative to the selected attempt." if row['delta'] is not None else f"{row['current']['seconds']:.2f} s recorded."
        evidence.append(dict(label=label, time=row['current']['start'], detail=gap, notes=row['evidence']))
    if evidence:
        text = f"Start with {evidence[0]['label']}. {evidence[0]['detail']}"
        finish = review['finish']
        if not question and finish is not None:
            text = f"Finished {finish:+.2f} s against the reference. {text}"
        elif finish is None and review.get('comparison'):
            text += ' (No finish gap: only the splits both runs completed are compared.)'
        clue = evidence[0]['notes'][0]['label'] if evidence[0]['notes'] else None
        if clue:
            text += f' Review the telemetry for {clue.lower()}.'
        if topic == 'corner':
            row = selected[0]
            current = row['current']
            previous = row['reference']
            question_text = question.casefold()
            if 'brak' in question_text:
                metric, label, units = 'brake_duration', 'time on brakes', 's'
            elif 'throttle' in question_text:
                metric, label, units = 'throttle_at', 'throttle pickup after entry', 'm'
            elif 'slip' in question_text:
                metric, label, units = 'slip_ratio', 'peak tire slip ratio', ''
            else:
                metric, label, units = 'exit_speed', 'exit speed', 'mph'
            value = current[metric]
            scale = 2.236936 if units == 'mph' else 1
            if value is not None:
                suffix = f' {units}' if units else ''
                text += f' Recorded {label} was {value * scale:.2f}{suffix}'
                if previous and previous['valid'] and previous[metric] is not None:
                    text += f", compared with {previous[metric] * scale:.2f}{suffix} in the reference"
                text += '.'
    return dict(text=text, evidence=evidence, provider='Built-in answers')

