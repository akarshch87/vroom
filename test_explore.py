import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from analysis_tools import garage_summary, lap_summary
from garage import Garage
from recorder import Recorder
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

    def test_phone_view_requires_secret_and_only_exposes_live_sample(self):
        class FakeRecorder:
            def status(self):
                return {'latest': {'speed_mph': 50, 'gear': 3}, 'session_id': 'private'}
        phone = PhoneView(FakeRecorder())
        phone.thread.start()
        address = f'http://127.0.0.1:{phone.server.server_port}'
        try:
            with self.assertRaises(HTTPError):
                urlopen(address + '/data?token=wrong', timeout=3)
            with urlopen(address + '/data?token=' + phone.secret, timeout=3) as response:
                body = response.read().decode()
                self.assertIn('speed_mph', body)
                self.assertNotIn('session_id', body)
        finally:
            phone.close()
