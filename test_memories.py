import tempfile
import unittest
from pathlib import Path

from memories import Memories
from recorder import Recorder


class MemoriesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'drives.sqlite3'
        self.recorder = Recorder(self.path)
        self.memories = Memories(self.recorder)
        self.first = self.recorder.start(current=1)
        self.recorder.stop()
        self.second = self.recorder.start(current=2)
        self.recorder.stop()

    def tearDown(self):
        self.recorder.close()
        self.temp.cleanup()

    def test_notes_and_favorites_are_per_drive_and_partial_updates_preserve_fields(self):
        self.assertEqual(self.memories.get(self.first), {'note': '', 'favorite': False, 'name': ''})
        self.memories.save(self.first, note='Smooth lap; try a later brake point')
        self.memories.save(self.first, favorite=True)
        self.memories.save(self.second, note='Rainy conditions')
        self.assertEqual(self.memories.get(self.first),
                         {'note': 'Smooth lap; try a later brake point', 'favorite': True, 'name': ''})
        self.assertEqual(self.memories.get(self.second),
                         {'note': 'Rainy conditions', 'favorite': False, 'name': ''})
        self.memories.save(self.first, note='')
        self.assertEqual(self.memories.get(self.first), {'note': '', 'favorite': True, 'name': ''})

    def test_memories_survive_restart_without_changing_recorded_sessions(self):
        before = self.recorder.sessions()
        self.memories.save(self.first, note='Keep this route', favorite=True, name='  Sunset run  ')
        self.recorder.close()
        self.recorder = Recorder(self.path)
        self.memories = Memories(self.recorder)
        self.assertEqual(self.memories.get(self.first),
                         {'note': 'Keep this route', 'favorite': True, 'name': 'Sunset run'})
        self.assertEqual(self.recorder.sessions(), before)

    def test_unknown_and_malformed_ids_are_handled(self):
        self.assertEqual(self.memories.get('bad'), {'note': '', 'favorite': False, 'name': ''})
        with self.assertRaises(ValueError):
            self.memories.save('bad', note='no')
        with self.assertRaises(ValueError):
            self.memories.save('0' * 32, favorite=True)

    def test_note_length_is_bounded(self):
        saved = self.memories.save(self.first, note='x' * 5000)
        self.assertEqual(len(saved['note']), 4000)


if __name__ == '__main__':
    unittest.main()
