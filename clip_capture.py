"""Optional user initiated desktop video capture using an installed FFmpeg."""
import os
import shutil
import subprocess
from pathlib import Path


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
    return subprocess.Popen([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-n',
        '-f', 'gdigrab', '-framerate', '30', '-i', 'desktop', '-t', str(seconds),
        '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', str(path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
