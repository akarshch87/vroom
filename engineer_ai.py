"""Conversational Race Engineer: a language model that reasons only over measured results.

The model never sees raw telemetry and never does arithmetic that reaches the driver. It calls
the read-only tools below, which return numbers already computed by the Python analysis
(race_performance, race_geometry, race_models). Every number in its reply is then checked
against those tool results. An answer that fails the check is retried once and otherwise
replaced by the deterministic debrief, so a wrong number is never shown as fact.
"""
import json
import math
import os
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from race_engineer import answer


SETTINGS_FILE = 'engineer-ai.json'
PROVIDERS = ('auto', 'ollama', 'gemini', 'openai', 'anthropic', 'off')
CLOUD_PROVIDERS = ('gemini', 'openai', 'anthropic')
OLLAMA_URL = 'http://127.0.0.1:11434'
OPENAI_URL = 'https://api.openai.com/v1'
ANTHROPIC_URL = 'https://api.anthropic.com/v1'
# Google's OpenAI-compatible endpoint, so Gemini reuses the same tool-calling loop.
GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai'
# Flash-Lite has the largest free daily quota (about 500 requests a day in 2026; a question uses 2 to 5).
DEFAULT_MODELS = {'anthropic': 'claude-haiku-5-5', 'gemini': 'gemini-3.5-flash-lite'}
SUGGESTED_OLLAMA = 'qwen3:8b'
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 8
FORZA_CLASSES = ('D', 'C', 'B', 'A', 'S1', 'S2', 'R', 'X')
MPH = 2.2369362921
DRIVETRAINS = ('FWD', 'RWD', 'AWD')

SYSTEM_PROMPT = """You are the race engineer inside vroom, a telemetry app for Forza Horizon 6.
You talk to one driver about one recorded race attempt, optionally compared with a reference attempt.

Rules:
- Get facts by calling tools. Never guess or estimate telemetry.
- Every number you write must be copied exactly from a tool result, including units. Do not add, subtract, average, convert or round numbers yourself. If you need a value no tool gives, say it is not measured.
- Times are seconds. Positive delta_s means slower than the reference, negative means faster.
- Clue confidence comes from the tools. Present low-confidence clues as things to check, not causes.
- Forza only reports what is listed in the tools. Do not mention tire wear, fuel, weather, track names or opponents unless a tool reports them.
- Answer like a real race engineer on the radio: direct, specific, at most about 120 words unless asked for more. Plain sentences. No markdown headings or tables. Refer to corners as "TN" (for example T3) and straights as "SN" (for example S2), exactly as the tools name them.
- Say "gained" or "faster" only for a negative delta and "lost" or "slower" only for a positive one. Put each gap in the same sentence as the turn it belongs to.
- Be specific: name the turns and give their numbers. For "how did I improve" questions, call turn_progress and name the turns that changed most, not just the overall time.
- If the data cannot answer the question, say what is missing (for example, choose a reference attempt).
- S and T labels are different places: S14 is a straight, T14 is a turn. Stay on exactly the label the driver named.
- A clue's difference_vs_reference is how much it differs, not the value itself: write "40.54 mph lower minimum speed", never "a lower minimum speed of 40.54 mph".
- Never write tool field names such as delta_s or attempt_s. Say it in words, for example "you lost 0.33 s".
- For "what went wrong" or "why" questions, don't list every measurement. Lead with the two or three biggest differences and say what they mean for the time, for example "you came in 5 mph slower and slid more, so you scrubbed off speed".
- Always say which comparison your numbers come from (for example "your best finish vs your theoretical best lap", or "run 12 vs run 9")."""

VIEW_PROMPTS = {
    'all': """The driver is on the All runs view, which covers every run on this course. The attempt is their best finish and the
reference is their theoretical best lap: their best sections stitched into one lap. For any question about best, typical or slowest
times in a section, "my best run", or comparing runs, call all_runs_by_split; it lists each section's fastest, typical and slowest
times with the run they came from. The single fastest time in a section is not always in the theoretical best lap, and the tool says why.
To compare any runs in one section (for example the best finish against the run with the fastest time there), call section_runs.""",
    'one': """The driver is on the One run view, looking at one run against the ghost they picked. Answer about this run against that
ghost (race_overview names both). Use all_runs_by_split or section_runs only when they ask how this run compares with their other runs.""",
}


def _round(value, digits=2):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return round(float(value), digits)


def _clock(seconds):
    if seconds is None:
        return None
    minutes, rest = divmod(float(seconds), 60)
    return f'{int(minutes)}:{rest:05.2f}'


def _setup(config):
    if not config:
        return None
    _, car_class, pi = config
    label = FORZA_CLASSES[car_class] if isinstance(car_class, int) and 0 <= car_class < len(FORZA_CLASSES) else None
    return ' '.join(str(part) for part in (label, pi if isinstance(pi, int) and 100 <= pi <= 999 else None) if part) or None


def _label(row):
    return f"T{row['corner']}" if row['corner'] else f"S{row['number']}"


def _label_pattern(label):
    """T3 also matches "Turn 3" and "turn #3"; S2 also matches "Straight 2"."""
    kind, number = label[0], label[1:]
    word = 'turn|corner' if kind == 'T' else 'straight'
    return rf'\b(?:{kind}{number}|(?:{word})\s*#?\s*{number})\b'


METRICS = (
    # key, label, unit, multiplier
    ('entry_speed', 'entry speed', 'mph', MPH), ('min_speed', 'minimum speed', 'mph', MPH),
    ('exit_speed', 'speed at the split end line', 'mph', MPH), ('gas_speed', 'exit speed', 'mph', MPH),
    ('brake_at', 'brake onset from split start (negative = before the start line)', 'm', 1),
    ('brake_duration', 'time on brakes', 's', 1), ('brake_peak', 'peak brake', '%', 100),
    ('throttle_at', 'throttle pickup (75%) after split start', 'm', 1), ('throttle_peak', 'peak throttle', '%', 100),
    ('gear', 'most used gear', '', 1), ('start_rpm', 'entry rpm', 'rpm', 1), ('end_rpm', 'exit rpm', 'rpm', 1),
    ('steering_peak', 'peak steering', '%', 100), ('corrections', 'steering reversals', '', 1),
    ('slip_ratio', 'peak tire slip ratio', '', 1), ('slip_angle', 'peak tire slip angle', '', 1),
    ('lateral', 'peak lateral acceleration', 'm/s2', 1), ('longitudinal', 'peak longitudinal acceleration', 'm/s2', 1),
    ('suspension', 'suspension travel range', 'cm', 100), ('line_error', 'mean distance from reference course', 'm', 1),
    ('collision', 'collision signal', '', 1),
)
CLUE_UNITS = {'min_speed': ('mph', MPH)}


def _measure(metrics):
    if not metrics or not metrics.get('valid'):
        return None
    result = {}
    for key, label, unit, scale in METRICS:
        value = metrics.get(key)
        if isinstance(value, bool):
            result[label] = 'yes' if value else 'no'
        elif value is not None:
            scaled = _round(value * scale)
            if unit in ('', 'rpm') and float(scaled).is_integer():
                scaled = int(scaled)
            result[label] = f'{scaled} {unit}'.strip()
    result['split time'] = f"{_round(metrics['seconds'], 3)} s"
    return result


def _clue(note):
    unit, scale = CLUE_UNITS.get(note.get('metric'), (note['unit'], 1))
    change = note.get('change')
    return dict(finding=note['label'], difference_vs_reference=f'{_round(change * scale)} {unit}'.strip() if change is not None else None,
                confidence=note['confidence'])


def _split(row, detail=False):
    current = row['current'] if row['current'] and row['current']['valid'] else None
    reference = row['reference'] if row['reference'] and row['reference']['valid'] else None
    item = dict(split=_label(row), attempt_s=_round(current['seconds'], 3) if current else None,
                reference_s=_round(reference['seconds'], 3) if reference else None, delta_s=_round(row['delta'], 3),
                clues=[_clue(note) for note in row.get('evidence', [])])
    if not current:
        item['note'] = 'incomplete telemetry in this split'
    if detail:
        item['attempt'] = _measure(current)
        item['reference'] = _measure(reference)
    return item


class Toolbox:
    """Read-only views over a completed review. Each call returns JSON-ready dicts."""

    def __init__(self, review):
        self.review = review
        self.splits = review['splits']
        self.seen = []  # split labels returned to the model, for replay links
        self.view = review.get('view', 'one')
        self.overview = review.get('overview')
        self.runs = {run['key']: run for run in (self.overview or {}).get('runs', [])}

    def _who(self, key):
        """A run as the driver sees it in the app: "run 12 (car)"."""
        run = self.runs.get(key)
        if run is None:
            return None
        return f"run {run['number']}" + (f" ({run['car']})" if run.get('car') else '')

    def comparison(self):
        r = self.review
        attempt = self._who(r['attempt']) or 'this run'
        if r.get('comparison') == 'ideal':
            best = (self.overview or {}).get('best') == r['attempt']
            return (f"{'your best finish, ' if best else ''}{attempt}, vs your theoretical best lap "
                    '(your best sections stitched into one lap)')
        if r.get('comparison'):
            return f"{attempt} vs the ghost, {self._who(r['comparison']) or 'another run'}"
        return f'{attempt}, with no ghost selected'

    def _note(self, rows):
        for row in rows:
            if row['current'] and row['current'].get('valid') and _label(row) not in (label for label, _ in self.seen):
                self.seen.append((_label(row), row))

    SPECS = [
        ('race_overview', 'Race time, gap to the reference, route coverage, car class/PI, number of turns, and data quality notes. Call this first.', {}),
        ('time_by_split', 'Splits ranked by time lost (direction "loss") or gained ("gain") against the reference, with measured clues. '
         'Use "all" for every split in route order.',
         {'direction': {'type': 'string', 'enum': ['loss', 'gain', 'all']}, 'limit': {'type': 'integer', 'minimum': 1}}),
        ('corner_detail', 'Every measurement for one turn (speeds, braking, throttle, gear, rpm, steering, slip, g-forces, line) for the attempt and the reference.',
         {'turn': {'type': 'integer', 'minimum': 1}}),
        ('theoretical_best', 'Best recorded time, raw sum of best sectors, and the compatible synthetic ghost time with which attempts each sector came from.', {}),
        ('driver_history', 'Progress on this route by car setup (first, latest, best times) and recurring telemetry patterns across attempts.', {}),
        ('turn_progress', 'How you improved turn by turn across your runs in this car setup. compare="first_vs_best" (your first run vs your fastest), '
         '"first_vs_latest", or "early_vs_recent" (median of your earliest third of runs vs your most recent third). Turns sorted by biggest gain first; '
         'negative delta_s means faster now. Use this for any "how did I improve / where did I get faster" question.',
         {'compare': {'type': 'string', 'enum': ['first_vs_best', 'first_vs_latest', 'early_vs_recent']}}),
        ('all_runs_by_split', 'Every run on this course, section by section: fastest, typical (median) and slowest time with the run each came from, '
         'your best finish\'s time, and the time used in your theoretical best lap and which run it came from. Optional split ("T3" or "S14") for one section.',
         {'split': {'type': 'string'}}),
        ('section_runs', 'Measurements of chosen runs in one section, side by side: time, entry, slowest and exit speed, brake point and '
         'throttle pickup. runs is a list of run numbers as the app shows them (for example [42, 22]); leave it out for your best finish, '
         'the fastest run here and the run used in the theoretical best lap. Use this to compare any two runs.',
         {'split': {'type': 'string'}, 'runs': {'type': 'array', 'items': {'type': 'integer', 'minimum': 1}, 'maxItems': 6}}),
        ('driving_models', 'Status and holdout validation of the local per-corner time model, model expectations for this attempt, and anomalous corners.', {}),
    ]

    def specs(self):
        for name, description, properties in self.SPECS:
            yield name, description, dict(type='object', properties=properties, additionalProperties=False,
                                          **({'required': ['turn']} if name == 'corner_detail' else {'required': ['split']} if name == 'section_runs' else {}))

    def call(self, name, arguments):
        method = getattr(self, 'tool_' + name, None) if name in {spec[0] for spec in self.SPECS} else None
        if method is None:
            return dict(error=f'Unknown tool {name}.')
        try:
            return method(**(arguments or {}))
        except (TypeError, ValueError) as error:
            return dict(error=f'Invalid arguments: {error}')
        except (KeyError, IndexError, AttributeError):
            return dict(error='This measurement is not available for this attempt.')

    def tool_race_overview(self):
        r = self.review
        vehicle = r.get('vehicle') or {}
        notes = []
        if not r.get('comparison'):
            notes.append('No reference attempt selected, so time gained or lost cannot be measured.')
        elif r.get('finish') is None:
            notes.append('This run did not reach the finish, so there is no finish gap; split gaps cover only the splits it completed.'
                         if not r.get('current_valid', True) else
                         'The reference could not be lined up over the full route, so there is no finish gap; split gaps cover only matching splits.')
        if r.get('reference_config') and r.get('config') and r['config'] != r['reference_config']:
            notes.append('The reference used a different car or performance index.')
        if r.get('residual') is not None and abs(r['residual']) > .05:
            notes.append(f"{_round(abs(r['residual']))} s of the finish gap falls in splits with incomplete telemetry.")
        ideal = r.get('ideal')
        return dict(view='All runs' if self.view == 'all' else 'One run', comparison=self.comparison(),
                    race_time_s=_round(r['elapsed'], 3), race_time=_clock(r['elapsed']),
                    gap_to_reference_s=_round(r.get('finish'), 3), reference_selected=bool(r.get('comparison')),
                    route_coverage_pct=_round(r['coverage'] * 100, 1), car_setup=_setup(r.get('config')),
                    reference_setup=_setup(r.get('reference_config')), turns=len(r['track']['corners']),
                    splits=len(self.splits), drivetrain=DRIVETRAINS[int(vehicle['drivetrain'])] if vehicle.get('drivetrain') in (0, 1, 2) else None,
                    top_speed_mph=_round(vehicle['top_speed'] * MPH, 1) if vehicle.get('top_speed') else None,
                    compatible_sector_best_s=_round(ideal['estimate'], 3) if ideal else None, notes=notes)

    def tool_time_by_split(self, direction='loss', limit=None):
        if direction not in ('loss', 'gain', 'all'):
            raise ValueError('direction must be loss, gain or all')
        # "all" means every split unless a limit is asked for.
        limit = len(self.splits) if limit is None and direction == 'all' else 5 if limit is None else max(1, min(int(limit), len(self.splits) or 1))
        rows = list(self.splits)
        if direction != 'all':
            sign = 1 if direction == 'loss' else -1
            rows = sorted((row for row in rows if row['delta'] is not None and row['delta'] * sign > .04),
                          key=lambda row: -row['delta'] * sign)
        rows = rows[:limit]
        self._note(rows)
        result = dict(direction=direction, splits=[_split(row) for row in rows])
        if not any(row['delta'] is not None for row in self.splits):
            result['note'] = 'No reference attempt is aligned, so split deltas are unavailable.'
        elif not rows:
            result['note'] = 'No split differed by more than 0.04 s in that direction.'
        return result

    def tool_corner_detail(self, turn):
        turn = int(turn)
        corners = self.review['track']['corners']
        bend = next((item for item in corners if item['number'] == turn), None)
        if bend is None:
            return dict(error=f'T{turn} does not exist. This route has {len(corners)} detected turns.')
        row = next((row for row in self.splits if row['corner'] == turn), None)
        if row is None:
            return dict(turn=turn, note='No split covers this turn.')
        self._note([row])
        return dict(turn=turn, kind=bend['kind'], angle_deg=_round(abs(bend['angle']), 0), **_split(row, True))

    def tool_theoretical_best(self):
        ideal = self.review.get('ideal')
        if not ideal:
            return dict(note='No complete set of clean, aligned sectors is available for this car yet.')
        sources = ideal['sectors'] or ideal['raw_sectors']
        return dict(best_recorded_s=_round(ideal['best'], 3), best_recorded=_clock(ideal['best']),
                    raw_best_sector_sum_s=_round(ideal['raw'], 3), compatible_synthetic_s=_round(ideal['estimate'], 3),
                    compatible_synthetic=_clock(ideal['estimate']), eligible_attempts=ideal['eligible'],
                    explanation='The raw sum may join sectors with mismatched speed or rpm. The compatible synthetic time only joins sectors that hand over plausibly.',
                    sectors=[dict(split=_label(self.splits[i]) if i < len(self.splits) else f'Split {i + 1}',
                                  seconds=_round(source['seconds'], 3), from_this_attempt=source['key'] == self.review['attempt'],
                                  from_run=self._who(source['key']))
                             for i, source in enumerate(sources)])

    def tool_driver_history(self):
        profile = self.review['profile']
        current = self.review.get('config')
        return dict(finished_attempts=profile['count'], by_setup=[
            dict(setup=_setup(item['config']), current_setup=item['config'] == current, attempts=item['count'],
                 best_s=_round(item['best'], 3), first_s=_round(item['first'], 3), latest_s=_round(item['latest'], 3))
            for item in profile['trends']], recurring_patterns=[
            dict(pattern=item['label'] + ' than your fastest run through that turn', turn_count=item['occurrences'],
                 turns=[dict(turn=t['corner'], slower_runs_showing_it=t['runs'], slower_runs=t['slower']) for t in item.get('turns', [])])
            for item in profile['patterns']])

    def tool_turn_progress(self, compare='first_vs_best'):
        progress = self.review['profile'].get('progress')
        if not progress:
            return dict(error='Needs at least two clean runs in this car setup.')
        field, before, after = {'first_vs_best': ('first_to_best_s', 'first_s', 'best_run_s'),
                                'first_vs_latest': ('first_to_latest_s', 'first_s', 'latest_s'),
                                'early_vs_recent': ('early_to_recent_s', 'early_median_s', 'recent_median_s')}[compare]
        rows = sorted((t for t in progress['turns'] if t[field] is not None), key=lambda t: t[field])
        return dict(compare=compare, runs_compared=progress['runs'], runs_in_each_third=progress['runs_per_third'] if compare == 'early_vs_recent' else None,
                    first_run_time=_clock(progress['first_run']['time_s']), best_run_time=_clock(progress['best_run']['time_s']),
                    latest_run_time=_clock(progress['latest_run']['time_s']),
                    turns=[dict(split=f"T{t['turn']}", before_s=_round(t[before], 2), after_s=_round(t[after], 2), delta_s=_round(t[field], 2),
                                direction='faster' if t[field] < 0 else 'slower' if t[field] > 0 else 'same') for t in rows],
                    faster_turns=sum(1 for t in rows if t[field] < 0), slower_turns=sum(1 for t in rows if t[field] > 0))

    def tool_all_runs_by_split(self, split=None):
        overview = self.overview
        if not overview:
            return dict(error='The list of every run on this course is not available.')
        runs = overview['runs']
        ideal = self.review.get('ideal') or {}
        sources = ideal.get('sectors') or []
        best = overview.get('best')
        wanted = str(split).strip().upper().replace(' ', '') if split else None
        result = []
        for i, item in enumerate(overview['splits']):
            label = f"T{item['corner']}" if item['corner'] else f"S{item['number']}"
            if wanted and label != wanted:
                continue
            rows = sorted((row for row in item['rows'] if row.get('seconds') is not None), key=lambda row: row['seconds'])
            if not rows:
                result.append(dict(split=label, note='no run has clean telemetry here'))
                continue
            who = lambda row: self._who(runs[row['run']]['key'])
            middle = rows[len(rows) // 2]
            finish = next((row for row in rows if runs[row['run']]['key'] == best), None)
            entry = dict(split=label, runs_measured=len(rows),
                         fastest_s=_round(rows[0]['seconds'], 3), fastest_run=who(rows[0]),
                         typical_s=_round(middle['seconds'], 3), typical_run=who(middle),
                         slowest_s=_round(rows[-1]['seconds'], 3), slowest_run=who(rows[-1]),
                         best_finish_s=_round(finish['seconds'], 3) if finish else None,
                         best_finish_run=self._who(best) if best else None)
            source = sources[i] if i < len(sources) else None
            if source:
                entry.update(theoretical_best_s=_round(source['seconds'], 3), theoretical_best_run=self._who(source['key']))
                if source['key'] != runs[rows[0]['run']]['key']:
                    entry['why_fastest_not_used'] = self._why_not_used(runs[rows[0]['run']], rows[0])
            result.append(entry)
            if i < len(self.splits):
                self._note([self.splits[i]])
        if wanted and not result:
            return dict(error=f'{split} is not a section of this course.')
        return dict(comparison=self.comparison(), total_runs=len(runs), splits=result)

    def _why_not_used(self, run, row):
        """Why a section's fastest time isn't in the theoretical best lap, decided from that run."""
        if run.get('status') == 'restarted' or run.get('elapsed') is None:
            return 'That run was restarted before the finish, and the theoretical best lap only uses finished runs.'
        current = self.review.get('config')
        if current and run.get('config') and run['config'][0] != current[0]:
            return 'That run was in a different car, and the theoretical best lap only uses runs in this car.'
        if row.get('collision'):
            return 'That run had contact in this section, so it is left out of the theoretical best lap.'
        return ('The theoretical best lap only joins sections where your speed and engine revs match at the seams. '
                'The fastest time here did not match the sections around it, and using it would have made the whole lap slower.')

    def tool_section_runs(self, split, runs=None):
        overview = self.overview
        if not overview:
            return dict(error='The list of every run on this course is not available.')
        wanted = str(split).strip().upper().replace(' ', '')
        index = next((i for i, item in enumerate(overview['splits'])
                      if (f"T{item['corner']}" if item['corner'] else f"S{item['number']}") == wanted), None)
        if index is None:
            return dict(error=f'{split} is not a section of this course.')
        item, every = overview['splits'][index], overview['runs']
        rows = {every[row['run']]['number']: row for row in item['rows'] if row.get('seconds') is not None}
        if runs:
            numbers = [int(number) for number in runs]
        else:
            numbers = []
            best = next((run['number'] for run in every if run['key'] == overview.get('best')), None)
            fastest = min(rows, key=lambda number: rows[number]['seconds']) if rows else None
            sources = (self.review.get('ideal') or {}).get('sectors') or []
            source = sources[index]['key'] if index < len(sources) and sources[index] else None
            stitched = next((run['number'] for run in every if run['key'] == source), None)
            for number in (best, fastest, stitched):
                if number is not None and number not in numbers:
                    numbers.append(number)
        result = []
        for number in numbers:
            row = rows.get(number)
            if row is None:
                result.append(dict(run=f'run {number}', note='no clean telemetry for this run here'))
                continue
            run = every[row['run']]
            brake = row.get('brake_at')
            result.append(dict(run=self._who(run['key']), time_s=_round(row['seconds'], 3),
                               entry_speed=f"{_round(row['entry_speed'] * MPH, 1)} mph",
                               slowest_speed=f"{_round(row['min_speed'] * MPH, 1)} mph",
                               exit_speed=f"{_round(row['gas_speed'] * MPH, 1)} mph" if row.get('gas_speed') is not None else None,
                               brake_point='carried from the section before' if row.get('brake_carried') else
                               None if brake is None else f'{_round(abs(brake), 1)} m ' + ('before the start' if brake < 0 else 'after the start'),
                               throttle_pickup='never lifted' if row.get('flat_out') else
                               None if row.get('throttle_at') is None else f"{_round(row['throttle_at'], 1)} m after the start",
                               peak_tire_slip=_round(row.get('slip_ratio'))))
        if index < len(self.splits):
            self._note([self.splits[index]])
        return dict(split=wanted, runs=result)

    def tool_driving_models(self):
        models = self.review['models']
        validation = models.get('validation')
        return dict(status=models['status'], prior_observations=models['rows'], prior_runs=models.get('runs', 0),
                    holdout=dict(corners=validation['count'], model_mae_s=_round(validation['model']['mae'], 3),
                                 median_baseline_mae_s=_round(validation['baseline']['mae'], 3)) if validation else None,
                    expectations=[dict(turn=item['corner'], expected_s=_round(item['seconds'], 3), measured_s=_round(item['measured'], 3)) for item in models['predictions']],
                    anomalies=[dict(turn=item['corner'], metric=item['metric'].replace('_', ' '), value=_round(item['value']),
                                    usual=_round(item['median'])) for item in models['anomalies']])


# Numbers: 1:23.45, -0.42, +1.3, 85%, 1,200. Clock values are read as seconds too.
CLOCK = re.compile(r'(?<![\d.])(\d{1,2}):([0-5]\d(?:\.\d+)?)')
NUMBER = re.compile(r'(?<![\w.])[-+−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])[-+−]?\d+(?:\.\d+)?')
ORDINAL = re.compile(r'^(st|nd|rd|th)\b')


def _scan(text):
    """Yield (token, value, decimals, end) for each number a reader would take as a figure."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        yield str(text), float(text), None, None
        return
    text = str(text)
    covered = []
    for match in CLOCK.finditer(text):
        covered.append(match.span())
        seconds = int(match[1]) * 60 + float(match[2])
        yield match[0], seconds, len(match[2].split('.')[1]) if '.' in match[2] else 0, match.end()
    for match in NUMBER.finditer(text):
        if any(a <= match.start() < b for a, b in covered):
            continue
        token = match[0]
        if ORDINAL.match(text[match.end():match.end() + 3]):
            continue
        cleaned = token.replace(',', '').replace('−', '-')
        decimals = len(cleaned.split('.')[1]) if '.' in cleaned else 0
        yield token, float(cleaned), decimals, match.end()


def numbers_in(text):
    """Yield (token, value, decimals) for each number a reader would take as a figure."""
    for token, value, decimals, _ in _scan(text):
        yield token, value, decimals


def _collect(value, into):
    if isinstance(value, dict):
        for item in value.values():
            _collect(item, into)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, into)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        into.add(float(value))
    elif isinstance(value, str):
        into.update(number for _, number, _ in numbers_in(value))


GAIN_WORDS = re.compile(r'\b(?:gain(?:ed|s|ing)?|faster|quicker|ahead|made up|picked up|saved|better by)\b', re.I)
LOSS_WORDS = re.compile(r'\b(?:lost|lose|loses|losing|loss|slower|behind|cost|costs|costing|bled|dropped|gave up|gave away|worse by)\b', re.I)
SPLIT_NAME = re.compile(r'\b(?:([TS])(\d{1,3})|(turn|corner|straight)\s*#?\s*(\d{1,3}))\b', re.I)
SENTENCES = re.compile(r'(?<=[.!?;])\s+|\n+')
# A unit right after a small whole number means it is a measurement, not a count like "2 corners".
UNIT_AFTER = re.compile(r'\s*(?:s\b|sec|second|mph|km|kph|m\b|metre|meter|%|rpm|g\b)', re.I)


def _gaps(value, into, label=None):
    """Signed time gaps in tool results, as (split label or None, seconds). Positive means slower."""
    if isinstance(value, dict):
        label = value.get('split', label) if isinstance(value.get('split', label), str) else label
        for key in ('delta_s', 'gap_to_reference_s'):
            gap = value.get(key)
            if isinstance(gap, (int, float)) and not isinstance(gap, bool) and abs(gap) >= .005:
                into.append((label if key == 'delta_s' else None, float(gap)))
        for item in value.values():
            _gaps(item, into, label)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _gaps(item, into, label)


def _named_splits(sentence):
    names = set()
    for match in SPLIT_NAME.finditer(sentence):
        if match[1]:
            names.add(match[1].upper() + match[2])
        else:
            names.add(('S' if match[3].lower() == 'straight' else 'T') + match[4])
    return names


def _direction(token, sentence):
    """+1 when the sentence says slower or lost, -1 for faster or gained, 0 when it doesn't say."""
    if token[0] == '+':
        return 1
    if token[0] in '-−':
        return -1
    gain, loss = bool(GAIN_WORDS.search(sentence)), bool(LOSS_WORDS.search(sentence))
    return 1 if loss and not gain else -1 if gain and not loss else 0


def ungrounded(text, sources):
    """Numbers in text that the measurements don't back up.

    A number must appear in a tool result (allowing the reader's rounding). A time gap must also go
    the right way: "gained 0.42 s" is wrong when the measurement says 0.42 s lost. And a gap written
    next to a turn must be that turn's gap, not another turn's.
    """
    known = set()
    for source in sources:
        _collect(source, known)
    gaps = []
    for source in sources:
        _gaps(source, gaps)
    missing = []
    for sentence in SENTENCES.split(str(text)):
        names = _named_splits(sentence)
        labels = [match.span() for match in SPLIT_NAME.finditer(sentence)]
        for token, value, decimals, end in _scan(sentence):
            if any(a <= end - len(token) < b for a, b in labels):
                continue  # The 7 in "Turn 7" names a corner, it isn't a measurement.
            tolerance = .5 * 10 ** -decimals + 1e-9 if decimals is not None else 1e-9
            close = lambda measured: abs(abs(measured) - abs(value)) <= tolerance
            counting = decimals == 0 and value in range(0, 6) and not UNIT_AFTER.match(sentence[end:end + 8])
            if not counting and not any(close(measured) for measured in known):
                missing.append(token)
                continue
            matches = [(label, gap) for label, gap in gaps if close(gap)]
            if not matches or counting:
                continue
            if names:
                matches = [(label, gap) for label, gap in matches if label is None or label in names]
                other = [measured for measured in known if all(abs(abs(measured) - abs(gap)) > 1e-9 for _, gap in gaps)]
                if not matches and not any(close(measured) for measured in other):
                    missing.append(token)  # That gap belongs to a different turn.
                    continue
            claimed = _direction(token, sentence)
            if matches and claimed and not any((gap > 0) == (claimed > 0) for _, gap in matches):
                missing.append(token)  # Gained versus lost the wrong way round.
    return missing


class ProviderError(Exception):
    pass


def _post(url, payload, headers, timeout):
    request = Request(url, json.dumps(payload).encode(), {'Content-Type': 'application/json', **headers}, method='POST')
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read(4_000_000))
    except HTTPError as error:
        detail = error.read(2000).decode('utf-8', 'replace')
        raise ProviderError(f'{error.code}: {detail[:300]}') from error
    except (URLError, OSError, ValueError) as error:
        raise ProviderError(str(getattr(error, 'reason', error))) from error


def _get(url, timeout, headers=None):
    try:
        with urlopen(Request(url, headers=headers or {}), timeout=timeout) as response:
            return json.loads(response.read(1_000_000))
    except HTTPError as error:
        raise ProviderError(f'{error.code}: {error.read(500).decode("utf-8", "replace")[:200]}') from error
    except (URLError, OSError, ValueError) as error:
        raise ProviderError(str(getattr(error, 'reason', error))) from error


class OllamaChat:
    label = 'Ollama'

    def __init__(self, model, base_url, tools):
        self.model, self.url = model, base_url.rstrip('/')
        self.tools = [dict(type='function', function=dict(name=n, description=d, parameters=p)) for n, d, p in tools]
        self.messages = []

    def start(self, system, turns):
        self.messages = [dict(role='system', content=system)] + [dict(role=role, content=text) for role, text in turns]

    def step(self):
        # keep_alive frees GPU memory soon after the conversation, since Forza needs the GPU too.
        data = _post(self.url + '/api/chat', dict(model=self.model, messages=self.messages, tools=self.tools, stream=False,
                                                  think=False, keep_alive='3m', options=dict(temperature=.2, num_ctx=8192)),
                     {}, 180)
        message = data.get('message') or {}
        self.messages.append(dict(role='assistant', content=message.get('content') or '',
                                  **({'tool_calls': message['tool_calls']} if message.get('tool_calls') else {})))
        calls = []
        for i, call in enumerate(message.get('tool_calls') or []):
            arguments = call['function'].get('arguments') or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = None
            calls.append((i, call['function']['name'], arguments))
        return message.get('content') or '', calls

    def results(self, results):
        for (_, name, _), output in results:
            self.messages.append(dict(role='tool', tool_name=name, content=json.dumps(output)))

    def user(self, text):
        self.messages.append(dict(role='user', content=text))


class OpenAIChat(OllamaChat):
    """OpenAI's chat completions format, also served by OpenRouter, Groq, LM Studio and others."""
    label = 'OpenAI-compatible'

    def __init__(self, model, base_url, tools, key, label=None, extra=None):
        super().__init__(model, base_url, tools)
        self.headers = {'Authorization': f'Bearer {key}'} if key else {}
        self.label = label or self.label
        self.extra = extra or {}

    def step(self):
        data = _post(self.url + '/chat/completions', dict(model=self.model, messages=self.messages, tools=self.tools,
                                                          temperature=.2, **self.extra), self.headers, 90)
        try:
            message = data['choices'][0]['message']
        except (KeyError, IndexError, TypeError) as error:
            raise ProviderError('Unexpected response from the model provider.') from error
        self.messages.append({k: v for k, v in message.items() if k in ('role', 'content', 'tool_calls', 'extra_content')})
        calls = []
        for call in message.get('tool_calls') or []:
            try:
                arguments = json.loads(call['function'].get('arguments') or '{}')
            except ValueError:
                arguments = None
            calls.append((call['id'], call['function']['name'], arguments))
        return message.get('content') or '', calls

    def results(self, results):
        for (identifier, _, _), output in results:
            self.messages.append(dict(role='tool', tool_call_id=identifier, content=json.dumps(output)))


class AnthropicChat:
    label = 'Anthropic'

    def __init__(self, model, base_url, tools, key):
        self.model, self.url, self.key = model, base_url.rstrip('/'), key
        self.tools = [dict(name=n, description=d, input_schema=p) for n, d, p in tools]
        self.system, self.messages = '', []

    def start(self, system, turns):
        self.system = system
        self.messages = [dict(role=role, content=text) for role, text in turns]

    def step(self):
        data = _post(self.url + '/messages', dict(model=self.model, max_tokens=1024, system=self.system, tools=self.tools,
                                                  messages=self.messages, temperature=.2),
                     {'x-api-key': self.key, 'anthropic-version': '2023-06-01'}, 90)
        blocks = data.get('content') or []
        self.messages.append(dict(role='assistant', content=blocks))
        text = ''.join(block.get('text', '') for block in blocks if block.get('type') == 'text')
        return text, [(b['id'], b['name'], b.get('input') or {}) for b in blocks if b.get('type') == 'tool_use']

    def results(self, results):
        self.messages.append(dict(role='user', content=[dict(type='tool_result', tool_use_id=identifier, content=json.dumps(output))
                                                         for (identifier, _, _), output in results]))

    def user(self, text):
        self.messages.append(dict(role='user', content=text))


def _local(url):
    return urlsplit(url).hostname in ('127.0.0.1', 'localhost', '::1')


def clean_settings(value, previous):
    if not isinstance(value, dict):
        raise ValueError('Choose AI settings.')
    provider = value.get('provider', previous.get('provider', 'auto'))
    if provider not in PROVIDERS:
        raise ValueError('Choose an AI provider.')
    model = str(value.get('model') or '').strip()[:120]
    base_url = str(value.get('base_url') or '').strip()[:300]
    if base_url:
        parts = urlsplit(base_url)
        if parts.scheme not in ('http', 'https') or not parts.hostname:
            raise ValueError('Enter a web address that starts with http:// or https://.')
        if parts.scheme == 'http' and not _local(base_url) and provider != 'ollama':
            raise ValueError('API keys are only sent over https, or to this PC.')
    # One key per cloud provider, so trying another provider (or turning AI off) never throws a saved key away.
    keys = {name: str(saved).strip()[:400] for name, saved in (previous.get('keys') or {}).items()
            if name in CLOUD_PROVIDERS and isinstance(saved, str) and saved.strip()}
    if previous.get('provider') in CLOUD_PROVIDERS and str(previous.get('api_key') or '').strip():
        keys.setdefault(previous['provider'], str(previous['api_key']).strip()[:400])
    key = value.get('api_key')
    if provider in CLOUD_PROVIDERS and key is not None:
        key = str(key).strip()[:400]
        if key:
            keys[provider] = key
        else:
            keys.pop(provider, None)
    return dict(provider=provider, model=model, base_url=base_url, api_key=keys.get(provider, ''), keys=keys)


class EngineerAI:
    """Settings, model discovery and the tool-calling loop. Runs on its own worker thread."""

    def __init__(self, directory):
        self.path = Path(directory) / SETTINGS_FILE
        self.lock = threading.Lock()
        self.probe_cache = None

    def settings(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return clean_settings(data, data)
        except (OSError, ValueError):
            return dict(provider='auto', model='', base_url='', api_key='', keys={})

    def public_settings(self):
        settings = self.settings()
        key = settings.pop('api_key')
        settings.pop('keys', None)
        return dict(settings, has_key=bool(key))

    def save(self, value):
        with self.lock:
            settings = clean_settings(value, self.settings())
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(settings, indent=2), encoding='utf-8')
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, self.path)
            self.probe_cache = None
        return self.status()

    def ollama_models(self, base_url):
        tags = _get(base_url.rstrip('/') + '/api/tags', 2)
        names = [item['name'] for item in tags.get('models', []) if isinstance(item, dict) and item.get('name')]
        capable = []
        for name in names[:20]:
            try:
                info = _post(base_url.rstrip('/') + '/api/show', dict(model=name), {}, 4)
            except ProviderError:
                continue
            capabilities = info.get('capabilities')
            # Older Ollama builds do not report capabilities; their tool support is checked when used.
            if capabilities is None or 'tools' in capabilities:
                capable.append(name)
        return names, capable

    def resolve(self, refresh=False, settings=None):
        """Pick the provider and model to use now, or explain why none is available."""
        settings = settings or self.settings()
        provider = settings['provider']
        configured = settings['model'] or os.environ.get('VROOM_OLLAMA_MODEL', '').strip()
        if provider == 'off':
            return dict(provider=None, message='AI answers are off. Built-in answers only.')
        if provider == 'gemini':
            return self.resolve_gemini(refresh, settings)
        if provider in ('openai', 'anthropic'):
            key = settings['api_key'] or os.environ.get('VROOM_AI_API_KEY', '').strip()
            base = settings['base_url'] or (OPENAI_URL if provider == 'openai' else ANTHROPIC_URL)
            if not key and not _local(base):
                return dict(provider=None, message='Add an API key to use this provider.')
            model = settings['model'] or DEFAULT_MODELS.get(provider)
            if not model:
                return dict(provider=None, message='Enter the model name your provider uses.')
            return dict(provider=provider, model=model, base_url=base, api_key=key)
        base = settings['base_url'] or OLLAMA_URL
        cached = self.probe_cache
        if not refresh and cached and cached[0] == (base, configured) and time.monotonic() - cached[1] < 60:
            return cached[2]
        try:
            installed, capable = self.ollama_models(base)
        except ProviderError:
            result = dict(provider=None, installed=[], message='Ollama is not running. Install it from ollama.com, then run '
                          f'"ollama pull {SUGGESTED_OLLAMA}".')
        else:
            if configured and configured in installed:
                model = configured
            elif configured and configured + ':latest' in installed:
                model = configured + ':latest'
            else:
                model = next((name for name in capable if name.split(':')[0].startswith(('qwen3', 'qwen2.5', 'llama3.1', 'llama3.2', 'mistral'))),
                             capable[0] if capable else None)
            result = (dict(provider='ollama', model=model, base_url=base, installed=installed) if model else
                      dict(provider=None, installed=installed, message='Ollama is running but has no model that supports tools. '
                           f'Run "ollama pull {SUGGESTED_OLLAMA}".'))
        self.probe_cache = (base, configured), time.monotonic(), result
        return result

    def resolve_gemini(self, refresh, settings):
        key = settings['api_key'] or os.environ.get('VROOM_AI_API_KEY', '').strip()
        if not key:
            return dict(provider=None, message='Paste a free Gemini API key from aistudio.google.com/apikey.')
        cached = self.probe_cache
        marker = ('gemini', settings['model'], key[-6:])
        if not refresh and cached and cached[0] == marker and time.monotonic() - cached[1] < 300:
            return cached[2]
        try:
            listed = _get(GEMINI_URL + '/models', 6, {'Authorization': f'Bearer {key}'})
        except ProviderError as error:
            text = str(error)
            if text.startswith(('400', '401', '403')):
                return dict(provider=None, message='Google rejected this API key. Check it at aistudio.google.com/apikey.')
            # Offline or Google unreachable: keep the choice and report the failure when a question is asked.
            listed = None
        names = sorted({str(item.get('id', '')).removeprefix('models/') for item in (listed or {}).get('data', [])
                        if isinstance(item, dict) and 'gemini' in str(item.get('id', ''))})
        model = settings['model'] or DEFAULT_MODELS['gemini']
        if names and not settings['model'] and model not in names:
            model = next((name for name in reversed(names) if name.endswith('flash-lite')), model)
        result = dict(provider='gemini', model=model, base_url=GEMINI_URL, api_key=key, installed=names)
        self.probe_cache = marker, time.monotonic(), result
        return result

    def status(self, refresh=False):
        settings = self.settings()
        choice = self.resolve(refresh, settings)
        public = {key: value for key, value in settings.items() if key not in ('api_key', 'keys')}
        return dict(settings=dict(public, has_key=bool(settings['api_key'])), active=bool(choice['provider']),
                    provider=choice['provider'], model=choice.get('model'), installed=choice.get('installed', []),
                    message=choice.get('message'), suggested=SUGGESTED_OLLAMA)

    def client(self, choice, tools):
        if choice['provider'] == 'ollama':
            return OllamaChat(choice['model'], choice['base_url'], tools)
        if choice['provider'] == 'gemini':
            # Gemini 3 always thinks a little; low keeps answers quick.
            return OpenAIChat(choice['model'], choice['base_url'], tools, choice['api_key'], 'Gemini', dict(reasoning_effort='low'))
        if choice['provider'] == 'openai':
            return OpenAIChat(choice['model'], choice['base_url'], tools, choice['api_key'])
        return AnthropicChat(choice['model'], choice['base_url'], tools, choice['api_key'])

    def ask(self, review, question, history=()):
        if not isinstance(question, str) or not question.strip() or len(question) > 500:
            raise ValueError('Enter a question up to 500 characters.')
        turns = clean_history(history)
        if review.get('status'):
            return answer(review, question)
        choice = self.resolve()
        if not choice['provider']:
            return fallback(review, question, choice.get('message'))
        toolbox = Toolbox(review)
        chat = self.client(choice, list(toolbox.specs()))
        chat.start(SYSTEM_PROMPT + '\n\n' + VIEW_PROMPTS[toolbox.view if toolbox.view in VIEW_PROMPTS else 'one'],
                   turns + [('user', question)])
        # Only the driver's own words count as a source besides tool results: an earlier answer may be about another view or run.
        sources = [question] + [text for role, text in turns if role == 'user']
        label = f"{chat.label} · {choice['model']}"
        used = []
        try:
            nudged = corrected = False
            for _ in range(MAX_TOOL_ROUNDS + 2):
                text, calls = chat.step()
                if calls:
                    results = []
                    for number, call in enumerate(calls):
                        _, name, arguments = call
                        if number >= 6:
                            # Every call needs an answer, or the provider rejects the conversation.
                            results.append((call, dict(error='Too many tools at once. Ask again with fewer.')))
                            continue
                        output = toolbox.call(name, arguments if isinstance(arguments, dict) else None)
                        used.append(name)
                        sources.append(output)
                        results.append((call, output))
                    chat.results(results)
                    if len(used) >= MAX_TOOL_ROUNDS * 3:
                        break
                    continue
                text = strip_thinking(text)
                if not used and not nudged:
                    nudged = True
                    chat.user('Call the tools to get measured values before answering.')
                    continue
                missing = ungrounded(text, sources)
                if not missing and text:
                    return dict(text=text, evidence=evidence(toolbox, text), provider=label, tools=sorted(set(used)), grounded=True)
                if corrected:
                    break
                corrected = True
                chat.user('These numbers are not in any tool result: ' + ', '.join(missing[:12]) +
                          '. Rewrite the answer using only values copied exactly from tool results, or call another tool.')
        except ProviderError as error:
            self.probe_cache = None
            if str(error).startswith('429'):
                limit = (" Gemini's free daily limit resets at midnight Pacific time." if choice['provider'] == 'gemini' else '')
                return fallback(review, question, f'{chat.label} usage limit reached.{limit}')
            return fallback(review, question, f'{chat.label} did not respond ({error}).')
        return fallback(review, question, 'The AI answer included numbers that were not measured, so it was not shown.')

def strip_thinking(text):
    return re.sub(r'<think>.*?</think>', '', text or '', flags=re.S).strip()


def clean_history(history):
    turns = []
    for item in (history or [])[-MAX_HISTORY:]:
        if not isinstance(item, dict) or item.get('role') not in ('user', 'assistant') or not isinstance(item.get('text'), str):
            continue
        turns.append((item['role'], item['text'][:2000]))
    while turns and turns[0][0] == 'assistant':
        turns.pop(0)  # Some providers reject a conversation that starts with an answer.
    return turns


def evidence(toolbox, text):
    """Replay links for the splits the answer mentions, in the order mentioned."""
    found = []
    for label, row in toolbox.seen:
        match = re.search(_label_pattern(label), text, re.I)
        if match:
            found.append((match.start(), label, row))
    items = []
    for _, label, row in sorted(found)[:4]:
        gap = (f"{row['delta']:+.2f} s relative to the selected attempt." if row['delta'] is not None
               else f"{row['current']['seconds']:.2f} s recorded.")
        items.append(dict(label=label, time=row['current']['start'], detail=gap, notes=row.get('evidence', [])))
    return items


def fallback(review, question, reason):
    result = answer(review, question)
    result['provider'] = 'Built-in answers' + (f' · {reason}' if reason else '')
    result['grounded'] = True
    return result
