from contextlib import closing
import math
from pathlib import Path
import random
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from race_engineer import Engineer, answer, unknown_groups
from race_geometry import geometry, TrackMatcher
from race_history import build_run, packet_spot
from race_models import chronology, train
from race_performance import PACKET_FIELDS, brake_onset, steady_peak, locked, speed_at, split_measurements, stitched, theoretical, timing_rows, turn_progress, vehicle_stats


def line(x, z, stop_x, stop_z, count=50):
    return [(x + (stop_x - x) * i / count, z + (stop_z - z) * i / count) for i in range(count)]


def arc(x, z, radius, start, end, count=60):
    return [(x + radius * math.cos(math.radians(start + (end - start) * i / count)),
             z + radius * math.sin(math.radians(start + (end - start) * i / count))) for i in range(count)]


def packets(route, duration=20, offset=0):
    rows = []
    for i, (x, z) in enumerate(route):
        seconds = duration * i / (len(route) - 1)
        row = dict.fromkeys(PACKET_FIELDS, 0.)
        row.update(clock=seconds, elapsed_seconds=seconds + offset, current_race_time_s=seconds, race_position=1,
                   speed_mps=25 + i % 5, rpm=5500, gear=4, car_class=3, car_performance_index=750,
                   position_x_m=x, position_z_m=z, throttle=.6, brake=.2)
        rows.append(row)
    return rows


def as_run(samples, key='a' * 32, valid=True):
    from dataclasses import replace
    session = {'id': key, 'started_at': '2026-12-07T12:00:00+00:00', 'car_ordinal': 1}
    run = build_run(session, [packet_spot(row, row['clock']) for row in samples], 'test')
    return replace(run, started_at=session['started_at'], comparable=valid, start_seen=True,
                   finish_transition=valid, elapsed=samples[-1]['clock'])


class GeometryTests(unittest.TestCase):
    def test_straight_and_classifications(self):
        self.assertEqual(geometry(packets(line(0, 0, 300, 0)))['corners'], [])
        hairpin = line(-100, -22, 0, -22) + arc(0, 0, 22, -90, 90) + line(0, 22, -100, 22)
        corners = geometry(packets(hairpin))['corners']
        self.assertEqual([corner['kind'] for corner in corners], ['Hairpin'])
        sweep = line(-80, -100, 0, -100) + arc(0, 0, 100, -90, -50)
        self.assertEqual(geometry(packets(sweep))['corners'][0]['kind'], 'Sweeper')
        chicane = arc(0, 0, 30, -90, -45) + arc(42.43, -42.43, 30, 135, 90) + line(42.43, -12.43, 120, -12.43)
        self.assertEqual([c['kind'] for c in geometry(packets(chicane))['corners']], ['Chicane', 'Chicane'])

    def test_direction_and_repeated_crossings(self):
        figure_eight = [(math.sin(i * math.pi / 180) * 112, math.sin(i * math.pi / 90) * 72)
                        for i in range(721)]
        fast = packets(figure_eight, 48, 42)
        track = geometry(packets(figure_eight, 65))
        matcher = TrackMatcher(track)
        aligned = matcher.align(fast, 48, True)
        self.assertTrue(aligned['valid'], aligned['coverage'])
        self.assertGreater(aligned['coverage'], .98)
        middle = next(point['clock'] for i, point in enumerate(aligned['points'])
                      if i >= len(track['route']) // 2 and point)
        self.assertAlmostEqual(middle, 24, delta=.5)
        self.assertFalse(matcher.align(packets(list(reversed(figure_eight)), 48), 48, True)['valid'])

    def test_noise_gaps_and_partial_race(self):
        route = line(0, 0, 440, 0, 500)
        track = geometry(packets(route))
        randomizer = random.Random(7)
        rows = packets([(x, z + randomizer.uniform(-.9, .9)) for x, z in route])
        match = TrackMatcher(track)
        self.assertTrue(match.align(rows, 20, True)['valid'])
        self.assertFalse(match.align(rows[:250], 10, False)['valid'])
        gaps = match.align(rows[:160] + rows[280:], 20, True)
        self.assertTrue(gaps['gaps'])
        self.assertFalse(gaps['valid'])

    def test_race_again_from_another_grid_slot_still_lines_up(self):
        # Shikisai Sprint: the course was mapped from a start 72 m behind where "race again" puts the car.
        route = line(0, 0, 1500, 0, 1500) + arc(1500, 300, 300, -90, 0, 120) + line(1800, 300, 1800, 1500, 1200)
        track = geometry(packets(route, 90))
        later = [point for point in route if point[0] >= 72 or point[1] > 0]
        rows = packets(later, 86)
        aligned = TrackMatcher(track).align(rows, 86, True)
        self.assertTrue(aligned['valid'], aligned['coverage'])
        self.assertIsNone(aligned['points'][0])
        self.assertAlmostEqual(aligned['points'][-1]['clock'], 86, places=3)
        # A car that joins the route far down it has not started the race there.
        self.assertFalse(TrackMatcher(track).align(packets(route[400:], 60), 60, True)['valid'])

    def test_sector_deltas_reconcile(self):
        route = line(-100, -22, 0, -22) + arc(0, 0, 22, -90, 90) + line(0, 22, -100, 22)
        slow, fast = packets(route, 26), packets(route, 23, 50)
        track = geometry(slow)
        matcher = TrackMatcher(track)
        splits = []
        for rows in (slow, fast):
            aligned = matcher.align(rows, rows[-1]['clock'], True)
            self.assertTrue(aligned['valid'])
            splits.append({'splits': [split_measurements(track, aligned, s['start'], s['end']) for s in track['sectors']]})
        totals = list(timing_rows(track, *splits))
        self.assertAlmostEqual(sum(item['delta'] for item in totals), 3.)
        self.assertEqual(len([item for item in totals if item['corner']]), 1)
        self.assertTrue(all(item['current']['valid'] for item in totals))

    def test_unknown_course_needs_independent_completion_evidence(self):
        route = packets(line(0, 0, 400, 0, 100))
        first, second = as_run(route), as_run(route, 'b' * 32)
        single = unknown_groups([first])
        paired = unknown_groups([second, first])
        self.assertEqual(list(single), list(paired))
        self.assertFalse(next(iter(single.values()))[0].comparable)
        self.assertTrue(all(run.comparable for run in next(iter(paired.values()))))


class VehicleTests(unittest.TestCase):
    def test_power_and_torque_are_observed_not_catalog_ratings(self):
        rows = packets(line(0, 0, 120, 0, 3))
        rows[0].update(rpm_max=8000, rpm_idle=900, drivetrain=2, cylinders=6, car_group=4)
        rows[1].update(power_w=210_000, torque_nm=390, boost_psi=15)
        rows[2].update(power_w=320_000, torque_nm=370, boost_psi=13, rpm=7480)
        detail = vehicle_stats(rows)
        self.assertEqual((detail['peak_power'], detail['peak_torque'], detail['peak_boost']), (320_000, 390, 15))
        self.assertEqual((detail['drivetrain'], detail['cylinders'], detail['redline'], detail['peak_rpm']), (2, 6, 8000, 7480))
        self.assertIsNone(vehicle_stats([]))


class BrakeOnsetTests(unittest.TestCase):
    distance = [i * 10. for i in range(40)]

    def onset(self, brakes, floor=None):
        return brake_onset([dict(brake=b) for b in brakes], self.distance, 15, 20, floor)

    def test_braking_before_the_start_line_is_found(self):
        self.assertEqual(self.onset([0] * 5 + [1] * 8 + [0] * 27)[1], False)
        self.assertAlmostEqual(self.onset([0] * 5 + [1] * 8 + [0] * 27)[0], -109.2)

    def test_short_release_joins_the_zone_and_the_main_zone_wins(self):
        # A short tap well before, then a long zone with one short release: the long zone is the brake point.
        self.assertAlmostEqual(self.onset([0] * 3 + [1] * 2 + [0] * 6 + [1] * 2 + [0] + [1] * 3 + [0] * 23)[0], -49.2)

    def test_a_tap_mid_turn_does_not_hide_the_main_braking(self):
        self.assertAlmostEqual(self.onset([0] * 5 + [1] * 8 + [0] * 4 + [1] + [0] * 22)[0], -109.2)

    def test_search_stops_at_the_previous_turn(self):
        # Still braking from the turn before where the search stops: carried, no brake point of its own.
        self.assertEqual(self.onset([1] * 14 + [0] * 26, floor=8), (None, True))

    def test_no_brake(self):
        self.assertEqual(self.onset([0] * 40), (None, False))

    def test_one_packet_spikes_are_not_peaks(self):
        # Old drives save about 5 readings a second: a two-reading jolt (11.1 g then 5.1 g) must not count.
        points = [dict(clock=i / 5, g=v) for i, v in enumerate([2.5, 3.0, 3.4, 11.1, 5.11, 2.5, 2.8, 2.6])]
        self.assertEqual(steady_peak(points, 'g'), 3.4)

    def test_speed_at_reads_between_points(self):
        points = [dict(speed_mps=float(i)) for i in range(5)]
        self.assertAlmostEqual(speed_at(points, [0., 10., 20., 30., 40.], 25.), 2.5)


class TheoryTests(unittest.TestCase):
    @staticmethod
    def attempt(key, speeds, times, config):
        first, second = times
        return dict(key=key, config=config, valid=True, session=key, elapsed=first + second,
                    bounds=[[0, 1], [1, 2]], route=[[0, 0, 0, speeds[0]], [first, 4, 0, speeds[1]],
                    [first + second, 8, 0, speeds[-1]]], splits=[
                        dict(valid=True, collision=False, entry_speed=a, exit_speed=b, start=2,
                             start_rpm=4000, end_rpm=4000, seconds=t)
                        for a, b, t in zip(speeds, speeds[1:], times)])

    def test_incompatible_and_compatible_ghosts(self):
        a = self.attempt('a', [30, 30, 30], [2, 5], [1, 2, 750])
        b = self.attempt('b', [20, 20, 20], [4, 2], [1, 2, 750])
        c = self.attempt('c', [29, 29, 29], [4, 3], [1, 2, 750])
        damaged = self.attempt('d', [30, 30, 30], [1, 1], [1, 2, 750])
        damaged['valid'] = False
        result = theoretical([a, b, c, damaged], 'car', a['config'])
        self.assertEqual((result['raw'], result['estimate'], result['best']), (4, 5, 6))
        self.assertEqual([s['key'] for s in result['sectors']], ['a', 'c'])
        self.assertEqual([p[0] for p in result['ghost']], [0, 2, 5])

    def test_turn_progress_and_vroomie_tool(self):
        runs = [self.attempt(key, [30, 30, 30], times, [1, 2, 750]) for key, times in (('a', [4, 5]), ('b', [3, 5.2]), ('c', [3.5, 4.4]))]
        for i, attempt in enumerate(runs):
            attempt['date'] = f'2026-01-0{i + 1}'
        track = dict(sectors=[dict(corner=1), dict(corner=2)])
        progress = turn_progress(runs, track, [1, 2, 750])
        self.assertEqual(progress['runs'], 3)
        t1, t2 = progress['turns']
        self.assertEqual((t1['first_s'], t1['best_run_s'], t1['first_to_best_s']), (4, 3.5, -.5))  # best run overall is c
        self.assertEqual(t2['first_to_latest_s'], -.6)
        from engineer_ai import Toolbox
        result = Toolbox(dict(splits=[], profile=dict(progress=progress))).call('turn_progress', {'compare': 'first_vs_latest'})
        self.assertEqual([row['split'] for row in result['turns']], ['T2', 'T1'])
        self.assertEqual(result['faster_turns'], 2)

    def test_stitched_lap_joins_the_chosen_parts(self):
        a = self.attempt('a', [30, 30, 30], [2, 5], [1, 2, 750])
        c = self.attempt('c', [29, 29, 29], [4, 3], [1, 2, 750])
        for attempt in (a, c):
            attempt['date'] = '2026-01-01'
        ideal = theoretical([a, c], 'car', a['config'])
        lap = stitched([a, c], ideal, a)
        self.assertEqual(lap['elapsed'], 5)
        self.assertEqual([point[0] for point in lap['route']], [0, 2, 5])
        self.assertEqual([split['seconds'] for split in lap['splits']], [2, 3])
        self.assertEqual(lap['route'][2][3], 29)  # the second part's own telemetry
        self.assertIsNone(stitched([a, c], None, a))


class PersistenceTests(unittest.TestCase):
    def test_cache_and_grounded_report(self):
        route = line(-100, -22, 0, -22) + arc(0, 0, 22, -90, 90) + line(0, 22, -100, 22)
        a, b = packets(route, 26), packets(route, 23)
        one, two = as_run(a), as_run(b, 'b' * 32)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            historic = path / 'drivebook.sqlite3'
            with closing(sqlite3.connect(historic)) as db, db:
                db.execute('CREATE TABLE old_sessions (id TEXT)')
                db.execute("INSERT INTO old_sessions VALUES ('keep')")
            original = historic.read_bytes()
            engine = Engineer(path)
            with patch.object(engine, 'packets', side_effect=lambda run: (a if run == one else b, [1, 3, 750])):
                result = engine.review(one, [two], two.key, 'car')
                replay = engine.review(one, [two], two.key, 'car')
            self.assertEqual(result['track']['id'], replay['track']['id'])
            self.assertEqual(historic.read_bytes(), original)
            self.assertAlmostEqual(result['finish'], 3.)
            self.assertAlmostEqual(result['residual'], 0.)
            for item in result['debrief']['evidence']:
                self.assertIn(item['time'], [row['current']['start'] for row in result['splits']])
            self.assertTrue(answer(result, 'Where did I lose time?')['evidence'])
            self.assertIn('aligned attempts', answer(result, 'How have I improved?')['text'])
            report = answer(result, 'Explain turn 1')
            row = next(row for row in result['splits'] if row['corner'] == 1)
            self.assertIn(f"{row['delta']:+.2f} s", report['text'])
            self.assertEqual(result['models']['status'], 'insufficient data')
            with patch.object(engine, 'packets', side_effect=lambda run: (a if run == one else b, [1, 3, 750])):
                best = engine.review(one, [two], 'ideal', 'car')
            self.assertEqual(best['comparison'], 'ideal')
            self.assertAlmostEqual(best['finish'], one.elapsed - best['ideal']['estimate'])
            self.assertTrue(any(point for point in best['reference']))

    def test_overview_lists_every_attempt_per_corner(self):
        route = line(-100, -22, 0, -22) + arc(0, 0, 22, -90, 90) + line(0, 22, -100, 22)
        a, b = packets(route, 26), packets(route, 23)
        one, two = as_run(a), as_run(b, 'b' * 32)
        with tempfile.TemporaryDirectory() as directory:
            engine = Engineer(Path(directory))
            with patch.object(engine, 'packets', side_effect=lambda run: (a if run == one else b, [1, 3, 750])):
                result = engine.overview([one, two])
        self.assertIsNone(result['status'])
        self.assertEqual(len(result['runs']), 2)
        corner = next(row for row in result['splits'] if row['corner'] == 1)
        self.assertEqual(sorted(row['run'] for row in corner['rows']), [0, 1])
        self.assertTrue(all('lockup' in row and 'seconds' in row for row in corner['rows']))
        self.assertEqual(result['best'], min((one, two), key=lambda run: run.elapsed).key)

    def test_lockup_needs_a_sustained_locked_wheel_under_braking(self):
        wheels = ('front_left', 'front_right', 'rear_left', 'rear_right')
        def point(clock, brake, slip):
            return dict(clock=clock, brake=brake, **{f'tire_slip_ratio_{w}': slip if w == 'front_left' else 0. for w in wheels})
        self.assertTrue(locked([point(t / 20, .8, -3.) for t in range(10)]))
        self.assertFalse(locked([point(t / 20, .8, -3. if t % 2 else 0.) for t in range(10)]))  # Flickers, not held.
        self.assertFalse(locked([point(t / 20, .0, -3.) for t in range(10)]))  # No brake.

    def test_model_split_has_no_run_leakage(self):
        rows = [dict(session='one recording', attempt=str(i // 2), date=f'{i // 2:02d}', collision=False, vertical=0) for i in range(12)]
        a, b = chronology(rows)
        self.assertTrue(a and b)  # one long recording still splits, by run
        self.assertFalse({r['attempt'] for r in a} & {r['attempt'] for r in b})
        self.assertLess(max(r['date'] for r in a), min(r['date'] for r in b))
        self.assertIsNone(train(rows)['model'])

    def test_model_must_beat_per_corner_holdout_median(self):
        rows = []
        for session in range(30):
            for corner in range(3):
                speed = 18 + (session * 7 % 17)
                rows.append(dict(session='one recording', attempt=str(session), date=f'{session:02d}', corner=corner, entry_speed=speed,
                                 length=40 + 3 * corner, angle=42 + 4 * corner, pi=750, car_class=4,
                                 seconds=7 + .2 * corner - .12 * speed, collision=False, vertical=2,
                                 brake_peak=.3, brake_duration=.5, steering_peak=.4,
                                 corrections=1, slip_ratio=.1, line_error=2))
        fitted = train(rows)
        self.assertEqual(fitted['status'], 'validated')
        self.assertLess(fitted['validation']['model']['mae'], fitted['validation']['baseline']['mae'])
        for row in rows:
            row['seconds'] = 2 + row['corner']
        self.assertEqual(train(rows)['status'], 'baseline retained')


if __name__ == '__main__':
    unittest.main()
