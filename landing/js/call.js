(function () {
"use strict";
const cases = {
  cancel: {
    label:'Cancellation', name:'Apex Fitness', number:'+1 (202) 555-0140',
    goal:'Cancel my gym membership today. Decline retention offers and ask me before accepting a fee.',
    menu:'For membership changes, press 4.', rep:'I can cancel the membership today. There is no cancellation fee.',
    outcome:'Membership cancelled', resolution:'The representative confirmed the cancellation and said there was no cancellation fee.',
    reference:'AF-30997', next:'Keep the confirmation number for your records.'
  },
  verify: {
    label:'Verification', name:'Northwind Fiber', number:'+1 (202) 555-0167',
    goal:'Ask why my internet bill went up. If they offer a lower rate, confirm that my speed stays the same.',
    menu:'For billing and account services, press 2.',
    rep:'I can review the price increase, but I need the account holder to verify their identity first.',
    outcome:'Billing question handed over', resolution:'The representative requested account verification. You joined and confirmed that the issue was resolved.',
    next:'Check the next bill or your confirmation email for the agreed amount.'
  },
  disconnect: {
    label:'Disconnected', name:'Meridian Regional Utilities and Residential Account Services', number:'+1 (202) 555-0188',
    goal:'Ask why my account shows two charges for the same billing period. Confirm which payment was applied, when the duplicate will be refunded, and whether I need to send a statement. Please do not authorize a new payment.',
    menu:'For duplicate charges or billing disputes, press 3.'
  }
};
const $ = id => document.getElementById(id);
const escapeChars = {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'};
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => escapeChars[char]);
const clock = seconds => [Math.floor(seconds / 60), seconds % 60].map(value => String(value).padStart(2,'0')).join(':');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const storageKey = 'calleb-simulation-prototype-v1';
const historyDialog = $('historyDialog');
const callView = $('callView');
const showHistory = $('showHistory');
historyDialog.addEventListener('click', event => {
  if (event.target !== historyDialog) return;
  const { right } = historyDialog.getBoundingClientRect();
  if (event.clientX >= right) historyDialog.close();
});
historyDialog.addEventListener('close', () => {
  if (document.activeElement === document.body) showHistory.focus();
});
let historyEntries = [];
try {
  const saved = JSON.parse(localStorage.getItem(storageKey) || '[]');
  if (Array.isArray(saved)) historyEntries = saved.filter(entry => entry?.recap).map(entry => {
    if (Array.isArray(entry.timeline)) return entry;
    const { events = [], lines = [], ...call } = entry;
    return { ...call, timeline: [
      ...events.map(event => ({ ...event, kind:'event' })),
      ...(lines.length ? [{ kind:'event', title:'Earlier transcript', detail:'Message timestamps are unavailable for this call.' }] : []),
      ...lines.map(message => ({ ...message, kind:'message' }))
    ] };
  });
} catch {}
let draft;
let call;
let pending;
let mascotFrame;
let mascot;
let lastFrame;
const sessionLabels = {
  dialing:['Dialing', 'CalleB is connecting to the customer-service line.', 'wait'],
  menu:['Navigating the menu', 'CalleB is choosing the right department.', 'think'],
  hold:['On hold', 'CalleB is keeping your place in line.', 'wait'],
  talking:['Talking to a representative', 'CalleB has shared your request with customer service.', 'talk'],
  handoff:['A representative is on the line', '', 'think'],
  callback:['Calling you back', 'Simulate answering the callback to join the representative.', 'wait'],
  missed:['Callback missed', 'The representative is still on the original line. You can retry now.', 'wait'],
  joined:['You’re connected', 'You’re speaking with the representative. CalleB has stepped back.', 'idle']
};
const mascotSlot = '<div class="mascot" aria-hidden="true"></div>';
function icon(name, style = '') {
  return `<svg class="ph-icon ${style}" aria-hidden="true" focusable="false"><use href="#ph-${name}"/></svg>`;
}
// Markup rendered from the shadcn/ui New York v4 registry components.
const shadcn = {"panel":"<div data-slot=\"card\" class=\"flex flex-col gap-6 rounded-xl border bg-card py-6 text-card-foreground shadow-sm workspace-card\"><div data-slot=\"card-content\" class=\"px-6\">__CONTENT__</div></div>","button":"<button data-slot=\"button\" data-variant=\"default\" data-size=\"default\" class=\"inline-flex shrink-0 items-center justify-center gap-2 rounded-md text-sm font-medium whitespace-nowrap transition-all outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 [&amp;_svg]:pointer-events-none [&amp;_svg]:shrink-0 [&amp;_svg:not([class*=&#x27;size-&#x27;])]:size-4 bg-primary text-primary-foreground hover:bg-primary/90 h-9 px-4 py-2 has-[&gt;svg]:px-3 workspace-button\" type=\"button\" data-action=\"__ACTION__\" data-tone=\"__TONE__\">__CONTENT__</button>","badge":"<span data-slot=\"badge\" data-variant=\"secondary\" class=\"inline-flex w-fit shrink-0 items-center justify-center gap-1 overflow-hidden rounded-full border border-transparent px-2 py-0.5 text-xs font-medium whitespace-nowrap transition-[color,box-shadow] focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 [&amp;&gt;svg]:pointer-events-none [&amp;&gt;svg]:size-3 bg-secondary text-secondary-foreground [a&amp;]:hover:bg-secondary/90 workspace-badge\">__CONTENT__</span>"};
function shadcnCard(content) { return shadcn.panel.replace('__CONTENT__', () => content); }
const actionIcons = { end:'phone-disconnect', join:'phone-call', answer:'phone-incoming', miss:'phone-x',
  resolved:'check-circle', history:'clock-counter-clockwise', new:'phone' };
function action(id,label,style='') {
  return shadcn.button.replace('__ACTION__',id).replace('__TONE__',style)
    .replace('__CONTENT__',() => icon(actionIcons[id]) + label);
}
function freshDraft() {
  return { key:'verify', number:cases.verify.number, goal:cases.verify.goal, takeover:false };
}
draft = freshDraft();


function setup() {
  return `<main class="setup">
    <section class="intro"><h1 id="workspaceHeading" tabindex="-1">Set up a call.</h1><p>Enter a customer-service number and tell CalleB what you want handled. You can take over when a representative answers.</p>${mascotSlot}</section>
    <form class="panel" id="setupForm">
      <div class="presets" role="group" aria-label="Example scenarios">${Object.entries(cases).map(([key, item]) =>
        `<button type="button" class="btn" data-preset="${key}" aria-pressed="${draft.key === key}">${item.label}</button>`).join('')}</div>
      <div class="field"><label for="number">Customer-service number</label><input id="number" name="number" type="tel" autocomplete="tel" required maxlength="32" value="${esc(draft.number)}"></div>
      <div class="field"><label for="goal">What should CalleB handle?</label><textarea id="goal" name="goal" maxlength="2000" rows="3" required>${esc(draft.goal)}</textarea></div>
      <fieldset><legend>When a representative answers</legend>
        <label><input type="radio" name="takeover" value="agent" ${draft.takeover ? '' : 'checked'}> CalleB handles it</label>
        <label><input type="radio" name="takeover" value="user" ${draft.takeover ? 'checked' : ''}> Let me take over</label>
      </fieldset>
      <div class="actions"><button class="btn primary">${icon('phone')}Run simulation</button></div>
      <p class="note">The selected example supplies the representative’s responses. No phone call is placed. Completed simulations are saved in this browser.</p>
    </form>
  </main>`;
}
function livePanel() {
  const [title,detail] = sessionLabels[call.phase];
  const customer = esc(call.name);
  let statusDetail = detail;
  let controls = action('end','End call','danger');
  if (call.phase === 'handoff') {
    statusDetail = call.takeover ? 'You asked to take over when someone answered.' : 'The representative needs the account holder to verify their identity.';
    controls = action('join','Join call','primary') + action('end','End call','danger');
  }
  if (call.phase === 'callback') controls = action('answer','Answer simulated callback','primary') + action('miss','Miss callback') + action('end','End call','danger');
  if (call.phase === 'missed') controls = action('join','Retry callback','primary') + action('end','End call','danger');
  if (call.phase === 'joined') controls = action('resolved','Finish as resolved','primary') + action('end','End without resolution','danger');
  return `<section class="panel surface desk-call" data-phase="${call.phase}">
    <header class="desk-call-header">
      <div class="desk-customer">${icon('phone-call')}<div><h3>${customer}</h3><p class="meta">${esc(call.number)}</p></div></div>
      ${shadcn.badge.replace('__CONTENT__',() => `<time class="timer" aria-label="Elapsed call time">${clock(elapsed())}</time>`)}
    </header>
    <div class="desk-call-main">
      <div class="desk-avatar">${mascotSlot}</div>
      <div class="desk-call-copy">
        <h1 id="phaseTitle" tabindex="-1">${title}</h1>
        <p class="hint">${statusDetail}</p>
      </div>
    </div>
    <div class="actions">${controls}</div>
  </section>`;
}
function recapPanel() {
  const {status,title,summary,next,reference} = call.recap;
  return `<section class="panel recap" aria-label="Call recap">
    <header class="recap-lead">
      <p class="status">${esc(status)}</p>
      <h1 id="phaseTitle" tabindex="-1">${esc(title)}</h1>
      <p class="request">${esc(summary)}</p>
    </header>
    <dl>
      <div><dt>Customer service</dt><dd>${esc(call.name)}</dd></div>
      <div><dt>Duration</dt><dd>${clock(call.seconds)}</dd></div>
      <div><dt>Confirmation number</dt><dd>${esc(reference || 'None confirmed')}</dd></div>
      <div><dt>Call type</dt><dd>Simulation</dd></div>
    </dl>
    <div><h3>Next step</h3><p>${esc(next)}</p></div>
    <div class="actions">${action('new','New call','primary')}</div>
  </section>`;
}
function requestPanel() {
  const contents = `<details class="request-details" open>
    <summary>${icon('caret-right','disclosure-caret')}${icon('note-pencil','panel-icon')}Your request</summary><p class="request">${esc(call.goal)}</p>
  </details>`;
  return shadcnCard(contents);
}
function timelineList(entries) {
  return `<ol class="call-timeline" aria-label="Call timeline" tabindex="0">${entries.map(entry => {
    const time = Number.isFinite(entry.at) ? `<time>${clock(entry.at)}</time>` : '';
    if (entry.kind === 'event') {
      return `<li class="timeline-event"><div>${icon('list-bullets')}<strong>${esc(entry.title)}</strong>${time}</div>${entry.detail ? `<p>${esc(entry.detail)}</p>` : ''}</li>`;
    }
    const speaker = entry.who === 'CalleB' ? 'agent' : entry.who === 'Representative' ? 'rep' : 'system';
    return `<li class="timeline-message bubble-${speaker}"><div><strong>${esc(entry.who)}</strong>${time}</div><p>${esc(entry.text)}</p></li>`;
  }).join('')}</ol>`;
}
function timelinePanel() {
  const contents = `<details class="timeline-details" open>
    <summary>${icon('caret-right','disclosure-caret')}${icon('chat-circle-text','panel-icon')}Call timeline</summary>
    ${timelineList(call.timeline)}
  </details>`;
  return shadcnCard(contents);
}
function session() {
  return `<main class="session">
    <div class="desk-stage">${call.recap ? recapPanel() : livePanel()}</div>
    <aside class="rail">${requestPanel()}${timelinePanel()}</aside>
  </main>`;
}
function workspace() {
  return `<div class="workspace">${call ? session() : setup()}</div>`;
}
function elapsed() { return call?.recap ? call.seconds : Math.max(0,Math.floor((Date.now() - (call?.started ?? Date.now())) / 1000)); }

function drawMascot(now) {
  if (!mascot || !mascot.svg.isConnected || document.hidden || callView.hidden) return;
  mascot.tick(lastFrame === undefined ? 0 : (now-lastFrame)/1000);
  lastFrame = now;
  mascotFrame = requestAnimationFrame(drawMascot);
}
function refreshMascot() {
  cancelAnimationFrame(mascotFrame);
  lastFrame = undefined;
  const host = stage.querySelector('.mascot');
  if (callView.hidden || !host || !host.getClientRects().length) return;
  const mode = call ? sessionLabels[call.phase]?.[2] || 'idle' : 'idle';
  if (mascot?.svg.parentElement !== host) {
    mascot = createMascot(host, { mode });
    mascot.setTracking(false);
  } else {
    mascot.setMode(mode);
  }
  if (reduced.matches) mascot.drawStill();
  else mascotFrame = requestAnimationFrame(drawMascot);
}
reduced.addEventListener('change', () => {
  stage.querySelector('.mascot')?.replaceChildren();
  refreshMascot();
});
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !reduced.matches) {
    cancelAnimationFrame(mascotFrame);
    lastFrame = undefined;
    mascotFrame = requestAnimationFrame(drawMascot);
  }
});
function render({focus = false, motion = false} = {}) {
  const oldAction = stage.contains(document.activeElement) && document.activeElement.dataset.action;
  const previousDesk = stage.querySelector('.desk-call');
  const previousMascot = previousDesk?.querySelector('.mascot');
  const previousControls = previousDesk?.querySelector('.actions')?.textContent;
  const openDetails = [...stage.querySelectorAll('details')].map(details => [details.className, details.open]);
  const previousTranscript = stage.querySelector('.call-timeline');
  const transcriptTop = previousTranscript?.scrollTop;
  const previousCount = previousTranscript?.children.length ?? 0;
  const nearLatest = !previousTranscript || previousTranscript.scrollHeight - previousTranscript.clientHeight - transcriptTop < 24;
  stage.innerHTML = workspace();
  const desk = stage.querySelector('.desk-call');
  if (desk && previousMascot) desk.querySelector('.mascot').replaceWith(previousMascot);
  openDetails.forEach(([className, open]) => {
    const details = stage.querySelector('.' + className);
    if (details) details.open = open;
  });
  const transcript = stage.querySelector('.call-timeline');
  if (transcript) {
    transcript.scrollTop = nearLatest ? transcript.scrollHeight : transcriptTop;
    if (motion && nearLatest) Array.from(transcript.children).slice(previousCount).forEach(item => item.classList.add('timeline-new'));
  }
  if (motion && !previousTranscript) stage.querySelector('.rail')?.classList.add('rail-enter');
  refreshMascot();
  if (motion && desk) {
    if (!previousDesk) desk.querySelector('.desk-call-header').classList.add('enter');
    if (previousDesk?.dataset.phase !== desk.dataset.phase) desk.classList.add('phase-enter');
    if (previousControls !== desk.querySelector('.actions').textContent) desk.classList.add('controls-enter');
  } else if (motion) {
    const screen = stage.querySelector('.surface, .recap, .setup');
    screen?.classList.add(call?.recap ? 'recap-enter' : 'enter');
  }
  if (!callView.hidden && (focus || oldAction)) {
    const target = !focus && oldAction ? stage.querySelector(`[data-action="${oldAction}"]`) : null;
    (target || $('phaseTitle') || $('number'))?.focus({preventScroll:!focus});
  }
}
function log(title,detail='') { call.timeline.push({kind:'event',title,detail,at:elapsed()}); }
function line(who,text) { call.timeline.push({kind:'message',who,text,at:elapsed()}); }
function enter(phase,title,detail='',focus=false,messages=[]) {
  call.phase = phase;
  log(title,detail);
  messages.forEach(([who,text]) => line(who,text));
  $('announcement').textContent = sessionLabels[phase][0];
  render({focus,motion:true});
}
function later(ms,fn) {
  clearTimeout(pending);
  const activeCall = call;
  pending = setTimeout(() => { if (call === activeCall && !call.recap) fn(); },ms);
}
function finish(status,title,summary,next,reference='') {
  clearTimeout(pending);
  log('Call ended');
  call.seconds = elapsed();
  call.recap = {status,title,summary,next,reference};
  historyEntries.unshift(call);
  historyEntries = historyEntries.slice(0,12);
  try { localStorage.setItem(storageKey,JSON.stringify(historyEntries)); } catch {}
  $('announcement').textContent = 'Call recap ready. ' + status;
  render({focus:true,motion:true});
}
function connectRepresentative() {
  const item = cases[call.key];
  if (call.key === 'disconnect') {
    log('Line disconnected','The call ended before a representative answered.');
    finish('Unresolved','The line disconnected','CalleB reached the billing queue, but the connection ended before anyone answered. No payment was authorized and no account change was confirmed.','Try again during support hours.');
    return;
  }
  const messages = [
    ['Calleb',`Hi, this is Calleb, calling on behalf of the account holder. ${call.goal}`],
    ['Representative',call.takeover ? 'I’m here and ready to speak with the customer.' : item.rep]
  ];
  if (call.takeover || call.key === 'verify') {
    enter('handoff','Representative answered',call.takeover ? 'You requested a takeover.' : 'The account holder is needed for verification.',false,messages);
    return;
  }
  enter('talking','Representative answered','',false,messages);
  later(1700,() => {
    line('Representative','Your confirmation number is AF-30997.');
    finish('Resolved',item.outcome,item.resolution,item.next,item.reference);
  });
}
function start() {
  clearTimeout(pending);
  call = {...draft, name:cases[draft.key].number === draft.number ? cases[draft.key].name : 'Customer service',
    started:Date.now(), phase:'dialing', timeline:[]};
  enter('dialing','Call started','Calling ' + call.number + '.',true);
  later(1050,() => {
    enter('menu','Reached the phone menu','CalleB selected the department for your request.',false,[['Phone menu',cases[call.key].menu]]);
    later(1400,() => {
      enter('hold','Waiting for a representative','Your place in the queue is being held.');
      later(2200,connectRepresentative);
    });
  });
}
function openHistory() {
  $('historyList').innerHTML = historyEntries.length
    ? historyEntries.map((entry,index) => {
      const date = Number.isFinite(entry.started)
        ? new Intl.DateTimeFormat(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}).format(entry.started) : '';
      return `<button type="button" class="btn history-entry" data-entry="${index}">
        <strong>${esc(entry.recap.title)}</strong>
        <span class="meta">${esc(entry.name)} · ${esc(entry.recap.status)}</span>
        ${date ? `<span class="meta">${esc(date)}</span>` : ''}
      </button>`;
    }).join('')
    : '<p class="hint">Completed simulations will appear here.</p>';
  if (!historyDialog.open) historyDialog.showModal();
}
function takeAction(id) {
  if (id === 'new') {
    call = null;
    render({focus:true,motion:true});
    return;
  }
  if (id === 'join') {
    enter('callback','Callback started','CalleB is still on the original line.',true);
    later(12000,() => enter('missed','Callback missed','The original call remains connected.'));
  } else if (id === 'miss') {
    clearTimeout(pending);
    enter('missed','Callback missed','The original call remains connected.',true);
  } else if (id === 'answer') {
    clearTimeout(pending);
    enter('joined','You joined the call','CalleB stepped back after the connection was confirmed.',true,
      [['CalleB','The customer is now connected. I’ll let them take it from here.']]);
  } else if (id === 'resolved') {
    finish('Resolved','You resolved the request','CalleB reached the representative and connected you. You marked the request resolved after taking over. The conversation after takeover isn’t in this transcript.','Keep any confirmation you received from the representative.');
  } else if (id === 'end') {
    const joined = call.phase === 'joined';
    finish(joined ? 'Needs follow-up' : 'Unresolved',joined ? 'Call ended after takeover' : 'You ended the simulation',
      joined ? 'CalleB reached a representative and connected you. No resolution was confirmed in the simulation.'
        : 'The call ended before the request was resolved. Any conversation CalleB captured is in the transcript.',
      'Start a new call if you still need help with this request.');
  }
}
const stage = $('stage');
render();
showHistory.addEventListener('click', openHistory);
document.addEventListener('calleb:setup', ({detail}) => {
  if (call?.recap) call = null;
  const {number, goal} = detail;
  const example = Object.entries(cases).find(([, item]) => item.number === number);
  draft = { ...freshDraft(), key:example?.[0] ?? 'verify', number, goal };
  if (!call) render();
});
document.addEventListener('calleb:viewchange', () => {
  if (callView.hidden && historyDialog.open) historyDialog.close();
  refreshMascot();
});

stage.addEventListener('click',event => {
  const summary = event.target.closest('.workspace-card summary');
  if (summary && !summary.parentElement.open) {
    const content = summary.nextElementSibling;
    requestAnimationFrame(() => {
      if (!content?.isConnected || !summary.parentElement.open) return;
      content.animate([
        { opacity:.45, transform:reduced.matches ? 'none' : 'translateY(4px)' },
        { opacity:1, transform:'none' }
      ],{duration:150,easing:'cubic-bezier(.23,1,.32,1)'});
    });
  }
  const preset = event.target.closest('[data-preset]');
  if (preset) {
    draft.key = preset.dataset.preset;
    draft.number = cases[draft.key].number;
    draft.goal = cases[draft.key].goal;
    $('number').value = draft.number;
    $('number').setCustomValidity('');
    $('goal').value = draft.goal;
    $('goal').setCustomValidity('');
    stage.querySelectorAll('[data-preset]').forEach(button => button.setAttribute('aria-pressed',String(button === preset)));
    return;
  }
  const button = event.target.closest('[data-action]');
  if (button) takeAction(button.dataset.action);
});
stage.addEventListener('input',event => {
  const input = event.target;
  if (input.id === 'number' || input.id === 'goal') {
    draft[input.id] = input.value;
    input.setCustomValidity('');
  }
  if (input.name === 'takeover') draft.takeover = input.value === 'user';
});
stage.addEventListener('submit',event => {
  if (event.target.id !== 'setupForm') return;
  event.preventDefault();
  const form = event.target;
  const data = new FormData(form);
  draft.number = String(data.get('number')).trim();
  draft.goal = String(data.get('goal')).trim();
  draft.takeover = data.get('takeover') === 'user';
  const digits = draft.number.replace(/\D/g,'').length;
  $('number').setCustomValidity(/^\+?[\d ().-]+$/.test(draft.number) && digits >= 7 && digits <= 15 ? '' : 'Enter a customer-service phone number with 7 to 15 digits.');
  $('goal').setCustomValidity(draft.goal.length >= 5 ? '' : 'Tell CalleB what you want to accomplish.');
  if (form.reportValidity()) start();
});
$('historyList').addEventListener('click',event => {
  const button = event.target.closest('[data-entry],[data-history-back]');
  if (!button) return;
  if (button.hasAttribute('data-history-back')) {
    openHistory();
    $('historyList').querySelector('button')?.focus();
    return;
  }
  const entry = historyEntries[Number(button.dataset.entry)];
  if (!entry) return;
  if (!call || call.recap) {
    call = entry;
    historyDialog.close();
    render({focus:true,motion:true});
    return;
  }
  $('historyList').innerHTML = `<button type="button" class="btn" data-history-back>Back to history</button>
    <h3>${esc(entry.recap.title)}</h3><p>${esc(entry.recap.summary)}</p>
    <p class="hint">${esc(entry.recap.next)}</p>
    ${timelineList(entry.timeline)}`;
  $('historyList').querySelector('button')?.focus();
});
setInterval(() => {
  const timer = stage.querySelector('.timer');
  if (timer) timer.textContent = clock(elapsed());
}, 500);

})();
