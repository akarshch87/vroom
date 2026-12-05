"""Render a vertical MP4 of two ghost runs with the user's local FFmpeg."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from race_history import matched_point
from replay_map import project_route
from video_library import find_ffmpeg


def export_ghost(path, title, attempt, reference, cancel=None):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError('Export needs FFmpeg on PATH, the same tool used to capture video.')
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise RuntimeError('Export needs Pillow.') from None

    width, height, fps = 540, 960, 24
    data = [dict(x=p.x, z=p.z) for run in (attempt, reference) for p in run.path]
    count = len(attempt.path)
    projected = project_route(data, width, 550, 50)
    tracks = [[(x, y+170) for x, y in line] for line in (projected[:count], projected[count:])]
    template = Image.new('RGB', (width, height), '#153235')
    draw = ImageDraw.Draw(template)
    def font(size):
        path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'bahnschrift.ttf'
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            return ImageFont.load_default(size=size)
    large, medium, small = font(39), font(27), font(17)
    draw.rounded_rectangle((20, 20, 520, 145), radius=24, fill='#f3e4bf')
    shortened = title
    while draw.textlength(shortened, font=large) > width - 85:
        shortened = shortened[:-2] + '…'
    draw.text((42, 38), 'vroom / race comparison', font=small, fill='#6639b3')
    draw.text((42, 76), shortened, font=large, fill='#1b2330')
    colors = ('#70edc7', '#ffd98b')
    for line, color in zip(tracks, colors):
        draw.line(line, fill='#315355', width=8, joint='curve')
        draw.line(line, fill=color, width=3, joint='curve')
    draw.rounded_rectangle((20, 766, 520, 936), radius=24, fill='#10272b')
    draw.text((44, 793), 'ATTEMPT', font=small, fill=colors[0])
    draw.text((293, 793), 'REFERENCE', font=small, fill=colors[1])
    duration = max(attempt.elapsed, reference.elapsed)
    with TemporaryDirectory(prefix='vroom-ghost-', dir=path.parent) as folder:
        temporary = str(Path(folder) / 'replay.mp4')
        args = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'rawvideo',
                '-pixel_format', 'rgb24', '-video_size', f'{width}x{height}', '-framerate', str(fps),
                '-i', '-', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                temporary]
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            for frame in range(int((duration + 0.5) * fps)):
                if cancel and cancel.is_set():
                    raise RuntimeError('Export cancelled.')
                seconds = min(duration, frame / fps)
                image = template.copy()
                draw = ImageDraw.Draw(image)
                for index, (run, line, color) in enumerate(zip((attempt, reference), tracks, colors)):
                    before, after, mix = matched_point(run, seconds)
                    a, b = line[before], line[after]
                    x, y = a[0]*(1-mix)+b[0]*mix, a[1]*(1-mix)+b[1]*mix
                    draw.ellipse((x-8, y-8, x+8, y+8), fill=color, outline='#10272b', width=2)
                    mph = run.path[before].mph * (1-mix) + run.path[after].mph * mix
                    draw.text((44+249*index, 824), f'{mph:.0f} mph', font=medium, fill='#fffcf1')
                draw.text((44, 890), f'{seconds:.1f}s  ·  finish gap {attempt.elapsed-reference.elapsed:+.2f}s',
                          font=small, fill='#dbe6de')
                proc.stdin.write(image.tobytes())
            proc.stdin.close()
            if proc.wait() != 0:
                raise RuntimeError('FFmpeg could not finish the ghost video.')
        except (OSError, RuntimeError):
            if proc.poll() is None:
                proc.terminate()
                proc.wait()
            raise
        Path(temporary).replace(path)
