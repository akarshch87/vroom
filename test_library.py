from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import library
from race_history import Run, RunStore, Spot
from race_performance import throttle_pickup


def make_library(folder, rows=3):
    with closing(sqlite3.connect(folder / 'drivebook.sqlite3')) as db, db:
        db.execute('CREATE TABLE sessions (id TEXT PRIMARY KEY)')
        db.executemany('INSERT INTO sessions VALUES (?)', [(str(i),) for i in range(rows)])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.code = self.root / 'code'
        self.code.mkdir()
        (self.code / 'desktop_service.py').write_text('')
        self.target = self.root / 'library'

    def tearDown(self):
        self.temp.cleanup()

    def prepare(self):
        with patch.dict(os.environ, {library.LIBRARY_ENV: str(self.target)}):
            return library.prepare(self.code)

    def test_moves_a_copy_and_leaves_the_original(self):
        make_library(self.code)
        (self.code / 'videos').mkdir()
        (self.code / 'videos' / 'a.mp4').write_bytes(b'video')
        (self.code / 'engineer-ai.json').write_text('{}')
        self.assertEqual(self.prepare(), self.target)
        self.assertEqual(library._counts(self.target / 'drivebook.sqlite3'), {'sessions': 3})
        self.assertTrue((self.code / 'drivebook.sqlite3').exists())
        self.assertEqual((self.target / 'videos' / 'a.mp4').read_bytes(), b'video')
        self.assertTrue((self.target / 'engineer-ai.json').exists())
        self.assertTrue((self.code / library.MOVED_NOTE).exists())

    def test_never_overwrites_an_existing_library(self):
        make_library(self.code, rows=3)
        self.target.mkdir()
        make_library(self.target, rows=9)
        self.prepare()
        self.assertEqual(library._counts(self.target / 'drivebook.sqlite3'), {'sessions': 9})

    def test_an_interrupted_move_finishes_without_overwriting(self):
        make_library(self.code, rows=3)
        with closing(sqlite3.connect(self.code / 'race-engineer.sqlite3')) as db, db:
            db.execute('CREATE TABLE analysis (id TEXT)')
        self.target.mkdir()
        make_library(self.target, rows=9)  # drivebook made it over and has new drives since; the rest didn't
        (self.code / 'videos').mkdir()
        (self.code / 'videos' / 'a.mp4').write_bytes(b'video')
        self.prepare()
        self.assertEqual(library._counts(self.target / 'drivebook.sqlite3'), {'sessions': 9})
        self.assertTrue((self.target / 'videos' / 'a.mp4').exists())
        self.assertTrue((self.target / 'race-engineer.sqlite3').exists())
        self.assertTrue((self.target / library.MIGRATED).exists())

    def test_backup_while_recording_adds_rows(self):
        self.target.mkdir()
        make_library(self.target)
        real = library._counts
        calls = []

        def growing(path):
            calls.append(path)
            counts = real(path)
            # The live library gains a row after the copy was taken.
            return {table: count + 1 for table, count in counts.items()} if Path(path).name == 'drivebook.sqlite3' and len(calls) > 1 else counts
        with patch.object(library, '_counts', side_effect=growing):
            library.Backups(self.target).run()
        self.assertEqual(len(library.Backups(self.target).existing()), 1)

    def test_a_failed_backup_does_not_count(self):
        self.target.mkdir()
        make_library(self.target)
        backups = library.Backups(self.target)
        with patch.object(library, 'copy_database', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                backups.run()
        self.assertEqual(backups.existing(), [])
        self.assertEqual(list((self.target / library.BACKUP_FOLDER).iterdir()), [])
        self.assertTrue(backups.due())

    def test_a_plain_data_folder_stays_put(self):
        plain = self.root / 'appdata'
        plain.mkdir()
        self.assertEqual(library.prepare(plain), plain)

    def test_backups_rotate_and_keep_the_newest(self):
        self.target.mkdir()
        make_library(self.target)
        backups = library.Backups(self.target, keep=2)
        self.assertTrue(backups.due())
        for stamp in ('2026-01-01 0000', '2026-01-02 0000', '2026-01-03 0000'):
            with patch.object(library, 'datetime') as clock:
                clock.now.return_value.strftime.return_value = stamp
                clock.now.return_value.isoformat.return_value = stamp
                backups.run()
        self.assertEqual([item.name for item in backups.existing()], ['2026-01-02 0000', '2026-01-03 0000'])
        self.assertFalse(backups.due())
        self.assertEqual(library._counts(backups.existing()[-1] / 'drivebook.sqlite3'), {'sessions': 3})


class RunStoreTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            store = RunStore(Path(folder) / 'cache.sqlite3')
            run = Run('a' * 32, '2026-01-01', 7, 61.5, 900., (Spot(1, 2, 3, 4, .5, 0), Spot(5, 6, 7, 8, 1, 0, race_time=1.5)),
                      'Finish detected', car_class=5, performance_index=895)
            session = dict(id='a' * 32, ended_at='2026-01-01T00:10:00')
            store.save(session, 'extract_runs', (run,))
            self.assertEqual(store.load(session, 'extract_runs'), (run,))
            self.assertIsNone(store.load(dict(session, ended_at='later'), 'extract_runs'))
            store.forget(session['id'])
            self.assertIsNone(store.load(session, 'extract_runs'))


class ThrottlePickupTests(unittest.TestCase):
    distance = [float(i * 10) for i in range(30)]

    def points(self, throttle):
        return [dict(throttle=value) for value in throttle]

    def test_pickup_before_the_apex_is_found(self):
        throttle = [1, 1, .1, .4, .9, 1, 1, 1, 1, 1] + [1] * 20
        at, flat = throttle_pickup(self.points(throttle), self.distance, 0, 9)
        self.assertFalse(flat)
        self.assertAlmostEqual(at, 30 + 10 * (.75 - .4) / .5)

    def test_flat_out_is_not_missing_data(self):
        self.assertEqual(throttle_pickup(self.points([1] * 30), self.distance, 0, 9), (None, True))

    def test_pickup_just_after_the_corner_counts(self):
        throttle = [1, .2, .2, .2, .2, .2, .2, .2, .2, .2, .3, .9] + [1] * 18
        at, flat = throttle_pickup(self.points(throttle), self.distance, 0, 9)
        self.assertAlmostEqual(at, 100 + 10 * (.75 - .3) / .6)


if __name__ == '__main__':
    unittest.main()
