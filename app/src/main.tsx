import { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, CarFront, ChartNoAxesColumn, Clapperboard, Ellipsis, Flag, Gauge, LibraryBig, PanelLeftClose, PanelLeftOpen, Radio, Search, Settings as SettingsIcon, Star, X } from 'lucide-react';
import { Replay } from './Replay';
import { Cockpit } from './Telemetry';
import { Races } from './Races';
import { Settings } from './Settings';
import { call, clock, date, delta, displayName, drivingTime, number, raceDate, raceStatus,
  type Car, type Drive, type LapReference, type MapImage, type RaceCandidate, type RaceCourse, type RaceSelection,
  type Sample, type Session, type State } from './model';
import './style.css';

type Page = 'Replay' | 'Live HUD' | 'Race log' | 'Garage' | 'Lifetime stats' | 'Settings';
const nav = [
  { name: 'Replay', icon: Clapperboard }, { name: 'Live HUD', icon: Gauge },
  { name: 'Race log', icon: Flag }, { name: 'Garage', icon: CarFront },
  { name: 'Lifetime stats', icon: ChartNoAxesColumn }, { name: 'Settings', icon: SettingsIcon }
] as const;

const pagePaths: Record<Page, string> = { Replay: 'replay', 'Live HUD': 'live', 'Race log': 'race-log',
  Garage: 'garage', 'Lifetime stats': 'stats', Settings: 'settings' };

function readLocation() {
  const [path, query] = window.location.hash.slice(1).split('?');
  const page = nav.find(item => pagePaths[item.name] === path)?.name ?? 'Replay';
  const params = new URLSearchParams(query);
  const time = Number(params.get('at'));
  return { page, race: { raceId: params.get('race') || undefined, attempt: params.get('attempt') || undefined },
    replay: { id: params.get('drive') || '', time: params.has('at') && Number.isFinite(time) ? Math.max(0, time) : undefined } };
}

function writeLocation(page: Page, params: Record<string, string | undefined> = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
  const hash = '#' + pagePaths[page] + (query.size ? '?' + query.toString() : '');
  if (window.location.hash !== hash) window.history.pushState(null, '', hash);
}

function Modal({ title, close, children }: { title: string; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} onCancel={close}>
    <div className="dialog-head"><h2>{title}</h2><button className="icon-button" aria-label="Close" onClick={close}><X size={20} /></button></div>
    {children}
  </dialog>;
}

function DriveSettings({ drive, close, update, fail, toRaces, candidates }: { drive: Drive; close: () => void;
  update: () => Promise<void>; fail: (error: unknown) => void; toRaces: (selection: RaceSelection) => void;
  candidates: RaceCandidate[] }) {
  const [name, setName] = useState(drive.name);
  const [note, setNote] = useState(drive.note);
  const [offset, setOffset] = useState(String(drive.clip?.offset ?? 0));
  const [busy, setBusy] = useState(false);
  const [catalog, setCatalog] = useState<RaceCourse[]>();
  const [candidate, setCandidate] = useState('');
  const [course, setCourse] = useState('');
  const openAssignment = () => {
    setBusy(true);
    void call<RaceCourse[]>('raceCatalog').then(items => {
      setCatalog(items.sort((a, b) => a.name.localeCompare(b.name)));
      const initial = candidates.find(item => !item.race_id) ?? candidates[0];
      setCandidate(initial?.key ?? '');
      setCourse(initial?.race_id ?? '');
    }).catch(fail).finally(() => setBusy(false));
  };
  const linkRace = () => {
    setBusy(true);
    void call<{ key: string; race_id: string }>('raceName', candidate, course).then(result => {
      close();
      toRaces({ raceId: result.race_id, attempt: result.key });
    }).catch(fail).finally(() => setBusy(false));
  };
  return <Modal title="Drive details" close={close}>
    <form className="dialog-form" onSubmit={event => {
      event.preventDefault();
      setBusy(true);
      void (async () => {
        await call('memory', drive.session.id, { name, note });
        if (drive.clip && Number(offset) !== drive.clip.offset) await call('sync', drive.session.id, Number(offset));
        await update();
        close();
      })().catch(fail).finally(() => setBusy(false));
    }}>
      <label>Name<input value={name} maxLength={80} placeholder="Name this drive" onChange={e => setName(e.target.value)} /></label>
      <label>Notes<textarea value={note} maxLength={4000} rows={3} placeholder="What do you want to remember?" onChange={e => setNote(e.target.value)} /></label>
      {drive.clip && <label>Video starts at (drive seconds)<input type="number" required step=".01" value={offset} onChange={e => setOffset(e.target.value)} />
        {drive.clip.estimated && <small>Estimated from the saved recording.</small>}</label>}
      {catalog && <fieldset className="race-assignment">
        <legend>Identify race</legend>
        <label>Attempt<select value={candidate} onChange={event => {
          setCandidate(event.target.value);
          setCourse(candidates.find(item => item.key === event.target.value)?.race_id ?? '');
        }}>
          {candidates.map(item => <option key={item.key} value={item.key}>{raceDate(item.started_at)} · {raceStatus[item.status]}</option>)}
        </select></label>
        <label>Official race<select value={course} onChange={event => setCourse(event.target.value)}>
          <option value="">Choose a race</option>
          {catalog.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <div className="dialog-actions"><button type="button" onClick={() => setCatalog(undefined)}>Cancel</button>
          <button type="button" disabled={busy || !candidate || !course} onClick={linkRace}>Link attempt</button></div>
      </fieldset>}
      <div className="dialog-actions">
        {!catalog && !!candidates.length && <button type="button" disabled={busy} onClick={openAssignment}><Flag size={16} /> Identify race</button>}
        <button className="primary" disabled={busy}>Save drive</button>
      </div>
    </form>
  </Modal>;
}

function Garage({ fail }: { fail: (error: unknown) => void }) {
  const [cars, setCars] = useState<Car[]>([]);
  const [editing, setEditing] = useState<Car | null>(null);
  const [name, setName] = useState('');
  const refresh = () => call<Car[]>('garage').then(setCars).catch(fail);
  useEffect(() => { void refresh(); }, []);
  return <><div className="garage-grid">
    {cars.map(car => <section className="card garage-card" key={car.car_ordinal}>
      <CarFront size={24} /><h2>{car.name}</h2>
      <div className="mini-metrics"><span>Time driving <b>{drivingTime(car.driving_seconds ?? car.duration_seconds)}</b></span><span>Distance <b>{number(car.distance_miles, 1)} mi</b></span>
        <span>Top speed <b>{number(car.max_speed_mph)} mph</b></span></div>
      <button onClick={() => { setName(car.name); setEditing(car); }}>Edit car name</button>
    </section>)}
    {!cars.length && <section className="card empty roomy"><CarFront size={32} /><strong>No cars recorded yet</strong></section>}
  </div>
  {editing && <Modal title="Edit car name" close={() => setEditing(null)}>
    <form className="dialog-form" onSubmit={e => { e.preventDefault(); void call('carName', editing.car_ordinal, name)
      .then(() => { setEditing(null); return refresh(); }).catch(fail); }}>
      <label>Car name<input value={name} maxLength={150} onChange={e => setName(e.target.value)} /></label><button className="primary">Save name</button>
    </form>
  </Modal>}</>;
}

const totalDriving = (drives: Session[]) => drives.reduce((sum, drive) => sum + (drive.driving_seconds ?? drive.duration_seconds), 0);

function Stats({ drives, active }: { drives: Session[]; active: number }) {
  const miles = drives.reduce((sum, drive) => sum + drive.distance_miles, 0);
  const fastest = Math.max(0, ...drives.map(drive => drive.max_speed_mph));
  const cars = new Set(drives.flatMap(drive => drive.car_ordinal == null ? [] : [drive.car_ordinal])).size;
  return <div className="stat-grid">
    {[['Time driving', drivingTime(totalDriving(drives) + active)], ['Distance', number(miles, 1) + ' mi'],
      ['Top speed', number(fastest) + ' mph'], ['Cars driven', cars], ['Favorites', drives.filter(d => d.favorite).length]].map(([label, value]) =>
      <section className="card big-stat" key={label}><span>{label}</span><strong>{value}</strong></section>)}
  </div>;
}

function Live({ state, trail, fail }: { state: State | null; trail: Sample[]; fail: (error: unknown) => void }) {
  const reference = useRef<{ run?: LapReference; index: number; last: number }>({ index: 0, last: 0 });
  const [history, setHistory] = useState<LapReference[]>([]);
  const [pace, setPace] = useState<number | null>(null);
  const point = state?.latest;
  useEffect(() => {
    let active = true;
    void call<LapReference[]>('raceLapReferences').then(runs => {
      if (active) setHistory(runs.filter(run => run.path.length));
    }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [fail]);
  useEffect(() => {
    let match = reference.current;
    const lap = point?.current_lap_s ?? 0;
    if (!point || !lap) {
      reference.current = { index: 0, last: 0 };
      setPace(null);
      return;
    }
    const distance = (p: { x: number; z: number }) => Math.hypot(p.x - point.x, p.z - point.z);
    if (lap < 2.5 && (!match.run || lap < match.last)) {
      const run = history.filter(run => run.car === point.car_ordinal && distance(run.path[0]) < 65)
        .sort((a, b) => a.elapsed - b.elapsed)[0];
      match = reference.current = { run, index: 0, last: lap };
    }
    match.last = lap;
    const path = match.run?.path;
    if (!path) { setPace(null); return; }
    let closest = 45;
    let index = match.index;
    for (let i = Math.max(0, match.index - 4); i < Math.min(path.length, match.index + 10); i++) {
      const gap = distance(path[i]);
      if (gap < closest) { closest = gap; index = i; }
    }
    match.index = index;
    setPace(closest < 45 ? lap - (path[index].race_time ?? path[index].t - path[0].t) : null);
  }, [point, history]);
  return <div className="live-page">
    {!state?.receiving && <div className="notice"><Activity size={18} /> Waiting for data on 127.0.0.1:{state?.port ?? 5301}</div>}
    <Cockpit sample={point} trail={trail} showSlip />
    {state?.receiving && <section className="card pace-card">
      <div><h3>Best lap delta</h3><span className="muted">{reference.current.run?.car_name || 'Same car and route'}</span></div>
      <div className="pace-track">{pace !== null && <i style={{
        left: (pace < 0 ? 50 - Math.min(Math.abs(pace) * 12, 50) : 50) + '%',
        width: Math.min(Math.abs(pace) * 12, 50) + '%', background: pace < 0 ? 'var(--mint)' : '#fb7787'
      }} />}</div>
      <strong className={pace === null ? 'muted' : pace < 0 ? 'gain' : 'loss'}>{pace === null ? 'Waiting for a matching timed lap' : delta(pace)}</strong>
    </section>}
  </div>;
}

function App() {
  const [page, setPage] = useState(() => readLocation().page);
  const [sidebarOpen, setSidebarOpen] = useState(() => localStorage.getItem('vroom.sidebar') !== 'collapsed');
  const [sessions, setSessions] = useState<Session[]>([]);
  const [replay, setReplay] = useState(() => readLocation().replay);
  const [race, setRace] = useState<RaceSelection>(() => readLocation().race);
  const [drive, setDrive] = useState<Drive | null>(null);
  const [attempts, setAttempts] = useState<{ session: string; items: RaceCandidate[] }>();
  const [state, setState] = useState<State | null>(null);
  const [custom, setCustom] = useState<MapImage | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState(false);
  const [edit, setEdit] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [libraryLoaded, setLibraryLoaded] = useState(false);
  const [trail, setTrail] = useState<Sample[]>([]);
  const workspace = useRef<HTMLElement>(null);
  const replayPosition = useRef<number | undefined>(undefined);
  const trackReplay = useCallback((time: number) => { replayPosition.current = time; }, []);
  const selection = replay.id;
  const fail = useCallback((error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    setError(message.replace(/^Error invoking remote method '[^']+': Error: /, ''));
  }, []);
  const reload = useCallback(async () => {
    const rows = await call<Session[]>('sessions');
    setSessions(rows);
    setReplay(current => rows.some(item => item.id === current.id) ? current : { id: rows[0]?.id ?? '', time: undefined });
    setHistoryRevision(current => current + 1);
    setLibraryLoaded(true);
  }, []);
  useEffect(() => {
    const restore = () => {
      const next = readLocation();
      setPage(next.page);
      if (next.page === 'Race log') setRace(next.race);
      if (next.page === 'Replay' && next.replay.id) setReplay(next.replay);
      setEdit(false);
    };
    window.addEventListener('popstate', restore);
    window.addEventListener('hashchange', restore);
    return () => {
      window.removeEventListener('popstate', restore);
      window.removeEventListener('hashchange', restore);
    };
  }, []);
  useEffect(() => { workspace.current?.scrollTo(0, 0); }, [page]);
  useEffect(() => {
    void reload().catch(fail);
    void call<MapImage | null>('map').then(setCustom).catch(fail);
  }, [reload, fail]);
  useEffect(() => {
    let active = true;
    let done: ReturnType<typeof setTimeout>;
    let previous = '';
    let disconnected = false;
    async function poll() {
      try {
        const requestedAt = performance.now();
        const next = await call<State>('state');
        if (!active) return;
        setState(next);
        if (disconnected) {
          disconnected = false;
          setError('');
          await reload();
          void call<MapImage | null>('map').then(setCustom).catch(fail);
        }
        if (page === 'Live HUD') setTrail(items => next.latest ? [...items.slice(-20), next.latest] : []);
        const stamp = [next.session_id, next.capture, next.saving].join('/');
        if (previous && stamp !== previous) await reload();
        previous = stamp;
        const refreshMs = document.hidden ? 1000 : page === 'Live HUD' && next.receiving ? 1000 / 30
          : page === 'Live HUD' ? 150 : 800;
        if (active) done = setTimeout(poll, Math.max(0, refreshMs - (performance.now() - requestedAt)));
      } catch (error) {
        if (active) {
          disconnected = true;
          fail(error);
          done = setTimeout(poll, 2000);
        }
      }
    }
    void poll();
    return () => { active = false; clearTimeout(done); };
  }, [page, reload, fail]);
  const active = sessions.find(s => s.id === selection);
  const selectionKnown = !!active;
  const hasVideo = active?.video;
  useEffect(() => {
    if (page !== 'Replay' || !selectionKnown) return;
    let active = true;
    void call<Drive>('drive', selection).then(next => { if (active) setDrive(next); }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [page, selection, selectionKnown, revision, hasVideo, fail]);
  useEffect(() => {
    if (page !== 'Replay' || !selectionKnown) return;
    let active = true;
    void call<RaceCandidate[]>('raceCandidates', selection).then(items => {
      if (active) setAttempts({ session: selection, items: items.sort((a, b) => b.start_seconds - a.start_seconds) });
    }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [page, selection, selectionKnown, historyRevision, fail]);

  const shown = drive?.session.id === selection ? drive : null;
  const candidates = attempts?.session === selection ? attempts.items : [];
  const named = candidates.filter(item => item.race_id);
  const filtered = sessions.filter(s => (!filter || s.favorite) &&
    (displayName(s) + ' ' + (s.car || '') + ' ' + date(s.started_at)).toLowerCase().includes(search.toLowerCase()));
  const connection = state?.receiver_error ? 'Port unavailable' : state?.receiving ? 'Forza connected' : 'Waiting for Forza';
  const selectDrive = (id: string, time?: number) => {
    replayPosition.current = time;
    setReplay({ id, time });
    setPage('Replay');
    writeLocation('Replay', { drive: id, at: time == null ? undefined : String(time) });
  };
  const selectRace = (value: RaceSelection) => {
    setRace(value);
    setPage('Race log');
    writeLocation('Race log', { race: value.raceId, attempt: value.attempt });
  };
  const openLinkedRace = () => {
    const time = replayPosition.current ?? replay.time;
    const linked = named.find(item => time != null && item.start_seconds <= time && time <= item.end_seconds) ?? named[0];
    if (linked) selectRace({ raceId: linked.race_id ?? undefined, attempt: linked.key });
  };
  const navigate = (next: Page) => {
    if (next === 'Replay') selectDrive(selection, replay.time);
    else if (next === 'Race log') selectRace(race);
    else { setPage(next); writeLocation(next); }
  };
  const command = async (method: string) => {
    setBusy(true);
    try {
      const id = await call<string | null>(method);
      setState(await call<State>('state'));
      await reload();
      if (id && method === 'record') selectDrive(id);
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  };
  const note = error || state?.notice;
  return <>
    <div className="titlebar"><strong className="wordmark"><span>v</span>vroom</strong>
      <div className="titlebar-status">
        {state?.recording && <span className="record-badge"><i />Recording drive</span>}
        <span className={'status ' + (state?.receiving ? 'online' : state?.receiver_error ? 'offline' : '')}>
          <i />{connection}</span>
      </div>
    </div>
    <div className={'layout' + (sidebarOpen ? '' : ' sidebar-collapsed')}>
      <aside className="sidebar">
        <button type="button" className="icon-button sidebar-toggle" aria-label={sidebarOpen ? 'Collapse left sidebar' : 'Expand left sidebar'}
          aria-expanded={sidebarOpen} onClick={() => {
            localStorage.setItem('vroom.sidebar', sidebarOpen ? 'collapsed' : 'open');
            setSidebarOpen(!sidebarOpen);
          }}>{sidebarOpen ? <PanelLeftClose size={18} /> : <PanelLeftOpen size={18} />}</button>
        <nav aria-label="Vroom screens">{nav.map(({ name, icon: Icon }) => <button key={name} className={page === name ? 'nav-active' : ''}
          aria-label={name} title={name} aria-current={page === name ? 'page' : undefined} onClick={() => navigate(name)}><Icon size={18} strokeWidth={1.9} />{sidebarOpen && name}</button>)}</nav>
        {sidebarOpen && <><div className="library-head"><h2><LibraryBig size={17} /> {libraryLoaded ? drivingTime(totalDriving(sessions) + (state?.active_driving_seconds ?? 0)) + ' driven' : 'Time driving'}</h2><button className={'icon-button ' + (filter ? 'active' : '')} type="button"
          aria-label="Show favorites only" aria-pressed={filter} title="Favorites" onClick={() => setFilter(!filter)}><Star size={16} fill={filter ? 'currentColor' : 'none'} /></button></div>
        <label className="drive-search"><Search size={15} /><input aria-label="Search drives" placeholder="Search drives" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <div className="drive-list" aria-label="Saved drives">
          {filtered.map(s => <button key={s.id} className={'drive-item ' + (selection === s.id && page === 'Replay' ? 'selected' : '')} onClick={() => selectDrive(s.id)}>
            <div className="drive-icon">{s.video ? <Clapperboard size={16} /> : <CarFront size={16} />}</div>
            <span><b>{displayName(s)}</b><small>{date(s.started_at)} · {clock(s.duration_seconds)}</small></span>
            {s.favorite && <Star size={12} className="drive-star" fill="currentColor" />}
          </button>)}
          {!filtered.length && <p className="muted">{!libraryLoaded ? 'Loading drives…' : filter ? 'No favorite drives' : search ? 'No matching drives' : 'No saved drives'}</p>}
        </div>
        <div className="sidebar-footer"><Radio size={15} /> Data Out <code>{state?.port || 5301}</code></div></>}
      </aside>
      <main className="workspace" ref={workspace}>
        <header className="page-header">
          <div className="page-title">{page === 'Replay' && active &&
            <div className="breadcrumb">{active.video ? 'Gameplay & telemetry' : 'Route & telemetry'}</div>}
            <h1>{page === 'Replay' && active ? displayName(active) : page}</h1>
            {page === 'Replay' && active && <p>{[date(active.started_at), active.car && active.name ? active.car : '', clock(active.duration_seconds)].filter(Boolean).join('  ·  ')}</p>}
          </div>
          <div className="page-actions">
            <button disabled={busy || !state?.ffmpeg || state.saving} onClick={() => command('video')}><span className={'rec-dot ' + (state?.capture ? 'on' : '')} />
              {state?.saving ? 'Saving video…' : state?.capture ? 'Stop video' : 'Record video'}</button>
            <button className="primary" disabled={busy || !state || !!state.receiver_error} onClick={() => command('record')}>
              {state?.recording ? <><i className="stop-square" />Stop drive</> : <><Flag size={16} />Start drive</>}</button>
          </div>
        </header>
        {note && <div role="status" className="notice"><span>{note}</span>{error && <button className="icon-button" aria-label="Dismiss" onClick={() => setError('')}><X size={17} /></button>}</div>}
        {page === 'Replay' && (shown ? <Replay key={`${selection}:${revision}:${replay.time}`} drive={shown} custom={custom}
          startAt={replay.time} onPositionChange={trackReplay} actions={<>
            {!!named.length && <button type="button" onClick={openLinkedRace}>
              <Flag size={16} /> Open in race log</button>}
            <button onClick={() => { void call('memory', selection, { favorite: !shown.favorite }).then(() => {
              setDrive(current => current?.session.id === selection ? { ...current, favorite: !shown.favorite } : current);
              return reload();
            }).catch(fail); }} aria-pressed={shown.favorite}><Star size={16} fill={shown.favorite ? 'currentColor' : 'none'} />{shown.favorite ? 'Favorited' : 'Favorite'}</button>
            <button onClick={() => setEdit(true)}><Ellipsis size={17} /> Drive details</button>
          </>} /> : <section className="card empty roomy empty-replay">
          <div className="empty-emblem"><Clapperboard size={40} strokeWidth={1.35} /></div>
          <strong>{!libraryLoaded || selection ? 'Loading replay…' : 'Your drives appear here'}</strong>
          {libraryLoaded && !selection && <span>Start a drive in Forza with Data Out enabled.</span>}
          {state?.receiving && <button onClick={() => navigate('Live HUD')}>Open live HUD</button>}
        </section>)}
        {page === 'Live HUD' && <Live state={state} trail={trail} fail={fail} />}
        {page === 'Race log' && <Races state={state} fail={fail} custom={custom} openDrive={selectDrive}
          selected={race} select={selectRace} revision={historyRevision} />}
        {page === 'Garage' && <Garage fail={fail} />}
        {page === 'Lifetime stats' && <Stats drives={sessions} active={state?.active_driving_seconds ?? 0} />}
        {page === 'Settings' && <Settings fail={fail} custom={custom} setCustom={setCustom} state={state} />}
      </main>
    </div>
    {edit && shown && <DriveSettings drive={shown} close={() => setEdit(false)} fail={fail} candidates={candidates} toRaces={selectRace}
      update={async () => { await reload(); setRevision(prev => prev + 1); }} />}
  </>;
}

createRoot(document.getElementById('root')!).render(<App />);
