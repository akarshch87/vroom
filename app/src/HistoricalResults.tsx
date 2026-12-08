import { useState } from 'react';
import { History } from 'lucide-react';
import { call, clock, type HistoricalTime, type RaceCourse } from './model';

export function parseFinish(value: string) {
  const match = /^(?:(\d+):([0-5]\d)|(\d+))(?:\.(\d{1,3}))?$/.exec(value.trim());
  if (!match) return NaN;
  return Number(match[1] ?? 0) * 60 + Number(match[2] ?? match[3]) + Number('0.' + (match[4] ?? '0'));
}

export function HistoricalResults({ catalog, raceId, rows, fail, saved }: { catalog: RaceCourse[]; raceId?: string;
  rows: HistoricalTime[]; fail: (error: unknown) => void; saved: (rows: HistoricalTime[], raceId: string) => void }) {
  const [course, setCourse] = useState('');
  const [car, setCar] = useState('');
  const [source, setSource] = useState<HistoricalTime['source']>('rivals');
  const [finish, setFinish] = useState('');
  const [date, setDate] = useState('');
  const [busy, setBusy] = useState(false);
  const selected = course || raceId || '';
  const elapsed = parseFinish(finish);
  const visible = rows.filter(row => row.race_id === raceId);
  return <details className="card race-history-panel" open={visible.length ? true : undefined}>
    <summary><History size={16} /> Times entered by hand{visible.length > 0 && <span>{visible.length}</span>}</summary>
    <p className="muted">Add a time from a Forza results screen or Rivals leaderboard.</p>
    {visible.length > 0 && <div className="history-rows">
      {visible.map(row => <div key={JSON.stringify(row)}>
        <strong>{clock(row.elapsed, true)}</strong>
        <span>{row.source === 'rivals' ? 'Rivals lap' : 'Race finish'}{row.car && ' · ' + row.car}</span>
        {row.date && <time dateTime={row.date}>{row.date}</time>}
      </div>)}
    </div>}
    <form className="history-form" onSubmit={event => {
      event.preventDefault();
      if (!selected || !Number.isFinite(elapsed) || elapsed <= 0 || elapsed > 36000) return;
      setBusy(true);
      void call<HistoricalTime[]>('saveHistoricalTime', selected, car, source, elapsed, date || null)
        .then(results => { saved(results, selected); setFinish(''); setCourse(''); })
        .catch(fail).finally(() => setBusy(false));
    }}>
      <label className="race-field">Course<select value={selected} required onChange={event => setCourse(event.target.value)}>
        <option value="" disabled>Choose course</option>
        {catalog.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      <label className="race-field">Result type<select value={source} onChange={event => setSource(event.target.value as HistoricalTime['source'])}>
        <option value="rivals">Rivals lap</option><option value="race">Race finish</option>
      </select></label>
      <label className="race-field">Time<input value={finish} required placeholder="2:50.643" onChange={event => setFinish(event.target.value)} /></label>
      <label className="race-field">Car<input value={car} placeholder="Optional" maxLength={120} onChange={event => setCar(event.target.value)} /></label>
      <label className="race-field">Date<input type="date" value={date} onChange={event => setDate(event.target.value)} /></label>
      <button type="submit" disabled={busy || !selected || !Number.isFinite(elapsed) || elapsed <= 0 || elapsed > 36000}>Add time</button>
    </form>
  </details>;
}
