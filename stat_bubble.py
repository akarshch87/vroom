"""A compact rounded statistic tile."""
import tkinter as tk


class StatBubble(tk.Canvas):
    def __init__(self, parent, label, value):
        super().__init__(parent, height=82, highlightthickness=0, bd=0, bg=parent.cget('bg'))
        self.label, self.value = label, value
        self.bind('<Configure>', lambda event: self.draw())
        self.value.trace_add('write', lambda *args: self.draw())

    def draw(self):
        if not self.winfo_exists(): return
        self.delete('all')
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        r = min(18, w / 2, h / 2)
        c = '#222f2e'
        self.create_rectangle(r, 0, w-r, h, fill=c, outline=c)
        self.create_rectangle(0, r, w, h-r, fill=c, outline=c)
        for x in (0, w-2*r):
            for y in (0, h-2*r):
                self.create_oval(x, y, x+2*r, y+2*r, fill=c, outline=c)
        self.create_text(16, 17, anchor='nw', text=self.label, fill='#aabbb3', font=('Segoe UI', 9))
        self.create_text(16, 39, anchor='nw', text=self.value.get(), fill='#f1f6f3', font=('Segoe UI', 16, 'bold'))
