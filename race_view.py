"""In-app route history and synchronized two-run comparison."""
import tkinter as tk
from tkinter import filedialog, ttk
from datetime import datetime
from pathlib import Path
import queue
import threading
import time

from forza_tiles import ForzaTiles
from menu_tiles import Entry, INK, MUTED, VIOLET, TileGrid
from race_history import clock, corner_comparison, input_share, matched_point, same_course, sector_comparison
from replay_map import project_route
from race_export import export_ghost
from telemetry_panel import WHEELS, slip_color


def timecode(seconds):
    minutes, milliseconds = divmod(round(seconds * 1000), 60000)
    return f'{minutes}:{milliseconds / 1000:06.3f}'


def attempt_label(run):
    date = datetime.fromisoformat(run.started_at).astimezone().strftime('%b %d, %Y %H:%M:%S')
    return f'{date}  ·  {run.verdict}  ·  {timecode(run.elapsed)}'


def pace_color(value, magnitude, mode):
    if mode == 'Speed':
        speed = max(0, min(1, value / max(1, magnitude)))
        return '#64e5d2' if speed < 0.45 else '#ffd070' if speed < 0.78 else '#fc809a'
    return '#ff8a9e' if value > 0.025 else '#70efc8' if value < -0.025 else '#e0da98'


class RaceView:
    def __init__(self, app, body, history):
        self.app, self.body, self.history = app, body, history
        self.bg = body.cget('bg')
        self.groups = []
        self.active_index = 0
        self.run = self.reference = None
        self.result = self.surface = None
        self.job = None
        self.running = False
        self.mode = 'Time delta'
        self.get_names = app.garage.names
        self.speed = tk.DoubleVar(body)
        self.cars = self.get_names()
        self.events = queue.Queue()

        left = tk.Frame(body, bg=self.bg, width=round(193 * app.ui_scale))
        left.pack(side='left', fill='y', padx=(0, 10))
        left.pack_propagate(False)
        app._label(left, 'Courses', 11, VIOLET, bold=True, display=True).pack(anchor='w', pady=(0, 5))
        tools = tk.Frame(left, bg=self.bg)
        tools.pack(side='bottom', fill='x', pady=(6, 0))
        add = app._button(tools, 'Identify race', self.add)
        add.configure(state='normal' if app.selected_id and app.points else 'disabled')
        add.pack(fill='x')
        self.courses = TileGrid(left, self.open, app._font(14, True), app._font(11))
        self.courses.resize(app.ui_scale)
        self.courses.pack(fill='both', expand=True)

        self.detail = tk.Frame(body, bg=self.bg)
        self.detail.pack(side='left', fill='both', expand=True)
        self.body.bind('<Destroy>', self.on_destroy, add='+')
        self.refresh()

    def car(self, run):
        return self.cars.get(str(run.car), f'Car {run.car}' if run.car is not None else 'Unknown car')

    def refresh(self):
        self.groups = self.history.groups(self.app.sessions)
        self.active_index = min(self.active_index, max(0, len(self.groups) - 1))
        self.courses.populate([
            Entry(str(index), name, f'{len(runs)} attempts', '')
            for index, (name, runs) in enumerate(self.groups)
        ], str(self.active_index), 'No recorded courses')
        self.open(str(self.active_index))

    def add(self):
        session = next((item for item in self.app.sessions if item['id'] == self.app.selected_id), None)
        candidates = self.history.candidates(session) if session else []
        if candidates:
            self.assign(candidates)
        else:
            self.notice.configure(text='No race telemetry was detected in that drive.')

    def assign(self, attempts):
        routes = self.history.routes()
        dialog = tk.Toplevel(self.body)
        dialog.title('Identify race attempt')
        dialog.transient(self.body.winfo_toplevel())
        ttk.Label(dialog, text='Detected attempt').pack(anchor='w', padx=12, pady=(12, 4))
        attempt = ttk.Combobox(dialog, values=[attempt_label(run) for run in attempts], state='readonly', width=49)
        attempt.current(0)
        attempt.pack(fill='x', padx=12)
        ttk.Label(dialog, text='Official race').pack(anchor='w', padx=12, pady=(12, 4))
        course = ttk.Combobox(dialog, values=[route['name'] for route in routes], state='readonly')
        course.pack(fill='x', padx=12)

        def save():
            if course.current() < 0:
                return
            self.history.rename(attempts[attempt.current()], routes[course.current()]['id'])
            dialog.destroy()
            self.refresh()

        ttk.Button(dialog, text='Save race', command=save).pack(anchor='e', padx=12, pady=12)

    def on_destroy(self, event):
        if event.widget is self.body:
            self.stop()
            if self.surface:
                self.surface.close()

    def label(self, parent, text, size=9, color=INK, **kwargs):
        return self.app._label(parent, text, size, color, **kwargs)

    def open(self, key):
        self.stop()
        self.run = self.reference = None
        if self.surface:
            self.surface.close()
            self.surface = None
        for widget in self.detail.winfo_children():
            widget.destroy()
        if not self.groups:
            self.notice = self.label(self.detail, 'Named Forza races appear here when the telemetry matches the course.', 10,
                                     color=MUTED, wraplength=300, justify='left', anchor='w', width=1)
            self.notice.pack(fill='x', anchor='w')
            return
        self.active_index = int(key)
        name, runs = self.groups[self.active_index]
        self.runs = runs
        header = tk.Frame(self.detail, bg=self.bg)
        header.pack(fill='x')
        self.notice = self.label(header, name, 15, bold=True, display=True, anchor='w', width=1)
        self.notice.pack(side='left', fill='x', expand=True)
        self.app._button(header, 'Identify', lambda: self.assign([self.run])).pack(side='right')
        pickers = tk.Frame(self.detail, bg=self.bg)
        pickers.pack(fill='x', pady=4)
        names = [attempt_label(item) for item in runs]
        self.pickers = []
        for label in ('Attempt', 'Reference'):
            row = tk.Frame(pickers, bg=self.bg)
            row.pack(fill='x', pady=2)
            self.label(row, label, color=MUTED, width=9, anchor='w').pack(side='left')
            picker = ttk.Combobox(row, values=names, state='readonly', width=1, font=self.app._font(13),
                                  style='Vroom.TCombobox')
            picker.pack(side='left', fill='x', expand=True)
            picker.bind('<<ComboboxSelected>>', self.compare)
            self.pickers.append(picker)
        self.pickers[0].current(0)
        best = min((i for i, run in enumerate(runs) if i > 0 and run.comparable),
                   key=lambda i: (runs[i].car != runs[0].car, runs[i].elapsed), default=0)
        self.pickers[1].current(best)
        footer = tk.Frame(self.detail, bg=self.bg)
        footer.pack(side='bottom', fill='x')
        self.output = self.label(footer, '', 9, MUTED, anchor='w', width=1)
        self.output.pack(fill='x')
        controls = tk.Frame(footer, bg=self.bg)
        controls.pack(fill='x')
        self.play = self.app._button(controls, 'Play ghosts', self.toggle, primary=True)
        self.play.pack(side='left')
        self.export_button = self.app._button(controls, 'Export 9:16', self.export)
        self.export_button.pack(side='right', padx=(5, 0))
        self.app._button(controls, 'Open replay', self.open_attempt).pack(side='right', padx=(5, 0))
        self.progress = ttk.Scale(controls, variable=self.speed, from_=0, to=1,
                                  command=lambda value: self.draw_ghosts(), style='Vroom.Horizontal.TScale')
        self.progress.pack(side='left', fill='x', expand=True, padx=6)
        self.result = self.label(self.detail, '', 9, bold=True, anchor='w', width=1)
        self.result.pack(fill='x', pady=(4, 4))
        self.usage = self.label(self.detail, '', 8, MUTED, anchor='w', width=1)
        self.usage.pack(fill='x', pady=(0, 4))
        self.notebook = ttk.Notebook(self.detail, style='Vroom.TNotebook')
        self.notebook.pack(fill='both', expand=True)
        route = tk.Frame(self.notebook, bg=self.bg)
        trace = tk.Frame(self.notebook, bg=self.bg)
        corners = tk.Frame(self.notebook, bg=self.bg)
        self.notebook.add(route, text='Map')
        self.notebook.add(trace, text='Traces')
        self.notebook.add(corners, text='Corners')
        mode = ttk.Combobox(route, values=('Time delta', 'Speed'), state='readonly', width=11,
                            style='Vroom.TCombobox', font=self.app._font(13))
        mode.set(self.mode)
        mode.pack(anchor='e', pady=(0, 3))

        def recolor(event):
            self.mode = mode.get()
            self.draw_map()

        mode.bind('<<ComboboxSelected>>', recolor)
        self.map = tk.Canvas(route, bg='#17353c', highlightthickness=0, width=1, height=1)
        self.map.pack(fill='both', expand=True)
        self.surface = ForzaTiles(self.map, lambda status: None)
        self.map.bind('<Configure>', lambda event: self.draw_map())
        self.scope = tk.Canvas(trace, bg='#17353c', highlightthickness=0, width=1, height=1)
        self.scope.pack(fill='both', expand=True)
        self.scope.bind('<Configure>', lambda event: self.draw_traces())
        self.scope.bind('<Button-1>', self.seek_plot)
        columns = ('turn', 'delta', 'apex', 'exit', 'brake')
        self.turns = ttk.Treeview(corners, columns=columns, show='headings', style='Drives.Treeview')
        for column, title, width in zip(columns, ('Turn', 'Time Δ', 'Apex mph', 'Exit mph', 'Peak brake'), (47, 73, 94, 80, 94)):
            self.turns.heading(column, text=title)
            self.turns.column(column, width=width, minwidth=48)
        scroll = ttk.Scrollbar(corners, command=self.turns.yview, style='Vroom.Vertical.TScrollbar')
        scroll.pack(side='right', fill='y')
        self.turns.configure(yscrollcommand=scroll.set)
        self.turns.pack(fill='both', expand=True)
        self.turns.bind('<<TreeviewSelect>>', self.corner_detail)
        self.turns.bind('<Double-1>', self.open_attempt)
        self.corner_notice = self.label(corners, '', 9, MUTED, width=1, anchor='w',
                                        justify='left', wraplength=round(360 * self.app.ui_scale))
        self.corner_notice.pack(fill='x')
        self.corner_slip = tk.Frame(corners, bg=self.bg)
        self.corner_wheels = []
        for name in ('FL', 'FR', 'RL', 'RR'):
            tile = tk.Frame(self.corner_slip)
            tile.pack(side='left', fill='x', expand=True, padx=2)
            number = tk.Label(tile, fg='#ffffff', font=self.app._font(10, True, True))
            number.pack(anchor='e', padx=5)
            label = tk.Label(tile, text=name, fg='#f6e8f1', font=self.app._font(9))
            label.pack(anchor='w', padx=5)
            self.corner_wheels.append((tile, label, number))
        self.compare()

    def compare(self, event=None):
        self.stop()
        self.run, reference = (self.runs[picker.current()] for picker in self.pickers)
        matches = (self.run.key != reference.key and self.run.comparable and reference.comparable
                   and same_course(self.run, reference))
        self.reference = reference if matches else None
        self.play.configure(state='normal' if matches else 'disabled')
        self.export_button.configure(state='normal' if matches else 'disabled')
        self.map_paths = ()
        self.speed.set(0)
        self.duration = max(run.elapsed for run in self.visible_runs())
        self.progress.configure(to=max(self.duration, 0.1))
        self.corners = corner_comparison(self.run, reference) if matches else []
        self.sectors = sector_comparison(self.run, reference) if matches else []
        a = input_share(self.run)
        b = input_share(reference) if matches else ()
        shares = [f'{left:.0%}/{right:.0%}' for left, right in zip(a, b)] if matches else [f'{value:.0%}' for value in a]
        self.usage.configure(text='  ·  '.join(f'{label} {value}'
                                               for label, value in zip(('Full gas', 'Brake', 'Coast'), shares)))
        result = self.car(self.run)
        if matches:
            delta = self.run.elapsed - reference.elapsed
            result = f'{timecode(self.run.elapsed)} vs {timecode(reference.elapsed)}  ·  {delta:+.3f}s'
        self.result.configure(text=result)
        children = self.turns.get_children()
        if children:
            self.turns.delete(*children)
        for number, (_, _, delta) in enumerate(self.sectors, 1):
            self.turns.insert('', 'end', iid=f'S{number}', values=(f'S{number}', f'{delta:+.2f}s', '', '', ''))
        for corner in self.corners:
            self.turns.insert('', 'end', iid=str(corner.number), values=(
                f'T{corner.number}', f'{corner.delta:+.2f}s',
                f'{corner.apex_mph:.0f} / {corner.best_apex_mph:.0f}',
                f'{corner.exit_mph:.0f} / {corner.best_exit_mph:.0f}',
                f'{corner.brake_pct:.0f}% / {corner.best_brake_pct:.0f}%'))
        self.corner_notice.configure(text='Select a turn to inspect it and double-click to replay it.'
                                     if self.corners else 'No distinct corners detected.')
        self.corner_slip.pack_forget()
        self.draw_map()
        self.draw_traces()
        self.draw_ghosts()

    def visible_runs(self):
        return (self.run, self.reference) if self.reference else (self.run,)

    def draw_map(self):
        if not self.run:
            return
        self.surface.cancel()
        self.map.delete('all')
        width, height = self.map.winfo_width(), self.map.winfo_height()
        points = [dict(x=p.x, z=p.z) for attempt in self.visible_runs() for p in attempt.path]
        path = self.surface.show(points, width, height) or project_route(points, width, height)
        count = len(self.run.path)
        self.map_paths = (path[:count], path[count:])
        if not path:
            return
        if self.reference:
            self.map.create_line(*[coordinate for p in path[count:] for coordinate in p], fill='#faf4e6', width=2)
        peak = self.run.peak
        mode = self.mode if self.reference else 'Speed'
        for index, (point, end) in enumerate(zip(path[:count-1], path[1:count])):
            a = self.run.path
            value = a[index].mph
            if mode == 'Time delta':
                b = self.reference.path
                value = (clock(a[index+1])-clock(a[index])) - (clock(b[index+1])-clock(b[index]))
            self.map.create_line(*point, *end, fill=pace_color(value, peak, mode), width=4,
                                 capstyle='round')
        for corner in self.corners:
            x, y = path[corner.turn]
            tag = f'corner{corner.number}'
            self.map.create_oval(x-10, y-10, x+10, y+10, fill='#17353c', outline='#ffd070', tags=tag)
            self.map.create_text(x, y, text=str(corner.number), fill='#fff1c2', font=self.app._font(9), tags=tag)
            self.map.tag_bind(tag, '<Button-1>', lambda event, i=corner.turn: self.seek_index(i))
        legend = 'Low speed  ·  Medium  ·  High' if mode == 'Speed' else 'Mint gains time  ·  Pink loses time'
        self.map.create_rectangle(7, height-23, min(width-6, 235), height-5, fill='#17353c', outline='')
        self.map.create_text(12, height-14, text=legend, anchor='w', fill='#fff1c2',
                             font=self.app._font(11))
        self.draw_ghosts()

    def draw_traces(self):
        if not self.run:
            return
        self.scope.delete('all')
        w, h = self.scope.winfo_width(), self.scope.winfo_height()
        pad = 10
        if w < 35 or h < 40:
            return
        both = [point for run in self.visible_runs() for point in run.path]
        channels = (('Speed', 'mph', max(self.run.peak, self.reference.peak, 1), '#73edce'),
                    ('Throttle', 'throttle', 1, '#8ccaff'), ('Brake', 'brake', 1, '#ff859e'),
                    ('RPM', 'rpm', max(1, max(p.rpm for p in both)), '#ffcb78'),
                    ('Steering', 'steering', 1, '#cbb2ff'),
                    ('Tire slip', 'slip', max(1, max(p.slip for p in both)), '#efbbef'))
        height = h / len(channels)
        for row, (label, key, maximum, tint) in enumerate(channels):
            top, bottom = row * height, (row + 1) * height
            self.scope.create_text(pad, top + 5, text=label, anchor='nw', fill='#e0eada',
                                   font=self.app._font(11, True))
            self.scope.create_line(pad, bottom - pad, w - pad, bottom - pad, fill='#46666a')
            for run, color in zip(self.visible_runs(), (tint, '#a0aead')):
                if len(run.path) < 2:
                    continue
                points = [(pad + index * (w - 2 * pad) / (len(run.path)-1),
                           bottom - pad - ((getattr(point, key) + 1) / 2 if key == 'steering'
                                           else getattr(point, key) / maximum) * max(1, height - 23))
                          for index, point in enumerate(run.path)]
                self.scope.create_line(*[v for point in points for v in point], fill=color, width=2)

    def seek_plot(self, event):
        count = len(self.run.path)
        fraction = max(0, min(1, (event.x - 10) / max(1, self.scope.winfo_width() - 20)))
        self.seek_index(round((count - 1) * fraction))

    def seek_index(self, index):
        self.speed.set(clock(self.run.path[index]) - clock(self.run.path[0]))
        self.draw_ghosts()

    def draw_ghosts(self):
        if not self.run or not hasattr(self, 'map_paths'):
            return
        self.map.delete('ghost')
        seconds = self.speed.get()
        values = []
        for run, path, fill in zip(self.visible_runs(), self.map_paths, ('#62f5cc', '#fff3ab')):
            index, following, mix = matched_point(run, seconds)
            position = run.path[index].mph * (1-mix) + run.path[following].mph * mix
            values.append(position)
            if path:
                a, b = path[index], path[following]
                x, y = a[0]*(1-mix)+b[0]*mix, a[1]*(1-mix)+b[1]*mix
                self.map.create_oval(x-5, y-5, x+5, y+5, fill=fill, outline='#182a34', tags='ghost')
        speeds = ' / '.join(f'{value:.0f}' for value in values)
        self.output.configure(text=f'{timecode(seconds)}  ·  {speeds} mph  ·  {self.run.verdict}')
        self.scope.delete('cursor')
        index, following, fraction = matched_point(self.run, seconds)
        w = self.scope.winfo_width()
        x = 10 + (index + fraction) * max(1, w - 20) / max(1, len(self.run.path) - 1)
        self.scope.create_line(x, 0, x, self.scope.winfo_height(), fill='#fff3ab', tags='cursor')

    def corner_detail(self, event=None):
        self.corner_slip.pack_forget()
        selected = self.turns.selection()
        if not selected:
            return
        if selected[0].startswith('S'):
            start, end, delta = self.sectors[int(selected[0][1:])-1]
            self.seek_index(start)
            duration = clock(self.run.path[end]) - clock(self.run.path[start])
            self.corner_notice.configure(text=f'{selected[0]} · {duration:.2f}s · {delta:+.2f}s vs reference')
            return
        corner = self.corners[int(selected[0])-1]
        self.seek_index(corner.turn)
        before, after = self.run.path[corner.start], self.run.path[corner.end]
        packet = self.app.recorder.telemetry_at(self.run.session, self.run.path[corner.turn].t)
        detail = f'T{corner.number} · {clock(after)-clock(before):.2f}s · entry {before.mph:.0f} mph'
        if packet:
            stats = ('tire_temperature', 'tire_slip_angle', 'suspension_travel_m')
            detail += '\nFL / FR / RL / RR'
            for label, field in zip(('Temp', 'Angle', 'Travel m'), stats):
                detail += f"\n{label}  " + ' / '.join(f"{packet[f'{field}_{wheel}']:.2f}" for wheel in WHEELS)
            detail += '\nCombined tire slip'
            for wheel, (tile, label, number) in zip(WHEELS, self.corner_wheels):
                slip = abs(packet[f'tire_combined_slip_{wheel}'])
                color = slip_color(slip)
                tile.configure(bg=color)
                label.configure(bg=color)
                number.configure(bg=color, text=f'{slip:.2f}')
            self.corner_slip.pack(fill='x', pady=(4, 0))
        self.corner_notice.configure(text=detail)

    def open_attempt(self, event=None):
        before, after, mix = matched_point(self.run, self.speed.get())
        target = self.run.path[before].t * (1 - mix) + self.run.path[after].t * mix
        self.app.open_session(self.run.session)
        self.app._seek(max(self.run.start_seconds, min(target, self.run.end_seconds)))

    def toggle(self):
        if self.running:
            self.stop()
            return
        self.running = True
        self.play.configure(text='Pause')
        if self.speed.get() >= self.duration:
            self.speed.set(0)
        self.start_clock = time.monotonic() - self.speed.get()
        self.tick()

    def stop(self):
        self.running = False
        if self.job is not None:
            self.body.after_cancel(self.job)
            self.job = None
        if hasattr(self, 'play') and self.play.winfo_exists():
            self.play.configure(text='Play ghosts')

    def tick(self):
        self.job = None
        if self.running:
            self.speed.set(min(self.duration, time.monotonic() - self.start_clock))
            self.draw_ghosts()
            if self.speed.get() < self.duration:
                self.job = self.body.after(33, self.tick)
            else:
                self.stop()

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.body, defaultextension='.mp4',
                                           filetypes=[('MP4 video', '*.mp4')],
                                           initialfile='vroom-ghost-replay.mp4')
        if not path:
            return
        run, reference = self.run, self.reference
        title = self.groups[self.active_index][0]
        self.output.configure(text='Exporting replay…')

        def worker():
            try:
                export_ghost(Path(path), title, run, reference)
                self.events.put('Ghost replay saved.')
            except (OSError, ValueError, RuntimeError) as error:
                self.events.put(str(error))

        def poll():
            if not self.body.winfo_exists():
                return
            if self.events.empty():
                self.body.after(150, poll)
            else:
                self.output.configure(text=self.events.get_nowait())

        threading.Thread(target=worker, daemon=True).start()
        poll()
