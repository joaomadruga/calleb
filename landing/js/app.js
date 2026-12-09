/* Calleb — landing page choreography
   1. Intro: a call to "Worst Provider Center" (ringback, IVR voice, hold music)
   2. Hand-off: exit the call to reveal the landing page
   3. Scroll: Calleb docks at an anchor per section and changes state
   4. Demo: scripted calls with a capability switch */
(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
let REDUCED = reducedMotion.matches;
const BASE = 240;
const FOOT = 0.398;
const RISE_MS = 740;
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const pad = n => String(n).padStart(2, '0');
const fmt = sec => {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60;
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
};

if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
window.scrollTo({ top: 0, behavior: 'instant' });

/* ============================================================
   CHARACTER
   ============================================================ */
const mascot = createMascot($('#mascotHost'), { mode: 'idle' });
const charEl = $('#char'), physEl = $('#charPhys'), shadowEl = $('#charShadow');
const bubbleEl = $('#bubble'), rippleEl = $('#ripple'), nav = $('#nav');

const C = {
  phase: 'intro',            // intro | ivr | dropping | rising | live
  x: innerWidth / 2, y: innerHeight / 2, s: 1, vx: 0, vy: 0, vs: 0,
  py: 0, pvy: 0, riseAt: 0, bounces: 0, dx0: 0, dropT: 0, dropDur: 1,
  q: 0, qv: 0, r: 0, rv: 0,
  tempEye: null, tempEyeUntil: 0,
  scene: null, lastTx: 0, lastTy: 0
};
const G = 4400, REST = 0.30;

function floor() {
  const viewport = window.visualViewport;
  return viewport ? viewport.offsetTop + viewport.height : innerHeight;
}

function tempEye(e, sec) { C.tempEye = e; C.tempEyeUntil = performance.now() + sec * 1000; }

let bubbleTimer = 0;
function say(text, ms = 2400, speak = false) {
  bubbleEl.textContent = text;
  bubbleEl.classList.add('is-on');
  clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(() => bubbleEl.classList.remove('is-on'), ms);
  if (speak && Sound.isOn()) Sound.say(text, 'agent');
}

function ripple(x, y) {
  rippleEl.style.left = x + 'px'; rippleEl.style.top = y + 'px';
  rippleEl.classList.remove('is-go'); void rippleEl.offsetWidth; rippleEl.classList.add('is-go');
}

/* ---------- drop physics: gravity, restitution, squash & stretch ---------- */
function impact(v) {
  C.bounces++;
  const k = Math.min(v, 2400);
  C.qv += k * 0.0016;                                  // squash kick
  C.rv += (C.bounces % 2 ? 1 : -1) * k * 0.012;        // little wobble
  Sound.thump(Math.min(1, v / 1800));
  if (C.bounces === 1) {
    ripple(C.x + (C.dxNow || 0), floor() - 2);
    tempEye('-', 0.16);
  }
}
function physics(dt) {
  const n = 4, h = dt / n;
  // distance from the floor up to the resting spot (centre anchor)
  const D = Math.max(40, floor() - C.y - BASE * C.s * FOOT);
  for (let i = 0; i < n; i++) {
    if (C.phase === 'dropping') {
      const prev = C.pvy;
      C.pvy += G * h; C.py += C.pvy * h;
      // second bounce peaks exactly at the centre: catch it at the apex (velocity ~0)
      if (C.bounces >= 2 && prev < 0 && C.pvy >= 0) {
        C.py = 0; C.pvy = 0;   // offset is 0 in live: same spot as -D here
        C.phase = 'live'; settle();
        break;
      }
      if (C.py >= 0) {
        C.py = 0;
        const v = C.pvy;
        impact(v);
        // bounce 1: well above the centre; bounce 2: just enough to reach it
        const apex = C.bounces === 1 ? D * 1.45 : D;
        C.pvy = -Math.sqrt(2 * G * apex);
      }
    }
    const air = C.py < -0.5;
    const qt = air ? -Math.min(0.14, Math.abs(C.pvy) / 14000) : 0;   // stretch while airborne
    C.qv += (-2 * 0.3 * 26 * C.qv - 26 * 26 * (C.q - qt)) * h; C.q += C.qv * h;
    C.rv += (-2 * 0.25 * 14 * C.rv - 14 * 14 * C.r) * h; C.r += C.rv * h;
  }
}

/* ---------- scenes ---------- */
const scenes = $$('[data-scene]').map(el => ({
  el, name: el.dataset.scene, anchor: $('[data-anchor]', el),
  mode: el.dataset.mode || 'idle', eye: el.dataset.eye || null
}));
const sceneBy = Object.fromEntries(scenes.map(s => [s.name, s]));

function progress(sc) {
  const r = sc.el.getBoundingClientRect(), span = r.height - innerHeight;
  return span > 0 ? clamp(-r.top / span) : clamp((innerHeight * 0.5 - r.top) / r.height);
}
function anchorTarget(sc) {
  const r = sc.anchor.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2, s: r.width / BASE };
}
// the scene whose anchor is closest to the middle of the screen (with a little hysteresis)
function pickScene() {
  const mid = innerHeight / 2;
  let best = null, bestD = Infinity, curD = Infinity;
  for (const sc of scenes) {
    const t = anchorTarget(sc), d = Math.abs(t.y - mid);
    if (sc === C.scene) curD = d;
    if (d < bestD) { bestD = d; best = sc; }
  }
  if (C.scene && best !== C.scene && curD - bestD < 40) return C.scene;
  return best;
}

/* ---------- chaos (the old way) ---------- */
const chaosField = $('#chaosField'), chaosTitle = $('#chaosTitle');
let hcs = [];
const refreshCards = () => { hcs = $$('.hc', chaosField).filter(h => h.offsetParent !== null); };
refreshCards();
let swept = false, sweptOnce = false;
function chaosUpdate(p) {
  hcs.forEach((h, i) => h.classList.toggle('is-on', p > 0.03 + i * 0.05));
  const s = p > 0.56;
  if (s !== swept) {
    swept = s;
    chaosField.classList.toggle('is-swept', s);
    chaosTitle.classList.toggle('is-b', s);
    if (s && !sweptOnce) { sweptOnce = true; say("I've got these.", 1800); }
  }
  if (s) return { mode: 'done' };
  return { mode: p > 0.03 ? 'blocked' : 'wait' };
}

/* ---------- steps ---------- */
const stepEls = $$('.step'), vcards = $$('.vcard'), stepBar = $('#stepBar'), v2time = $('#v2time');
let stepIdx = 0, v2sec = 41 * 60 + 12;
function stepsUpdate(p) {
  const i = p < 0.34 ? 0 : p < 0.67 ? 1 : 2;
  if (i !== stepIdx) {
    stepIdx = i;
    stepEls.forEach((s, k) => s.classList.toggle('is-on', k === i));
    vcards.forEach((v, k) => v.classList.toggle('is-on', k === i));
  }
  stepBar.style.transform = `scaleX(${p.toFixed(3)})`;
  return { mode: ['think', 'work', 'done'][i] };
}

const cta = { mode: 'idle' };
const controllers = {
  chaos: chaosUpdate,
  steps: stepsUpdate,
  demo: () => {
    if (!demo.started) { demo.started = true; select('negotiate'); }
    return { mode: demo.mode };
  },
  cta: () => ({ mode: cta.mode })
};

/* ---------- frame ---------- */
let last = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now;

  if (C.phase === 'intro') {
    if (!REDUCED) updateGlow(now, dt);
    if (wheelTarget !== null) advanceWheel(dt);
  }

  if (C.phase === 'dropping' || C.phase === 'rising' || C.phase === 'live') {
    const sc = C.phase === 'live' ? pickScene() : sceneBy.hero;
    let state = { mode: sc.mode, eye: sc.eye };
    if (C.phase === 'live' && controllers[sc.name]) Object.assign(state, controllers[sc.name](progress(sc)));

    // target, clamped into a calm band of the viewport
    const t = anchorTarget(sc);
    const tx = t.x, ty = clamp(t.y, innerHeight * 0.16, innerHeight * 0.84), ts = t.s;

    if (C.phase !== 'live' || REDUCED) {
      C.x = tx; C.y = ty; C.s = ts; C.vx = C.vy = C.vs = 0;
    } else {
      // same anchor: follow it rigidly (no scroll lag); new anchor: spring over
      if (sc === C.scene) { C.x += tx - C.lastTx; C.y += ty - C.lastTy; }
      const W = 10, n = 2, h = dt / n;
      for (let i = 0; i < n; i++) {
        C.vx += (-2 * W * C.vx - W * W * (C.x - tx)) * h; C.x += C.vx * h;
        C.vy += (-2 * W * C.vy - W * W * (C.y - ty)) * h; C.y += C.vy * h;
        C.vs += (-2 * W * C.vs - W * W * (C.s - ts)) * h; C.s += C.vs * h;
      }
    }
    if (C.scene && sc !== C.scene && C.phase === 'live') { clearTimeout(bubbleTimer); bubbleEl.classList.remove('is-on'); }
    if (sc !== C.scene) charEl.classList.toggle('is-on-hero', sc.name === 'hero');
    C.scene = sc; C.lastTx = tx; C.lastTy = ty;

    if (C.phase === 'live') mascot.setMode(state.mode);
    mascot.setEye(now < C.tempEyeUntil ? C.tempEye : (C.phase === 'live' ? state.eye : null));

    physics(dt);

    // render
    const floorOffset = floor() - C.y - BASE * C.s * FOOT;
    let offset = 0;
    let shadowOffset = 0;
    let dx = 0;
    if (C.phase === 'dropping') {
      offset = floorOffset + C.py;
      shadowOffset = floorOffset;
      C.dropT += dt;
      dx = C.dx0 * (1 - Math.min(1, C.dropT / C.dropDur));   // constant horizontal speed, left → right
      C.dxNow = dx;
    } else if (C.phase === 'rising') {
      const p = clamp((now - C.riseAt) / RISE_MS);
      const eased = p * p * (3 - 2 * p);
      offset = floorOffset * (1 - eased);
      shadowOffset = offset;
      if (p === 1) settle();
    }
    const travel = Math.min(0.08, Math.hypot(C.vx, C.vy) / 14000);
    const sx = (1 + C.q * 0.7) * (1 - travel * 0.5), sy = (1 - C.q) * (1 + travel);
    charEl.style.transform = `translate3d(${(C.x - BASE / 2).toFixed(2)}px,${(C.y - BASE / 2).toFixed(2)}px,0) scale(${C.s.toFixed(4)})`;
    const roll = dx / (BASE * C.s * 0.42) * 57.3;   // rolls as it travels
    physEl.style.transform = `translate3d(${(dx / C.s).toFixed(2)}px,${(offset / C.s).toFixed(2)}px,0) rotate(${(C.r + roll).toFixed(2)}deg) scale(${sx.toFixed(4)},${sy.toFixed(4)})`;
    const k = 1 - Math.min(1, -C.py / 600) * 0.7;
    shadowEl.style.transform = `translateY(${(shadowOffset / C.s).toFixed(2)}px) scale(${k.toFixed(3)})`;
    shadowEl.style.opacity = sc.name === 'hero' ? k.toFixed(3) : '0';

    mascot.setRect(C.x + dx, C.y + offset, BASE * C.s);
    if (REDUCED) mascot.drawStill();
    else mascot.tick(dt);

    // bubble rides above-right of the head, kept on screen
    if (bubbleEl.classList.contains('is-on')) {
      const bw = bubbleEl.offsetWidth;
      let bx = C.x + BASE * C.s * 0.19;
      const by = C.y - BASE * C.s * (sc.name === 'hero' ? 0.38 : 0.1) + offset;
      bx = Math.min(bx, innerWidth - bw - 12);
      bubbleEl.style.transform = `translate3d(${bx.toFixed(1)}px,${by.toFixed(1)}px,0) translateY(-100%)`;
    }

    // step 02 live timer
    if (sc.name === 'steps' && stepIdx === 1) {
      const before = Math.floor(v2sec); v2sec += dt;
      if (Math.floor(v2sec) !== before) v2time.textContent = '00:' + fmt(v2sec).padStart(5, '0');
    }
    demoClock();
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

/* ============================================================
   INTRO — Worst Provider Center
   ============================================================ */
const intro = $('#intro'), captions = $('#captions'), introStatus = $('#introStatus');
const introGlow = $('.intro-glow', intro);
const keypad = $('#keypad'), introTimer = $('#introTimer'), iosGrid = $('#iosGrid'), digits = $('#digits');
const rescueBtn = $('#introHint');
const speakerBtn = $('#speakerBtn'), muteBtn = $('#muteBtn'), keypadBtn = $('#keypadBtn');
const ivr = { token: 0, t0: 0, timer: 0, holding: false, wake: null, rescueSpoken: false };

const IVR_LINES = [
  { t: 'Thank you for calling Worst Provider Center. Your call is very important to us.' },
  { t: 'Please listen carefully, as our menu options have recently changed.' },
  { t: "For billing questions we won't be able to answer, press 1." },
  { t: 'To cancel your service, press 2.' },
  { t: '… That option is no longer available.' },
  { t: 'To be transferred to a department that will transfer you back, press 3.' },
  { t: 'To hear these options again, press 9.' },
  { t: 'Please hold. Your estimated wait time is: ninety-four minutes.' }
];
const HOLD_LINES = [
  'Your call is very important to us. Please stay on the line.',
  'Did you know? Most answers can be found on our website.',
  'You are now caller number 37.'
];

let glowImpulse = 0, glowLevel = 0;
function pulseGlow(strength = 1) {
  glowImpulse = Math.max(glowImpulse, strength);
}
function updateGlow(now, dt) {
  const idle = 0.24 + 0.17 * Math.sin(now / 580);
  const target = Math.max(idle, glowImpulse, Sound.level());
  glowImpulse *= Math.exp(-dt * 7);
  glowLevel += (target - glowLevel) * (1 - Math.exp(-dt * (target > glowLevel ? 23 : 9)));
  introGlow.style.opacity = (0.42 + glowLevel * 0.58).toFixed(3);
}

function caption(text) {
  if (!Sound.isOn()) pulseGlow(0.55);
  $$('.cap', captions).forEach(c => { c.classList.remove('cap-now'); c.classList.add('cap-old'); });
  while (captions.children.length > 2) captions.firstElementChild.remove();
  const p = document.createElement('p'); p.className = 'cap cap-now'; p.textContent = text;
  captions.appendChild(p);
}
// speak a line; resolves 'again' if the speaker is switched on mid-line (the line restarts with sound)
function sayLine(text) {
  return new Promise(res => {
    ivr.wake = () => res('again');
    Sound.say(text, 'ivr', pulseGlow).then(() => res('done'));
  });
}

// the call is already rolling when the page opens
async function startCall() {
  const token = ++ivr.token, alive = () => token === ivr.token;
  pulseGlow(0.55);
  ivr.t0 = performance.now() - 3000;
  const tick = () => { introTimer.textContent = fmt((performance.now() - ivr.t0) / 1000); };
  tick(); ivr.timer = setInterval(tick, 250);

  for (let i = 0; i < IVR_LINES.length; i++) {
    if (!alive()) return;
    if (i > 0) caption(IVR_LINES[i].t);
    else if (!captions.textContent.includes('important')) caption(IVR_LINES[0].t);
    const r = await sayLine(IVR_LINES[i].t);
    if (!alive()) return;
    if (r === 'again') { i--; continue; }
    await sleep(220);
  }
  if (!alive()) return;
  ivr.holding = true;
  introStatus.textContent = 'On hold · you are caller number 38';
  caption('♪ Please continue to hold ♪');
  Sound.startHold(0.6);
  let n = 0;
  while (alive()) {
    await sleep(9000); if (!alive()) return;
    const m = HOLD_LINES[n++ % HOLD_LINES.length];
    caption(m);
    await Sound.say(m, 'ivr', pulseGlow);
  }
}

speakerBtn.addEventListener('click', () => {
  const on = !Sound.isOn();
  Sound.setOn(on);
  if (!on) return;
  if (!ivr.rescueSpoken) {
    ivr.rescueSpoken = true;
    Sound.say(rescueBtn.textContent, 'agent', pulseGlow);
  }
  if (ivr.holding) Sound.startHold(0.6);
  else ivr.wake?.();
});
muteBtn.addEventListener('click', () => muteBtn.setAttribute('aria-pressed', String(muteBtn.getAttribute('aria-pressed') !== 'true')));
function showKeypad(show) {
  keypad.hidden = !show; iosGrid.hidden = show;
  $('.ios').classList.toggle('is-keypad', show);
  keypadBtn.setAttribute('aria-pressed', String(show));
}
keypadBtn.addEventListener('click', () => showKeypad(true));
$('#hideKeypad').addEventListener('click', () => showKeypad(false));
$$('[data-k]', keypad).forEach(b => b.addEventListener('click', () => {
  Sound.dtmf(b.dataset.k);
  digits.textContent = (digits.textContent + b.dataset.k).slice(-14);
}));

let dismissProgress = 0;
let wheelTarget = null;
let lastWheel = -Infinity;
const WHEEL_QUIET_MS = 180;
const DROP_START = 0.55;
let drag;
let ignoreClick = false;

function previewDismiss(progress) {
  dismissProgress = clamp(progress);
  if (REDUCED) return;
  intro.style.setProperty('--dismiss', dismissProgress.toFixed(3));
  document.body.style.setProperty('--hero-preview', dismissProgress.toFixed(3));
}

function handOff({ instant = REDUCED, moveFocus = false } = {}) {
  if (C.phase !== 'intro') return;
  ivr.token++; clearInterval(ivr.timer);
  Sound.stopAll();

  C.phase = 'dropping';
  const t = anchorTarget(sceneBy.hero);
  C.x = t.x; C.y = t.y; C.s = t.s; C.scene = sceneBy.hero; C.lastTx = t.x; C.lastTy = t.y;
  wheelTarget = null;
  if (instant) {
    showLandingImmediately(moveFocus);
    return;
  }
  C.py = -floor() - BASE * C.s * 0.35 - 40;
  C.pvy = 0; C.bounces = 0;
  // flight time = fall + full first bounce (apex 1.45·D) + rise to centre (D), matching physics()
  const D = Math.max(40, floor() - C.y - BASE * C.s * FOOT);
  C.dropDur = Math.sqrt(2 * -C.py / G) + 2 * Math.sqrt(2 * 1.45 * D / G) + Math.sqrt(2 * D / G);
  C.dropT = 0;
  C.dx0 = -Math.min(innerWidth * 0.42, 560);

  // the call stays on screen as noname flies in, and dissolves while it falls to the first bounce
  const fall = Math.sqrt(2 * -C.py / G);
  document.body.classList.add('is-entering');
  intro.style.setProperty('--leave-delay', Math.round(fall * 250) + 'ms');
  intro.style.setProperty('--leave-dur', Math.round(fall * 750) + 'ms');
  intro.style.setProperty('--shrink-dur', Math.round(fall * 1350) + 'ms');
  intro.classList.remove('is-dragging', 'is-scrubbing');
  intro.classList.add('is-leaving');
  intro.inert = true;
  previewDismiss(1);
  nav.classList.add('is-on');
  setTimeout(() => intro.remove(), Math.round(C.dropDur * 1000) + 100);
  charEl.classList.add('is-on', 'has-shadow', 'is-on-hero');
  mascot.setMode('idle');
  tempEye('w', 9);
}

function showLandingImmediately(moveFocus = false) {
  C.py = C.pvy = C.q = C.qv = C.r = C.rv = 0;
  document.body.classList.add('skip-intro-motion');
  nav.classList.add('is-on');
  charEl.classList.add('is-on', 'has-shadow', 'is-on-hero');
  intro.remove();
  settle({ instant: true });
  if (moveFocus) $('.hero-title').focus({ preventScroll: true });
}

function settle({ instant = false } = {}) {
  C.phase = 'live';
  document.body.classList.remove('is-entering');
  document.body.style.removeProperty('--hero-preview');
  $$('.hero .rv').forEach(el => el.classList.add('is-in'));
  if (instant) {
    document.body.classList.remove('is-locked');
    return;
  }
  tempEye('^', 1.2);
  setTimeout(() => say("Hi. I'll take it from here.", 2800, true), 300);
  setTimeout(() => document.body.classList.remove('is-locked'), 600);
}

function exitFromButton(e) {
  e.stopPropagation();
  const fromKeyboard = e.detail === 0;
  handOff({ instant: REDUCED || fromKeyboard, moveFocus: fromKeyboard });
}
rescueBtn.addEventListener('click', exitFromButton);
$('#endBtn').addEventListener('click', exitFromButton);
$('#endBtn2').addEventListener('click', exitFromButton);
// anywhere that isn't a phone control hands the call off
intro.addEventListener('click', e => { if (!ignoreClick && !e.target.closest('[data-keep]')) handOff(); });
window.addEventListener('keydown', e => {
  if (C.phase !== 'intro' || e.key !== 'Escape' || e.defaultPrevented) return;
  e.preventDefault();
  handOff({ instant: true, moveFocus: true });
});
reducedMotion.addEventListener('change', e => {
  REDUCED = e.matches;
  if (!REDUCED) return;
  if (C.phase === 'dropping' || C.phase === 'rising') showLandingImmediately();
  else if (C.phase === 'intro') {
    introGlow.style.removeProperty('opacity');
    intro.style.removeProperty('--dismiss');
    document.body.style.removeProperty('--hero-preview');
  }
});
function dismissDistance() {
  return clamp(innerHeight * .28, 140, 240);
}

function advanceWheel(dt) {
  const progress = dismissProgress + (wheelTarget - dismissProgress) * (1 - Math.exp(-dt * 13));
  if (Math.abs(wheelTarget - progress) >= .008) {
    previewDismiss(progress);
    if (!REDUCED && dismissProgress >= DROP_START) handOff();
    return;
  }
  previewDismiss(wheelTarget);
  wheelTarget = null;
  if (dismissProgress >= (REDUCED ? 1 : DROP_START)) handOff();
}

window.addEventListener('wheel', e => {
  if (e.ctrlKey || e.deltaY === 0) return;
  const now = performance.now();
  if (C.phase !== 'intro') {
    if (document.body.classList.contains('is-locked') || now - lastWheel < WHEEL_QUIET_MS) {
      e.preventDefault();
      lastWheel = now;
    }
    return;
  }
  if (drag) { e.preventDefault(); return; }
  if (intro.querySelector('.is-keypad') && intro.scrollHeight > intro.clientHeight + 2) return;
  e.preventDefault();
  lastWheel = now;
  intro.classList.add('is-scrubbing');
  const units = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? innerHeight : 1;
  const distance = clamp(innerHeight * .65, 360, 650);
  wheelTarget = clamp((wheelTarget ?? dismissProgress) + e.deltaY * units / distance);
  if (REDUCED && wheelTarget === 1) handOff();
}, { passive: false });

intro.addEventListener('pointerdown', e => {
  if (!e.isPrimary || e.button !== 0 || e.target.closest('button') || e.target.closest('.is-keypad')) return;
  wheelTarget = null;
  intro.classList.remove('is-scrubbing');
  drag = { id: e.pointerId, start: e.clientY, progress: dismissProgress, moved: false };
});

window.addEventListener('pointermove', e => {
  if (C.phase !== 'intro' || drag?.id !== e.pointerId) return;
  const distance = drag.start - e.clientY;
  if (!drag.moved) {
    if (Math.abs(distance) < 8) return;
    drag.moved = true;
    ignoreClick = true;
    intro.classList.add('is-dragging');
  }
  previewDismiss(drag.progress + distance / dismissDistance());
});

function finishDrag(e) {
  if (drag?.id !== e.pointerId) return;
  const moved = drag.moved;
  const commit = moved && C.phase === 'intro' && e.type === 'pointerup'
    && drag.progress + (drag.start - e.clientY) / dismissDistance() >= DROP_START;
  drag = null;
  intro.classList.remove('is-dragging');
  if (moved) setTimeout(() => { ignoreClick = false; }, 0);
  if (commit) handOff();
  else if (C.phase === 'intro') previewDismiss(0);
}
window.addEventListener('pointerup', finishDrag);
window.addEventListener('pointercancel', finishDrag);

/* ============================================================
   SOUND TOGGLES
   ============================================================ */
const soundBtn = $('#soundBtn'), demoSound = $('#demoSound');
function syncSound(on) {
  soundBtn.setAttribute('aria-pressed', String(on));
  soundBtn.setAttribute('aria-label', on ? 'Turn sound off' : 'Turn sound on');
  demoSound.setAttribute('aria-pressed', String(on));
  demoSound.textContent = on ? 'Sound on' : 'Sound off';
  speakerBtn.setAttribute('aria-pressed', String(on));
}
Sound.onChange(syncSound);
startCall();   // the call is already in progress when the page opens
soundBtn.addEventListener('click', () => Sound.setOn(!Sound.isOn()));
demoSound.addEventListener('click', () => Sound.setOn(!Sound.isOn()));

/* ============================================================
   DEMO
   ============================================================ */
const SC = {
  negotiate: {
    co: 'Northwind Fiber', logo: 'N', num: '1-800-555-0142', rep: 'Dana · Northwind',
    ask: "Get my internet bill under $60. I've been a customer for 6 years. Keep my speed.",
    steps: [
      ['you', 'Making pour-over coffee.'],
      ['status', 'dial', 'Dialing'], ['mode', 'wait'], ['cap', 'Dialing Northwind Fiber'],
      ['sys', 'Calling 1-800-555-0142'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'], ['cap', 'Getting through the phone tree'],
      ['ivr', 'Welcome to Northwind Fiber. For billing, press 2.'],
      ['key', '2', 'Billing'],
      ['ivr', 'Please say or enter your account number.'],
      ['agent', '4471 0092 18.', '4, 4, 7, 1. 0, 0, 9, 2. 1, 8.'],
      ['ivr', "I'm sorry, I didn't get that."],
      ['agent', 'Representative.'],
      ['ivr', 'Transferring you to the next available agent.'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'], ['cap', "On hold, so you aren't"],
      ['you', 'Reading in the sun.'],
      ['hold', 38],
      ['status', 'talk', 'Talking to Dana'], ['mode', 'talk'], ['cap', 'Talking to Dana'],
      ['rep', 'Northwind, this is Dana. How can I help?'],
      ['agent', "Hi Dana, I'm an AI assistant calling for Alex Rivera. Alex has been with you for six years, and the bill just went up to $89. What can you do?"],
      ['rep', 'Let me take a look… I can bring it down to $75 a month.'],
      ['mode', 'think'], ['cap', 'Negotiating'],
      ['agent', 'New customers pay $55 for the same plan on your website. Can you match that for a six-year customer?'],
      ['rep', 'The best I can do is $65 a month for twelve months.'],
      ['ask', 'Northwind offered $65/mo for 12 months. You pay $89 now. Take it?', ['Take $65', 'Push for under $60'], 1, [
        [['mode', 'talk'], ['agent', 'Alex accepts. Please apply the $65 rate.'], ['rep', 'Done. The new rate starts next cycle.'],
          ['result', { title: 'Bill lowered', big: '$89 → $65/mo', list: ['$288 saved over 12 months', 'Same 1 Gbps plan', 'Confirmation NW-58213 emailed'] }]],
        [['mode', 'talk'], ['agent', "Alex's limit is under $60. Otherwise they'll switch providers today."], ['mode', 'think'],
          ['rep', 'Hold on… okay. I can apply our loyalty rate: $59 a month, locked for 24 months.'],
          ['agent', 'Perfect. Please apply it and email the confirmation.'], ['rep', 'All set. Confirmation NW-58213.', 'All set. Confirmation N W 5 8 2 1 3.'],
          ['result', { title: 'Bill lowered', big: '$89 → $59/mo', list: ['$720 saved over 24 months', 'Same 1 Gbps plan, rate locked', 'Confirmation NW-58213 emailed'] }]]
      ]]
    ]
  },
  cancel: {
    co: 'Apex Fitness', logo: 'A', num: '1-800-555-0177', rep: 'Marco · Apex',
    ask: 'Cancel my gym membership. Turn down any freezes or discounts.',
    steps: [
      ['you', 'Out for a walk.'],
      ['status', 'dial', 'Dialing'], ['mode', 'wait'], ['cap', 'Dialing Apex Fitness'],
      ['sys', 'Calling 1-800-555-0177'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'], ['cap', 'Skipping the smoothie ads'],
      ['ivr', 'Thanks for calling Apex Fitness, where every rep counts! To hear about our new smoothie bar, press 1.'],
      ['ivr', 'For membership changes, press 4.'],
      ['key', '4', 'Membership'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'], ['cap', "On hold, so you aren't"],
      ['you', 'Cooking dinner. Phone face down.'],
      ['hold', 22],
      ['status', 'talk', 'Talking to Marco'], ['mode', 'talk'], ['cap', 'Talking to Marco'],
      ['rep', 'Hey, this is Marco! Calling to upgrade today?'],
      ['agent', "Hi Marco. I'm an AI assistant calling for Alex Rivera. Alex would like to cancel their membership, effective today."],
      ['rep', 'Oh no! Before you go, I can freeze it for three months, totally free.'],
      ['mode', 'blocked'], ['cap', 'Turning down the upsell'],
      ['agent', 'Thanks, but Alex asked me to decline any freezes or offers. Please process the cancellation.'],
      ['rep', 'What about half price for six months?'],
      ['agent', 'No, thank you. Please cancel it and send the confirmation by email.'],
      ['mode', 'talk'],
      ['rep', "Alright… it's cancelled. Confirmation AF-30997.", "Alright… it's cancelled. Confirmation A F 3 0 9 9 7."],
      ['result', { title: 'Membership cancelled', big: '−$49/mo', list: ['2 retention offers declined', 'No cancellation fee', 'Confirmation AF-30997 emailed'] }]
    ]
  },
  ask: {
    co: 'Meridian Airlines', logo: 'M', num: '1-800-555-0123', rep: 'Priya · Meridian',
    ask: 'Can I bring my cello on board flight MA 212? What does it cost?',
    steps: [
      ['you', 'Practicing scales.'],
      ['status', 'dial', 'Dialing'], ['mode', 'wait'], ['cap', 'Dialing Meridian Airlines'],
      ['sys', 'Calling 1-800-555-0123'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'], ['cap', 'Arguing with a robot, politely'],
      ['ivr', "Welcome to Meridian Airlines. In a few words, tell me why you're calling."],
      ['agent', 'Special baggage question.'],
      ['ivr', 'Did you say: change my flight?'],
      ['agent', 'No.'],
      ['ivr', "Okay. Let's try again. In a few words…"],
      ['agent', 'Agent.'],
      ['ivr', 'Connecting you to a specialist.'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'], ['cap', "On hold, so you aren't"],
      ['you', 'Napping. Phone on silent.'],
      ['hold', 61],
      ['status', 'talk', 'Talking to Priya'], ['mode', 'talk'], ['cap', 'Talking to Priya'],
      ['rep', 'Meridian Airlines, this is Priya.'],
      ['agent', "Hi Priya, I'm an AI assistant calling for Alex Rivera. Alex is on flight MA 212 next Friday and wants to bring a cello into the cabin. Is that allowed, and what does it cost?"],
      ['rep', "Yes. Instruments that size need their own seat. On that flight it's $129."],
      ['mode', 'think'], ['cap', 'Thinking one step ahead'],
      ['agent', 'Alex is in 14C. Could you hold 14D for the cello for 24 hours?'],
      ['mode', 'talk'],
      ['rep', 'Sure. 14D is held until tomorrow at 6 PM.'],
      ['result', { title: 'Question answered', big: 'Yes · $129 seat', list: ['Seat 14D held next to Alex for 24 h', 'Pay by link, no second call', 'Policy summary sent to your inbox'] }]
    ]
  },
  dispute: {
    co: 'Halcyon Bank', logo: 'H', num: '1-800-555-0166', rep: 'Jordan · Halcyon',
    ask: "Dispute a $214 charge from GLOBEX*SVC on Nov 28. I don't recognize it.",
    steps: [
      ['you', 'At the farmers market.'],
      ['status', 'dial', 'Dialing'], ['mode', 'wait'], ['cap', 'Dialing Halcyon Bank'],
      ['sys', 'Calling 1-800-555-0166'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'], ['cap', 'Getting through the phone tree'],
      ['ivr', 'Welcome to Halcyon Bank. Please enter the last four digits of your card.'],
      ['keys', '8802', 'Card ending 8802'],
      ['ivr', 'To report a lost card, press 1. For questions about a charge, press 3.'],
      ['key', '3', 'Charges'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'], ['cap', "On hold, so you aren't"],
      ['you', 'Choosing peaches.'],
      ['hold', 18],
      ['status', 'talk', 'Talking to Jordan'], ['mode', 'talk'], ['cap', 'Talking to Jordan'],
      ['rep', 'Halcyon card services, this is Jordan.'],
      ['agent', "Hi Jordan, I'm an AI assistant calling for Alex Rivera. Alex wants to dispute a $214 charge from GLOBEX SVC on November 28th. They don't recognize it."],
      ['rep', 'I can help with that. First I need to verify the cardholder.'],
      ['ask', "Halcyon needs to verify it's you. How do you want to do it?", ['Join for 20 sec', 'Send me a code'], 1, [
        [['youjoin', 18], ['you-line', 'You joined the call · 0:18'], ['rep', "Thanks, Alex. You're verified."]],
        [['you-line', 'You approved a one-time code'], ['rep', "Got it, the code checks out. You're verified."]]
      ]],
      ['mode', 'talk'], ['you', 'Back to the peaches.'],
      ['rep', "I've opened a dispute and issued a provisional credit of $214. A new card is on its way."],
      ['agent', 'Thank you. Please email the case number to Alex.'],
      ['rep', 'Done. Case HB-77120.', 'Done. Case H B 7 7 1 2 0.'],
      ['result', { title: 'Charge disputed', big: '+$214 credited', list: ['Provisional credit posted today', 'New card arriving in 3 days', 'Case HB-77120'] }]
    ]
  }
};
const ORDER = ['negotiate', 'cancel', 'ask', 'dispute'];
const LABEL = { negotiate: 'Negotiate a bill', cancel: 'Cancel a subscription', ask: 'Ask a question', dispute: 'Dispute a charge' };

const transcript = $('#transcript'), callPill = $('#callPill'), callPillText = $('#callPillText'), callTime = $('#callTime');
const agentCaption = $('#agentCaption'), youNow = $('#youNow'), youAgent = $('#youAgent'), youYou = $('#youYou');
const notif = $('#notif'), notifQ = $('#notifQ'), notifActions = $('#notifActions'), notifBar = $('#notifBar');
const result = $('#result'), resTitle = $('#resTitle'), resBig = $('#resBig'), resList = $('#resList'), nextBtn = $('#nextBtn');
const seg = $('#seg'), segBtns = $$('.seg-list button', seg), segActive = $('.seg-active', seg);

const demo = { token: 0, started: false, key: 'negotiate', mode: 'wait', t0: 0, offset: 0, holdSec: 0, youSec: 0, running: false, cancelAsk: null };
const CANCEL = Symbol('cancel');

function demoClock() {
  if (!demo.running) return;
  const sec = (performance.now() - demo.t0) / 1000 + demo.offset + demo.holdSec;
  callTime.textContent = fmt(sec);
  youAgent.textContent = Math.max(0, Math.round(sec / 60)) + ' min';
}

function setStatus(s, text) { callPill.dataset.s = s; callPillText.textContent = text; }
function setYou(text) {
  const old = $$('span', youNow);
  old.forEach(o => { o.classList.add('is-out'); setTimeout(() => o.remove(), 520); });
  const sp = document.createElement('span'); sp.textContent = text; youNow.appendChild(sp);
}
function scrollDown() { transcript.scrollTo({ top: transcript.scrollHeight, behavior: REDUCED ? 'auto' : 'smooth' }); }
function addLine(type, text, who) {
  const el = document.createElement('div');
  el.className = 'ln ln-' + type;
  if (who) { const w = document.createElement('p'); w.className = 'ln-who'; w.textContent = who; el.appendChild(w); }
  const b = document.createElement('div'); b.className = 'ln-body'; b.textContent = text; el.appendChild(b);
  transcript.appendChild(el); scrollDown();
  return el;
}
function addChip(type, html) {
  const el = document.createElement('div'); el.className = 'ln ln-' + type; el.innerHTML = html;
  transcript.appendChild(el); scrollDown();
  return el;
}
async function typing(isAgent, ms, chk) {
  const t = document.createElement('div'); t.className = 'typing' + (isAgent ? ' is-agent' : '');
  t.innerHTML = '<i></i><i></i><i></i>';
  transcript.appendChild(t); scrollDown();
  await sleep(ms); t.remove(); chk();
}

function reset(sc) {
  transcript.innerHTML = '';
  $('#coName').textContent = sc.co; $('#coNum').textContent = sc.num; $('#coLogo').textContent = sc.logo;
  $('#askText').textContent = '“' + sc.ask + '”';
  setStatus('idle', 'Ready'); agentCaption.textContent = 'Calleb is ready';
  callTime.textContent = '00:00'; youAgent.textContent = '0 min'; youYou.textContent = '0 min';
  notif.hidden = true; result.hidden = true;
  demo.offset = 0; demo.holdSec = 0; demo.youSec = 0; demo.running = false; demo.mode = 'wait';
}

function ask(q, opts, def) {
  return new Promise(resolve => {
    notifQ.textContent = q;
    notifActions.innerHTML = '';
    let done = false, anim = null;
    const finish = i => {
      if (done) return; done = true;
      anim && anim.cancel();
      notif.hidden = true; demo.cancelAsk = null;
      resolve(i);
    };
    opts.forEach((o, i) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = o;
      if (i === def) b.className = 'primary';
      b.addEventListener('click', () => finish(i));
      notifActions.appendChild(b);
    });
    notif.hidden = false;
    anim = notifBar.animate([{ transform: 'scaleX(1)' }, { transform: 'scaleX(0)' }], { duration: 10000, easing: 'linear', fill: 'forwards' });
    anim.onfinish = () => finish(def);
    demo.cancelAsk = () => finish(-1);
    Sound.chime();
  });
}

async function exec(st, sc, chk) {
  const [type, a, b, c, d] = st;
  switch (type) {
    case 'status':
      setStatus(a, b);
      if (a === 'dial' && !demo.running) { demo.running = true; demo.t0 = performance.now(); }
      break;
    case 'mode': demo.mode = a; break;
    case 'cap': agentCaption.textContent = a; break;
    case 'you': setYou(a); break;
    case 'sys': addChip('sys', a); await sleep(700); break;
    case 'you-line': addChip('you', a); await sleep(500); break;
    case 'ivr': {
      addLine('ivr', a, sc.co + ' · automated');
      await Sound.say(a, 'ivr'); chk(); await sleep(250); break;
    }
    case 'key': {
      Sound.dtmf(a);
      addChip('key', `<b>${a}</b> Pressed ${a}${b ? ' · ' + b : ''}`);
      await sleep(650); break;
    }
    case 'keys': {
      for (const k of a) { Sound.dtmf(k); await sleep(170); chk(); }
      addChip('key', `<b>#</b> Entered ${a.length} digits · ${b}`);
      await sleep(500); break;
    }
    case 'agent': case 'rep': {
      await typing(type === 'agent', type === 'agent' ? 450 : 700, chk);
      addLine(type, a, type === 'agent' ? 'Calleb' : sc.rep);
      await Sound.say(b || a, type); chk(); await sleep(280); break;
    }
    case 'hold': {
      const el = addChip('hold', '<span>On hold</span><span class="hold-bar"><i></i></span><span class="mono">00:00</span>');
      const bar = $('.hold-bar i', el), num = $('.mono', el);
      Sound.startHold(0.35);
      const total = a * 60 + 17, dur = REDUCED ? 600 : 2800, t0 = performance.now();
      await new Promise(res => {
        const tick = now => {
          if (demo.token !== chk.token) return res();
          const p = clamp((now - t0) / dur), e = p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2;
          demo.holdSec = total * e;
          num.textContent = fmt(demo.holdSec);
          bar.style.transform = `scaleX(${e.toFixed(3)})`;
          p < 1 ? requestAnimationFrame(tick) : res();
        };
        requestAnimationFrame(tick);
      });
      chk();
      Sound.stopHold(0.3);
      demo.offset += total; demo.holdSec = 0;
      el.firstElementChild.textContent = 'Held for you';
      await sleep(400); break;
    }
    case 'youjoin': demo.youSec += a; youYou.textContent = '0:' + pad(demo.youSec); break;
    case 'ask': {
      demo.mode = 'wait'; setStatus('you', 'Needs your OK'); agentCaption.textContent = 'Waiting for your OK';
      const i = await ask(a, b, c); chk();
      addChip('you', 'You: ' + b[i]);
      setStatus('talk', 'Talking to ' + sc.rep.split(' ·')[0]);
      agentCaption.textContent = 'Back on it';
      await sleep(400);
      await runSteps(d[i], sc, chk);
      break;
    }
    case 'result': {
      demoClock(); demo.running = false;
      setStatus('done', 'Done'); demo.mode = 'done';
      const sec = demo.offset + (performance.now() - demo.t0) / 1000;
      agentCaption.textContent = `Done · ${Math.round(sec / 60)} min you didn't spend`;
      addChip('sys', 'Call ended · recording and transcript saved');
      resTitle.textContent = a.title; resBig.textContent = a.big;
      resList.innerHTML = a.list.map(x => `<li>${x}</li>`).join('');
      const nk = ORDER[(ORDER.indexOf(demo.key) + 1) % ORDER.length];
      nextBtn.textContent = `Try: ${LABEL[nk]} →`; nextBtn.dataset.k = nk;
      result.hidden = false;
      Sound.chime();
      setYou('Notified. Done.');
      break;
    }
  }
}
async function runSteps(steps, sc, chk) { for (const st of steps) { chk(); await exec(st, sc, chk); chk(); } }

async function run(key) {
  const token = ++demo.token;
  demo.cancelAsk && demo.cancelAsk();
  Sound.hush(); Sound.stopHold(0.1);
  demo.key = key;
  const sc = SC[key];
  reset(sc);
  const chk = () => { if (token !== demo.token) throw CANCEL; };
  chk.token = token;
  try { await sleep(450); chk(); await runSteps(sc.steps, sc, chk); }
  catch (e) { if (e !== CANCEL) console.error(e); }
}

function moveSeg(btn, instant = false) {
  const L = btn.offsetLeft - 4, R = segActive.offsetWidth - (L + btn.offsetWidth);
  segActive.style.transition = instant ? 'none' : '';
  segActive.style.clipPath = `inset(0 ${R}px 0 ${L}px round 999px)`;
}
function select(key, fromKeyboard = false) {
  segBtns.forEach(b => b.setAttribute('aria-selected', String(b.dataset.k === key)));
  const btn = segBtns.find(b => b.dataset.k === key);
  const instant = REDUCED || fromKeyboard;
  moveSeg(btn, instant);
  const left = btn.offsetLeft - 4;
  const right = btn.offsetLeft + btn.offsetWidth + 4;
  if (seg.scrollWidth > seg.clientWidth) {
    const offset = left < seg.scrollLeft ? left : Math.max(seg.scrollLeft, right - seg.clientWidth);
    seg.scrollTo({ left: offset, behavior: instant ? 'instant' : 'smooth' });
  }
  run(key);
}
segBtns.forEach(b => b.addEventListener('click', e => { demo.started = true; select(b.dataset.k, e.detail === 0); }));
$('#replayBtn').addEventListener('click', e => { demo.started = true; select(demo.key, e.detail === 0); });
nextBtn.addEventListener('click', e => select(nextBtn.dataset.k, e.detail === 0));
moveSeg(segBtns[0], true);
document.fonts && document.fonts.ready.then(() => moveSeg(segBtns.find(b => b.getAttribute('aria-selected') === 'true'), true));
reset(SC.negotiate);

/* ============================================================
   CTA
   ============================================================ */
const form = $('#handoff'), input = $('#handoffInput'), handoffLabel = $('#handoffLabel');
const PH = ['Cancel my gym membership…', 'Get my internet bill under $60…', 'Dispute a charge on my card…', 'Move my dentist appointment…', 'Ask my airline about a refund…'];
let phI = 0;
setInterval(() => { if (document.activeElement !== input && !input.value) { phI = (phI + 1) % PH.length; input.placeholder = PH[phI]; } }, 2800);
function swapLabel(t) {
  handoffLabel.classList.add('is-swapping');
  setTimeout(() => { handoffLabel.textContent = t; handoffLabel.classList.remove('is-swapping'); }, 200);
}
form.addEventListener('submit', e => {
  e.preventDefault();
  if (form.classList.contains('is-done') || form.classList.contains('is-busy')) return;
  form.classList.add('is-busy');
  swapLabel('Handing off…'); cta.mode = 'work';
  setTimeout(() => {
    form.classList.remove('is-busy'); form.classList.add('is-done');
    swapLabel("You're on the list ✓"); cta.mode = 'done';
    say(input.value.trim() ? "Got it. That one's mine." : "Noted. I'll be in touch.", 2600, true);
    Sound.chime();
  }, 1100);
});

/* ============================================================
   MISC: reveals, nav, resize
   ============================================================ */
const io = new IntersectionObserver(entries => {
  entries.forEach(en => { if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); } });
}, { threshold: 0.2 });
$$('.rv-s').forEach(el => io.observe(el));

window.addEventListener('scroll', () => nav.classList.toggle('is-scrolled', scrollY > 20), { passive: true });
window.addEventListener('resize', () => {
  refreshCards();
  const sel = segBtns.find(b => b.getAttribute('aria-selected') === 'true');
  if (sel) moveSeg(sel, true);
});
})();
