import { Component, useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, CarFront, Ellipsis, Flag, Search, Settings as SettingsIcon, Star, Trash2, X } from 'lucide-react';
import { Replay } from './Replay';
import { Cockpit, WheelDetails } from './Telemetry';
import { LiveMenu, LiveStatGrid, useLiveLayout } from './LiveStats';
import { Races } from './Races';
import { Settings } from './Settings';
import { call, clock, date, delta, displayName, drivingTime, number, raceDate, raceStatus,
  type Car, type Drive, type LapReference, type MapImage, type RaceCandidate, type RaceCourse, type RaceSelection,
  type Sample, type Session, type State } from './model';
import './style.css';
import './theme.css';
import { startPersonality } from './personality';

type Page = 'Drives' | 'Races' | 'Live' | 'Garage' | 'Stats' | 'Settings';
const nav: Page[] = ['Drives', 'Races', 'Live', 'Garage', 'Stats'];

// Hash paths predate the page names; keep them so saved links still open the right screen.
const pagePaths: Record<Page, string> = { Drives: 'replay', Live: 'live', Races: 'race-log',
  Garage: 'garage', Stats: 'stats', Settings: 'settings' };

function readLocation() {
  const [path, query] = window.location.hash.slice(1).split('?');
  const page = (Object.keys(pagePaths) as Page[]).find(name => pagePaths[name] === path) ?? 'Drives';
  const params = new URLSearchParams(query);
  const time = Number(params.get('at'));
  return { page, race: { raceId: params.get('race') || undefined, attempt: params.get('attempt') || undefined,
      view: (params.get('raceView') || undefined) as RaceSelection['view'] },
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
  const [confirming, setConfirming] = useState(false);
  const remove = () => {
    setBusy(true);
    void call('deleteDrive', drive.session.id).then(async () => { close(); await update(); })
      .catch(fail).finally(() => setBusy(false));
  };
  if (confirming) return <Modal title="Delete this drive?" close={close}>
    <div className="dialog-form delete-confirm">
      <p><b>{drive.name || date(drive.session.started_at)}</b> · {clock(drive.session.duration_seconds)}</p>
      <p>This permanently deletes its telemetry and race attempts{drive.clip ? ', and its video, including the copy in your recordings folder' : ''}.
        It can't be undone.</p>
      <div className="dialog-actions">
        <button type="button" disabled={busy} onClick={() => setConfirming(false)}>Keep drive</button>
        <button type="button" className="danger" disabled={busy} onClick={remove}><Trash2 size={16} /> {busy ? 'Deleting…' : 'Delete forever'}</button>
      </div>
    </div>
  </Modal>;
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
        <button type="button" className="danger-quiet" disabled={busy} onClick={() => setConfirming(true)}><Trash2 size={16} /> Delete drive</button>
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
      <div className="mini-metrics"><span title="Only the time the car was moving">Moving time <b>{drivingTime(car.driving_seconds ?? car.duration_seconds)}</b></span><span>Distance <b>{number(car.distance_miles, 1)} mi</b></span>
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

function groupByDay(drives: Session[]) {
  const days = new Map<string, Session[]>();
  const today = new Date().toDateString();
  const yesterday = new Date(Date.now() - 864e5).toDateString();
  for (const drive of drives) {
    const day = new Date(drive.started_at);
    const label = day.toDateString() === today ? 'Today' : day.toDateString() === yesterday ? 'Yesterday'
      : day.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: day.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' });
    days.set(label, [...days.get(label) ?? [], drive]);
  }
  return [...days.entries()];
}

const totalDriving = (drives: Session[]) => drives.reduce((sum, drive) => sum + (drive.driving_seconds ?? drive.duration_seconds), 0);

function Stats({ drives, active }: { drives: Session[]; active: number }) {
  const miles = drives.reduce((sum, drive) => sum + drive.distance_miles, 0);
  const fastest = Math.max(0, ...drives.map(drive => drive.max_speed_mph));
  const cars = new Set(drives.flatMap(drive => drive.car_ordinal == null ? [] : [drive.car_ordinal])).size;
  return <div className="stat-grid">
    {[['Moving time', drivingTime(totalDriving(drives) + active)], ['Distance', number(miles, 1) + ' mi'],
      ['Top speed', number(fastest) + ' mph'], ['Cars driven', cars], ['Favorites', drives.filter(d => d.favorite).length]].map(([label, value]) =>
      <section className="card big-stat" key={label}><span>{label}</span><strong>{value}</strong></section>)}
  </div>;
}

function Live({ state, trail, fail }: { state: State | null; trail: Sample[]; fail: (error: unknown) => void }) {
  const reference = useRef<{ run?: LapReference; index: number; last: number }>({ index: 0, last: 0 });
  const [history, setHistory] = useState<LapReference[]>([]);
  const [pace, setPace] = useState<number | null>(null);
  const [layout, setLayout] = useLiveLayout();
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
  const cockpit = layout.panels.filter((panel): panel is 'engine' | 'inputs' | 'grip' => panel === 'engine' || panel === 'inputs' || panel === 'grip');
  return <div className="live-page">
    <div className="live-head">
      {!state?.receiving ? <div className="notice"><Activity size={18} /> Waiting for data on 127.0.0.1:{state?.port ?? 5301}</div> : <span />}
      <LiveMenu layout={layout} set={setLayout} />
    </div>
    <Cockpit sample={point} trail={trail} showSlip show={cockpit} />
    <LiveStatGrid sample={point} layout={layout} set={setLayout} />
    {layout.panels.includes('tires') && <WheelDetails current={point ?? undefined} />}
    {state?.receiving && layout.panels.includes('pace') && <section className="card pace-card">
      <div><h3>Best lap delta</h3><span className="muted">{reference.current.run?.car_name || 'Same car and route'}</span></div>
      <div className="pace-track">{pace !== null && <i style={{
        left: (pace < 0 ? 50 - Math.min(Math.abs(pace) * 12, 50) : 50) + '%',
        width: Math.min(Math.abs(pace) * 12, 50) + '%', background: pace < 0 ? 'var(--mint)' : '#d11a30'
      }} />}</div>
      <strong className={pace === null ? 'muted' : pace < 0 ? 'gain' : 'loss'}>{pace === null ? 'Waiting for a matching timed lap' : delta(pace)}</strong>
    </section>}
  </div>;
}

function App() {
  const [page, setPage] = useState(() => readLocation().page);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [replay, setReplay] = useState(() => readLocation().replay);
  const [race, setRace] = useState<RaceSelection>(() => readLocation().race);
  const [drive, setDrive] = useState<Drive | null>(null);
  // Which drive failed to load, so its page says so instead of "Loading…" forever.
  const [driveError, setDriveError] = useState<string>();
  const [driveRetry, setDriveRetry] = useState(0);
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
      if (next.page === 'Races') setRace(next.race);
      if (next.page === 'Drives' && next.replay.id) setReplay(next.replay);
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
        if (page === 'Live') setTrail(items => next.latest ? [...items.slice(-20), next.latest] : []);
        const stamp = [next.session_id, next.capture, next.saving].join('/');
        if (previous && stamp !== previous) await reload();
        previous = stamp;
        const refreshMs = document.hidden ? 1000 : page === 'Live' && next.receiving ? 1000 / 30
          : page === 'Live' ? 150 : 800;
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
    if (page !== 'Drives' || !selectionKnown) return;
    let active = true;
    setDriveError(undefined);
    void call<Drive>('drive', selection).then(next => { if (active) setDrive(next); })
      .catch(error => { if (active) { setDriveError(selection); fail(error); } });
    return () => { active = false; };
  }, [page, selection, selectionKnown, revision, hasVideo, fail, driveRetry]);
  useEffect(() => {
    if (page !== 'Drives' || !selectionKnown) return;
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
  // Said in the top bar, where it's seen while driving, not only in Settings.
  const recordingNote = state?.storage_error ? ' · not saving!' : state?.recording ? ' · recording'
    : state?.auto_paused && state.receiving ? ' · auto-record paused' : '';
  const selectDrive = (id: string, time?: number) => {
    replayPosition.current = time;
    setReplay({ id, time });
    setPage('Drives');
    writeLocation('Drives', { drive: id, at: time == null ? undefined : String(time) });
  };
  const selectRace = (value: RaceSelection) => {
    setRace(value);
    setPage('Races');
    writeLocation('Races', { race: value.raceId, attempt: value.attempt, raceView: value.view });
  };
  const openLinkedRace = () => {
    const time = replayPosition.current ?? replay.time;
    const linked = named.find(item => time != null && item.start_seconds <= time && time <= item.end_seconds) ?? named[0];
    if (linked) selectRace({ raceId: linked.race_id ?? undefined, attempt: linked.key });
  };
  const navigate = (next: Page) => {
    if (next === 'Drives') selectDrive(selection, replay.time);
    else if (next === 'Races') selectRace({});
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
  const note = error || state?.storage_error || state?.notice;
  const days = groupByDay(filtered);
  return <>
    <header className="topbar">
      <button type="button" className={'wordmark' + (page === 'Drives' ? ' nav-active' : '')} title="Drives" aria-label="vroom, your drives"
        aria-current={page === 'Drives' ? 'page' : undefined} onClick={() => navigate('Drives')}>vroom</button>
      <nav aria-label="vroom screens">{nav.filter(name => name !== 'Drives').map(name => <button key={name} type="button" className={page === name ? 'nav-active' : ''}
        aria-current={page === name ? 'page' : undefined} onClick={() => navigate(name)}>{name}</button>)}</nav>
      <div className="topbar-status">
        <span className={'status ' + (state?.storage_error || state?.receiver_error ? 'offline' : state?.receiving ? 'online' : '')}
          title={state?.storage_error ?? (state?.auto_paused && !state.recording
            ? 'You stopped the drive, so vroom isn\'t recording. It records again by itself after a break, or press Start drive.'
            : `Data Out on 127.0.0.1:${state?.port ?? 5301}`)}>
          <i />{connection}{recordingNote}</span>
        <button type="button" className="quiet" disabled={busy || !state?.ffmpeg || state.saving} onClick={() => command('video')}>
          <span className={'rec-dot ' + (state?.capture ? 'on' : '')} />{state?.saving ? 'Saving video…' : state?.capture ? 'Stop video' : 'Record video'}</button>
        <button type="button" className="quiet" disabled={busy || !state || !!state.receiver_error} onClick={() => command('record')}>
          {state?.recording ? 'Stop drive' : 'Start drive'}</button>
        <button type="button" className={'icon-button quiet' + (page === 'Settings' ? ' nav-active' : '')} aria-label="Settings" title="Settings"
          aria-current={page === 'Settings' ? 'page' : undefined} onClick={() => navigate('Settings')}><SettingsIcon size={19} /></button>
      </div>
    </header>
    <div className={'layout' + (page === 'Drives' ? ' with-library' : '')}>
      {page === 'Drives' && <aside className="library" aria-label="Your drives">
        <div className="library-tools">
          <label className="drive-search"><Search size={15} /><input aria-label="Search drives" placeholder="Search drives" value={search} onChange={e => setSearch(e.target.value)} /></label>
          <button className={'icon-button quiet ' + (filter ? 'active' : '')} type="button" aria-label="Show favorites only" aria-pressed={filter} title="Favorites only"
            onClick={() => setFilter(!filter)}><Star size={16} fill={filter ? 'currentColor' : 'none'} /></button>
        </div>
        <div className="drive-list">
          {days.map(([day, items]) => <section key={day} aria-label={day}><h2>{day}</h2>
            {items.map(s => <button key={s.id} className={'drive-item' + (selection === s.id ? ' selected' : '')} aria-current={selection === s.id || undefined} onClick={() => selectDrive(s.id)}>
              <b>{displayName(s)}{s.favorite && <Star size={11} className="drive-star" fill="currentColor" aria-label="Favorite" />}</b>
              <small>{[s.name ? s.car : '', clock(s.duration_seconds), s.video ? 'video' : ''].filter(Boolean).join(' · ')}</small>
            </button>)}</section>)}
          {!filtered.length && <p className="muted">{!libraryLoaded ? 'Loading drives…' : filter ? 'No favorite drives' : search ? 'No matching drives' : 'No saved drives'}</p>}
        </div>
        {libraryLoaded && <p className="library-total">{drivingTime(totalDriving(sessions) + (state?.active_driving_seconds ?? 0))} driven</p>}
      </aside>}
      <main className="workspace" ref={workspace}>
        {page === 'Drives' && active && <header className="page-header">
          <div className="page-title"><h1>{displayName(active)}</h1>
            <p>{[date(active.started_at), active.car && active.name ? active.car : '', clock(active.duration_seconds),
              number(active.distance_miles, 1) + ' mi', 'top speed ' + number(active.max_speed_mph) + ' mph'].filter(Boolean).join(' · ')}</p>
          </div>
        </header>}
        {page !== 'Drives' && page !== 'Races' && <header className="page-header"><div className="page-title"><h1>{page}</h1></div></header>}
        {note && <div role="status" className="notice"><span>{note}</span>{error && <button className="icon-button" aria-label="Dismiss" onClick={() => setError('')}><X size={17} /></button>}</div>}
        {page === 'Drives' && (shown ? <Replay key={`${selection}:${revision}:${replay.time}`} drive={shown} custom={custom}
          startAt={replay.time} onPositionChange={trackReplay} actions={<>
            {!!named.length && <button type="button" onClick={openLinkedRace}>
              <Flag size={16} /> Review race</button>}
            <button onClick={() => { void call('memory', selection, { favorite: !shown.favorite }).then(() => {
              setDrive(current => current?.session.id === selection ? { ...current, favorite: !shown.favorite } : current);
              return reload();
            }).catch(fail); }} aria-pressed={shown.favorite}><Star size={16} fill={shown.favorite ? 'currentColor' : 'none'} />{shown.favorite ? 'Favorited' : 'Favorite'}</button>
            <button onClick={() => setEdit(true)}><Ellipsis size={17} /> Edit</button>
          </>} /> : <section className="empty roomy empty-replay">
          <strong>{selection && driveError === selection ? 'Couldn\'t load this drive.' : !libraryLoaded || selection ? 'Loading replay…' : 'Your drives appear here'}</strong>
          {selection && driveError === selection && <button onClick={() => setDriveRetry(value => value + 1)}>Try again</button>}
          {libraryLoaded && !selection && <span>Start driving in Forza with Data Out set to 127.0.0.1:{state?.port ?? 5301}.</span>}
          {state?.receiving && <button onClick={() => navigate('Live')}>Open live HUD</button>}
        </section>)}
        {page === 'Live' && <Live state={state} trail={trail} fail={fail} />}
        {page === 'Races' && <Races state={state} fail={fail} custom={custom} openDrive={selectDrive}
          selected={race} select={selectRace} revision={historyRevision} />}
        {page === 'Garage' && <Garage fail={fail} />}
        {page === 'Stats' && <Stats drives={sessions} active={state?.active_driving_seconds ?? 0} />}
        {page === 'Settings' && <Settings fail={fail} custom={custom} setCustom={setCustom} state={state} />}
      </main>
    </div>
    {edit && shown && <DriveSettings drive={shown} close={() => setEdit(false)} fail={fail} candidates={candidates} toRaces={selectRace}
      update={async () => { await reload(); setRevision(prev => prev + 1); }} />}
  </>;
}

/** If a screen crashes, say so and offer a reload instead of leaving a blank window. */
class Boundary extends Component<{ children: ReactNode }, { error?: Error }> {
  state: { error?: Error } = {};
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (!this.state.error) return this.props.children;
    return <section className="empty roomy" role="alert"><strong>Something on this screen broke.</strong>
      <span>{this.state.error.message}</span>
      <button onClick={() => location.reload()}>Reload vroom</button></section>;
  }
}

startPersonality();
createRoot(document.getElementById('root')!).render(<Boundary><App /></Boundary>);
