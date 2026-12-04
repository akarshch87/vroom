"""A compact rounded statistic tile."""
import tkinter as tk


class StatBubble(tk.Canvas):
    def __init__(self, parent, label, value, label_font, value_font):
        super().__init__(parent, width=1, height=74, highlightthickness=0, bd=0, bg=parent.cget('bg'))
        self.label, self.value = label, value
        self.label_font, self.value_font = label_font, value_font
        self.bind('<Configure>', lambda event: self.draw())
        self.value.trace_add('write', lambda *args: self.draw())

    def draw(self):
        if not self.winfo_exists():
            return
        self.delete('all')
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        r = min(w / 2, h / 5)
        c = '#252b3b'
        self.create_rectangle(r, 0, w-r, h, fill=c, outline='')
        self.create_rectangle(0, r, w, h-r, fill=c, outline='')
        for x in (0, w-2*r):
            for y in (0, h-2*r):
                self.create_oval(x, y, x+2*r, y+2*r, fill=c, outline='')
        self.create_text(w / 2, h * 0.17, anchor='n', text=self.label,
                         fill='#a8b0c6', font=self.label_font)
        self.create_text(w / 2, h * 0.44, anchor='n', text=self.value.get(),
                         fill='#f5f6fc', font=self.value_font)
