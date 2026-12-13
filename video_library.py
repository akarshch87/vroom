"""Local gameplay video capture and playback for saved vroom drives.

Capture is opt-in and uses FFmpeg's Windows desktop capture. Clips are stored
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
from uuid import uuid4

from clip_capture import start_screen_capture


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
                 platform=None, opener=None, storage=None, run=subprocess.run):
        self.directory = Path(directory).expanduser()
        self._run = run
        self.problem = None  # Set by stop() when a video was saved but FFmpeg didn't close cleanly.
        self.storage = storage
        self._popen = popen
        self._ffmpeg_finder = ffmpeg_finder
        self._platform = os.name if platform is None else platform
        self._opener = opener
        self._lock = threading.RLock()
        self._capture = None
        self._capture_path = None
        self._capture_staging = None
        self._last_capture = None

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
            return self._capture is not None and self._capture.process.poll() is None

    def capture_info(self, session_id):
        """Read timing for the active or last successfully finalized capture."""
        with self._lock:
            if self._capture_path and self._capture_path.stem == session_id:
                return self._capture.info()
            if self._last_capture and self._last_capture[0] == session_id:
                return self._last_capture[1]
            return None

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
            if self._capture is not None:
                raise RuntimeError("A video capture is already in progress")
            self.directory.mkdir(parents=True, exist_ok=True)
            if path.exists() or self.has_video(session_id):
                raise FileExistsError("A video already exists for this drive")
            staging = path.with_name(f'.{session_id}.{uuid4().hex}.part.mp4')
            self._capture = start_screen_capture(ffmpeg, staging, seconds, self._popen)
            self._capture_path = path
            self._capture_staging = staging
            return self._capture.process

    def stop(self, timeout=15):
        """Ask FFmpeg to finish the video, then save it under the drive's name.

        A recording is never thrown away. If FFmpeg doesn't close cleanly, the file is still repaired and
        saved; if even that fails, the raw file is left in the videos folder and the error says where.
        """
        with self._lock:
            capture, path, staging = self._capture, self._capture_path, self._capture_staging
            if capture is None:
                raise RuntimeError("No video capture is in progress")
            problem = self.problem = None
            try:
                capture.finish(timeout)
            except RuntimeError as error:
                problem = error
            finally:
                self._capture = self._capture_path = self._capture_staging = None
            self._last_capture = path.stem, capture.info()
        # Repairing a long video can take a while, so it happens outside the lock.
        if not staging.is_file() or staging.stat().st_size == 0:
            staging.unlink(missing_ok=True)
            raise problem or RuntimeError("FFmpeg did not produce a video file")
        if path.exists():
            raise FileExistsError(f"A video already exists for this drive. The new recording was kept as {staging.name}")
        if self.finalize(staging, path) or (problem is None and self._keep(staging, path)):
            self.problem = f"Video saved, but FFmpeg reported a problem: {problem}" if problem else None
            return path
        raise RuntimeError(f"The video couldn't be finished. The raw recording was kept as {staging.name} in the videos folder")

    @staticmethod
    def _keep(staging, path):
        try:
            staging.rename(path)
            return True
        except OSError:
            return False

    def finalize(self, staging, path):
        """Turn a recording written in pieces into an ordinary MP4. Returns False, keeping the original, if it can't."""
        ffmpeg = self._ffmpeg_finder()
        if not ffmpeg:
            return False
        fixed = path.with_name(f'.{path.stem}.{uuid4().hex}.fix.mp4')
        try:
            result = self._run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-n', '-i', str(staging), '-map', '0',
                                '-c', 'copy', '-video_track_timescale', '90000', str(fixed)],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=1800,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode != 0 or not fixed.is_file() or fixed.stat().st_size == 0 or path.exists():
                return False
            fixed.rename(path)
            staging.unlink(missing_ok=True)
            return True
        except (OSError, subprocess.SubprocessError):
            return False
        finally:
            fixed.unlink(missing_ok=True)

    def leftovers(self):
        """Recordings cut off by a crash: (drive id, file, when it started), for drives with no video yet."""
        found = []
        if not self.directory.is_dir():
            return found
        with self._lock:
            active = self._capture_staging
        for item in self.directory.glob('.*.part.mp4'):
            session_id = item.name[1:].split('.', 1)[0]
            if item == active or not _SESSION_ID.fullmatch(session_id) or self.has_video(session_id):
                continue
            try:
                info = item.stat()
            except OSError:
                continue
            if info.st_size:
                found.append((session_id, item, getattr(info, 'st_birthtime', info.st_ctime)))
        return found

    def has_video(self, session_id):
        """Report whether the drive has a nonempty video on disk."""
        return self.clip_path(session_id) is not None

    def clip_path(self, session_id):
        local = self.local_clip_path(session_id)
        if local or not self.storage:
            return local
        return self._nonempty(self.storage.archived_path(self._session_path(session_id)))

    @staticmethod
    def _nonempty(path):
        try:
            if path and path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            pass

    def local_clip_path(self, session_id):
        return self._nonempty(self._session_path(session_id))

    def delete(self, session_id):
        """Remove a drive's video, wherever it was saved, and its bookkeeping files."""
        local = self._session_path(session_id)
        with self._lock:
            if self._capture_path == local:
                raise ValueError("Stop the video recording before deleting this drive")
            archived = self.storage.archived_path(local) if self.storage else None
            for path in (archived, local, local.with_suffix('.upload.json'), local.with_suffix('.location.json')):
                if path is not None:
                    path.unlink(missing_ok=True)

    def archive(self, session_id, path, *, estimated_offset=None, cancel=None, progress=lambda *args: None):
        """Transfer a newly finalized recording to its configured folder."""
        if self.storage and self._session_path(session_id) == path:
            return self.storage.archive(path, estimated_offset=estimated_offset, cancel=cancel, progress=progress)
        return path

    def estimated_start(self, path, session):
        local = self._session_path(session['id'])
        if self.storage and path != local:
            saved = self.storage.estimated_offset(local)
            if saved is not None:
                return saved
        return self.estimate_start(path, session)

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
        if self._platform != "nt":
            raise OSError("Video playback through the system player requires Windows")
        path = self.clip_path(session_id)
        if not path:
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
