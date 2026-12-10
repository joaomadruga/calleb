const $ = (id) => document.getElementById(id);
const state = {phone: null, phoneTimer: null, seen: {}, call: null, busy: false, recorder: null, recordStream: null, chunks: [], socket: null, micStream: null, micContext: null, micNode: null, playContext: null, playAt: 0, token: ''};

function setStatus(message, error = false) {
  $('api-status').textContent = message;
  $('api-status').style.color = error ? '#ffaeb9' : '#91a5ba';
}

function addEvent(kind, title, message, note = '') {
  $('activity-empty').classList.add('hidden');
  const item = document.createElement('li');
  item.className = kind;
  const meta = document.createElement('div');
  meta.className = 'meta';
  meta.textContent = title;
  const body = document.createElement('div');
  body.className = 'message';
  body.textContent = message;
  item.append(meta, body);
  if (note) {
    const detail = document.createElement('div');
    detail.className = 'note';
    detail.textContent = note;
    item.append(detail);
  }
  $('timeline').prepend(item);
}

function setMode(mode) {
  const pill = $('mode-pill');
  pill.textContent = mode.toUpperCase();
  pill.className = `mode-pill ${mode}`;
  $('menu-controls').classList.toggle('hidden', mode !== 'menu');
  $('voice-controls').classList.toggle('hidden', mode !== 'voice');
  $('send-text').disabled = mode !== 'menu';
  $('record').disabled = mode !== 'menu';
  $('end').disabled = !state.call || mode === 'ended';
  const copy = {
    idle: ['Ready when you are', 'Start a simulation to unlock the phone menu.'],
    menu: ['Listening to the menu', 'Send a prompt or record audio as the phone system.'],
    voice: ['Representative connected', 'You can now speak to Calleb through your microphone.'],
    ended: ['Call complete', 'Start a new simulation to try another goal.'],
  }[mode];
  $('call-state').textContent = copy[0];
  $('call-substate').textContent = copy[1];
}

async function request(path, options = {}) {
  const headers = {...(options.headers || {})};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, {...options, headers});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}

async function run(action) {
  if (state.busy) return;
  state.busy = true;
  try { await action(); }
  catch (error) { setStatus(error.message, true); addEvent('error', 'ERROR', error.message); }
  finally { state.busy = false; }
}

$('start').addEventListener('click', () => run(async () => {
  const spec = goalSpec();
  const goal = spec.objective;
  state.token = $('token').value.trim();
  if (state.phone) await hangupPhone();
  if (state.call && state.call.mode !== 'ended') await endCall();
  const call = await request('/demo/calls', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({goal: spec})});
  state.call = call;
  $('session-label').textContent = `Session ${call.call_id.slice(0, 8)}`;
  setMode('menu');
  addEvent('system', 'GOAL SET', goal, spec.success_criteria || spec.context);
  setStatus('Simulation started');
}));

for (const button of document.querySelectorAll('[data-prompt]')) {
  button.addEventListener('click', () => { $('prompt-text').value = button.dataset.prompt; $('prompt-text').focus(); });
}

async function sendTurn(input) {
  if (!state.call || state.call.mode !== 'menu') throw new Error('Start a simulation first.');
  const body = new FormData();
  if (typeof input === 'string') body.append('text', input);
  else body.append('audio', input, input.name || 'menu-prompt.webm');
  setStatus('Whisper / Luna is processing…');
  const result = await request(`/demo/calls/${state.call.call_id}/turn`, {method: 'POST', body});
  state.call = result.call;
  addEvent('caller', result.source === 'whisper' ? 'HEARD · WHISPER' : 'MENU PROMPT · TEXT', result.transcript);
  const decision = result.decision;
  const label = decision.action === 'digits' ? `Press ${decision.digits}` : decision.action === 'voice' ? 'Switch to live voice' : decision.action === 'hangup' ? 'Hang up' : 'Wait for more audio';
  addEvent(decision.action === 'voice' ? 'voice' : 'agent', 'CALLEB DECISION', label, decision.reason);
  setMode(state.call.mode);
  setStatus(decision.action === 'voice' ? 'Live voice session ready' : `Decision: ${decision.action}`);
  if (decision.action === 'voice') await connectVoice();
}

$('send-text').addEventListener('click', () => run(async () => {
  const text = $('prompt-text').value.trim();
  if (!text) throw new Error('Enter a menu prompt first.');
  await sendTurn(text);
  $('prompt-text').value = '';
}));

$('record').addEventListener('click', () => run(async () => {
  if (state.recorder?.state === 'recording') {
    state.recorder.stop();
    $('record').classList.remove('recording');
    $('record-label').textContent = 'Record audio';
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('This browser cannot record audio.');
  state.recordStream = await navigator.mediaDevices.getUserMedia({audio: true});
  const preferred = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].find(type => MediaRecorder.isTypeSupported(type));
  state.chunks = [];
  state.recorder = new MediaRecorder(state.recordStream, preferred ? {mimeType: preferred} : undefined);
  state.recorder.ondataavailable = (event) => { if (event.data.size) state.chunks.push(event.data); };
  state.recorder.onstop = () => {
    const mime = state.recorder.mimeType || 'audio/webm';
    const extension = mime.includes('mp4') ? 'mp4' : 'webm';
    const blob = new Blob(state.chunks, {type: mime});
    state.recordStream.getTracks().forEach(track => track.stop());
    state.recordStream = null;
    run(() => sendTurn(new File([blob], `prompt.${extension}`, {type: mime})));
  };
  state.recorder.start();
  $('record').classList.add('recording');
  $('record-label').textContent = 'Stop & send';
  setStatus('Recording menu audio…');
}));

function resample(input, sourceRate, targetRate) {
  if (sourceRate === targetRate) return input;
  const length = Math.round(input.length * targetRate / sourceRate);
  const output = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const point = i * sourceRate / targetRate;
    const left = Math.floor(point);
    const fraction = point - left;
    output[i] = input[left] * (1 - fraction) + (input[Math.min(left + 1, input.length - 1)] || 0) * fraction;
  }
  return output;
}

function playPcm(bytes) {
  if (!state.playContext) state.playContext = new AudioContext();
  const samples = new Int16Array(bytes);
  const buffer = state.playContext.createBuffer(1, samples.length, 24000);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const source = state.playContext.createBufferSource();
  source.buffer = buffer;
  source.connect(state.playContext.destination);
  const startAt = Math.max(state.playAt, state.playContext.currentTime + .02);
  source.start(startAt);
  state.playAt = startAt + buffer.duration;
}

async function connectVoice() {
  if (!state.call || state.call.mode !== 'voice') throw new Error('Voice mode is not active.');
  if (state.socket?.readyState === WebSocket.OPEN) return;
  state.micStream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true}});
  state.micContext = new AudioContext();
  await state.micContext.resume();
  state.playContext = new AudioContext();
  await state.playContext.resume();
  state.playAt = 0;
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const encodedToken = state.token ? btoa(String.fromCharCode(...new TextEncoder().encode(state.token))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '') : '';
  const protocols = encodedToken ? ['calleb', `auth.${encodedToken}`] : ['calleb'];
  const socket = new WebSocket(`${scheme}//${location.host}/demo/calls/${state.call.call_id}/voice`, protocols);
  state.socket = socket;
  socket.binaryType = 'arraybuffer';
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = () => reject(new Error('Voice connection failed.')); });
  socket.onmessage = (event) => { if (event.data instanceof ArrayBuffer) playPcm(event.data); };
  socket.onclose = () => {
    stopVoiceAudio();
    if (state.call?.mode === 'voice') { state.call.mode = 'ended'; setMode('ended'); setStatus('Voice connection closed'); }
  };
  const source = state.micContext.createMediaStreamSource(state.micStream);
  const processor = state.micContext.createScriptProcessor(4096, 1, 1);
  processor.onaudioprocess = (event) => {
    if (socket.readyState !== WebSocket.OPEN) return;
    const input = resample(event.inputBuffer.getChannelData(0), state.micContext.sampleRate, 24000);
    const pcm = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) pcm[i] = Math.max(-32768, Math.min(32767, Math.round(input[i] * 32767)));
    socket.send(pcm.buffer);
  };
  source.connect(processor);
  processor.connect(state.micContext.destination);
  state.micNode = processor;
  $('voice-indicator').classList.add('live');
  $('voice-status').textContent = 'Microphone live · speak as the representative';
  addEvent('voice', 'LIVE CONNECTION', 'Microphone connected. You are the representative.');
}

$('connect-voice').addEventListener('click', () => run(connectVoice));

function stopVoiceAudio() {
  if (state.micNode) { state.micNode.disconnect(); state.micNode = null; }
  if (state.micStream) { state.micStream.getTracks().forEach(track => track.stop()); state.micStream = null; }
  if (state.micContext) { state.micContext.close(); state.micContext = null; }
  if (state.playContext) { state.playContext.close(); state.playContext = null; }
  $('voice-indicator').classList.remove('live');
  $('voice-status').textContent = 'Microphone disconnected';
}

function goalSpec() {
  const goal = $('goal').value.trim();
  if (goal.length < 5) throw new Error('Enter a goal with at least 5 characters.');
  return {objective: goal, context: $('goal-context').value.trim(), success_criteria: $('goal-success').value.trim(), reach_human: $('reach-human').checked};
}

function reportNew(call) {
  const groups = [
    ['transcripts', 'caller', 'HEARD ON THE CALL'],
    ['decisions', 'agent', 'CALLEB DECISION'],
    ['conversation', 'voice', 'VOICE CONVERSATION'],
  ];
  for (const [key, kind, title] of groups) {
    const items = call[key] || [];
    for (const item of items.slice(state.seen[key] || 0)) addEvent(kind, title, item);
    state.seen[key] = items.length;
  }
}

async function pollPhone() {
  if (!state.phone) return;
  try {
    const call = await request(`/demo/phone-calls/${state.phone.call_id}`);
    state.phone = call;
    reportNew(call);
    $('mode-pill').textContent = `${call.status} · ${call.mode}`.toUpperCase();
    $('call-state').textContent = call.mode === 'voice' ? 'Talking to the representative' : call.mode === 'ended' ? 'Call complete' : 'Navigating the phone menu';
    $('call-substate').textContent = `Phone call ${call.call_id.slice(0, 8)} via ${call.provider} · ${call.status}`;
    if (call.mode === 'ended') stopPhonePolling('Phone call ended');
  } catch (error) { setStatus(error.message, true); }
}

function stopPhonePolling(message) {
  clearInterval(state.phoneTimer);
  state.phoneTimer = null;
  $('end').disabled = true;
  addEvent('system', 'CALL ENDED', message);
  setStatus(message);
  state.phone = null;
}

$('start-phone').addEventListener('click', () => run(async () => {
  const goal = goalSpec();
  state.token = $('token').value.trim();
  if (state.call && state.call.mode !== 'ended') await endCall();
  const call = await request('/demo/phone-calls', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({goal, destination: $('destination').value.trim()})});
  state.phone = call;
  state.seen = {};
  $('menu-controls').classList.add('hidden');
  $('voice-controls').classList.add('hidden');
  $('end').disabled = false;
  $('session-label').textContent = `Call ${call.call_id.slice(0, 8)}`;
  addEvent('system', 'CALLING', `Ringing ${call.destination}. Answer on your phone.`, goal.objective);
  setStatus('Ringing your phone…');
  state.phoneTimer = setInterval(pollPhone, 1000);
}));

async function hangupPhone() {
  const callId = state.phone.call_id;
  await request(`/demo/phone-calls/${callId}/hangup`, {method: 'POST'});
  await pollPhone();
}

async function endCall() {
  if (state.phone) return hangupPhone();
  if (!state.call || state.call.mode === 'ended') return;
  const callId = state.call.call_id;
  if (state.socket) { state.socket.close(); state.socket = null; }
  stopVoiceAudio();
  state.call = await request(`/demo/calls/${callId}/end`, {method: 'POST'});
  setMode('ended');
  addEvent('system', 'CALL ENDED', 'Simulation ended.');
  setStatus('Simulation ended');
}

$('end').addEventListener('click', () => run(endCall));
request('/demo/phone-calls/config').then(config => {
  $('phone-providers').textContent = `${config.telephony} · stt ${config.stt} · llm ${config.llm} · voice ${config.voice}`;
}).catch(() => {});
$('clear-log').addEventListener('click', () => { $('timeline').replaceChildren(); $('activity-empty').classList.remove('hidden'); });
setMode('idle');
