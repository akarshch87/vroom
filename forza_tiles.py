"""Draw the public FH6 Japan basemap on demand, without bundling map artwork."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import math
from urllib.error import URLError
from urllib.request import Request, urlopen

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None


TILE_URL = 'https://tiles.mapgenie.io/games/forza-horizon-6/one/default-v2/{zoom}/{row}/{column}.jpg'
TILE_SIZE = 256
WORLD_A, PIXEL_A = (-119.49154, 3888.595), (2089486, 2087415)
WORLD_B, PIXEL_B = (-7104.7695, -1863.08), (2086885, 2089556)


def world_pixel(x, z):
    """Convert game X/Z to the public Japan tile grid at zoom 14."""
    return tuple(pixel + (value - start) * (end_px - pixel) / (end - start)
                 for value, start, end, pixel, end_px in zip((x, z), WORLD_A, WORLD_B, PIXEL_A, PIXEL_B))


def tile_view(points, width, height):
    world = [world_pixel(point['x'], point['z']) for point in points]
    if not world or min(width, height) < 40 or not all(math.isfinite(v) for pair in world for v in pair):
        return [], []
    xs, ys = zip(*world)
    low_x, high_x, low_y, high_y = min(xs), max(xs), min(ys), max(ys)
    fit = min((width - 36) / max(high_x - low_x, 100),
              (height - 36) / max(high_y - low_y, 100))
    zoom = min(14, max(9, 14 + int(math.floor(math.log2(fit)))))
    scale = 2 ** (zoom - 14)
    left = round((low_x + high_x) * scale / 2 - width / 2)
    top = round((low_y + high_y) * scale / 2 - height / 2)
    columns = range(max(0, left // TILE_SIZE),
                    min(2 ** zoom, (left + width - 1) // TILE_SIZE + 1))
    rows = range(max(0, top // TILE_SIZE),
                 min(2 ** zoom, (top + height - 1) // TILE_SIZE + 1))
    tiles = [((zoom, row, column), column * TILE_SIZE - left, row * TILE_SIZE - top)
             for row in rows for column in columns]
    return tiles, [(x * scale - left, y * scale - top) for x, y in world]


def download_tile(key):
    zoom, row, column = key
    request = Request(TILE_URL.format(zoom=zoom, row=row, column=column),
                      headers={'User-Agent': 'vroom FH6 Replay', 'Accept': 'image/jpeg'})
    try:
        with urlopen(request, timeout=4) as response:
            data = response.read(350_001)
    except (OSError, URLError):
        return None
    return data if len(data) <= 350_000 and data.startswith(b'\xff\xd8') else None


class ForzaTiles:
    def __init__(self, canvas, status):
        self.canvas = canvas
        self.status = status
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='vroom-map')
        self.cache = {}
        self.images = []
        self.pending = []
        self.job = None

    def cancel(self):
        if self.job is not None:
            self.canvas.after_cancel(self.job)
            self.job = None
        self.images.clear()
        self.pending = []

    def retry(self):
        self.cache = {key: future for key, future in self.cache.items()
                      if not future.cancelled() and (not future.done() or future.result())}

    def show(self, points, width, height):
        if Image is None:
            self.status('Install Pillow for online map')
            return []
        tiles, path = tile_view(points, width, height)
        if not tiles:
            self.status('Route trace')
            return []
        keys = {key for key, _, _ in tiles}
        for key in list(self.cache):
            if key not in keys and self.cache[key].cancel():
                del self.cache[key]
            elif key not in keys and key in self.cache and len(self.cache) > 96 and self.cache[key].done():
                del self.cache[key]
        for key, left, top in tiles:
            if key not in self.cache:
                self.cache[key] = self.pool.submit(download_tile, key)
            self.pending.append((self.cache[key], left, top))
        self.status('Loading FH6 Japan map…')
        self._paint()
        return path

    def _paint(self):
        self.job = None
        remaining = []
        for future, left, top in self.pending:
            if not future.done():
                remaining.append((future, left, top))
                continue
            data = future.result()
            if data:
                try:
                    with Image.open(BytesIO(data)) as tile:
                        if tile.size != (TILE_SIZE, TILE_SIZE):
                            continue
                        photo = ImageTk.PhotoImage(tile, master=self.canvas)
                except (OSError, ValueError):
                    continue
                self.images.append(photo)
                item = self.canvas.create_image(left, top, image=photo, anchor='nw')
                self.canvas.tag_lower(item)
        self.pending = remaining
        if self.pending:
            self.job = self.canvas.after(80, self._paint)
        else:
            self.status('FH6 Japan · MapGenie' if self.images else 'Map offline · route trace')

    def close(self):
        self.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)
