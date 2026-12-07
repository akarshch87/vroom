import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
