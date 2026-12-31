'use strict';
/* Maestro — desk layout kept on the homelab (/api/layout), one per screen class
   ('desktop' shared between PCs, 'phone'). Loaded before app.js: reads the server layout
   (it is authoritative), otherwise takes the browser's one (migration, or offline fallback), then starts
   app.js. Batched sends (debounce) with `base` (the "at" of the layout the tab started from): refused
   (409) if another tab has written since; app.js then re-reads the layout (reload) or forces
   the send if the Director is using this tab.
   Read-only mode (?readonly=1, docs/desk-layout.md): for tests, measures and screenshots on a real desk; no layout
   send, and every request other than GET/HEAD to the desk is answered 403 here without leaving the browser. */
(function () {
  const PHONE_MQ = '(max-width: 760px), (pointer: coarse) and (max-height: 520px)';
  const LOCAL_KEY = { desktop: 'maestro-layout-v1', phone: 'maestro-layout-phone-v1' };
  const DEBOUNCE = 1500, BOOT_TIMEOUT = 3000;

  function screenClass(mq) { return (mq || matchMedia(PHONE_MQ)).matches ? 'phone' : 'desktop'; }
  function readLocal(cls, store) {
    const keys = cls === 'phone' ? [LOCAL_KEY.phone, LOCAL_KEY.desktop] : [LOCAL_KEY.desktop]; // phone: the old single key
    for (const k of keys) {
      try { const v = JSON.parse(store.getItem(k) || 'null'); if (v && typeof v === 'object' && !Array.isArray(v)) return v; } catch (e) { /* illisible */ }
    }
    return null;
  }
  // server: response of GET /api/layout ({layout, at}) or null (unreachable); local: browser layout
  // → {layout, source: 'server' | 'migration' | 'local' | 'empty', push: send to the server right away}
  function choose(server, local) {
    if (server && server.layout && typeof server.layout === 'object') return { layout: server.layout, source: 'server', push: false };
    if (server) return local ? { layout: local, source: 'migration', push: true } : { layout: {}, source: 'empty', push: false };
    return { layout: local || {}, source: local ? 'local' : 'empty', push: false };
  }
  // View (translation x, y in screen px, zoom z) saved on a screen old {w, h}, opened on a screen
  // now {w, h}: the same area of the map stays fully visible and centered (zoom adjusted, bounded).
  function adaptView(v, old, now, zmin, zmax) {
    if (!v || !old || !now || !old.w || !old.h || !now.w || !now.h) return v;
    if (Math.abs(old.w - now.w) < 2 && Math.abs(old.h - now.h) < 2) return v;
    const rx = -v.x / v.z, ry = -v.y / v.z, rw = old.w / v.z, rh = old.h / v.z;
    const z = Math.min(zmax, Math.max(zmin, v.z * Math.min(now.w / old.w, now.h / old.h)));
    return { x: now.w / 2 - (rx + rw / 2) * z, y: now.h / 2 - (ry + rh / 2) * z, z };
  }

  // Interface scale outside the map (HUD, tooltips, menus, toasts, banners, dialogs): it does not follow the
  // map zoom. adaptView shrinks the view on a window smaller in CSS px (small screen, Windows scaling,
  // browser zoom); the interface keeps the same share of the window as at UI_REF (≈ 1080p maximized at 100 %), never
  // enlarged, never below max(0.6; 0.85 / dpr) to stay readable. Phone: 1. Set in --ui-k: CSS zoom of everything
  // outside #world (common rule in app.css); positions set in JS: uiK().
  const UI_REF = { w: 1800, h: 940 };
  const uiFloor = (dpr) => Math.max(0.6, Math.min(1, 0.85 / (dpr || 1)));
  function uiScale(w, h, dpr, phone) {
    if (phone || !w || !h) return 1;
    return Math.round(Math.max(uiFloor(dpr), Math.min(1, w / UI_REF.w, h / UI_REF.h)) * 100) / 100;
  }
  // Bubble or list outside the map but opened from a map object (task bubble of a PC card, "Pending",
  // "Copied", "Ask…"): at the size of that object (map zoom z), never larger than the rest of
  // the interface (k), never below the readability floor. Without this, reduced map (adaptView, zoom out) = bubble
  // 1.5 to 2 × bigger than the card it comes from.
  function anchorScale(z, k, dpr) {
    if (!(z > 0)) return k;
    return Math.round(Math.min(k, Math.max(Math.min(k, uiFloor(dpr)), z)) * 100) / 100;
  }
  let uiK = 1;
  function applyUiScale() { // `uiscale`: for what measured itself at the former scale (horloge.js)
    const was = uiK;
    uiK = uiScale(innerWidth, innerHeight, window.devicePixelRatio, screenClass() === 'phone');
    document.documentElement.style.setProperty('--ui-k', uiK);
    if (uiK !== was) dispatchEvent(new Event('uiscale'));
  }

  // Send to the server: batched, skipped if nothing changed since the last successful send (or the read).
  // opts.base: "at" of the layout read at startup (null: new browser, migration, offline →
  // last write wins until the first successful send). 409 (another tab wrote since): no more
  // sends (stale) until force(); onConflict(at) warns app.js. stop(): nothing goes out anymore (reload).
  // ?readonly=1 (or any value but 0 / false) in the address
  function readonlyFrom(search) {
    try { const v = new URLSearchParams(search || '').get('readonly'); return v != null && v !== '0' && v !== 'false'; } catch (e) { return false; }
  }
  // fetch for the read-only mode: GET / HEAD and other origins go through; any other method to the desk's origin
  // gets a local 403 {ok: false, readonly: true, error} (nothing reaches the host: layout, boxes, post-its, desk acks...)
  function readonlyFetch(fetchFn, origin, error) {
    return (input, init) => {
      const req = typeof Request === 'function' && input instanceof Request ? input : null;
      const method = String(init?.method || req?.method || 'GET').toUpperCase();
      let same = true;
      try { same = new URL(req ? req.url : String(input), origin).origin === new URL(origin).origin; } catch (e) { /* relative: same origin */ }
      if (method === 'GET' || method === 'HEAD' || !same) return fetchFn(input, init);
      return Promise.resolve(new Response(JSON.stringify({ ok: false, readonly: true, error: error || 'read-only' }),
        { status: 403, headers: { 'Content-Type': 'application/json' } }));
    };
  }

  function makeSync(cls, opts) {
    const o = Object.assign({ fetch: (...a) => fetch(...a), delay: DEBOUNCE, setTimeout: (f, d) => setTimeout(f, d), clearTimeout: (t) => clearTimeout(t) }, opts || {});
    let timer = 0, pending = null, last = null, sending = false, base = o.base || null, stale = false, forcing = false, stopped = false;
    const api = {
      onConflict: null,
      baseline(json) { last = json; },
      queue(json) { pending = json; if (json === last || stale || stopped || o.readonly) return; o.clearTimeout(timer); timer = o.setTimeout(send, o.delay); },
      flush() { return send(true); },
      force() { if (stopped) return Promise.resolve(); stale = false; forcing = true; return send(); },
      stop() { stopped = true; o.clearTimeout(timer); timer = 0; },
      get pending() { return !o.readonly && pending !== null && pending !== last; },
      get base() { return base; },
      get busy() { return sending; },
      get stale() { return stale; },
    };
    async function send(keepalive) {
      o.clearTimeout(timer); timer = 0;
      if (pending == null || pending === last || sending || stale || stopped || o.readonly) return;
      const body = pending, force = forcing; sending = true;
      let conflict;
      try {
        const head = `{"c":${JSON.stringify(cls)},"base":${JSON.stringify(base)}${force ? ',"force":true' : ''},"layout":`;
        const r = await o.fetch('/api/layout', { method: 'POST', keepalive: !!keepalive && body.length < 60000,
          headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: head + body + '}' });
        const j = typeof r.json === 'function' ? await r.json().catch(() => null) : null;
        if (r.ok) { last = body; forcing = false; if (j?.at) base = j.at; }
        else if (r.status === 409) { stale = true; forcing = false; conflict = { at: j?.at || null }; }
      } catch (e) { /* offline: the browser keeps its copy, new attempt at the next change */ }
      finally { sending = false; if (pending !== last && !timer && !keepalive && !stale && !stopped) timer = o.setTimeout(send, o.delay * 4); }
      if (conflict && !stopped && typeof api.onConflict === 'function') api.onConflict(conflict.at);
    }
    return api;
  }

  const api = { PHONE_MQ, LOCAL_KEY, UI_REF, screenClass, readLocal, choose, adaptView, uiScale, uiFloor, anchorScale, uiK: () => uiK, makeSync, readonlyFrom, readonlyFetch, readonly: false };
  window.MaestroLayout = api;
  if (!document.currentScript || document.currentScript.dataset.boot !== '1') return; // tests : fonctions seules

  // Read-only mode: set before anything else can send (app.js wraps this fetch), badge in a corner
  api.readonly = readonlyFrom(location.search);
  if (api.readonly) {
    const tr = typeof i18n === 'object';
    window.fetch = readonlyFetch(window.fetch.bind(window), location.origin, tr ? i18n.t('ui.lecture_seule_refus') : 'read-only');
    document.documentElement.classList.add('readonly');
    const b = Object.assign(document.createElement('div'), { className: 'ro-badge', textContent: tr ? i18n.t('ui.lecture_seule') : 'Read only' });
    b.title = tr ? i18n.t('ui.lecture_seule_detail') : '';
    document.body.appendChild(b);
  }

  // Interface scaled from load, redone at each window change (browser zoom, other screen: resize)
  applyUiScale();
  addEventListener('resize', applyUiScale);

  // Startup: server layout (≤ 3 s), then app.js
  // Modules (docs/modules.md#desk-side): /api/modules read at the same time; the CSS of the loaded ones is linked here
  // (after app.css), their scripts are run by app.js. Unread (old desk, timeout): app.js asks again.
  const cls = screenClass();
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), BOOT_TIMEOUT);
  const json = (url) => fetch(url, { cache: 'no-store', signal: ctl.signal }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  Promise.all([json('/api/layout?c=' + cls), json('/api/modules')])
    .then(([server, mods]) => {
      clearTimeout(t);
      api.modules = Array.isArray(mods?.modules) ? mods.modules : null;
      for (const m of api.modules || []) {
        if (!m.enabled || !m.loaded) continue;
        for (const href of m.css || []) document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href }));
      }
      const local = readLocal(cls, localStorage);
      api.boot = Object.assign({ cls, at: server?.at || null }, choose(server, local));
      api.sync = makeSync(cls, { base: api.boot.source === 'server' ? api.boot.at : null, readonly: api.readonly });
      const s = document.createElement('script');
      s.src = '/app.js';
      document.body.appendChild(s);
    });
})();
