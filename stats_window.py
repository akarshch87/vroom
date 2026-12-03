"""Lifetime summary of drives recorded locally by vroom."""
import tkinter as tk


def show_stats(root, recorder):
    sessions = recorder.sessions()
    window = tk.Toplevel(root)
    window.title('Lifetime stats')
    window.configure(bg='#141d1c')
    window.minsize(380, 300)
    body = tk.Frame(window, bg='#141d1c', padx=24, pady=22)
    body.pack(fill='both', expand=True)
    tk.Label(body, text='Lifetime stats', font=('Segoe UI', 18, 'bold'),
             bg='#141d1c', fg='#edf3ed').pack(anchor='w', pady=(0, 14))
    duration = int(sum(s['duration_seconds'] for s in sessions))
    distance = sum(s['distance_miles'] for s in sessions)
    top_speed = max((s['max_speed_mph'] for s in sessions), default=0)
    entries = (
        ('Drives', str(len(sessions))),
        ('Driving time', f'{duration // 3600}h {(duration % 3600) // 60:02}m'),
        ('Estimated distance', f'{distance:,.1f} mi'),
        ('Top speed', f'{top_speed:.0f} mph'),
    )
    for label, value in entries:
        row = tk.Frame(body, bg='#141d1c')
        row.pack(fill='x', pady=5)
        tk.Label(row, text=label, font=('Segoe UI', 11), bg='#141d1c',
                 fg='#bbc9c0').pack(side='left')
        tk.Label(row, text=value, font=('Segoe UI', 11, 'bold'), bg='#141d1c',
                 fg='#edf3ed').pack(side='right')
    tk.Label(body, text='Based on drives recorded by vroom', font=('Segoe UI', 9),
             bg='#141d1c', fg='#bbc9c0').pack(anchor='w', pady=(18, 0))
    return window
