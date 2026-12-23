'use strict';
// Companion of the module screen (still.md): runs in the page of the remote-screen tool, not in the desk. When the desk
// pauses that screen, it asks this script for the picture shown, keeps it in its own memory, then closes the stream.
// <script src="desk-still.js" data-desk="https://desk.example.com"></script>, added to the page by still_install.py.
// It talks to that exact origin, in the parent window only; without a valid data-desk it does nothing.
(() => {
  const given = document.currentScript?.dataset.desk || '';
  let desk = '';
  try {
    const u = new URL(given);
    if (u.origin === given && (u.protocol === 'https:' || (u.protocol === 'http:' && ['localhost', '127.0.0.1'].includes(u.hostname)))) desk = given;
  } catch (e) { /* refused below */ }
  if (!desk) { console.warn('desk-still: data-desk must be the exact origin of the desk'); return; }
  if (window.parent === window) return; // page opened by itself

  const SIDE = 3840, PIXELS = 3840 * 2400; // same limits in screen.js (goodImage)
  const RETRY_MS = 250, LIVE_MS = 60000; // a canvas read between two draws may be blank: tried again; watch for the first picture
  const post = (data, transfer) => window.parent.postMessage(data, desk, transfer);
  // Next drawing of the page, or 50 ms: no animation frame in a hidden tab nor out of view
  const next = (fn) => { let on = true; const go = () => { if (on) { on = false; fn(); } }; requestAnimationFrame(go); setTimeout(go, 50); };

  // The stream = the largest video or canvas that has a picture
  function source() {
    let best = null, area = 0;
    for (const el of document.querySelectorAll('video, canvas')) {
      const video = el.localName === 'video', w = video ? el.videoWidth : el.width, h = video ? el.videoHeight : el.height;
      if ((!video || el.readyState >= 2) && w * h > area) { area = w * h; best = { el, video, w, h }; }
    }
    return best;
  }
  let small = null;
  function look(s) { // 'blank' = nothing drawn (transparent), 'dark' = black everywhere, 'ok'
    small ||= new OffscreenCanvas(32, 32).getContext('2d', { willReadFrequently: true });
    small.clearRect(0, 0, 32, 32); small.drawImage(s.el, 0, 0, 32, 32);
    const d = small.getImageData(0, 0, 32, 32).data;
    let drawn = false;
    for (let i = 0; i < d.length; i += 4) { if (d[i] || d[i + 1] || d[i + 2]) return 'ok'; drawn ||= d[i + 3] > 0; }
    return drawn ? 'dark' : 'blank';
  }
  function copy(s) {
    const k = Math.min(1, SIDE / Math.max(s.w, s.h), Math.sqrt(PIXELS / (s.w * s.h)));
    const c = new OffscreenCanvas(Math.max(1, Math.floor(s.w * k)), Math.max(1, Math.floor(s.h * k)));
    c.getContext('2d').drawImage(s.el, 0, 0, c.width, c.height);
    return c.transferToImageBitmap();
  }

  function grab(requestId, until) {
    let image = null;
    try {
      const s = source(), seen = s && look(s), last = Date.now() >= until;
      if (s && !last && (seen === 'blank' || (seen === 'dark' && !s.video))) { next(() => grab(requestId, until)); return; }
      if (s && seen !== 'blank') image = copy(s);
    } catch (e) { /* picture that cannot be read: none */ }
    post({ type: 'DESK_STILL_IMAGE', requestId, image }, image ? [image] : []);
  }
  addEventListener('message', (e) => {
    if (e.source !== window.parent || e.origin !== desk || e.data?.type !== 'DESK_STILL_GRAB' || typeof e.data.requestId !== 'string') return;
    grab(e.data.requestId, Date.now() + RETRY_MS);
  });

  post({ type: 'DESK_STILL_READY' });
  // First picture of the stream: the desk takes the still of the pause away
  const end = Date.now() + LIVE_MS;
  (function watch() {
    let live = false;
    try { const s = source(); live = !!s && look(s) !== 'blank'; } catch (e) { return; }
    if (live) next(() => post({ type: 'DESK_STILL_LIVE' })); // once it is on the screen
    else if (Date.now() < end) setTimeout(() => next(watch), 60);
  })();
})();
