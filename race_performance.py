"""Evidence, sector timing and compatible ghosts over a shared reference route."""
from collections import Counter
from itertools import pairwise
from statistics import mean


WHEELS = ('front_left', 'front_right', 'rear_left', 'rear_right')
PACKET_FIELDS = ('elapsed_seconds', 'current_race_time_s', 'current_lap_s', 'race_position', 'position_x_m', 'position_y_m',
                 'position_z_m', 'speed_mps', 'yaw_rad', 'brake', 'throttle', 'steering', 'gear', 'rpm',
                 'acceleration_x_mps2', 'acceleration_y_mps2', 'acceleration_z_mps2', 'collision_speed_delta_mps',
                 'collision_mass', 'car_class', 'car_performance_index', 'drivetrain', 'cylinders', 'car_group',
                 'rpm_max', 'rpm_idle', 'power_w', 'torque_nm', 'boost_psi') + tuple(
    f'{field}_{wheel}' for field in ('tire_slip_ratio', 'tire_slip_angle', 'suspension_travel_m') for wheel in WHEELS)


def observations(run, packets):
    samples = []
    config = None
    initial_clock = None
    for packet in packets:
        if not packet['race_position'] and not packet['current_lap_s'] and packet['current_race_time_s'] == 0 and samples:
            continue
        sample = {key: value for key, value in packet.items() if key not in (
            'current_race_time_s', 'current_lap_s', 'race_position', 'car_class', 'car_performance_index')}
        if config is None:
            config = [run.car, packet['car_class'], packet['car_performance_index']]
            initial_clock = 0 if run.start_seen else packet['current_race_time_s']
        sample['clock'] = max(samples[-1]['clock'] if samples else 0., packet['current_race_time_s'] - initial_clock)
        sample['brake'] /= 255
        sample['throttle'] /= 255
        sample['steering'] /= 127
        samples.append(sample)
    if samples and run.start_seen and samples[0]['elapsed_seconds'] > run.start_seconds:
        samples.insert(0, dict(samples[0], elapsed_seconds=run.start_seconds, clock=0.))
    return samples, config


def vehicle_stats(samples):
    if not samples:
        return None
    first = samples[0]
    recorded_max = lambda key: max((sample.get(key, 0) for sample in samples), default=0)
    return dict(drivetrain=first.get('drivetrain'), cylinders=first.get('cylinders'),
                category=first.get('car_group'), redline=first.get('rpm_max'), idle=first.get('rpm_idle'),
                peak_rpm=recorded_max('rpm'), peak_power=recorded_max('power_w'), peak_torque=recorded_max('torque_nm'),
                peak_boost=recorded_max('boost_psi'), top_speed=recorded_max('speed_mps'))


def locked(raw, threshold=-2., hold=.2):
    """A wheel spinning far slower than the car while braking, for at least hold seconds: a lockup."""
    since = None
    for point in raw:
        if point['brake'] >= .3 and min(point[f'tire_slip_ratio_{wheel}'] for wheel in WHEELS) <= threshold:
            since = point['clock'] if since is None else since
            if point['clock'] - since >= hold:
                return True
        else:
            since = None
    return False


PICKUP = .75
PICKUP_REACH = 150.
BRAKE = .08
BRAKE_REACH = 150.  # Braking for a corner usually starts before its start line, so look this far back.
BRAKE_GAP = 20.  # Brake releases shorter than this (in metres) count as one braking zone.


def brake_onset(points, distance, start, apex, floor=None, threshold=BRAKE, reach=BRAKE_REACH, gap=BRAKE_GAP):
    """Where the main braking for this turn began, in metres from its start line (negative means before it).

    Looks from reach metres before the start (but never past floor, the previous turn's tightest point) up to
    the apex, joins short releases into one zone, and takes the zone with the most braking in it.
    Returns (onset, carried): carried means the only braking was already on where the search begins, so it
    began in the turn before and there's no onset for this turn.
    """
    low = start
    while low > 0 and (floor is None or low - 1 > floor) and points[low - 1] is not None \
            and distance[start] - distance[low - 1] <= reach:
        low -= 1
    zones = []  # [onset distance, release distance, amount of braking, starts at the search edge]
    for i in range(low, apex + 1):
        point = points[i]
        if point is None:
            continue
        on = point['brake'] >= threshold
        previous = points[i - 1] if i > low else None
        was = previous is not None and previous['brake'] >= threshold
        if on and not was:
            onset = distance[i]
            if previous is not None and previous['brake'] < threshold:
                onset = distance[i - 1] + (distance[i] - distance[i - 1]) * (threshold - previous['brake']) / (point['brake'] - previous['brake'])
            if zones and zones[-1][1] is not None and onset - zones[-1][1] < gap:
                zones[-1][1] = None
            else:
                zones.append([onset, None, 0., i == low])
        elif was and not on and zones:
            zones[-1][1] = distance[i]
        if on and zones and i > low and points[i - 1] is not None:
            zones[-1][2] += point['brake'] * (distance[i] - distance[i - 1])
    if not zones:
        return None, False
    own = [zone for zone in zones if not zone[3]]  # A zone already on at the search edge began in the turn before.
    if not own:
        return None, True
    return max(own, key=lambda zone: zone[2])[0] - distance[start], False


def throttle_pickup(points, distance, start, end, threshold=PICKUP, reach=PICKUP_REACH):
    """Where you got back to 75% throttle after your biggest lift in this corner, as a track distance.

    The pickup often comes before the apex or just after the corner's end, so it is searched for from
    the lowest throttle in the corner up to reach metres past the end. Returns (distance, flat_out):
    flat_out means you never dropped below 75% in the corner, so there was nothing to pick back up.
    """
    segment = points[start:end + 1]
    if not segment or any(point is None for point in segment):
        return None, False
    lowest = min(range(len(segment)), key=lambda k: segment[k]['throttle'])
    if segment[lowest]['throttle'] >= threshold:
        return None, True
    limit = distance[end] + reach
    j = start + lowest
    while j + 1 < len(points) and points[j + 1] is not None and distance[j] <= limit:
        left, right = points[j], points[j + 1]
        if left['throttle'] < threshold <= right['throttle']:
            return distance[j] + (distance[j + 1] - distance[j]) * (threshold - left['throttle']) / (right['throttle'] - left['throttle']), False
        j += 1
    return None, False


def steady_peak(points, key, hold=.3):
    """The biggest reading that held for at least `hold` seconds.

    A kerb strike or a bad packet can report an impossible spike (11 g) for a packet or two; a real peak lasts.
    """
    values = [(point['clock'], abs(point[key])) for point in points]
    if not values:
        return 0.
    best, j = 0., 0
    for i, (time, _) in enumerate(values):
        j = max(j, i)
        while j + 1 < len(values) and values[j][0] - time < hold:
            j += 1
        if values[j][0] - time < hold:
            break  # Not enough recording left to hold for that long.
        best = max(best, min(value for _, value in values[i:j + 1]))
    return best if best else max(value for _, value in values)


def speed_at(points, distance, where, begin=0):
    """Speed at a track distance, read between the two recorded points around it."""
    for i in range(begin, len(points) - 1):
        left, right = points[i], points[i + 1]
        if left is not None and right is not None and distance[i] <= where <= distance[i + 1]:
            share = 0. if distance[i + 1] == distance[i] else (where - distance[i]) / (distance[i + 1] - distance[i])
            return left['speed_mps'] + (right['speed_mps'] - left['speed_mps']) * share
    return None


def split_measurements(track, aligned, start, end, apex=None, raw=(), floor=None):
    segment = aligned['points'][start:end + 1]
    if not segment or any(row is None for row in segment):
        return None
    distance = track['distance']
    a, b = distance[start], distance[end]
    points = segment
    speed = [point['speed_mps'] for point in points]
    times = [point['clock'] for point in points]
    valid = b > a and all(not (left < b and right > a) for left, right in aligned['gaps'])
    # Boundary metrics use spatial crossings. Peaks and durations use recorded packets.
    raw = raw or points
    ratio = max(abs(point[f'tire_slip_ratio_{wheel}']) for point in raw for wheel in WHEELS)
    angle = max(abs(point[f'tire_slip_angle_{wheel}']) for point in raw for wheel in WHEELS)
    suspension = max(max(point[f'suspension_travel_m_{wheel}'] for point in raw) -
                     min(point[f'suspension_travel_m_{wheel}'] for point in raw) for wheel in WHEELS)
    straight = apex is None
    apex = end if apex is None else apex
    brake_at, brake_carried = brake_onset(aligned['points'], distance, start, apex, floor)
    throttle_at, flat_out = throttle_pickup(aligned['points'], distance, start, end)
    # Exit speed is your speed where you got back on the gas: the end line can fall before you stop slowing down.
    # On a straight (no apex) the gas comes back inside the next turn, so exit speed there is the end-line speed.
    gas_speed = speed[-1] if flat_out or straight else None if throttle_at is None else speed_at(aligned['points'], distance, throttle_at, start)
    throttle_at = None if throttle_at is None else throttle_at - a
    braking = sum(max(0., right['clock'] - left['clock']) for left, right in pairwise(raw)
                  if (left['brake'] + right['brake']) / 2 >= .08)
    corrections = sum(1 for a, b, c in zip(points, points[1:], points[2:])
                      if (b['steering'] - a['steering']) * (c['steering'] - b['steering']) < 0
                      and min(abs(b['steering'] - a['steering']), abs(c['steering'] - b['steering'])) >= .10)
    first, last = points[0], points[-1]
    return dict(valid=valid, start=first['elapsed_seconds'], end=last['elapsed_seconds'], seconds=times[-1] - times[0],
                entry_speed=speed[0], min_speed=min(point['speed_mps'] for point in raw), exit_speed=speed[-1], gas_speed=gas_speed,
                start_rpm=first['rpm'], end_rpm=last['rpm'], gear=Counter(point['gear'] for point in raw).most_common(1)[0][0],
                brake_at=brake_at, brake_carried=brake_carried, brake_duration=braking, brake_peak=max(point['brake'] for point in raw),
                throttle_at=throttle_at, flat_out=flat_out, throttle_peak=max(point['throttle'] for point in raw),
                steering_peak=max(abs(point['steering']) for point in raw), corrections=corrections,
                slip_ratio=ratio, slip_angle=angle, lateral=steady_peak(raw, 'acceleration_x_mps2'),
                longitudinal=steady_peak(raw, 'acceleration_z_mps2'),
                vertical=steady_peak(raw, 'acceleration_y_mps2'), suspension=suspension,
                line_error=mean(point['line_error'] for point in points),
                collision=any(point['collision_mass'] > 0 and abs(point['collision_speed_delta_mps']) >= 1 for point in raw),
                lockup=locked(raw),
                coords=[first['position_x_m'], first['position_z_m']])


def clues(current, reference):
    if not current or not reference or not current['valid'] or not reference['valid']:
        return []
    notes = []
    def compare(key, threshold, label, unit, sign=1, criterion=True, confidence='moderate'):
        a, b = current[key], reference[key]
        if criterion and a is not None and b is not None and (a - b) * sign >= threshold:
            notes.append(dict(label=label, metric=key, change=abs(a - b), unit=unit, confidence=confidence))
    compare('brake_at', 5, 'Earlier braking onset', 'm', -1, current['min_speed'] < reference['min_speed'] - .8)
    compare('min_speed', 2, 'Lower minimum speed', 'm/s', -1)
    compare('throttle_at', 5, 'Later throttle pickup', 'm', criterion=current['exit_speed'] < reference['exit_speed'] - .8)
    compare('slip_ratio', .35, 'Higher peak tire slip', '', confidence='low')
    compare('line_error', 2, 'Farther from the reference route', 'm', confidence='low')
    compare('corrections', 3, 'More steering reversals', '', confidence='low')
    if current['collision'] and not reference['collision']:
        notes.append(dict(label='Collision signal recorded', metric='collision', change=None, unit='', confidence='moderate'))
    return notes


def timing_rows(track, current, reference=None):
    for i, (sector, attempt) in enumerate(zip(track['sectors'], current['splits'])):
        other = reference['splits'][i] if reference else None
        delta = (attempt['seconds'] - other['seconds'] if attempt and other and attempt['valid'] and other['valid'] else None)
        yield dict(sector, number=i + 1, current=attempt, reference=other, delta=delta,
                   evidence=clues(attempt, other) if sector['corner'] and delta is not None and delta > .08 else [])


def compatible(left, right):
    """Join only like builds with plausible speed and control continuity."""
    a, a_metrics = left
    b, b_metrics = right
    if a['key'] == b['key']:
        return True
    return (None not in a['config'] and a['config'] == b['config']
            and abs(a_metrics['exit_speed'] - b_metrics['entry_speed']) <= 2.5
            and abs(a_metrics['end_rpm'] - b_metrics['start_rpm']) <= 1600)


def theoretical(attempts, scope, current):
    def eligible(attempt):
        if not attempt['valid'] or attempt['config'] is None:
            return False
        if scope == 'car':
            return attempt['config'][0] == current[0]
        if scope == 'class':
            return attempt['config'][1] == current[1]
        return scope == 'all'
    if current is None:
        return None
    options = [attempt for attempt in attempts if eligible(attempt)]
    if not options:
        return None
    columns = [[(attempt, attempt['splits'][i]) for attempt in options
                if attempt['splits'][i] and attempt['splits'][i]['valid'] and not attempt['splits'][i]['collision']]
               for i in range(len(options[0]['splits']))]
    if not columns or any(not column for column in columns):
        return None
    raw = [min(column, key=lambda row: row[1]['seconds']) for column in columns]
    # One state per source attempt and boundary. Matching a segment with itself remains possible.
    states = [(row[1]['seconds'], (row, None)) for row in columns[0]]
    for column in columns[1:]:
        following = []
        for row in column:
            alternatives = [state for state in states if compatible(state[1][0], row)]
            if alternatives:
                time, path = min(alternatives, key=lambda item: item[0])
                following.append((time + row[1]['seconds'], (row, path)))
        states = following
    estimate, path = min(states, key=lambda item: item[0]) if states else (None, None)
    chosen = []
    while path:
        row, path = path
        chosen.append(row)
    chosen.reverse()
    sources = lambda rows: [dict(key=attempt['key'], seconds=metrics['seconds'], session=attempt['session'],
                                 start=metrics['start'], config=attempt['config']) for attempt, metrics in rows]
    ghost = []
    offset = 0.
    for i, (attempt, metrics) in enumerate(chosen):
        start, end = attempt['bounds'][i]
        origin = attempt['route'][start][0]
        for point in attempt['route'][start + bool(i):end + 1]:
            ghost.append([offset + point[0] - origin, point[1], point[2], point[3]])
        offset += metrics['seconds']
    return dict(raw=sum(metrics['seconds'] for _, metrics in raw), estimate=estimate,
                best=min(attempt['elapsed'] for attempt in options), raw_sectors=sources(raw),
                sectors=sources(chosen), ghost=ghost, eligible=len(options))


def stitched(analyses, ideal, current):
    """Your best section of every part of the track, joined into one lap you can race against.

    Each part comes from the attempt theoretical() chose for it, with its race clock shifted so
    the parts follow on from each other. The result looks like any other analysed attempt.
    """
    if not ideal or ideal['estimate'] is None or len(ideal['sectors']) != len(current['bounds']):
        return None
    by_key = {attempt['key']: attempt for attempt in analyses}
    route = [None] * len(current['route'])
    splits = []
    offset = 0.
    for i, source in enumerate(ideal['sectors']):
        attempt = by_key.get(source['key'])
        if attempt is None or not attempt['splits'][i]:
            return None
        start, end = attempt['bounds'][i]
        origin = attempt['route'][start]
        if origin is None:
            return None
        for k in range(start, min(end, len(route) - 1) + 1):
            point = attempt['route'][k]
            if point is not None and (k > start or route[k] is None):
                route[k] = [offset + point[0] - origin[0], *point[1:]]
        splits.append(attempt['splits'][i])
        offset += attempt['splits'][i]['seconds']
    # Line the two clocks up at the first point both laps recorded, so the gap reads 0 where the comparison starts.
    shared = next((k for k, (mine, best) in enumerate(zip(current['route'], route)) if mine and best), None)
    if shared is not None:
        shift = current['route'][shared][0] - route[shared][0]
        route = [None if point is None else [point[0] + shift, *point[1:]] for point in route]
    return dict(key='ideal', date=current['date'], session=None, config=current['config'], elapsed=ideal['estimate'],
                route=route, splits=splits, bounds=current['bounds'], coverage=1., valid=True, vehicle=None)


def turn_progress(attempts, track, config):
    """How each turn's time changed across your runs in one car setup: first vs best, first vs latest,
    and your earliest third of runs vs your most recent third (medians). Clean, aligned runs only."""
    runs = sorted((a for a in attempts if a['valid'] and a['config'] == config), key=lambda a: a['date'])
    if len(runs) < 2:
        return None
    best = min(runs, key=lambda a: a['elapsed'])
    third = max(1, len(runs) // 3)
    def seconds(attempt, i):
        split = attempt['splits'][i]
        return split['seconds'] if split and split['valid'] and not split.get('collision') else None
    def middle(values):
        values = sorted(v for v in values if v is not None)
        return values[len(values) // 2] if values else None
    turns = []
    for i, sector in enumerate(track['sectors']):
        if not sector['corner']:
            continue
        first, latest, fastest = seconds(runs[0], i), seconds(runs[-1], i), seconds(best, i)
        early, recent = middle(seconds(a, i) for a in runs[:third]), middle(seconds(a, i) for a in runs[-third:])
        change = lambda a, b: round(b - a, 3) if a is not None and b is not None else None
        turns.append(dict(turn=sector['corner'], first_s=first, best_run_s=fastest, latest_s=latest, early_median_s=early, recent_median_s=recent,
                          first_to_best_s=change(first, fastest), first_to_latest_s=change(first, latest), early_to_recent_s=change(early, recent)))
    return dict(runs=len(runs), runs_per_third=third, first_run=dict(date=runs[0]['date'], time_s=runs[0]['elapsed']),
                best_run=dict(date=best['date'], time_s=best['elapsed']), latest_run=dict(date=runs[-1]['date'], time_s=runs[-1]['elapsed']),
                turns=turns)


def driver_history(attempts, track=None):
    valid = sorted((a for a in attempts if a['valid']), key=lambda a: a['date'])
    cohorts = {}
    for attempt in valid:
        cohorts.setdefault(tuple(attempt['config']), []).append(attempt)
    trends = [dict(config=list(config), count=len(runs), best=min(a['elapsed'] for a in runs),
                   first=runs[0]['elapsed'], latest=runs[-1]['elapsed']) for config, runs in cohorts.items()]
    # A habit: at a turn, most of your slower runs differ from your fastest run there in the same way.
    sectors = track['sectors'] if track else None
    habits = {}
    for runs in cohorts.values():
        if len(runs) < 3:
            continue
        for i, splits in enumerate(zip(*(run['splits'] for run in runs))):
            corner = sectors[i]['corner'] if sectors else None
            if sectors and not corner:
                continue  # straights aren't turns
            clean = [s for s in splits if s is not None and s['valid'] and not s.get('collision')]
            if len(clean) < 3:
                continue
            best = min(clean, key=lambda split: split['seconds'])
            slower = [s for s in clean if s['seconds'] - best['seconds'] > .08]
            if len(slower) < 2:
                continue
            for key, hits in Counter(note['label'] for split in slower for note in {n['label']: n for n in clues(split, best)}.values()).items():
                if hits * 2 >= len(slower):
                    habits.setdefault(key, []).append(dict(corner=corner if corner else i + 1, runs=hits, slower=len(slower)))
    # Something at nearly every turn (like a lower minimum speed on a slower run) says nothing, so it's left out.
    corners = len([s for s in sectors if s['corner']]) if sectors else 0
    patterns = sorted((dict(label=key, occurrences=len(turns), turns=turns) for key, turns in habits.items()
                       if not corners or len(turns) < .75 * corners), key=lambda item: -item['occurrences'])
    return dict(count=len(valid), trends=trends, patterns=patterns, corners=len([s for s in (sectors or []) if s['corner']]))
