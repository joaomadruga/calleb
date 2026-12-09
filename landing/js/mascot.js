/* Calleb — mascot rig
   Adapted from headset.html: one instance, driven by an external loop.
   API: createMascot(host, {mode, color}) -> {setMode, setEye, setRect, tick, svg}
   Modes: idle, wait, talk, work, think, blocked, done
   Eyes:  'o' normal, 'w' wide, 'd' dot, '^' happy, '-' relaxed, 'c' squint */
(function (global) {
'use strict';
var NS = 'http://www.w3.org/2000/svg';
var GROUND = 50, PY = 13, HCY = 13;
var R = 34.8, W = 8.4, SPINE = 12, EY = 13, A0 = Math.asin(10.8 / 34.8);
var ROLL0 = 0, YAW0 = 0;
var HALO = 3.6, HEAD_HALO = 3.5, CAP_HALO = 3.0;
var BAND_R = 43.2, BAND_W = 7.2;
var CUP_X = 45.6, CUP_T = 14.4, CUP_D = 28.8, CUP_R = 7.2;
var MIC_W = 4.2, CAP_W = 9.6;
var MIC_P0 = [-45.6, 7.2, 0], MIC_P1 = [-38.4, 21.6, 14], MIC_P2 = [-16.8, 21.6, 25.5], MIC_P3 = [-3.6, 21.6, 31.05];
var MIC_REST = -11, MIC_MIN = -6, MIC_MAX = 0, MIC_BREATH = 1.5;   // rest: capsule crossing the chin edge; gestures only lower it from there
var COLOR = '#E7114D';
var TAU = Math.PI * 2, RAD = Math.PI / 180;

var T_BLINK = 0.26, T_CLOSE = 0.117, T_EXPR = 0.28, T_BRIDGE = 0.35;
var BRIDGE = [0.4, 0, 0.2, 1], EXPR = [0.4, 0.06, 0.18, 1], INOUT = [0.42, 0, 0.58, 1], SNAP = [0.8, 0, 0.25, 1];
var SPIN = [0.25, 0.1, 0, 1];
var W_MORPH = 14;
var YAW_MAX = 26, PITCH_MAX = 10;
var GAZE_X = 2.9, GAZE_Y = 2.3;
function QOUT(u) { return 1 - (1 - u) * (1 - u); }
function QIN(u) { return u * u; }

function clamp(x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
function clampA(x, a) { return x < -a ? -a : x > a ? a : x; }
function lerp(a, b, k) { return a + (b - a) * k; }
function bez(t, c) {
  if (t <= 0) return 0; if (t >= 1) return 1;
  function Y(u, a, b) { var k = 1 - u; return 3 * k * k * u * a + 3 * k * u * u * b + u * u * u; }
  var u = t;
  for (var i = 0; i < 8; i++) {
    var k = 1 - u, e = Y(u, c[0], c[2]) - t, d = 3 * k * k * c[0] + 6 * k * u * (c[2] - c[0]) + 3 * u * u * (1 - c[2]);
    if (Math.abs(e) < 1e-6 || Math.abs(d) < 1e-6) break;
    u = Math.min(1, Math.max(0, u - e / d));
  }
  return Y(u, c[1], c[3]);
}
function springStep(s, omega, dt) {
  var d = Math.min(dt, 0.1), n = Math.max(1, Math.ceil(d * 120)), h = d / n;
  for (var i = 0; i < n; i++) { s.v += (-2 * omega * s.v - omega * omega * (s.x - s.t)) * h; s.x += s.v * h; }
}
function gazeStep(g, target, dt) { return g + (target - g) * (1 - Math.pow(0.86, 60 * dt)); }
function tk(tr, t) {
  var n = tr.length;
  if (t <= tr[0][0]) return tr[0][1];
  if (t >= tr[n - 1][0]) return tr[n - 1][1];
  for (var i = 1; i < n; i++) if (t < tr[i][0]) {
    var a = tr[i - 1], b = tr[i], u = (t - a[0]) / (b[0] - a[0]), e = b[2] || INOUT;
    return a[1] + (b[1] - a[1]) * (typeof e === 'function' ? e(u) : bez(u, e));
  }
  return tr[n - 1][1];
}
function rng32(seed) { var a = seed >>> 0; return function () { a = (a + 0x6D2B79F5) | 0; var t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function f2(x) { return (Math.round(x * 100) / 100); }
function f1(x) { return (Math.round(x * 10) / 10); }
function rrect(x0, y0, x1, y1, r) {
  r = Math.max(0, Math.min(r, (x1 - x0) / 2, (y1 - y0) / 2));
  return 'M' + f2(x0 + r) + ' ' + f2(y0) + 'H' + f2(x1 - r) + 'A' + f2(r) + ' ' + f2(r) + ' 0 0 1 ' + f2(x1) + ' ' + f2(y0 + r) + 'V' + f2(y1 - r) +
    'A' + f2(r) + ' ' + f2(r) + ' 0 0 1 ' + f2(x1 - r) + ' ' + f2(y1) + 'H' + f2(x0 + r) + 'A' + f2(r) + ' ' + f2(r) + ' 0 0 1 ' + f2(x0) + ' ' + f2(y1 - r) +
    'V' + f2(y0 + r) + 'A' + f2(r) + ' ' + f2(r) + ' 0 0 1 ' + f2(x0 + r) + ' ' + f2(y0) + 'Z';
}

/* ---------- eyes ---------- */
var K43 = 4 / 3;
var HS = SPINE / 2;
var EXP = {
  'oL': [0, -HS, 0, -HS / 3, 0, HS / 3, 0, HS, 1, 0],
  'oF': [0, HS, 0, HS - K43 * SPINE, 0, HS - K43 * SPINE, 0, HS, 1, 0],
  'd': [0, 0, 0, 0, 0, 0, 0, 0, 1, 0],
  '^': [-5.5, 2.4, -5.5, 2.4 - K43 * 4.8, 5.5, 2.4 - K43 * 4.8, 5.5, 2.4, 1, 1],
  '-': [-4.6, -0.6, -4.6 / 3, -0.6 + K43 * 1.2, 4.6 / 3, -0.6 + K43 * 1.2, 4.6, -0.6, 1, 0],
  'c': [1.5, -5.5, 1.5 - K43 * 3, -1.8, 1.5 - K43 * 3, 1.8, 1.5, 5.5, 1, 0]
};
var WIDE = 1.3;
var KIND = { '^': 'F', '-': 'F', 'c': 'L' };
var BLINKABLE = { 'o': 1, 'w': 1, 'd': 1 };
function isOW(n) { return n === 'o' || n === 'w'; }
function shapeOf(name, vr) {
  if (!isOW(name)) return EXP[name].slice();
  var q = EXP[vr === 'F' ? 'oF' : 'oL'].slice(); if (name === 'w') q[8] = WIDE; return q;
}
var EYE_SEG = 18;
function spinePath(g, c) {
  var x0 = g * c[0], y0 = c[1], x1 = g * c[2], y1 = c[3], x2 = g * c[4], y2 = c[5], x3 = g * c[6], y3 = c[7];
  if (Math.abs(x0 - x3) + Math.abs(y0 - y3) + Math.abs(x1 - x0) + Math.abs(y1 - y0) + Math.abs(x2 - x0) + Math.abs(y2 - y0) < 0.02) return 'M' + f2(x0) + ' ' + f2(y0) + 'h0.01';
  var d = 'M' + f2(x0) + ' ' + f2(y0);
  for (var i = 1; i <= EYE_SEG; i++) {
    var t = i / EYE_SEG, k = 1 - t, a = k * k * k, b = 3 * k * k * t, e = 3 * k * t * t, f = t * t * t;
    d += 'L' + f2(a * x0 + b * x1 + e * x2 + f * x3) + ' ' + f2(a * y0 + b * y1 + e * y2 + f * y3);
  }
  return d;
}
function eyeOnPot(a, yaw, pitch) {
  return {
    x: R * (Math.sin(a) * Math.cos(yaw) + Math.cos(a) * Math.cos(pitch) * Math.sin(yaw)),
    y: EY + R * Math.cos(a) * Math.sin(pitch),
    sx: Math.cos(a + yaw) / Math.cos(a),
    sy: Math.cos(pitch),
    rot: Math.atan(Math.tan(pitch) * Math.sin(yaw)) / RAD,
    visible: Math.cos(a + yaw) >= 0.05
  };
}

/* ---------- clips ---------- */
var CH = ['x', 'y', 'yaw', 'pitch', 'roll', 'spin', 'ysp', 'zoom', 'sx', 'sy', 'gw'];
var DEF = { x: 0, y: 0, yaw: 0, pitch: 0, roll: 0, spin: 0, ysp: 0, zoom: 1, sx: 1, sy: 1, gw: 1 };
var ANG = { yaw: 1, pitch: 1, roll: 1, spin: 1, ysp: 1 };
var TH = { x: 0.63, y: 0.63, yaw: 4, pitch: 4, roll: 4, spin: 4, ysp: 4, zoom: 0.02, sx: 0.02, sy: 0.02, gw: 0.05 };
function poseAt(clip, t, out) { for (var i = 0; i < CH.length; i++) { var c = CH[i], tr = clip.tr[c]; out[c] = tr ? tk(tr, t) : DEF[c]; } return out; }
function GW(a, b, dur) { return [[0, 1], [a, 1], [a + T_BRIDGE, 0.55, BRIDGE], [b - T_BRIDGE, 0.55], [b, 1, BRIDGE], [dur, 1]]; }
function sqTracks(tr, list) { tr.sx = list.map(function (q) { return [q[0], q[1]]; }); tr.sy = list.map(function (q) { return [q[0], q[2]]; }); }

var F_YAW = [[0, 0], [0.90, 0], [1.62, -8.7], [2.49, 5.7], [3.46, 0], [4, 0]];
var F_ROLL = [[0, 0], [0.90, 0], [1.62, -2.5], [2.49, 1.7], [3.46, 0], [4, 0]];
var F_ZOOM = [[0, 1], [1.61, 1.067], [3.84, 1], [4, 1]];
var F_BOB = [[0, 0], [2, 1], [4, 0]];
var BOB = 2.5, MIC_LAG = 0.4;

var CL = {};
CL.look = function () {
  return { name: 'look', dur: 2.7, bl: [0.36, 2.5], tr: {
    yaw: [[0, 0], [0.46, -20, SNAP], [1.0, -20], [1.56, 20, SNAP], [2.1, 20], [2.62, 0, SNAP], [2.7, 0]],
    x: [[0, 0], [0.46, -4.2, SNAP], [1.0, -4.2], [1.56, 4.2, SNAP], [2.1, 4.2], [2.62, 0, SNAP], [2.7, 0]],
    pitch: [[0, 0], [0.46, -3, SNAP], [1.0, -3], [1.56, 2, SNAP], [2.1, 2], [2.62, 0, SNAP], [2.7, 0]],
    gw: GW(0, 2.7, 2.7) },
    ev: function (t, o) { var talk = (t >= 0.42 && t < 1.02) || (t >= 1.52 && t < 2.12); o.lr = talk ? -3 - 3 * Math.sin(TAU * (t - 0.42) / 0.42) : 0; } };
};
CL.spin = function () {
  return { name: 'spin', dur: 2.0, tr: {
    ysp: [[0, 0], [0.15, 0], [1.65, 360, SPIN], [2.0, 360]],
    gw: GW(0, 2.0, 2.0) },
    ev: function (t, o) { o.eye = t >= 1.5 ? '^' : 'o'; } };
};
CL.done = function () {
  var O = 0.92, G = 760, hops = [[0.41, 10.4], [0.99, 10.4], [1.43, 8.4], [1.69, 4.2], [1.87, 2.0]], y = [[0, 0]], land = [];
  hops.forEach(function (h) { var d = Math.sqrt(2 * h[1] / G); y.push([O + h[0] - d, 0], [O + h[0], -h[1], QOUT], [O + h[0] + d, 0, QIN]); land.push(O + h[0] + d); });
  y.push([3.19, 0]);
  var tr = { y: y,
    pitch: [[0, 0], [0.3, -10], [3.19, -10]],
    roll: [[0, 0], [O + 0.2, 0], [O + 0.41, 6], [O + 0.99, -8], [O + 1.43, 4], [O + 1.69, -2], [O + 1.95, 0], [3.19, 0]],
    gw: [[0, 1], [T_BRIDGE, 0.55, BRIDGE], [3.19, 0.55]] };
  sqTracks(tr, [[0, 1, 1], [0.24, 1.11, 0.89], [0.46, 0.94, 1.075], [0.68, 1.04, 0.97], [0.92, 1, 1],
    [O + 0.223, 1.04, 0.965], [O + 0.31, 0.99, 1.035], [O + 0.41, 1, 1.03], [O + 0.49, 1, 1.035], [O + 0.60, 1.04, 0.965], [O + 0.70, 1.02, 0.985],
    [O + 0.802, 1.04, 0.965], [O + 0.89, 0.99, 1.035], [O + 0.99, 1, 1.03], [O + 1.07, 1, 1.035], [O + 1.18, 1.04, 0.965], [O + 1.26, 1.03, 0.975],
    [O + 1.345, 0.99, 1.035], [O + 1.43, 1, 1.025], [O + 1.50, 1, 1.025], [O + 1.602, 1.025, 0.98], [O + 1.65, 1, 1.01], [O + 1.70, 1, 1.01],
    [O + 1.79, 1.015, 0.985], [O + 1.87, 1, 1.01], [O + 1.995, 1.025, 0.97], [O + 2.27, 1, 1]]);
  return { name: 'done', dur: 3.19, tr: tr, land: land, ev: function (t, o) { o.eye = '^';
    for (var i = 0; i < land.length; i++) if (t >= land[i] && t < land[i] + 0.13) o.lr = i < 2 ? -5 : -3; } };
};
CL.idle = function () { return { name: 'idle', dur: 1.7, tr: {} }; };
CL.blocked = function () {
  var yw = [[0, 0], [0.39, 26], [0.75, -14], [0.89, 14], [1.05, -9], [1.30, 14], [1.76, 0], [2.12, 0]];
  return { name: 'blocked', dur: 2.12, tr: {
    yaw: yw,
    x: yw.map(function (k) { return [k[0], -0.12 * k[1]]; }),
    zoom: [[0, 1], [1.15, 0.83], [2.12, 1]],
    gw: GW(0, 2.12, 2.12) },
    ev: function (t, o) { var on = t >= 0.47 && t < 1.61; o.eye = on ? 'c' : 'o'; o.lr = on ? -5 : 0; } };
};
CL.think = function () {
  return { name: 'think', dur: 4.6, bl: [0.72, 2.52], tr: {
    yaw: [[0, 0], [0.3, 0], [0.75, -20, SNAP], [1.35, -20], [1.9, 20, SNAP], [2.55, 20], [3.0, -12, SNAP], [3.4, -12], [3.75, 0, SNAP], [4.6, 0]],
    roll: [[0, 0], [0.3, 0], [0.75, 4, SNAP], [1.35, 4], [1.9, -4, SNAP], [2.55, -4], [3.0, 2.5, SNAP], [3.4, 2.5], [3.75, 0, SNAP], [4.6, 0]],
    x: [[0, 0], [0.3, 0], [0.75, -2.5, SNAP], [1.35, -2.5], [1.9, 2.5, SNAP], [2.55, 2.5], [3.0, -1.5, SNAP], [3.4, -1.5], [3.75, 0, SNAP], [4.6, 0]],
    pitch: [[0, 0], [0.45, -8], [3.4, -8], [3.75, 0], [4.6, 0]],
    gw: GW(0, 4.15, 4.6) },
    ev: function (t, o) { if (t < 3.5) o.lr = -4.5; o.k = t < 3.5 ? 1 : 0; o.eye = 'o'; } };
};
CL.wait = function () {
  return { name: 'wait', dur: 4.4, bl: [2.2], tr: {
    yaw: [[0, 0], [1.0, -14], [2.0, -14], [3.0, 12], [3.8, 12], [4.4, 0]],
    pitch: [[0, 0], [1.0, -4], [3.0, 3], [4.4, 0]],
    roll: [[0, 0], [1.0, -2], [3.0, 2], [4.4, 0]] },
    ev: function (t, o) { o.lr = -1.5 - 1.5 * Math.sin(TAU * t / 2.2); } };
};

var ORDERS = {
  idle: ['idle'],
  wait: ['wait'],
  talk: ['look'],
  work: ['look', 'look', 'spin'],
  think: ['think'],
  blocked: ['blocked', 'idle'],
  done: ['done', 'idle', 'idle', 'idle']
};

/* ---------- pointer (shared) ---------- */
var ptr = { on: false, x: 0, y: 0 };
window.addEventListener('pointermove', function (e) { ptr.on = true; ptr.x = e.clientX; ptr.y = e.clientY; }, { passive: true });
window.addEventListener('pointerdown', function (e) { ptr.on = true; ptr.x = e.clientX; ptr.y = e.clientY; }, { passive: true });
function ptrOff() { ptr.on = false; }
document.documentElement.addEventListener('pointerleave', ptrOff);
document.addEventListener('mouseleave', ptrOff);
window.addEventListener('blur', ptrOff);
window.addEventListener('pointerup', function (e) { if (e.pointerType === 'touch') ptrOff(); });
window.addEventListener('pointercancel', ptrOff);

/* ---------- state machine ---------- */
function targets(s) {
  var o = s.tg; o.eye = 'o'; o.lr = 0; o.k = 0;
  if (s.clip.ev) s.clip.ev(s.ct, o);
  if (s.eyeOverride) o.eye = s.eyeOverride;
}
function play(s, clip, carry) {
  var to = poseAt(clip, 0, {}), need = false;
  for (var i = 0; i < CH.length; i++) {
    var c = CH[i], d = to[c] - s.pose[c];
    if (ANG[c]) d -= 360 * Math.round(d / 360);
    if (Math.abs(d) > TH[c]) need = true;
    to[c] = s.pose[c] + d;
  }
  s.clip = clip; s.ct = need ? 0 : (carry || 0); s.cp = -1;
  s.br = need ? { t: carry || 0, from: poseAt({ tr: {} }, 0, {}), to: to } : null;
  if (need) for (i = 0; i < CH.length; i++) s.br.from[CH[i]] = s.pose[CH[i]];
}
function advance(s, dt) {
  var guard = 0;
  if (s.br) {
    s.br.t += dt;
    if (s.br.t < T_BRIDGE) { var k = bez(s.br.t / T_BRIDGE, BRIDGE), b = s.br; for (var i = 0; i < CH.length; i++) { var c = CH[i]; s.pose[c] = b.from[c] + (b.to[c] - b.from[c]) * k; } return; }
    s.ct = s.br.t - T_BRIDGE; s.br = null;
  } else s.ct += dt;
  while (s.ct >= s.clip.dur && guard++ < 4) {
    var carry = s.ct - s.clip.dur; s.n++;
    play(s, s.seq(s.n), carry);
    if (s.br) { advance(s, 0); return; }
  }
  poseAt(s.clip, s.ct, s.pose);
}
function startMorph(e) {
  var to = e.want, leave = e.name, from = e.cur.slice(), vr = e.vr;
  if (isOW(to)) { if (!isOW(leave)) vr = KIND[leave] || 'L'; }
  else if (KIND[to] && isOW(leave) && e.t >= T_EXPR && vr !== KIND[to]) { vr = KIND[to]; from = shapeOf(leave, vr); }
  e.vr = vr; e.from = from; e.to = shapeOf(to, vr); e.name = to; e.t = 0; e.pend = false;
}
function blinkOk(s) { var e = s.eye; return e.bt < 0 && e.t >= T_EXPR && !e.pend && BLINKABLE[e.name]; }
function startBlink(s) {
  var e = s.eye; e.bt = 0; e.lid = 0; e.last = s.now;
  if (!e.dbl && s.rng() < 0.10) { e.dbl = true; e.next = s.now + 0.30; }
  else { e.dbl = false; e.next = s.now + 1.5 + 1.7 * Math.pow(s.rng(), 2); }
}
function eyeStep(s, dt) {
  var e = s.eye, want = s.tg.eye;
  if (want !== e.want) { e.want = want; if (e.bt >= 0) e.pend = true; else startMorph(e); }
  if (e.align >= 0 && s.now >= e.align) { e.align = -1; if (blinkOk(s) && s.now - e.last >= 1.5) startBlink(s); }
  else if (s.now >= e.next) { if (blinkOk(s)) startBlink(s); else if (e.dbl) { e.dbl = false; e.next = e.last + 1.5 + 1.7 * Math.pow(s.rng(), 2); } else e.next = s.now + 0.2; }
  if (e.bt >= 0) {
    e.bt += dt;
    if (e.bt >= T_BLINK) { e.bt = -1; e.lid = 0; if (e.pend) startMorph(e); }
    else e.lid = e.bt < T_CLOSE ? bez(e.bt / T_CLOSE, INOUT) : 1 - bez((e.bt - T_CLOSE) / (T_BLINK - T_CLOSE), INOUT);
  } else if (e.t < T_EXPR) {
    e.t = Math.min(T_EXPR, e.t + dt);
    var k = bez(e.t / T_EXPR, EXPR);
    for (var i = 0; i < 10; i++) e.cur[i] = e.from[i] + (e.to[i] - e.from[i]) * k;
  }
}
function autoLook(s, idleW) {
  var a = s.auto;
  if (s.now < a.next) return;
  if (!a.away) { a.side = s.rng() < 0.75 ? -a.side : a.side; a.x = a.side * (0.55 + 0.22 * s.rng()); a.y = -0.2 + 0.7 * s.rng(); a.next = s.now + 0.45 + 0.45 * s.rng(); a.away = true; }
  else { a.x = -0.12 + 0.24 * s.rng(); a.y = -0.1 + 0.3 * s.rng(); a.next = s.now + 1.3 + 1.3 * s.rng(); a.away = false; }
  if (idleW > 0.5) s.eye.align = s.now + 0.2;
}
function step(s, dt) {
  s.now += dt;
  var cp = s.cp;
  advance(s, dt);
  targets(s);
  var o = s.tg, cl = s.clip, i;
  if (!s.br) {
    if (cl.bl) for (i = 0; i < cl.bl.length; i++) if (cl.bl[i] > cp && cl.bl[i] <= s.ct) s.eye.align = s.now;
    s.cp = s.ct;
  }
  s.sp.lr.t = o.lr; s.sp.k.t = o.k;
  springStep(s.sp.lr, W_MORPH, dt); springStep(s.sp.k, W_MORPH, dt);
  s.fT += dt; s.bT += dt;
  var idleW = clamp((s.pose.gw - 0.55) / 0.45), tx, ty;
  autoLook(s, idleW);
  if (ptr.on && s.track) { tx = clampA((ptr.x - s.rc.cx) / (2 * s.rc.w), 1); ty = clampA(-(ptr.y - s.rc.cy) / (2 * s.rc.w), 1); }
  else { tx = s.auto.x * idleW; ty = s.auto.y * idleW; }
  s.gx = gazeStep(s.gx, tx, dt); s.gy = gazeStep(s.gy, ty, dt);
  eyeStep(s, dt);
}

/* ---------- drawing ---------- */
function split(pp, nFront, force) {
  var d = { F: '', B: '' }, cur = null;
  for (var j = 1; j < pp.length; j++) {
    var cls = force || ((j <= nFront || (pp[j - 1][2] + pp[j][2]) / 2 > 0.01) ? 'F' : 'B');
    if (cls !== cur) { d[cls] += 'M' + f2(pp[j - 1][0]) + ' ' + f2(pp[j - 1][1]); cur = cls; }
    d[cls] += 'L' + f2(pp[j][0]) + ' ' + f2(pp[j][1]);
  }
  return d;
}
function draw(s) {
  var p = s.pose, sp = s.sp, i, j;
  var gw = p.gw, idleW = clamp((gw - 0.55) / 0.45), gmag = Math.min(1, Math.abs(s.gx));
  var ft = s.fT % 4, bt = s.bT % 4, b01 = tk(F_BOB, bt), l01 = tk(F_BOB, (s.bT + 4 - MIC_LAG) % 4), k = clamp(sp.k.x);
  var yaw = clampA(p.yaw + gw * YAW_MAX * s.gx + tk(F_YAW, ft) * idleW * (1 - gmag), YAW_MAX);
  var pitch = clampA(p.pitch - gw * PITCH_MAX * s.gy, PITCH_MAX);
  var roll = p.roll + tk(F_ROLL, ft) * idleW * (1 - gmag);
  var X = p.x + gw * GAZE_X * s.gx, Y = p.y + BOB * (1 - 2 * b01) - gw * GAZE_Y * s.gy - 2 * k;
  var S = p.zoom * tk(F_ZOOM, bt) * (1 - 0.14 * k);
  var psi = (clampA(yaw + YAW0, YAW_MAX) + p.ysp) * RAD, th = pitch * RAD;
  var sx = p.sx, sy = p.sy;
  var cps = Math.cos(psi), sps = Math.sin(psi), cth = Math.cos(th), sth = Math.sin(th);
  function P(x, y, z) {
    var x1 = x * cps + z * sps, z1 = -x * sps + z * cps, y2 = y * cth + z1 * sth, z2 = -y * sth + z1 * cth;
    return [x1 * sx, GROUND + (HCY + y2 - GROUND) * sy, z2];
  }
  function ell(r) { var d = ''; for (var j = 0; j < 72; j++) { var a = TAU * j / 72; d += (j ? 'L' : 'M') + f2(r * Math.cos(a) * sx) + ' ' + f2(GROUND + (HCY + r * Math.sin(a) - GROUND) * sy); } return d + 'Z'; }
  if (sx !== s.headScaleX || sy !== s.headScaleY) {
    var headD = ell(R);
    s.head.setAttribute('d', headD);
    s.clipEl.setAttribute('d', headD);
    s.headHalo.setAttribute('d', ell(R + HEAD_HALO));
    s.headScaleX = sx;
    s.headScaleY = sy;
  }
  // earcups first; each half of the band goes on its own cup's layer so they never come apart
  var cup = { F: '', B: '' }, aS = Math.abs(sps), aC = Math.abs(cps), cw = CUP_T * aC + CUP_D * aS, cr = Math.min(cw / 2, lerp(CUP_R, CUP_D / 2, aS));
  var side = {};
  [-1, 1].forEach(function (g) {
    var c = P(g * CUP_X, 0, 0), hw = cw / 2 * sx, hh = CUP_D / 2 * sy, L = c[2] > 0.01 ? 'F' : 'B'; side[g] = L;
    cup[L] += rrect(c[0] - hw, c[1] - hh, c[0] + hw, c[1] + hh, cr);
  });
  var band = { F: '', B: '' };
  [0, 1].forEach(function (h) {
    var pp = []; for (var j = 0; j <= 16; j++) { var t = Math.PI * (h * 0.5 + 0.5 * j / 16); pp.push(P(BAND_R * Math.cos(t), -BAND_R * Math.sin(t), 0)); }
    var d = ''; for (j = 0; j < pp.length; j++) d += (j ? 'L' : 'M') + f2(pp[j][0]) + ' ' + f2(pp[j][1]);
    band[side[h ? -1 : 1]] += d;
  });
  var clr = 5 * Math.max(0, pitch) / PITCH_MAX * Math.max(0, -yaw) / YAW_MAX + 25 * Math.max(0, 1 - sy);   // keep clear of the eyes
  var lrRel = Math.max(MIC_MIN, Math.min(MIC_MAX, sp.lr.x - MIC_BREATH * l01 - clr)), lrDeg = MIC_REST + lrRel, ma = -lrDeg * RAD, ca = Math.cos(ma), sa = Math.sin(ma);
  function RM(x, y, z) { var dx = x - MIC_P0[0], dy = y - MIC_P0[1]; return P(MIC_P0[0] + dx * ca - dy * sa, MIC_P0[1] + dx * sa + dy * ca, z); }
  var boom = [], cap = [];
  for (j = 0; j <= 14; j++) {
    var t = j / 14, u = 1 - t, qa = u * u, qb = 2 * u * t, qc = t * t;
    boom.push(RM(qa * MIC_P0[0] + qb * MIC_P1[0] + qc * MIC_P2[0], qa * MIC_P0[1] + qb * MIC_P1[1] + qc * MIC_P2[1], qa * MIC_P0[2] + qb * MIC_P1[2] + qc * MIC_P2[2]));
  }
  for (j = 0; j <= 4; j++) { t = j / 4; cap.push(RM(lerp(MIC_P2[0], MIC_P3[0], t), lerp(MIC_P2[1], MIC_P3[1], t), lerp(MIC_P2[2], MIC_P3[2], t))); }
  var mic = split(boom, side[-1] === 'F' ? 7 : 0), capF = (boom[13][2] + boom[14][2]) / 2 > 0.01, cp2 = capF ? split(cap, 0, 'F') : { F: '', B: '' };   // capsule behind the head: hidden
  [['F', s.front], ['B', s.back]].forEach(function (q) {
    var k2 = q[0], ly = q[1];
    ly.cup.setAttribute('d', cup[k2]); ly.band.setAttribute('d', band[k2]); ly.mic.setAttribute('d', mic[k2]); ly.cap.setAttribute('d', cp2[k2]);
  });
  var h = s.halos; h.cup.setAttribute('d', cup.F); h.band.setAttribute('d', band.F); h.mic.setAttribute('d', mic.F); h.cap.setAttribute('d', cp2.F);
  s.cupHaloB.setAttribute('d', cup.F);
  s.ch.setAttribute('transform', 'translate(' + f2(X) + ',' + f2(Y + PY) + ') rotate(' + f2(p.spin - roll + ROLL0) + ') scale(' + S.toFixed(4) + ') translate(0,' + (-PY) + ')');
  s.extra.setAttribute('transform', 'translate(' + f2(X) + ',' + f2(Y) + ')');
  var E = s.eye, c = E.cur, BL = [0, 0, 0, 0, 0, 0, 0, 0];
  for (i = 0; i < 2; i++) {
    var eye = s.eyes[i], g = eye.sgn, pr = eyeOnPot(g * (A0 + c[9] / R), psi, th), vis = pr.visible, sw = W, cc = c;
    if (E.lid > 0) {
      var h0 = (E.name === 'd' ? 0 : SPINE) + W, hh2 = lerp(h0, 0.42 * W, E.lid), hl;
      if (hh2 >= W) { hl = (hh2 - W) / 2; BL[0] = BL[2] = BL[4] = BL[6] = 0; BL[1] = -hl; BL[3] = -hl / 3; BL[5] = hl / 3; BL[7] = hl; }
      else { hl = (W - hh2) / 2; BL[1] = BL[3] = BL[5] = BL[7] = 0; BL[0] = -hl; BL[2] = -hl / 3; BL[4] = hl / 3; BL[6] = hl; sw = hh2; }
      cc = BL;
    }
    var fx = pr.sx * c[8], fy = pr.sy * c[8];
    eye.p.setAttribute('visibility', vis ? 'visible' : 'hidden');
    if (vis) {
      eye.p.setAttribute('d', spinePath(g, cc));
      eye.p.setAttribute('stroke-width', f2(sw));
      eye.p.setAttribute('transform', 'translate(' + f2(pr.x * sx) + ',' + f2(GROUND + (pr.y - GROUND) * sy) + ') rotate(' + f2(pr.rot) + ') scale(' + fx.toFixed(4) + ',' + fy.toFixed(4) + ')');
    }
  }
  var oa = TAU * s.ct / 1.4;
  for (i = 0; i < 8; i++) {
    var c8 = s.orb[i];
    if (k > 0.004) {
      var ang = -Math.PI / 2 + TAU * i / 8, big = Math.pow(Math.max(0, Math.cos(ang - oa)), 5), orr = 61 * (0.82 + 0.18 * k);
      c8.setAttribute('cx', f1(orr * Math.cos(ang))); c8.setAttribute('cy', f1(PY - 2 + orr * Math.sin(ang))); c8.setAttribute('r', f2((2.7 + 4.6 * big) * k));
    } else c8.setAttribute('r', 0);
  }
}

/* ---------- DOM ---------- */
function el(n, a, parent) { var e = document.createElementNS(NS, n); for (var k in a) e.setAttribute(k, a[k]); if (parent) parent.appendChild(e); return e; }
function strokeEl(g, color, w, extra) {
  var a = { fill: 'none', stroke: color, 'stroke-width': w, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
  for (var k in extra) a[k] = extra[k];
  return el('path', a, g);
}

function createMascot(host, opts) {
  opts = opts || {};
  var uid = 'nm' + Math.floor(Math.random() * 1e9).toString(36);
  var ink = opts.color || COLOR;
  var s = {};
  var svg = el('svg', { viewBox: '-60 -60 120 120', 'aria-hidden': 'true', focusable: 'false' }, host);
  svg.style.overflow = 'visible';
  s.svg = svg;
  var defs = el('defs', {}, svg);
  var bodyPaint = el('linearGradient', { id: 'body' + uid, x1: '12%', y1: '0%', x2: '89%', y2: '100%' }, defs);
  el('stop', { offset: '0%', 'stop-color': opts.color || '#ff7894' }, bodyPaint);
  el('stop', { offset: '100%', 'stop-color': ink }, bodyPaint);
  s.clipEl = el('path', {}, el('clipPath', { id: 'cp' + uid }, defs));
  var MA = { maskUnits: 'userSpaceOnUse', x: -300, y: -300, width: 600, height: 600 };
  var mh = el('mask', Object.assign({ id: 'mh' + uid }, MA), defs), mb = el('mask', Object.assign({ id: 'mb' + uid }, MA), defs);
  el('rect', { x: -300, y: -300, width: 600, height: 600, fill: '#fff' }, mh);
  el('rect', { x: -300, y: -300, width: 600, height: 600, fill: '#fff' }, mb);
  s.headHalo = el('path', { fill: '#000' }, mb);
  function cupHalo(m) { return el('path', { fill: '#000', stroke: '#000', 'stroke-width': 2 * HALO, 'stroke-linejoin': 'round' }, m); }
  s.halos = { cup: cupHalo(mh), band: strokeEl(mh, '#000', BAND_W + 2 * HALO), mic: strokeEl(mh, '#000', MIC_W + 2 * HALO), cap: strokeEl(mh, '#000', CAP_W + 2 * CAP_HALO) };
  s.cupHaloB = cupHalo(mb);
  var fill = 'var(--mascot-ink, ' + ink + ')';
  s.root = el('g', { fill: fill, stroke: 'none' }, svg);
  s.extra = el('g', {}, s.root);
  s.orb = []; for (var i = 0; i < 8; i++) s.orb.push(el('circle', { r: 0 }, s.extra));
  s.ch = el('g', {}, s.root);
  function layer(g) { return { cup: el('path', {}, g), band: strokeEl(g, fill, BAND_W), mic: strokeEl(g, fill, MIC_W), cap: strokeEl(g, fill, CAP_W) }; }
  s.back = layer(el('g', { mask: 'url(#mb' + uid + ')' }, s.ch));
  var hg = el('g', { mask: 'url(#mh' + uid + ')' }, s.ch);
  s.head = el('path', {}, hg);
  var eg = el('g', { 'clip-path': 'url(#cp' + uid + ')' }, hg);
  s.eyes = [-1, 1].map(function (sgn) { return { sgn: sgn, p: el('path', { fill: 'none', stroke: 'var(--mascot-eye, #fff)', 'stroke-width': W, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, eg) }; });
  s.front = layer(el('g', {}, s.ch));

  s.mode = ORDERS[opts.mode] ? opts.mode : 'idle';
  s.order = ORDERS[s.mode];
  s.eyeOverride = null;
  s.track = true;
  s.rng = rng32(opts.seed || 977); s.n = 0; s.now = 0;
  s.seq = function (n) { return CL[s.order[n % s.order.length]](Math.floor(n / s.order.length)); };
  s.clip = s.seq(0); s.ct = 0; s.cp = 0; s.br = null;
  s.pose = poseAt(s.clip, s.ct, {});
  s.tg = {}; targets(s);
  var o = s.tg;
  s.sp = {}; ['lr', 'k'].forEach(function (k) { s.sp[k] = { x: o[k] || 0, v: 0, t: o[k] || 0 }; });
  s.fT = s.bT = s.rng() * 4;
  s.gx = 0; s.gy = 0;
  s.rc = { cx: 0, cy: 0, w: 132 };
  s.auto = { x: 0, y: 0, next: 0.4 + 1.2 * s.rng(), away: false, side: s.rng() < 0.5 ? -1 : 1 };
  s.eye = { want: o.eye, name: o.eye, vr: 'L', cur: shapeOf(o.eye, 'L'), from: shapeOf(o.eye, 'L'), to: shapeOf(o.eye, 'L'), t: T_EXPR, bt: -1, lid: 0, pend: false,
    next: 0.6 + 1.6 * s.rng(), last: -9, align: -1, dbl: false };

  step(s, 0); draw(s);

  return {
    svg: svg,
    setRect: function (cx, cy, w) { s.rc.cx = cx; s.rc.cy = cy; s.rc.w = w || 132; },
    setMode: function (m) {
      if (!ORDERS[m] || m === s.mode) return;
      s.mode = m; s.order = ORDERS[m]; s.n = 0; play(s, s.seq(0), 0);
    },
    setEye: function (e) { s.eyeOverride = e || null; },
    setTracking: function (on) { s.track = !!on; },
    getMode: function () { return s.mode; },
    drawStill: function () {
      if (s.still && s.still.mode === s.mode && s.still.eye === s.eyeOverride) return;
      s.still = { mode: s.mode, eye: s.eyeOverride };
      s.n = 0; s.clip = s.seq(0); s.ct = s.cp = 0; s.br = null;
      s.pose = poseAt(s.clip, 0, {});
      s.fT = s.bT = s.gx = s.gy = 0;
      targets(s);
      ['lr', 'k'].forEach(function (key) {
        s.sp[key].x = s.sp[key].t = s.tg[key];
        s.sp[key].v = 0;
      });
      var eye = s.eye;
      eye.name = eye.want = s.tg.eye; eye.vr = 'L';
      eye.cur = shapeOf(eye.name, eye.vr);
      eye.from = eye.cur.slice(); eye.to = eye.cur.slice();
      eye.t = T_EXPR; eye.bt = -1; eye.lid = 0; eye.pend = false;
      draw(s);
    },
    tick: function (dt) {
      s.still = null;
      dt = Math.min(Math.max(dt, 0), 0.1);
      step(s, dt);
      draw(s);
    }
  };
}

global.createMascot = createMascot;
})(window);
