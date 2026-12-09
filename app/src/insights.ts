// Plain-English readings of the corner measurements. No AI: fixed rules over the numbers the engineer already measured.
// Everything is phrased as what was observed against the ghost, not as a proven cause of the time gained or lost.
import type { Metrics, Split } from './RaceEngineer';
import { oops, praise, word } from './words';

const MPH = 2.236936;
const num = (m: Metrics | null | undefined, key: string) => {
  const value = m?.[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
};
const fixed = (value: number, places = 0) => Math.abs(value).toFixed(places);

export type Observation = { text: string; weight: number; tone: 'good' | 'bad' | 'neutral' };

/** What stood out in one corner, most significant first. */
/** who names what you're compared with, e.g. "your best run" instead of the ghost. */
export function cornerObservations(you: Metrics | null | undefined, ghost: Metrics | null | undefined, who = 'the ghost'): Observation[] {
  if (!you?.valid) return [];
  const out: Observation[] = [];
  const add = (text: string, weight: number, tone: Observation['tone']) => out.push({ text, weight, tone });
  const slowest = Math.max(5, num(you, 'min_speed') ?? 20);

  if (ghost?.valid) {
    // Braking point.
    const brakeYou = num(you, 'brake_at'), brakeGhost = num(ghost, 'brake_at');
    // Braking that began in the turn before has no brake point here, so there's nothing fair to compare.
    const carried = you.brake_carried === true || ghost.brake_carried === true;
    if (carried) {
      // Nothing to say about the brake point.
    } else if (brakeYou != null && brakeGhost != null) {
      const diff = brakeYou - brakeGhost;
      if (Math.abs(diff) >= 8) add(`You braked ${fixed(diff)} m ${diff < 0 ? 'earlier' : 'later'} than the ghost.`, Math.abs(diff) / 8, diff < 0 ? 'bad' : 'neutral');
    } else if (brakeYou != null && brakeGhost == null) add('You braked here; the ghost didn\'t brake at all.', 2.5, 'bad');
    else if (brakeYou == null && brakeGhost != null) add(`The ghost braked here (${fixed((num(ghost, 'brake_peak') ?? 0) * 100)}% pedal); you didn't.`, 1.5, 'neutral');
    const peakYou = num(you, 'brake_peak'), peakGhost = num(ghost, 'brake_peak');
    if (brakeYou != null && brakeGhost != null && peakYou != null && peakGhost != null && Math.abs(peakYou - peakGhost) >= .25)
      add(`You pressed the brake ${peakYou > peakGhost ? 'harder' : 'more lightly'} (${fixed(peakYou * 100)}% vs ${fixed(peakGhost * 100)}%).`, 1, 'neutral');

    // Throttle pickup.
    const throttleYou = num(you, 'throttle_at'), throttleGhost = num(ghost, 'throttle_at');
    if (throttleYou != null && throttleGhost != null) {
      const diff = throttleYou - throttleGhost, seconds = diff / slowest;
      if (Math.abs(diff) >= 6) add(`You got back on the throttle ${fixed(diff)} m (about ${fixed(seconds, 1)} s) ${diff > 0 ? 'later' : 'sooner'} than the ghost.`,
        Math.abs(seconds) / .15, diff > 0 ? 'bad' : 'good');
    }

    // Speeds through the corner.
    const speedLine = (key: string, phrase: (more: boolean, mph: string) => string, scale: number) => {
      const a = num(you, key), b = num(ghost, key);
      if (a == null || b == null) return;
      const diff = (a - b) * MPH;
      if (Math.abs(diff) >= 3) add(phrase(diff > 0, fixed(diff)), Math.abs(diff) / scale, diff > 0 ? 'good' : 'bad');
    };
    speedLine('min_speed', (more, mph) => `You carried ${mph} mph ${more ? 'more' : 'less'} speed through the slowest point.`, 3);
    speedLine('gas_speed', (more, mph) => `You were back on the gas ${mph} mph ${more ? 'faster' : 'slower'}.`, 3);
    speedLine('entry_speed', (more, mph) => `You arrived ${mph} mph ${more ? 'faster' : 'slower'}.`, 5);

    // Grip: tire slip ratio (spin or lock) and slip angle (sliding sideways).
    const slipYou = num(you, 'slip_ratio'), slipGhost = num(ghost, 'slip_ratio');
    if (slipYou != null && slipGhost != null && slipYou >= .5 && slipYou > slipGhost * 1.6)
      add(`Your tires slipped much more than the ghost's (peak ${slipYou.toFixed(2)} vs ${slipGhost.toFixed(2)})${brakeYou != null ? ', so a wheel may have locked or spun' : ', a sign of wheelspin'}.`, 2, 'bad');
    else if (slipYou != null && slipGhost != null && slipGhost >= .5 && slipGhost > slipYou * 1.6)
      add(`The ghost's tires slipped much more than yours (peak ${slipGhost.toFixed(2)} vs ${slipYou.toFixed(2)}).`, .8, 'neutral');
    const angleYou = num(you, 'slip_angle'), angleGhost = num(ghost, 'slip_angle');
    if (angleYou != null && angleGhost != null && angleYou >= .3 && angleYou > angleGhost * 1.5)
      add('You slid sideways more than the ghost (more drift).', 1.6, 'bad');

    // Steering and line.
    const fixesYou = num(you, 'corrections'), fixesGhost = num(ghost, 'corrections');
    if (fixesYou != null && fixesGhost != null && fixesYou - fixesGhost >= 2)
      add(`You corrected the steering ${fixesYou} times (ghost ${fixesGhost}).`, 1.2, 'bad');
    const lineYou = num(you, 'line_error'), lineGhost = num(ghost, 'line_error');
    if (lineYou != null && lineGhost != null && lineYou - lineGhost >= 1.5)
      add(`Your line was about ${fixed(lineYou - lineGhost, 1)} m further from the usual path.`, 1, 'neutral');
  } else {
    // No ghost: describe the corner on its own.
    const entry = num(you, 'entry_speed'), low = num(you, 'min_speed'), exit = num(you, 'gas_speed');
    if (entry != null && low != null && exit != null)
      add(`In at ${fixed(entry * MPH)} mph, down to ${fixed(low * MPH)}, back on the gas at ${fixed(exit * MPH)} mph.`, 1, 'neutral');
    const slip = num(you, 'slip_ratio');
    if (slip != null && slip >= 1) add(`Tire slip peaked at ${slip.toFixed(2)}, so a wheel spun or slid for a moment.`, 1, 'bad');
  }
  if (you.collision === true) add('Contact was detected in this corner.', 3, 'bad');
  const Who = who.charAt(0).toUpperCase() + who.slice(1);
  return out.map(item => ({ ...item, text: item.text.replace(/\(ghost (\d+)\)/g, `(${who} $1)`).replace(/The ghost/g, Who).replace(/the ghost/g, who) }))
    .sort((a, b) => b.weight - a.weight);
}

export type RunDebrief = { headline: string; best: { corner: number; delta: number; why?: string }[];
  improve: { corner: number; delta: number; why?: string }[]; highlights: string[] };

/** A short debrief for the whole run: the corners that went best, the ones to work on, and a few highlights. */
export function runDebrief({ splits, deltas, finish, ghostFinish, topSpeed, ideal, who = 'the ghost', seed = '', limit = 3 }: {
  splits: Split[]; deltas: Map<number, number | null>; finish: number | null; ghostFinish: number | null;
  topSpeed: number | null; ideal: number | null; who?: string; seed?: string; limit?: number }): RunDebrief | null {
  const timed = splits.flatMap(row => {
    const value = row.corner == null ? null : deltas.get(row.corner);
    return value == null ? [] : [{ row, corner: row.corner!, delta: value }];
  });
  const highlights: string[] = [];
  const why = (row: Split, tone: 'good' | 'bad') => cornerObservations(row.current, row.reference, who).find(item => item.tone === tone)?.text;
  // Against your best ever, nothing can beat it, so the good corners are the ones where this run matched it.
  const bestEver = who !== 'the ghost';
  const best = bestEver ? timed.filter(item => item.delta <= .02).sort((a, b) => a.delta - b.delta).slice(0, limit)
    .map(item => ({ corner: item.corner, delta: item.delta, why: item.delta <= .005 ? 'This run is your best ever here.' : 'Within a whisker of your best ever.' }))
    : timed.filter(item => item.delta <= -.03).sort((a, b) => a.delta - b.delta).slice(0, limit)
    .map(item => ({ corner: item.corner, delta: item.delta, why: why(item.row, 'good') }));
  const improve = timed.filter(item => item.delta >= .03).sort((a, b) => b.delta - a.delta).slice(0, limit)
    .map(item => ({ corner: item.corner, delta: item.delta, why: why(item.row, 'bad') }));
  if (!timed.length && finish == null) return null;

  let headline = '';
  const yay = word(praise, seed).toLowerCase(), boo = word(oops, seed).toLowerCase();
  if (finish != null && ghostFinish != null) {
    const gap = finish - ghostFinish;
    headline = Math.abs(gap) < .005 ? 'dead even with the ghost. spooky.'
      : gap < 0 ? `${yay} ${fixed(gap, 2)} s faster than the ghost.` : `${boo} ${fixed(gap, 2)} s slower than the ghost.`;
  } else if (timed.length) {
    const sum = timed.reduce((total, item) => total + item.delta, 0);
    headline = Math.abs(sum) < .005 ? 'oh'
      : sum < 0 ? `${yay} ${fixed(sum, 2)} s gained on the ghost over the ${timed.length} corners you finished.`
      : `${boo} ${fixed(sum, 2)} s lost to the ghost over the ${timed.length} corners you finished.`;
  }
  if (timed.length) {
    const won = timed.filter(item => item.delta < 0).length;
    if (bestEver) highlights.push(`Your best ever in ${timed.filter(item => item.delta <= .005).length} of ${timed.length} corners.`);
    else highlights.push(`Faster than the ghost in ${won} of ${timed.length} corners.`);
    const gained = timed.filter(item => item.delta < 0).reduce((total, item) => total + item.delta, 0);
    const lost = timed.filter(item => item.delta > 0).reduce((total, item) => total + item.delta, 0);
    if (gained < -.05 && lost > .05) highlights.push(`Gained ${fixed(gained, 2)} s in some corners and gave back ${fixed(lost, 2)} s in others.`);
    if (improve.length) {
      const recoverable = improve.reduce((total, item) => total + item.delta, 0);
      highlights.push(`Matching the ghost in ${improve.map(item => 'T' + item.corner).join(', ')} alone would be worth about ${fixed(recoverable, 2)} s.`);
    }
  }
  if (topSpeed != null) highlights.push(`Top speed ${fixed(topSpeed * MPH)} mph.`);
  if (ideal != null && finish != null && finish - ideal > .05)
    highlights.push(`Your best sectors from every attempt add up to ${fixed(finish - ideal, 2)} s quicker than this run.`);
  const say = (text: string) => text.replace(/the ghost/g, who);
  return { headline: say(headline), best, improve, highlights: highlights.map(say) };
}
