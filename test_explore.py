import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from analysis_tools import garage_summary, lap_summary
from garage import Garage
from recorder import Recorder, demo_packet, listen
from spotify_link import Spotify
from phone_view import PhoneView
from urllib.request import urlopen
from urllib.error import HTTPError


class ExploreTests(unittest.TestCase):
    def test_lap_observations_do_not_invent_results(self):
        samples = [dict(lap=0, current_lap_s=12, elapsed_seconds=2, speed_mps=10, best_lap_s=0),
                   dict(lap=1, current_lap_s=2, elapsed_seconds=5, speed_mps=20, best_lap_s=60)]
        laps = lap_summary(samples)
        self.assertEqual([x['lap'] for x in laps], [0, 1])
        self.assertIsNone(laps[0]['best_lap_s'])
        self.assertEqual(laps[1]['best_lap_s'], 60)

    def test_garage_groups_known_cars(self):
        items = [dict(car_ordinal=3, distance_miles=1.5, duration_seconds=60, max_speed_mph=100),
                 dict(car_ordinal=3, distance_miles=2.5, duration_seconds=20, max_speed_mph=90),
                 dict(car_ordinal=None)]
        car = garage_summary(items, {'3': 'My car'})[0]
        self.assertEqual((car['name'], car['drives'], car['distance_miles'], car['max_speed_mph']), ('My car', 2, 4, 100))

    def test_car_names_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'test.sqlite3'
            r = Recorder(db)
            Garage(r).rename(3, 'My car')
            r.close()
            r = Recorder(db)
            self.assertEqual(Garage(r).names()['3'], 'My car')
            r.close()

    def test_spotify_translates_current_track(self):
        player = Spotify('abc123')
        with patch.object(player, '_request', return_value={'is_playing': True, 'item': {'name': 'Song', 'artists': [{'name': 'Artist'}]}}):
            self.assertEqual(player.now_playing(), {'state': 'playing', 'title': 'Song', 'artist': 'Artist', 'source': 'Spotify'})
        with patch.object(player, '_request', return_value=None):
            self.assertEqual(player.now_playing()['state'], 'idle')

    def test_spotify_rejects_invalid_action_and_id(self):
        with self.assertRaises(ValueError): Spotify('bad id')
        with self.assertRaises(ValueError): Spotify('valid').control('destroy')

    def test_phone_stream_shows_live_udp_telemetry_and_clears_idle_samples(self):
        def event(response):
            for line in response:
                if line.startswith(b'data: '):
                    return json.loads(line[6:])
            self.fail('Live telemetry stream ended before the next event.')

        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(Path(tmp) / 'drivebook.sqlite3', auto_record=True)
            phone = PhoneView(recorder)
            bound = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            bound.bind(('127.0.0.1', 0))
            udp_address = bound.getsockname()
            cancel = threading.Event()
            receiver = threading.Thread(target=listen, args=(recorder, 0, cancel, bound), daemon=True)
            receiver.start()
            phone.thread.start()
            phone.publisher.start()
            address = f'http://127.0.0.1:{phone.server.server_port}'
            try:
                for path in ('/data', '/stream'):
                    with self.assertRaises(HTTPError) as failure:
                        urlopen(address + path + '?token=wrong', timeout=3)
                    self.assertEqual(failure.exception.code, 404)
                with urlopen(address + '/stream?token=' + phone.secret, timeout=3) as stream:
                    self.assertEqual(event(stream), {'latest': None})
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                        sender.sendto(demo_packet(42), udp_address)
                    frame = event(stream)
                    self.assertEqual(set(frame), {'latest'})
                    self.assertEqual(frame['latest']['timestamp_ms'], 2100)
                    self.assertEqual(frame['latest']['rpm_max'], 9000)
                    self.assertEqual(frame['latest']['tire_temperature_front_left'], 80)
                    self.assertNotIn('position_x_m', frame['latest'])
                    with urlopen(address + '/data?token=' + phone.secret, timeout=3) as response:
                        self.assertEqual(json.load(response), frame)
                    with recorder.lock:
                        recorder.last_packet = time.monotonic() - 4
                    self.assertEqual(event(stream), {'latest': None})
            finally:
                phone.close()
                cancel.set()
                receiver.join(2)
                recorder.close()
