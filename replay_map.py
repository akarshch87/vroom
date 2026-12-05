"""Store a local Forza map and place replay coordinates over the image."""
import base64
import math
import struct
import tkinter as tk
from tkinter import simpledialog, ttk


class ReplayMap:
    def __init__(self, recorder):
        self.recorder = recorder
        with recorder.lock, recorder.db:
            recorder.db.execute('''CREATE TABLE IF NOT EXISTS replay_map (
                id INTEGER PRIMARY KEY CHECK (id = 1), image BLOB NOT NULL,
                left_x REAL NOT NULL, right_x REAL NOT NULL,
                top_z REAL NOT NULL, bottom_z REAL NOT NULL
            )''')

    def load(self):
        with self.recorder.lock:
            return self.recorder.db.execute(
                'SELECT image, left_x, right_x, top_z, bottom_z FROM replay_map WHERE id=1'
            ).fetchone()

    def save(self, image, bounds):
        bounds = validate_bounds(bounds)
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('INSERT OR REPLACE INTO replay_map VALUES(1,?,?,?,?,?)',
                                     (image, *bounds))

    def clear(self):
        with self.recorder.lock, self.recorder.db:
            self.recorder.db.execute('DELETE FROM replay_map WHERE id=1')


def validate_bounds(values):
    if (len(values) != 4 or not all(math.isfinite(value) for value in values)
            or values[0] == values[1] or values[2] == values[3]
            or not math.isfinite(values[1] - values[0])
            or not math.isfinite(values[3] - values[2])):
        raise ValueError('Enter distinct, finite left/right X and top/bottom Z values.')
    return tuple(values)


def png_photo(parent, data):
    if (len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR'):
        raise ValueError('Choose a PNG screenshot of the Forza map.')
    width, height = struct.unpack_from('>2I', data, 16)
    if width == 0 or height == 0 or width * height > 24_000_000:
        raise ValueError('Choose a PNG with at most 24 megapixels.')
    return tk.PhotoImage(master=parent, data=base64.b64encode(data), format='png')


def bounds_from_landmarks(first, second):
    (x1, z1), (u1, v1) = first
    (x2, z2), (u2, v2) = second
    if min(abs(x2 - x1), abs(z2 - z1)) < 2 or min(abs(u2 - u1), abs(v2 - v1)) < 0.02:
        raise ValueError('Choose landmarks farther apart horizontally and vertically.')
    span_x = (x2 - x1) / (u2 - u1)
    span_z = (z2 - z1) / (v2 - v1)
    left, top = x1 - u1 * span_x, z1 - v1 * span_z
    return validate_bounds((left, left + span_x, top, top + span_z))


def project_route(points, width, height, padding=28):
    """Scale X and Z world coordinates onto a canvas preserving aspect ratio."""
    if not points or width <= padding * 2 or height <= padding * 2:
        return []
    xs = [point['x'] for point in points]
    zs = [point['z'] for point in points]
    if not all(math.isfinite(value) for value in xs + zs):
        return []
    lo_x, hi_x, lo_z, hi_z = min(xs), max(xs), min(zs), max(zs)
    scale = min((width - padding * 2) / max(hi_x - lo_x, 1),
                (height - padding * 2) / max(hi_z - lo_z, 1))
    cx, cz = (lo_x + hi_x) / 2, (lo_z + hi_z) / 2
    return [(width / 2 + (point['x'] - cx) * scale,
             height / 2 - (point['z'] - cz) * scale) for point in points]


def render_overlay(canvas, photo, bounds, points, width, height):
    """Fit the relevant portion of the PNG and return the aligned route."""
    image_width, image_height = photo.width(), photo.height()
    left_x, right_x, top_z, bottom_z = bounds
    pixels = [((point['x'] - left_x) / (right_x - left_x) * image_width,
               (point['z'] - top_z) / (bottom_z - top_z) * image_height)
              for point in points]
    if (not all(math.isfinite(x) and math.isfinite(y) for x, y in pixels)
            or not any(0 <= x <= image_width and 0 <= y <= image_height for x, y in pixels)):
        return None, []

    xs, ys = zip(*pixels)
    pad = max(48, 0.15 * max(max(xs) - min(xs), max(ys) - min(ys)))
    x0, y0 = max(0, math.floor(min(xs) - pad)), max(0, math.floor(min(ys) - pad))
    x1, y1 = min(image_width, math.ceil(max(xs) + pad)), min(image_height, math.ceil(max(ys) + pad))
    fit = min(width / (x1 - x0), height / (y1 - y0))
    zoom, skip = max(1, min(3, math.floor(fit))), max(1, math.ceil(1 / fit))
    image = tk.PhotoImage(master=canvas)
    canvas.tk.call(str(image), 'copy', str(photo), '-from', x0, y0, x1, y1,
                   '-zoom', zoom, zoom, '-subsample', skip, skip)
    left, top = (width - image.width()) / 2, (height - image.height()) / 2
    canvas.create_image(left, top, image=image, anchor='nw')
    return image, [(left + (x - x0) * zoom / skip, top + (y - y0) * zoom / skip)
                   for x, y in pixels]


def ask_map_bounds(parent):
    value = simpledialog.askstring('Map bounds', 'Enter left X, right X, top Z, bottom Z.',
                                   parent=parent)
    return None if value is None else validate_bounds(tuple(float(item) for item in value.split(',')))


def calibrate_map(parent, photo, points):
    """Match two observed positions in the selected drive to positions on the PNG."""
    if len(points) < 2:
        return ask_map_bounds(parent)
    dialog = tk.Toplevel(parent, padx=14, pady=12)
    dialog.title('Align the Forza map')
    dialog.transient(parent)
    dialog.geometry('890x530')
    dialog.minsize(650, 380)
    ttk.Label(dialog, text='Pick a landmark on your route, then click the same spot on the map. Repeat with a second landmark.').pack(anchor='w')
    panels = ttk.Frame(dialog)
    panels.pack(fill='both', expand=True, pady=9)
    for column in range(2):
        panels.columnconfigure(column, weight=1, uniform='map')
    panels.rowconfigure(1, weight=1)
    ttk.Label(panels, text='Recorded route').grid(row=0, column=0, sticky='w')
    ttk.Label(panels, text='Forza map').grid(row=0, column=1, sticky='w', padx=8)
    route = tk.Canvas(panels, width=1, height=1, bg='#121827', highlightthickness=0)
    preview = tk.Canvas(panels, width=1, height=1, bg='#121827', highlightthickness=0)
    route.grid(row=1, column=0, sticky='nsew')
    preview.grid(row=1, column=1, sticky='nsew', padx=(8, 0))
    status = tk.StringVar(dialog, value='Choose landmark 1 on your route.')
    ttk.Label(dialog, textvariable=status).pack(anchor='w')
    footer = ttk.Frame(dialog)
    footer.pack(fill='x', pady=(8, 0))
    route_picks, map_picks = [], []
    route_path, image = [], None
    left = top = 0
    result = None

    def pin(widget, x, y, number):
        widget.create_oval(x - 10, y - 10, x + 10, y + 10, fill='#d8f989', outline='')
        widget.create_text(x, y, text=str(number), fill='#192416')

    def draw_route(event=None):
        nonlocal route_path
        route.delete('all')
        route_path = project_route(points, route.winfo_width(), route.winfo_height())
        stride = max(1, math.ceil(len(route_path) / 1000))
        line = route_path[::stride]
        if len(route_path) > 1:
            if (len(route_path) - 1) % stride:
                line.append(route_path[-1])
            route.create_line(*[coordinate for point in line for coordinate in point],
                              fill='#beccff', width=2)
        for number, index in enumerate(route_picks, 1):
            if route_path:
                pin(route, *route_path[index], number)

    def draw_preview(event=None):
        nonlocal image, left, top
        preview.delete('all')
        w, h = preview.winfo_width(), preview.winfo_height()
        skip = max(1, math.ceil(photo.width() / w), math.ceil(photo.height() / h))
        image = photo.subsample(skip, skip)
        left, top = (w - image.width()) / 2, (h - image.height()) / 2
        preview.create_image(left, top, image=image, anchor='nw')
        for number, (u, v) in enumerate(map_picks, 1):
            pin(preview, left + u * image.width(), top + v * image.height(), number)

    def pick_route(event):
        if not route_path or len(route_picks) != len(map_picks) or len(route_picks) == 2:
            return
        index = min(range(len(route_path)),
                    key=lambda i: math.hypot(route_path[i][0] - event.x, route_path[i][1] - event.y))
        if math.hypot(route_path[index][0] - event.x, route_path[index][1] - event.y) > 22:
            status.set('Click close to the recorded route.')
            return
        route_picks.append(index)
        status.set(f'Choose the matching spot for landmark {len(route_picks)} on the map.')
        draw_route()

    def pick_map(event):
        if image is None or len(route_picks) == len(map_picks):
            return
        u, v = (event.x - left) / image.width(), (event.y - top) / image.height()
        if 0 <= u <= 1 and 0 <= v <= 1:
            map_picks.append((u, v))
            status.set('Choose landmark 2 on your route.' if len(map_picks) == 1 else
                       'Both landmarks selected. Save this map for every replay.')
            save_button.configure(state='normal' if len(map_picks) == 2 else 'disabled')
            draw_preview()

    def reset():
        route_picks.clear()
        map_picks.clear()
        save_button.configure(state='disabled')
        status.set('Choose landmark 1 on your route.')
        draw_route()
        draw_preview()

    def save(manual=False):
        nonlocal result
        try:
            if manual:
                result = ask_map_bounds(dialog)
            else:
                landmarks = [((points[index]['x'], points[index]['z']), map_point)
                             for index, map_point in zip(route_picks, map_picks)]
                result = bounds_from_landmarks(*landmarks)
        except ValueError as exc:
            status.set(str(exc))
        if result is not None:
            dialog.destroy()

    route.bind('<Configure>', draw_route)
    preview.bind('<Configure>', draw_preview)
    route.bind('<Button-1>', pick_route)
    preview.bind('<Button-1>', pick_map)
    ttk.Button(footer, text='Enter bounds…', command=lambda: save(manual=True)).pack(side='left')
    ttk.Button(footer, text='Reset points', command=reset).pack(side='left', padx=6)
    save_button = ttk.Button(footer, text='Save map', command=save, state='disabled')
    save_button.pack(side='right')
    ttk.Button(footer, text='Cancel', command=dialog.destroy).pack(side='right', padx=6)
    dialog.bind('<Escape>', lambda event: dialog.destroy())
    dialog.wait_visibility()
    dialog.grab_set()
    dialog.wait_window()
    return result
