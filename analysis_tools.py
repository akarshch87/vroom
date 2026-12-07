"""Derived summaries of recorded telemetry, with no inferred race outcome."""
from collections import defaultdict


def replay_summary(points, telemetry):
    """Summarize measured speeds and game-reported power and lap times."""
    moving_sum = covered_seconds = 0.0
    for first, second in zip(points, points[1:]):
        gap = second['elapsed_seconds'] - first['elapsed_seconds']
        if 0 < gap <= 2:
            moving_sum += gap * (first['speed_mph'] + second['speed_mph']) / 2
            covered_seconds += gap
    average = (moving_sum / covered_seconds if covered_seconds else
               sum(point['speed_mph'] for point in points) / len(points) if points else None)
    peak_watts = max((sample['power_w'] for sample in telemetry), default=0)
    best_lap = min((sample['best_lap_s'] for sample in telemetry if sample['best_lap_s'] > 0),
                   default=None)
    return {'average_mph': average, 'peak_hp': peak_watts / 745.699872 if peak_watts > 0 else None,
            'best_lap_s': best_lap}


def lap_summary(samples):
    """Group lap observations; time is game-reported and may be incomplete."""
    laps = {}
    for sample in samples:
        lap = sample.get('lap', 0)
        if lap < 0 or (lap == 0 and sample.get('current_lap_s', 0) <= 0):
            continue
        entry = laps.setdefault(lap, {'lap': lap, 'max_speed_mph': 0.0, 'start': sample['elapsed_seconds'], 'best_lap_s': None})
        entry['max_speed_mph'] = max(entry['max_speed_mph'], sample.get('speed_mps', 0) * 2.2369362921)
        best = sample.get('best_lap_s', 0)
        if best > 0 and (entry['best_lap_s'] is None or best < entry['best_lap_s']):
            entry['best_lap_s'] = best
    return list(laps.values())


def garage_summary(sessions, car_names=None):
    """Group recorded sessions by first observed car; no pre-vroom history."""
    names = car_names or {}
    grouped = defaultdict(lambda: {'drives': 0, 'distance_miles': 0.0, 'duration_seconds': 0.0,
                                   'driving_seconds': 0.0, 'max_speed_mph': 0.0})
    for session in sessions:
        ordinal = session.get('car_ordinal')
        if ordinal is None:
            continue
        row = grouped[ordinal]
        row['drives'] += 1
        row['distance_miles'] += session.get('distance_miles', 0)
        row['duration_seconds'] += session.get('duration_seconds', 0)
        row['driving_seconds'] += session.get('driving_seconds', session.get('duration_seconds', 0))
        row['max_speed_mph'] = max(row['max_speed_mph'], session.get('max_speed_mph', 0))
    return [dict(car_ordinal=ordinal, name=names.get(str(ordinal), f'Car {ordinal}'), **data)
            for ordinal, data in sorted(grouped.items(), key=lambda item: (-item[1]['distance_miles'], item[0]))]
