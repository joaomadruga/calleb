/* Calleb — sound: ringback, DTMF, hold music (WebAudio) and voices (speechSynthesis).
   Everything is generated; no audio files. */
(function (global) {
'use strict';
var ctx = null, out = null, line = null;
var analyser = null, samples = null;
var on = false;
var hold = null;
var ringTimers = [];
var ringBus = null;
var listeners = [];
var synth = global.speechSynthesis || null;
var voices = [];

function loadVoices() { if (synth) voices = synth.getVoices().filter(function (v) { return /^en(-|_|$)/i.test(v.lang); }); }
if (synth) { loadVoices(); synth.addEventListener && synth.addEventListener('voiceschanged', loadVoices); }

function ensure() {
  if (!ctx) {
    var AC = global.AudioContext || global.webkitAudioContext;
    if (!AC) return null;
    ctx = new AC();
    out = ctx.createGain(); out.gain.value = 0.9; out.connect(ctx.destination);
    analyser = ctx.createAnalyser(); analyser.fftSize = 512;
    samples = new Float32Array(analyser.fftSize);
    out.connect(analyser);
    // telephone band: everything that goes through `line` sounds like it's on a call
    var hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 320;
    var lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 3200;
    hp.connect(lp); lp.connect(out);
    line = hp;
  }
  if (ctx.state === 'suspended') ctx.resume();
  return ctx;
}

function level() {
  if (!on || !analyser) return 0;
  analyser.getFloatTimeDomainData(samples);
  var power = 0;
  for (var i = 0; i < samples.length; i++) power += samples[i] * samples[i];
  return Math.min(1, Math.sqrt(power / samples.length) * 55);
}

function tone(freqs, start, dur, gain, dest) {
  var g = ctx.createGain();
  g.gain.setValueAtTime(0, start);
  g.gain.linearRampToValueAtTime(gain, start + 0.015);
  g.gain.setValueAtTime(gain, start + dur - 0.03);
  g.gain.linearRampToValueAtTime(0, start + dur);
  g.connect(dest || line);
  freqs.forEach(function (f) {
    var o = ctx.createOscillator(); o.type = 'sine'; o.frequency.value = f;
    o.connect(g); o.start(start); o.stop(start + dur + 0.02);
  });
}

/* North American ringback: 440 + 480 Hz. Shortened cadence. */
function ringback(times) {
  return new Promise(function (resolve) {
    if (!on || !ensure()) { var t = setTimeout(resolve, times * 2100); ringTimers.push(t); return; }
    var t0 = ctx.currentTime + 0.05;
    ringBus = ctx.createGain(); ringBus.connect(line);
    for (var i = 0; i < times; i++) tone([440, 480], t0 + i * 2.2, 1.4, 0.07, ringBus);
    ringTimers.push(setTimeout(resolve, times * 2200));
  });
}

var DTMF = { '1': [697, 1209], '2': [697, 1336], '3': [697, 1477], '4': [770, 1209], '5': [770, 1336], '6': [770, 1477],
  '7': [852, 1209], '8': [852, 1336], '9': [852, 1477], '*': [941, 1209], '0': [941, 1336], '#': [941, 1477] };
function dtmf(key) {
  if (!on || !ensure() || !DTMF[key]) return;
  tone(DTMF[key], ctx.currentTime + 0.01, 0.16, 0.06);
}

/* Hold music: an original, slightly too cheerful loop, squeezed through the phone band. */
var MEL = [76, 79, 84, 79, 77, 81, 84, 81, 76, 79, 83, 86, 84, 79, 76, 74];
var BAS = [48, 0, 55, 0, 53, 0, 57, 0, 52, 0, 55, 0, 50, 0, 55, 0];
function midi(n) { return 440 * Math.pow(2, (n - 69) / 12); }
function note(n, t, d, type, gain, dest) {
  var o = ctx.createOscillator(), g = ctx.createGain();
  o.type = type; o.frequency.value = midi(n);
  g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(gain, t + 0.01);
  g.gain.exponentialRampToValueAtTime(0.0005, t + d);
  o.connect(g); g.connect(dest); o.start(t); o.stop(t + d + 0.05);
}
function startHold(volume) {
  if (!on || !ensure() || hold) return;
  var bus = ctx.createGain(); bus.gain.value = 0;
  bus.gain.linearRampToValueAtTime(volume == null ? 0.55 : volume, ctx.currentTime + 0.4);
  var wob = ctx.createBiquadFilter(); wob.type = 'lowpass'; wob.frequency.value = 2200; wob.Q.value = 2;
  bus.connect(wob); wob.connect(line);
  var step = 0, next = ctx.currentTime + 0.05, SPB = 0.19;
  var timer = setInterval(function () {
    while (next < ctx.currentTime + 0.3) {
      var i = step % 16;
      note(MEL[i], next, SPB * 0.95, 'square', 0.05, bus);
      if (BAS[i]) note(BAS[i], next, SPB * 1.9, 'triangle', 0.09, bus);
      next += SPB; step++;
    }
  }, 60);
  hold = { bus: bus, timer: timer };
}
function stopHold(fade) {
  if (!hold) return;
  var h = hold; hold = null;
  var f = fade == null ? 0.25 : fade;
  try { h.bus.gain.cancelScheduledValues(ctx.currentTime); h.bus.gain.setValueAtTime(h.bus.gain.value, ctx.currentTime); h.bus.gain.linearRampToValueAtTime(0, ctx.currentTime + f); } catch (e) {}
  setTimeout(function () { clearInterval(h.timer); try { h.bus.disconnect(); } catch (e) {} }, f * 1000 + 80);
}

/* A soft, low "thump" for landings — not through the phone band. */
function thump(strength) {
  if (!on || !ensure()) return;
  var t = ctx.currentTime, o = ctx.createOscillator(), g = ctx.createGain();
  o.type = 'sine'; o.frequency.setValueAtTime(150, t); o.frequency.exponentialRampToValueAtTime(52, t + 0.16);
  g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.22 * strength, t + 0.008);
  g.gain.exponentialRampToValueAtTime(0.0005, t + 0.22);
  o.connect(g); g.connect(out); o.start(t); o.stop(t + 0.25);
}
/* Gentle two-note chime for "done". */
function chime() {
  if (!on || !ensure()) return;
  var t = ctx.currentTime + 0.02;
  [[76, 0], [83, 0.11]].forEach(function (n) {
    var o = ctx.createOscillator(), g = ctx.createGain();
    o.type = 'sine'; o.frequency.value = midi(n[0]);
    g.gain.setValueAtTime(0, t + n[1]); g.gain.linearRampToValueAtTime(0.07, t + n[1] + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0005, t + n[1] + 0.9);
    o.connect(g); g.connect(out); o.start(t + n[1]); o.stop(t + n[1] + 1);
  });
}

/* Voices */
var PREFS = {
  ivr: ['Samantha', 'Google US English', 'Microsoft Aria', 'Microsoft Zira', 'Allison', 'Ava'],
  rep: ['Karen', 'Moira', 'Google UK English Female', 'Microsoft Jenny', 'Tessa', 'Fiona', 'Victoria'],
  agent: ['Daniel', 'Google UK English Male', 'Microsoft Guy', 'Aaron', 'Rishi', 'Alex', 'Tom']
};
var SETTINGS = { ivr: { rate: 0.98, pitch: 1.0 }, rep: { rate: 1.04, pitch: 1.05 }, agent: { rate: 1.0, pitch: 0.95 } };
function pick(kind) {
  if (!voices.length) loadVoices();
  var list = PREFS[kind] || [];
  for (var i = 0; i < list.length; i++) {
    for (var j = 0; j < voices.length; j++) if (voices[j].name.indexOf(list[i]) === 0) return voices[j];
  }
  return voices[kind === 'agent' ? Math.min(1, voices.length - 1) : 0] || null;
}
function readMs(text) { return Math.max(900, 420 + text.length * 48); }

function say(text, kind, onPulse) {
  return new Promise(function (resolve) {
    var done = false;
    function fin() { if (done) return; done = true; clearTimeout(guard); resolve(); }
    var guard = setTimeout(fin, on && synth ? readMs(text) * 2.2 + 2500 : readMs(text));
    if (!on || !synth) return;
    var u = new SpeechSynthesisUtterance(text.replace(/[“”]/g, '"'));
    var v = pick(kind); if (v) u.voice = v;
    var st = SETTINGS[kind] || SETTINGS.agent;
    u.rate = st.rate; u.pitch = st.pitch; u.volume = 1;
    u.onend = fin; u.onerror = fin;
    if (onPulse) {
      u.onstart = function () { onPulse(1); };
      u.onboundary = function (event) {
        if (event.name === 'word') onPulse(0.65 + Math.min(event.charLength || 0, 8) / 24);
      };
    }
    synth.speak(u);
  });
}
function hush() { if (synth) synth.cancel(); }

function stopAll() {
  hush();
  stopHold(0.2);
  ringTimers.forEach(clearTimeout); ringTimers = [];
  if (ringBus) { try { ringBus.gain.setValueAtTime(0, ctx.currentTime); ringBus.disconnect(); } catch (e) {} ringBus = null; }
}

function setOn(v) {
  on = !!v;
  if (on) ensure(); else stopAll();
  listeners.forEach(function (fn) { fn(on); });
}

global.Sound = {
  ensure: ensure, level: level, setOn: setOn, isOn: function () { return on; },
  onChange: function (fn) { listeners.push(fn); },
  ringback: ringback, dtmf: dtmf, startHold: startHold, stopHold: stopHold,
  thump: thump, chime: chime, say: say, hush: hush, stopAll: stopAll, readMs: readMs,
  isHolding: function () { return !!hold; }
};
})(window);
