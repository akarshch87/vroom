import { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, ChevronRight, MapPin, Play, Pause, Radio } from 'lucide-react';
import { call, classPI, clock, delta, number, raceDate, type EngineerAi, type Run } from './model';
import { CourseMap, Traces } from './EngineerPlots';
import './engineer.css';

export type Setup = [number, number, number];
type Vehicle = { drivetrain: number | null; cylinders: number | null; category: number | null; redline: number | null;
  idle: number | null; peak_rpm: number; peak_power: number; peak_torque: number; peak_boost: number; top_speed: number };
export type Meter = [number, number, number, number, number, number, number, number, number];
export type Bend = { number: number; start: number; end: number; apex: number; kind: string; angle: number };
type Note = { label: string; change: number | null; unit: string; confidence: string };
type Report = { text: string; provider: string; grounded?: boolean; tools?: string[];
  evidence: { label: string; time: number; detail: string; notes: Note[] }[] };
type Turn = { question: string; result?: Report; error?: string };
type Metrics = Record<string, number | boolean | null> & { valid: boolean; start: number; seconds: number };
type Split = { start: number; end: number; number: number; corner: number | null; current: Metrics | null; reference: Metrics | null;
  delta: number | null; evidence: Note[] };
type Source = { key: string; session: string; start: number; seconds: number; config: Setup };
export type Analysis = { status: null; track: { route: [number, number][]; distance: number[]; corners: Bend[] };
  current: (Meter | null)[]; reference: (Meter | null)[]; curve: (number | null)[]; comparison: string | null;
  coverage: number; finish: number | null; residual: number | null; elapsed: number; config: Setup | null; reference_config: Setup | null;
  vehicle: Vehicle | null; reference_vehicle: Vehicle | null;
  splits: Split[]; debrief: Report; ideal: { raw: number; estimate: number | null; best: number; eligible: number;
    ghost: [number, number, number, number][]; sectors: Source[]; raw_sectors: Source[] } | null;
  profile: { trends: { config: Setup; count: number; best: number; first: number; latest: number }[];
    patterns: { label: string; occurrences: number }[] };
  models: { version: number; status: string; rows: number; sessions: number; available: number;
    validation: { count: number; model: { mae: number; rmse: number }; baseline: { mae: number; rmse: number } } | null;
    clusters: { score: number; clusters: { label: string; count: number }[] } | null;
    predictions: { corner: number; seconds: number; measured: number; start: number; largest_effect: string }[];
    anomalies: { corner: number; metric: string; value: number; median: number; start: number }[] } };
const tabs = ['Overview', 'Corner explorer', 'Comparison', 'Theoretical best', 'Race engineer', 'Driver profile'] as const;
const title = (row: Split) => row.corner ? `Turn ${row.corner}` : `Straight ${row.number}`;
const time = (seconds: number | null) => seconds == null ? '—' : clock(seconds, true);
const setup = (value: Setup | null) => value ? classPI(value[1], value[2]) || 'PI unavailable' : 'Setup unavailable';
const gap = (value: number | null) => <strong className={value == null || Math.abs(value) < .005 ? '' : value < 0 ? 'gain' : 'loss'}>
  {value == null ? '—' : delta(value)}</strong>;
const seconds = (value: number) => `${number(value, 2)} s`;
const groups: [string, string, string?][] = [
  ['entry_speed', 'Entry speed', 'mph'], ['min_speed', 'Minimum speed', 'mph'], ['exit_speed', 'Exit speed', 'mph'],
  ['brake_at', 'Brake onset from entry', 'm'], ['brake_duration', 'Braking duration', 's'], ['brake_peak', 'Peak brake', '%'],
  ['throttle_at', 'Throttle pickup from entry', 'm'], ['throttle_peak', 'Peak throttle', '%'], ['gear', 'Most used gear'],
  ['start_rpm', 'Entry RPM'], ['end_rpm', 'Exit RPM'], ['steering_peak', 'Peak steering', '%'], ['corrections', 'Steering reversals'],
  ['slip_ratio', 'Peak slip ratio'], ['slip_angle', 'Peak slip angle'], ['lateral', 'Peak lateral acceleration', 'm/s²'],
  ['longitudinal', 'Peak longitudinal acceleration', 'm/s²'], ['suspension', 'Suspension travel range', 'cm'],
  ['line_error', 'Mean distance from course', 'm'], ['collision', 'Collision signal'],
];
function measurement(value: number | boolean | null | undefined, unit = '') {
  if (value == null) return '—';
  if (typeof value === 'boolean') return value ? 'Observed' : 'None observed';
  return number(value * (unit === 'mph' ? 2.236936 : unit === '%' || unit === 'cm' ? 100 : 1), 2) + (unit ? ` ${unit}` : '');
}
function Evidence({ report, seek }: { report: Report; seek: (time: number) => void }) {
  return <div className="eng-debrief"><p>{report.text}</p>{report.evidence.length > 0 && <details open>
    <summary>Supporting telemetry</summary>{report.evidence.map(item => <div key={item.label} className="eng-evidence">
      <button className="eng-row" onClick={() => seek(item.time)}><b>{item.label}</b><span>{item.detail}</span><ArrowUpRight size={14} /></button>
      {item.notes.map(note => <small key={note.label}>{note.label}{note.change != null ? ` · ${number(note.change, 2)} ${note.unit}` : ''} · {note.confidence} confidence</small>)}
    </div>)}</details>}</div>;
}

export function RaceEngineer({ run, reference, runs, seek, openDrive, revision, replayTime }: {
  run: Run; reference?: Run; runs: Run[]; seek: (time: number, scroll?: boolean) => void;
  openDrive: (session: string, time: number) => void; revision: number; replayTime: number;
}) {
  const [tab, setTab] = useState<typeof tabs[number]>('Overview');
  const [scope, setScope] = useState('car');
  const [cursor, setCursor] = useState(0);
  const [turn, setTurn] = useState(1);
  const [mapMode, setMapMode] = useState<'speed' | 'delta'>('delta');
  const [trace, setTrace] = useState<'pace' | 'inputs'>('pace');
  const [playing, setPlaying] = useState(false);
  const [ghostClock, setGhostClock] = useState<number | null>(null);
  const [question, setQuestion] = useState('');
  const [pending, setPending] = useState(false);
  const [conversation, setConversation] = useState<{ key: string; turns: Turn[] }>();
  const [assistant, setAssistant] = useState<EngineerAi>();
  const [loaded, setLoaded] = useState<{ key: string; result: Analysis | { status: string } }>();
  const key = `${run.key}|${reference?.key}|${scope}|${revision}`;
  const result = loaded?.key === key ? loaded.result : undefined;
  const data = result?.status === null ? result : undefined;
  const duration = data?.ideal?.estimate;
  const timed = useMemo(() => (data?.current ?? []).flatMap((sample, i) => sample ? [{ index: i, time: sample[4] }] : []), [data]);
  useEffect(() => {
    if (!timed.length) return;
    let low = 0, high = timed.length - 1;
    while (high - low > 1) {
      const middle = (low + high) >>> 1;
      if (timed[middle].time <= replayTime) low = middle;
      else high = middle;
    }
    setCursor(replayTime - timed[low].time < timed[high].time - replayTime ? timed[low].index : timed[high].index);
  }, [timed, replayTime]);
  useEffect(() => {
    let active = true;
    void call<Analysis | { status: string }>('raceEngineer', run.key, reference?.key ?? null, scope)
      .then(result => { if (active) setLoaded({ key, result }); })
      .catch(error => { if (active) setLoaded({ key, result: { status: String(error.message ?? error) } }); });
    return () => { active = false; };
  }, [key, run.key, reference?.key, scope]);
  useEffect(() => {
    if (!playing || duration == null || tab !== 'Theoretical best') return;
    let handle = 0;
    const start = performance.now() - ((ghostClock ?? 0) >= duration ? 0 : (ghostClock ?? 0) * 1000);
    function animate(now: number) {
      const next = Math.min(duration!, (now - start) / 1000);
      setGhostClock(next);
      if (next < duration!) handle = requestAnimationFrame(animate);
      else setPlaying(false);
    }
    handle = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(handle);
  }, [playing, duration, tab]);
  const differences = useMemo(() => (data?.splits ?? []).filter(row => row.delta != null && Math.abs(row.delta) > .04)
    .sort((a, b) => Math.abs(b.delta!) - Math.abs(a.delta!)).slice(0, 5), [data]);
  useEffect(() => {
    if (tab !== 'Race engineer') return;
    let active = true;
    void call<EngineerAi>('engineerAi').then(value => { if (active) setAssistant(value); }).catch(() => {});
    return () => { active = false; };
  }, [tab]);
  const turns = conversation?.key === key ? conversation.turns : [];
  async function ask(text: string) {
    text = text.trim();
    if (!text || pending) return;
    // Earlier answers give the model context for follow-ups like "and the next corner?"
    const history = turns.flatMap(turn => turn.result ? [{ role: 'user', text: turn.question }, { role: 'assistant', text: turn.result.text }] : []);
    const asked = [...turns, { question: text }];
    setConversation({ key, turns: asked });
    setQuestion('');
    setPending(true);
    let answered: Turn;
    try { answered = { question: text, result: await call<Report>('raceEngineerAsk', run.key, reference?.key ?? null, scope, text, history) }; }
    catch (error) { answered = { question: text, error: String((error as Error)?.message ?? error) }; }
    setConversation({ key, turns: [...turns, answered] });
    setPending(false);
  }
  if (!data) return <section className="engineer eng-loading" aria-live="polite"><h2>Race engineer</h2>
    <p>{result?.status ?? 'Mapping saved telemetry…'}</p></section>;

  const corner = tab === 'Corner explorer' ? data.track.corners.find(item => item.number === turn) ?? data.track.corners[0] : undefined;
  const split = corner && data.splits.find(row => row.corner === corner.number);
  const ideal = data.ideal;
  const isIdeal = tab === 'Theoretical best';
  const hasMap = tab !== 'Race engineer' && tab !== 'Driver profile';
  const selected = Math.max(corner?.start ?? 0, Math.min(corner?.end ?? data.current.length - 1, cursor));
  const selectedPoint = data.current[selected];
  const replay = (t: number) => seek(t, true);
  const point = (i: number) => {
    setCursor(i);
    const packet = data.current[i];
    if (packet) seek(packet[4]);
  };
  const marker = (bend: Bend) => { setTurn(bend.number); setTab('Corner explorer'); point(bend.apex); };
  const rows = (splits: Split[]) => splits.map(row => <button type="button" className="eng-row" key={row.number}
    disabled={!row.current?.valid} onClick={() => {
      if (row.corner) setTurn(row.corner);
      setTab(row.corner ? 'Corner explorer' : 'Comparison');
      point(row.start);
    }}><span>{title(row)}</span><span>{row.current?.valid ? seconds(row.current.seconds) : 'Incomplete data'}</span>{gap(row.delta)}<ChevronRight size={14} /></button>);
  return <section className="engineer" aria-label="Race Engineer workspace">
    <header className="eng-head"><div><h2>Race engineer</h2><p className="eng-car">{run.car_name ?? (run.car == null ? 'Unknown car' : `Car ${run.car}`)}
      {data.config && <span className="eng-class-pi">{setup(data.config)}</span>}</p></div>
      <span><Radio size={14} /> {number(data.coverage * 100)}% route coverage</span></header>
    <nav className="eng-nav" aria-label="Analysis views">{tabs.map(item => <button key={item} aria-pressed={tab === item}
      onClick={() => { setTab(item); setPlaying(false); setGhostClock(null); }}>{item}</button>)}</nav>
    {data.reference_config && data.config?.join() !== data.reference_config.join() && <p className="eng-notice">
      Different vehicle or performance index. {setup(data.config)} / {setup(data.reference_config)}</p>}
    {data.comparison && data.finish == null && <p className="eng-notice">A reliable full-route alignment is needed to compare finishes.</p>}
    {data.residual != null && Math.abs(data.residual) > .05 && <p className="eng-notice">{seconds(Math.abs(data.residual))} of the finish gap falls in splits with incomplete telemetry.</p>}
    {tab === 'Overview' && <div className="eng-summary"><div><span>Race time</span><strong>{time(data.elapsed)}</strong></div>
      <div><span>Gap to reference</span>{gap(data.finish)}</div><div><span>Compatible sector best</span><strong>{time(ideal?.estimate ?? null)}</strong></div></div>}
    {hasMap && <div className="eng-grid"><div>
      {tab === 'Corner explorer' && <label className="eng-select">Corner<select value={corner?.number ?? ''} onChange={e => {
        const next = data.track.corners.find(item => item.number === +e.target.value);
        if (next) marker(next);
      }}><option value="" disabled>No detected turns</option>{data.track.corners.map(item => <option key={item.number} value={item.number}>Turn {item.number} · {item.kind}</option>)}</select></label>}
      <div className="eng-map"><div className="eng-toolbar"><span><MapPin size={15} /> {corner ? `Turn ${corner.number} · ${number(Math.abs(corner.angle))}°` : 'Course map'}</span>
        {isIdeal ? <button className="eng-action" disabled={!ideal?.ghost.length} onClick={() => setPlaying(!playing)}>
          {playing ? <Pause size={14} /> : <Play size={14} />}{playing ? 'Pause' : 'Play ghost'}</button>
          : <div className="eng-toggle"><button aria-pressed={mapMode === 'speed' || !data.comparison} onClick={() => setMapMode('speed')}>Speed</button>
            <button disabled={!data.comparison} aria-pressed={mapMode === 'delta' && !!data.comparison} onClick={() => setMapMode('delta')}>Time gap</button></div>}</div>
        <CourseMap data={data} cursor={selected} corner={corner} mode={isIdeal ? 'ideal' : data.comparison ? mapMode : 'speed'}
          select={point} marker={marker} ghostClock={ghostClock} />
        <div className="eng-toolbar eng-map-foot"><span>{isIdeal ? 'Gold · synthetic ghost' : data.comparison ? 'Blue · reference line' : 'Red to green · speed'}</span>
          <button className="eng-action" disabled={!selectedPoint} onClick={() => selectedPoint && replay(selectedPoint[4])}>Open in replay <ArrowUpRight size={14} /></button></div></div>
      {tab !== 'Overview' && <><div className="eng-toolbar eng-trace-head"><span>Telemetry traces</span><div className="eng-toggle">
        <button aria-pressed={trace === 'pace'} onClick={() => setTrace('pace')}>Pace</button><button aria-pressed={trace === 'inputs'} onClick={() => setTrace('inputs')}>Inputs</button></div></div>
        <Traces data={data} cursor={selected} corner={corner} mode={trace} ideal={isIdeal} select={point} /></>}
    </div><div className="eng-side">
      {tab === 'Overview' && <><h3>Debrief</h3><Evidence report={data.debrief} seek={replay} /><h3>Largest split differences</h3>
        {differences.length ? rows(differences) : <p className="eng-muted">A comparable reference reveals where you gained or lost time.</p>}
        <VehicleDetails data={data} reference={reference} /></>}
      {tab === 'Comparison' && <><h3>Sector timing</h3>{rows(data.splits)}<VehicleDetails data={data} reference={reference} /></>}
      {tab === 'Corner explorer' && <><h3>{corner ? `Turn ${corner.number} · ${corner.kind}` : 'Corner measurements'}</h3>
        {split?.current ? <><p>{gap(split.delta)}</p><table className="eng-table"><thead><tr><th>Measurement</th><th>Attempt</th><th>Reference</th></tr></thead>
          <tbody>{groups.map(([key, label, unit]) => <tr key={key}><th scope="row">{label}</th><td>{measurement(split.current?.[key], unit)}</td>
            <td>{measurement(split.reference?.[key], unit)}</td></tr>)}</tbody></table></> : <p className="eng-muted">No reliable telemetry for this turn.</p>}</>}
      {isIdeal && <><label className="eng-select">Eligible vehicles<select value={scope} onChange={e => { setPlaying(false); setGhostClock(null); setScope(e.target.value); }}>
        <option value="car">Current car</option><option value="class">Current class</option><option value="all">All cars</option></select></label>
        <h3>Best sectors</h3>{ideal ? <><dl className="eng-total"><div><dt>Raw sector sum</dt><dd>{time(ideal.raw)}</dd></div>
          <div><dt>Compatible synthetic time</dt><dd>{time(ideal.estimate)}</dd></div><div><dt>Best recorded</dt><dd>{time(ideal.best)}</dd></div></dl>
          <p className="eng-muted">{ideal.eligible} eligible {ideal.eligible === 1 ? 'attempt' : 'attempts'}. Select a sector to open its source.</p>
          {(ideal.sectors.length ? ideal.sectors : ideal.raw_sectors).map((source, i) => {
            const attempt = runs.find(item => item.key === source.key);
            return <button className="eng-row" key={i} onClick={() => openDrive(source.session, source.start)}><b>{title(data.splits[i])}</b>
              <span>{attempt ? raceDate(attempt.started_at) : setup(source.config)}</span><strong>{seconds(source.seconds)}</strong><ArrowUpRight size={14} /></button>;
          })}</> : <p className="eng-muted">A complete set of clean, aligned sectors is needed.</p>}</>}
    </div></div>}
    {tab === 'Race engineer' && <div className="eng-question">
      <div className="eng-ai-status" role="status"><span className={assistant?.active ? 'on' : ''} />
        {assistant ? assistant.active ? `${assistant.provider === 'ollama' ? 'Local AI' : 'Cloud AI'} · ${assistant.model}`
          : `Built-in answers · ${assistant.message ?? 'No AI model available.'}` : 'Checking for an AI model…'}</div>
      <div className="eng-thread" aria-live="polite">
        {!turns.length && <div className="eng-turn"><Evidence report={data.debrief} seek={replay} /></div>}
        {turns.map((turn, i) => <div className="eng-turn" key={i}><p className="eng-asked">{turn.question}</p>
          {turn.result ? <><Evidence report={turn.result} seek={replay} /><small className="eng-muted">{turn.result.provider}
            {turn.result.tools?.length ? ` · checked ${turn.result.tools.map(name => name.replaceAll('_', ' ')).join(', ')}` : ''}</small></>
            : turn.error ? <p role="alert" className="loss">{turn.error}</p> : <p className="eng-muted eng-thinking">Reading your telemetry…</p>}</div>)}
      </div>
      {!turns.length && <div className="eng-suggestions">
        {['Where did I lose time?', 'What should I fix first?', 'How have I improved?', 'What is my theoretical best?'].map(text =>
          <button key={text} disabled={pending} onClick={() => void ask(text)}>{text}</button>)}</div>}
      <form onSubmit={event => { event.preventDefault(); void ask(question); }}><input value={question} maxLength={500}
        placeholder={turns.length ? 'Ask a follow-up' : 'Ask about a turn, your braking, or how to go faster'} aria-label="Question for the race engineer"
        onChange={event => setQuestion(event.target.value)} />
        <button disabled={pending || !question.trim()} className="eng-action">{pending ? 'Thinking…' : 'Ask'}</button>
        {turns.length > 0 && <button type="button" disabled={pending} className="eng-action" onClick={() => setConversation(undefined)}>New chat</button>}</form>
    </div>}
    {tab === 'Driver profile' && <Profile data={data} seek={replay} />}
  </section>;
}

const vehicleFields: [keyof Vehicle, string, (value: number) => string][] = [
  ['drivetrain', 'Drivetrain', value => ['FWD', 'RWD', 'AWD'][value] ?? '—'],
  ['cylinders', 'Cylinders', value => value > 0 ? number(value) : '—'],
  ['redline', 'Engine max RPM', value => value > 0 ? number(value) : '—'],
  ['idle', 'Engine idle RPM', value => value > 0 ? number(value) : '—'],
  ['peak_rpm', 'Peak observed RPM', value => number(value)],
  ['peak_power', 'Peak observed power', value => number(value / 745.699872, 1) + ' hp'],
  ['peak_torque', 'Peak observed torque', value => number(value, 1) + ' Nm'],
  ['peak_boost', 'Peak observed boost', value => number(value, 1) + ' psi'],
  ['top_speed', 'Peak observed speed', value => number(value * 2.236936, 1) + ' mph'],
  ['category', 'Forza car group ID', value => number(value)],
];

function VehicleDetails({ data, reference }: { data: Analysis; reference?: Run }) {
  if (!data.vehicle) return null;
  const cell = (vehicle: Vehicle | null, key: keyof Vehicle, format: (value: number) => string) => {
    const value = vehicle?.[key];
    return value == null ? '—' : format(value);
  };
  return <details className="eng-vehicle"><summary>Vehicle telemetry <span className="eng-class-pi">{setup(data.config)}</span></summary>
    {reference && <p className="eng-muted">Reference · {raceDate(reference.started_at)} · {reference.car_name ?? `Car ${reference.car ?? 'unknown'}`} · {setup(data.reference_config)}</p>}
    <table className="eng-table"><thead><tr><th>Vehicle spec</th><th>Attempt</th>{reference && <th>Reference</th>}</tr></thead><tbody>
      {vehicleFields.map(([key, label, format]) => <tr key={key}><th scope="row">{label}</th><td>{cell(data.vehicle, key, format)}</td>
        {reference && <td>{cell(data.reference_vehicle, key, format)}</td>}</tr>)}
    </tbody></table>
  </details>;
}

function Profile({ data, seek }: { data: Analysis; seek: (time: number) => void }) {
  const { profile, models } = data;
  return <div className="eng-grid eng-profile"><div><h3>Performance by setup</h3>
    {profile.trends.map(item => <div className="eng-trend" key={item.config.join()}><b>{setup(item.config)}</b>
      <span>{item.count} {item.count === 1 ? 'finish' : 'finishes'} · Best {time(item.best)}</span><span>First {time(item.first)} · Latest {time(item.latest)}</span></div>)}
    {!profile.trends.length && <p className="eng-muted">Complete a recorded race to build your profile.</p>}
    <h3>Recurring telemetry differences</h3>{profile.patterns.map(item => <p key={item.label}>{item.label} · {item.occurrences} splits</p>)}
    {!profile.patterns.length && <p className="eng-muted">More comparable finishes are needed to identify patterns.</p>}</div>
    <div><h3>Local driving models</h3><p>{models.status[0].toUpperCase() + models.status.slice(1)} · Version {models.version}</p>
      <p className="eng-muted">{models.available} measured corners · {models.rows} prior observations · {models.sessions} prior sessions</p>
      {models.validation && <table className="eng-table"><thead><tr><th>Holdout · {models.validation.count} corners</th><th>Model</th><th>Median</th></tr></thead>
        <tbody><tr><th>MAE</th><td>{seconds(models.validation.model.mae)}</td><td>{seconds(models.validation.baseline.mae)}</td></tr>
          <tr><th>RMSE</th><td>{seconds(models.validation.model.rmse)}</td><td>{seconds(models.validation.baseline.rmse)}</td></tr></tbody></table>}
      {models.clusters && <><h4>Behavior clusters · silhouette {number(models.clusters.score, 2)}</h4>
        {models.clusters.clusters.map((item, i) => <p key={i}>{item.label} · {item.count} corners</p>)}</>}
      {models.predictions.map(item => <button key={item.corner} className="eng-row" onClick={() => seek(item.start)}><b>Turn {item.corner}</b>
        <span>Expected {seconds(item.seconds)} · Observed {seconds(item.measured)} · {item.largest_effect.replaceAll('_', ' ')}</span><ArrowUpRight size={14} /></button>)}
      {models.anomalies.map(item => <button key={`${item.corner}-${item.metric}`} className="eng-row" onClick={() => seek(item.start)}><b>Turn {item.corner}</b>
        <span>High {item.metric.replaceAll('_', ' ')} · {number(item.value, 2)} vs {number(item.median, 2)}</span><ArrowUpRight size={14} /></button>)}
    </div></div>;
}
