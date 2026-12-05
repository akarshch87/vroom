"""Local gameplay video capture and playback for saved vroom drives.

Capture is opt-in and uses FFmpeg's Windows desktop grabber. Clips are stored
under a caller-selected directory and named after a validated telemetry session.
Playback is opt-in and opens in the Windows default media player.
"""
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path


_SESSION_ID = re.compile(r"^[0-9a-f]{32}$")


def find_ffmpeg():
    """Find the installed or app-local FFmpeg executable."""
    installed = shutil.which("ffmpeg")
    if installed:
        return installed
    local = Path(__file__).resolve().parent / "tools" / "ffmpeg.exe"
    if local.is_file():
        return str(local)
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


class VideoLibrary:
    """Capture MP4 videos associated with telemetry session IDs."""

    def __init__(self, directory, popen=subprocess.Popen, ffmpeg_finder=find_ffmpeg,
                 platform=None, opener=None):
        self.directory = Path(directory).expanduser()
        self._popen = popen
        self._ffmpeg_finder = ffmpeg_finder
        self._platform = os.name if platform is None else platform
        self._opener = opener
        self._lock = threading.RLock()
        self._capture = None
        self._capture_path = None

    def _session_path(self, session_id):
        if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
            raise ValueError("Invalid drive session ID")
        return self.directory / (session_id + ".mp4")

    def available(self):
        """Report FFmpeg availability and native Windows playback support."""
        return {"ffmpeg": self._ffmpeg_finder(), "playback": self._platform == "nt"}

    @property
    def is_recording(self):
        """Whether FFmpeg is currently capturing a clip."""
        with self._lock:
            return self._capture is not None and self._capture.poll() is None

    def start(self, session_id, seconds=None):
        """Start a desktop capture; omit seconds to record until stop() is called."""
        if self._platform != "nt":
            raise OSError("Gameplay video capture requires Windows")
        if seconds is not None and (isinstance(seconds, bool) or
                                    not isinstance(seconds, (int, float)) or
                                    not 1 <= seconds <= 3600):
            raise ValueError("Clip duration must be between 1 and 3600 seconds")
        path = self._session_path(session_id)
        ffmpeg = self._ffmpeg_finder()
        if not ffmpeg:
            raise OSError("FFmpeg is not installed or not on PATH")
        with self._lock:
            if self._capture is not None and self._capture.poll() is None:
                raise RuntimeError("A video capture is already in progress")
            self.directory.mkdir(parents=True, exist_ok=True)
            if path.exists():
                raise FileExistsError("A video already exists for this drive")
            args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-n",
                    "-f", "gdigrab", "-framerate", "30", "-i", "desktop"]
            if seconds is not None:
                args.extend(["-t", str(seconds)])
            args.extend(["-c:v", "libx264", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov",
                    str(path)])
            proc = self._popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self._capture = proc
            self._capture_path = path
            return proc

    def stop(self, timeout=15):
        """Ask FFmpeg to finalize the MP4 and wait for the capture to exit."""
        with self._lock:
            proc, path = self._capture, self._capture_path
            if proc is None:
                raise RuntimeError("No video capture is in progress")
            self._capture = self._capture_path = None
        if proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
                    proc.stdin.close()
                proc.wait(timeout=timeout)
            except (BrokenPipeError, OSError):
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
                raise RuntimeError("FFmpeg did not stop cleanly; the MP4 may be incomplete")
        if proc.returncode not in (0, None):
            raise RuntimeError("FFmpeg capture failed; check FFmpeg and desktop capture support")
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("FFmpeg did not produce a finalized video file")
        return path

    def has_video(self, session_id):
        """Report whether the drive has a nonempty video on disk."""
        path = self._session_path(session_id)
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def clip_path(self, session_id):
        return self._session_path(session_id) if self.has_video(session_id) else None

    @staticmethod
    def estimate_start(path, session):
        """Recover the approximate start time of older Windows desktop captures."""
        try:
            info = path.stat()
            created = getattr(info, 'st_birthtime', info.st_ctime)
            offset = created - datetime.fromisoformat(session['started_at']).timestamp()
            return min(max(0.0, offset), session['duration_seconds']) if -3 <= offset <= session['duration_seconds'] + 3 else 0.0
        except (OSError, ValueError, OverflowError):
            return 0.0

    def playback(self, session_id):
        """Open the saved drive video in the Windows default media player."""
        path = self._session_path(session_id)
        if self._platform != "nt":
            raise OSError("Video playback through the system player requires Windows")
        if not path.is_file():
            raise FileNotFoundError("No gameplay video is saved for this drive")
        opener = self._opener
        if opener is None:
            opener = os.startfile
        return opener(str(path))

    def close(self):
        """Finalize an active capture, if any."""
        with self._lock:
            active = self._capture is not None
        return self.stop() if active else None
