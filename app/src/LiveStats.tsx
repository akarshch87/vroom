import { useState } from 'react';
import { Plus, SlidersHorizontal, X } from 'lucide-react';
import { classPI, clock, number, type Sample } from './model';
import { gear, wheels } from './Telemetry';

type Stat = { id: string; label: string; group: string; read: (sample: Sample) => string | null };

const g = 9.80665;
const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const fixed = (value: unknown, places = 0, unit = '') => finite(value) ? number(value, places) + (unit ? ' ' + unit : '') : null;
const pedal = (value: unknown) => finite(value) ? number(Math.max(0, Math.min(255, value)) / 2.55) + '%' : null;
const time = (value: unknown) => finite(value) && value > 0 ? clock(value, true) : null;
const degrees = (value: unknown) => finite(value) ? number(value * 180 / Math.PI, 1) + '°' : null;
const most = (sample: Sample, prefix: string) => {
  const values = wheels.map(([wheel]) => sample[prefix + '_' + wheel]).filter(finite);
  return values.length ? Math.max(...values.map(Math.abs)) : NaN;
};
const perWheel = (prefix: string, label: string, group: string, format: (value: unknown) => string | null): Stat[] =>
  wheels.map(([wheel, short]) => ({ id: prefix + '_' + wheel, label: `${label} ${short}`, group, read: sample => format(sample[prefix + '_' + wheel]) }));

/** Everything Forza's Data Out sends that is worth watching live. Fuel is left out on purpose. */
export const liveStats: Stat[] = [
  { id: 'speed_mph', label: 'Speed', group: 'Car', read: s => fixed(s.speed_mps * 2.236936, 0, 'mph') },
  { id: 'speed_kmh', label: 'Speed (km/h)', group: 'Car', read: s => fixed(s.speed_mps * 3.6, 0, 'km/h') },
  { id: 'rpm', label: 'RPM', group: 'Engine', read: s => fixed(s.rpm) },
  { id: 'gear', label: 'Gear', group: 'Engine', read: s => finite(s.gear) ? String(gear(s.gear)) : null },
  { id: 'power', label: 'Power', group: 'Engine', read: s => fixed(s.power_w / 745.7, 0, 'hp') },
  { id: 'torque', label: 'Torque', group: 'Engine', read: s => fixed(s.torque_nm, 0, 'Nm') },
  { id: 'boost', label: 'Boost', group: 'Engine', read: s => fixed(s.boost_psi, 1, 'psi') },
  { id: 'redline', label: 'Redline', group: 'Engine', read: s => finite(s.rpm_max) && s.rpm_max > 0 ? fixed(s.rpm_max, 0, 'rpm') : null },
  { id: 'rev_use', label: 'Revs used', group: 'Engine', read: s => finite(s.rpm) && finite(s.rpm_max) && s.rpm_max > 0 ? number(s.rpm / s.rpm_max * 100) + '%' : null },
  { id: 'throttle', label: 'Throttle', group: 'Inputs', read: s => pedal(s.throttle) },
  { id: 'brake', label: 'Brake', group: 'Inputs', read: s => pedal(s.brake) },
  { id: 'clutch', label: 'Clutch', group: 'Inputs', read: s => pedal(s.clutch) },
  { id: 'handbrake', label: 'Handbrake', group: 'Inputs', read: s => pedal(s.handbrake) },
  { id: 'steering', label: 'Steering', group: 'Inputs', read: s => finite(s.steering) ? number(s.steering / 1.27) + '%' : null },
  { id: 'lateral_g', label: 'Lateral g', group: 'Forces', read: s => fixed(s.acceleration_x_mps2 / g, 2, 'g') },
  { id: 'long_g', label: 'Longitudinal g', group: 'Forces', read: s => fixed(s.acceleration_z_mps2 / g, 2, 'g') },
  { id: 'vertical_g', label: 'Vertical g', group: 'Forces', read: s => fixed(s.acceleration_y_mps2 / g, 2, 'g') },
  { id: 'total_g', label: 'Total g', group: 'Forces', read: s => fixed(Math.hypot(s.acceleration_x_mps2, s.acceleration_z_mps2) / g, 2, 'g') },
  { id: 'yaw_rate', label: 'Yaw rate', group: 'Forces', read: s => finite(s.angular_velocity_y_rad_s) ? number(s.angular_velocity_y_rad_s * 180 / Math.PI, 0) + '°/s' : null },
  { id: 'pitch', label: 'Pitch', group: 'Forces', read: s => degrees(s.pitch_rad) },
  { id: 'roll', label: 'Roll', group: 'Forces', read: s => degrees(s.roll_rad) },
  { id: 'current_lap', label: 'Current lap', group: 'Race', read: s => time(s.current_lap_s) },
  { id: 'last_lap', label: 'Last lap', group: 'Race', read: s => time(s.last_lap_s) },
  { id: 'best_lap', label: 'Best lap', group: 'Race', read: s => time(s.best_lap_s) },
  { id: 'race_time', label: 'Race time', group: 'Race', read: s => time(s.current_race_time_s) },
  { id: 'lap', label: 'Lap', group: 'Race', read: s => finite(s.lap) && s.race_position > 0 ? String(s.lap + 1) : null },
  { id: 'position', label: 'Position', group: 'Race', read: s => finite(s.race_position) && s.race_position > 0 ? String(s.race_position) : null },
  { id: 'distance', label: 'Distance this event', group: 'Race', read: s => finite(s.distance_m) && s.distance_m > 0 ? number(s.distance_m / 1609.344, 2) + ' mi' : null },
  { id: 'max_slip', label: 'Tire slip (worst)', group: 'Tires', read: s => fixed(most(s, 'tire_combined_slip'), 2) },
  { id: 'max_angle', label: 'Slip angle (worst)', group: 'Tires', read: s => fixed(most(s, 'tire_slip_angle'), 2) },
  ...perWheel('tire_temperature', 'Tire temp', 'Tires', value => fixed(value, 0, '°F')),
  ...perWheel('tire_combined_slip', 'Tire slip', 'Tires', value => finite(value) ? number(Math.abs(value), 2) : null),
  ...perWheel('suspension_travel_m', 'Suspension', 'Suspension', value => finite(value) ? number(value * 1000) + ' mm' : null),
  { id: 'elevation', label: 'Elevation', group: 'Car', read: s => fixed(s.position_y_m, 0, 'm') },
  { id: 'class', label: 'Class and PI', group: 'Car', read: s => classPI(s.car_class, s.car_performance_index) || null },
  { id: 'drivetrain', label: 'Drivetrain', group: 'Car', read: s => finite(s.drivetrain) ? ['FWD', 'RWD', 'AWD'][s.drivetrain] ?? null : null },
  { id: 'cylinders', label: 'Cylinders', group: 'Car', read: s => finite(s.cylinders) && s.cylinders > 0 ? String(s.cylinders) : null },
];

export type LivePanel = 'engine' | 'inputs' | 'grip' | 'pace' | 'tires';
export const livePanelNames: Record<LivePanel, string> = { engine: 'Engine gauge', inputs: 'Driver inputs', grip: 'G-force',
  pace: 'Best lap delta', tires: 'Tires and suspension' };
export type LiveLayout = { panels: LivePanel[]; stats: string[] };
const layoutKey = 'vroom.live-layout';
const defaultLayout: LiveLayout = { panels: ['engine', 'inputs', 'grip', 'pace'],
  stats: ['power', 'torque', 'boost', 'lateral_g', 'long_g', 'current_lap', 'best_lap', 'max_slip'] };

export function useLiveLayout() {
  const [layout, setState] = useState<LiveLayout>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(layoutKey) ?? 'null');
      if (saved && Array.isArray(saved.panels) && Array.isArray(saved.stats)) return {
        panels: (Object.keys(livePanelNames) as LivePanel[]).filter(panel => saved.panels.includes(panel)),
        stats: saved.stats.filter((id: string) => liveStats.some(stat => stat.id === id)) };
    } catch { /* fall back to the default */ }
    return defaultLayout;
  });
  const set = (next: LiveLayout) => {
    setState(next);
    try { localStorage.setItem(layoutKey, JSON.stringify(next)); } catch { /* keep it for this session */ }
  };
  return [layout, set] as const;
}

/** The customise menu: which panels show, plus every stat grouped by kind. */
export function LiveMenu({ layout, set }: { layout: LiveLayout; set: (next: LiveLayout) => void }) {
  const groups = [...new Set(liveStats.map(stat => stat.group))];
  const togglePanel = (panel: LivePanel) => set({ ...layout, panels: layout.panels.includes(panel)
    ? layout.panels.filter(item => item !== panel) : (Object.keys(livePanelNames) as LivePanel[]).filter(item => item === panel || layout.panels.includes(item)) });
  const toggleStat = (id: string) => set({ ...layout, stats: layout.stats.includes(id) ? layout.stats.filter(item => item !== id) : [...layout.stats, id] });
  return <details className="view-menu live-menu">
    <summary><SlidersHorizontal size={14} /> Customize</summary>
    <div className="view-options live-options">
      <fieldset><legend>Panels</legend>
        {(Object.keys(livePanelNames) as LivePanel[]).map(panel => <label key={panel}>
          <input type="checkbox" checked={layout.panels.includes(panel)} onChange={() => togglePanel(panel)} />{livePanelNames[panel]}</label>)}
      </fieldset>
      {groups.map(group => <fieldset key={group}><legend>{group}</legend>
        {liveStats.filter(stat => stat.group === group).map(stat => <label key={stat.id}>
          <input type="checkbox" checked={layout.stats.includes(stat.id)} onChange={() => toggleStat(stat.id)} />{stat.label}</label>)}
      </fieldset>)}
      <button type="button" className="quiet" onClick={() => set(defaultLayout)}>Reset to default</button>
    </div>
  </details>;
}

/** Stat tiles that fill the row: removing one lets the rest grow, adding one squeezes them. */
export function LiveStatGrid({ sample, layout, set }: { sample?: Sample | null; layout: LiveLayout; set: (next: LiveLayout) => void }) {
  const [adding, setAdding] = useState(false);
  const shown = layout.stats.map(id => liveStats.find(stat => stat.id === id)).filter((stat): stat is Stat => !!stat);
  const hidden = liveStats.filter(stat => !layout.stats.includes(stat.id));
  return <section className="live-stats" aria-label="Live stats">
    {shown.map(stat => <div className="live-stat" key={stat.id}>
      <span>{stat.label}</span><strong>{(sample && stat.read(sample)) ?? '—'}</strong>
      <button type="button" className="live-stat-remove" aria-label={'Remove ' + stat.label} title="Remove"
        onClick={() => set({ ...layout, stats: layout.stats.filter(id => id !== stat.id) })}><X size={13} /></button>
    </div>)}
    {hidden.length > 0 && (adding
      ? <div className="live-stat live-add"><select autoFocus aria-label="Stat to add" defaultValue="" onBlur={() => setAdding(false)} onChange={event => {
          if (event.target.value) set({ ...layout, stats: [...layout.stats, event.target.value] });
          setAdding(false);
        }}><option value="" disabled>Choose a stat…</option>
          {[...new Set(hidden.map(stat => stat.group))].map(group => <optgroup key={group} label={group}>
            {hidden.filter(stat => stat.group === group).map(stat => <option key={stat.id} value={stat.id}>{stat.label}</option>)}</optgroup>)}
        </select></div>
      : <button type="button" className="live-stat live-add" onClick={() => setAdding(true)}><Plus size={16} /> Add stat</button>)}
  </section>;
}
