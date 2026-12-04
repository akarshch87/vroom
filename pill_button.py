"""Small rounded Tk button used by the desktop interface."""
import tkinter as tk
from tkinter import font as tkfont


class PillButton(tk.Canvas):
    def __init__(self, parent, text, command, fill, foreground, hover, **kwargs):
        self._text = text
        self._command = command
        self._fill = fill
        self._foreground = foreground
        self._hover = hover
        self._disabled = False
        self._entered = False
        self._font = tkfont.Font(family='Segoe UI', size=10, weight='bold')
        self._padx, self._pady = 18, 10
        super().__init__(parent, height=42, width=max(90, self._font.measure(text) + 36),
                         bg=parent.cget('bg'), highlightthickness=0, bd=0, cursor='hand2',
                         takefocus=True, **kwargs)
        self.bind('<Configure>', lambda event: self._draw())
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<Button-1>', self._invoke)
        self.bind('<space>', self._invoke)
        self.bind('<Return>', self._invoke)
        self.bind('<FocusIn>', lambda event: self._draw())
        self.bind('<FocusOut>', lambda event: self._draw())

    def _on_enter(self, event):
        self._entered = True
        self._draw()

    def _on_leave(self, event):
        self._entered = False
        self._draw()

    def _invoke(self, event=None):
        if not self._disabled:
            self._command()
        return 'break'

    def configure(self, cnf=None, **kwargs):
        options = dict(cnf or {})
        options.update(kwargs)
        if 'text' in options: self._text = options.pop('text')
        if 'bg' in options: self._fill = options.pop('bg')
        if 'state' in options: self._disabled = options.pop('state') == 'disabled'
        if 'padx' in options: self._padx = int(options.pop('padx'))
        if 'pady' in options: self._pady = int(options.pop('pady'))
        result = super().configure(**options)
        super().configure(width=max(65, self._font.measure(self._text) + 2*self._padx),
                          height=max(32, self._font.metrics('linespace') + 2*self._pady))
        self._draw()
        return result

    config = configure

    def _draw(self):
        if not self.winfo_exists(): return
        self.delete('all')
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        radius = max(1, min(h / 2, w / 2) - 1)
        color = '#26332e' if self._disabled else self._hover if self._entered else self._fill
        self.create_rectangle(radius, 1, w-radius, h-1, fill=color, outline=color)
        self.create_oval(1, 1, 2*radius+1, h-1, fill=color, outline=color)
        self.create_oval(w-2*radius-1, 1, w-1, h-1, fill=color, outline=color)
        self.create_text(w/2, h/2, text=self._text, font=self._font,
                         fill='#788b80' if self._disabled else self._foreground)
