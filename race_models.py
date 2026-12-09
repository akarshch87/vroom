"""Versioned feature extraction and small, local models with chronological validation."""
from collections import defaultdict
from math import isfinite, sqrt
from statistics import mean, median, pstdev


MODEL_VERSION = 2  # 2: learns from your earlier runs, not only from separate recordings
MIN_RUNS = 8  # earlier runs on a course before the corner-time model switches on
FEATURES = ('length', 'angle', 'car_class', 'pi', 'entry_speed')
BEHAVIOR = ('brake_peak', 'brake_duration', 'steering_peak', 'corrections', 'slip_ratio', 'line_error')


def extract_features(track, attempts):
    for attempt in attempts:
        if not attempt['valid']:
            continue
        for span, metrics in zip(track['sectors'], attempt['splits']):
            if not span['corner'] or not metrics or not metrics['valid']:
                continue
            corner = track['corners'][span['corner'] - 1]
            yield dict(metrics, attempt=attempt['key'], session=attempt['session'], date=attempt['date'],
                       car_class=attempt['config'][1], pi=attempt['config'][2], corner=corner['number'],
                       length=track['distance'][span['end']] - track['distance'][span['start']], angle=abs(corner['angle']))


def chronology(rows):
    """Oldest 75% of runs to learn from, newest 25% to test on. A run's corners never end up on both sides."""
    dates = {}
    for row in rows:
        run = row.get('attempt', row['session'])
        dates[run] = min(dates.get(run, row['date']), row['date'])
    runs = sorted(dates.items(), key=lambda item: (item[1], item[0]))
    boundary = max(1, int(len(runs) * .75))
    training = {run for run, _ in runs[:boundary]}
    return ([row for row in rows if row.get('attempt', row['session']) in training],
            [row for row in rows if row.get('attempt', row['session']) not in training])


def vectors(rows, keys, centers=None, scales=None):
    values = [[row[key] for key in keys] for row in rows]
    if centers is None:
        centers = [mean(col) for col in zip(*values)]
        scales = [pstdev(col) or 1. for col in zip(*values)]
    return [[(v - c) / s for v, c, s in zip(row, centers, scales)] for row in values], centers, scales


def ridge(rows):
    values, centers, scales = vectors(rows, FEATURES)
    target = mean(row['seconds'] for row in rows)
    weights = [0.] * len(FEATURES)
    # Coordinate descent on standardized features, with L2 regularization.
    predictions = [target] * len(rows)
    for _ in range(60):
        for j, old in enumerate(weights):
            col = [row[j] for row in values]
            weight = sum(x * (row['seconds'] - prediction + x * old)
                         for x, row, prediction in zip(col, rows, predictions)) / (sum(x * x for x in col) + 4.)
            weights[j] = weight
            predictions = [prediction + x * (weight - old) for prediction, x in zip(predictions, col)]
    return dict(centers=centers, scales=scales, intercept=target, weights=weights)


def predict(model, row):
    contributions = [(row[key] - center) / scale * weight for key, center, scale, weight in
                     zip(FEATURES, model['centers'], model['scales'], model['weights'])]
    return max(0.1, model['intercept'] + sum(contributions)), dict(zip(FEATURES, contributions))


def errors(actual, predicted):
    residual = [a - b for a, b in zip(actual, predicted)]
    return dict(mae=mean(abs(x) for x in residual), rmse=sqrt(mean(x * x for x in residual)))


def squared(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def behavior_clusters(rows):
    rows = [row for row in rows if not row['collision'] and row['vertical'] < 15]
    if len(rows) < 40:
        return None
    # The deterministic sample bounds quadratic silhouette evaluation.
    rows = rows[::max(1, (len(rows) + 299) // 300)]
    x, centers, scales = vectors(rows, BEHAVIOR)
    centroids = [min(x, key=sum)]
    while len(centroids) < 3:
        centroids.append(max(x, key=lambda point: min(squared(point, c) for c in centroids)))
    for _ in range(25):
        groups = [[] for _ in centroids]
        for point in x:
            groups[min(range(len(centroids)), key=lambda i: squared(point, centroids[i]))].append(point)
        if min(map(len, groups)) < 5:
            return None
        update = [[mean(values) for values in zip(*group)] for group in groups]
        if update == centroids:
            break
        centroids = update
    silhouette = []
    for i, group in enumerate(groups):
        for point in group:
            own = sum(sqrt(squared(point, other)) for other in group) / (len(group) - 1)
            nearest = min(mean(sqrt(squared(point, other)) for other in g) for j, g in enumerate(groups) if j != i)
            silhouette.append((nearest - own) / max(1e-9, own, nearest))
    score = mean(silhouette)
    if score < .32:
        return None
    clusters = []
    for centroid, group in zip(centroids, groups):
        axis = max(range(len(BEHAVIOR)), key=lambda i: abs(centroid[i]))
        label = ('Higher ' if centroid[axis] > 0 else 'Lower ') + BEHAVIOR[axis].replace('_', ' ')
        clusters.append(dict(label=label, count=len(group), profile=centroid))
    return dict(score=score, count=len(rows), clusters=clusters, centers=centers, scales=scales)


def outliers(training, analysis):
    cohorts = defaultdict(list)
    for row in training:
        if not row['collision'] and row['vertical'] < 15:
            cohorts[row['corner'], row['car_class'], row['pi']].append(row)
    results = []
    for row in analysis:
        comparable = cohorts[row['corner'], row['car_class'], row['pi']]
        if len(comparable) < 8 or row['collision'] or row['vertical'] >= 15:
            continue
        for metric, minimum in (('slip_ratio', .4), ('corrections', 3), ('line_error', 3.)):
            center = median(r[metric] for r in comparable)
            deviation = median(abs(r[metric] - center) for r in comparable)
            if row[metric] - center >= max(minimum, 4 * 1.4826 * deviation):
                results.append(dict(corner=row['corner'], metric=metric, value=row[metric], median=center,
                                    start=row['start'], coords=row['coords'], session=row['session']))
    return results


def train(rows):
    train_rows, test_rows = chronology([row for row in rows if not row['collision'] and row['vertical'] < 15])
    runs = len({row.get('attempt', row['session']) for row in rows})
    results = dict(version=MODEL_VERSION, rows=len(rows), runs=runs, tested=len(test_rows),
                   status='insufficient data', model=None, validation=None, clusters=behavior_clusters(train_rows))
    if len(train_rows) < 40 or len(test_rows) < 12 or runs < MIN_RUNS or len({row['corner'] for row in train_rows}) < 2:
        return results
    model = ridge(train_rows)
    cohorts = defaultdict(list)
    for row in train_rows:
        cohorts[row['corner'], row['car_class'], row['pi']].append(row['seconds'])
    medians = {key: median(values) for key, values in cohorts.items()}
    supported = [row for row in test_rows if (row['corner'], row['car_class'], row['pi']) in medians]
    if len(supported) < max(12, .8 * len(test_rows)):
        results['status'] = 'insufficient comparable holdout data'
        return results
    actual = [row['seconds'] for row in supported]
    measured = errors(actual, [predict(model, row)[0] for row in supported])
    baseline = errors(actual, [medians[row['corner'], row['car_class'], row['pi']] for row in supported])
    results.update(validation=dict(model=measured, baseline=baseline, count=len(supported)), status='baseline retained')
    if all(isfinite(measured[k]) and measured[k] < .98 * baseline[k] for k in measured):
        results.update(model=model, status='validated')
    return results
