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
from tkinter import messagebox, ttk, simpledialog, filedialog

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

BG = '#0c1112'
PANEL = '#141d1c'
SURFACE = '#1b2824'
LINE = '#2c3b35'
TEXT = '#edf3ed'
MUTED = '#bbc9c0'
ACCENT = '#c9ed78'
RED = '#ee927c'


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
        self.last_status = None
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
        root.geometry('1120x720')
        root.minsize(740, 540)
        root.protocol('WM_DELETE_WINDOW', self.hide_window)
        self._styles()
        self._build()
        self.refresh_sessions()
        self.refresh_status()
        self.animate()
        self.poll_tray()

    def _styles(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('Drives.Treeview', background=PANEL, foreground=TEXT,
                        fieldbackground=PANEL, borderwidth=0, rowheight=38,
                        font=('Segoe UI', 10))
        style.map('Drives.Treeview', background=[('selected', '#344b35')],
                  foreground=[('selected', TEXT)])
        style.configure('Vroom.Horizontal.TScale', background=PANEL,
                        troughcolor=LINE, borderwidth=0, sliderlength=15)

    def _label(self, parent, text='', size=10, color=TEXT, **kwargs):
        return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                        font=('Segoe UI', size), **kwargs)

    def _button(self, parent, text, command, primary=False):
        bg, fg = (ACCENT, '#111910') if primary else (SURFACE, TEXT)
        return tk.Button(parent, text=text, command=command, font=('Segoe UI', 10, 'bold'),
                         relief='flat', borderwidth=0, bg=bg, fg=fg, activebackground='#dcf79a' if primary else LINE,
                         activeforeground=fg, padx=16, pady=9, cursor='hand2', highlightthickness=0)

    def _build(self):
        container = tk.Frame(self.root, bg=BG, padx=30, pady=20)
        container.pack(fill='both', expand=True)
        header = tk.Frame(container, bg=BG)
        header.pack(fill='x')
        tk.Label(header, text='vroom', bg=BG, fg=TEXT,
                 font=('Segoe UI', 25, 'bold')).pack(side='left')
        menu_button = tk.Menubutton(header, text='More', bg=SURFACE, fg=TEXT,
                                    activebackground=LINE, relief='flat', padx=12, pady=5,
                                    font=('Segoe UI', 10, 'bold'))
        menu = tk.Menu(menu_button, tearoff=False)
        drives_menu = tk.Menu(menu, tearoff=False)
        drives_menu.add_command(label='Garage', command=lambda: garage_window(self.root, self.garage))
        drives_menu.add_command(label='Lap history', command=lambda: race_window(self.root, self.recorder, self.selected_id))
        drives_menu.add_command(label='Compare drives', command=lambda: compare_window(self.root, self.recorder))
        drives_menu.add_command(label='Speed history', command=lambda: speed_chart(self.root, self.points))
        menu.add_cascade(label='Drive analysis', menu=drives_menu)
        tools_menu = tk.Menu(menu, tearoff=False)
        tools_menu.add_command(label='Live dashboard', command=lambda: dashboard_window(self.root, self.recorder))
        tools_menu.add_command(label='Phone view', command=self.show_phone_view)
        tools_menu.add_command(label='Load map image', command=self.load_map)
        tools_menu.add_command(label='Clear map image', command=self.clear_map)
        tools_menu.add_command(label='Forward telemetry', command=self.configure_forwarding)
        tools_menu.add_command(label='Demo', command=lambda: demo_window(self.root))
        menu.add_cascade(label='Tools', menu=tools_menu)
        music_menu = tk.Menu(menu, tearoff=False)
        music_menu.add_command(label='Connect Spotify', command=self.connect_spotify)
        for label, action in (('Play', 'play'), ('Pause', 'pause'), ('Next track', 'next'), ('Previous track', 'previous')):
            music_menu.add_command(label=label, command=lambda a=action: self.spotify_control(a))
        menu.add_cascade(label='Music', menu=music_menu)
        menu_button.configure(menu=menu)
        menu_button.pack(side='left', padx=20)
        self.status_dot = tk.Label(header, text='●', bg=BG, fg=MUTED, font=('Segoe UI', 11))
        self.status_dot.pack(side='right', padx=(8, 2))
        self.status_label = self._label(header, 'Waiting for game', 10, MUTED)
        self.status_label.pack(side='right')
        intro = tk.Frame(container, bg=BG, pady=18)
        intro.pack(fill='x')
        tk.Label(intro, text='Your drives', bg=BG, fg=TEXT,
                 font=('Segoe UI', 20, 'bold')).pack(side='left')
        self.record_button = self._button(intro, 'Start drive', self.toggle_record, primary=True)
        self.record_button.pack(side='right')
        self._button(intro, 'Quit', self.quit_app).pack(side='right', padx=(0, 8))
        try:
            initial_startup = startup.enabled(ROOT)
        except OSError:
            initial_startup = False
        self.startup_var = tk.BooleanVar(value=initial_startup)
        self.startup_check = tk.Checkbutton(intro, text='Start with Windows', variable=self.startup_var,
                                            command=self.toggle_startup, bg=BG, fg=MUTED,
                                            activebackground=BG, activeforeground=TEXT,
                                            selectcolor=PANEL, font=('Segoe UI', 10), relief='flat')
        self.startup_check.pack(side='right', padx=(0, 12))
        self.error_var = tk.StringVar(value='')
        self.error_label = tk.Label(container, textvariable=self.error_var, bg=BG, fg=RED,
                                    anchor='w', font=('Segoe UI', 10), wraplength=850)
        self.error_label.pack(fill='x')
        body = tk.Frame(container, bg=BG)
        body.pack(fill='both', expand=True)
        sidebar = tk.Frame(body, bg=PANEL, width=265, highlightthickness=1, highlightbackground=LINE)
        sidebar.pack(side='right', fill='y', padx=(14, 0))
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text='Saved drives', bg=PANEL, fg=TEXT, anchor='w',
                 font=('Segoe UI', 12, 'bold')).pack(fill='x', padx=16, pady=(16, 8))
        self._button(sidebar, 'Lifetime stats', lambda: show_stats(self.root, self.recorder)).pack(fill='x', padx=12, pady=(0, 8))
        self.tree = ttk.Treeview(sidebar, columns=('id',), show='tree', selectmode='browse', style='Drives.Treeview')
        self.tree.pack(fill='both', expand=True, padx=8, pady=(0, 8))
        self.tree.bind('<<TreeviewSelect>>', self._on_select)
        self.favorite_button = self._button(sidebar, '☆ Favorite', self.toggle_favorite)
        self.favorite_button.pack(fill='x', padx=12, pady=(0, 6))
        self._button(sidebar, 'Drive details', lambda: show_details(self.root, self.recorder, self.selected_id, self.play_seconds)).pack(fill='x', padx=12, pady=(0, 6))
        self._button(sidebar, 'Fastest moment', self.jump_fastest).pack(fill='x', padx=12, pady=(0, 6))
        self.note_text = tk.Text(sidebar, height=4, wrap='word', bg=SURFACE, fg=TEXT,
                                 insertbackground=TEXT, relief='flat', font=('Segoe UI', 9))
        self.note_text.pack(fill='x', padx=12, pady=(0, 6))
        self.note_button = self._button(sidebar, 'Save note', self.save_note)
        self.note_button.pack(fill='x', padx=12, pady=(0, 12))
        self.favorite_button.configure(state='disabled')
        self.note_text.configure(state='disabled')
        self.note_button.configure(state='disabled')
        content = tk.Frame(body, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        content.pack(side='left', fill='both', expand=True)
        self.route_title = tk.StringVar(value='Route replay')
        title = tk.Label(content, textvariable=self.route_title, bg=PANEL, fg=TEXT,
                         anchor='w', font=('Segoe UI', 12, 'bold'))
        title.pack(fill='x', padx=20, pady=(16, 8))
        video_controls = tk.Frame(content, bg=PANEL)
        video_controls.pack(fill='x', padx=20, pady=(0, 8))
        self.video_button = self._button(video_controls, 'Record video', self.toggle_video)
        self.video_button.configure(padx=12, pady=5)
        self.video_button.pack(side='left')
        self.watch_button = self._button(video_controls, 'Watch video', self.watch_video)
        self.watch_button.configure(padx=12, pady=5)
        self.watch_button.pack(side='left', padx=8)
        self.video_status = self._label(video_controls, 'Desktop video • no audio', 9, MUTED)
        self.video_status.pack(side='left', padx=4)
        self.canvas = tk.Canvas(content, bg='#101a18', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, padx=16, pady=(0, 12))
        self.canvas.bind('<Configure>', lambda event: self.draw_route())
        control = tk.Frame(content, bg=PANEL)
        control.pack(fill='x', padx=18, pady=(0, 12))
        self.play_button = self._button(control, 'Play', self.toggle_play)
        self.play_button.configure(state='disabled', padx=12, pady=5)
        self.play_button.pack(side='left', padx=(0, 10))
        speed_picker = ttk.Combobox(control, width=4, state='readonly', values=('0.5', '1.0', '2.0', '4.0'), textvariable=self.playback_speed)
        speed_picker.pack(side='right', padx=(8, 0))
        self.slider_var = tk.DoubleVar(value=0)
        self.slider = ttk.Scale(control, from_=0, to=1, variable=self.slider_var,
                                orient='horizontal', style='Vroom.Horizontal.TScale')
        self.slider.pack(side='left', fill='x', expand=True)
        self.slider.bind('<ButtonPress-1>', self._scrub_start)
        self.slider.bind('<B1-Motion>', self._scrub)
        self.slider.bind('<ButtonRelease-1>', self._scrub_end)
        self.slider.bind('<KeyRelease>', self._scrub)
        self.sample_var = tk.StringVar(value='')
        tk.Label(control, textvariable=self.sample_var, bg=PANEL, fg=MUTED, font=('Segoe UI', 10)).pack(side='left', padx=(0, 12))
        self.clock_var = tk.StringVar(value='0:00 / 0:00')
        tk.Label(control, textvariable=self.clock_var, bg=PANEL, fg=MUTED,
                 font=('Segoe UI', 10), width=13, anchor='e').pack(side='right')
        metrics = tk.Frame(content, bg=PANEL)
        metrics.pack(fill='x', padx=20, pady=(3, 18))
        self.metrics = {}
        for i, label in enumerate(('Duration', 'Top speed', 'Est. distance', 'Samples')):
            column = tk.Frame(metrics, bg=PANEL)
            column.grid(row=0, column=i, sticky='ew')
            metrics.grid_columnconfigure(i, weight=1)
            self._label(column, label, 10, MUTED, anchor='w').pack(fill='x')
            v = tk.StringVar(value='—')
            tk.Label(column, textvariable=v, bg=PANEL, fg=TEXT, anchor='w',
                     font=('Segoe UI', 15, 'bold')).pack(fill='x')
            self.metrics[label] = v
        self.music_var = tk.StringVar(value='Music: checking')
        tk.Label(content, textvariable=self.music_var, bg=PANEL, fg=MUTED,
                 anchor='w', font=('Segoe UI', 10)).pack(fill='x', padx=20, pady=(0, 5))
        self.music_list = tk.Listbox(content, bg=PANEL, fg=TEXT, selectbackground=SURFACE,
                                     selectforeground=TEXT, relief='flat', borderwidth=0,
                                     highlightthickness=0, height=3, font=('Segoe UI', 10))
        self.music_list.pack(fill='x', padx=20, pady=(0, 12))
        self.draw_route()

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
        self.video_button.configure(text='Stop video', bg=RED)
        self.video_status.configure(text='Recording desktop • no audio')

    def stop_video(self):
        if not self.video_session or self.video_stopping:
            return
        self.video_stopping = True
        self.video_button.configure(state='disabled')
        self.video_status.configure(text='Saving video')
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
                self.video_button.configure(text='Record video', bg=SURFACE, state='normal')
                self.video_status.configure(text='Video saved' if kind == 'video_saved' else 'Video could not be saved')
                if kind == 'video_error':
                    messagebox.showerror('Video recording', value, parent=self.root)
            else:
                messagebox.showerror('Spotify', value, parent=self.root)

    def show_sample(self, point):
        if not point:
            self.sample_var.set('')
            return
        self.sample_var.set(f"{point['speed_mph']:.0f} mph  ·  Gear {point['gear']}")

    def refresh_status(self):
        if self.closed:
            return
        self.poll_spotify()
        status = self.recorder.status()
        recording, receiving = status['recording'], status['receiving']
        if self.video_session and (status.get('session_id') != self.video_session or not self.video_library.is_recording):
            self.stop_video()
        if status.get('receiver_error'):
            self.status_label.configure(text='Connection unavailable')
            self.status_dot.configure(fg=RED)
            self.error_var.set('Telemetry port unavailable: ' + status['receiver_error'])
        else:
            self.error_var.set('Forwarding unavailable' if status.get('forward_error') and self.forward_port else '')
            self.status_label.configure(text=('Recording' if recording else 'Paused' if status.get('auto_paused') else 'Connected') if receiving else
                                        ('Recording · waiting for game' if recording else 'Waiting for game'))
            self.status_dot.configure(fg=RED if recording else ACCENT if receiving else MUTED)
        self.record_button.configure(text='Stop drive' if recording else 'Start drive',
                                     bg=RED if recording else ACCENT)
        if self.last_recording and not recording:
            self.refresh_sessions()
        self.last_recording = recording
        if not self.selected_id:
            self.show_sample(status.get('latest'))
        media = self.music_monitor.snapshot()
        self.recorder.record_music(media)
        if media['state'] in ('playing', 'paused') and media.get('title'):
            label = media['title'] + ((' • ' + media['artist']) if media.get('artist') else '')
            self.music_var.set('Music: ' + label)
        elif media['state'] == 'unavailable':
            message = media.get('error', '')
            self.music_var.set('Music access denied' if 'denied' in message.lower() else 'Music unavailable')
        elif media['state'] == 'checking':
            self.music_var.set('Music: checking')
        else:
            self.music_var.set('No music playing')
        self.root.after(500, self.refresh_status)

    def toggle_record(self):
        try:
            if self.recorder.status()['recording']:
                sid = self.recorder.stop()
                self.refresh_sessions(select=sid)
            else:
                self.recorder.start()
                self.refresh_sessions()
            self.refresh_status_now()
        except (ValueError, OSError) as exc:
            messagebox.showerror('vroom', str(exc), parent=self.root)

    def refresh_status_now(self):
        status = self.recorder.status()
        self.record_button.configure(text='Stop drive' if status['recording'] else 'Start drive',
                                     bg=RED if status['recording'] else ACCENT)

    def refresh_sessions(self, select=None):
        self.sessions = self.recorder.sessions()
        current = select or self.selected_id
        self.tree.delete(*self.tree.get_children())
        for session in self.sessions:
            favorite = self.memories.get(session['id'])['favorite']
            self.tree.insert('', 'end', iid=session['id'], text=('★ ' if favorite else '') + nice_date(session['started_at']))
        if current and self.tree.exists(current):
            self.tree.selection_set(current)
            if select:
                self.open_session(current)

    def _on_select(self, event=None):
        selected = self.tree.selection()
        if selected:
            self.open_session(selected[0])

    def open_session(self, session_id):
        detail = self.recorder.detail(session_id)
        if not detail:
            return
        self.selected_id = session_id
        memory = self.memories.get(session_id)
        self.note_text.configure(state='normal')
        self.note_text.delete('1.0', tk.END)
        self.note_text.insert('1.0', memory['note'])
        self.note_button.configure(state='normal')
        self.favorite_button.configure(state='normal', text='★ Favorited' if memory['favorite'] else '☆ Favorite')
        self.points = detail['points']
        self.route_cache = None
        self.point_times = [p['elapsed_seconds'] for p in self.points]
        self.position, self.play_seconds, self.playing, self.last_frame = 0, 0.0, False, None
        self.play_button.configure(text='Play', state='normal' if len(self.points) > 1 else 'disabled')
        end = self.point_times[-1] if self.point_times else 0
        self.slider.configure(to=max(end, 0.01), state='normal' if len(self.points) > 1 else 'disabled')
        self.slider_var.set(0)
        s = detail['session']
        self.music_list.delete(0, tk.END)
        for event in detail.get('music', []):
            label = event['title'] + ((' • ' + event['artist']) if event.get('artist') else '')
            self.music_list.insert(tk.END, format_time(event['elapsed_seconds']) + '  ' + label)
        self.route_title.set('Route replay  •  ' + nice_date(s['started_at']))
        self.metrics['Duration'].set(format_time(s['duration_seconds']))
        self.metrics['Top speed'].set(f"{s['max_speed_mph']:.0f} mph")
        self.metrics['Est. distance'].set(f"{s['distance_miles']:.1f} mi")
        self.metrics['Samples'].set(str(s['point_count']))
        self._clock()
        self.show_sample(self.points[0] if self.points else None)
        self.draw_route()

    def save_note(self):
        if self.selected_id:
            self.memories.save(self.selected_id, note=self.note_text.get('1.0', 'end-1c'))

    def toggle_favorite(self):
        if not self.selected_id:
            return
        self.save_note()
        favorite = not self.memories.get(self.selected_id)['favorite']
        self.memories.save(self.selected_id, favorite=favorite)
        self.favorite_button.configure(text='★ Favorited' if favorite else '☆ Favorite')
        self.refresh_sessions()

    def _clock(self):
        end = self.point_times[-1] if self.point_times else 0
        self.clock_var.set(f'{format_time(self.play_seconds)} / {format_time(end)}')

    def _scrub_start(self, event):
        self.playing = False
        self.play_button.configure(text='Play')
        self.dragging = True

    def _scrub(self, event=None):
        if not self.points:
            return
        self.play_seconds = self.slider_var.get()
        self.position = max(0, min(len(self.points) - 1, bisect.bisect_right(self.point_times, self.play_seconds) - 1))
        self._clock()
        self.show_sample(self.points[self.position])
        self.draw_route()

    def _scrub_end(self, event):
        self._scrub(event)
        self.dragging = False

    def jump_fastest(self):
        if not self.points:
            return
        point = max(self.points, key=lambda item: item['speed_mph'])
        self.playing = False
        self.play_button.configure(text='Play')
        self.slider_var.set(point['elapsed_seconds'])
        self._scrub()

    def toggle_play(self):
        if len(self.points) < 2:
            return
        if self.play_seconds >= self.point_times[-1]:
            self.play_seconds, self.position = 0, 0
        self.playing = not self.playing
        self.last_frame = None
        self.play_button.configure(text='Pause' if self.playing else 'Play')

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
                self.play_button.configure(text='Play')
            self.position = max(0, min(len(self.points) - 1, bisect.bisect_right(self.point_times, self.play_seconds) - 1))
            if not self.dragging:
                self.slider_var.set(self.play_seconds)
            self._clock()
            self.show_sample(self.points[self.position])
            self.draw_route()
        self.root.after(50, self.animate)

    def draw_route(self):
        canvas = self.canvas
        canvas.delete('all')
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if not self.points:
            canvas.create_text(w / 2, h / 2, text='Choose a drive to see your route', fill=MUTED, font=('Segoe UI', 11))
            return
        if self.map_image and self.map_bounds:
            if self.map_cache is None or self.map_cache[0] != (w, h):
                factor = max(1, math.ceil(self.map_image.width() / max(w, 1)), math.ceil(self.map_image.height() / max(h, 1)))
                image = self.map_image.subsample(factor, factor)
                self.map_cache = ((w, h), image)
            image = self.map_cache[1]
            left, top = (w-image.width())/2, (h-image.height())/2
            canvas.create_image(left, top, image=image, anchor='nw')
            if self.route_cache is None or self.route_cache[0] != (w, h):
                x1, x2, z1, z2 = self.map_bounds
                mapped = [(left + (p['x']-x1)/(x2-x1)*image.width(), top + (p['z']-z1)/(z2-z1)*image.height()) for p in self.points]
                self.route_cache = ((w, h), mapped)
        elif self.route_cache is None or self.route_cache[0] != (w, h):
            self.route_cache = ((w, h), project_route(self.points, w, h))
        path = self.route_cache[1]
        if not path:
            return
        def line(segment, color, width):
            if len(segment) >= 2:
                canvas.create_line(*[value for point in segment for value in point], fill=color,
                                   width=width, capstyle='round', joinstyle='round')
        # Downsample drawing while retaining the full replay data.
        stride = max(1, len(path) // 1500)
        line(path[::stride] + ([path[-1]] if (len(path) - 1) % stride else []), '#50675a', 2)
        visited = path[:self.position + 1]
        line(visited[::stride] + ([visited[-1]] if visited and (len(visited) - 1) % stride else []), ACCENT, 3)
        x, y = path[min(self.position, len(path) - 1)]
        canvas.create_oval(x - 5, y - 5, x + 5, y + 5, fill=ACCENT, outline=PANEL, width=2)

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
