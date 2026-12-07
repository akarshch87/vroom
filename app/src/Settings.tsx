import { useEffect, useState } from 'react';
import { Copy, ExternalLink, HardDrive, Radio, Video, MapPin, Music2, Monitor, Smartphone } from 'lucide-react';
import { call, type MapImage, type RecordingStorage, type State } from './model';

export function Settings({ state, custom, setCustom, fail }: { state: State | null; custom: MapImage | null;
  setCustom: (map: MapImage | null) => void; fail: (error: unknown) => void }) {
  const [startup, setStartup] = useState(false);
  const [relay, setRelay] = useState(state?.forward_port?.toString() ?? '');
  const [client, setClient] = useState('');
  const [bounds, setBounds] = useState(['', '', '', '']);
  const [storage, setStorage] = useState<RecordingStorage | null>(null);
  const [changingStorage, setChangingStorage] = useState(false);
  const [remote, setRemote] = useState('');
  const [copiedPhoneLink, setCopiedPhoneLink] = useState('');
  const archive = state?.archive;
  const archiving = archive?.state === 'running';
  useEffect(() => { void window.vroom.login().then(setStartup).catch(fail); }, []);
  useEffect(() => { void call<RecordingStorage>('recordingStorage').then(result => {
    setStorage(result); setRemote(result.remote ?? '');
  }).catch(fail); }, []);
  async function changeStorage(useLocal = false) {
    setChangingStorage(true);
    try {
      const result = await window.vroom.recordingFolder(useLocal);
      if (result) { setStorage(result); setRemote(result.remote ?? ''); }
    } catch (error) { fail(error); }
    finally { setChangingStorage(false); }
  }
  async function configureStorage(path: string, automatic: boolean) {
    setChangingStorage(true);
    try {
      const result = await call<RecordingStorage>('configureRecordingStorage', path, automatic);
      setStorage(result);
      setRemote(result.remote ?? '');
    } catch (error) { fail(error); }
    finally { setChangingStorage(false); }
  }
  const storageBusy = changingStorage || !!state?.capture || !!state?.saving || archiving;
  const phase = archive?.phase;
  const determinate = (phase === 'copying' || phase === 'checking') && !!archive?.size;
  return <div className="settings-grid">
    <section className="card settings-panel"><h3><Radio size={18} /> Forza Data Out</h3>
      <div className="settings-row"><div><b>Telemetry receiver</b><span>Forza settings → HUD and Gameplay → Data Out</span></div>
        <code>127.0.0.1:{state?.port ?? 5301}</code></div>
      {state?.receiver_error && <p className="warning">{state.receiver_error}</p>}
      <form className="settings-row" onSubmit={e => { e.preventDefault(); void call('forward', relay ? Number(relay) : null).catch(fail); }}>
        <label>Forward to another app<span>Optional local UDP port</span></label>
        <input type="number" aria-label="UDP forwarding port" placeholder="Off" min="1" max="65535" value={relay} onChange={e => setRelay(e.target.value)} />
        <button>Apply</button>
      </form>
      {state?.forward_error && <p className="warning">{state.forward_error}</p>}
    </section>
    <section className="card settings-panel"><h3><Monitor size={18} /> Windows</h3>
      <label className="settings-row"><div><b>Start with Windows</b><span>Keep the recorder available in the system tray.</span></div>
        <input type="checkbox" checked={startup} onChange={e => window.vroom.login(e.target.checked).then(setStartup).catch(fail)} /></label>
      <div className="settings-row"><div><b><Video size={16} /> Gameplay capture</b>
        <span>{state?.ffmpeg ? 'FFmpeg is available.' : 'Add FFmpeg to PATH or the vroom tools folder.'}</span></div>
        <strong className={state?.ffmpeg ? 'gain' : 'muted'}>{state?.ffmpeg ? 'Ready' : 'Unavailable'}</strong></div>
    </section>
    <section className="card settings-panel"><h3><HardDrive size={18} /> Recording storage</h3>
      <p>{storage?.automatic ? 'New recordings sync automatically. Vroom removes the original after Google Drive verifies it.'
        : 'New recordings are kept on this PC until you sync them.'}</p>
      {storage?.folder && <p><code style={{ overflowWrap: 'anywhere' }}>{storage.folder}</code></p>}
      {storage?.folder && !storage.reachable && <p className="warning">The selected folder is unavailable. New recordings will be kept on this PC.</p>}
      {storage && !storage.folder && !storage.mount && <p>{storage.installed
        ? 'Open and sign in to Google Drive for desktop, then choose a folder in File Explorer.'
        : 'Set up Google Drive for desktop, then choose a folder in File Explorer.'}</p>}
      <div className="inline-form">
        <button type="button" disabled={!storage || changingStorage || !!state?.capture || state?.saving || archiving}
          onClick={() => void changeStorage()}>{storage?.folder ? 'Change folder' : 'Choose Google Drive folder'}</button>
        {storage?.folder && <button type="button" disabled={changingStorage || !!state?.capture || state?.saving || archiving}
          onClick={() => void changeStorage(true)}>Save on this PC</button>}
      </div>
      {storage?.folder && <>
        <form className="storage-verification" onSubmit={event => {
          event.preventDefault(); void configureStorage(remote, Boolean(storage.automatic && remote.trim()));
        }}>
          <label htmlFor="drive-verification-path">Google Drive verification path</label>
          <div className="inline-form"><input id="drive-verification-path" value={remote} placeholder="drive:Vroom"
            disabled={storageBusy} onChange={event => setRemote(event.target.value)} />
            <button disabled={storageBusy || remote.trim() === (storage.remote ?? '')}>Save path</button></div>
          <p>{storage.verifier ? 'Use the rclone path for the same folder you selected above.'
            : 'Install rclone and configure a Google Drive remote to verify uploads.'}</p>
        </form>
        <label className="settings-row"><div><b>Sync new recordings automatically</b><span>Starts after the video finishes saving.</span></div>
          <input type="checkbox" checked={storage.automatic} disabled={storageBusy || !storage.remote || !storage.verifier}
            onChange={event => void configureStorage(storage.remote ?? '', event.target.checked)} /></label>
        <button type="button" disabled={!storage.reachable || !storage.remote || !storage.verifier || storageBusy}
          onClick={() => void call('archiveRecordings').catch(fail)}>Sync existing recordings</button>
        {archive && <div className="storage-progress" role="status" aria-live="polite">
          {archiving && <progress aria-label="Recording sync progress" max={determinate ? archive.size : undefined}
            value={determinate ? archive.transferred : undefined} />}
          {!archiving && !!archive.waiting && <progress aria-label="Waiting for Google Drive verification" />}
          <p>{archiving ? phase === 'copying' ? 'Copying to Google Drive for desktop.' : phase === 'checking' ? 'Checking the cloud checksum.'
            : phase === 'verifying' ? 'Waiting for Google Drive to confirm the upload.' : 'Finding recordings to sync.'
            : !archive.total ? 'No local recordings to sync.'
            : archive.waiting ? `${archive.waiting} awaiting Google Drive. Vroom will retry automatically.`
            : `${archive.archived} of ${archive.total} verified in Google Drive.`}</p>
          {archiving && archive.total > 1 && <small>{archive.archived} of {archive.total} verified</small>}
          {archive.message && <p className="warning">{archive.message}</p>}
        </div>}
      </>}
    </section>
    <section className="card settings-panel"><h3><Music2 size={18} /> Soundtrack</h3>
      <p>vroom logs songs reported by Windows media controls. Connect Spotify to use its playback integration.</p>
      <form className="inline-form" onSubmit={e => { e.preventDefault(); void call('spotify', client.trim()).catch(fail); }}>
        <input aria-label="Spotify client ID" value={client} placeholder="Spotify client ID" autoComplete="off" onChange={e => setClient(e.target.value)} />
        <button disabled={!client.trim() || state?.spotify === 'connecting'}>{state?.spotify === 'connecting' ? 'Connecting…' : 'Connect Spotify'}</button>
      </form>
      {state?.spotify === 'connected' && <div className="inline-form">
        <button onClick={() => call('spotifyControl', 'previous').catch(fail)}>Previous track</button>
        <button onClick={() => call('spotifyControl', 'next').catch(fail)}>Next track</button>
      </div>}
    </section>
    <section className="card settings-panel"><h3><Smartphone size={18} /> Phone view</h3>
      <p>View your live instruments on a phone connected to the same network.</p>
      <button onClick={() => call('phone').catch(fail)}>{state?.phone_url ? 'Turn off phone view' : 'Turn on phone view'}</button>
      {state?.phone_url && <>
        <a className="phone-link" href={state.phone_url} onClick={event => {
          event.preventDefault(); void window.vroom.phoneLink('open').catch(fail);
        }}><code>{state.phone_url}</code><ExternalLink size={15} /></a>
        <button type="button" onClick={() => {
          const address = state.phone_url!;
          void window.vroom.phoneLink('copy').then(() => setCopiedPhoneLink(address)).catch(fail);
        }}><Copy size={15} /> Copy link</button>
        {copiedPhoneLink === state.phone_url && <p role="status">Copied phone link.</p>}
      </>}
    </section>
    <section className="card settings-panel wide"><h3><MapPin size={18} /> Route backdrop</h3>
      <p>{custom ? 'A calibrated map image is active.' : 'The Forza Horizon 6 backdrop uses online MapGenie tiles. You can also add an offline, calibrated PNG.'}</p>
      <div className="inline-form map-bounds">
        {['Left X', 'Right X', 'Top Z', 'Bottom Z'].map((label, i) => <label key={label}>{label}<input type="number" step="any"
          value={bounds[i]} onChange={e => setBounds(prev => prev.map((v, j) => j === i ? e.target.value : v))} /></label>)}
        <button disabled={bounds.some(v => !v)} onClick={() => window.vroom.importMap(bounds.map(Number)).then(value => { if (value) setCustom(value); }).catch(fail)}>Import PNG</button>
        {custom && <button onClick={() => call('mapClear').then(() => setCustom(null)).catch(fail)}>Use online map</button>}
      </div>
    </section>
  </div>;
}
