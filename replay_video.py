"""Embed the Windows video decoder and follow the drive's playback clock."""
import os
import queue
import subprocess
import threading
import time


class ReplayVideo:
    def __init__(self, surface, executable, on_ready, on_error):
        self.surface = surface
        self.executable = executable
        self.on_ready = on_ready
        self.on_error = on_error
        self.process = None
        self.job = None
        self.duration = None
        self.position = None
        self.last_sync = 0
        self.last_state = None
        self.last_hud = None
        surface.bind('<Configure>', self.resize, add='+')

    def load(self, path):
        self.close()
        if os.name != 'nt' or not self.executable.is_file():
            self.on_error('The Windows replay player is unavailable.')
            return
        try:
            self.process = subprocess.Popen(
                [str(self.executable), str(self.surface.winfo_id()), path.resolve().as_uri()],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding='utf-8', errors='replace', bufsize=1,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as error:
            self.on_error(f'Video could not open: {error}')
            return
        self.started = time.monotonic()
        self.events = queue.Queue()
        threading.Thread(target=self._read, args=(self.process, self.events), daemon=True).start()
        self.resize()
        self.job = self.surface.after(60, self._poll)

    @staticmethod
    def _read(process, events):
        with process.stdout:
            for line in process.stdout:
                events.put(line.strip())

    def _poll(self):
        self.job = None
        while not self.events.empty():
            event = self.events.get_nowait()
            if event.startswith('READY '):
                self.duration = float(event[6:])
                self.on_ready(self.duration)
            elif event.startswith('POSITION '):
                self.position = float(event[9:])
            elif event.startswith('ERROR '):
                self.close()
                self.on_error('Windows could not decode this video.')
                return
        if self.process.poll() is not None or (self.duration is None and time.monotonic() - self.started > 12):
            self.close()
            self.on_error('Video could not open. Try an H.264 MP4.')
            return
        self.job = self.surface.after(60, self._poll)

    def _send(self, command):
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.stdin.write(command + '\n')
                self.process.stdin.flush()
            except OSError:
                pass

    def resize(self, event=None):
        self._send(f'size {max(1, self.surface.winfo_width())} {max(1, self.surface.winfo_height())}')

    def sync(self, seconds, offset, playing, rate, force=False):
        if self.duration is None:
            return
        target = seconds - offset
        active = playing and 0 <= target < self.duration
        state = (active, rate, target < 0, target >= self.duration)
        changed = state != self.last_state
        now = time.monotonic()
        if (force or changed or active) and (force or changed or now - self.last_sync >= 0.12):
            self._send(f'sync {max(0, target):.3f} {int(active)} {rate:g} {int(force or changed)}')
            self.last_sync, self.last_state = now, state

    def show_hud(self, readings):
        fields = ('speed_mph', 'gear', 'rpm', 'rpm_max', 'throttle', 'brake', 'steering')
        message = 'hud hide'
        if readings:
            values = (readings.get(field) for field in fields)
            message = 'hud ' + ' '.join(f'{value:.2f}' if value is not None else 'NaN' for value in values)
        if self.process is not None and message != self.last_hud:
            self._send(message)
            self.last_hud = message

    def close(self):
        if self.job is not None:
            self.surface.after_cancel(self.job)
            self.job = None
        if self.process is not None:
            process = self.process
            self._send('quit')
            try:
                process.stdin.close()
            except OSError:
                pass
            self.process = None
            threading.Thread(target=self._reap, args=(process,), daemon=True).start()
        self.duration = self.position = self.last_state = None
        self.last_hud = None

    @staticmethod
    def _reap(process):
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait()
