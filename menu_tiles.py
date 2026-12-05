"""Rounded menu surfaces and scrollable selection cards for vroom."""
from dataclasses import dataclass
import math
import tkinter as tk
from tkinter import ttk


CREAM = '#f5f0e1'
PALE = '#e8ebdf'
INK = '#1b2330'
MUTED = '#526366'
ACTIVE = '#eadffc'
VIOLET = '#6639b3'

_CORNER = tuple((math.cos(i * math.pi / 24) ** 0.62,
                 math.sin(i * math.pi / 24) ** 0.62) for i in range(13))


def squircle(canvas, x0, y0, x1, y1, radius, **options):
    """Draw a softly squared rectangle with straight edges between corners."""
    r = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
    if r <= 0:
        return None
    points = []
    for x, y, rotate in ((x1-r, y1-r, 0), (x0+r, y1-r, 1),
                         (x0+r, y0+r, 2), (x1-r, y0+r, 3)):
        for dx, dy in _CORNER:
            px, py = ((dx, dy), (-dy, dx), (-dx, -dy), (dy, -dx))[rotate]
            points.extend((x + px*r, y + py*r))
    return canvas.create_polygon(points, **options)


class Card(tk.Frame):
    def __init__(self, parent, fill=CREAM, padding=12, radius=19, **kwargs):
        backdrop = parent.cget('bg')
        super().__init__(parent, bg=backdrop, **kwargs)
        self.fill, self.padding, self.radius = fill, padding, radius
        self.paper = tk.Canvas(self, bg=backdrop, highlightthickness=0)
        self.paper.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill='both', expand=True, padx=padding, pady=padding)
        self.scale = 1.0
        self.paper.bind('<Configure>', lambda event: self.draw())

    def resize(self, scale):
        self.scale = scale
        inset = round(self.padding * scale)
        self.body.pack_configure(padx=inset, pady=inset)
        self.draw()

    def draw(self):
        self.paper.delete('all')
        squircle(self.paper, 0, 0, self.paper.winfo_width(), self.paper.winfo_height(),
                 self.radius * self.scale, fill=self.fill, outline='')


@dataclass(frozen=True)
class Entry:
    key: str
    title: str
    detail: str
    value: str
    favorite: bool = False


class TileGrid(tk.Frame):
    def __init__(self, parent, select, title_font, detail_font, columns=1):
        super().__init__(parent, bg=parent.cget('bg'))
        self.select = select
        self.title_font, self.detail_font = title_font, detail_font
        self.max_columns = columns
        self.entries = []
        self.active = None
        self.scale = 1.0
        self.viewport = tk.Canvas(self, bg=self.cget('bg'), bd=0, width=1, height=1,
                                  highlightthickness=0, takefocus=True)
        self.scrollbar = ttk.Scrollbar(self, command=self.viewport.yview,
                                       style='Vroom.Vertical.TScrollbar')
        self.scrollbar.pack(side='right', fill='y', padx=(5, 0))
        self.viewport.pack(side='left', fill='both', expand=True)
        self.viewport.configure(yscrollcommand=self._scrolled)
        self.viewport.bind('<Configure>', lambda event: self._layout())
        self.viewport.bind('<MouseWheel>', self._wheel)
        self.viewport.bind('<Button-1>', self._click)
        for key in ('Up', 'Down', 'Left', 'Right', 'Home', 'End'):
            self.viewport.bind(f'<{key}>', self._navigate)

    def resize(self, scale):
        self.scale = scale
        self._layout()

    def populate(self, entries, active=None, empty=''):
        self.entries, self.active, self.empty = entries, active, empty
        self._layout()
        self._reveal()

    def _geometry(self):
        width = max(1, self.viewport.winfo_width())
        gap = round(7 * self.scale)
        columns = max(1, min(self.max_columns, width // round(196 * self.scale)))
        height = round((60 if self.max_columns == 1 else 83) * self.scale)
        return columns, (width - gap * (columns - 1)) / columns, height, gap

    def _layout(self):
        columns, _, height, gap = self._geometry()
        total = math.ceil(len(self.entries) / columns) * (height + gap)
        self.viewport.configure(scrollregion=(0, 0, self.viewport.winfo_width(), total),
                                yscrollincrement=round((height + gap) / 2))
        self._draw()

    def _scrolled(self, first, last):
        self.scrollbar.set(first, last)
        self._draw()

    def _fit(self, text, font, width):
        if font.measure(text) <= width:
            return text
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if font.measure(text[:middle] + '…') <= width:
                low = middle
            else:
                high = middle - 1
        return text[:low].rstrip() + '…'

    def _draw(self):
        view = self.viewport
        view.delete('all')
        if not self.entries:
            view.create_text(4, 12, text=getattr(self, 'empty', ''), font=self.detail_font,
                             anchor='nw', fill=MUTED)
            return
        columns, width, height, gap = self._geometry()
        start = max(0, int(view.canvasy(0)) // (height + gap) * columns)
        count = (math.ceil(view.winfo_height() / (height + gap)) + 2) * columns
        margin = round(12 * self.scale)
        for index in range(start, min(len(self.entries), start + count)):
            entry = self.entries[index]
            row, column = divmod(index, columns)
            x, y = column * (width + gap), row * (height + gap)
            selected = entry.key == self.active
            squircle(view, x + 1, y + 1, x + width - 2, y + height - 1, 13 * self.scale,
                     fill=ACTIVE if selected else PALE, outline=VIOLET if selected else '',
                     width=max(1, self.scale * 2))
            title = ('★  ' if entry.favorite else '') + entry.title
            view.create_text(x + margin, y + (height * 0.34 if self.max_columns == 1 else height * 0.29),
                             text=self._fit(title, self.title_font, width - 2 * margin),
                             font=self.title_font, anchor='w', fill=INK)
            value_width = self.detail_font.measure(entry.value) + margin
            view.create_text(x + margin, y + height * 0.70,
                             text=self._fit(entry.detail, self.detail_font, width - 2 * margin - value_width),
                             font=self.detail_font, anchor='w', fill=MUTED)
            view.create_text(x + width - margin, y + height * 0.70, text=entry.value,
                             font=self.detail_font, anchor='e', fill=VIOLET if selected else MUTED)

    def _wheel(self, event):
        if event.delta:
            self.viewport.yview_scroll(-int(math.copysign(1, event.delta)), 'units')
        return 'break'

    def _click(self, event):
        columns, width, height, gap = self._geometry()
        row, offset = divmod(int(self.viewport.canvasy(event.y)), height + gap)
        column = int(event.x / (width + gap))
        index = row * columns + column
        if offset < height and 0 <= column < columns and 0 <= index < len(self.entries):
            self.viewport.focus_set()
            self._select(index)

    def _navigate(self, event):
        if self.entries:
            columns = self._geometry()[0]
            index = self._index()
            steps = {'Up': -columns, 'Down': columns, 'Left': -1, 'Right': 1}
            if event.keysym in steps:
                index += steps[event.keysym]
            else:
                index = 0 if event.keysym == 'Home' else len(self.entries) - 1
            self._select(max(0, min(index, len(self.entries) - 1)))
        return 'break'

    def _index(self):
        return next((i for i, entry in enumerate(self.entries) if entry.key == self.active), 0)

    def _reveal(self):
        if not self.entries:
            return
        columns, _, height, gap = self._geometry()
        y = self._index() // columns * (height + gap)
        top, bottom = self.viewport.canvasy(0), self.viewport.canvasy(self.viewport.winfo_height())
        total = math.ceil(len(self.entries) / columns) * (height + gap)
        if y < top:
            self.viewport.yview_moveto(y / total)
        elif y + height > bottom:
            self.viewport.yview_moveto(max(0, y + height - self.viewport.winfo_height() + gap) / total)

    def _select(self, index):
        key = self.entries[index].key
        if key != self.active:
            self.active = key
            self._reveal()
            self._draw()
            self.select(key)
