"""A compact rounded statistic tile."""
import tkinter as tk

from menu_tiles import INK, MUTED, PALE, squircle


class StatBubble(tk.Canvas):
    def __init__(self, parent, label, value, label_font, value_font, fill=PALE):
        super().__init__(parent, width=1, height=74, highlightthickness=0, bd=0, bg=parent.cget('bg'))
        self.label, self.value = label, value
        self.label_font, self.value_font = label_font, value_font
        self.fill = fill
        self.bind('<Configure>', lambda event: self.draw())
        self.value.trace_add('write', lambda *args: self.draw())

    def draw(self):
        if not self.winfo_exists():
            return
        self.delete('all')
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        squircle(self, 0, 0, w - 1, h - 1, h * 0.22, fill=self.fill, outline='')
        self.create_text(w / 2, h * 0.17, anchor='n', text=self.label,
                         fill=MUTED, font=self.label_font)
        self.create_text(w / 2, h * 0.44, anchor='n', text=self.value.get(),
                         fill=INK, font=self.value_font)
