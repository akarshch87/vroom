"""Local stats and editing panels layered inside the vroom replay window."""
import tkinter as tk
import math
from tkinter import ttk

from analysis_tools import lap_summary
from menu_tiles import CREAM, MUTED, PALE, VIOLET, Entry, TileGrid
from race_history import RaceHistory
from race_view import RaceView
from stat_bubble import StatBubble
from telemetry_panel import LiveCockpit, PAGES, TelemetryPanel, gauge_readings


class Inspector:
    def __init__(self, app, host):
        self.app, self.host = app, host
        self.recorder = app.recorder
        self.panel = None
        self.bg = CREAM
        self.page = None
        self.grid = None
        self.history = RaceHistory(self.recorder)

    def open(self, title, page=None):
        self.close()
        self.page = page
        if page:
            self.app.set_navigation(page)
            if self.app.playing:
                self.app.toggle_play()
        self.panel = self.app._card(self.host, padding=15)
        header = tk.Frame(self.panel.body, bg=self.bg)
        header.pack(fill='x', pady=(0, 10))
        self.app._label(header, title, 19, bold=True, display=True).pack(side='left')
        self.app._button(header, 'Close', self.close).pack(side='right')
        body = tk.Frame(self.panel.body, bg=self.bg)
        body.pack(fill='both', expand=True)
        if page:
            self.panel.place(x=0, y=0, relwidth=1, relheight=1)
        else:
            self.panel.place(relx=1, x=-8, y=8, anchor='ne', relheight=1, height=-16)
        self.resize()
        self.panel.lift()
        return body

    def resize(self):
        if self.panel and not self.page:
            self.panel.place_configure(width=round(410 * self.app.ui_scale))
        if self.grid:
            self.grid.resize(self.app.ui_scale)

    def close(self):
        if self.panel:
            self.panel.destroy()
            self.panel = None
        self.page = self.grid = None
        self.app.set_navigation('Replays')

    def row(self, parent, label, value):
        row = tk.Frame(parent, bg=self.bg)
        row.pack(fill='x', pady=5)
        self.app._label(row, label, 10, MUTED).pack(side='left')
        self.app._label(row, value, 10, bold=True).pack(side='right')

    def notice(self, parent, text):
        label = self.app._label(parent, text, 10, MUTED, width=1,
                                anchor='w', justify='left', wraplength=round(336 * self.app.ui_scale))
        label.pack(fill='x', pady=(3, 12))
        return label

    def table(self, parent, columns, primary=None):
        frame = tk.Frame(parent, bg=self.bg)
        frame.pack(fill='both', expand=True, pady=(0, 10))
        tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns],
                            show='tree headings' if primary else 'headings',
                            style='Drives.Treeview', selectmode='browse')
        if primary:
            tree.heading('#0', text=primary, anchor='w')
            tree.column('#0', width=round(150 * self.app.ui_scale), minwidth=80)
        for key, label, width in columns:
            tree.heading(key, text=label, anchor='w')
            tree.column(key, width=round(width * self.app.ui_scale), minwidth=24, stretch=not primary)
        scroll = ttk.Scrollbar(frame, command=tree.yview, style='Vroom.Vertical.TScrollbar')
        scroll.pack(side='right', fill='y')
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side='left', fill='both', expand=True)
        return tree

    def lifetime(self):
        body = self.open('Lifetime stats', 'Stats')
        sessions = self.recorder.sessions()
        duration = int(sum(session['duration_seconds'] for session in sessions))
        rows = (
            ('Drives', f'{len(sessions):,}'),
            ('Driving time', f'{duration // 3600}h {duration % 3600 // 60:02d}m'),
            ('Estimated distance', f"{sum(s['distance_miles'] for s in sessions):,.1f} mi"),
            ('Top speed', f"{max((s['max_speed_mph'] for s in sessions), default=0):.0f} mph"),
        )
        for index, (title, value) in enumerate(rows):
            cell = tk.Frame(body, bg=self.bg)
            row, column = divmod(index, 2)
            cell.grid(row=row, column=column, sticky='ew', padx=5, pady=5)
            body.columnconfigure(column, weight=1, uniform='stats')
            tile = StatBubble(cell, title, tk.StringVar(cell, value=value),
                              self.app._font(15), self.app._font(28, True, True))
            tile.configure(height=round(102 * self.app.ui_scale))
            tile.pack(fill='x')

    def garage(self):
        body = self.open('Garage', 'Garage')
        garage = self.app.garage
        cars = garage.summary()
        if not cars:
            self.notice(body, 'Your cars appear here after a recorded drive.')
            return
        choice = str(cars[0]['car_ordinal'])
        name = tk.StringVar(body)
        labels = {}

        def select(key):
            nonlocal choice
            choice = key
            name.set(labels[key])

        def save():
            garage.rename(int(choice), name.get())
            populate()

        edit = tk.Frame(body, bg=self.bg)
        edit.pack(side='bottom', fill='x', pady=(8, 0))
        self.app._label(edit, 'Car name', 10, MUTED).pack(side='left', padx=(0, 8))
        self.app._button(edit, 'Save name', save, primary=True).pack(side='right', padx=(8, 0))
        ttk.Entry(edit, textvariable=name, font=self.app._font(15)).pack(side='left', fill='x', expand=True)
        self.grid = TileGrid(body, select, self.app._font(17, True, True), self.app._font(12), columns=3)
        self.grid.pack(fill='both', expand=True)

        def populate():
            custom_names = garage.names()
            tiles = []
            for car in cars:
                key = str(car['car_ordinal'])
                labels[key] = custom_names.get(key, f'Car {key}')
                tiles.append(Entry(key, labels[key], f"{car['drives']} drives · {car['distance_miles']:.1f} mi",
                                   f"{car['max_speed_mph']:.0f} mph"))
            self.grid.populate(tiles, choice)
            select(choice)

        populate()
        self.resize()

    def races(self):
        body = self.open('Race history', 'Races')
        RaceView(self.app, body, self.history)

    def details(self):
        body = self.open('Drive details')
        try:
            sample = self.recorder.telemetry_at(self.app.selected_id, self.app.play_seconds)
        except ValueError:
            sample = None
        if not sample:
            self.notice(body, 'Detailed telemetry is unavailable at this point.')
            return
        self.notice(body, f"Telemetry at {sample['elapsed_seconds']:.1f} seconds")
        tree = self.table(body, (('field', 'Field', 218), ('value', 'Value', 100)))
        for key, value in sample.items():
            if key != 'elapsed_seconds':
                display = f'{value:,.2f}' if isinstance(value, float) else str(value)
                tree.insert('', 'end', values=(key.replace('_', ' ').capitalize(), display))

    def laps(self):
        body = self.open('Lap history')
        laps = lap_summary(self.recorder.telemetry_samples(self.app.selected_id))
        if not laps:
            self.notice(body, 'Forza did not report laps for this drive.')
            return
        tree = self.table(body, (('lap', 'Lap', 55), ('best', 'Game best', 96),
                                 ('speed', 'Top speed', 95), ('start', 'Start', 70)))
        for lap in laps:
            best = f"{lap['best_lap_s']:.2f} s" if lap['best_lap_s'] is not None else '—'
            tree.insert('', 'end', values=(lap['lap'], best, f"{lap['max_speed_mph']:.0f} mph",
                                          f"{lap['start']:.1f} s"))

    def compare(self):
        body = self.open('Compare drives')
        sessions = self.app.sessions
        if len(sessions) < 2:
            self.notice(body, 'Save two drives to compare their stats.')
            return
        labels = [self.app.memories.get(s['id'])['name'] or s['started_at'][:16].replace('T', ' ')
                  for s in sessions]
        pickers = []
        for index in range(2):
            picker = ttk.Combobox(body, values=labels, state='readonly', font=self.app._font(14),
                                  style='Vroom.TCombobox', width=1)
            picker.current(index)
            picker.pack(fill='x', pady=(0, 9))
            pickers.append(picker)
        results = tk.Frame(body, bg=self.bg)
        results.pack(fill='x')

        def update(event=None):
            for widget in results.winfo_children():
                widget.destroy()
            first, second = (sessions[picker.current()] for picker in pickers)
            for label, key, unit, decimals in (
                ('Distance', 'distance_miles', 'mi', 1),
                ('Duration', 'duration_seconds', 's', 0),
                ('Top speed', 'max_speed_mph', 'mph', 0),
            ):
                self.row(results, label, f'{first[key]:.{decimals}f} / {second[key]:.{decimals}f} {unit}')

        for picker in pickers:
            picker.bind('<<ComboboxSelected>>', update)
        update()

    def live(self):
        body = self.open('Live telemetry', 'Live')
        cockpit = LiveCockpit(body, self.app)
        cockpit.pack(fill='x')
        options = tk.Frame(body, bg=self.bg)
        options.pack(fill='x', pady=8)
        deck = TelemetryPanel(body, lambda channel: None, self.app._font(14), self.app._font(22, True, True))
        deck.resize(self.app.ui_scale)
        deck.pack(fill='x')
        for page in PAGES:
            self.app._button(options, page, lambda value=page: deck.set_page(value)).pack(side='left', padx=(0, 6))
        details = self.notice(body, '')
        history = [run for _, runs in self.history.groups(self.app.sessions) for run in runs
                   if run.verdict == 'Timed lap']
        reference = None
        sample_index = 0
        last_lap = None

        def update():
            nonlocal reference, sample_index, last_lap
            if not body.winfo_exists():
                return
            point = self.recorder.status(detailed=True).get('latest')
            lap_time = point.get('current_lap_s', 0) if point else 0
            delta = None
            if 0 < lap_time < 2.5 and (last_lap is None or lap_time < last_lap):
                matches = [run for run in history if run.car == point['car_ordinal'] and
                           math.hypot(run.path[0].x - point['x'], run.path[0].z - point['z']) < 65]
                reference = min(matches, key=lambda run: run.elapsed, default=None)
                sample_index = 0
            if reference and lap_time > 0:
                path = reference.path
                distances = [(math.hypot(path[i].x-point['x'], path[i].z-point['z']), i)
                             for i in range(max(0, sample_index-4), min(len(path), sample_index+10))]
                error, sample_index = min(distances)
                if error < 45:
                    delta = lap_time - (path[sample_index].t - path[0].t)
            last_lap = lap_time if lap_time > 0 else None
            readings = gauge_readings(point, point)
            cockpit.update_data(readings, point.get('timestamp_ms') if point else None, delta)
            deck.update_readings(readings)
            if point:
                tires = ' / '.join(f"{point[f'tire_temperature_{wheel}']:.0f}°"
                                   for wheel in ('front_left', 'front_right', 'rear_left', 'rear_right'))
                details.configure(text=f'Tire temperatures (FL / FR / RL / RR): {tires}')
            else:
                details.configure(text='Waiting for Forza Data Out')
            self.app.root.after(80, update)

        update()

    def edit(self, title, prompt, value, save, multiline=False):
        body = self.open(title)
        hint = self.notice(body, prompt)
        if multiline:
            editor = tk.Text(body, height=6, wrap='word', bg=PALE, fg='#1b2330',
                             insertbackground='#1b2330', relief='flat', font=self.app._font(15))
            editor.insert('1.0', value)
            read = lambda: editor.get('1.0', 'end-1c')
        else:
            editor = ttk.Entry(body, font=self.app._font(15))
            editor.insert(0, value)
            read = editor.get
        editor.pack(fill='x', pady=(0, 10))
        editor.focus_set()

        def submit():
            try:
                save(read())
            except ValueError as error:
                hint.configure(text=str(error))
                return
            self.close()

        self.app._button(body, 'Save', submit, primary=True).pack(anchor='e')
        if not multiline:
            editor.bind('<Return>', lambda event: submit())

    def video_sync(self):
        if not self.app.video_path:
            self.notice(self.open('Video sync'), 'This drive has no gameplay clip.')
            return
        self.edit('Video sync', 'Enter the time in seconds on the drive timeline that matches the first video frame.',
                  f'{self.app.video_offset:.2f}', self.app.set_video_offset)
