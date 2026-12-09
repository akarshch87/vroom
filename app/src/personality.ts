// vroom's personality: margin notes on hover, and a few easter eggs.
// Everything here is decoration. It never changes data or what a button does.

type Rule = { match: (el: HTMLElement) => boolean; lines: string[] };

const text = (el: HTMLElement) => (el.textContent || '').trim().toLowerCase();
const label = (el: HTMLElement) => (el.getAttribute('aria-label') || '').toLowerCase();

const rules: Rule[] = [
  { match: el => el.classList.contains('wordmark'), lines: [
    'vroom vroom, motherfucker.', 'every drive you have ever done. yes, even that one.', 'beep beep, bitch.', 'home sweet garage.'] },
  { match: el => label(el) === 'settings', lines: [
    'nerd shit lives in here.', 'fiddle with the knobs.', "don't touch anything you can't explain."] },
  { match: el => !!el.querySelector('.rec-dot'), lines: [
    'clip it or it didn’t happen.', 'smile, you’re on camera.', 'pics or it didn’t happen.'] },
  { match: el => text(el) === 'start drive', lines: ['send it.', 'foot down, brain off.', 'no brakes. only vibes.'] },
  { match: el => text(el) === 'stop drive', lines: ['park it, Schumacher.', 'and… scene.'] },
  { match: el => text(el).startsWith('play'), lines: [
    'roll the tape.', 'watch yourself be mid.', 'instant regret, now in replay.'] },
  { match: el => label(el) === 'restart replay', lines: ['from the top, maestro.', 'again. but cleaner this time.'] },
  { match: el => label(el) === 'show favorites only', lines: ['only the bangers.', 'the good shit only.'] },
  { match: el => /delete/.test(text(el)) || el.classList.contains('danger-quiet'), lines: [
    'yeet it into the sun.', 'witness protection for bad laps.', 'it never happened. officially.'] },
  { match: el => el.classList.contains('pb-badge'), lines: ['look at you go.', 'certified not slow.', 'frame this one.'] },
  { match: el => el.classList.contains('dnf'), lines: ['we don’t talk about this one.', 'skill issue (temporary).'] },
  { match: el => /zoom in|zoom into/.test(label(el)), lines: ['enhance.', 'ENHANCE.'] },
  { match: el => /follow/.test(label(el)), lines: ['stalker mode.', 'keeping an eye on you.'] },
  { match: el => el.closest('.topbar nav') != null && text(el) === 'races', lines: ['the hall of fame. and shame.'] },
  { match: el => el.closest('.topbar nav') != null && text(el) === 'live', lines: ['real-time judgement.'] },
  { match: el => el.closest('.topbar nav') != null && text(el) === 'garage', lines: ['your toys.', 'the stable.'] },
  { match: el => el.closest('.topbar nav') != null && text(el) === 'stats', lines: ['numbers don’t lie. sadly.'] },
  { match: el => el.classList.contains('ghost-select'), lines: ['race your past self. they’re slower. probably.'] },
  { match: el => /export/.test(text(el)), lines: ['post it. flex responsibly.'] },
  { match: el => text(el) === 'ask', lines: ['ask away. vroomie will judge you.'] },
];

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const pick = <T,>(items: T[]) => items[Math.floor(Math.random() * items.length)];

function note(): HTMLDivElement {
  let el = document.querySelector<HTMLDivElement>('.margin-note');
  if (!el) { el = document.createElement('div'); el.className = 'margin-note'; el.setAttribute('aria-hidden', 'true'); document.body.appendChild(el); }
  return el;
}

function toast(message: string) {
  const el = document.createElement('div');
  el.className = 'egg-toast'; el.setAttribute('role', 'status'); el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.classList.add('gone'), 3200);
  setTimeout(() => el.remove(), 3800);
}

function marginNotes() {
  let timer = 0, current: HTMLElement | null = null;
  const hide = () => {
    clearTimeout(timer);
    if (current?.dataset.vroomTitle != null) { current.title = current.dataset.vroomTitle; delete current.dataset.vroomTitle; }
    current = null; note().classList.remove('shown');
  };
  document.addEventListener('pointerover', event => {
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('button, .pb-badge, .ghost-select');
    if (target === current) return;
    hide();
    if (!target || (target as HTMLButtonElement).disabled) return;
    const rule = rules.find(r => r.match(target));
    if (!rule) return;
    current = target;
    timer = window.setTimeout(() => {
      if (current !== target || !target.isConnected) return;
      if (target.title) { target.dataset.vroomTitle = target.title; target.title = ''; }
      const el = note(), box = target.getBoundingClientRect();
      el.textContent = pick(rule.lines);
      el.style.left = Math.min(window.innerWidth - 260, Math.max(8, box.left + box.width / 2 - 60)) + 'px';
      el.style.top = (box.bottom + 10 > window.innerHeight - 60 ? box.top - 44 : box.bottom + 10) + 'px';
      el.style.setProperty('--tilt', (Math.random() * 4 - 2).toFixed(1) + 'deg');
      el.classList.add('shown');
    }, 550);
  });
  document.addEventListener('pointerdown', hide, true);
  window.addEventListener('blur', hide);
}

// Up up down down left right left right B A: drift mode.
function konami() {
  const code = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a'];
  let at = 0;
  document.addEventListener('keydown', event => {
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    at = key === code[at] ? at + 1 : key === code[0] ? 1 : 0;
    if (at < code.length) return;
    at = 0;
    const on = document.documentElement.classList.toggle('drift-mode');
    toast(on ? 'drift mode: on. you absolute menace.' : 'drift mode: off. boring, but fine.');
  });
}

// Type "vroom" anywhere outside a text box and the top bar revs.
function rev() {
  let typed = '';
  document.addEventListener('keydown', event => {
    const el = event.target as HTMLElement;
    if (el.closest('input, textarea, select, [contenteditable]')) return;
    typed = (typed + event.key.toLowerCase()).slice(-5);
    if (typed !== 'vroom') return;
    typed = '';
    const bar = document.querySelector('.topbar');
    if (!bar || reduced()) { toast('VROOM VROOM.'); return; }
    bar.classList.remove('revving'); void (bar as HTMLElement).offsetWidth; bar.classList.add('revving');
    setTimeout(() => bar.classList.remove('revving'), 900);
  });
}

// Click the wordmark seven times quickly and a car drives across the top bar.
function wordmarkCar() {
  let clicks: number[] = [];
  document.addEventListener('click', event => {
    if (!(event.target as HTMLElement).closest('.wordmark')) return;
    const now = Date.now();
    clicks = [...clicks.filter(time => now - time < 2500), now];
    if (clicks.length < 7) return;
    clicks = [];
    toast('ok ok, we get it, you like cars.');
    if (reduced()) return;
    const car = document.createElement('div');
    car.className = 'egg-car'; car.setAttribute('aria-hidden', 'true');
    car.innerHTML = '<svg viewBox="0 0 64 24" width="64" height="24"><path d="M4 17h56v-4c0-2-1-3-3-3l-9-1-8-5H22l-8 5-8 1c-1 0-2 1-2 3z" fill="currentColor"/><circle cx="17" cy="18" r="4.5" fill="#16140f"/><circle cx="48" cy="18" r="4.5" fill="#16140f"/></svg>';
    document.body.appendChild(car);
    setTimeout(() => car.remove(), 2200);
  });
}

// Late-night driving gets one comment per session.
function lateNight() {
  const hour = new Date().getHours();
  if (hour >= 1 && hour < 5 && !sessionStorage.getItem('vroom.late')) {
    sessionStorage.setItem('vroom.late', '1');
    setTimeout(() => toast(`it’s ${hour} am. go to bed. or set a PB. your call.`), 2500);
  }
}

export function startPersonality() {
  marginNotes(); konami(); rev(); wordmarkCar(); lateNight();
}
