"""Small windows for exploring a local driving history."""
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from analysis_tools import lap_summary

BG, FG = '#141d1c', '#edf3ed'


def garage_window(root, garage):
    window = tk.Toplevel(root)
    window.title('Garage')
    window.geometry('700x430')
    tree = ttk.Treeview(window, columns=('drives', 'miles', 'speed'), show='tree headings')
    tree.heading('#0', text='Car')
    for key, label in (('drives', 'Drives'), ('miles', 'Miles'), ('speed', 'Top speed')):
        tree.heading(key, text=label)
        tree.column(key, width=90)
    tree.pack(fill='both', expand=True, padx=12, pady=12)
    def reload():
        tree.delete(*tree.get_children())
        for car in garage.summary():
            tree.insert('', 'end', iid=str(car['car_ordinal']), text=car['name'],
                        values=(car['drives'], f"{car['distance_miles']:.1f}", f"{car['max_speed_mph']:.0f} mph"))
    def rename():
        selected = tree.selection()
        if not selected:
            return
        ordinal = int(selected[0])
        name = simpledialog.askstring('Car name', 'Name', initialvalue=tree.item(selected[0], 'text'), parent=window)
        if name is not None:
            garage.rename(ordinal, name)
            reload()
    ttk.Button(window, text='Name selected car', command=rename).pack(pady=(0, 12))
    reload()
    return window


def race_window(root, recorder, session_id):
    if not session_id:
        messagebox.showinfo('vroom', 'Select a drive first.', parent=root)
        return None
    samples = recorder.telemetry_samples(session_id)
    window = tk.Toplevel(root)
    window.title('Lap history')
    window.geometry('550x360')
    tree = ttk.Treeview(window, columns=('lap', 'time', 'speed', 'start'), show='headings')
    for key, label in (('lap', 'Game lap'), ('time', 'Game best lap'), ('speed', 'Top speed'), ('start', 'Start in drive')):
        tree.heading(key, text=label)
        tree.column(key, width=120)
    tree.pack(fill='both', expand=True, padx=12, pady=12)
    for lap in lap_summary(samples):
        best = f"{lap['best_lap_s']:.2f} s" if lap['best_lap_s'] is not None else 'Unavailable'
        tree.insert('', 'end', values=(lap['lap'], best, f"{lap['max_speed_mph']:.0f} mph", f"{lap['start']:.1f} s"))
    ttk.Label(window, text='Game best lap is a running value, not necessarily this lap’s time.').pack(pady=(0, 12))
    return window


def speed_chart(root, points):
    if not points:
        messagebox.showinfo('vroom', 'Select a drive with telemetry first.', parent=root)
        return None
    window = tk.Toplevel(root)
    window.title('Speed history')
    canvas = tk.Canvas(window, width=800, height=300, bg=BG, highlightthickness=0)
    canvas.pack(fill='both', expand=True)
    def draw(event=None):
        canvas.delete('all')
        w, h = max(canvas.winfo_width(), 2), max(canvas.winfo_height(), 2)
        end = max(points[-1]['elapsed_seconds'], 0.01)
        maximum = max(max(p['speed_mph'] for p in points), 1)
        stride = max(1, len(points)//1500)
        sampled = points[::stride]
        if sampled[-1] is not points[-1]: sampled.append(points[-1])
        coords = [v for p in sampled for v in (35 + (w-55)*p['elapsed_seconds']/end, h-30-(h-55)*p['speed_mph']/maximum)]
        if len(coords) >= 4: canvas.create_line(*coords, fill='#c9ed78', width=2)
        canvas.create_text(8, 8, anchor='nw', text=f'{maximum:.0f} mph', fill=FG)
        canvas.create_text(w-10, h-8, anchor='se', text=f'{end/60:.1f} min', fill=FG)
    canvas.bind('<Configure>', draw)
    return window


def demo_window(root):
    """Preview a synthetic route without creating or altering saved drives."""
    import math
    window = tk.Toplevel(root)
    window.title('Demo')
    canvas = tk.Canvas(window, width=600, height=340, bg=BG, highlightthickness=0)
    canvas.pack(fill='both', expand=True)
    label = ttk.Label(window, text='Demo data')
    label.pack(pady=8)
    frame = [0]
    def tick():
        if not window.winfo_exists():
            return
        frame[0] += 1
        angle = frame[0] / 30
        w, h = canvas.winfo_width(), canvas.winfo_height()
        rx, ry = max(w * .32, 1), max(h * .32, 1)
        cx, cy = w / 2, h / 2
        canvas.delete('all')
        canvas.create_oval(cx-rx, cy-ry, cx+rx, cy+ry, outline='#50675a', width=3)
        x, y = cx + rx * math.cos(angle), cy + ry * math.sin(angle)
        canvas.create_oval(x-6, y-6, x+6, y+6, fill='#c9ed78', outline='')
        label.configure(text=f'Demo data  •  {80 + 20*math.sin(angle):.0f} mph')
        window.after(50, tick)
    tick()
    return window


def dashboard_window(root, recorder):
    window = tk.Toplevel(root)
    window.title('Live dashboard')
    window.configure(bg=BG)
    speed = tk.Label(window, text='-- mph', bg=BG, fg='#c9ed78', font=('Segoe UI', 34, 'bold'))
    speed.pack(padx=40, pady=(30, 10))
    details = tk.Label(window, text='Waiting for game', bg=BG, fg=FG, font=('Segoe UI', 14))
    details.pack(padx=40, pady=(0, 30))
    def update():
        if not window.winfo_exists(): return
        point = recorder.status().get('latest')
        if point:
            speed.configure(text=f"{point['speed_mph']:.0f} mph")
            details.configure(text=f"Gear {point['gear']}   •   {point.get('rpm', 0):.0f} rpm\nThrottle {100*point['throttle']/255:.0f}%   •   Brake {100*point['brake']/255:.0f}%")
        else:
            speed.configure(text='-- mph')
            details.configure(text='Waiting for game')
        window.after(250, update)
    update()
    return window


def compare_window(root, recorder):
    sessions = recorder.sessions()
    if len(sessions) < 2:
        messagebox.showinfo('vroom', 'Record at least two drives to compare.', parent=root)
        return None
    window = tk.Toplevel(root)
    window.title('Compare drives')
    window.geometry('700x300')
    labels = [s['started_at'][:19].replace('T', ' ') + '  ' + s['id'][:6] for s in sessions]
    pickers = []
    for index in (0, 1):
        picker = ttk.Combobox(window, values=labels, state='readonly', width=36)
        picker.current(index)
        picker.pack(padx=16, pady=8)
        pickers.append(picker)
    result = ttk.Label(window, justify='left')
    result.pack(padx=16, pady=8)
    def update(event=None):
        a, b = (sessions[p.current()] for p in pickers)
        result.configure(text=('                    Drive 1        Drive 2\n'
            f"Distance     {a['distance_miles']:.1f} mi          {b['distance_miles']:.1f} mi\n"
            f"Time            {a['duration_seconds']:.0f} s             {b['duration_seconds']:.0f} s\n"
            f"Top speed   {a['max_speed_mph']:.0f} mph        {b['max_speed_mph']:.0f} mph\n\n"
            'These drives may not be on the same route.'))
    for picker in pickers: picker.bind('<<ComboboxSelected>>', update)
    update()
    return window
