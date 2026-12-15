/* Keep both app views mounted so a running simulation survives navigation. */
(() => {
'use strict';

const landing = document.getElementById('landingView');
const workspace = document.getElementById('callView');
const workspaceNav = document.getElementById('workspaceNav');
const tryCall = document.getElementById('tryCall');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
let currentView;
let overviewScroll = 0;
let routeVersion = 0;
let transition;
let fallbackAnimation;

function updateView(nextView, { focus, restore }) {
  const inCall = nextView === 'call';
  if (inCall && currentView === 'overview') overviewScroll = window.scrollY;
  currentView = nextView;
  landing.hidden = inCall;
  workspace.hidden = !inCall;
  workspaceNav.hidden = !inCall;
  tryCall.hidden = inCall;
  document.title = inCall ? 'Calleb — Call room' : 'Calleb — Phone calls, handled.';

  document.dispatchEvent(new CustomEvent('calleb:viewchange', {detail:nextView}));
  if (!focus) return;
  const anchor = !inCall && document.getElementById(location.hash.slice(1));
  if (anchor && anchor !== document.body) anchor.scrollIntoView();
  else window.scrollTo(0, !inCall && restore ? overviewScroll : 0);

  const heading = inCall
    ? workspace.querySelector('h1')
    : anchor?.querySelector('h1, h2') || document.getElementById('headline');
  if (heading) {
    heading.tabIndex = -1;
    heading.focus({preventScroll:true});
  }
}

// #call is the call room; #call/live/<id> and #call/test/<id> reopen a running call after a reload.
const isCallHash = hash => hash === '#call' || hash.startsWith('#call/');

function syncView(options = {focus:true, restore:false}) {
  const nextView = isCallHash(location.hash) ? 'call' : 'overview';
  if (currentView === nextView && !transition) return;

  const version = ++routeVersion;
  transition?.skipTransition();
  fallbackAnimation?.cancel();
  transition = null;
  const update = () => {
    if (version === routeVersion && currentView !== nextView) updateView(nextView, options);
  };
  if (!currentView) {
    update();
    return;
  }
  if (!document.startViewTransition) {
    update();
    const visibleView = nextView === 'call' ? workspace : landing;
    fallbackAnimation = visibleView.animate([
      {opacity:.55, transform:reduced.matches ? 'none' : 'translateY(8px)'},
      {opacity:1, transform:'none'}
    ], {duration:reduced.matches ? 100 : 240, easing:'cubic-bezier(.23,1,.32,1)'});
    return;
  }

  const active = document.startViewTransition(update);
  transition = active;
  active.finished.catch(() => {}).then(() => {
    if (transition === active) transition = null;
  });
}

function navigate(hash) {
  if (location.hash !== hash) history.pushState(null, '', hash);
  syncView();
}

document.addEventListener('click', event => {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
  const link = event.target.closest('a[href^="#"]');
  if (!link) return;
  const hash = link.getAttribute('href');
  if (!isCallHash(hash) && currentView !== 'call') return;
  event.preventDefault();
  navigate(hash);
});
document.addEventListener('calleb:setup', () => navigate('#call'));
window.addEventListener('hashchange', () => syncView({focus:true, restore:true}));
if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
syncView({focus:isCallHash(location.hash), restore:false});
})();
