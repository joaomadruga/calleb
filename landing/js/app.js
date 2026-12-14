/* Calleb landing page: example calls and a local custom preview. */
(() => {
'use strict';

const $ = id => document.getElementById(id);
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const formatTime = seconds => {
  const minutes = String(Math.floor(seconds / 60)).padStart(2, '0');
  return minutes + ':' + String(Math.floor(seconds % 60)).padStart(2, '0');
};

const SC = {
  negotiate: {
    co: 'Northwind Fiber', num: '1-800-555-0142', rep: 'Dana · Northwind',
    ask: "Get my internet bill under $60. I've been a customer for 6 years. Keep my speed.",
    steps: [
      ['status', 'dial', 'Dialing'], ['mode', 'wait'],
      ['sys', 'Calling 1-800-555-0142'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'],
      ['ivr', 'Welcome to Northwind Fiber. For billing, press 2.'],
      ['key', '2', 'Billing'],
      ['ivr', 'Please say or enter your account number.'],
      ['agent', '4471 0092 18.', '4, 4, 7, 1. 0, 0, 9, 2. 1, 8.'],
      ['ivr', "I'm sorry, I didn't get that."],
      ['agent', 'Representative.'],
      ['ivr', 'Transferring you to the next available agent.'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'],
      ['hold', 38],
      ['status', 'talk', 'Talking to Dana'], ['mode', 'talk'],
      ['rep', 'Northwind, this is Dana. How can I help?'],
      ['agent', "Hi Dana, this is Calleb calling on behalf of Alex Rivera. Could you help lower their internet bill? It just went up to $89, and Alex has been with you for six years."],
      ['rep', 'Let me take a look… I can bring it down to $75 a month.'],
      ['mode', 'think'],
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
    co: 'Apex Fitness', num: '1-800-555-0177', rep: 'Marco · Apex',
    ask: 'Cancel my gym membership. Turn down any freezes or discounts.',
    steps: [
      ['status', 'dial', 'Dialing'], ['mode', 'wait'],
      ['sys', 'Calling 1-800-555-0177'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'],
      ['ivr', 'Thanks for calling Apex Fitness, where every rep counts! To hear about our new smoothie bar, press 1.'],
      ['ivr', 'For membership changes, press 4.'],
      ['key', '4', 'Membership'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'],
      ['hold', 22],
      ['status', 'talk', 'Talking to Marco'], ['mode', 'talk'],
      ['rep', 'Hey, this is Marco! Calling to upgrade today?'],
      ['agent', "Hi Marco, this is Calleb calling on behalf of Alex Rivera to cancel their membership today."],
      ['rep', 'Oh no! Before you go, I can freeze it for three months, totally free.'],
      ['mode', 'blocked'],
      ['agent', 'Thanks, but Alex asked me to decline any freezes or offers. Please process the cancellation.'],
      ['rep', 'What about half price for six months?'],
      ['agent', 'No, thank you. Please cancel it and send the confirmation by email.'],
      ['mode', 'talk'],
      ['rep', "Alright… it's cancelled. Confirmation AF-30997.", "Alright… it's cancelled. Confirmation A F 3 0 9 9 7."],
      ['result', { title: 'Membership cancelled', big: '−$49/mo', list: ['2 retention offers declined', 'No cancellation fee', 'Confirmation AF-30997 emailed'] }]
    ]
  },
  ask: {
    co: 'Meridian Airlines', num: '1-800-555-0123', rep: 'Priya · Meridian',
    ask: 'Can I bring my cello on board flight MA 212? What does it cost?',
    steps: [
      ['status', 'dial', 'Dialing'], ['mode', 'wait'],
      ['sys', 'Calling 1-800-555-0123'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'],
      ['ivr', "Welcome to Meridian Airlines. In a few words, tell me why you're calling."],
      ['agent', 'Special baggage question.'],
      ['ivr', 'Did you say: change my flight?'],
      ['agent', 'No.'],
      ['ivr', "Okay. Let's try again. In a few words…"],
      ['agent', 'Agent.'],
      ['ivr', 'Connecting you to a specialist.'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'],
      ['hold', 61],
      ['status', 'talk', 'Talking to Priya'], ['mode', 'talk'],
      ['rep', 'Meridian Airlines, this is Priya.'],
      ['agent', "Hi Priya, this is Calleb calling on behalf of Alex Rivera. Can Alex bring a cello into the cabin on flight MA 212 next Friday, and what would it cost?"],
      ['rep', "Yes. Instruments that size need their own seat. On that flight it's $129."],
      ['mode', 'think'],
      ['agent', 'Alex is in 14C. Could you hold 14D for the cello for 24 hours?'],
      ['mode', 'talk'],
      ['rep', 'Sure. 14D is held until tomorrow at 6 PM.'],
      ['result', { title: 'Question answered', big: 'Yes · $129 seat', list: ['Seat 14D held next to Alex for 24 h', 'Pay by link, no second call', 'Policy summary sent to your inbox'] }]
    ]
  },
  dispute: {
    co: 'Halcyon Bank', num: '1-800-555-0166', rep: 'Jordan · Halcyon',
    ask: "Dispute a $214 charge from GLOBEX*SVC on Nov 28. I don't recognize it.",
    steps: [
      ['status', 'dial', 'Dialing'], ['mode', 'wait'],
      ['sys', 'Calling 1-800-555-0166'],
      ['status', 'menu', 'Phone tree'], ['mode', 'think'],
      ['ivr', 'Welcome to Halcyon Bank. Please enter the last four digits of your card.'],
      ['keys', '8802', 'Card ending 8802'],
      ['ivr', 'To report a lost card, press 1. For questions about a charge, press 3.'],
      ['key', '3', 'Charges'],
      ['status', 'hold', 'On hold'], ['mode', 'wait'],
      ['hold', 18],
      ['status', 'talk', 'Talking to Jordan'], ['mode', 'talk'],
      ['rep', 'Halcyon card services, this is Jordan.'],
      ['agent', "Hi Jordan, this is Calleb calling on behalf of Alex Rivera to dispute a $214 charge from GLOBEX SVC on November 28th. Alex doesn't recognize it."],
      ['rep', 'I can help with that. First I need to verify the cardholder.'],
      ['ask', "Halcyon needs to verify it's you. How do you want to do it?", ['Join for 20 sec', 'Send me a code'], 1, [
        [['youjoin', 18], ['you-line', 'You joined the call · 0:18'], ['rep', "Thanks, Alex. You're verified."]],
        [['you-line', 'You approved a one-time code'], ['rep', "Got it, the code checks out. You're verified."]]
      ]],
      ['mode', 'talk'],
      ['rep', "I've opened a dispute and issued a provisional credit of $214. A new card is on its way."],
      ['agent', 'Thank you. Please email the case number to Alex.'],
      ['rep', 'Done. Case HB-77120.', 'Done. Case H B 7 7 1 2 0.'],
      ['result', { title: 'Charge disputed', big: '+$214 credited', list: ['Provisional credit posted today', 'New card arriving in 3 days', 'Case HB-77120'] }]
    ]
  }
};

const phone = $('phone');
const phoneScene = $('phoneScene');
const callName = $('callName');
const phoneCopy = $('phoneCopy');
const callSpeaker = $('callSpeaker');
const callLine = $('callLine');
const callRequest = $('callRequest');
const callChoices = $('callChoices');
const transcript = $('transcript');
const samples = document.querySelectorAll('[data-sample]');
const scenarioOrder = [...samples].map(button => button.dataset.sample);
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const marks = Array.from(document.querySelectorAll('.wordmark-icon'), svg => ({
  svg,
  eyes: svg.querySelector('.wordmark-eyes')
}));
let logoFrame = 0;
let cursor;
function resetLogoEyes() {
  cancelAnimationFrame(logoFrame);
  logoFrame = 0;
  cursor = null;
  marks.forEach(({ eyes }) => eyes.style.removeProperty('transform'));
}
window.addEventListener('pointermove', event => {
  if (reduced.matches || event.pointerType === 'touch') return;
  cursor = { x: event.clientX, y: event.clientY };
  if (logoFrame) return;
  logoFrame = requestAnimationFrame(() => {
    logoFrame = 0;
    const positions = marks.map(({ svg }) => svg.getBoundingClientRect());
    marks.forEach(({ eyes }, index) => {
      const { left, top, width, height } = positions[index];
      const dx = cursor.x - left - width / 2;
      const dy = cursor.y - top - height / 2;
      const distance = Math.max(32, Math.hypot(dx, dy));
      eyes.style.transform = `translate(${3.5 * dx / distance}px, ${3.5 * dy / distance}px)`;
    });
  });
}, { passive: true });
document.documentElement.addEventListener('pointerleave', resetLogoEyes);
window.addEventListener('blur', resetLogoEyes);
reduced.addEventListener('change', resetLogoEyes);

const heroMascot = createMascot($('mascotHost'), { mode: 'wait', lookX: -.5, lookY: .2 });
const setupMascot = createMascot($('setupMascot'), { mode: 'idle', lookX: .4, seed: 109 });
heroMascot.setTracking(false);
setupMascot.setTracking(false);

const visibleMascots = new Set();
let frameId = 0;
let lastFrame;
function drawMascots(now) {
  const elapsed = lastFrame === undefined ? 0 : (now - lastFrame) / 1000;
  lastFrame = now;
  visibleMascots.forEach(mascot => mascot.tick(elapsed));
  frameId = requestAnimationFrame(drawMascots);
}
function syncMotion() {
  if (!reduced.matches && !document.hidden && visibleMascots.size) {
    if (!frameId) frameId = requestAnimationFrame(drawMascots);
    return;
  }
  cancelAnimationFrame(frameId);
  frameId = 0;
  lastFrame = undefined;
  if (reduced.matches) {
    heroMascot.drawStill();
    setupMascot.drawStill();
  }
}
const mascots = new Map([[heroMascot.svg.parentElement, heroMascot], [setupMascot.svg.parentElement, setupMascot]]);
const observer = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    const mascot = mascots.get(entry.target);
    if (entry.isIntersecting) visibleMascots.add(mascot);
    else visibleMascots.delete(mascot);
  });
  syncMotion();
});
mascots.forEach((_, host) => observer.observe(host));
reduced.addEventListener('change', syncMotion);
document.addEventListener('visibilitychange', syncMotion);
syncMotion();

let current;
const stopped = Symbol('stopped');

const cardSwaps = new Map();
const swapEasing = getComputedStyle(document.documentElement).getPropertyValue('--ease-out').trim();
reduced.addEventListener('change', () => {
  cardSwaps.forEach(cancel => cancel());
});

function swapCard(content, update, distance, axis = 'Y') {
  const interrupt = cardSwaps.get(content);
  const visibleStyle = interrupt && getComputedStyle(content);
  const from = {
    opacity: visibleStyle ? Number(visibleStyle.opacity) : 1,
    transform: visibleStyle ? visibleStyle.transform : 'none'
  };
  interrupt?.();

  // Keep the outgoing copy decorative while the live text updates immediately.
  const outgoing = content.cloneNode(true);
  outgoing.removeAttribute('id');
  outgoing.querySelectorAll('[id], [aria-live]').forEach(element => {
    element.removeAttribute('id');
    element.removeAttribute('aria-live');
  });
  outgoing.setAttribute('aria-hidden', 'true');
  outgoing.inert = true;
  outgoing.classList.add('card-swap-outgoing');
  content.after(outgoing);
  update();

  const shift = reduced.matches ? 0 : distance;
  const duration = reduced.matches ? 100 : axis === 'X' ? 260 : 210;
  const enter = content.animate([
    { opacity: .25, transform: `translate${axis}(${shift}px)` },
    { opacity: 1, transform: 'none' }
  ], { duration, easing: swapEasing });
  const exit = outgoing.animate([
    from,
    { opacity: 0, transform: `translate${axis}(${-shift / 2}px)` }
  ], { duration: reduced.matches ? 100 : Math.round(duration * .6), easing: swapEasing, fill: 'forwards' });

  const cleanup = () => {
    enter.onfinish = null;
    enter.cancel();
    exit.cancel();
    outgoing.remove();
    cardSwaps.delete(content);
  };
  cardSwaps.set(content, cleanup);
  enter.onfinish = cleanup;
}

function setStatus(state, label) {
  phone.dataset.state = state;
  $('callStatus').textContent = label;
  $('callActionLabel').textContent = state === 'done' || state === 'ended' ? 'Replay' : 'End call';
}
function setMascot(mode, eye = null) {
  heroMascot.setMode(mode);
  heroMascot.setEye(eye);
  if (reduced.matches) heroMascot.drawStill();
}
function addLine(who, text) {
  const showLine = () => {
    callSpeaker.textContent = who;
    callLine.textContent = text;
  };
  if (cardSwaps.has(phoneScene)) showLine();
  else swapCard(phoneCopy, showLine, 5);
  const item = document.createElement('li');
  const label = document.createElement('strong');
  label.textContent = who;
  item.append(label, text);
  const nearBottom = transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 32;
  transcript.append(item);
  if (nearBottom) transcript.scrollTop = transcript.scrollHeight;
}
function updateTime(call) {
  if (!call.running) return;
  $('callTime').textContent = formatTime(call.offset + (performance.now() - call.started) / 1000);
}
function stopAudio() {
  Sound.hush();
  Sound.stopHold(.1);
}
function stopCall(call) {
  updateTime(call);
  call.running = false;
  clearInterval(call.clock);
  call.cancelChoice?.();
  callChoices.hidden = true;
  stopAudio();
}

function choose(text, options, recommended, call) {
  return new Promise(resolve => {
    addLine('Calleb needs your input', text);
    callChoices.replaceChildren();
    callChoices.hidden = false;
    call.cancelChoice = () => resolve(null);
    options.forEach((label, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      if (index === recommended) button.className = 'choice-recommended';
      button.addEventListener('click', () => {
        $('callAction').focus({ preventScroll: true });
        resolve(index);
      }, { once: true });
      callChoices.append(button);
    });
    Sound.chime();
  });
}

async function runSteps(steps, call) {
  const { scenario } = call;
  for (const [index, [type, a, b, c, d]] of steps.entries()) {
    if (current !== call || !call.running) throw stopped;
    if (!scenario.custom) Sound.prepareDemo(steps, index, scenario.rep);
    switch (type) {
      case 'status':
        setStatus(a, b);
        break;
      case 'mode':
        setMascot(a);
        break;
      case 'sys':
        addLine('Call', a);
        await wait(750);
        break;
      case 'ivr':
      case 'rep':
      case 'agent': {
        const who = type === 'agent' ? 'Calleb' : type === 'rep' ? scenario.rep : 'Phone menu';
        setMascot(type === 'agent' ? 'talk' : 'wait');
        addLine(who, a);
        if (Sound.isOn() && !scenario.custom) {
          await Sound.sayDemo(b || a, type, scenario.rep);
        } else await wait(Math.max(700, Math.min(3600, a.length * 24)));
        break;
      }
      case 'key':
      case 'keys':
        addLine('Calleb', type === 'key' ? `Pressed ${a} · ${b}` : `Entered ${a.length} digits · ${b}`);
        for (const digit of a) {
          if (current !== call || !call.running) throw stopped;
          Sound.dtmf(digit);
          await wait(180);
        }
        await wait(450);
        break;
      case 'hold':
        addLine('Phone menu', 'Waiting for a representative.');
        Sound.startHold(.3);
        await wait(1900);
        if (current !== call || !call.running) throw stopped;
        Sound.stopHold(.2);
        call.offset += a * 60;
        updateTime(call);
        break;
      case 'youjoin':
        addLine('Call', `You joined for ${a} seconds.`);
        break;
      case 'you-line':
        addLine('Call', a);
        await wait(750);
        break;
      case 'ask': {
        setStatus('you', 'Needs your OK');
        setMascot('think');
        const choice = await choose(a, b, c, call);
        if (choice === null || current !== call || !call.running) throw stopped;
        call.cancelChoice = null;
        callChoices.hidden = true;
        setStatus('talk', 'Connected');
        addLine('You', b[choice]);
        if (!Sound.isOn()) await wait(750);
        await runSteps(d[choice], call);
        break;
      }
      case 'result':
        stopCall(call);
        setStatus('done', scenario.custom ? 'Preview complete' : 'Call complete');
        setMascot('done', '^');
        addLine(a.title, [a.big, ...a.list].filter(Boolean).join('\n'));
        Sound.chime();
        break;
    }
  }
}

async function startCall(scenario, key) {
  const previous = current;
  const call = { scenario, key, running: true, started: performance.now(), offset: 0 };
  const resetPhone = () => {
    if (previous) stopCall(previous);
    current = call;
    callName.textContent = scenario.co;
    $('callNumber').textContent = scenario.num;
    transcript.replaceChildren();
    callChoices.replaceChildren();
    $('callTime').textContent = '00:00';
    setStatus('dial', 'Dialing');
  };
  if (previous && previous.scenario !== scenario) {
    cardSwaps.get(phoneCopy)?.();
    const from = previous.key ? scenarioOrder.indexOf(previous.key) : scenarioOrder.length;
    const to = key ? scenarioOrder.indexOf(key) : scenarioOrder.length;
    swapCard(phoneScene, resetPhone, to < from ? -64 : 64, 'X');
  } else {
    resetPhone();
  }
  if (callRequest.textContent !== scenario.ask) {
    swapCard(callRequest, () => { callRequest.textContent = scenario.ask; }, 8);
  }
  samples.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.sample === key)));
  setMascot('wait');
  call.clock = setInterval(() => updateTime(call), 500);
  try {
    await runSteps(scenario.steps, call);
  } catch (error) {
    if (error === stopped) return;
    if (current === call) {
      stopCall(call);
      setStatus('ended', 'Preview interrupted');
      setMascot('idle');
      addLine('Call', 'Replay to try again.');
    }
    console.error(error);
  }
}

$('soundBtn').addEventListener('click', () => {
  const on = !Sound.isOn();
  Sound.setOn(on);
  $('soundBtn').setAttribute('aria-pressed', String(on));
  if (on && current?.running && phone.dataset.state === 'hold') Sound.startHold(.3);
});
$('callAction').addEventListener('click', () => {
  if (!current.running) {
    startCall(current.scenario, current.key);
    return;
  }
  stopCall(current);
  setStatus('ended', 'Call ended');
  setMascot('idle');
  addLine('Call', 'You ended the simulation.');
});
samples.forEach(button => button.addEventListener('click', () => startCall(SC[button.dataset.sample], button.dataset.sample)));

const destinationInput = $('destination');
const contextInput = $('context');
[destinationInput, contextInput].forEach(input => input.addEventListener('input', () => input.setCustomValidity('')));
$('callForm').addEventListener('submit', event => {
  event.preventDefault();
  const destination = destinationInput.value.trim();
  const digits = destination.replace(/\D/g, '');
  const context = contextInput.value.trim();
  const validNumber = /^\+?[\d(). -]+$/.test(destination) && digits.length >= 7 && digits.length <= 15;
  destinationInput.setCustomValidity(validNumber ? '' : 'Enter a phone number with 7 to 15 digits.');
  contextInput.setCustomValidity(context ? '' : 'Describe what you want Calleb to do on the call.');
  if (!event.currentTarget.reportValidity()) return;

  document.dispatchEvent(new CustomEvent('calleb:setup', {detail:{number:destination, goal:context}}));
});

document.addEventListener('calleb:viewchange', ({detail}) => {
  if (detail !== 'call') return;
  Sound.setOn(false);
  $('soundBtn').setAttribute('aria-pressed', 'false');
});

startCall(SC.cancel, 'cancel');
})();
