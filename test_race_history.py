from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from race_history import (RaceHistory, Spot, build_run, compatible_references, corner_comparison, extract_runs,
                          identify_course, matched_point, same_course, sector_comparison)
from recorder import Recorder
from telemetry_panel import gauge_readings


SESSION = {'id': 'test', 'started_at': '2026-12-05', 'car_ordinal': 2}


def course(t=1, offset=0):
    return [Spot(offset + min(i, 20) * 12, max(0, i - 20) * 10, i * .5 * t, 55, .8, .24)
            for i in range(41)]


class RaceTests(unittest.TestCase):
    def test_match_direction_and_corner_time_by_distance(self):
        fast = build_run(SESSION, course(), 'Timed lap')
        slow = build_run(SESSION, course(1.2), 'Timed lap')
        shifted = build_run(SESSION, course(offset=400), 'Timed lap')
        reverse = build_run(SESSION, [Spot(p.x, p.z, 20 - p.t, p.mph, p.throttle, p.brake)
                                      for p in reversed(course())], 'Timed lap')
        self.assertTrue(same_course(fast, slow))
        self.assertFalse(same_course(fast, shifted))
        self.assertFalse(same_course(fast, reverse))
        turns = corner_comparison(slow, fast)
        self.assertEqual(len(turns), 1)
        self.assertGreater(turns[0].delta, 0)
        self.assertAlmostEqual(turns[0].brake_pct, 24)
        self.assertAlmostEqual(sum(sector[2] for sector in sector_comparison(slow, fast)), 4)
        self.assertEqual(matched_point(fast, 40), (120, 120, 0))

    def test_named_course_requires_start_and_extent(self):
        run = build_run(SESSION, course(), 'Finish detected')
        route = dict(name='Test Sprint', start=(0, 0), span=(240, 200), kind='sprint')
        wrong = dict(route, name='Wrong', span=(995, 1200))
        self.assertEqual(identify_course(run, [route, wrong]), 'Test Sprint')
        self.assertIsNone(identify_course(run, [route, dict(route, name='Ambiguous')]))

    def test_references_exclude_selected_attempt_restarts_and_other_routes(self):
        run = replace(build_run(SESSION, course(), 'Finish detected'), race_id='course', comparable=True)
        other = replace(run, session='other', car=5)
        restarted = replace(run, session='restarted', comparable=False)
        distant = replace(build_run(SESSION, course(offset=400), 'Finish detected'),
                          race_id='course', session='distant', comparable=True)
        self.assertEqual(compatible_references(run, [run, other, restarted, distant]), [other])
        self.assertEqual(compatible_references(restarted, [run]), [])

    def test_corner_comparison_measures_brake_and_throttle_positions(self):
        reference = build_run(SESSION, course(), 'Finish detected')
        corner = corner_comparison(reference, reference)[0]
        entry, turn, exit = (reference.path[i].t for i in (corner.start, corner.turn, corner.end))
        def inputs(brake_from, throttle_from):
            return [dict(elapsed_seconds=time, brake=180 if brake_from <= time < turn else 0,
                         throttle=230 if time >= throttle_from else 0) for time in (i / 100 for i in range(2001))]
        first = inputs(entry + (turn - entry) * .2, turn + (exit - turn) * .2)
        second = inputs(entry + (turn - entry) * .7, turn + (exit - turn) * .7)
        result = corner_comparison(reference, reference, second, first)[0]
        self.assertGreater(result.brake_delta_m, 0)
        self.assertGreater(result.throttle_delta_m, 0)
        self.assertIsNone(corner_comparison(reference, reference, second)[0].brake_delta_m)

    def test_historical_time_persists_without_creating_a_replay(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'recordings.sqlite3'
            rec = Recorder(db)
            try:
                history = RaceHistory(rec)
                race = history.routes()[0]['id']
                for _ in range(2):
                    rows = history.save_historical_time(race, 'Test car', 'rivals', 129.372, '2026-12-05')
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]['source'], 'rivals')
                self.assertEqual(history.named_groups(rec.sessions()), {})
                with self.assertRaises(ValueError):
                    history.save_historical_time(race, 'Test car', 'rivals', float('nan'), None)
            finally:
                rec.close()
            rec = Recorder(db)
            try:
                self.assertEqual(RaceHistory(rec).historical_times(), rows)
            finally:
                rec.close()

    def test_race_detection_uses_event_telemetry_instead_of_free_roam(self):
        packets = [dict(position_x_m=p.x, position_z_m=p.z, elapsed_seconds=p.t, speed_mps=31,
                        throttle=200, brake=15, car_ordinal=2, race_position=0, current_race_time_s=p.t,
                        current_lap_s=0, last_lap_s=0, lap=0, distance_m=i * 11)
                   for i, p in enumerate(course())]
        self.assertEqual(list(extract_runs(SESSION, packets)), [])
        for packet in packets:
            packet.update(race_position=3)
        self.assertEqual(list(extract_runs(SESSION, packets))[0].verdict, 'Finish unconfirmed')

    def test_gauges_normalize_raw_inputs(self):
        normalized = gauge_readings(dict(speed_mph=100, gear=3, throttle=255, brake=0),
                                    dict(steering=-127, power_w=74569.9872))
        self.assertEqual(normalized['steering'], -100)
        self.assertEqual(normalized['throttle'], 100)
        self.assertAlmostEqual(normalized['power_hp'], 100)
        self.assertNotIn('rpm', normalized)
