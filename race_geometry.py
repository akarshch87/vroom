"""Distance-domain track geometry and direction-aware telemetry alignment."""
from bisect import bisect_left
from collections import defaultdict
from itertools import pairwise
from math import atan2, degrees, floor, hypot, isfinite
from statistics import median

VERSION = 2
STEP = 4.0
CELL = 32.0
GAP = 0.75
# Grid slots differ between entries: "race again" can place the car well ahead of (or behind)
# where the course was first mapped, so the first match may lie this far along the route.
GRID = 150.0
GRID_CLOCK = 12.0


def lerp(a, b, weight):
    return a + (b - a) * weight


def xy(sample):
    return sample['position_x_m'], sample['position_z_m']


def make_route(samples):
    """Resample a completed line every four metres, with light spatial smoothing."""
    coordinates = []
    distances = []
    for sample in samples:
        point = (*xy(sample), sample.get('position_y_m', 0.))
        if not all(isfinite(v) for v in point):
            continue
        if not coordinates:
            coordinates.append(point)
            distances.append(0.)
            continue
        step = hypot(point[0] - coordinates[-1][0], point[1] - coordinates[-1][1])
        if step >= .25:
            coordinates.append(point)
            distances.append(distances[-1] + step)
    if len(coordinates) < 5 or distances[-1] < 75:
        raise ValueError('This recording contains too little route geometry.')
    length = distances[-1]
    step = max(STEP, length / 12000)
    targets = [i * step for i in range(int(length / step) + 1) if i * step < length - .25] + [length]
    route = []
    index = 1
    for target in targets:
        while distances[index] < target:
            index += 1
        weight = (target - distances[index - 1]) / (distances[index] - distances[index - 1])
        route.append(tuple(lerp(a, b, weight) for a, b in zip(coordinates[index - 1], coordinates[index])))
    smooth = [route[0]]
    for index in range(1, len(route) - 1):
        smooth.append(tuple((a + 2 * b + c) / 4 for a, b, c in zip(*route[index - 1:index + 2])))
    smooth.append(route[-1])
    return smooth


def geometry(samples):
    smoothed = make_route(samples)
    route = [(x, z) for x, z, _ in smoothed]
    distance = [0.]
    for (ax, az), (bx, bz) in pairwise(route):
        distance.append(distance[-1] + hypot(bx - ax, bz - az))
    curvature = [0.] * len(route)
    for i in range(2, len(route) - 2):
        ax, az = route[i - 2]
        x, z = route[i]
        bx, bz = route[i + 2]
        ux, uz, vx, vz = x - ax, z - az, bx - x, bz - z
        curvature[i] = degrees(atan2(ux * vz - uz * vx, ux * vx + uz * vz)) / max(.1, (distance[i + 2] - distance[i - 2]) / 2)
    curvature = [median(curvature[max(0, i - 1):i + 2]) for i in range(len(route))]
    bends = []
    index = 2
    while index < len(route) - 2:
        if abs(curvature[index]) < .23:
            index += 1
            continue
        first = index
        sign = 1 if curvature[index] > 0 else -1
        while index < len(route) - 2 and sign * curvature[index] >= .23:
            index += 1
        last = index - 1
        turn = sum(curvature[i] * (distance[i] - distance[i - 1]) for i in range(first, last + 1))
        if abs(turn) >= 12 and distance[last] - distance[first] >= 6:
            apex = max(range(first, last + 1), key=lambda i: abs(curvature[i]))
            bends.append(dict(first=first, last=last, apex=apex, angle=turn, direction=sign))
    for i, bend in enumerate(bends):
        start = max(0, bend['first'] - 3)
        end = min(len(route) - 1, bend['last'] + 3)
        if i:
            start = max(start, (bends[i - 1]['last'] + bend['first']) // 2)
        if i + 1 < len(bends):
            end = min(end, (bend['last'] + bends[i + 1]['first']) // 2)
        neighbors = bends[max(0, i - 1):i] + bends[i + 1:i + 2]
        chicane = any(other['direction'] != bend['direction'] and
                      abs(distance[other['apex']] - distance[bend['apex']]) < 65 for other in neighbors)
        angle = abs(bend['angle'])
        kind = ('Chicane' if chicane else 'Hairpin' if angle >= 125 else 'Sharp turn' if angle >= 65
                else 'Sweeper' if distance[bend['last']] - distance[bend['first']] >= 28 else 'Bend')
        bend.update(start=start, end=end, number=i + 1, kind=kind,
                    apex_region=[max(start, bend['apex'] - 1), min(end, bend['apex'] + 1)])
    sectors = []
    start = 0
    for bend in bends:
        if bend['start'] > start:
            sectors.append(dict(start=start, end=bend['start'], corner=None))
        sectors.append(dict(start=bend['start'], end=bend['end'], corner=bend['number']))
        start = bend['end']
    if start < len(route) - 1:
        sectors.append(dict(start=start, end=len(route) - 1, corner=None))
    return dict(route=route, elevation=[y for _, _, y in smoothed], distance=distance, corners=bends, sectors=sectors)


class TrackMatcher:
    """Project each packet to nearby directed segments with a forward progress window."""
    def __init__(self, track):
        self.route = track['route']
        self.distance = track['distance']
        self.elevation = track['elevation']
        self.grid = defaultdict(list)
        self.segments = []
        for i, ((ax, az), (bx, bz)) in enumerate(pairwise(self.route)):
            dx, dz = bx - ax, bz - az
            length = hypot(dx, dz)
            self.segments.append((ax, az, dx, dz, length))
            if length < .001:
                continue
            for x in range(floor(min(ax, bx) / CELL), floor(max(ax, bx) / CELL) + 1):
                for z in range(floor(min(az, bz) / CELL), floor(max(az, bz) / CELL) + 1):
                    self.grid[x, z].append(i)

    def candidates(self, point):
        x, z = (floor(v / CELL) for v in point)
        return {i for dx in (-1, 0, 1) for dz in (-1, 0, 1) for i in self.grid.get((x + dx, z + dz), ())}

    def match(self, samples):
        matched = []
        progress, missed, last_heading, movement = 0., 0., None, 0.
        previous = xy(samples[0])
        for k, sample in enumerate(samples):
            x, z = xy(sample)
            dx, dz = x - previous[0], z - previous[1]
            previous = x, z
            step = hypot(dx, dz)
            movement += step
            if step >= .12:
                last_heading = dx / step, dz / step
            if k not in (0, len(samples) - 1) and movement < 1.5:
                continue
            expected = progress + movement
            missed = min(160., missed + min(movement, 120.))
            movement = 0.
            ceiling = progress + 10. + 1.65 * missed if matched else GRID
            best = None
            for i in self.candidates((x, z)):
                if self.distance[i] > ceiling or self.distance[i + 1] < progress - 5:
                    continue
                ax, az, ux, uz, length = self.segments[i]
                weight = min(1., max(0., ((x - ax) * ux + (z - az) * uz) / (length * length)))
                position = self.distance[i] + weight * length
                if position > ceiling or position < progress - 5:
                    continue
                error = hypot(x - ax - weight * ux, z - az - weight * uz)
                heading = 1. if last_heading is None else (ux * last_heading[0] + uz * last_heading[1]) / length
                if error > 35 or (heading < -.15 and step >= .5):
                    continue
                level = lerp(self.elevation[i], self.elevation[i + 1], weight)
                elevation_error = abs(level - sample.get('position_y_m', 0.))
                score = error + 7 * (1 - heading) + .32 * abs(expected - position) + .7 * elevation_error
                result = score, position, error
                if best is None or result < best:
                    best = result
            if best:
                previous_progress = progress
                progress = max(progress, best[1])
                missed = 0.
                if not matched or progress - previous_progress > .01 or k == len(samples) - 1:
                    matched.append((progress, k, best[2]))
        return matched

    def align(self, samples, elapsed, verified):
        if len(samples) < 3:
            return dict(points=[], valid=False, coverage=0., gaps=[])
        matched = self.match(samples)
        length = self.distance[-1]
        if len(matched) < 2:
            return dict(points=[], valid=False, coverage=0., gaps=[])
        first, last = matched[0], matched[-1]
        coverage = (last[0] - first[0]) / length
        # Snap to the line only when the attempt began where the course was mapped; another
        # grid slot still counts as a proper start when it joins the route straight away.
        snap = first[0] <= 12 and first[1] == 0
        first_ok = snap or (first[0] <= GRID and samples[first[1]].get('clock', 0) <= GRID_CLOCK)
        last_ok = length - last[0] <= min(16., length * .025) and last[1] >= len(samples) - 2
        if snap:
            matched[0] = (0., first[1], first[2])
        if last_ok:
            matched[-1] = (length, last[1], last[2])
        positions = [row[0] for row in matched]
        gaps = []
        for (a, left, ae), (b, right, be) in pairwise(matched):
            wall_gap = samples[right]['elapsed_seconds'] - samples[left]['elapsed_seconds']
            race_gap = samples[right]['clock'] - samples[left]['clock']
            # Crawling and standing still can legitimately take longer on the game clock.
            if max(ae, be) > 18 or (right - left < 3 and wall_gap > GAP) or (b - a > 25 and wall_gap > GAP) or wall_gap - race_gap > 2:
                gaps.append((a, b))
        points = []
        for target in self.distance:
            if target < positions[0] or target > positions[-1]:
                points.append(None)
                continue
            index = min(len(matched) - 1, max(1, bisect_left(positions, target)))
            a, left, ae = matched[index - 1]
            b, right, be = matched[index]
            weight = (target - a) / (b - a) if b > a else 0.
            before, after = samples[left], samples[right]
            point = {key: lerp(before[key], after[key], weight) for key in before if key in after}
            point['gear'] = (before if weight < .5 else after).get('gear')
            point['line_error'] = lerp(ae, be, weight)
            points.append(point)
        if snap:
            points[0]['clock'] = 0.
        if last_ok:
            points[-1]['clock'] = elapsed
        valid = verified and first_ok and last_ok and coverage >= .95 and sum(b - a for a, b in gaps) <= length * .06
        return dict(points=points, valid=valid, coverage=coverage, gaps=gaps)
