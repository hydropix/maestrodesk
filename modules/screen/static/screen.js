'use strict';
// Module screen (README.md): "Screen" on the first line of the card of a PC opens a card (window) of the desk that shows the
// page of its screen (screen_urls) in a frame. Never a tab nor a separate window: what stops it is said in one sentence; a
// sign-in the frame cannot show takes the place of the desk, on a click (signIn).
// Addresses are checked by web.py; the core builds the button.
Maestro.modules.define('screen', (desk) => {
  const { t, esc } = desk, PFX = 'screen:';
  const opts = { foldMs: 30000, blankMs: 1500, exitMs: 5000, askMs: 3000 }; // out of sight this long: stream cut; longest wait for the page to leave its frame; text of the exit button shown; longest wait for the PC of this browser
  // No top navigation, popup, dialog nor download for the framed page; allow-same-origin = its own origin, never the
  // desk's (refused by web.py and by where()). No microphone, camera nor clipboard.
  const SANDBOX = 'allow-scripts allow-same-origin allow-forms allow-pointer-lock';
  // No full screen by the page itself: it could not be left with the button of the desk, which does it instead (message below).
  const ALLOW = 'local-network; autoplay';
  const recs = new Map(); // window id -> {id, machine, el, body, exit, frame, origin, url, keys, away (out of sight since, 0 = in sight), back (checks in sight again), cut, blocked, loaded, wait (start asked, not possible yet)}

  const hrefOf = (name) => (Object.hasOwn(desk.D?.screen_urls || {}, name) ? desk.D.screen_urls[name] : '');
  const originOf = (u) => { try { return new URL(u).origin; } catch (e) { return ''; } };
  const refusedOf = (name) => (Object.hasOwn(desk.D?.screen_refused || {}, name) ? desk.D.screen_refused[name] : '');
  const listed = (name) => !!hrefOf(name);
  // ---------- PC of this browser ----------
  // Its own screen must not open here: the picture would film itself in a loop. The server knows the PC by its address or,
  // behind a tunnel, by its place and the graphics card below (web.py, machine_here). '' = not known: nothing is blocked.
  let mine = '', asked = false; // asked: answer received, or waited for long enough
  const self = (name) => !!mine && name === mine;
  const gpu = (() => {
    try {
      const gl = document.createElement('canvas').getContext('webgl', { powerPreference: 'high-performance' });
      const x = gl.getExtension('WEBGL_debug_renderer_info'), name = String(x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : '');
      gl.getExtension('WEBGL_lose_context')?.loseContext();
      return name;
    } catch (e) { return ''; }
  })();
  async function ask() {
    let ok = false;
    try {
      const a = await fetch(`${desk.api}/here?gpu=${encodeURIComponent(gpu)}`, { cache: 'no-store' });
      if (a.ok) { mine = String((await a.json()).machine || ''); ok = true; }
    } catch (e) { /* desk unreachable: asked again */ }
    if (mine) { check(); desk.cardsChanged(); } else setTimeout(ask, ok ? 300000 : 15000); // PC not read yet, other network...
  }
  const answer = Promise.race([ask(), new Promise((done) => setTimeout(done, opts.askMs))]).then(() => { asked = true; });

  // What stops this machine's screen from showing here: '' = nothing, else the reason (WHY)
  const where = (name) => (self(name) ? 'self' : !listed(name) ? 'unset' : desk.isPhone() ? 'phone' : refusedOf(name)
    || (originOf(hrefOf(name)) === location.origin ? 'address' : location.origin !== originOf(desk.D?.public_url) ? 'home' : ''));
  const WHY = { self: 'ui.ecran_ce_pc', unset: 'ui.ecran_plus_reglee', phone: 'ui.ecran_telephone', home: 'ui.ecran_autre_adresse', public_url: 'ui.ecran_sans_public_url', address: 'ui.ecran_adresse_refusee' };
  const whyText = (why) => t(WHY[why] || WHY.unset, (desk.D?.public_url || '').replace(/^https?:\/\//, '').replace(/\/.*$/, ''));

  // ---------- frame ----------
  function start(r) {
    r.wait = false;
    if (r.frame || !desk.D || paused(r.id) || where(r.machine)) return;
    // Never loaded, even for an instant, on its own PC; never two connections: the frame before has left first
    const first = asked ? leaving.get(r.id) : answer;
    if (first) { r.wait = true; first.then(() => { if (r.wait && recs.get(r.id) === r) { start(r); draw(r); } }); draw(r); return; }
    Object.assign(r, { away: 0, back: 0, url: hrefOf(r.machine), origin: originOf(hrefOf(r.machine)), cut: false, blocked: false, loaded: false, keys: undefined });
    const f = r.frame = Object.assign(document.createElement('iframe'), { className: 'win-frame', title: t('ui.ecran_de_0', nameOf(r.machine)), referrerPolicy: 'no-referrer' });
    f.setAttribute('sandbox', SANDBOX); f.setAttribute('allow', ALLOW);
    f.addEventListener('load', () => { if (r.frame === f) frameLoaded(r); });
    f.src = r.url;
    r.body.appendChild(f);
    watch(); draw(r);
  }
  // A frame removed at once does not let its page close the stream (no beforeunload): it is emptied first, then removed.
  // location.replace: no entry in the history of the desk. Promise: the frame is gone.
  const leaving = new Map(); // window id -> promise of stop, until its frame is gone
  function stop(r) {
    const f = r.frame; if (!f) return leaving.get(r.id) || Promise.resolve();
    r.frame = null;
    if (document.fullscreenElement === r.body) document.exitFullscreen().catch(() => {});
    Object.assign(f.style, { visibility: 'hidden', position: 'absolute' }); // out of the way of a frame opened meanwhile
    draw(r); watch();
    const gone = new Promise((done) => {
      const end = () => { clearTimeout(tm); f.remove(); done(); };
      const tm = setTimeout(end, opts.blankMs);
      f.addEventListener('load', end, { once: true });
      try { f.contentWindow.location.replace('about:blank'); } catch (e) { end(); }
    });
    leaving.set(r.id, gone);
    gone.then(() => { if (leaving.get(r.id) === gone) leaving.delete(r.id); });
    return gone;
  }

  // ---------- pause ----------
  // Asked by hand: stream closed like at the closing of the card, which stays in its place. Kept with the layout (desk.keepFor)
  // for this window id: card folded, filed in a box, desk reloaded. start() refuses a paused card, whoever calls it.
  const paused = (id) => !!desk.keptOf(id, 'paused');
  const running = (r) => !!(r.frame || r.cut || r.wait); // shows, or will by itself
  function pause(r) {
    desk.keepFor(r.id, 'paused', true);
    Object.assign(r, { cut: false, wait: false, blocked: false, back: 0 });
    stop(r); draw(r); watch();
  }
  function resume(r) {
    desk.keepFor(r.id, 'paused', false);
    if (desk.wins[r.id]?.min) { r.cut = true; watch(); } else start(r); // folded: starts once unfolded
    draw(r);
  }
  const HOLD = { true: ['ui.ecran_pause', 'M9 6v12M15 6v12'], false: ['ui.ecran_reprise', 'M8 5.5v13l10-6.5z'] };

  // ---------- out of sight ----------
  // A frame nobody can see believes it is still visible and goes on streaming: cut after foldMs, started again on return.
  // Out of sight: card folded, tab hidden, card out of the view, hidden by another element in full screen, or drawn as a
  // thumbnail at the far zoom level (LOD_PX: width on the screen). Never the screen in full screen while its tab shows.
  const LOD_PX = 320, view = document.getElementById('vp');
  function unseen(r) {
    if (document.hidden) return true;
    const fs = document.fullscreenElement;
    if (fs && fs === r.body) return false;
    if (desk.wins[r.id]?.min || (fs && !fs.contains(r.el))) return true;
    const a = r.el.getBoundingClientRect(), v = view.getBoundingClientRect();
    return a.right <= v.left || a.left >= v.right || a.bottom <= v.top || a.top >= v.bottom
      || (desk.world.classList.contains('lod-2') && a.width < LOD_PX);
  }
  function sightSeen() {
    for (const r of recs.values()) {
      if (!r.frame && !r.cut) continue;
      if (unseen(r)) {
        r.back = 0; r.away ||= Date.now();
        if (r.frame && Date.now() - r.away >= opts.foldMs) { r.cut = true; stop(r); }
      } else {
        r.away = 0;
        if (r.cut && ++r.back > 1) start(r); // seen twice in a row: not for a card the view only passes over
      }
    }
  }

  // ---------- window ----------
  const nameOf = (name) => desk.placeOf(name) || name;
  const titleOf = (name, kept) => (desk.D || !kept ? t('ui.ecran_de_0', nameOf(name)) : kept);
  function build(id, machine, restore) {
    const old = desk.wins[id], w = old?.w || 1120, h = old?.h || 720;
    const title = titleOf(machine, old?.name); // desk just loaded: PCs not read yet, the name of last time
    desk.wins[id] = { type: 'screen', machine, name: title, w, h, min: old?.min || undefined };
    const el = document.createElement('section');
    el.className = 'dev obj win scr-win';
    el.setAttribute('aria-label', title);
    el.style.width = w + 'px'; el.style.height = h + 'px';
    const close = esc(t('ui.fermer'));
    el.innerHTML = `<div class="win-bar">${desk.winTile('screen')}
      <div class="win-t"><div class="win-name">${esc(title)}</div><div class="lbl">${esc(machine)}</div></div>
      <button type="button" class="key win-btn" data-scr="full" title="${esc(t('ui.ecran_plein_aide'))}" hidden>${esc(t('ui.ecran_plein'))}</button>
      <button type="button" class="key win-btn" data-scr="hold" hidden></button>${desk.MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${close}" title="${close}">×</button></div>
      <div class="win-body"><div class="scr-off"><span class="scr-txt"></span><button type="button" class="key hot win-dl" data-scr="sign" hidden>${esc(t('ui.ecran_reconnecter'))}</button><button type="button" class="key hot win-dl" data-scr="show">${esc(t('ui.ecran_afficher'))}</button></div>
        <button type="button" class="scr-exit" aria-label="${esc(t('ui.ecran_plein_quitter'))}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>
          <span>${esc(t('ui.ecran_plein_quitter'))}</span><span class="scr-exit-h">${esc(t('ui.ecran_plein_echap'))}</span></button></div>
      <div class="win-rs" title="${esc(t('ui.redimensionner'))}" aria-hidden="true"></div>`;
    const r = { id, machine, el, body: el.querySelector('.win-body'), exit: el.querySelector('.scr-exit'), frame: null, origin: '', url: '', keys: undefined, away: 0, back: 0, cut: false, blocked: false, wait: false };
    recs.set(id, r); desk.cardsChanged();
    el.querySelector('[data-scr="show"]').addEventListener('click', () => resume(r));
    el.querySelector('[data-scr="hold"]').addEventListener('click', () => (running(r) ? pause(r) : resume(r)));
    el.querySelector('[data-scr="sign"]').addEventListener('click', () => signIn(r));
    el.querySelector('[data-scr="full"]').addEventListener('click', () => full(r));
    // click, not pointerdown: the release would go to the PC
    r.exit.addEventListener('click', () => { exitTo = r; document.exitFullscreen().catch(() => {}); });
    desk.world.appendChild(el);
    desk.register(id, el, () => desk.winPlace(w, h));
    draw(r);
    desk.winEnter(id, restore);
    desk.arrived(id, false, restore); // like any card: leaves the automatic box; filed in a box = preview
    return r;
  }
  function draw(r) {
    const why = desk.D ? where(r.machine) : '', q = (k) => r.el.querySelector(`[data-scr="${k}"]`);
    const w = desk.wins[r.id], title = titleOf(r.machine, w?.name), nm = r.el.querySelector('.win-name');
    if (w) w.name = title;
    if (nm.textContent !== title) { nm.textContent = title; r.el.setAttribute('aria-label', title); }
    q('full').hidden = !r.frame;
    q('show').hidden = !!why; q('sign').hidden = !!why || !r.blocked;
    const still = paused(r.id), on = running(r), b = q('hold');
    q('show').classList.toggle('hot', !r.blocked && !still);
    b.hidden = !!why;
    if (b.dataset.on !== String(on)) {
      const [key, path] = HOLD[on];
      b.dataset.on = on; b.title = t(key); b.setAttribute('aria-label', t(key));
      b.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
    }
    r.el.querySelector('.scr-off').hidden = !!r.frame && !r.blocked;
    const text = why ? whyText(why) : still ? t('ui.ecran_en_pause_0', nameOf(r.machine)) : t(r.blocked ? 'ui.ecran_refusee' : r.cut ? 'ui.ecran_coupe_repli' : 'ui.ecran_arrete');
    const s = r.el.querySelector('.scr-txt'); if (s.textContent !== text) s.textContent = text;
  }
  function show(id) { // card opened by the Director (PC card, box): the stream starts with it
    let r = recs.get(id);
    if (!r) r = build(id, id.slice(PFX.length));
    else if (!desk.isPhone()) { desk.refocus(id); desk.save(); }
    desk.phOpen(id); // phone only
    start(r); // does nothing when the screen cannot show here: the card says why
  }
  // ---------- sign-in to do again ----------
  // Another site may show it, which the frame refuses: the page of the screen takes the place of the desk, in the same window
  // (desk.leaveTo keeps the drafts). On the way back the stream of this card starts again, once: it was asked by that click.
  const BACK = 'maestro.screen-back', BACK_MAX = 30 * 60e3;
  let back = '';
  function signIn(r) {
    const url = hrefOf(r.machine); if (!url || where(r.machine)) return draw(r);
    try { sessionStorage.setItem(BACK, JSON.stringify({ id: r.id, at: Date.now() })); } catch (e) { /* « Resume » stays */ }
    if (!desk.leaveTo(url)) takeBack();
  }
  function takeBack() {
    let b = null;
    try { b = JSON.parse(sessionStorage.getItem(BACK) || 'null'); sessionStorage.removeItem(BACK); } catch (e) { /* none */ }
    return b && Date.now() - b.at < BACK_MAX && String(b.id).startsWith(PFX) ? b.id : '';
  }
  function comeBack() { // once the PCs are read and the windows of the layout are there
    if (!back || !desk.D || !Maestro.modules.ready) return;
    const id = back, r = recs.get(id); back = '';
    if (r) start(r); else if (listed(id.slice(PFX.length))) show(id); // r missing: preview of a box, not in the layout
  }
  back = takeBack();
  addEventListener('pageshow', (e) => { if (e.persisted) { back = takeBack(); comeBack(); } }); // page kept alive by the browser

  // "Screen" on the card of a PC. Not possible here: said in one sentence
  function open(name) {
    const why = where(name);
    if (!recs.has(PFX + name) && !why && !desk.boxed(PFX + name) && paused(PFX + name)) desk.keepFor(PFX + name, 'paused', false); // closed since: a new card
    if (!why || recs.has(PFX + name)) return show(PFX + name);
    desk.toast(whyText(why));
  }

  desk.icon('screen', '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>');
  desk.window('screen', {
    title: t('ui.ecran_titre'), prefix: PFX,
    box: { icon: 'screen', head: (id) => { const m = id.slice(PFX.length); return { t: t('ui.ecran_de_0', nameOf(m)), s: m, p: nameOf(m) }; }, open: show },
    // Desk loaded: the window comes back without its stream, which waits for a click (« Resume »)
    restore(id, w) { if (!w.machine || id !== PFX + w.machine) return false; if (!recs.has(id)) build(id, w.machine, true); return true; },
    close(id) { const r = recs.get(id); recs.delete(id); desk.cardsChanged(); watch(); return r && stop(r); },
    min(id, on) {
      const r = recs.get(id); if (!r) return;
      if (!on && r.cut) start(r); else if (on && r.frame) r.away ||= Date.now(); // cut by sightSeen
    },
    // No takeover of the layout (page reload) while a screen shows, or waits to come back in sight (a reload would lose that).
    // Preview of a box: paused, it stays open too
    busy: (id, preview) => { const r = recs.get(id); return !!r && (!!r.frame || r.wait || (preview && paused(id)) || (r.cut && !desk.wins[id]?.min)); },
  });

  // ---------- full screen, keyboard ----------
  // Only the top page may capture the reserved keys (Alt+Tab, Windows, Esc), and only in full screen: the desk does it for
  // the frame, whoever asked for full screen (button of the window, or the framed page, by the message below).
  const lock = (keys) => { try { navigator.keyboard?.lock?.(keys)?.catch(() => {}); } catch (e) { /* not supported */ } };
  let locked = false;
  function full(r) {
    const f = r.frame; if (!f) return;
    r.body.requestFullscreen({ navigationUI: 'hide', keyboardLock: 'browser' }).then(() => { if (r.frame === f) f.focus(); else if (document.fullscreenElement === r.body) document.exitFullscreen().catch(() => {}); }, () => desk.toast(t('ui.ecran_plein_refuse')));
  }
  // The body of the card goes in full screen, not the frame alone: a browser makes everything outside the element in full
  // screen inert, so the exit button must be inside it. Always there, small: the desk sees no pointer over the frame, so it
  // cannot wait for the top edge, and a strip along that edge would take the clicks meant for the PC.
  let exitTimer = 0, exitTo = null; // exitTo: screen left with the button
  function exitText(r) {
    clearTimeout(exitTimer);
    for (const x of recs.values()) x.exit.classList.toggle('on', x === r);
    if (r) exitTimer = setTimeout(() => r.exit.classList.remove('on'), opts.exitMs);
  }
  document.addEventListener('fullscreenchange', () => {
    const f = document.fullscreenElement, r = f && [...recs.values()].find((x) => x.body === f);
    exitText(r);
    if (!r) { exitTo?.el.querySelector('[data-scr="full"]').focus({ preventScroll: true }); exitTo = null; } // the keyboard stays on the card
    if (r) { locked = true; lock(r.keys); } else if (locked) { locked = false; navigator.keyboard?.unlock?.(); }
  });
  // Request of the framed page: {type: 'REQUEST_KEYBOARD_LOCK', requestId, keys: undefined or [codes]}; it waits for no answer.
  // Outside full screen, on a click or a key of the user: the page wants full screen (it asks right after its own request,
  // refused by ALLOW, which leaves the user activation to the desk).
  // Accepted only from the frame itself, at the origin it was opened on.
  const goodKeys = (k) => k == null || (Array.isArray(k) && k.length <= 200 && k.every((x) => typeof x === 'string' && /^[A-Za-z0-9]{1,32}$/.test(x)));
  addEventListener('message', (e) => {
    const r = e.source && [...recs.values()].find((x) => x.frame?.contentWindow === e.source);
    if (!r || e.origin !== r.origin || e.data?.type !== 'REQUEST_KEYBOARD_LOCK' || !goodKeys(e.data.keys)) return;
    r.keys = e.data.keys?.length ? [...e.data.keys] : undefined;
    if (document.fullscreenElement === r.body) lock(r.keys); // otherwise when full screen begins
    else if (navigator.userActivation?.isActive) full(r);
  });

  // ---------- click in the image: window to the front ----------
  // The desk receives no pointer event from the frame, only the focus that moves into it: window blur, and a slow check for
  // a click that goes from one screen to another (no blur then).
  let last = null, timer = 0;
  function focusSeen() {
    const a = document.activeElement, r = [...recs.values()].find((x) => x.frame && x.frame === a);
    if (r && r.id !== last) { desk.toFront(r.id); desk.save(); }
    last = r ? r.id : null;
  }
  function watch() {
    const live = [...recs.values()].some((r) => r.frame || r.cut);
    if (live && !timer) timer = setInterval(() => { focusSeen(); sightSeen(); }, 400);
    else if (!live && timer) { clearInterval(timer); timer = 0; last = null; }
  }
  addEventListener('blur', () => setTimeout(focusSeen));
  // Click elsewhere on the desk: the frame gives the focus back (keys no longer go to the PC, next click in it is seen)
  addEventListener('pointerdown', () => { const a = document.activeElement; last = null; if ([...recs.values()].some((r) => r.frame && r.frame === a)) a.blur(); }, true);

  // Frame refused by the policy of the desk page: address changed in the settings since the page was loaded (its own origin is
  // reported), or framed page redirected to another site (sign-in): Chromium reports that other site, not the frame. The frame
  // is then the one that loads next (error page of the browser), else the only one that has not loaded yet.
  const OFF_MS = 1500, off = []; // refusals of another site not matched with a frame yet (times)
  function refuse(r) { stop(r); r.blocked = true; draw(r); }
  function frameLoaded(r) {
    r.loaded = true;
    while (off.length && Date.now() - off[0] > OFF_MS) off.shift();
    if (off.length) { off.shift(); refuse(r); }
  }
  document.addEventListener('securitypolicyviolation', (e) => {
    if (e.effectiveDirective !== 'frame-src') return;
    const live = [...recs.values()].filter((r) => r.frame), own = live.filter((r) => originOf(e.blockedURI) === r.origin);
    if (own.length) { own.forEach(refuse); return; }
    if (!live.length) return;
    const at = Date.now(); off.push(at);
    setTimeout(() => {
      const i = off.indexOf(at); if (i < 0) return;
      off.splice(i, 1);
      const w = [...recs.values()].filter((r) => r.frame && !r.loaded);
      if (w.length === 1) refuse(w[0]);
    }, OFF_MS);
  });

  function check() { // each state, and at once when the window takes the phone layout (it would move the frame, hence reload it)
    if (!desk.D) return;
    for (const r of recs.values()) { if (self(r.machine)) r.cut = false; if (r.frame && (where(r.machine) || hrefOf(r.machine) !== r.url)) stop(r); else draw(r); }
    comeBack();
  }
  desk.onState(check);
  addEventListener('resize', () => { if (desk.isPhone()) check(); });

  // One action per PC that has an address, on the first line of its card (always there, to say why when it cannot open; open
  // already = its card is brought back). PC of this browser: disabled
  desk.cardButton({
    place: 'state', icon: 'screen', id: 'window', label: t('ui.ecran_titre'), blocked: (m) => self(m.name),
    title: (m, s) => (s.blocked ? whyText('self') : t(s.off ? 'ui.ecran_hors_ligne_0' : s.on ? 'ui.ecran_deja_ouvert_0' : 'ui.ecran_voir_de_0', m.place || m.name)),
    visible: (m) => listed(m.name), active: (m) => recs.has(PFX + m.name),
    click: (m) => open(m.name),
  });
  return { open, recs, opts, SANDBOX, ALLOW };
});
