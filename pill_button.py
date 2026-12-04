"""Small rounded Tk button used by the desktop interface."""
import tkinter as tk
from tkinter import font as tkfont


class PillButton(tk.Canvas):
    def __init__(self, parent, text, command, fill, foreground, hover, font=None, **kwargs):
        self._text = text
        self._command = command
        self._fill = fill
        self._foreground = foreground
        self._hover = hover
        self._disabled = False
        self._entered = False
        self._font = font or tkfont.Font(root=parent, family='Segoe UI', size=-14, weight='bold')
        self._padding = 32
        super().__init__(parent, height=42, width=self._font.measure(text) + self._padding,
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
            self.focus_set()
            self._command()
        return 'break'

    def configure(self, cnf=None, **kwargs):
        options = dict(cnf or {})
        options.update(kwargs)
        if not options:
            return super().configure()
        old = self._text, self._fill, self._hover, self._disabled
        self._text = options.pop('text', self._text)
        self._fill = options.pop('bg', self._fill)
        self._hover = options.pop('hover', self._hover)
        if 'state' in options:
            self._disabled = options.pop('state') == 'disabled'
        if old[0] != self._text:
            options['width'] = self._font.measure(self._text) + self._padding
        if old[3] != self._disabled:
            options.update(cursor='' if self._disabled else 'hand2', takefocus=not self._disabled)
        if options:
            super().configure(**options)
        if old != (self._text, self._fill, self._hover, self._disabled):
            self._draw()

    config = configure

    def resize(self, scale):
        self._padding = round(32 * scale)
        super().configure(height=round(42 * scale),
                          width=self._font.measure(self._text) + self._padding)
        self._draw()

    def _draw(self):
        if not self.winfo_exists():
            return
        self.delete('all')
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        color = '#242938' if self._disabled else self._hover if self._entered else self._fill
        focused = self.focus_get() == self and not self._disabled
        if focused:
            self._pill(w, h, 1, '#beccff')
        self._pill(w, h, 3 if focused else 1, color)
        self.create_text(w/2, h/2, text=self._text, font=self._font,
                         fill='#8992aa' if self._disabled else self._foreground)

    def _pill(self, w, h, inset, color):
        if w <= 2 * inset or h <= 2 * inset:
            return
        radius = min(w, h) / 2 - inset
        left, right = inset + radius, w - inset - radius
        self.create_rectangle(left, inset, right, h - inset, fill=color, outline='')
        self.create_oval(inset, inset, left + radius, h - inset, fill=color, outline='')
        self.create_oval(right - radius, inset, w - inset, h - inset, fill=color, outline='')
