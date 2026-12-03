"""Best effort Windows media metadata, sampled only while the app is running.

Windows reports the session it considers current, which need not be the music
player if several apps are active. The adapter never captures media or audio.
"""
import base64
import json
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone


_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
    $propsType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    if (-not $asTask) { throw 'Windows media API unavailable' }
    $operation = $managerType::RequestAsync()
    $manager = $asTask.MakeGenericMethod($managerType).Invoke($null,@($operation)).GetAwaiter().GetResult()
    $session = $manager.GetCurrentSession()
    if ($null -eq $session) {
        @{ state = 'idle' } | ConvertTo-Json -Compress
    } else {
        $playback = $session.GetPlaybackInfo().PlaybackStatus.ToString().ToLowerInvariant()
        $props = $asTask.MakeGenericMethod($propsType).Invoke($null,@($session.TryGetMediaPropertiesAsync())).GetAwaiter().GetResult()
        @{ state = $playback; title = [string]$props.Title; artist = [string]$props.Artist;
           source = [string]$session.SourceAppUserModelId } | ConvertTo-Json -Compress
    }
} catch {
    $errorMessage = 'Windows media session access unavailable'
    $exception = $_.Exception
    while ($null -ne $exception) {
        if ($exception.HResult -eq -2147024891) {
            $errorMessage = 'Windows denied access to media sessions'
            break
        }
        $exception = $exception.InnerException
    }
    @{ state = 'unavailable'; error = $errorMessage } | ConvertTo-Json -Compress
}
'''
_ENCODED = base64.b64encode(_SCRIPT.encode('utf-16le')).decode('ascii')


def normalize(raw):
    """Normalize API output; unknown states are not treated as playing."""
    if not isinstance(raw, dict):
        return {'state': 'unavailable', 'error': 'Invalid media response'}
    state = str(raw.get('state', '')).lower()
    # Windows also reports these transitional states, none of which means
    # music is playing. They are not an API failure.
    if state in {'closed', 'opened', 'changing'}:
        state = 'idle'
    if state not in {'playing', 'paused', 'stopped', 'idle', 'unavailable'}:
        return {'state': 'unavailable', 'error': 'Unknown media status'}
    result = {'state': state}
    if state in {'playing', 'paused'}:
        for key in ('title', 'artist', 'source'):
            value = raw.get(key)
            result[key] = str(value).strip()[:512] if value is not None else ''
    if state == 'unavailable':
        result['error'] = str(raw.get('error') or 'Media unavailable')[:256]
    return result


def get_now_playing(timeout=8):
    """Return current Windows media session metadata, or an explicit status."""
    if sys.platform != 'win32':
        return {'state': 'unavailable', 'error': 'Windows media sessions require Windows'}
    executable = shutil.which('powershell.exe')
    if not executable:
        return {'state': 'unavailable', 'error': 'Windows PowerShell is unavailable'}
    try:
        result = subprocess.run(
            [executable, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', _ENCODED],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
            check=False, encoding='utf-8', errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode != 0:
            return {'state': 'unavailable', 'error': 'Could not read Windows media session'}
        return normalize(json.loads(result.stdout.strip()))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return {'state': 'unavailable', 'error': 'Could not read Windows media session'}


class MusicMonitor:
    """Poll media metadata in a worker so the desktop interface stays responsive."""
    def __init__(self, interval=5.0, fetch=get_now_playing):
        if interval <= 0:
            raise ValueError('interval must be positive')
        self.interval = interval
        self.fetch = fetch
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest = {'state': 'checking'}
        self._thread = None

    def start(self):
        if self._thread is not None:
            raise RuntimeError('Music monitor already started')
        self._thread = threading.Thread(target=self._run, name='vroom-media', daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                result = normalize(self.fetch())
            except Exception:
                result = {'state': 'unavailable', 'error': 'Could not read Windows media session'}
            result['observed_at'] = datetime.now(timezone.utc).isoformat()
            with self._lock:
                self._latest = result
            self._stop.wait(self.interval)

    def snapshot(self):
        with self._lock:
            return dict(self._latest)

    def close(self, timeout=0.2):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
