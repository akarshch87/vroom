"""Native desktop interface for recording and replaying FH6 drives."""
import argparse
import ctypes
import sqlite3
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
from analysis_tools import replay_summary
from memories import Memories
from replay_map import ReplayMap, calibrate_map, png_photo, project_route, render_overlay, validate_bounds
from forza_tiles import ForzaTiles
from replay_video import ReplayVideo
from inspector import Inspector
from music import MusicMonitor
from tray import Tray
from instance import InstanceLock
import startup
from garage import Garage
from explore import demo_window
from spotify_link import Spotify, REDIRECT
from phone_view import PhoneView
from recording_storage import RecordingStorage
from video_library import VideoLibrary
from pill_button import PillButton
from stat_bubble import StatBubble
from menu_tiles import ACTIVE, CREAM, INK, MUTED, PALE, VIOLET, Card, Entry, TileGrid, squircle
from telemetry_panel import GAUGES, PACKET_FIELDS, PAGES, TelemetryPanel, gauge_readings

BG = '#12373a'
PANEL = CREAM
SURFACE = PALE
LINE = '#b9c6b9'
TEXT = INK
ACCENT = '#ff78a9'
RED = '#a22843'
MAP = '#153235'
LAVENDER = VIOLET
SELECTED = ACTIVE
TRACE = '#90f3e1'
LIGHT = '#fffcf1'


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
        self.replay_map = ReplayMap(recorder)
        self.spotify = None
        self.spotify_messages = queue.Queue()
        self.forward_port = None
        self.phone_view = None
        self.video_library = VideoLibrary(ROOT / 'videos', storage=RecordingStorage(ROOT))
        self.video_session = None
        self.video_origin = None
        self.video_task = None
        self.video_stopping = False
        self.video_path = None
        self.video_offset = 0.0
        self.video_offset_estimated = False
        self.video_visible = False
        self.video_duration = 0.0
        self.current_session = None
        self.track_times = []
        self.current_track = None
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
        self.replay_samples = []
        self.gauges = {}
        self.plot_channel = 'speed_mph'
        self.hud_enabled = True
        self.trace_size = None
        self.route_cache = None
        self.map_image = None
        self.map_bounds = None
        self.map_view_image = None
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
        self.cards = []
        self.layout_job = None
        self._styles()
        self._build()
        self._restore_map()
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
        style.map('Drives.Treeview', background=[('selected', SELECTED)],
                  foreground=[('selected', TEXT)])
        style.configure('Drives.Treeview.Heading', background=SURFACE, foreground=TEXT,
                        relief='flat', font=self._font(13, True))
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
        style.configure('Vroom.TNotebook', background=PANEL, borderwidth=0, tabmargins=0)
        style.configure('Vroom.TNotebook.Tab', font=self._font(13, True), padding=(10, 5),
                        background=SURFACE, foreground=TEXT)
        style.map('Vroom.TNotebook.Tab', background=[('selected', VIOLET)],
                  foreground=[('selected', LIGHT)])

    def _label(self, parent, text='', size=10, color=TEXT, bold=False, display=False, **kwargs):
        return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                        font=self._font(round(size * 1.5), bold, display), **kwargs)

    def _font(self, pixels, bold=False, display=False):
        key = pixels, bold, display
        if key not in self.fonts:
            self.fonts[key] = tkfont.Font(root=self.root, family='Bahnschrift' if display else 'Segoe UI',
                                         size=-round(pixels * self.ui_scale),
                                         weight='bold' if bold else 'normal')
        return self.fonts[key]

    def _button(self, parent, text, command, primary=False):
        bg, fg = (ACCENT, INK) if primary else (SURFACE, TEXT)
        button = PillButton(parent, text=text, command=command, fill=bg, foreground=fg,
                            hover='#ffa9c4' if primary else '#d4eadf', font=self._font(14, True))
        button.resize(self.ui_scale)
        if button.winfo_toplevel() == self.root:
            self.buttons.append(button)
            button.bind('<Destroy>', lambda event: self.buttons.remove(button), add='+')
        return button

    def _card(self, parent, fill=PANEL, padding=10, **kwargs):
        card = Card(parent, fill=fill, padding=padding, **kwargs)
        card.resize(self.ui_scale)
        self.cards.append(card)
        card.bind('<Destroy>', lambda event: self.cards.remove(card), add='+')
        return card

    def _menu(self, parent, text):
        menu = tk.Menu(parent, tearoff=False, font=self._font(14))

        def popup():
            x = button.winfo_rootx() + button.winfo_width() - menu.winfo_reqwidth()
            y = button.winfo_rooty() + button.winfo_height() + 3
            try:
                menu.tk_popup(x, y)
            finally:
                menu.grab_release()

        button = self._button(parent, text, popup)
        return button, menu

    def _build(self):
        container = self.container = tk.Frame(self.root, bg=BG, padx=24, pady=18)
        container.place(relx=0.5, anchor='n', relheight=1, width=1190)
        self._build_header(container)
        self.error_var = tk.StringVar()
        self.error_label = self._label(container, color='#ffbbc8', size=9,
                                       textvariable=self.error_var, anchor='w', justify='left',
                                       wraplength=820)
        body = tk.Frame(container, bg=BG)
        body.pack(fill='both', expand=True, pady=(16, 0))
        self.body = body
        self._build_library(body)
        self._build_replay(body)
        self.inspector = Inspector(self, self.content)
        self.root.bind('<Escape>', lambda event: self.inspector.close(), add='+')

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
        for (pixels, _, _), font in self.fonts.items():
            font.configure(size=-round(pixels * scale))
        for button in self.buttons:
            button.resize(scale)
        for tile in self.tiles:
            tile.configure(height=round(59 * scale))
        for card in self.cards:
            card.resize(scale)
        self.container.configure(padx=round(24 * scale), pady=round(18 * scale))
        self.sidebar.configure(width=round(276 * scale))
        self.drive_shelf.resize(scale)
        self.telemetry_display.resize(scale)
        self.map_bar.configure(height=round(48 * scale))
        self.speed_trace.configure(height=round(36 * scale))
        self.style.configure('Drives.Treeview', rowheight=round(44 * scale))
        self.style.configure('Vroom.Horizontal.TScale', sliderlength=round(18 * scale))
        self.style.configure('Vroom.TCombobox', padding=round(4 * scale))
        self.style.configure('Vroom.Vertical.TScrollbar', width=round(10 * scale))
        self.error_label.configure(wraplength=round(820 * scale))
        self.empty_route_detail.configure(wraplength=round(360 * scale))
        self._draw_mark()
        self.inspector.resize()
        self.route_cache = None
        self.draw_route()

    def _build_header(self, parent):
        card = self._card(parent, padding=9)
        card.pack(fill='x')
        header = card.body
        self.mark = tk.Canvas(header, bg=PANEL, highlightthickness=0)
        self.mark.pack(side='left', padx=(0, 10))
        self._draw_mark()
        self._label(header, 'vroom', 23, bold=True, display=True).pack(side='left', padx=(0, 14))
        self.nav = {}
        for label, command in (
            ('Replays', lambda: self.inspector.close()),
            ('Races', lambda: self.inspector.races()),
            ('Garage', lambda: self.inspector.garage()),
            ('Stats', lambda: self.inspector.lifetime()),
            ('Live', lambda: self.inspector.live()),
        ):
            button = self._button(header, label, command)
            button.pack(side='left', padx=(0, 5))
            self.nav[label] = button
        self.set_navigation('Replays')
        status = tk.Frame(header, bg=SURFACE, padx=10, pady=5)
        self.status_dot = tk.Canvas(status, width=8, height=8, bg=SURFACE,
                                    highlightthickness=0)
        self.status_dot.create_oval(1, 1, 7, 7, fill=MUTED, outline='', tags='dot')
        self.status_dot.pack(side='left', padx=(0, 6))
        self.status_label = self._label(status, 'Waiting for Forza', 9, MUTED)
        self.status_label.pack(side='left')
        options, menu = self._menu(header, 'Settings')
        options.pack(side='right')
        status.pack(side='right', padx=9)
        try:
            initial_startup = startup.enabled(ROOT)
        except OSError:
            initial_startup = False
        self.startup_var = tk.BooleanVar(value=initial_startup)
        menu.add_checkbutton(label='Start with Windows', variable=self.startup_var,
                             command=self.toggle_startup)
        menu.add_command(label='Forza setup', command=self.show_forza_setup)
        menu.add_command(label='Live dashboard', command=lambda: self.inspector.live())
        menu.add_command(label='Phone view', command=self.show_phone_view)
        menu.add_command(label='Forward telemetry', command=self.configure_forwarding)
        map_menu = tk.Menu(menu, tearoff=False, font=self._font(14))
        map_menu.add_command(label='Retry online map', command=self.retry_online_map)
        map_menu.add_command(label='Import Forza map…', command=self.load_map)
        map_menu.add_command(label='Remove map', command=self.clear_map)
        menu.add_cascade(label='Route map', menu=map_menu)
        music_menu = tk.Menu(menu, tearoff=False, font=self._font(14))
        music_menu.add_command(label='Connect Spotify', command=self.connect_spotify)
        for label, action in (('Play', 'play'), ('Pause', 'pause'), ('Next track', 'next'), ('Previous track', 'previous')):
            music_menu.add_command(label=label, command=lambda a=action: self.spotify_control(a))
        menu.add_cascade(label='Spotify', menu=music_menu)
        menu.add_command(label='Demo', command=lambda: demo_window(self.root))
        menu.add_separator()
        menu.add_command(label='Quit vroom', command=self.quit_app)

    def set_navigation(self, active):
        for label, button in self.nav.items():
            selected = label == active
            button.configure(bg=VIOLET if selected else SURFACE,
                             hover='#7848c8' if selected else '#d4eadf',
                             foreground=LIGHT if selected else INK)

    def _draw_mark(self):
        scale = self.ui_scale
        size = round(42 * scale)
        self.mark.configure(width=size, height=size)
        self.mark.delete('all')
        squircle(self.mark, 1, 1, size - 1, size - 1, 12 * scale, fill=ACCENT, outline='')
        self.mark.create_line(13 * scale, 14 * scale, 21 * scale, 28 * scale,
                              30 * scale, 13 * scale, width=3 * scale, fill=INK,
                              joinstyle='round', capstyle='round')

    def _build_library(self, parent):
        sidebar = self.sidebar = tk.Frame(parent, bg=BG, width=276)
        sidebar.pack(side='left', fill='y', padx=(0, 12))
        sidebar.pack_propagate(False)

        capture = self._card(sidebar, padding=8)
        capture.pack(side='bottom', fill='x')
        self.record_button = self._button(capture.body, 'Start drive', self.toggle_record, primary=True)
        self.record_button.pack(side='left', fill='x', expand=True, padx=(0, 5))
        self.video_button = self._button(capture.body, 'Record video', self.toggle_video)
        self.video_button.pack(side='left', fill='x', expand=True)
        self._build_soundtrack(sidebar)

        library = self._card(sidebar, padding=11)
        library.pack(fill='both', expand=True)
        heading = tk.Frame(library.body, bg=PANEL)
        heading.pack(fill='x', pady=(0, 8))
        self._label(heading, 'Saved drives', 16, bold=True, display=True).pack(side='left')
        self.library_count = self._label(heading, size=10, color=LAVENDER, bold=True)
        self.library_count.pack(side='right')
        tabs = tk.Frame(library.body, bg=PANEL)
        tabs.pack(fill='x', pady=(0, 9))
        self.all_button = self._button(tabs, 'All drives', lambda: self.filter_sessions(False))
        self.all_button.configure(bg=SELECTED)
        self.all_button.pack(side='left', padx=(0, 6))
        self.favorites_button = self._button(tabs, 'Favorites', lambda: self.filter_sessions(True))
        self.favorites_button.pack(side='left')

        self.drive_shelf = TileGrid(library.body, self.open_session,
                                    self._font(15, True, True), self._font(12))
        self.drive_shelf.pack(fill='both', expand=True)

    def _build_soundtrack(self, sidebar):
        card = self._card(sidebar, padding=10)
        card.pack(side='bottom', fill='x', pady=(9, 9))
        music = card.body
        self.soundtrack_label = self._label(music, 'Soundtrack', 11, LAVENDER, bold=True,
                                            display=True, anchor='w')
        self.soundtrack_label.pack(fill='x', pady=(0, 5))
        listing = tk.Frame(music, bg=PANEL)
        listing.pack(fill='x')
        self.music_var = tk.StringVar()
        self.music_list = tk.Listbox(listing, bg=PANEL, fg=TEXT, selectbackground=SELECTED,
                                     selectforeground=TEXT, relief='flat', borderwidth=0,
                                     highlightthickness=0, height=5, width=1, exportselection=False,
                                     font=self._font(14))
        scroll = ttk.Scrollbar(listing, command=self.music_list.yview,
                               style='Vroom.Vertical.TScrollbar')
        self.music_list.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.music_list.pack(side='left', fill='x', expand=True)
        self.music_list.bind('<Double-Button-1>', self._seek_track)
        self.music_list.bind('<Return>', self._seek_track)
        self.music_list.bind('<MouseWheel>', self._scroll_soundtrack)

    def _build_replay(self, parent):
        content = self.content = tk.Frame(parent, bg=BG)
        content.pack(side='left', fill='both', expand=True)
        banner = self._card(content, fill='#f3e4bf', padding=10)
        banner.pack(fill='x', pady=(0, 9))
        heading = banner.body
        tk.Frame(heading, bg=VIOLET, width=5).pack(side='left', fill='y', padx=(1, 11))
        title = tk.Frame(heading, bg=PANEL)
        title.configure(bg=heading.cget('bg'))
        title.pack(side='left', fill='x', expand=True)
        self.route_title = tk.StringVar(value='Drive replay')
        self.route_subtitle = tk.StringVar()
        self._label(title, size=22, bold=True, display=True, anchor='w', width=1,
                    textvariable=self.route_title).pack(fill='x')
        self._label(title, size=9, color=MUTED, anchor='w', width=1,
                    textvariable=self.route_subtitle).pack(fill='x')

        more, self.drive_menu = self._menu(heading, 'Drive options')
        more.pack(side='right')
        self.drive_options = more
        self.drive_menu.add_command(label='Drive details', command=lambda: self.inspector.details())
        self.drive_menu.add_command(label='Rename drive…', command=self.rename_drive)
        self.drive_menu.add_command(label='Edit note', command=self.edit_note)
        self.drive_menu.add_command(label='Jump to fastest moment', command=self.jump_fastest)
        self.drive_menu.add_command(label='Lap history', command=lambda: self.inspector.laps())
        self.drive_menu.add_command(label='Race comparisons', command=lambda: self.inspector.races())
        self.drive_menu.add_command(label='Compare drives', command=lambda: self.inspector.compare())
        self.drive_menu.add_separator()
        self.drive_menu.add_command(label='Adjust video sync', command=lambda: self.inspector.video_sync())
        self.watch_button = self._button(heading, 'Show footage', self.watch_video)
        self.watch_button.pack(side='right', padx=(0, 7))
        self.favorite_button = self._button(heading, 'Favorite', self.toggle_favorite)
        self.favorite_button.pack(side='right', padx=(8, 7))

        self.stage = tk.Frame(content, bg=BG)
        self.stage.columnconfigure(0, weight=0)
        self.stage.columnconfigure(1, weight=1)
        self.stage.rowconfigure(0, weight=1)
        map_pane = self._card(self.stage, padding=8)
        map_pane.grid(row=0, column=1, sticky='nsew')
        map_bar = self.map_bar = tk.Frame(map_pane.body, bg=PANEL, padx=4, height=48)
        map_bar.pack(fill='x', pady=(0, 3))
        map_bar.pack_propagate(False)
        self._label(map_bar, 'ROUTE', 10, LAVENDER, bold=True, display=True).pack(side='left')
        self.map_caption = self._label(map_bar, 'Forza Horizon 6', 9, MUTED, width=1, anchor='e')
        self.map_caption.pack(side='right', fill='x', expand=True, padx=(6, 0))
        self.canvas = tk.Canvas(map_pane.body, width=1, height=1, bg=MAP, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.online_map = ForzaTiles(self.canvas, lambda caption: self.map_caption.configure(text=caption))
        self.canvas.bind('<Configure>', lambda event: self.draw_route())
        self._build_video_pane()

        self.transport = self._card(content, padding=7)
        self.transport.pack(side='bottom', fill='x', pady=(0, 8))
        control = self.transport.body
        self.play_button = self._button(control, 'Play replay', self.toggle_play, primary=True)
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

        footer = self._card(content, padding=7)
        footer.pack(side='bottom', before=self.transport, fill='x')
        metrics = footer.body
        self.metrics = {}
        labels = ('Duration', 'Top speed', 'Avg. speed', 'Est. distance', 'Peak power', 'Best lap')
        for i, label in enumerate(labels):
            metrics.grid_columnconfigure(i, weight=1, uniform='metrics')
            value = tk.StringVar(value='\u2014')
            face = '#dceee3' if label == 'Top speed' else SURFACE
            tile = StatBubble(metrics, label, value, self._font(12), self._font(22, True, True), fill=face)
            tile.configure(height=59)
            tile.grid(row=0, column=i, sticky='ew', padx=(0, 6) if i < len(labels) - 1 else 0)
            self.tiles.append(tile)
            self.metrics[label] = value
        self._build_telemetry(content)

        self.stage.pack(fill='both', expand=True, pady=(0, 8))
        self._build_empty_route()
        self._set_replay_controls()

    def _build_telemetry(self, parent):
        self.trace_panel = self._card(parent, padding=8)
        panel = self.trace_panel.body
        tabs = tk.Frame(panel, bg=PANEL)
        tabs.pack(fill='x', pady=(0, 5))
        self.plot_label = self._label(tabs, 'Speed', 11, LAVENDER, bold=True, display=True)
        self.plot_label.pack(side='left', padx=(4, 0))
        self.telemetry_tabs = {}
        for page in reversed(tuple(PAGES)):
            button = self._button(tabs, page, lambda value=page: self._telemetry_page(value))
            button.pack(side='right', padx=(4, 0))
            self.telemetry_tabs[page] = button
        self.telemetry_display = TelemetryPanel(panel, self._plot_gauge,
                                                self._font(12), self._font(19, True, True))
        self.telemetry_display.pack(fill='x', pady=(0, 5))
        self.speed_trace = tk.Canvas(panel, bg=MAP, width=1, height=36, highlightthickness=0)
        self.speed_trace.pack(fill='x', padx=(1, 6))
        self.speed_trace.bind('<Configure>', lambda event: self._draw_speed_trace())
        self.speed_trace.bind('<Button-1>', self._seek_speed_trace)
        self._telemetry_page('Driving')

    def _telemetry_page(self, page):
        for label, button in self.telemetry_tabs.items():
            selected = label == page
            button.configure(bg=VIOLET if selected else SURFACE,
                             hover='#7848c8' if selected else '#d4eadf',
                             foreground=LIGHT if selected else INK)
        self.telemetry_display.set_page(page)

    def _plot_gauge(self, channel):
        self.plot_channel = channel
        self.plot_label.configure(text=GAUGES[channel].label)
        self.trace_size = None
        self._draw_speed_trace()

    def _build_video_pane(self):
        self.video_pane = self._card(self.stage, padding=8)
        heading = tk.Frame(self.video_pane.body, bg=PANEL, padx=4, pady=3)
        heading.pack(fill='x', pady=(0, 3))
        self._label(heading, 'GAMEPLAY', 10, LAVENDER, bold=True, display=True).pack(side='left')
        self.hud_button = self._button(heading, 'HUD on', self.toggle_hud)
        self.hud_button.pack(side='right', padx=(5, 0))
        self.video_caption = self._label(heading, '', 9, MUTED, width=1, anchor='e')
        self.video_caption.pack(side='right', fill='x', expand=True, padx=(6, 0))
        self.video_surface = tk.Frame(self.video_pane.body, bg='#0d191e', width=1, height=1)
        self.video_surface.pack(fill='both', expand=True)
        self.video_notice = self._label(self.video_surface, '', 9, LIGHT, wraplength=240, justify='center')
        self.player = ReplayVideo(self.video_surface, ROOT / 'vroom_replay.exe',
                                  self._video_ready, self._video_error)

    def _build_empty_route(self):
        self.empty_route = self._card(self.canvas, padding=22)
        self.empty_route_title = self._label(self.empty_route.body, size=19, bold=True,
                                             display=True, justify='center')
        self.empty_route_title.pack()
        self.empty_route_detail = self._label(self.empty_route.body, size=10, color=MUTED,
                                              wraplength=360, justify='center')
        self.empty_route_detail.pack(pady=(8, 16))
        self._button(self.empty_route.body, 'Forza setup', self.show_forza_setup, primary=True).pack()

    def _metric_visibility(self, label, visible):
        index = list(self.metrics).index(label)
        tile = self.tiles[index]
        if visible:
            tile.master.grid_columnconfigure(index, weight=1, uniform='metrics')
            tile.grid()
        else:
            tile.master.grid_columnconfigure(index, weight=0, uniform='')
            tile.grid_remove()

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
        self._sync_video(force=True)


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
        filename = filedialog.askopenfilename(parent=self.root, title='Choose a Forza map PNG',
                                              filetypes=[('PNG image', '*.png')])
        if not filename:
            return
        try:
            with Path(filename).open('rb') as source:
                data = source.read(32_000_001)
            if len(data) > 32_000_000:
                raise ValueError('Choose a PNG under 32 MB.')
            picture = png_photo(self.root, data)
            bounds = calibrate_map(self.root, picture, self.points)
            if bounds is None:
                return
            self.replay_map.save(data, bounds)
        except (ValueError, OSError, sqlite3.Error, tk.TclError) as exc:
            messagebox.showerror('Forza map', str(exc), parent=self.root)
            return
        self._set_map(picture, bounds)

    def _restore_map(self):
        try:
            saved = self.replay_map.load()
            if saved:
                data, *bounds = saved
                self._set_map(png_photo(self.root, data), validate_bounds(bounds))
        except (ValueError, sqlite3.Error, tk.TclError):
            messagebox.showerror('Forza map', 'The saved map could not be loaded. Import it again from Settings.',
                                 parent=self.root)

    def _set_map(self, picture, bounds):
        self.map_image, self.map_bounds = picture, bounds
        self.route_cache = None
        self.draw_route()

    def clear_map(self):
        try:
            self.replay_map.clear()
        except sqlite3.Error as exc:
            messagebox.showerror('Forza map', str(exc), parent=self.root)
            return
        self._set_map(None, None)

    def retry_online_map(self):
        self.online_map.retry()
        self.route_cache = None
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
        created = session_id is None
        if created:
            try:
                session_id = self.recorder.start()
            except ValueError as exc:
                messagebox.showerror('Video recording', str(exc), parent=self.root)
                return
        try:
            origin = self.recorder.session_origin(session_id)
            self.video_library.start(session_id)
        except (OSError, ValueError, RuntimeError) as exc:
            if created:
                with self.recorder.lock:
                    if self.recorder.session_id == session_id:
                        self.recorder.stop(pause_auto=False)
            messagebox.showerror('Video recording', str(exc), parent=self.root)
            return
        self.video_session = session_id
        self.video_origin = origin
        self.video_button.configure(text='Stop video', bg='#ffb2b7', hover='#ffc8cc')
        self._update_watch_button()

    def stop_video(self):
        if not self.video_session or self.video_stopping:
            return
        self.video_stopping = True
        session, origin = self.video_session, self.video_origin
        self.video_button.configure(text='Saving video…', state='disabled')
        def worker():
            try:
                path = self.video_library.stop()
                info = self.video_library.capture_info(session)
                self.recorder.set_video_capture(session, origin, info)
                self.video_library.archive(session, path, cancel=self.stop_event)
                self.spotify_messages.put(('video_saved', session))
            except (OSError, RuntimeError, sqlite3.Error) as exc:
                self.spotify_messages.put(('video_error', str(exc)))
        self.video_task = threading.Thread(target=worker, name='vroom-video-save', daemon=True)
        self.video_task.start()

    def watch_video(self):
        if self.video_path:
            self._show_video(not self.video_visible)

    def _load_selected_video(self):
        self.player.close()
        self.video_duration = 0.0
        self.video_path = (self.video_library.clip_path(self.selected_id)
                           if self.selected_id and self.selected_id != self.video_session else None)
        self.video_offset = 0.0
        self.video_offset_estimated = False
        if self.video_path:
            offset = self.recorder.video_offset(self.selected_id)
            self.video_offset_estimated = offset is None
            self.video_offset = (self.video_library.estimated_start(self.video_path, self.current_session)
                                 if offset is None else offset)
        self._show_video(bool(self.video_path))

    def _show_video(self, visible):
        self.video_visible = visible
        if visible:
            self.stage.columnconfigure(0, weight=8, uniform='replay')
            self.stage.columnconfigure(1, weight=5, uniform='replay')
            self.video_pane.grid(row=0, column=0, sticky='nsew', padx=(0, 9))
            self.video_notice.configure(text='Opening gameplay…')
            self.video_notice.place(relx=0.5, rely=0.5, anchor='center')
            self._video_status()
            self.player.load(self.video_path)
        else:
            self.player.close()
            self.video_pane.grid_remove()
            self.stage.columnconfigure(0, weight=0, uniform='')
            self.stage.columnconfigure(1, weight=1, uniform='')
        self._update_watch_button()

    def _video_ready(self, duration):
        self.video_duration = duration
        self.video_notice.place_forget()
        self._update_timeline()
        self._clock(force_video=True)

    def toggle_hud(self):
        self.hud_enabled = not self.hud_enabled
        self.hud_button.configure(text='HUD on' if self.hud_enabled else 'HUD off')
        self._sync_video()

    def _video_error(self, message):
        self.video_caption.configure(text='Playback unavailable')
        self.video_notice.configure(text=message)
        self.video_notice.place(relx=0.5, rely=0.5, anchor='center')

    def set_video_offset(self, value):
        try:
            seconds = float(value)
        except ValueError:
            raise ValueError('Enter a time in seconds, such as 12.5.') from None
        if not math.isfinite(seconds):
            raise ValueError('Enter a finite time in seconds.')
        self.recorder.set_video_offset(self.selected_id, seconds)
        self.video_offset, self.video_offset_estimated = seconds, False
        self._update_timeline()
        self._clock(force_video=True)

    def _video_status(self):
        if self.player.duration is None and self.video_duration:
            return
        if self.play_seconds < self.video_offset:
            caption = f'Clip starts at {format_time(self.video_offset)}'
        elif self.video_duration and self.play_seconds >= self.video_offset + self.video_duration:
            caption = 'Clip ended'
        else:
            timecode = format_time(self.player.position)
            caption = f'{timecode} · estimated sync' if self.video_offset_estimated else f'{timecode} · synced'
        if self.video_caption.cget('text') != caption:
            self.video_caption.configure(text=caption)

    def _sync_video(self, force=False):
        if self.video_visible and self.player.duration is not None:
            self._video_status()
            self.player.sync(self.play_seconds, self.video_offset, self.playing,
                             self.playback_speed.get(), force=force)
            in_clip = self.video_offset <= self.play_seconds < self.video_offset + self.video_duration
            self.player.show_hud(self.gauges if self.hud_enabled and in_clip else None)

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
                self.video_origin = None
                self.video_button.configure(text='Record video', bg=SURFACE, hover='#d4eadf', state='normal')
                if kind == 'video_saved' and value == self.selected_id:
                    self._load_selected_video()
                    self._update_timeline()
                else:
                    self._update_watch_button()
                if kind == 'video_error':
                    messagebox.showerror('Video recording', value, parent=self.root)
            else:
                messagebox.showerror('Spotify', value, parent=self.root)

    def show_sample(self, point):
        self.sample_var.set(f"{point['speed_mph']:.0f} mph   \u00b7   Gear {point['gear']}" if point else '')
        if self.selected_id and point:
            self.gauges = self.replay_samples[self.position]
        else:
            self.gauges = gauge_readings(point, point) if point else {}
        self.telemetry_display.update_readings(self.gauges)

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
                                     bg='#ffb2b7' if recording else ACCENT,
                                     hover='#ffc4c7' if recording else '#ffa9c4')

    def filter_sessions(self, favorites_only):
        if favorites_only != self.favorites_only:
            self.favorites_only = favorites_only
            self.all_button.configure(bg=SURFACE if favorites_only else SELECTED)
            self.favorites_button.configure(bg=SELECTED if favorites_only else SURFACE)
            self.refresh_sessions(reload=False)

    def refresh_sessions(self, select=None, reload=True):
        if reload:
            self.sessions = [session for session in self.recorder.sessions() if session['ended_at']]
        current = select or self.selected_id
        entries = []
        car_names = self.garage.names()
        for session in self.sessions:
            memory = self.memories.get(session['id'])
            if self.favorites_only and not memory['favorite']:
                continue
            stamp = nice_date(session['started_at'])
            context = stamp if memory['name'] else car_names.get(str(session['car_ordinal']), '')
            entries.append(Entry(session['id'], memory['name'] or stamp, context,
                                 format_time(session['duration_seconds']), memory['favorite']))
        keys = [entry.key for entry in entries]
        target = current if current in keys else keys[0] if keys else None
        self.library_count.configure(text=str(len(entries)) if entries else '')
        self.drive_shelf.populate(entries, target,
                                  'No favorites yet' if self.favorites_only else 'No drives recorded yet')
        if target != self.selected_id:
            self.open_session(target)

    def _show_soundtrack(self, events=()):
        self.track_times = [item['elapsed_seconds'] for item in events]
        self.current_track = None
        title = f'Soundtrack · {len(events)} tracks' if events else 'Soundtrack'
        self.soundtrack_label.configure(text=title if self.selected_id else 'Now playing')
        self.music_list.delete(0, tk.END)
        for event in events:
            artist = ' \u00b7 ' + event['artist'] if event.get('artist') else ''
            self.music_list.insert(tk.END, f"{format_time(event['elapsed_seconds'])}  {event['title']}{artist}")
        if not events:
            self.music_list.insert(tk.END, 'No tracks logged' if self.selected_id else self.music_var.get())

    def _scroll_soundtrack(self, event):
        if event.delta:
            self.music_list.yview_scroll(-int(math.copysign(1, event.delta)), 'units')
        return 'break'

    def _seek_track(self, event=None):
        selected = self.music_list.curselection()
        if selected and selected[0] < len(self.track_times):
            self._seek(self.track_times[selected[0]])
        return 'break'

    def _set_replay_controls(self):
        state = 'normal' if self.selected_id else 'disabled'
        self.drive_options.configure(state=state)
        self.favorite_button.configure(state=state)
        self._update_watch_button()
        self._update_timeline()

    def _timeline_end(self):
        return max(self.point_times[-1] if self.point_times else 0,
                   self.video_offset + self.video_duration if self.video_duration > 0 else 0,
                   self.track_times[-1] if self.track_times else 0)

    def _update_timeline(self):
        end = self._timeline_end()
        self.trace_size = None
        can_play = end > 0
        self.slider.configure(to=max(end, 0.01))
        if self.play_seconds > end:
            self.play_seconds = end
            self.slider_var.set(end)
        self.play_button.configure(text='Pause' if self.playing else 'Play replay',
                                   state='normal' if can_play else 'disabled')
        self.slider.configure(state='normal' if can_play else 'disabled')
        self.speed_picker.configure(state='readonly' if can_play else 'disabled')

    def _update_watch_button(self):
        label = 'Hide footage' if self.video_visible else 'Show footage' if self.video_path else 'No footage'
        self.watch_button.configure(text=label, state='normal' if self.video_path else 'disabled')
        self.drive_menu.entryconfigure('Adjust video sync', state='normal' if self.video_path else 'disabled')

    def open_session(self, session_id):
        detail = self.recorder.detail(session_id) if session_id else None
        if session_id and not detail:
            return
        self.selected_id = session_id
        self.current_session = detail['session'] if detail else None
        self.inspector.close()
        self.points = detail['points'] if detail else []
        telemetry = self.recorder.telemetry_samples(
            session_id, fields=PACKET_FIELDS)
        packets = {sample['elapsed_seconds']: sample for sample in telemetry}
        self.replay_samples = [gauge_readings(point, packets.get(point['elapsed_seconds']))
                               for point in self.points]
        self.trace_size = None
        self.route_cache = None
        self.point_times = [p['elapsed_seconds'] for p in self.points]
        self.position, self.play_seconds, self.playing, self.last_frame = 0, 0.0, False, None
        self.dragging = False
        self.slider_var.set(0)
        memory = self.memories.get(session_id)
        self.route_title.set(memory['name'] or 'Drive replay')
        self.favorite_button.configure(text='\u2605 Favorited' if memory['favorite'] else 'Favorite')
        self._show_soundtrack(detail.get('music', []) if detail else ())
        self._load_selected_video()
        self._set_replay_controls()
        if detail:
            session = detail['session']
            car = self.garage.names().get(str(session['car_ordinal']))
            date = nice_date(session['started_at'])
            self.route_subtitle.set(f'{date}  \u00b7  {car[:40]}' if car else date)
            self.metrics['Duration'].set(format_time(session['duration_seconds']))
            self.metrics['Top speed'].set(f"{session['max_speed_mph']:.0f} mph" if self.points else '\u2014')
            self.metrics['Est. distance'].set(f"{session['distance_miles']:.1f} mi" if self.points else '\u2014')
        else:
            self.route_subtitle.set('')
            for metric in self.metrics.values():
                metric.set('\u2014')
        self._show_replay_summary(telemetry)
        self.show_sample(self.points[0] if self.points else None)
        self._clock()
        self.draw_route()

    def _show_replay_summary(self, telemetry):
        summary = replay_summary(self.points, telemetry)
        average, power, lap = summary['average_mph'], summary['peak_hp'], summary['best_lap_s']
        self.metrics['Avg. speed'].set(f'{average:.0f} mph' if average is not None else '\u2014')
        self.metrics['Peak power'].set(f'{power:,.0f} hp' if power is not None else '\u2014')
        if lap is not None:
            minutes, seconds = divmod(round(lap * 100), 6000)
            self.metrics['Best lap'].set(f'{minutes}:{seconds / 100:05.2f}')
        self._metric_visibility('Peak power', power is not None)
        self._metric_visibility('Best lap', lap is not None)
        if self.points:
            self.trace_panel.pack(side='bottom', before=self.transport, fill='x', pady=(0, 8))
        else:
            self.trace_panel.pack_forget()

    def rename_drive(self):
        session_id = self.selected_id
        if not session_id:
            return

        def save(name):
            memory = self.memories.save(session_id, name=name)
            if self.selected_id == session_id:
                self.route_title.set(memory['name'] or 'Drive replay')
            self.refresh_sessions(reload=False)

        self.inspector.edit('Rename drive', 'Leave the name blank to use the date.',
                            self.memories.get(session_id)['name'], save)

    def edit_note(self):
        session_id = self.selected_id
        if session_id:
            self.inspector.edit('Drive note', 'Notes for this drive', self.memories.get(session_id)['note'],
                                lambda note: self.memories.save(session_id, note=note), multiline=True)

    def toggle_favorite(self):
        if self.selected_id:
            favorite = not self.memories.get(self.selected_id)['favorite']
            self.memories.save(self.selected_id, favorite=favorite)
            self.favorite_button.configure(text='\u2605 Favorited' if favorite else 'Favorite')
            self.refresh_sessions(reload=False)


    def _clock(self, force_video=False):
        end = self._timeline_end()
        self.clock_var.set(f'{format_time(self.play_seconds)} / {format_time(end)}')
        self._draw_speed_trace()
        track = bisect.bisect_right(self.track_times, self.play_seconds) - 1
        if track != self.current_track:
            if self.current_track is not None and self.current_track >= 0:
                self.music_list.itemconfigure(self.current_track, foreground=TEXT)
            self.current_track = track
            if track >= 0:
                self.music_list.itemconfigure(track, foreground=LAVENDER)
                self.music_list.see(track)
        self._sync_video(force=force_video)

    def _draw_speed_trace(self):
        trace = self.speed_trace
        width, height = trace.winfo_width(), trace.winfo_height()
        if width <= 24 or height <= 12 or not self.points:
            return
        inset = 8
        end = self._timeline_end()
        if self.trace_size != (width, height):
            self.trace_size = width, height
            trace.delete('all')
            channel = self.plot_channel
            measured = [sample[channel] for sample in self.replay_samples if channel in sample]
            low, high = min(0, min(measured, default=0)), max(1, max(measured, default=0))
            stride = max(1, math.ceil(len(self.points) / width))
            sampled = list(range(0, len(self.points), stride))
            if sampled[-1] != len(self.points) - 1:
                sampled.append(len(self.points) - 1)
            line = [(inset + self.point_times[index] / max(end, 0.01) * (width - inset * 2),
                     height - inset - (self.replay_samples[index][channel] - low)
                     / (high - low) * (height - inset * 2))
                    for index in sampled if channel in self.replay_samples[index]]
            if len(line) > 1:
                trace.create_line(*[coordinate for pair in line for coordinate in pair],
                                  fill=TRACE, width=max(1, self.ui_scale))
            elif not measured:
                trace.create_text(width / 2, height / 2, text='No recorded samples for this gauge',
                                  fill=LIGHT, font=self._font(12))
            if self.video_duration > 0 and end > 0:
                clip_left = max(0.0, self.video_offset)
                clip_right = min(end, self.video_offset + self.video_duration)
                if clip_right > clip_left:
                    trace.create_line(inset + clip_left / end * (width - inset * 2), height - 3,
                                      inset + clip_right / end * (width - inset * 2), height - 3,
                                      fill=ACCENT, width=2)
            trace.create_line(inset, 3, inset, height - 3, fill=ACCENT, width=2, tags='playhead')
        x = inset + (self.play_seconds / end if end > 0 else 0) * (width - inset * 2)
        trace.coords('playhead', x, 3, x, height - 3)

    def _seek_speed_trace(self, event):
        fraction = (event.x - 8) / max(1, self.speed_trace.winfo_width() - 16)
        self._seek(self._timeline_end() * fraction)

    def _seek(self, seconds):
        end = self._timeline_end()
        if end > 0:
            self.playing = False
            self.play_button.configure(text='Play replay')
            self.slider_var.set(max(0, min(seconds, end)))
            self._scrub()

    def _scrub_start(self, event):
        if self._timeline_end() <= 0:
            return
        self.playing = False
        self.play_button.configure(text='Play replay')
        self.dragging = True
        self.slider.focus_set()
        self._scrub_motion(event)
        return 'break'

    def _scrub_motion(self, event):
        if self.dragging:
            duration = self._timeline_end()
            start, end = self.slider.coords(0), self.slider.coords(duration)
            fraction = max(0, min(1, (event.x - start[0]) / max(1, end[0] - start[0])))
            self.slider_var.set(fraction * duration)
            self._scrub()
            return 'break'

    def _scrub(self, event=None):
        self.play_seconds = self.slider_var.get()
        self._paint_replay(force_video=True)

    def _scrub_end(self, event):
        if self.dragging:
            self._scrub_motion(event)
            self.dragging = False
            return 'break'

    def jump_fastest(self):
        if not self.points:
            return
        point = max(self.points, key=lambda item: item['speed_mph'])
        self._seek(point['elapsed_seconds'])

    def toggle_play(self):
        end = self._timeline_end()
        if end <= 0:
            return
        if self.play_seconds >= end:
            self.play_seconds, self.position = 0, 0
        self.playing = not self.playing
        self.last_frame = None
        self.play_button.configure(text='Pause' if self.playing else 'Play replay')
        self._paint_replay(force_video=True)

    def _paint_replay(self, force_video=False):
        if self.points:
            self.position = max(0, bisect.bisect_right(self.point_times, self.play_seconds) - 1)
            self.show_sample(self.points[self.position])
        self._clock(force_video=force_video)
        self.draw_route()

    def animate(self):
        if self.closed:
            return
        if self.playing:
            now = time.monotonic()
            if self.last_frame is not None:
                self.play_seconds += (now - self.last_frame) * self.playback_speed.get()
            self.last_frame = now
            end = self._timeline_end()
            if self.play_seconds >= end:
                self.play_seconds, self.playing = end, False
                self.play_button.configure(text='Play replay')
            if not self.dragging:
                self.slider_var.set(self.play_seconds)
            self._paint_replay()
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
        self._draw_car_marker(path, index, x, y)
        self._draw_speed()

    def _draw_car_marker(self, path, index, x, y):
        before, after = path[max(0, index - 3)], path[min(len(path) - 1, index + 3)]
        dx, dy = after[0] - before[0], after[1] - before[1]
        length = math.hypot(dx, dy)
        dot = 5 * self.ui_scale
        if length < 0.5:
            self.canvas.create_oval(x - dot, y - dot, x + dot, y + dot, fill=ACCENT, outline=MAP,
                                    tags='progress')
            return
        dx, dy = dx * dot / length, dy * dot / length
        self.canvas.create_polygon(x + 1.5*dx, y + 1.5*dy,
                                   x - dx + dy, y - dy - dx, x - dx - dy, y - dy + dx,
                                   fill=ACCENT, outline=MAP, tags='progress')

    def _draw_speed(self):
        canvas = self.canvas
        sample = self.sample_var.get()
        if sample:
            font = self._font(14, True)
            inset = round(14 * self.ui_scale)
            height = font.metrics('linespace') + inset
            canvas.create_rectangle(inset, inset, font.measure(sample) + inset * 3,
                                    inset + height, fill=MAP, outline=LINE, tags='progress')
            canvas.create_text(inset * 2, inset + height / 2, text=sample, fill=LIGHT,
                               anchor='w', font=font, tags='progress')

    def _route_line(self, points, color, width, tag):
        if len(points) > 1:
            self.canvas.create_line(*[coordinate for point in points for coordinate in point],
                                    fill=color, width=width, capstyle='round',
                                    joinstyle='round', tags=tag)

    def _draw_route_base(self, w, h):
        canvas = self.canvas
        self.online_map.cancel()
        canvas.delete('all')
        path = []
        self.map_view_image = None
        self.map_caption.configure(text='Forza Horizon 6')
        if self.map_image and self.map_bounds and self.points:
            self.map_view_image, path = render_overlay(
                canvas, self.map_image, self.map_bounds, self.points, w, h)
            if path:
                self.map_caption.configure(text='Your Forza map')
        if not path and self.points:
            path = self.online_map.show(self.points, w, h)
        if not path:
            path = project_route(self.points, w, h, padding=round(46 * self.ui_scale))
            if path:
                step = round(36 * self.ui_scale)
                for x in range(w // 2 % step, w, step):
                    canvas.create_line(x, 0, x, h, fill='#1b4244')
                for y in range(h // 2 % step, h, step):
                    canvas.create_line(0, y, w, y, fill='#1b4244')
        self.route_cache = ((w, h), path)
        if path:
            self.empty_route.place_forget()
            stride = max(1, math.ceil(len(path) / 1100))
            outline = path[::stride]
            if (len(path) - 1) % stride:
                outline.append(path[-1])
            self._route_line(outline, '#241d30', 7 * self.ui_scale, 'route')
            self._route_line(outline, TRACE, 2 * self.ui_scale, 'route')
            x, y = path[-1]
            canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill=MAP, outline=TRACE, width=2)
            return
        wrap = max(100, min(round(360 * self.ui_scale), w - round(62 * self.ui_scale)))
        self.empty_route_title.configure(text='No route recorded' if self.selected_id else 'Record your first route',
                                         wraplength=wrap)
        self.empty_route_detail.configure(
            text='Turn on Data Out in Forza, then drive. vroom saves your route automatically.',
            wraplength=wrap)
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
        self.player.close()
        self.online_map.close()
        self.stop_event.set()
        if self.video_session and not self.video_stopping:
            self.stop_video()
        if self.video_task:
            self.video_task.join(19)
        if self.phone_view:
            self.phone_view.close()
            self.phone_view = None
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
