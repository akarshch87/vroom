import { useId, type CSSProperties } from 'react';
import { Gauge } from 'lucide-react';
import { clock, indexAt, number, valueAt, type Point, type Sample, type Timed } from './model';

const clamp = (value: number) => Math.max(0, Math.min(1, value));
export const wheels = [['front_left', 'FL'], ['front_right', 'FR'], ['rear_left', 'RL'], ['rear_right', 'RR']];
const hudContinuous = ['throttle', 'brake', 'steering', 'power_w', 'torque_nm', 'boost_psi',
  'acceleration_x_mps2', 'acceleration_z_mps2', 'current_lap_s', ...wheels.map(([key]) => 'tire_combined_slip_' + key)];
const slipTitle = 'Combined tire slip. 1.00 marks loss of grip.';
const wheelSlip = (sample: Sample | null | undefined, wheel: string) => Math.abs(sample?.['tire_combined_slip_' + wheel] ?? NaN);
export function slipStyle(value?: number): CSSProperties {
  return { '--slip': typeof value === 'number' && Number.isFinite(value) ? Math.min(1.5, Math.abs(value)) : 0 } as CSSProperties;
}

function SlipTiles({ sample }: { sample?: Sample | null }) {
  if (!wheels.some(([wheel]) => Number.isFinite(wheelSlip(sample, wheel)))) return null;
  return <div className="recording-slip" role="group" aria-label="Combined tire slip" title={slipTitle}>
    <span className="slip-caption">Tire slip</span>
    {wheels.map(([wheel, label]) => {
      const slip = wheelSlip(sample, wheel);
      return <div key={wheel} className="slip-color slip-tile" style={slipStyle(slip)}>
        <small>{label}</small><b className="slip-value">{number(slip, 2)}</b>
      </div>;
    })}
  </div>;
}
export const gear = (value?: number) => value === 0 ? 'R' : value === 255 ? 'N' : value ?? '–';
export function recordedValueAt<T extends Timed>(points: T[], time: number) {
  const sample = valueAt(points, time);
  return sample && time - sample.elapsed_seconds <= 2 ? sample : undefined;
}

export function interpolatedHudSample(samples: Sample[], time: number) {
  const index = indexAt(samples, time);
  const first = samples[index];
  if (!first || time - first.elapsed_seconds > .6) return undefined;
  const next = samples[index + 1];
  const span = next ? next.elapsed_seconds - first.elapsed_seconds : 0;
  if (!next || span <= 0 || span > .6) return first;
  const fraction = (time - first.elapsed_seconds) / span;
  const result = { ...first };
  for (const field of hudContinuous) {
    if (field === 'current_lap_s' && next[field] < first[field]) continue;
    if (Number.isFinite(first[field]) && Number.isFinite(next[field]))
      result[field] = first[field] + (next[field] - first[field]) * fraction;
  }
  return result;
}

function pedalPercent(value?: number) {
  return value == null ? undefined : clamp(value / 255) * 100;
}

export function RecordingHud({ point, sample }: { point?: Point; sample?: Sample }) {
  if (!point && !sample) return null;
  const throttle = pedalPercent(sample?.throttle ?? point?.throttle);
  const brake = pedalPercent(sample?.brake ?? point?.brake);
  const metrics = sample ? [
    { label: 'Power', value: sample.power_w / 745.7, unit: 'hp' },
    { label: 'Torque', value: sample.torque_nm, unit: 'Nm' },
    { label: 'Boost', value: sample.boost_psi, unit: 'psi', places: 1 },
    { label: 'Lateral', value: sample.acceleration_x_mps2 / 9.80665, unit: 'g', places: 2 },
    { label: 'Longitudinal', value: sample.acceleration_z_mps2 / 9.80665, unit: 'g', places: 2 },
    { label: 'Position', value: sample.race_position > 0 ? sample.race_position : NaN, unit: '' },
  ].filter(metric => Number.isFinite(metric.value)) : [];
  const lapTime = sample && sample.race_position > 0 && sample.current_lap_s > 0 ? sample.current_lap_s : 0;
  return <div className="recording-hud" aria-label="Recording telemetry">
    <div className="recording-hud-inputs">
      <Meter label="Throttle" value={throttle} hue="#a4d11a" />
      <Meter label="Brake" value={brake} hue="#d11a30" />
      {sample && Number.isFinite(sample.steering) &&
        <Meter label="Steering" value={sample.steering / 1.27} hue="#34b795" center />}
    </div>
    {(metrics.length > 0 || lapTime > 0) && <div className="recording-hud-extra">
      {metrics.map(({ label, value, unit, places }) => <span key={label}>{label} <b>{number(value, places)} {unit}</b></span>)}
      {lapTime > 0 && <span>Lap time <b>{clock(lapTime, true)}</b></span>}
    </div>}
    <SlipTiles sample={sample} />
  </div>;
}

function Meter({ label, value, hue, center = false }: { label: string; value?: number; hue: string; center?: boolean }) {
  const width = center ? Math.min(Math.abs(value ?? 0), 100) / 2 : Math.min(value ?? 0, 100);
  return <div className="meter">
    <div><span>{label}</span><strong>{value == null ? '—' : Math.round(value) + '%'}</strong></div>
    <div className={'meter-track ' + (center ? 'center' : '')}>
      <i style={{ background: hue, width: width + '%', left: center ? (value ?? 0) >= 0 ? '50%' : (50 - width) + '%' : 0 }} />
    </div>
  </div>;
}

export function Cockpit({ sample, point, trail = [], showSlip = false, show }: {
  sample?: Sample | null; point?: Point; trail?: Sample[]; showSlip?: boolean;
  /** Which of the three cards to draw; the row re-flows to fit what's left. */
  show?: ('engine' | 'inputs' | 'grip')[];
}) {
  const visible = (card: 'engine' | 'inputs' | 'grip') => !show || show.includes(card);
  if (show && !show.length) return null;
  const id = useId();
  const rpm = sample?.rpm;
  const ratio = rpm == null ? 0 : clamp(rpm / (sample?.rpm_max || 9000));
  const speed = point?.speed_mph ?? (sample?.speed_mps == null ? undefined : sample.speed_mps * 2.236936);
  const value = (field: string, listPoint?: number) => (sample?.[field] ?? listPoint) == null
    ? undefined : (sample?.[field] ?? listPoint ?? 0) / 2.55;
  return <div className={'cockpit' + (show ? ' cockpit-fit' : '')}>
    {visible('engine') && <section className="card gauge-card">
      <h3><Gauge size={17} /> Engine</h3>
      <div className="shift-strip" aria-label="Shift lights">{Array.from({ length: 12 }, (_, i) =>
        <i key={i} style={{ '--lamp': i > 9 ? '#d11a30' : i > 6 ? '#ca9120' : '#a4d11a' } as React.CSSProperties}
          className={(i + 1) / 12 <= ratio ? 'lit' : ''} />)}</div>
      <div className="tach">
        <svg viewBox="0 0 220 184" aria-hidden="true">
          <defs><linearGradient id={id}><stop stopColor="#32b868" /><stop offset="0.7" stopColor="#a8d11a" /><stop offset="1" stopColor="#d11a3a" /></linearGradient></defs>
          <path className="tach-track" d="M 49 155 A 86 86 0 1 1 171 155" pathLength="100" />
          <path className="tach-progress" d="M 49 155 A 86 86 0 1 1 171 155" pathLength="100"
            stroke={'url(#' + id + ')'} strokeDasharray={(ratio * 100) + ' 100'} />
        </svg>
        <div><strong>{number(speed)}</strong><span>MPH</span><b>{gear(sample?.gear ?? point?.gear)}</b><span>GEAR</span></div>
      </div>
      <div className="gauge-rpm">{number(rpm)} <span>RPM</span></div>
    </section>}
    {visible('inputs') && <section className="card controls-card">
      <h3>Driver inputs</h3>
      <Meter label="Throttle" value={value('throttle', point?.throttle)} hue="#a4d11a" />
      <Meter label="Brake" value={value('brake', point?.brake)} hue="#d11a30" />
      <Meter label="Clutch" value={value('clutch')} hue="#2279c9" />
      <Meter label="Steering" center value={sample?.steering == null ? undefined : sample.steering / 1.27} hue="#34b795" />
      <div className="mini-metrics"><span>Power <b>{number(sample && sample.power_w / 745.7)} hp</b></span>
        <span>Torque <b>{number(sample?.torque_nm)} Nm</b></span></div>
    </section>}
    {visible('grip') && <section className="card grip-card">
      <h3>G-force</h3>
      <svg viewBox="0 0 140 140" role="img" aria-label="Friction circle and recent G-force trail">
        <circle cx="70" cy="70" r="58" /><circle cx="70" cy="70" r="29" />
        <path d="M12 70 H128 M70 12 V128" />
        {[...trail, ...(sample ? [sample] : [])].map((entry, i, list) => {
          const axis = (val: number) => Math.max(-57, Math.min(57, (val || 0) / 9.80665 * 29));
          return <circle key={i} className="g-dot" cx={70 + axis(entry.acceleration_x_mps2)}
            cy={70 - axis(entry.acceleration_z_mps2)} r={i === list.length - 1 ? 5 : 2.5}
            opacity={0.1 + 0.9 * (i + 1) / list.length} />;
        })}
      </svg>
      <div className="gauge-rpm">{number(sample && Math.hypot(sample.acceleration_x_mps2, sample.acceleration_z_mps2) / 9.80665, 2)} <span>G</span></div>
      {showSlip && <SlipTiles sample={sample} />}
    </section>}
  </div>;
}

export function WheelDetails({ current }: { current?: Sample }) {
  return <section className="card wheel-card">
      <div className="section-heading"><h3>Tires & suspension</h3></div>
      <div className="wheels">{wheels.map(([wheel, label]) => {
        const slip = wheelSlip(current, wheel);
        return <div key={wheel} className="slip-color" style={slipStyle(slip)}>
          <div className="wheel-heading"><small>{label}</small>
            <b className="slip-value" title={slipTitle} aria-label={'Combined tire slip ' + number(slip, 2)}>{number(slip, 2)}</b></div>
          <strong>{number(current?.['tire_temperature_' + wheel])}°</strong>
          <span>Angle {number(current?.['tire_slip_angle_' + wheel], 2)}</span>
          <span>Travel {number(current && current['suspension_travel_m_' + wheel] * 1000)} mm</span>
        </div>;
      })}</div>
      <div className="mini-metrics"><span>Lap time <b>{current?.current_lap_s ? clock(current.current_lap_s, true) : '–'}</b></span></div>
    </section>;
}
