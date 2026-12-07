"""Interactive replay gauges driven by the recorded sample at the playhead."""
from dataclasses import dataclass
import math
import tkinter as tk

from menu_tiles import ACTIVE, INK, MUTED, PALE, VIOLET, squircle


@dataclass(frozen=True)
class Gauge:
    label: str
    unit: str
    limit: int = 0
    precision: int = 0
    color: str = '#168279'

    def text(self, value):
        if value is None:
            return '—'
        return f'{value:,.{self.precision}f}{self.unit}'


GAUGES = {
    'speed_mph': Gauge('Speed', ' mph', 220),
    'gear': Gauge('Gear', ''),
    'rpm': Gauge('Engine speed', ' rpm', 10000, color=VIOLET),
    'throttle': Gauge('Throttle', '%', 100),
    'brake': Gauge('Brake', '%', 100, color='#ce4963'),
    'steering': Gauge('Steering', '%', 100, color=VIOLET),
    'clutch': Gauge('Clutch', '%', 100),
    'handbrake': Gauge('Handbrake', '%', 100, color='#ce4963'),
    'power_hp': Gauge('Power', ' hp', 1200, color='#b6336c'),
    'torque_nm': Gauge('Torque', ' Nm', 1200),
    'boost_psi': Gauge('Boost', ' psi', 40, 1, VIOLET),
    'lateral_g': Gauge('Lateral G', ' g', 4, 2, VIOLET),
    'forward_g': Gauge('Longitudinal G', ' g', 4, 2),
    'slip': Gauge('Peak tire slip', '', 3, 2, '#ce4963'),
}
PAGES = {
    'Driving': ('speed_mph', 'gear', 'rpm', 'throttle', 'brake'),
    'Inputs': ('steering', 'throttle', 'brake', 'clutch', 'handbrake'),
    'Engine': ('rpm', 'power_hp', 'torque_nm', 'boost_psi'),
    'Grip': ('lateral_g', 'forward_g', 'slip'),
}
WHEELS = ('front_left', 'front_right', 'rear_left', 'rear_right')
SLIP_FIELDS = tuple(f'tire_combined_slip_{wheel}' for wheel in WHEELS)
PACKET_FIELDS = ('elapsed_seconds', 'rpm', 'rpm_max', 'power_w', 'torque_nm', 'boost_psi',
                 'steering', 'clutch', 'handbrake', 'best_lap_s',
                 'acceleration_x_mps2', 'acceleration_z_mps2') + SLIP_FIELDS


def slip_color(value):
    slip = abs(value) if value is not None and math.isfinite(value) else 0
    low, mid, high = (38, 52, 73), (103, 53, 87), (179, 38, 97)
    first, last, weight = (low, mid, slip / .65) if slip <= .65 else (mid, high, min(1, (slip - .65) / .85))
    return '#' + ''.join(f'{round(a + (b - a) * weight):02x}' for a, b in zip(first, last))


def gauge_readings(point, packet=None):
    if not point:
        return {}
    readings = dict(packet or {})
    readings.update({key: point[key] for key in ('speed_mph', 'gear', 'throttle', 'brake')})
    for key in ('throttle', 'brake', 'clutch', 'handbrake', 'steering'):
        if key in readings:
            limit = 127 if key == 'steering' else 255
            readings[key] = max(-100, min(100, 100 * readings[key] / limit))
    if 'power_w' in readings:
        readings['power_hp'] = readings['power_w'] / 745.699872
    if 'acceleration_x_mps2' in readings:
        readings['lateral_g'] = readings['acceleration_x_mps2'] / 9.80665
        readings['forward_g'] = readings['acceleration_z_mps2'] / 9.80665
    slips = [abs(readings[key]) for key in SLIP_FIELDS if key in readings]
    if slips:
        readings['slip'] = max(slips)
    return readings


class TelemetryPanel(tk.Canvas):
    def __init__(self, parent, select_channel, caption_font, value_font):
        super().__init__(parent, bg=parent.cget('bg'), height=68, width=1,
                         bd=0, highlightthickness=0, takefocus=True, cursor='hand2')
        self.select_channel = select_channel
        self.caption_font, self.value_font = caption_font, value_font
        self.page, self.channel = 'Driving', 'speed_mph'
        self.readings = {}
        self.scale = 1.0
        self.bind('<Configure>', lambda event: self.draw())
        self.bind('<Button-1>', self._click)
        self.bind('<Left>', lambda event: self._cycle(-1))
        self.bind('<Right>', lambda event: self._cycle(1))

    def resize(self, scale):
        self.scale = scale
        self.configure(height=round(68 * scale))
        self.draw()

    def set_page(self, page):
        self.page = page
        if self.channel not in PAGES[page]:
            self._choose(PAGES[page][0])
        else:
            self.draw()

    def update_readings(self, readings):
        if readings != self.readings:
            self.readings = readings
            self.draw()

    def _choose(self, channel):
        self.channel = channel
        self.select_channel(channel)
        self.draw()

    def _click(self, event):
        keys = PAGES[self.page]
        self.focus_set()
        index = min(len(keys) - 1, int(event.x * len(keys) / max(1, self.winfo_width())))
        self._choose(keys[max(0, index)])

    def _cycle(self, delta):
        keys = PAGES[self.page]
        self._choose(keys[(keys.index(self.channel) + delta) % len(keys)])
        return 'break'

    def draw(self):
        self.delete('all')
        keys = PAGES[self.page]
        width = self.winfo_width() / len(keys)
        height = self.winfo_height()
        if width < 30 or height < 30:
            return
        p = 10 * self.scale
        for index, key in enumerate(keys):
            metric, value = GAUGES[key], self.readings.get(key)
            x = width * index
            selected = key == self.channel
            right = x + width - 7 * self.scale
            fill = slip_color(value) if key == 'slip' else ACTIVE if selected else PALE
            squircle(self, x + 1, 1, right, height - 2, 13 * self.scale,
                     fill=fill, outline=VIOLET if selected else '')
            center = (x + right) / 2
            if key == 'slip':
                self.create_text(right - p, p, text=metric.text(value), anchor='ne', fill='#ffffff', font=self.value_font)
                self.create_text(x + p, height * .78, text=metric.label, anchor='w', fill='#f6e8f1', font=self.caption_font)
                continue
            self.create_text(center, height * 0.24, text=metric.label, fill=MUTED,
                             font=self.caption_font)
            display = metric.text(value)
            if self.value_font.measure(display) > right - x - p:
                display = display.strip().replace(' rpm', '').replace(' mph', '')
            self.create_text(center, height * 0.55, text=display, fill=INK, font=self.value_font)
            if value is not None and metric.limit:
                limit = self.readings.get('rpm_max') or metric.limit if key == 'rpm' else metric.limit
                ratio = max(-1, min(1, value / limit)) if limit > 0 and math.isfinite(value) else 0
                left, edge, y = x + p, right - p, height * 0.82
                self.create_line(left, y, edge, y, fill='#b6c7ba', width=3 * self.scale,
                                 capstyle='round')
                start = center if key == 'steering' else left
                finish = start + (edge - start) * (ratio if key == 'steering' else max(0, ratio))
                self.create_line(start, y, finish, y, fill=metric.color, width=3 * self.scale,
                                 capstyle='round')


class LiveCockpit(tk.Canvas):
    def __init__(self, parent, app):
        super().__init__(parent, bg=parent.cget('bg'), width=1, height=round(230*app.ui_scale),
                         bd=0, highlightthickness=0)
        self.app = app
        self.trail = []
        self.last_stamp = None
        self.readings = {}
        self.delta = None
        self.bind('<Configure>', lambda event: self.draw())

    def update_data(self, readings, stamp, delta):
        if stamp != self.last_stamp and 'lateral_g' in readings:
            self.trail = [*self.trail[-23:], (readings['lateral_g'], readings['forward_g'])]
        self.last_stamp = stamp
        self.readings, self.delta = readings, delta
        self.draw()

    def draw(self):
        self.delete('all')
        w, h = self.winfo_width(), self.winfo_height()
        s = self.app.ui_scale
        if w < 80 or h < 40:
            return
        dark, light, mint, pink = '#1a3339', '#f5f0e1', '#82ebca', '#ff91b0'
        center = w / 2
        squircle(self, 0, 1, center - 5, h - 1, 17*s, fill=dark, outline='')
        squircle(self, center + 5, 1, w - 1, h - 1, 17*s, fill=dark, outline='')
        cx, cy = center * 0.5, h * .43
        radius = min(w * .17, h * .31)
        bounds = (cx-radius, cy-radius, cx+radius, cy+radius)
        self.create_arc(bounds, start=225, extent=-270, style='arc', outline='#4a686b', width=7*s)
        rpm = self.readings.get('rpm')
        ratio = max(0, min(1, (rpm or 0) / max(100, self.readings.get('rpm_max') or 10000)))
        self.create_arc(bounds, start=225, extent=-270*ratio, style='arc',
                        outline=pink if ratio > .88 else mint, width=7*s)
        speed = self.readings.get('speed_mph')
        gear = self.readings.get('gear')
        self.create_text(cx, cy, text='—' if speed is None else f'{speed:.0f}', fill=light,
                         font=self.app._font(42, True, True))
        self.create_text(cx, cy + 33*s, text='MPH', fill=mint, font=self.app._font(12, True))
        self.create_text(cx, cy + 57*s, text=f'Gear {gear}  ·  {rpm:,.0f} rpm' if rpm is not None else 'Waiting for Forza',
                         fill=light, font=self.app._font(13))
        for index in range(10):
            x = cx - 59*s + index * 12*s
            self.create_rectangle(x, h-30*s, x+8*s, h-25*s, outline='',
                                  fill=(pink if index > 7 else mint) if ratio*10 > index else '#4a686b')

        gx, gy = center * 1.5, h * .48
        radius = min(w * .15, h * .28)
        self.create_text(gx, 16*s, text='Grip', fill=light, anchor='n', font=self.app._font(15, True))
        self.create_oval(gx-radius, gy-radius, gx+radius, gy+radius, outline='#749194', width=s)
        self.create_line(gx-radius, gy, gx+radius, gy, fill='#4a686b')
        self.create_line(gx, gy-radius, gx, gy+radius, fill='#4a686b')
        if self.readings and self.trail:
            for index, (x, y) in enumerate(self.trail):
                magnitude = max(4, math.hypot(x, y))
                px, py = gx+x*radius/magnitude, gy-y*radius/magnitude
                r = (4 if index == len(self.trail)-1 else 2) * s
                self.create_oval(px-r, py-r, px+r, py+r, outline='', fill=mint if r > 2*s else '#619b96')
            x, y = self.trail[-1]
            self.create_text(gx, gy+radius+15*s, text=f'{math.hypot(x, y):.2f} g', fill=light,
                             font=self.app._font(14, True))
        if self.delta is not None:
            self.create_text(gx, h-25*s, text=f'Best lap {self.delta:+.2f}s',
                             fill=mint if self.delta <= 0 else pink, font=self.app._font(14, True))
