"""Inspect the game telemetry at a selected point in a drive."""
import tkinter as tk
from tkinter import messagebox


def show_details(root, recorder, session_id, elapsed):
    if not session_id:
        messagebox.showinfo('vroom', 'Select a drive first.', parent=root)
        return None
    sample = recorder.telemetry_at(session_id, elapsed)
    if sample is None:
        messagebox.showinfo('vroom', 'Detailed telemetry is available for new recordings.', parent=root)
        return None
    window = tk.Toplevel(root)
    window.title('Drive details')
    window.geometry('500x600')
    frame = tk.Frame(window, bg='#141d1c', padx=18, pady=18)
    frame.pack(fill='both', expand=True)
    tk.Label(frame, text='Drive details', font=('Segoe UI', 16, 'bold'),
             bg='#141d1c', fg='#edf3ed').pack(anchor='w')
    tk.Label(frame, text=f"Sample at {sample['elapsed_seconds']:.1f} seconds",
             font=('Segoe UI', 10), bg='#141d1c', fg='#bbc9c0').pack(anchor='w', pady=(0, 10))
    scroll = tk.Scrollbar(frame)
    scroll.pack(side='right', fill='y')
    listing = tk.Text(frame, bg='#141d1c', fg='#edf3ed', font=('Segoe UI', 10),
                      relief='flat', wrap='none', yscrollcommand=scroll.set)
    listing.pack(fill='both', expand=True)
    scroll.config(command=listing.yview)
    for key, value in sample.items():
        if key == 'elapsed_seconds':
            continue
        label = key.replace('_', ' ').capitalize()
        formatted = f'{value:.2f}' if isinstance(value, float) else str(value)
        listing.insert('end', f'{label}: {formatted}\n')
    listing.configure(state='disabled')
    return window
