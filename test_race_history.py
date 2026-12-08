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

    @staticmethod
    def sprint(seconds, *, start=0.0, finish=None, results_gap=20.0):
        """Telemetry shaped like a recorded sprint: 20 packets a second along a straight road.

        With finish set, the car crosses the line at that race time and Forza then sends a
        results-screen packet (lap 1, final time posted, lap timer stopped at zero).
        """
        def packet(t, clock, lap_clock, lap=0, last=0.0, x=None, speed=45):
            return dict(position_x_m=clock * 45 if x is None else x, position_z_m=0, elapsed_seconds=start + t,
                        speed_mps=speed, throttle=255, brake=0, car_ordinal=2, race_position=1,
                        current_race_time_s=clock, current_lap_s=lap_clock, last_lap_s=last, lap=lap,
                        distance_m=clock * 45)
        end = seconds if finish is None else finish
        packets = [packet(i / 20, i / 20, i / 20) for i in range(int(end * 20) + 1)]
        if finish is not None:
            packets.append(packet(end + results_gap, end + 12, 0, lap=1, last=finish, x=end * 45 + 150, speed=7))
        return packets

    def grid_reset(self, at):
        return dict(self.sprint(1, start=at)[0], speed_mps=0, throttle=0)

    def test_race_again_after_finish_is_not_a_restart(self):
        # Shikisai Sprint, 2026-12-07: finish, results screen, then "race again" at the grid.
        first = self.sprint(0, finish=130.52)
        second = self.sprint(60, start=170)
        packets = first + [self.grid_reset(160)] + second + [self.grid_reset(240)]
        runs = list(extract_runs(SESSION, packets))
        self.assertEqual([run.status for run in runs[:2]], ['incomplete', 'restarted'])
        self.assertTrue(runs[0].finish_transition)
        self.assertFalse(runs[1].finish_transition)
        self.assertAlmostEqual(runs[0].elapsed, 130.52, places=2)
        # The attempt ends at the line, not on the results screen or the reset.
        self.assertAlmostEqual(runs[0].end_seconds, 130.5, places=2)
        self.assertLess(max(point.x for point in runs[0].path), 130.52 * 45 + 1)

    def test_mid_race_restart_without_a_posted_finish_stays_a_restart(self):
        packets = self.sprint(105) + [self.grid_reset(115)] + self.sprint(30, start=116)
        runs = list(extract_runs(SESSION, packets))
        self.assertEqual(runs[0].status, 'restarted')
        self.assertFalse(runs[0].finish_transition)

    def test_restart_right_after_a_lap_change_is_not_a_finish(self):
        # A circuit restarted early in lap 2: the lap timer is running again, so no finish.
        packets = self.sprint(60)
        packets += [dict(packets[-1], elapsed_seconds=60 + i / 20, current_race_time_s=60 + i / 20,
                         current_lap_s=i / 20, last_lap_s=60.0, lap=1) for i in range(1, 40)]
        runs = list(extract_runs(SESSION, packets + [self.grid_reset(75)]))
        self.assertEqual(runs[0].status, 'restarted')
        self.assertFalse(runs[0].finish_transition)

    def test_gauges_normalize_raw_inputs(self):
        normalized = gauge_readings(dict(speed_mph=100, gear=3, throttle=255, brake=0),
                                    dict(steering=-127, power_w=74569.9872))
        self.assertEqual(normalized['steering'], -100)
        self.assertEqual(normalized['throttle'], 100)
        self.assertAlmostEqual(normalized['power_hp'], 100)
        self.assertNotIn('rpm', normalized)
