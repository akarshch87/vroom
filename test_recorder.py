import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

from recorder import PAUSE_SECONDS, Recorder, demo_packet, listen, run_demo
from test_telemetry import fixture


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.rec = Recorder(Path(self.temp.name) / 'drives.sqlite3', interval=0)

    def tearDown(self):
        self.rec.close()
        self.temp.cleanup()

    def test_record_and_replay_across_restart(self):
        session_id = self.rec.start()
        packet = fixture()
        self.rec.accept(packet)
        struct.pack_into('<f', packet, 244, 150.0)
        self.rec.accept(packet)
        self.rec.stop()
        detail = self.rec.detail(session_id)
        self.assertEqual(detail['session']['point_count'], 2)
        self.assertEqual([p['x'] for p in detail['points']], [100.5, 150.0])
        self.assertGreater(detail['session']['distance_miles'], 0)
        self.assertAlmostEqual(detail['session']['max_speed_mph'], 89.5, places=1)
        self.rec.close()
        self.rec = Recorder(Path(self.temp.name) / 'drives.sqlite3')
        self.assertEqual(self.rec.detail(session_id)['session']['point_count'], 2)

    def test_delete_removes_only_that_drive(self):
        kept, removed = [], []
        for bucket in (kept, removed):
            bucket.append(self.rec.start())
            self.rec.accept(fixture())
            self.rec.stop()
        gone = removed[0]
        self.rec.set_video_offset(gone, 1.5)
        self.rec.db.execute('CREATE TABLE IF NOT EXISTS race_names (run TEXT PRIMARY KEY, name TEXT NOT NULL)')
        self.rec.db.execute('INSERT INTO race_names VALUES (?, ?)', (gone + '/12.000', 'Shikisai Sprint'))
        self.rec.db.commit()
        self.rec.delete_session(gone)
        self.assertEqual([s['id'] for s in self.rec.sessions()], kept)
        for table in ('points', 'telemetry_packets', 'video_offsets'):
            self.assertEqual(self.rec.db.execute(f'SELECT COUNT(*) FROM {table} WHERE session_id=?', (gone,)).fetchone()[0], 0)
        self.assertEqual(self.rec.db.execute('SELECT COUNT(*) FROM race_names').fetchone()[0], 0)
        self.assertEqual(self.rec.detail(kept[0])['session']['point_count'], 1)
        with self.assertRaises(ValueError):
            self.rec.delete_session(gone)
        live = self.rec.start()
        with self.assertRaises(ValueError):
            self.rec.delete_session(live)

    def test_automatic_recording_stops_after_idle_and_can_resume(self):
        self.rec.auto_record = True
        self.rec.idle_seconds = 45
        self.rec.accept(fixture(), current=100.0)
        self.assertTrue(self.rec.status()['recording'])
        self.rec.accept(fixture(), current=101.0)
        self.rec.tick(current=145.0)
        self.assertTrue(self.rec.status()['recording'])
        self.rec.tick(current=146.0)
        self.assertFalse(self.rec.status()['recording'])
        self.assertEqual(len(self.rec.sessions()), 1)
        self.rec.accept(fixture(), current=147.0)
        self.assertTrue(self.rec.status()['recording'])
        self.assertEqual(len(self.rec.sessions()), 2)

    def test_driving_time_excludes_pauses_in_live_and_saved_totals(self):
        key = self.rec.start(current=100)
        for sample_time in (100, 101, 115, 116):
            self.rec.accept(fixture(), current=sample_time)
        self.assertEqual(self.rec.status()['active_driving_seconds'], 2)
        self.rec.stop()
        self.assertEqual(self.rec.status()['active_driving_seconds'], 0)
        summary = self.rec.detail(key)['session']
        self.assertEqual(summary['duration_seconds'], 16)
        self.assertEqual(summary['driving_seconds'], 2)

    def test_race_samples_are_denser_than_free_roam_with_a_running_game_clock(self):
        self.rec.interval = .2
        session = self.rec.start(current=0)
        packet = bytearray(demo_packet())
        struct.pack_into('<2f', packet, 304, 0, 600)
        packet[314] = 0
        for clock in (0, .06, .12, .18, .24):
            self.rec.accept(packet, current=clock)
        self.assertEqual(self.rec.detail(session)['session']['point_count'], 2)
        packet[314] = 1
        for clock in (.30, .36, .42):
            self.rec.accept(packet, current=clock)
        self.rec.stop()
        self.assertEqual(self.rec.detail(session)['session']['point_count'], 5)

    def test_complete_packets_are_preserved_across_restart(self):
        session = self.rec.start(current=100)
        packet = fixture()
        self.rec.accept(packet, current=101)
        packet[10] = 0
        self.rec.stop()
        self.rec.close()
        self.rec = Recorder(Path(self.temp.name) / 'drives.sqlite3')
        samples = self.rec.telemetry_samples(session)
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]['elapsed_seconds'], 1)
        self.assertEqual(samples[0]['car_ordinal'], 123)
        self.assertEqual(self.rec.telemetry_samples('bad'), [])
        self.assertEqual(self.rec.telemetry_at(session, 1.2)['car_ordinal'], 123)
        self.assertIsNone(self.rec.telemetry_at('bad', 0))

    def test_full_rate_batches_keep_every_packet_and_support_replay_windows(self):
        self.rec.close()
        db_path = Path(self.temp.name) / 'drives.sqlite3'
        self.rec = Recorder(db_path, interval=0, batch_writes=True)
        key = self.rec.start(current=0)
        packets = [demo_packet(index) for index in range(145)]
        for index, packet in enumerate(packets):
            self.rec.accept(packet, current=index / 144)

        self.rec.stop()
        self.rec.close()
        self.rec = Recorder(db_path)
        saved = self.rec.db.execute('SELECT packet FROM telemetry_packets WHERE session_id=? ORDER BY elapsed_seconds', (key,))
        self.assertEqual([row[0] for row in saved], packets)
        self.assertEqual(self.rec.detail(key)['session']['point_count'], 145)
        overview = self.rec.detail(key, max_points=12)['points']
        self.assertLessEqual(len(overview), 12)
        self.assertEqual((overview[0]['elapsed_seconds'], overview[-1]['elapsed_seconds']), (0, 1))
        bounds = (0.25, 0.5)
        points = self.rec.route_points(key, bounds=bounds)
        telemetry = self.rec.telemetry_samples(key, bounds=bounds)
        self.assertEqual([point['elapsed_seconds'] for point in points], [sample['elapsed_seconds'] for sample in telemetry])
        self.assertEqual(len(telemetry), 37)
        self.assertEqual(self.rec.telemetry_at(key, 0.497)['elapsed_seconds'], 0.5)

    def test_pause_menu_keeps_the_drive_going(self):
        self.rec.auto_record = True
        self.rec.idle_seconds = 45
        paused = bytearray(fixture())
        struct.pack_into('<i', paused, 0, 0)  # Forza says "not driving" while paused or in a menu.
        self.rec.accept(fixture(), current=100.0)
        for second in range(101, 400, 5):
            self.rec.accept(bytes(paused), current=float(second))
        self.assertTrue(self.rec.status()['recording'])
        self.rec.accept(fixture(), current=400.0)
        self.assertEqual(len(self.rec.sessions()), 1)
        # Paused for longer than PAUSE_SECONDS: the drive ends.
        for second in range(401, 401 + PAUSE_SECONDS + 10, 30):
            self.rec.accept(bytes(paused), current=float(second))
        self.assertFalse(self.rec.status()['recording'])

    def test_drive_waits_out_lost_data_while_a_video_records(self):
        self.rec.auto_record = True
        self.rec.idle_seconds = 45
        self.rec.keep_alive = lambda: True
        self.rec.accept(fixture(), current=100.0)
        self.rec.tick(current=300.0)
        self.assertTrue(self.rec.status()['recording'])
        self.rec.tick(current=100.0 + PAUSE_SECONDS + 1)
        self.assertFalse(self.rec.status()['recording'])

    def test_manually_stopped_auto_session_stays_stopped_until_idle(self):
        self.rec.auto_record = True
        self.rec.idle_seconds = 45
        self.rec.accept(fixture(), current=100.0)
        self.rec.stop()
        self.rec.accept(fixture(), current=101.0)
        self.assertFalse(self.rec.status()['recording'])
        self.rec.tick(current=146.0)
        self.rec.accept(fixture(), current=147.0)
        self.assertTrue(self.rec.status()['recording'])

    def test_music_is_saved_once_per_change_and_only_during_drive(self):
        track = {'state':'playing','title':'Example','artist':'Artist','source':'player',
                 'observed_at':'2026-01-01T00:00:00+00:00'}
        self.rec.record_music(track)
        session = self.rec.start(current=100)
        self.rec.record_music(track, current=102)
        self.rec.record_music(track, current=103)
        self.rec.record_music(dict(track, title='Next song'), current=104)
        self.rec.record_music({'state':'stopped'}, current=104.5)
        self.rec.record_music(dict(track, title='Next song'), current=104.75)
        self.rec.record_music({'state':'unavailable'}, current=105)
        self.rec.stop()
        events = self.rec.detail(session)['music']
        self.assertEqual([e['title'] for e in events], ['Example', 'Next song', 'Next song'])
        self.assertEqual([e['elapsed_seconds'] for e in events], [2, 4, 4.75])
        self.rec.record_music(track, current=106)
        self.assertEqual(len(self.rec.detail(session)['music']), 3)

    def test_recovery_ends_interrupted_session_at_last_sample(self):
        from datetime import datetime
        session = self.rec.start(current=100)
        self.rec.accept(fixture(), current=103)
        self.rec.db.close()  # Simulate abrupt process termination without stop().
        self.rec = Recorder(Path(self.temp.name) / 'drives.sqlite3')
        saved = self.rec.detail(session)['session']
        elapsed = (datetime.fromisoformat(saved['ended_at']) - datetime.fromisoformat(saved['started_at'])).total_seconds()
        self.assertEqual(elapsed, 3)

    def test_invalid_packets_and_recording_state(self):
        with self.assertRaises(ValueError):
            self.rec.accept(b'bad')
        self.assertEqual(self.rec.sessions(), [])
        self.rec.start()
        with self.assertRaises(ValueError):
            self.rec.start()
        self.rec.stop()
        with self.assertRaises(ValueError):
            self.rec.stop()
        self.assertIsNone(self.rec.detail('../../bad'))

    def test_real_udp_ingestion(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
        probe.close()
        stop = threading.Event()
        worker = threading.Thread(target=listen, args=(self.rec, port, stop), daemon=True)
        worker.start()
        self.rec.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                deadline = time.monotonic() + 3
                while not self.rec.sessions()[0]['point_count'] and time.monotonic() < deadline:
                    sender.sendto(bytes(fixture()), ('127.0.0.1', port))
                    time.sleep(0.05)
            self.assertTrue(self.rec.status()['receiving'])
            self.assertGreater(self.rec.sessions()[0]['point_count'], 0)
        finally:
            stop.set()
            worker.join(timeout=2)

    def test_udp_forwarding_relays_original_datagram(self):
        destination = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        destination.bind(('127.0.0.1', 0))
        destination.settimeout(.1)
        port = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        port.bind(('127.0.0.1', 0))
        listen_port = port.getsockname()[1]
        port.close()
        stop = threading.Event()
        worker = threading.Thread(target=listen,
            args=(self.rec, listen_port, stop),
            kwargs={'forward_to': destination.getsockname()}, daemon=True)
        worker.start()
        payload = bytes(fixture())
        try:
            # The listener binds on its own thread: keep sending until it is up, instead of racing it once.
            forwarded = None
            deadline = time.monotonic() + 3
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                while forwarded is None and time.monotonic() < deadline:
                    sender.sendto(payload, ('127.0.0.1', listen_port))
                    try:
                        forwarded, _ = destination.recvfrom(4096)
                    except socket.timeout:
                        pass
            self.assertEqual(forwarded, payload)
            deadline = time.monotonic() + 1
            while not self.rec.status()['receiving'] and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(self.rec.status()['receiving'])
        finally:
            stop.set()
            worker.join(timeout=2)
            destination.close()

    def test_demo_mode_generates_recordable_packets(self):
        self.rec.auto_record = True
        stop = threading.Event()
        worker = threading.Thread(target=run_demo, args=(self.rec, stop, 0.01), daemon=True)
        worker.start()
        # Wait for packets rather than a fixed time: opening the first session can take longer
        # than the 10 ms packet interval on a busy Windows runner.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            session = self.rec.status()['session_id']
            if session and len(self.rec.telemetry_samples(session)) >= 2:
                break
            time.sleep(0.01)
        stop.set()
        worker.join(timeout=2)
        self.assertTrue(self.rec.status()['recording'])
        session = self.rec.status()['session_id']
        samples = self.rec.telemetry_samples(session)
        self.assertGreaterEqual(len(samples), 2)
        self.assertEqual(samples[0]['position_x_m'], 0.0)
        self.assertEqual(samples[0]['car_ordinal'], 123)



if __name__ == '__main__':
    unittest.main()
