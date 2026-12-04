"""Native desktop interface for recording and replaying FH6 drives."""
import argparse
import ctypes
import sys
import bisect
import math
import queue
import socket
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk, simpledialog, filedialog, font as tkfont

from recorder import ROOT, Recorder, listen
from memories import Memories
from music import MusicMonitor
from tray import Tray
from instance import InstanceLock
import startup
from stats_window import show_stats
from details_window import show_details
from garage import Garage
from explore import garage_window, race_window, speed_chart, demo_window, dashboard_window, compare_window
from spotify_link import Spotify, REDIRECT
from phone_view import PhoneView
from video_library import VideoLibrary
from pill_button import PillButton
from stat_bubble import StatBubble

BG = '#10121b'
PANEL = '#191d2a'
SURFACE = '#252b3b'
LINE = '#30384c'
TEXT = '#f5f6fc'
MUTED = '#a8b0c6'
ACCENT = '#d8f989'
RED = '#ff9a9e'
INK = '#192416'
MAP = '#121827'
LAVENDER = '#beccff'


def enable_dpi_awareness():
    """Render at native display resolution on Windows when possible."""
    if sys.platform != 'win32':
        return False
    try:
        user32 = ctypes.windll.user32
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_bool
        if set_context(ctypes.c_void_p(-4)):  # Per-monitor v2, before creating the window.
            return True
    except (AttributeError, OSError):
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def format_time(seconds):
    seconds = max(0, int(seconds or 0))
    return f'{seconds // 60}:{seconds % 60:02d}'


def project_route(points, width, height, padding=28):
    """Scale X and Z world coordinates onto a canvas preserving aspect ratio."""
    if not points or width <= padding * 2 or height <= padding * 2:
        return []
    xs = [p['x'] for p in points]
    zs = [p['z'] for p in points]
    if not all(math.isfinite(v) for v in xs + zs):
        return []
    lo_x, hi_x, lo_z, hi_z = min(xs), max(xs), min(zs), max(zs)
    scale = min((width - padding * 2) / max(hi_x - lo_x, 1),
                (height - padding * 2) / max(hi_z - lo_z, 1))
    cx, cz = (lo_x + hi_x) / 2, (lo_z + hi_z) / 2
    return [(width / 2 + (p['x'] - cx) * scale,
             height / 2 - (p['z'] - cz) * scale) for p in points]


def nice_date(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime('%b %d, %Y  %I:%M %p').replace(' 0', ' ')
    except (ValueError, TypeError):
        return 'Saved drive'


def interface_scale(width, height):
    """Scale in eighths with enough room for every control at each size."""
    step = math.floor(8 * min(width / 1080, height / 740))
    return max(8, min(step, 15)) / 8


class Vroom:
    def __init__(self, root, recorder, udp_port=5301, bound_socket=None, telemetry_error=None):
        self.root, self.recorder, self.udp_port = root, recorder, udp_port
        self.memories = Memories(recorder)
        self.garage = Garage(recorder)
        self.spotify = None
        self.spotify_messages = queue.Queue()
        self.forward_port = None
        self.phone_view = None
        self.video_library = VideoLibrary(ROOT / 'videos')
        self.video_session = None
        self.video_stopping = False
        self.stop_event = threading.Event()
        self.listener = None
        if telemetry_error is None:
            self.listener = threading.Thread(target=listen, args=(recorder, udp_port, self.stop_event, bound_socket),
                kwargs={'forward_to': lambda: ('127.0.0.1', self.forward_port) if self.forward_port else None}, daemon=True)
            self.listener.start()
        else:
            recorder.receiver_error = telemetry_error
        self.sessions = []
        self.favorites_only = False
        self.selected_id = None
        self.points = []
        self.route_cache = None
        self.map_image = None
        self.map_bounds = None
        self.map_cache = None
        self.point_times = []
        self.position = 0
        self.playing = False
        self.last_frame = None
        self.play_seconds = 0.0
        self.playback_speed = tk.DoubleVar(value=1.0)
        self.dragging = False
        self.last_recording = False
        self.closed = False
        self.music_monitor = MusicMonitor()
        self.music_monitor.start()
        self.tray = Tray(self.show_window, self.quit_app, ROOT / 'vroom.ico')
        self.tray_available = self.tray.start()
        root.title('vroom')
        root.configure(bg=BG)
        try:
            root.iconbitmap(str(ROOT / 'vroom.ico'))
        except tk.TclError:
            pass
        root.geometry('1190x770')
        root.minsize(940, 690)
        root.protocol('WM_DELETE_WINDOW', self.hide_window)
        self.ui_scale = 1.0
        self.fonts = {}
        self.buttons = []
        self.tiles = []
        self.layout_job = None
        self._styles()
        self._build()
        root.bind('<Configure>', self._schedule_layout, add='+')
        self.refresh_sessions()
        self.refresh_status()
        self.animate()
        self.poll_tray()

    def _styles(self):
        style = self.style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('Drives.Treeview', background=PANEL, foreground=TEXT,
                        fieldbackground=PANEL, bordercolor=PANEL, lightcolor=PANEL,
                        darkcolor=PANEL, borderwidth=0, rowheight=44,
                        font=self._font(15))
        style.map('Drives.Treeview', background=[('selected', '#303b56')],
                  foreground=[('selected', TEXT)])
        style.configure('Vroom.Horizontal.TScale', background=LAVENDER,
                        troughcolor=LINE, bordercolor=PANEL, lightcolor=LAVENDER,
                        darkcolor=LAVENDER, borderwidth=0, sliderlength=16)
        style.map('Vroom.Horizontal.TScale', background=[('disabled', LINE),
                                                        ('active', ACCENT)])
        style.configure('Vroom.TCombobox', padding=4, bordercolor=LINE,
                        lightcolor=SURFACE, darkcolor=SURFACE)
        style.map('Vroom.TCombobox', fieldbackground=[('readonly', SURFACE)],
                  foreground=[('readonly', TEXT)], selectbackground=[('readonly', SURFACE)],
                  selectforeground=[('readonly', TEXT)], background=[('readonly', SURFACE)],
                  arrowcolor=[('readonly', LAVENDER)])
        style.configure('Vroom.Vertical.TScrollbar', background=SURFACE,
                        troughcolor=PANEL, bordercolor=PANEL, lightcolor=SURFACE,
                        darkcolor=SURFACE, borderwidth=0, arrowcolor=MUTED, width=10)
        style.map('Vroom.Vertical.TScrollbar', background=[('active', LINE)])

    def _label(self, parent, text='', size=10, color=TEXT, bold=False, **kwargs):
        return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                        font=self._font(round(size * 1.5), bold), **kwargs)

    def _font(self, pixels, bold=False):
        key = pixels, bold
        if key not in self.fonts:
            self.fonts[key] = tkfont.Font(root=self.root, family='Segoe UI',
                                         size=-round(pixels * self.ui_scale),
                                         weight='bold' if bold else 'normal')
        return self.fonts[key]

    def _button(self, parent, text, command, primary=False):
        bg, fg = (ACCENT, INK) if primary else (SURFACE, TEXT)
        button = PillButton(parent, text=text, command=command, fill=bg, foreground=fg,
                            hover='#edfdbb' if primary else '#363f57', font=self._font(14, True))
        button.resize(self.ui_scale)
        if button.winfo_toplevel() == self.root:
            self.buttons.append(button)
        return button

    def _menu(self, parent, text):
        button = tk.Menubutton(parent, text=text, bg=SURFACE, fg=TEXT, cursor='hand2',
                               activebackground=LINE, activeforeground=TEXT,
                               relief='flat', padx=12, pady=9, font=self._font(14, True))
        menu = tk.Menu(button, tearoff=False, font=self._font(14))
        button.configure(menu=menu)
        return button, menu

    def _build(self):
        container = self.container = tk.Frame(self.root, bg=BG, padx=24, pady=18)
        container.place(relx=0.5, anchor='n', relheight=1, width=1190)
        self._build_header(container)
        self.error_var = tk.StringVar()
        self.error_label = self._label(container, color=RED, size=9,
                                       textvariable=self.error_var, anchor='w', justify='left',
                                       wraplength=820)
        body = tk.Frame(container, bg=BG)
        body.pack(fill='both', expand=True, pady=(16, 0))
        self.body = body
        self._build_library(body)
        self._build_replay(body)

    def _schedule_layout(self, event):
        if event.widget == self.root and self.layout_job is None and not self.closed:
            self.layout_job = self.root.after_idle(self._resize_layout)

    def _resize_layout(self):
        self.layout_job = None
        width, height = self.root.winfo_width(), self.root.winfo_height()
        scale = interface_scale(width, height)
        self.container.place_configure(width=min(width, round(1360 * scale)))
        if scale == self.ui_scale:
            return
        self.ui_scale = scale
        for (pixels, _), font in self.fonts.items():
            font.configure(size=-round(pixels * scale))
        for button in self.buttons:
            button.resize(scale)
        for tile in self.tiles:
            tile.configure(height=round(74 * scale))
        self.container.configure(padx=round(24 * scale), pady=round(18 * scale))
        self.sidebar.configure(width=round(276 * scale))
        self.music_panel.configure(height=round(74 * scale))
        self.style.configure('Drives.Treeview', rowheight=round(44 * scale))
        self.style.configure('Vroom.Horizontal.TScale', sliderlength=round(18 * scale))
        self.style.configure('Vroom.TCombobox', padding=round(4 * scale))
        self.style.configure('Vroom.Vertical.TScrollbar', width=round(10 * scale))
        self.tree.column('duration', width=round(50 * scale))
        self.error_label.configure(wraplength=round(820 * scale))
        self.empty_route.configure(padx=round(28 * scale), pady=round(24 * scale))
        self.empty_route_detail.configure(wraplength=round(360 * scale))
        self._draw_mark()
        self.route_cache = None
        self.draw_route()

    def _build_header(self, parent):
        header = tk.Frame(parent, bg=BG)
        header.pack(fill='x')
        self.mark = tk.Canvas(header, bg=BG, highlightthickness=0)
        self.mark.pack(side='left', padx=(0, 10))
        self._draw_mark()
        self._label(header, 'vroom', 23, bold=True).pack(side='left')
        status = tk.Frame(header, bg=SURFACE, padx=10, pady=5)
        status.pack(side='left', padx=16)
        self.status_dot = tk.Canvas(status, width=8, height=8, bg=SURFACE,
                                    highlightthickness=0)
        self.status_dot.create_oval(1, 1, 7, 7, fill=MUTED, outline='', tags='dot')
        self.status_dot.pack(side='left', padx=(0, 6))
        self.status_label = self._label(status, 'Waiting for Forza', 9, MUTED)
        self.status_label.pack(side='left')
        options, menu = self._menu(header, 'Settings')
        options.pack(side='right')
        self.record_button = self._button(header, 'Start drive', self.toggle_record, primary=True)
        self.record_button.pack(side='right', padx=8)
        self.video_button = self._button(header, 'Record video', self.toggle_video)
        self.video_button.pack(side='right')
        try:
            initial_startup = startup.enabled(ROOT)
        except OSError:
            initial_startup = False
        self.startup_var = tk.BooleanVar(value=initial_startup)
        menu.add_checkbutton(label='Start with Windows', variable=self.startup_var,
                             command=self.toggle_startup)
        menu.add_command(label='Forza setup', command=self.show_forza_setup)
        menu.add_command(label='Live dashboard', command=lambda: dashboard_window(self.root, self.recorder))
        menu.add_command(label='Phone view', command=self.show_phone_view)
        menu.add_command(label='Forward telemetry', command=self.configure_forwarding)
        map_menu = tk.Menu(menu, tearoff=False, font=self._font(14))
        map_menu.add_command(label='Load map image', command=self.load_map)
        map_menu.add_command(label='Clear map image', command=self.clear_map)
        menu.add_cascade(label='Route map', menu=map_menu)
        music_menu = tk.Menu(menu, tearoff=False, font=self._font(14))
        music_menu.add_command(label='Connect Spotify', command=self.connect_spotify)
        for label, action in (('Play', 'play'), ('Pause', 'pause'), ('Next track', 'next'), ('Previous track', 'previous')):
            music_menu.add_command(label=label, command=lambda a=action: self.spotify_control(a))
        menu.add_cascade(label='Spotify', menu=music_menu)
        menu.add_command(label='Demo', command=lambda: demo_window(self.root))
        menu.add_separator()
        menu.add_command(label='Quit vroom', command=self.quit_app)

    def _draw_mark(self):
        scale = self.ui_scale
        size = round(42 * scale)
        self.mark.configure(width=size, height=size)
        self.mark.delete('all')
        self.mark.create_oval(1, 1, size - 1, size - 1, fill=ACCENT, outline='')
        self.mark.create_line(13 * scale, 14 * scale, 21 * scale, 28 * scale,
                              30 * scale, 13 * scale, width=3 * scale, fill=INK,
                              joinstyle='round', capstyle='round')

    def _build_library(self, parent):
        sidebar = self.sidebar = tk.Frame(parent, bg=PANEL, width=276)
        sidebar.pack(side='left', fill='y', padx=(0, 14))
        sidebar.pack_propagate(False)
        heading = tk.Frame(sidebar, bg=PANEL)
        heading.pack(fill='x', padx=16, pady=(14, 8))
        self._label(heading, 'Saved drives', 14, bold=True).pack(side='left')
        self.library_count = self._label(heading, size=9, color=LAVENDER)
        self.library_count.pack(side='right')
        tabs = tk.Frame(sidebar, bg=PANEL)
        tabs.pack(fill='x', padx=12, pady=(0, 10))
        self.all_button = self._button(tabs, 'All drives', lambda: self.filter_sessions(False))
        self.all_button.configure(bg='#303b56')
        self.all_button.pack(side='left', padx=(0, 6))
        self.favorites_button = self._button(tabs, 'Favorites', lambda: self.filter_sessions(True))
        self.favorites_button.pack(side='left')

        listing = tk.Frame(sidebar, bg=PANEL)
        listing.pack(fill='both', expand=True, padx=(10, 8))
        self.tree = ttk.Treeview(listing, columns=('duration',), show='tree',
                                 selectmode='browse', style='Drives.Treeview',
                                 padding=(4, 0, 4, 0))
        self.tree.column('#0', width=177, minwidth=120, stretch=True)
        self.tree.column('duration', width=50, minwidth=44, stretch=False, anchor='e')
        scrollbar = ttk.Scrollbar(listing, command=self.tree.yview,
                                  style='Vroom.Vertical.TScrollbar')
        scrollbar.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side='left', fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', self._on_select)
        self.library_empty = self._label(listing, size=9, color=MUTED)

        footer = tk.Frame(sidebar, bg=PANEL)
        footer.pack(fill='x', padx=12, pady=12)
        self._button(footer, 'Garage', lambda: garage_window(self.root, self.garage)).pack(side='left', padx=(0, 6))
        self._button(footer, 'Lifetime stats', lambda: show_stats(self.root, self.recorder)).pack(side='left')

    def _build_replay(self, parent):
        content = tk.Frame(parent, bg=PANEL)
        content.pack(side='left', fill='both', expand=True)
        heading = tk.Frame(content, bg=PANEL)
        heading.pack(fill='x', padx=18, pady=(12, 9))
        title = tk.Frame(heading, bg=PANEL)
        title.pack(side='left', fill='x', expand=True)
        self.route_title = tk.StringVar(value='Route replay')
        self.route_subtitle = tk.StringVar()
        self._label(title, size=17, bold=True, anchor='w',
                    textvariable=self.route_title).pack(fill='x')
        self._label(title, size=9, color=MUTED, anchor='w', width=1,
                    textvariable=self.route_subtitle).pack(fill='x')

        more, self.drive_menu = self._menu(heading, 'Drive options')
        more.pack(side='right')
        self.drive_options = more
        self.drive_menu.add_command(label='Drive details',
            command=lambda: show_details(self.root, self.recorder, self.selected_id, self.play_seconds))
        self.drive_menu.add_command(label='Edit note', command=self.edit_note)
        self.drive_menu.add_command(label='Jump to fastest moment', command=self.jump_fastest)
        self.drive_menu.add_command(label='Speed history', command=lambda: speed_chart(self.root, self.points))
        self.drive_menu.add_command(label='Lap history', command=lambda: race_window(self.root, self.recorder, self.selected_id))
        self.drive_menu.add_command(label='Compare drives', command=lambda: compare_window(self.root, self.recorder))
        self.watch_button = self._button(heading, 'Watch video', self.watch_video)
        self.watch_button.pack(side='right', padx=(0, 7))
        self.favorite_button = self._button(heading, 'Favorite', self.toggle_favorite)
        self.favorite_button.pack(side='right', padx=(8, 7))

        self.canvas = tk.Canvas(content, height=150, bg=MAP, highlightthickness=1,
                                highlightbackground=LINE)
        self.canvas.bind('<Configure>', lambda event: self.draw_route())

        control = tk.Frame(content, bg=PANEL)
        control.pack(side='bottom', fill='x', padx=16, pady=(2, 12))
        self.play_button = self._button(control, 'Play route', self.toggle_play, primary=True)
        self.play_button.pack(side='left', padx=(0, 10))
        self.speed_label = tk.StringVar(value='1\u00d7')
        self.speed_picker = ttk.Combobox(control, width=4, state='readonly',
                                         values=('0.5\u00d7', '1\u00d7', '2\u00d7', '4\u00d7'),
                                         textvariable=self.speed_label, style='Vroom.TCombobox',
                                         font=self._font(14))
        self.speed_picker.bind('<<ComboboxSelected>>', self._change_speed)
        self.speed_picker.pack(side='right')
        self.clock_var = tk.StringVar(value='0:00 / 0:00')
        self._label(control, size=9, color=MUTED, width=13, anchor='e',
                    textvariable=self.clock_var).pack(side='right', padx=(0, 8))
        self.slider_var = tk.DoubleVar(value=0)
        self.slider = ttk.Scale(control, from_=0, to=1, variable=self.slider_var,
                                orient='horizontal', style='Vroom.Horizontal.TScale')
        self.slider.pack(side='left', fill='x', expand=True)
        self.slider.bind('<ButtonPress-1>', self._scrub_start)
        self.slider.bind('<B1-Motion>', self._scrub_motion)
        self.slider.bind('<ButtonRelease-1>', self._scrub_end)
        self.slider.bind('<KeyRelease>', self._scrub)
        self.sample_var = tk.StringVar()

        footer = tk.Frame(content, bg=PANEL)
        footer.pack(side='bottom', before=control, fill='x', padx=16, pady=(0, 12))
        metrics = tk.Frame(footer, bg=PANEL)
        metrics.grid(row=0, column=0, sticky='nsew', padx=(0, 8))
        footer.grid_columnconfigure(0, weight=3)
        footer.grid_columnconfigure(1, weight=2)
        self.metrics = {}
        for i, label in enumerate(('Duration', 'Top speed', 'Est. distance', 'Samples')):
            metrics.grid_columnconfigure(i, weight=1, uniform='metrics')
            value = tk.StringVar(value='\u2014')
            tile = StatBubble(metrics, label, value, self._font(13), self._font(21, True))
            tile.grid(row=0, column=i, sticky='ew', padx=(0, 6) if i < 3 else 0)
            self.tiles.append(tile)
            self.metrics[label] = value
        music = self.music_panel = tk.Frame(footer, bg=SURFACE, height=74)
        music.grid(row=0, column=1, sticky='nsew')
        music.pack_propagate(False)
        self.soundtrack_label = self._label(music, 'Soundtrack', 9, LAVENDER, bold=True,
                                            anchor='w', width=1)
        self.soundtrack_label.pack(fill='x', padx=10, pady=(5, 0))
        self.music_var = tk.StringVar()
        self.music_list = tk.Listbox(music, bg=SURFACE, fg=TEXT, selectbackground=LINE,
                                     selectforeground=TEXT, relief='flat', borderwidth=0,
                                     highlightthickness=0, height=2, font=self._font(14))
        self.music_list.pack(fill='both', expand=True, padx=10, pady=(0, 3))

        self.canvas.pack(fill='both', expand=True, padx=16, pady=(0, 9))
        self._build_empty_route()
        self._set_replay_controls()

    def _build_empty_route(self):
        self.empty_route = tk.Frame(self.canvas, bg=PANEL, padx=28, pady=24,
                                    highlightthickness=1, highlightbackground=LINE)
        self.empty_route_title = self._label(self.empty_route, size=19, bold=True)
        self.empty_route_title.pack()
        self.empty_route_detail = self._label(self.empty_route, size=10, color=MUTED,
                                              wraplength=360, justify='center')
        self.empty_route_detail.pack(pady=(8, 16))
        self._button(self.empty_route, 'Forza setup', self.show_forza_setup).pack()

    def show_forza_setup(self):
        messagebox.showinfo(
            'Forza setup',
            'In Forza Horizon 6, open Settings > HUD and Gameplay.\n\n'
            'Turn Data Out on and set these values:\n'
            'IP address: 127.0.0.1\n'
            f'Port: {self.udp_port}\n\n'
            'Drive in-game on this PC. vroom starts recording when telemetry arrives.',
            parent=self.root,
        )

    def _change_speed(self, event=None):
        self.playback_speed.set(float(self.speed_label.get().rstrip('\u00d7')))


    def toggle_startup(self):
        try:
            startup.set_enabled(ROOT, self.startup_var.get())
        except OSError as exc:
            self.startup_var.set(not self.startup_var.get())
            messagebox.showerror('vroom', str(exc), parent=self.root)

    def connect_spotify(self):
        client_id = simpledialog.askstring('Connect Spotify',
            'Spotify developer app client ID. Register this redirect URI first:\n' + REDIRECT, parent=self.root)
        if not client_id:
            return
        try:
            player = Spotify(client_id)
        except ValueError as exc:
            messagebox.showerror('Spotify', str(exc), parent=self.root)
            return
        def worker():
            try:
                player.connect()
                self.spotify_messages.put(('connected', player))
            except Exception as exc:
                self.spotify_messages.put(('error', str(exc)))
        threading.Thread(target=worker, name='vroom-spotify-login', daemon=True).start()

    def configure_forwarding(self):
        port = simpledialog.askinteger('Forward telemetry', 'Local destination port (0 disables forwarding)',
                                       minvalue=0, maxvalue=65535, initialvalue=self.forward_port or 0, parent=self.root)
        if port is None:
            return
        if port == self.udp_port:
            messagebox.showerror('vroom', 'Choose a different port from the telemetry input.', parent=self.root)
            return
        self.forward_port = port or None

    def show_phone_view(self):
        if self.phone_view:
            messagebox.showinfo('Phone view', 'Phone view is already running. Stop it before starting again.', parent=self.root)
            return
        try:
            server = PhoneView(self.recorder)
            url = server.start()
        except OSError as exc:
            messagebox.showerror('Phone view', str(exc), parent=self.root)
            return
        self.phone_view = server
        window = tk.Toplevel(self.root)
        window.title('Phone view')
        ttk.Label(window, text='Open this address on your phone on the same Wi-Fi.').pack(padx=16, pady=(16, 8))
        address = ttk.Entry(window, width=75)
        address.insert(0, url)
        address.configure(state='readonly')
        address.pack(padx=16, pady=8)
        def close():
            if self.phone_view is server:
                self.phone_view = None
                server.close()
            window.destroy()
        ttk.Button(window, text='Stop phone view', command=close).pack(pady=12)
        window.protocol('WM_DELETE_WINDOW', close)

    def load_map(self):
        filename = filedialog.askopenfilename(parent=self.root, filetypes=[('PNG image', '*.png')])
        if not filename:
            return
        bounds = simpledialog.askstring('Map calibration',
            'Enter world coordinates: left X, right X, top Z, bottom Z', parent=self.root)
        if bounds is None:
            return
        try:
            values = tuple(float(value.strip()) for value in bounds.split(','))
            if len(values) != 4 or not all(math.isfinite(x) for x in values) or values[0] == values[1] or values[2] == values[3]:
                raise ValueError('Four distinct finite bounds are required')
            picture = tk.PhotoImage(file=filename)
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror('Map', str(exc), parent=self.root)
            return
        self.map_image, self.map_bounds, self.map_cache = picture, values, None
        self.route_cache = None
        self.draw_route()

    def clear_map(self):
        self.map_image, self.map_bounds, self.map_cache, self.route_cache = None, None, None, None
        self.draw_route()

    def toggle_video(self):
        if self.video_stopping:
            return
        if self.video_session:
            self.stop_video()
            return
        if not self.video_library.available().get('ffmpeg'):
            messagebox.showerror('Video recording', 'FFmpeg is required for video recording and was not found.', parent=self.root)
            return
        status = self.recorder.status()
        session_id = status.get('session_id')
        if not session_id:
            try:
                session_id = self.recorder.start()
            except ValueError as exc:
                messagebox.showerror('Video recording', str(exc), parent=self.root)
                return
        try:
            self.video_library.start(session_id)
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror('Video recording', str(exc), parent=self.root)
            return
        self.video_session = session_id
        self.video_button.configure(text='Stop video', bg='#663f50', hover='#805368')
        self._update_watch_button()

    def stop_video(self):
        if not self.video_session or self.video_stopping:
            return
        self.video_stopping = True
        self.video_button.configure(text='Saving video…', state='disabled')
        def worker():
            try:
                self.video_library.stop()
                self.spotify_messages.put(('video_saved', self.video_session))
            except (OSError, RuntimeError) as exc:
                self.spotify_messages.put(('video_error', str(exc)))
        threading.Thread(target=worker, name='vroom-video-save', daemon=True).start()

    def watch_video(self):
        if not self.selected_id:
            messagebox.showinfo('Video', 'Select a saved drive first.', parent=self.root)
            return
        if self.selected_id == self.video_session:
            messagebox.showinfo('Video', 'Stop recording and wait for the video to save first.', parent=self.root)
            return
        try:
            self.video_library.playback(self.selected_id)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Video', str(exc), parent=self.root)

    def spotify_control(self, action):
        if not self.spotify:
            messagebox.showinfo('Spotify', 'Connect Spotify first.', parent=self.root)
            return
        def worker():
            try:
                self.spotify.control(action)
            except Exception:
                self.spotify_messages.put(('error', 'Spotify could not control playback.'))
        threading.Thread(target=worker, name='vroom-spotify-control', daemon=True).start()

    def poll_spotify(self):
        while not self.spotify_messages.empty():
            kind, value = self.spotify_messages.get_nowait()
            if kind == 'connected':
                self.spotify = value
                self.music_monitor.fetch = value.now_playing
            elif kind in ('video_saved', 'video_error'):
                self.video_stopping = False
                self.video_session = None
                self.video_button.configure(text='Record video', bg=SURFACE, hover='#363f57', state='normal')
                self._update_watch_button()
                if kind == 'video_error':
                    messagebox.showerror('Video recording', value, parent=self.root)
            else:
                messagebox.showerror('Spotify', value, parent=self.root)

    def show_sample(self, point):
        self.sample_var.set(f"{point['speed_mph']:.0f} mph   \u00b7   Gear {point['gear']}" if point else '')

    def refresh_status(self):
        if self.closed:
            return
        self.poll_spotify()
        status = self.recorder.status()
        recording, receiving = status['recording'], status['receiving']
        if self.video_session and (status.get('session_id') != self.video_session or not self.video_library.is_recording):
            self.stop_video()
        if status.get('receiver_error'):
            label, color = 'Telemetry unavailable', RED
            error = status['receiver_error']
        else:
            if recording:
                label, color = ('Recording drive' if receiving else 'Recording \u00b7 waiting for Forza'), RED
            elif receiving:
                label, color = ('Auto-record paused' if status.get('auto_paused') else 'Forza connected'), ACCENT
            else:
                label, color = 'Waiting for Forza', MUTED
            error = 'Telemetry forwarding is unavailable.' if status.get('forward_error') and self.forward_port else ''
        self.status_label.configure(text=label)
        self.status_dot.itemconfigure('dot', fill=color)
        if self.error_var.get() != error:
            self.error_var.set(error)
            if error:
                self.error_label.pack(fill='x', before=self.body, pady=(7, 0))
            else:
                self.error_label.pack_forget()
        self._set_record_button(recording)
        if self.last_recording and not recording:
            self.refresh_sessions()
        self.last_recording = recording
        if not self.selected_id:
            self.show_sample(status.get('latest'))
            self.draw_route()

        media = self.music_monitor.snapshot()
        self.recorder.record_music(media)
        if media['state'] in ('playing', 'paused') and media.get('title'):
            artist = ' \u00b7 ' + media['artist'] if media.get('artist') else ''
            music = media['title'] + artist
        elif media['state'] == 'unavailable':
            music = 'Music unavailable'
        elif media['state'] == 'checking':
            music = 'Looking for music\u2026'
        else:
            music = 'No music playing'
        if music != self.music_var.get():
            self.music_var.set(music)
            if not self.selected_id:
                self._show_soundtrack()
        self.root.after(500, self.refresh_status)

    def toggle_record(self):
        try:
            if self.recorder.status()['recording']:
                sid = self.recorder.stop()
                self.refresh_sessions(select=sid)
            else:
                self.recorder.start()
            recording = self.recorder.status()['recording']
            self._set_record_button(recording)
            self.last_recording = recording
        except (ValueError, OSError) as exc:
            messagebox.showerror('vroom', str(exc), parent=self.root)

    def _set_record_button(self, recording):
        self.record_button.configure(text='Stop drive' if recording else 'Start drive',
                                     bg=RED if recording else ACCENT,
                                     hover='#ffc4c7' if recording else '#edfdbb')

    def filter_sessions(self, favorites_only):
        if favorites_only != self.favorites_only:
            self.favorites_only = favorites_only
            self.all_button.configure(bg=SURFACE if favorites_only else '#303b56')
            self.favorites_button.configure(bg='#303b56' if favorites_only else SURFACE)
            self.refresh_sessions(reload=False)

    def refresh_sessions(self, select=None, reload=True):
        if reload:
            self.sessions = [session for session in self.recorder.sessions() if session['ended_at']]
        current = select or self.selected_id
        entries = self.tree.get_children()
        if entries:
            self.tree.delete(*entries)
        for session in self.sessions:
            favorite = self.memories.get(session['id'])['favorite']
            if self.favorites_only and not favorite:
                continue
            self.tree.insert('', 'end', iid=session['id'],
                             text=('\u2605  ' if favorite else '') + nice_date(session['started_at']),
                             values=(format_time(session['duration_seconds']),))
        entries = self.tree.get_children()
        self.library_count.configure(text=str(len(entries)) if entries else '')
        if entries:
            self.library_empty.place_forget()
            target = current if current in entries else entries[0]
            self.tree.selection_set(target)
            self.tree.focus(target)
            self.tree.see(target)
            if target != self.selected_id:
                self.open_session(target)
        else:
            self.library_empty.configure(text='No favorites yet' if self.favorites_only else 'No drives recorded yet')
            self.library_empty.place(relx=0.5, y=36, anchor='n')
            if self.selected_id is not None:
                self.open_session(None)

    def _on_select(self, event=None):
        selected = self.tree.selection()
        if selected and selected[0] != self.selected_id:
            self.open_session(selected[0])

    def _show_soundtrack(self, events=()):
        self.soundtrack_label.configure(text='Soundtrack' if self.selected_id else 'Now playing')
        self.music_list.delete(0, tk.END)
        for event in events:
            artist = ' \u00b7 ' + event['artist'] if event.get('artist') else ''
            self.music_list.insert(tk.END, f"{format_time(event['elapsed_seconds'])}  {event['title']}{artist}")
        if not events:
            self.music_list.insert(tk.END, 'No tracks logged' if self.selected_id else self.music_var.get())

    def _set_replay_controls(self):
        state = 'normal' if self.selected_id else 'disabled'
        can_play = len(self.points) > 1 and self.point_times[-1] > 0
        self.drive_options.configure(state=state)
        self.favorite_button.configure(state=state)
        self._update_watch_button()
        self.play_button.configure(text='Play route', state='normal' if can_play else 'disabled')
        self.slider.configure(state='normal' if can_play else 'disabled')
        self.speed_picker.configure(state='readonly' if can_play else 'disabled')

    def _update_watch_button(self):
        exists = (self.selected_id and self.selected_id != self.video_session and
                  self.video_library.has_video(self.selected_id))
        self.watch_button.configure(state='normal' if exists else 'disabled')

    def open_session(self, session_id):
        detail = self.recorder.detail(session_id) if session_id else None
        if session_id and not detail:
            return
        self.selected_id = session_id
        self.points = detail['points'] if detail else []
        self.route_cache = None
        self.point_times = [p['elapsed_seconds'] for p in self.points]
        self.position, self.play_seconds, self.playing, self.last_frame = 0, 0.0, False, None
        self.dragging = False
        end = self.point_times[-1] if self.point_times else 0
        self.slider.configure(to=max(end, 0.01))
        self.slider_var.set(0)
        favorite = session_id and self.memories.get(session_id)['favorite']
        self.favorite_button.configure(text='\u2605 Favorited' if favorite else 'Favorite')
        self._set_replay_controls()
        self._show_soundtrack(detail.get('music', []) if detail else ())
        if detail:
            session = detail['session']
            car = self.garage.names().get(str(session['car_ordinal']))
            date = nice_date(session['started_at'])
            self.route_subtitle.set(f'{date}  \u00b7  {car[:40]}' if car else date)
            self.metrics['Duration'].set(format_time(session['duration_seconds']))
            self.metrics['Top speed'].set(f"{session['max_speed_mph']:.0f} mph")
            self.metrics['Est. distance'].set(f"{session['distance_miles']:.1f} mi")
            self.metrics['Samples'].set(f"{session['point_count']:,}")
        else:
            self.route_subtitle.set('')
            for metric in self.metrics.values():
                metric.set('\u2014')
        self._clock()
        self.show_sample(self.points[0] if self.points else None)
        self.draw_route()

    def edit_note(self):
        session_id = self.selected_id
        if not session_id:
            return
        window = tk.Toplevel(self.root, bg=PANEL, padx=16, pady=14)
        window.title('Drive note')
        window.transient(self.root)
        editor = tk.Text(window, width=44, height=7, wrap='word', bg=SURFACE, fg=TEXT,
                         insertbackground=TEXT, relief='flat', padx=10, pady=8,
                         font=self._font(15))
        editor.insert('1.0', self.memories.get(session_id)['note'])
        editor.pack(fill='both', expand=True)

        def save():
            self.memories.save(session_id, note=editor.get('1.0', 'end-1c'))
            window.destroy()

        self._button(window, 'Save note', save, primary=True).pack(side='right', pady=(8, 0))
        self._button(window, 'Cancel', window.destroy).pack(side='right', padx=6, pady=(8, 0))
        window.bind('<Escape>', lambda event: window.destroy())
        window.wait_visibility()
        window.grab_set()
        editor.focus_set()

    def toggle_favorite(self):
        if self.selected_id:
            favorite = not self.memories.get(self.selected_id)['favorite']
            self.memories.save(self.selected_id, favorite=favorite)
            self.favorite_button.configure(text='\u2605 Favorited' if favorite else 'Favorite')
            self.refresh_sessions(reload=False)


    def _clock(self):
        end = self.point_times[-1] if self.point_times else 0
        self.clock_var.set(f'{format_time(self.play_seconds)} / {format_time(end)}')

    def _scrub_start(self, event):
        if not self.point_times or self.point_times[-1] <= 0:
            return
        self.playing = False
        self.play_button.configure(text='Play route')
        self.dragging = True
        self.slider.focus_set()
        self._scrub_motion(event)
        return 'break'

    def _scrub_motion(self, event):
        if self.dragging:
            start, end = self.slider.coords(0), self.slider.coords(self.point_times[-1])
            fraction = max(0, min(1, (event.x - start[0]) / max(1, end[0] - start[0])))
            self.slider_var.set(fraction * self.point_times[-1])
            self._scrub()
            return 'break'

    def _scrub(self, event=None):
        if not self.points:
            return
        self.play_seconds = self.slider_var.get()
        self.position = max(0, min(len(self.points) - 1, bisect.bisect_right(self.point_times, self.play_seconds) - 1))
        self._clock()
        self.show_sample(self.points[self.position])
        self.draw_route()

    def _scrub_end(self, event):
        if self.dragging:
            self._scrub_motion(event)
            self.dragging = False
            return 'break'

    def jump_fastest(self):
        if not self.points:
            return
        point = max(self.points, key=lambda item: item['speed_mph'])
        self.playing = False
        self.play_button.configure(text='Play route')
        self.slider_var.set(point['elapsed_seconds'])
        self._scrub()

    def toggle_play(self):
        if len(self.points) < 2:
            return
        if self.play_seconds >= self.point_times[-1]:
            self.play_seconds, self.position = 0, 0
        self.playing = not self.playing
        self.last_frame = None
        self.play_button.configure(text='Pause' if self.playing else 'Play route')

    def animate(self):
        if self.closed:
            return
        if self.playing and self.points:
            now = time.monotonic()
            if self.last_frame is not None:
                self.play_seconds += (now - self.last_frame) * self.playback_speed.get()
            self.last_frame = now
            end = self.point_times[-1]
            if self.play_seconds >= end:
                self.play_seconds, self.playing = end, False
                self.play_button.configure(text='Play route')
            self.position = max(0, min(len(self.points) - 1, bisect.bisect_right(self.point_times, self.play_seconds) - 1))
            if not self.dragging:
                self.slider_var.set(self.play_seconds)
            self._clock()
            self.show_sample(self.points[self.position])
            self.draw_route()
        self.root.after(50, self.animate)

    def draw_route(self):
        canvas = self.canvas
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 3 or h < 3:
            return
        if self.route_cache is None or self.route_cache[0] != (w, h):
            self._draw_route_base(w, h)
        path = self.route_cache[1]
        canvas.delete('progress')
        if not path:
            self._draw_speed()
            return
        index = min(self.position, len(path) - 1)
        stride = max(1, math.ceil(len(path) / 1100))
        visited = path[:index + 1:stride]
        if index % stride:
            visited.append(path[index])
        self._route_line(visited, ACCENT, 3 * self.ui_scale, 'progress')
        x, y = path[index]
        radius = 9 * self.ui_scale
        canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline=ACCENT,
                           tags='progress')
        dot = 4 * self.ui_scale
        canvas.create_oval(x - dot, y - dot, x + dot, y + dot, fill=ACCENT, outline=MAP,
                           tags='progress')
        self._draw_speed()

    def _draw_speed(self):
        canvas = self.canvas
        sample = self.sample_var.get()
        if sample:
            font = self._font(14, True)
            inset = round(14 * self.ui_scale)
            height = font.metrics('linespace') + inset
            canvas.create_rectangle(inset, inset, font.measure(sample) + inset * 3,
                                    inset + height, fill=MAP, outline=LINE, tags='progress')
            canvas.create_text(inset * 2, inset + height / 2, text=sample, fill=TEXT,
                               anchor='w', font=font, tags='progress')

    def _route_line(self, points, color, width, tag):
        if len(points) > 1:
            self.canvas.create_line(*[coordinate for point in points for coordinate in point],
                                    fill=color, width=width, capstyle='round',
                                    joinstyle='round', tags=tag)

    def _draw_route_base(self, w, h):
        canvas = self.canvas
        canvas.delete('all')
        if self.map_image and self.map_bounds and self.points:
            if self.map_cache is None or self.map_cache[0] != (w, h):
                factor = max(1, math.ceil(self.map_image.width() / w),
                             math.ceil(self.map_image.height() / h))
                self.map_cache = ((w, h), self.map_image.subsample(factor, factor))
            image = self.map_cache[1]
            left, top = (w - image.width()) / 2, (h - image.height()) / 2
            canvas.create_image(left, top, image=image, anchor='nw')
            x1, x2, z1, z2 = self.map_bounds
            path = [(left + (p['x'] - x1) / (x2 - x1) * image.width(),
                     top + (p['z'] - z1) / (z2 - z1) * image.height()) for p in self.points]
            if not all(math.isfinite(x) and math.isfinite(y) for x, y in path):
                path = []
        else:
            path = project_route(self.points, w, h, padding=round(46 * self.ui_scale))
            if path:
                step = round(36 * self.ui_scale)
                for x in range(w // 2 % step, w, step):
                    canvas.create_line(x, 0, x, h, fill='#1b2335')
                for y in range(h // 2 % step, h, step):
                    canvas.create_line(0, y, w, y, fill='#1b2335')
        self.route_cache = ((w, h), path)
        if path:
            self.empty_route.place_forget()
            stride = max(1, math.ceil(len(path) / 1100))
            outline = path[::stride]
            if (len(path) - 1) % stride:
                outline.append(path[-1])
            self._route_line(outline, '#323f60', 8 * self.ui_scale, 'route')
            self._route_line(outline, LAVENDER, 2 * self.ui_scale, 'route')
            x, y = path[-1]
            canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill=MAP, outline=LAVENDER, width=2)
            return
        self.empty_route_title.configure(text='No route recorded' if self.selected_id else 'Record your first route')
        self.empty_route_detail.configure(
            text='Turn on Data Out in Forza, then drive. vroom saves your route automatically.')
        self.empty_route.place(relx=0.5, rely=0.46, anchor='center')


    def show_window(self):
        if not self.closed:
            self.root.deiconify()
            self.root.lift()

    def hide_window(self):
        if self.tray_available:
            self.root.withdraw()
        else:
            self.root.iconify()

    def poll_tray(self):
        if self.closed:
            return
        self.tray.poll()
        if not self.closed:
            self.root.after(250, self.poll_tray)

    def quit_app(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.video_session and not self.video_stopping:
                self.video_library.close()
        except (OSError, RuntimeError) as exc:
            messagebox.showerror('Video recording', str(exc), parent=self.root)
        if self.phone_view:
            self.phone_view.close()
            self.phone_view = None
        self.stop_event.set()
        if self.listener is not None:
            self.listener.join(timeout=2)
        self.music_monitor.close()
        self.tray.stop()
        self.recorder.close()
        self.root.destroy()

    close = quit_app


def main():
    parser = argparse.ArgumentParser(description='vroom desktop')
    parser.add_argument('--udp-port', type=int, default=5301)
    parser.add_argument('--database', type=Path, default=ROOT / 'drivebook.sqlite3')
    parser.add_argument('--background', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.udp_port <= 65535:
        parser.error('Port must be between 1 and 65535')
    enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    instance = InstanceLock(args.database.with_suffix('.lock'))
    if not instance.acquire():
        messagebox.showinfo('vroom', 'vroom is already running. Open it from the taskbar or system tray.', parent=root)
        root.destroy()
        return
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    telemetry_error = None
    try:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(('127.0.0.1', args.udp_port))
    except OSError:
        sock.close()
        sock = None
        telemetry_error = f'Port {args.udp_port} could not be opened. Close the other telemetry app and reopen vroom.'
    try:
        recorder = Recorder(args.database, auto_record=True)
        application = Vroom(root, recorder, args.udp_port, sock, telemetry_error)
        root.deiconify()
        if args.background:
            root.after(100, application.hide_window)
        root.mainloop()
    except Exception:
        if sock is not None:
            sock.close()
        root.destroy()
        raise
    finally:
        instance.close()


if __name__ == '__main__':
    main()
