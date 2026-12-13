import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from recording_storage import RecordingStorage
from video_library import VideoLibrary


class FakeProcess:
    def __init__(self, args, **kwargs):
        self.args = args
        self.returncode = None
        self.stdin = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = 0
        Path(self.args[-1]).write_bytes(b"mp4")
        return 0


class FailingProcess(FakeProcess):
    def wait(self, timeout=None):
        self.returncode = 1
        Path(self.args[-1]).write_bytes(b"pieces")
        return 1


def fake_remux(command, **kwargs):
    Path(command[-1]).write_bytes(Path(command[command.index('-i') + 1]).read_bytes() + b"+fixed")
    return CompletedProcess(command, 0)


class VideoLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.opened = []
        self.lib = VideoLibrary(self.temp.name, popen=FakeProcess,
                                ffmpeg_finder=lambda: "ffmpeg.exe", platform="nt",
                                opener=lambda path: self.opened.append(path))
        self.session = "a" * 32

    def tearDown(self):
        self.temp.cleanup()

    def test_capture_is_bound_to_drive_and_can_be_played(self):
        proc = self.lib.start(self.session)
        self.assertIn("-n", proc.args)
        self.assertIn("h264_nvenc", proc.args)
        info = self.lib.capture_info(self.session)
        self.assertEqual(info.target_fps, 60)
        self.assertFalse(self.lib.has_video(self.session))
        self.assertNotIn("-t", proc.args)
        self.assertTrue(self.lib.is_recording)
        output = self.lib.stop()
        self.assertFalse(self.lib.is_recording)
        self.assertEqual(output.name, self.session + ".mp4")
        self.assertTrue(output.is_file())
        self.lib.playback(self.session)
        self.assertEqual(self.opened, [str(output)])

    def test_video_that_closes_badly_is_repaired_not_deleted(self):
        lib = VideoLibrary(self.temp.name, popen=FailingProcess, ffmpeg_finder=lambda: "ffmpeg.exe",
                           platform="nt", run=fake_remux)
        lib.start(self.session)
        output = lib.stop()
        self.assertEqual(output.read_bytes(), b"pieces+fixed")
        self.assertIn("problem", lib.problem)
        self.assertEqual(list(Path(self.temp.name).glob(".*")), [])

    def test_unrepairable_video_is_kept_on_disk(self):
        def broken(command, **kwargs):
            raise OSError("no ffmpeg")
        lib = VideoLibrary(self.temp.name, popen=FailingProcess, ffmpeg_finder=lambda: "ffmpeg.exe",
                           platform="nt", run=broken)
        lib.start(self.session)
        with self.assertRaisesRegex(RuntimeError, "kept"):
            lib.stop()
        kept = list(Path(self.temp.name).glob(".*.part.mp4"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_bytes(), b"pieces")

    def test_recording_cut_off_by_a_crash_is_found_and_repaired(self):
        lib = VideoLibrary(self.temp.name, ffmpeg_finder=lambda: "ffmpeg.exe", platform="nt", run=fake_remux)
        staging = Path(self.temp.name) / f".{self.session}.{'b' * 32}.part.mp4"
        staging.write_bytes(b"cut off")
        (found_id, found_path, _), = lib.leftovers()
        self.assertEqual((found_id, found_path), (self.session, staging))
        self.assertTrue(lib.finalize(staging, Path(self.temp.name) / f"{self.session}.mp4"))
        self.assertTrue(lib.has_video(self.session))
        self.assertFalse(staging.exists())
        self.assertEqual(lib.leftovers(), [])

    def test_drive_for_desktop_confirms_upload_without_rclone(self):
        import sqlite3
        from contextlib import closing
        root = Path(self.temp.name)
        mount = root / 'drive'
        mount.mkdir()
        local = root / (self.session + '.mp4')
        content = b'finished replay'
        local.write_bytes(content)
        md5 = hashlib.md5(content, usedforsecurity=False).hexdigest()
        database = root / 'metadata_sqlite_db'
        with closing(sqlite3.connect(database)) as db, db:
            db.execute('CREATE TABLE items (stable_id INTEGER, id TEXT, local_title TEXT, file_size INTEGER, proto BLOB, trashed INTEGER)')
        storage = RecordingStorage(root)
        storage.select(mount)

        def row(cloud_id, proto, size=len(content)):
            with closing(sqlite3.connect(database)) as db, db:  # Closed, so Windows can delete the folder.
                db.execute('DELETE FROM items')
                # Like the real Drive for desktop database: proto is stored as text holding raw, non-UTF-8 bytes.
                db.execute('INSERT INTO items VALUES (1, ?, ?, ?, CAST(? AS TEXT), 0)',
                           (cloud_id, local.name, size, b'\xff\x0a' + proto))

        with patch('recording_storage.drive_app_databases', return_value=[database]):
            storage.configure('', True)
            self.assertTrue(storage.automatic)
            self.assertIsNone(storage.archive(local))  # No row yet: still uploading.
            row('local-12', b'\x12 ' + md5.encode())
            self.assertIsNone(storage.archive(local))  # No cloud ID yet.
            row('1PaqQ', b'\x12 ' + md5.encode(), size=3)
            self.assertIsNone(storage.archive(local))  # Wrong size.
            row('1PaqQ', b'\x12 ' + b'0' * 32)
            self.assertIsNone(storage.archive(local))  # Google's fingerprint differs: keep it and wait.
            self.assertEqual(local.read_bytes(), content)
            row('1PaqQ', b'\x12 ' + md5.encode() + b'\x1a')
            self.assertTrue(storage.archive(local).samefile(mount / local.name))
            self.assertFalse(local.exists())

    def test_missing_ffmpeg_and_invalid_session_fail_safely(self):
        no_ffmpeg = VideoLibrary(self.temp.name, ffmpeg_finder=lambda: None, platform="nt")
        with self.assertRaisesRegex(OSError, "FFmpeg"):
            no_ffmpeg.start(self.session)
        with self.assertRaises(ValueError):
            self.lib.start("..\\outside")

    def test_existing_clip_is_not_overwritten_and_stop_requires_capture(self):
        existing = Path(self.temp.name) / (self.session + ".mp4")
        existing.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.lib.start(self.session)
        self.assertEqual(existing.read_bytes(), b"keep")
        with self.assertRaises(RuntimeError):
            self.lib.stop()

    def test_duration_and_missing_playback_are_checked(self):
        with self.assertRaises(ValueError):
            self.lib.start(self.session, seconds=0)
        with self.assertRaises(FileNotFoundError):
            self.lib.playback(self.session)

    def test_delete_removes_local_and_archived_video_only_for_that_drive(self):
        root = Path(self.temp.name)
        archive = root / 'archive'
        archive.mkdir()
        other = 'b' * 32
        (archive / (self.session + '.mp4')).write_bytes(b'gone')
        (root / (self.session + '.location.json')).write_text(json.dumps({'folder': str(archive)}))
        (root / (self.session + '.upload.json')).write_text('[]')
        (root / (other + '.mp4')).write_bytes(b'keep')
        lib = VideoLibrary(root, storage=RecordingStorage(root))
        self.assertTrue(lib.has_video(self.session))
        lib.delete(self.session)
        self.assertFalse(lib.has_video(self.session))
        self.assertFalse((archive / (self.session + '.mp4')).exists())
        self.assertEqual(sorted(path.name for path in root.iterdir() if path.is_file()), [other + '.mp4'])
        lib.delete(self.session)  # Nothing left to remove is fine.
        self.lib.start(self.session)
        with self.assertRaises(ValueError):
            self.lib.delete(self.session)
        self.lib.stop()

    def test_drive_sync_retries_without_removing_unverified_video(self):
        root = Path(self.temp.name)
        mount = root / 'drive'
        mount.mkdir()
        local = root / (self.session + '.mp4')
        content = b'finished replay'
        local.write_bytes(content)
        storage = RecordingStorage(root)
        storage.select(mount)
        phases = []

        def rclone(*args):
            if args[1] == 'listremotes':
                return CompletedProcess(args, 0, 'drive: drive\n')
            return CompletedProcess(args, 1, '') if cloud_hash is None else CompletedProcess(args, 0, json.dumps({
                'Size': len(content), 'Hashes': {'MD5': cloud_hash}, 'IsDir': False,
            }))

        with patch.object(storage, '_verifier', return_value='rclone'), patch.object(storage, '_rclone', side_effect=rclone):
            storage.configure('drive:Vroom', True)
            storage.queue(local)
            cloud_hash = None
            self.assertIsNone(storage.archive(local, progress=lambda phase, *_: phases.append(phase)))
            self.assertEqual(local.read_bytes(), content)
            self.assertTrue(storage.queued(local))
            cloud_hash = '0' * 32
            with self.assertRaisesRegex(RuntimeError, 'different checksum'):
                storage.archive(local)
            self.assertEqual(local.read_bytes(), content)
            cloud_hash = hashlib.md5(content, usedforsecurity=False).hexdigest()
            archived = storage.archive(local, estimated_offset=2.5)
            self.assertIsNotNone(archived)
            self.assertTrue(archived.samefile(mount / local.name))
        self.assertFalse(local.exists())
        self.assertFalse(storage.queued(local))
        self.assertEqual(storage.archived_path(local).read_bytes(), content)
        self.assertEqual(storage.estimated_offset(local), 2.5)
        self.assertIn('copying', phases)
        self.assertIn('verifying', phases)


if __name__ == "__main__":
    unittest.main()
