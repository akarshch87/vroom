"""Windows desktop capture profiles and FFmpeg timing."""
from collections import deque
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time


# Keep source frame intervals and record the first frame's wall time before encoding.
TIMESTAMPS = r'setpts=PTS-STARTPTS+if(eq(N\,0)\,0*print(RTCTIME\,24)\,0)'
NVENC = ['-c:v', 'h264_nvenc', '-preset', 'p2', '-tune', 'ull', '-rc', 'vbr',
         '-cq', '21', '-b:v', '0', '-maxrate', '28M', '-bufsize', '14M',
         '-bf', '0', '-rc-lookahead', '0', '-zerolatency', '1', '-g', '60']
FRAGMENTED = ['-movflags', '+frag_keyframe+empty_moov+default_base_moof', '-flush_packets', '1']
SOFTWARE = ['-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-threads', '2', '-crf', '23', '-g', '30', '-pix_fmt', 'yuv420p']


@dataclass(frozen=True)
class CaptureInfo:
    profile: str
    target_fps: int
    started_at: float
    duration: float | None
    frames: int


def primary_size():
    if os.name != 'nt':
        return None
    from ctypes import c_void_p, windll

    user32 = windll.user32
    set_context = user32.SetThreadDpiAwarenessContext
    set_context.argtypes = (c_void_p,)
    set_context.restype = c_void_p
    previous = set_context(c_void_p(-4))
    try:
        width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        return f'{width & ~1}x{height & ~1}' if width > 1 and height > 1 else None
    finally:
        if previous is not None:
            set_context(previous)


def capture_commands(ffmpeg, path, seconds, size):
    common = [ffmpeg, '-hide_banner', '-loglevel', 'warning', '-nostats', '-n',
              '-stats_period', '0.2', '-progress', 'pipe:1']
    # Written in small self-contained pieces, flushed as they're made, so a crash or power cut leaves a file that
    # can still be repaired. A clean stop turns it back into an ordinary MP4 (see VideoLibrary.finalize).
    output = ['-an', '-fps_mode', 'vfr', '-enc_time_base', '1/90000',
              '-video_track_timescale', '90000', *FRAGMENTED]
    if seconds is not None:
        output.extend(['-t', str(seconds)])
    output.append(str(path))

    for label, source in (
        ('Windows Graphics Capture + NVIDIA NVENC',
         'gfxcapture=monitor_idx=0:max_framerate=60:capture_cursor=0:width=-2:height=-2'),
        ('Desktop Duplication + NVIDIA NVENC', 'ddagrab=framerate=60:draw_mouse=0'),
    ):
        yield label, 60, common + [
            '-filter_complex', f'{source},{TIMESTAMPS}[capture]', '-map', '[capture]',
        ] + NVENC + output

    bounds = ['-video_size', size] if size else []
    for label, fps, encoder, filters in (
        ('Desktop capture + NVIDIA NVENC', 60, NVENC, TIMESTAMPS),
        ('Desktop capture + software encoding', 30, SOFTWARE,
         f"scale='min(iw,1920)':-2:flags=fast_bilinear,{TIMESTAMPS}"),
    ):
        yield label, fps, common + [
            '-probesize', '32', '-analyzeduration', '0', '-f', 'gdigrab',
            '-framerate', str(fps), '-draw_mouse', '0', *bounds, '-i', 'desktop', '-vf', filters,
        ] + encoder + output


class Capture:
    def __init__(self, process, profile, target_fps, launch_time, clock_delta):
        self.process, self.profile, self.target_fps = process, profile, target_fps
        self.launch_time, self.clock_delta = launch_time, clock_delta
        self.started_at = launch_time
        self.duration = None
        self.frames = 0
        self.errors = deque(maxlen=8)
        self.ready = threading.Event()
        self.readers = []
        if getattr(process, 'stderr', None) is not None:
            self._read(process.stderr, self._log)
        if getattr(process, 'stdout', None) is not None:
            self._read(process.stdout, self._progress)
        else:
            self.ready.set()

    def _read(self, stream, callback):
        thread = threading.Thread(target=callback, args=(stream,), daemon=True)
        self.readers.append(thread)
        thread.start()

    def _log(self, stream):
        with stream:
            for message in stream:
                message = message.decode(errors='replace').strip()
                prefix, _, value = message.rpartition('] ')
                if prefix.startswith('[Eval @ '):
                    try:
                        observed = float(value) / 1_000_000 + self.clock_delta
                    except ValueError:
                        continue
                    if self.launch_time <= observed <= time.monotonic() + 0.05:
                        self.started_at = observed
                elif message:
                    self.errors.append(message)

    def _progress(self, stream):
        try:
            with stream:
                for message in stream:
                    key, _, value = message.strip().partition(b'=')
                    if key == b'frame' and value.isdigit():
                        self.frames = int(value)
                    elif key == b'out_time_us' and value.isdigit():
                        self.duration = int(value) / 1_000_000
                    elif key == b'progress' and self.frames:
                        self.ready.set()
        finally:
            self.ready.set()

    def info(self):
        return CaptureInfo(self.profile, self.target_fps, self.started_at, self.duration, self.frames)

    def join_readers(self):
        for thread in self.readers:
            thread.join(1)

    def cancel(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=3)
        if self.process.stdin:
            self.process.stdin.close()
        self.join_readers()

    def finish(self, timeout):
        process = self.process
        if process.poll() is None and process.stdin:
            try:
                process.stdin.write(b'q\n')
                process.stdin.flush()
            except OSError:
                pass
            finally:
                process.stdin.close()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            self.cancel()
            raise RuntimeError('FFmpeg could not finalize the video') from error
        self.join_readers()
        if process.returncode:
            raise RuntimeError(f'{self.profile} stopped before finalizing the video')


def start_screen_capture(ffmpeg, path, seconds=None, popen=subprocess.Popen):
    errors = []
    for profile, fps, command in capture_commands(ffmpeg, path, seconds, primary_size()):
        launch_time = time.monotonic()
        clock_delta = launch_time - time.time()
        process = popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) |
                        getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
        capture = Capture(process, profile, fps, launch_time, clock_delta)
        capture.ready.wait(3)
        if capture.frames or (not capture.readers and process.poll() is None):
            if process.poll() in (None, 0):
                return capture
        capture.cancel()
        if capture.errors:
            errors.extend(capture.errors)
        path.unlink(missing_ok=True)
    detail = next((line for line in reversed(errors) if 'Nothing was written' not in line), '')
    raise RuntimeError('FFmpeg could not start desktop capture' + (f'. {detail}' if detail else ''))


def capture_clip(destination, seconds=30):
    if os.name != 'nt':
        raise OSError('Video capture requires Windows')
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise OSError('FFmpeg is not installed or not on PATH')
    path = Path(destination)
    if path.suffix.lower() != '.mp4':
        raise ValueError('Choose an MP4 file')
    if not 1 <= seconds <= 300:
        raise ValueError('Invalid clip duration')
    if path.exists():
        raise FileExistsError(path)
    return start_screen_capture(ffmpeg, path, seconds).process
