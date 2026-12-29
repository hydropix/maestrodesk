'use strict';
/* Maestro — the desk. Infinite view (drag, wheel, pinch), objects movable by their
   handle, minimap; data read every 2 s from /api/state, messages sent to the Producer. */

const $ = (s, r = document) => r.querySelector(s);
const vp = $('#vp'), world = $('#world'), chatEl = $('#chat'), msgEl = $('#msg');
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
// Interface scale outside the map (--ui-k, CSS zoom): an element outside #world measures offsetWidth in unzoomed px
// and places left / top / right in its zoomed frame → on-screen size = offset × k, position = window px / k.
const uiK = () => window.MaestroLayout?.uiK?.() || 1;
// Scale of an out-of-map element opened from el: follows the map zoom if el is inside #world (anchorScale,
// layout.js), otherwise --ui-k. Set as inline zoom on the element; JS positions: divide by this value.
function anchorK(el) {
  const k = uiK(), L = window.MaestroLayout;
  if (!el || !L?.anchorScale || isPhone() || fullId || !world.contains(el)) return k;
  return L.anchorScale(V.z, k, window.devicePixelRatio);
}
function setUiZoom(el, k) { el.style.zoom = String(k); return k; }
// Public https address of the desk (setting `public_url`, sent by /api/state): « (host) » or nothing.
const httpsHost = () => { try { return D?.public_url ? ` (${new URL(D.public_url).host})` : ''; } catch { return ''; } };
// Writes only a value that changed: labels refreshed at every reading of /api/state (same value = no DOM write)
function setText(el, v) { v = String(v ?? ''); if (el && el.textContent !== v) el.textContent = v; }
function setProp(el, k, v) { if (el && el[k] !== v) el[k] = v; }
function setStyle(el, k, v) { if (el && el.dataset['s_' + k] !== v) { el.dataset['s_' + k] = v; el.style[k] = v; } }
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
// Time strings (durations in seconds, "il y a…", reset in…) change at every reading of /api/state while nothing
// else does. Kept out of the render guards: text wrapped in tm() (`<span class="tm">`, escaped text, no tag inside),
// time-dependent title / aria-label carried by an element marked `data-tm`. tmKey = the HTML without them (what
// decides a rewrite); tmPatch = same structure → those texts / attributes updated in place (no node recreated).
const tm = (s) => `<span class="tm">${s}</span>`;
const tmKey = (html) => html.replace(/(<span class="tm">)[^<]*(<\/span>)/g, '$1$2')
  .replace(/<[^>]*\sdata-tm[\s>][^>]*>/g, (tag) => tag.replace(/\s(?:title|aria-label)="[^"]*"/g, ''));
const TM_SEL = '.tm,[data-tm]', TM_ATTRS = ['title', 'aria-label'];
function tmPatch(root, html) {
  const tpl = document.createElement('template'); tpl.innerHTML = html; // inert: no image loaded, no script
  const nu = tpl.content.querySelectorAll(TM_SEL), old = root.querySelectorAll(TM_SEL);
  if (nu.length !== old.length) return false;
  const kind = (e) => e.tagName + (e.classList.contains('tm') ? '.tm' : '') + (e.hasAttribute('data-tm') ? '[tm]' : '');
  for (let i = 0; i < nu.length; i++) if (kind(nu[i]) !== kind(old[i])) return false; // not the same structure: nothing written
  for (let i = 0; i < nu.length; i++) {
    const n = nu[i], o = old[i];
    if (n.classList.contains('tm')) setText(o, n.textContent);
    if (n.hasAttribute('data-tm')) for (const a of TM_ATTRS) { const v = n.getAttribute(a); if (v == null) o.removeAttribute(a); else if (o.getAttribute(a) !== v) o.setAttribute(a, v); }
  }
  return true;
}
const ZMIN = 0.15, ZMAX = 2;

// ---------- expired Cloudflare Access session ----------
// Expired CF_Authorization cookie: Cloudflare answers 302 to <team>.cloudflareaccess.com (no CORS → fetch
// fails like a network cut). Every /api/ request goes out with X-Requested-With (Cloudflare then answers 401)
// and redirect: 'manual' (a redirect = opaqueredirect response, never followed): either one = expired session.
// The call fails with { status: 401, sent: false, expired: true } (nothing was sent) and the #cf-exp banner shows.
const CF_ERR = i18n.t('ui.session_expiree_recharge_la_page');
const rawFetch = window.fetch.bind(window);
const isApi = (u) => { try { const x = new URL(u, location.href); return x.origin === location.origin && x.pathname.startsWith('/api/'); } catch (e) { return false; } };
// The desk never answers 401 nor with a redirect: only Cloudflare Access does
const cfIntercepted = (r) => r.type === 'opaqueredirect' || r.status === 401 || (r.redirected && !isApi(r.url));
let cfExpired = false;
// External links in an installed app (PWA, display-mode standalone): a link outside the "/" scope
// otherwise opens in the app window's built-in browser. window.open(url, '_blank', '') without
// features = tab of the real browser (documented form, desktop). Opener cut by hand.
// Normal Chrome tab, phone, Ctrl/Shift/middle click, links internal to the desk: native behavior.
const appMode = () => matchMedia('(display-mode: standalone), (display-mode: window-controls-overlay), (display-mode: minimal-ui)').matches;
document.addEventListener('click', (e) => {
  if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  const a = e.target.closest?.('a[href]');
  if (!a || a.hasAttribute('download') || !appMode() || matchMedia('(pointer: coarse)').matches) return;
  let u; try { u = new URL(a.href, location.href); } catch (err) { return; }
  if (u.origin === location.origin || !/^https?:$/.test(u.protocol)) return;
  e.preventDefault();
  const w = window.open(u.href, '_blank', '');
  if (w) { try { w.opener = null; } catch (err) { /* autre origine */ } } else location.assign(u.href);
});
// Files of the desk (task file, attachment, discussion file) always open in the app: neither tab nor separate window, and
// never in place of the desk (Director 2026-12-13, 2026-12-23). A link to one of them opens the viewer (#lb: PDF frame,
// text, card), with Ctrl / Shift and the middle button too; what cannot be shown is offered as a download.
const DESK_FILE = /^\/api\/(?:file|upload|talk\/file)$/;
const touchUi = () => isPhone() || matchMedia('(pointer: coarse)').matches;
function fileOfLink(a, u) {
  const p = u.searchParams, name = (p.get('name') || p.get('f') || a.title || a.textContent || '').split('/').pop().trim() || '?';
  const ext = (/\.([^.]+)$/.exec(name) || [])[1]?.toLowerCase() || '';
  return { url: u.pathname + u.search, name, ext, kind: IMG_EXT_TALK.has(ext) ? 'image' : ext === 'pdf' ? 'pdf' : 'other', path: a.title || name, sub: u.pathname === '/api/talk/file' ? i18n.t('ui.discussion') : '' };
}
function deskFileClick(e) {
  if (e.defaultPrevented || e.button > 1) return;
  const a = e.target.closest?.('a[href]');
  if (!a || a.hasAttribute('download')) return;
  let u; try { u = new URL(a.href, location.href); } catch (err) { return; }
  if (u.origin !== location.origin || !DESK_FILE.test(u.pathname)) return;
  e.preventDefault(); e.stopPropagation();
  const f = fileOfLink(a, u);
  if (f.kind !== 'image') { lbOpen([f], 0); return; }
  const imgs = [...(a.closest('.dl-att, .dl-flist') || a.parentNode).querySelectorAll('a[href]')]
    .map((x) => { try { return [x, new URL(x.href, location.href)]; } catch (err) { return null; } })
    .filter((x) => x && DESK_FILE.test(x[1].pathname)).map(([x, v]) => fileOfLink(x, v)).filter((g) => g.kind === 'image');
  lbOpen(imgs.length ? imgs : [f], Math.max(0, imgs.findIndex((g) => g.url === f.url)));
}
for (const ev of ['click', 'auxclick']) document.addEventListener(ev, deskFileClick, true);
window.fetch = async (input, init) => {
  const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
  if (!isApi(url)) return rawFetch(input, init);
  const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : undefined));
  headers.set('X-Requested-With', 'XMLHttpRequest');
  const r = await rawFetch(input, { ...init, headers, redirect: 'manual' });
  if (cfIntercepted(r)) { cfExpire(); throw Object.assign(new Error(CF_ERR), { status: 401, sent: false, expired: true }); }
  if (cfExpired && r.ok) cfBack(); // cookie renewed elsewhere (another tab reloaded): the banner goes away
  return r;
};
const CF_DRAFT_LS = 'maestro.cf-drafts', CF_DRAFT_MAX = 12 * 3600e3;
function cfExpire() {
  setTimeout(cfSaveDrafts); // after the caller has rendered the text into its field (defined further down)
  if (cfExpired) return;
  cfExpired = true;
  $('#cf-exp').hidden = false;
}
function cfBack() {
  cfExpired = false;
  $('#cf-exp').hidden = true;
  try { localStorage.removeItem(CF_DRAFT_LS); } catch (e) { /* indisponible */ }
}
// Phone (narrow screen, or phone in landscape): the conversation alone, the rest in panels (end of file)
const phoneMQ = matchMedia(MaestroLayout.PHONE_MQ);
const isPhone = () => phoneMQ.matches;
document.documentElement.classList.toggle('phone', isPhone());

// ---------- layout memory ----------
// Kept on the homelab (/api/layout, layout.js), one per screen class (desktop / phone, fixed at
// load); copy in the browser = offline fallback.
const BOOT = MaestroLayout.boot || { cls: isPhone() ? 'phone' : 'desktop', layout: MaestroLayout.readLocal(isPhone() ? 'phone' : 'desktop', localStorage) || {}, source: 'local' };
const LS = MaestroLayout.LOCAL_KEY[BOOT.cls];
const saved = BOOT.layout || {};
const pos = saved.pos || {};
const wins = saved.wins || {}; // open file windows: id -> {task, n, name, …, w, h}
// Tool windows (Memory, History, module tools): position and size at close, to reopen in the same place
//: {id: {x, y, w, h, s: [screen width, height]}}
const memo = saved.memo && typeof saved.memo === 'object' ? saved.memo : {};
const MEMO_IDS = ['mem', 'hist', 'ad', 'af', 'upd', 'pis']; // + tool windows declared by modules (Maestro.modules); ad / af: To decide, To do; upd: Update; pis: post-its list
// Windows "To decide" (AD_ID) and "To do" (AF_ID), gallery keys g:<message> (GAL_PFX): declared early, read by closeWin / boxWin
const AD_ID = 'ad', AF_ID = 'af', GAL_PFX = 'g:';
const ad = { el: null, sig: '', lsig: '', done: null, empty: 0 }, af = { el: null, sig: '', lsig: '', ask: false, drop: false };
// Update window (UPD_ID, wins type 'update'): last answer of GET /api/update (data), time of that answer (at)
const UPD_ID = 'upd', upd = { el: null, sig: '', data: null, at: 0 };
// ---------- optional modules, page side (docs/modules.md#desk-side) ----------
// layout.js prefetched /api/modules (MaestroLayout.modules) and linked the modules' CSS; their scripts run once this
// file is done (modLoad, at the end), then call Maestro.modules.define. MOD holds what they declared.
const MOD = {
  list: [], on: new Set(), // /api/modules rows; ids of the modules enabled and loaded by the server
  defs: new Map(), // id -> what define() returned (Maestro.modules.get)
  types: {}, tools: new Set(), // window type -> {restore, close, title, prefix, module}; tool windows (id = type)
  buttons: [], menu: [], state: [], // console buttons, phone menu entries, state handlers (run at each poll)
  notes: [], // lines of the modules on the PC cards (desk.cardNote)
  cards: [], // links and buttons on the PC cards (desk.cardLink, desk.cardButton)
  msgs: [], msgN: 0, // buttons of the Producer's messages (desk.messageButton), number of desk.messagesChanged()
  mic: [], // called before the microphone opens (desk.onMic)
  poll: [], // called before each /api/state: headers to add (desk.onPoll)
  parked: [], failed: false, ready: false, // module windows of the saved layout, restored once the scripts ran
};
function modSetList(list) {
  MOD.list = Array.isArray(list) ? list : [];
  MOD.on = new Set(MOD.list.filter((m) => m.enabled && m.loaded).map((m) => m.id));
  // Dictation UI only with the voice module (field microphones: dictKit; console #mic: renderVoice); the phone composer, audio-only
  // by default, then starts on the keyboard
  const noVoice = !MOD.on.has('voice'), c = $('#composer');
  document.documentElement.classList.toggle('no-voice', noVoice);
  if (noVoice && !c.classList.contains('typing')) { c.classList.add('typing'); MOD.kb = true; }
  else if (!noVoice && MOD.kb) { c.classList.remove('typing'); MOD.kb = false; } // list read late (layout.js timeout)
}
const modActive = (id) => MOD.on.has(id);
modSetList(MaestroLayout.modules);
const sizes = saved.sizes || {}; // height chosen for the console: {console: h}
// Decisions (one window each): seen = keys already opened on their own
// (null: never, everything waiting opens), sent = answer sent {key: ms}. Cleaned up when they close.
const dec = { seen: Array.isArray(saved.dec?.seen) ? saved.dec.seen : null, sent: saved.dec?.sent && typeof saved.dec.sent === 'object' ? saved.dec.sent : {},
  reask: saved.dec?.reask && typeof saved.dec.reask === 'object' ? saved.dec.reask : {} }; // reask: key → fingerprint of the question re-asked, reopened once
// Cards already handled by automatic opening (reports, documents, meetings): in the layout, so
// shared between PCs (a report closed on one PC does not come back from another); null = never (fresh browser).
// The server takes the union of these lists (web/layout.py). Old local lists taken over (union).
const AUTO_MAX = { rep: 400, doc: 400, meet: 200 };
const autoSeen = {};
for (const [k, key] of [['rep', 'maestro-reports-v1'], ['doc', 'maestro-docs-opened-v1'], ['meet', 'maestro-meetings-opened-v1']]) {
  let v = Array.isArray(saved.auto?.[k]) ? saved.auto[k] : null, old = null;
  try { old = JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { /* illisible */ }
  if (Array.isArray(old)) v = [...new Set([...(v || []), ...old])];
  autoSeen[k] = v;
}
// Fresh browser (null list) that only marks everything "seen" without opening anything: marks kept in memory
// (autoQuiet), outside the layout, so as not to fill an empty server before the main PC's migration
// (disposition.md); they enter it at the first real addition. No save here: the list goes out with the next change.
const autoQuiet = {};
const autoList = (k) => autoSeen[k] ?? autoQuiet[k] ?? null;
function autoMark(k, ids, quiet) {
  if (quiet && autoSeen[k] === null) { autoQuiet[k] = [...new Set([...(autoQuiet[k] || []), ...ids])].slice(-AUTO_MAX[k]); return; }
  const cur = autoList(k) || [], have = new Set(cur);
  autoSeen[k] = cur.concat(ids.filter((x) => !have.has(x) && have.add(x))).slice(-AUTO_MAX[k]);
}
// Read tasks (unfolded or opened in a window: they move to the archives) and unfolded sections of the PC cards (History,
// Concluded meetings, Archives): in the layout, so shared between PCs (keys read, open); `read`: server-side union
// like `auto`. Old local keys taken over once (union), no longer written.
const READ_MAX = 300;
const tasksRead = new Set(Array.isArray(saved.read) ? saved.read : []);
try { for (const id of JSON.parse(localStorage.getItem('maestro-tasks-read-v1') || '[]')) tasksRead.add(id); } catch (e) { /* illisible */ }
function openSet(k, ls) {
  if (Array.isArray(saved.open?.[k])) return new Set(saved.open[k]);
  try { return new Set(JSON.parse(localStorage.getItem(ls) || '[]')); } catch (e) { return new Set(); }
}
const mhOpen = openSet('mh', 'maestro-mhist-open-v1'), meetOldOpen = openSet('mo', 'maestro-meet-old-open-v1');
let order = saved.order || [];
const view = saved.view || null;
const V = view || { x: 30, y: 20, z: 0.5 };
V.z = clamp(V.z, ZMIN, ZMAX); // view closed during an elastic rebound
let navShown = null; // map and zoom unfolded (saved.nav)
let saveTimer = 0, layoutReady = false; // layoutReady: first display done, changes go out to the server
// Preview of a filed card (peekId): outside the layout as long as it is not kept
let peekId = null, peekHov = null; // declared here: read by snapshot / closeWin during restoration
const layWins = () => { const id = peekId; if (!id || !wins[id]) return { pos, order, wins }; const w = { ...wins }, p = { ...pos }; delete w[id]; delete p[id]; return { pos: p, order: order.filter((o) => o !== id), wins: w }; };
const snapshot = () => JSON.stringify({ ...layWins(), view: V, sizes, memo, nav: navShown, dec, auto: autoSeen, read: [...tasksRead].slice(-READ_MAX),
  open: { mh: [...mhOpen], mo: [...meetOldOpen] }, screen: { w: vp.clientWidth, h: vp.clientHeight } });
function saveNow() {
  clearTimeout(saveTimer); saveTimer = 0;
  const s = snapshot();
  if (!MaestroLayout.readonly) try { localStorage.setItem(LS, s); } catch (e) { /* plein */ } // read-only: the browser's copy stays too
  if (!layoutReady || layReloading) return;
  MaestroLayout.sync?.queue(s);
  // Send already refused (another PC wrote) and the Director is using this tab: their change goes out anyway
  if (MaestroLayout.sync?.stale && layInUse()) MaestroLayout.sync.force();
}
function save() { clearTimeout(saveTimer); saveTimer = setTimeout(saveNow, 300); }
// Page left or hidden: the last change goes out right away (fetch keepalive)
function saveFlush() { if (layReloading) return; if (saveTimer) saveNow(); if (MaestroLayout.sync?.pending) MaestroLayout.sync.flush(); }
addEventListener('pagehide', saveFlush);
document.addEventListener('visibilitychange', () => { if (document.hidden) saveFlush(); });
// First display: view brought back to this screen (different size from the one that saved it); then, once the view
// is set (or framed "See all" on a fresh browser), starting point of the sends: only a real
// change goes to the server (migration: the browser's layout goes out right away)
function layoutAdapt() {
  if (view && saved.screen && !isPhone()) Object.assign(V, MaestroLayout.adaptView(V, saved.screen, { w: vp.clientWidth, h: vp.clientHeight }, ZMIN, ZMAX));
}
let layMigrated = false;
function layoutStart() {
  layoutReady = true;
  const s = snapshot();
  if (!MaestroLayout.readonly) try { localStorage.setItem(LS, s); } catch (e) { /* plein */ } // read-only: the browser's copy stays too
  // layMigrated: an old window dropped at restore (d:<key> decision): this layout must reach the server, not become the baseline
  if (BOOT.push || layMigrated) MaestroLayout.sync?.queue(s); else MaestroLayout.sync?.baseline(s);
}

// ---------- many windows (docs/desk-scale.md) ----------
// In sight = in the view (+25 %, IntersectionObserver on #vp), tab shown, window not folded, zoom above the
// far level (lod.js: texts under ~3 px). Windows always show their real content: only the rereading stops. A window out of sight is not reread by its timer (marked stale) and is reread as soon
// as it comes back in sight. Sizes kept by a ResizeObserver: the mini-map reads them without forcing a layout.
const onView = new Set(); // ids of the objects in the view
const stale = new Set(); // windows whose rereading was skipped out of sight
const sizeOf = new Map(); // id -> [w, h] (px of the map)
const visObs = typeof IntersectionObserver === 'function' ? new IntersectionObserver((es) => {
  for (const e of es) {
    const id = e.target.dataset.obj; if (!id || objs.get(id) !== e.target) continue;
    if (e.isIntersecting) { onView.add(id); wake(id); } else onView.delete(id);
  }
}, { root: vp, rootMargin: '25%' }) : null;
const sizeObs = typeof ResizeObserver === 'function' ? new ResizeObserver((es) => {
  for (const e of es) {
    const id = e.target.dataset.obj; if (!id || objs.get(id) !== e.target) continue;
    const b = e.borderBoxSize?.[0];
    sizeOf.set(id, b ? [b.inlineSize, b.blockSize] : [e.target.offsetWidth, e.target.offsetHeight]);
  }
  miniSoon();
}) : null;
function untrack(id) {
  const el = objs.get(id); if (el) { visObs?.unobserve(el); sizeObs?.unobserve(el); }
  onView.delete(id); stale.delete(id); sizeOf.delete(id);
}
let lod = 0; // zoom level (lod.js): 0 near, 1 middle, 2 far (rereading suspended, floor hidden)
// Focused window, or dictation in progress in it: always reread
const lodKept = (el) => el.matches(':focus-within') || dictBusyIn(el);
function inSight(id) {
  if (document.hidden) return false;
  if (id === fullId) return true;
  if (!visObs || isPhone()) return true; // phone: one panel at a time, nothing to spare
  const el = objs.get(id); if (!el) return false;
  if ((wins[id]?.min || lod >= 2) && !lodKept(el)) return false;
  return onView.has(id);
}
// Rereading of window id by its timer: false (and marked stale) if it is out of sight
function mayRead(id) {
  if (inSight(id)) { stale.delete(id); wakeQ.delete(id); return true; } // read by its timer: no longer waiting to wake
  stale.add(id);
  return false;
}
// Back in sight: reread once the view has stopped moving for WAKE_MS, then one window every WAKE_GAP ms. A zoom out
// brings many windows into sight at once: they are not all reread and redrawn during the gesture (docs/desk-scale.md)
const WAKE_MS = 350, WAKE_GAP = 60;
const wakeQ = new Set();
let wakeT = 0, viewAt = 0; // viewAt: last move of the view (applyView)
function wake(id) {
  if (!stale.has(id) || !inSight(id)) return;
  wakeQ.add(id);
  if (!wakeT) wakeT = setTimeout(wakeRun, WAKE_MS);
}
function wakeRun() {
  wakeT = 0;
  const still = performance.now() - viewAt;
  if (still < WAKE_MS) { wakeT = setTimeout(wakeRun, WAKE_MS - still); return; }
  for (const id of wakeQ) {
    wakeQ.delete(id);
    if (!stale.has(id) || !inSight(id)) continue;
    stale.delete(id); wakeNow(id);
    break;
  }
  if (wakeQ.size) wakeT = setTimeout(wakeRun, WAKE_GAP);
}
function wakeNow(id) {
  if (id.startsWith('t:')) refreshTaskWin(id.slice(2), true);
  else if (id.startsWith(TALK_PFX)) refreshTalkWin(id.slice(TALK_PFX.length), true);
  else if (id === MEM_ID) refreshMem();
  else if (id === JR_ID) refreshJr();
}
const wakeAll = () => { for (const id of [...stale]) wake(id); };
document.addEventListener('visibilitychange', () => { if (!document.hidden) wakeAll(); });
// Mini-map: at most one drawing every MINI_MS while the view moves (the last one always comes)
const MINI_MS = 100;
let miniT = 0, miniAt = 0;
function miniSoon() {
  if (miniT) return;
  const wait = MINI_MS - (performance.now() - miniAt);
  if (wait <= 0) { miniAt = performance.now(); drawMini(); } else miniT = setTimeout(() => { miniT = 0; miniAt = performance.now(); drawMini(); }, wait);
}
// Zoom level: class lod-1 / lod-2 on #world (app.css: floor hidden at lod-2); windows keep their real content at
// every zoom (no face, no tile: Director 2026-12-18)
function lodApply() {
  const lv = isPhone() ? 0 : lodLevel(V.z, lod);
  if (lv === lod) return;
  lod = lv;
  world.classList.toggle('lod-1', lv === 1); world.classList.toggle('lod-2', lv === 2);
  if (lv < 2) wakeAll();
}

// ---------- objets ----------
const objs = new Map(); // id -> element
let fullId = null; // window in full screen (winFull), never kept in the layout
// PC cards are m:<machine>; mind map cards m:<map id> too (box key of the server, fiches.item_key): told apart by wins
const isMach = (id) => id.startsWith('m:') && wins[id]?.type !== 'mindmap';
let tipFor = null; // machine whose running-tasks tooltip is open
function register(id, el, def) {
  el.dataset.obj = id;
  objs.set(id, el);
  visObs?.observe(el); sizeObs?.observe(el);
  if (!pos[id]) pos[id] = typeof def === 'function' ? def() : def; // function: position computed only if new
  if (!order.includes(id)) order.push(id);
  placeObj(id);
  if (wins[id]) minSync(id);
}
function placeObj(id) {
  const el = objs.get(id);
  el.style.left = pos[id][0] + 'px';
  el.style.top = pos[id][1] + 'px';
}
function restack() { order = order.filter((id) => objs.has(id) || pos[id]); order.forEach((id, i) => { const el = objs.get(id); if (el) el.style.zIndex = i + 1; }); }
function toFront(id) { order = order.filter((o) => o !== id).concat(id); restack(); }
function rectOf(id) { const el = objs.get(id); if (id === fullId) return { x: pos[id][0], y: pos[id][1], w: wins[id].w, h: wins[id].h }; return { x: pos[id][0], y: pos[id][1], w: el.offsetWidth, h: el.offsetHeight }; }
// Same from the sizes kept by the ResizeObserver (no forced layout), offset* until the first measure
function rectKept(id) { const s = sizeOf.get(id); return s ? { x: pos[id][0], y: pos[id][1], w: s[0], h: s[1] } : rectOf(id); }
function bounds(rect = rectOf) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const id of objs.keys()) { const r = rect(id); x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h); }
  if (x0 === Infinity) return { x: 0, y: 0, w: 1000, h: 800 };
  return { x: x0 - 60, y: y0 - 60, w: x1 - x0 + 120, h: y1 - y0 + 120 };
}

register('console', $('#o-console'), [760, 200]);
// Window collapse button (winMin), before "×": chevron up (collapse) / down (expand, window
// collapsed). Path symmetric around the center 12,12 of the 24 box (tip and ends at ±3): pixel-centered
// in the button (test_repli.test_chevron_centre)
const MIN_ICO = (up) => `<svg class="min-ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${up ? 'M6 15l6-6 6 6' : 'M6 9l6 6 6-6'}"/></svg>`;
const MIN_BTN = `<button type="button" class="key win-btn win-min" aria-label="${i18n.t('ui.reduire')}" title="${i18n.t('ui.reduire_le_contenu_est_garde')}">${MIN_ICO(true)}</button>`;
const FULL_BTN = `<button type="button" class="key win-btn win-full" aria-pressed="false" title="${i18n.t('ui.plein_ecran_aide')}">${i18n.t('ui.ecran_plein')}</button>`; // winFull
const CON_H = [520, 2400]; // console height: min, max (900 by default, see app.css)
if (sizes.console) $('#o-console').style.height = clamp(sizes.console, ...CON_H) + 'px';
// Old Tasks and Questions panels (replaced by History and one window per decision)
delete pos.tasks; delete pos.questions;
restack();

// ---------- vue ----------
// Drawing load (docs/desk-scale.md#drawing-load). With a permanent will-change, Chromium keeps the plane drawn at the
// largest scale it has had: after a zoom out it covers the view at that scale, (1 / zoom)² times the screen, past the
// graphics memory budget → pieces not drawn (holes, flicker). Here will-change (inline style) only lasts while the
// view moves, and is dropped for one frame each time the zoom falls under RASTER_STEP × the scale drawn, so the plane
// is drawn again at the scale shown. translateZ(0) keeps it a layer of its own in between.
// ?rendu= in the address, to compare on a real screen: a = as before, b = without blur nor animation, c = no layer.
const RASTER_STEP = 0.75, RASTER_REST = 180;
const RENDU = (/[?&]rendu=([abc])(?:&|$)/.exec(location.search) || [])[1] || '';
if (RENDU) document.documentElement.dataset.rendu = RENDU;
const RASTER_Z = RENDU === 'a' || RENDU === 'c' ? '' : ' translateZ(0)';
let rasterZ = 0, rasterT = 0;
function rasterStep() {
  if (!RASTER_Z) return;
  clearTimeout(rasterT);
  if (isPhone()) { world.style.willChange = ''; return; }
  rasterT = setTimeout(() => { world.style.willChange = ''; rasterZ = V.z; }, RASTER_REST);
  const redraw = !rasterZ || V.z < rasterZ * RASTER_STEP;
  world.style.willChange = redraw ? '' : 'transform';
  if (redraw || V.z > rasterZ) rasterZ = V.z;
}
function applyView() {
  viewAt = performance.now(); // rereadings of the windows back in sight wait for the view to stop (wakeRun)
  world.style.transform = `translate(${V.x}px,${V.y}px) scale(${V.z})${RASTER_Z}`;
  rasterStep();
  setText($('#nav-pct'), Math.round(V.z * 100) + ' %');
  lodApply();
  MMUI.view(); // unfolded mind map: veil kept on the screen
  miniSoon();
  if (tipFor) placeTip();
  save();
}
// Damped zoom: a single state is authoritative, the target view T {x, y, l (level in log), raw (requested
// level, before elastic), tau}; at rest T = null and the target is the displayed view V (goal()). Wheel, keys,
// framings and pan modify the target; each frame brings V closer to T (exponential, time constant tau) along the
// similarity that sends V onto T: never going backwards, and a zoom around the pointer keeps its fixed point.
// Pan moves V and T by the same offset (the grabbed point stays under the pointer, even at full zoom).
// Beyond the bounds, elastic resistance then return to the bound when the gesture stops.
const LMIN = Math.log(ZMIN), LMAX = Math.log(ZMAX), OVER = Math.log(1.18);
const TAU = { notch: 90, key: 110, smooth: 35, view: 150 };
const STEP = Math.log(1.12); // one wheel notch
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)');
let T = null, raf = 0, lastT = 0, relTimer = 0, anchor = null;
const center = () => [vp.clientWidth / 2, vp.clientHeight / 2];
const worldAt = (ax, ay) => [(ax - V.x) / V.z, (ay - V.y) / V.z];
const goal = () => T || { x: V.x, y: V.y, l: Math.log(V.z), raw: Math.log(V.z) }; // target view
const targetL = () => goal().raw; // level targeted by the current gesture
function soft(l) {
  if (l > LMAX) return LMAX + OVER * (1 - Math.exp(-(l - LMAX) / OVER));
  if (l < LMIN) return LMIN - OVER * (1 - Math.exp((l - LMIN) / OVER));
  return l;
}
function stopAnim() { T = null; cancelAnimationFrame(raf); raf = 0; }
function setView(z, ax, ay, wx, wy) { V.z = z; V.x = ax - wx * z; V.y = ay - wy * z; }
// Max gap (screen px) between the displayed view and the target, measured at the window edges
function gap(r) {
  const W = vp.clientWidth, H = vp.clientHeight, ex = (s) => Math.abs(T.x - V.x + (s - V.x) * (r - 1)), ey = (s) => Math.abs(T.y - V.y + (s - V.y) * (r - 1));
  return Math.max(ex(0), ex(W), ey(0), ey(H));
}
function frame(now) {
  // dt ≥ 0: the first frame's timestamp may precede the event that started the animation (otherwise it steps back)
  const dt = lastT ? clamp(now - lastT, 0, 50) : 16; lastT = now;
  const k = reduceMotion.matches ? 1 : 1 - Math.exp(-dt / T.tau);
  const dl = T.l - Math.log(V.z), r = Math.exp(dl);
  if (k >= 1 || (Math.abs(dl) < 0.002 && gap(r) < 0.5)) {
    V.x = T.x; V.y = T.y; V.z = Math.exp(T.l); T = null; raf = 0;
  } else {
    // Similarity V → T (s ↦ T.x + (s − V.x)·r), traversed by the fraction k (in log for the scale): its fixed point
    // does not move, everything else advances straight toward the target
    const f = Math.abs(dl) < 1e-6 ? k : (1 - Math.exp(dl * k)) / (1 - r);
    V.x += (T.x - V.x) * f; V.y += (T.y - V.y) * f; V.z *= Math.exp(dl * k);
    raf = requestAnimationFrame(frame);
  }
  applyView();
}
function animate(t) {
  T = t;
  if (!raf) { lastT = 0; raf = requestAnimationFrame(frame); }
}
// Target zoomed to level raw (in log, elastic at the bounds) around the screen point (ax, ay): the map point under
// (ax, ay) stays there in the target.
function zoomGoal(raw, ax, ay, tau) {
  const g = goal(), l = soft(raw), r = Math.exp(l - g.l);
  anchor = [ax, ay];
  animate({ x: ax - (ax - g.x) * r, y: ay - (ay - g.y) * r, l, raw, tau });
}
// Zoom by dl (in log) around the screen point (ax, ay), anchor retaken at each event. snap: snapped to 100%.
function zoomBy(dl, ax, ay, tau, snap) {
  const base = targetL();
  let raw = clamp(base + dl, LMIN - 2 * OVER, LMAX + 2 * OVER);
  if (snap && base * raw < 0) raw = 0;
  zoomGoal(raw, ax, ay, tau);
  showLevel(Math.exp(soft(raw)), ax, ay);
  clearTimeout(relTimer); relTimer = setTimeout(release, 180);
}
// End of gesture: if the target exceeds a bound, elastic return to the bound.
function release() {
  const l = targetL();
  if (l >= LMIN && l <= LMAX) return;
  const [ax, ay] = anchor || center();
  zoomGoal(clamp(l, LMIN, LMAX), ax, ay, TAU.key);
}
// Pan by (dx, dy) screen px: displayed view and target together (a running animation continues, shifted by as much)
function panBy(dx, dy) {
  V.x += dx; V.y += dy;
  if (T) { T.x += dx; T.y += dy; }
  applyView();
}
function zoomTo(z, ax, ay) { zoomBy(Math.log(z) - targetL(), ax, ay, TAU.key); }
function zoomStep(n, ax, ay) { zoomBy(n * Math.log(1.25), ax, ay, TAU.key, true); }
// Any target view (x, y, z): animated, except instant (first display).
function goView(x, y, z, instant) {
  if (isPhone()) return; // no map on phone: the desk view stays as it is
  if (instant) { stopAnim(); V.x = x; V.y = y; V.z = z; applyView(); return; }
  animate({ x, y, l: Math.log(z), raw: Math.log(z), tau: TAU.view });
}
function fit(r, maxZ = 1, instant) {
  const w = vp.clientWidth, h = vp.clientHeight, pad = 40;
  const z = clamp(Math.min((w - pad * 2) / r.w, (h - pad * 2 - 70) / r.h), ZMIN, maxZ);
  goView((w - r.w * z) / 2 - r.x * z, (h - 70 - r.h * z) / 2 - r.y * z, z, instant);
}
// Level displayed for a moment near the pointer (or the pinch center), then fades.
const zBadge = $('#z-badge');
let badgeTimer = 0;
function showLevel(z, ax, ay) {
  zBadge.textContent = Math.round(z * 100) + ' %';
  const k = uiK();
  zBadge.style.left = clamp(ax + 18, 8, vp.clientWidth - 70 * k) / k + 'px';
  zBadge.style.top = clamp(ay + 20, 8, vp.clientHeight - 36 * k) / k + 'px';
  zBadge.classList.add('on');
  clearTimeout(badgeTimer); badgeTimer = setTimeout(() => zBadge.classList.remove('on'), 700);
}
function isVisible(id) {
  const r = rectOf(id), sx = r.x * V.z + V.x, sy = r.y * V.z + V.y;
  return sx > -r.w * V.z * 0.3 && sy > -r.h * V.z * 0.3 && sx + r.w * V.z * 0.7 < vp.clientWidth && sy + r.h * V.z * 0.7 < vp.clientHeight;
}
function centerOn(id) {
  const r = rectOf(id), z = Math.exp(goal().l);
  goView(vp.clientWidth / 2 - (r.x + r.w / 2) * z, vp.clientHeight / 2 - (r.y + Math.min(r.h, vp.clientHeight / z) / 2) * z, z);
}
$('#z-in').onclick = () => zoomStep(1, ...center());
$('#z-out').onclick = () => zoomStep(-1, ...center());
$('#z-fit').onclick = () => frameAll();
// Ctrl/Cmd + / − / 0: desk zoom (not page zoom), even from an input field.
document.addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || isPhone()) return;
  const k = e.key;
  if (fullId) { if (/^([-+=_0]|Add|Subtract)$/.test(k) || e.code === 'Numpad0') e.preventDefault(); return; } // the desk behind does not move
  if (k === '+' || k === '=' || k === 'Add') zoomStep(1, ...center());
  else if (k === '-' || k === '_' || k === 'Subtract') zoomStep(-1, ...center());
  else if (k === '0' || e.code === 'Numpad0') zoomTo(1, ...center());
  else return;
  e.preventDefault();
});
addEventListener('resize', drawMini);

// F: key press alone, no click → frames what is under the pointer. On a card → the view
// centers on it, at a zoom where its text appears at the size of the console's at 100% (READ_PX), reduced so that it
// fits entirely with a margin; box → the box; floor, HUD, pointer outside the window or unknown → "See all".
// Never during typing (focused field, dictation) nor with Ctrl / Alt / ⌘; key repeat ignored.
const READ_PX = 17; // text of the console messages (.b-mae, .b-user: app.css)
const fBlocked = () => { const a = document.activeElement; return isField(a) || !!a?.matches?.('select') || !!rec || dictDirect || !dpEl.hidden || !lb.el.hidden || !!fullId; };
let ptrAt = null; // last pointer position in the window (null = unknown or left)
addEventListener('pointermove', (e) => { ptrAt = [e.clientX, e.clientY]; }, { capture: true, passive: true });
addEventListener('pointerdown', (e) => { ptrAt = [e.clientX, e.clientY]; }, { capture: true, passive: true });
document.addEventListener('mouseout', (e) => { if (!e.relatedTarget) ptrAt = null; });
// Easier-to-grab scrollbars: the native bar stays thin (8 px of the map,
// visible thumb 4 px, reduced further by the map zoom); an invisible strip to its left carries the grab area to
// at least SB_GRAB screen px. Hovering the area (or the bar) → slightly thicker thumb (.sb-near); press → we
// drag the thumb like the native one (outside the thumb: it first centers under the pointer). Mouse / stylus only
// (phone, touch: native finger scrolling). No effect on layout nor on content width.
const SB_GRAB = 18, SB_MARGIN = 10; // screen px of the area; track margin (::-webkit-scrollbar-track, app.css)
let sbNear = null, sbDrag = null, sbRaf = 0, sbEv = null, sbUpAt = -1e9;
function sbHit(t, x, y) { // vertical scrollbar whose enlarged area contains (x, y): { el, k (scale), thumb… }
  for (let el = t?.nodeType === 1 ? t : t?.parentElement; el && el !== document.body; el = el.parentElement) {
    const ch = el.clientHeight, sh = el.scrollHeight;
    if (!ch || sh <= ch + 1) continue;
    const bw = el.offsetWidth - el.clientWidth - el.clientLeft * 2; // bar width (equal borders left / right)
    if (bw <= 0) continue; // bar hidden (scrollbar-width:none) or overlaid
    const r = el.getBoundingClientRect(), k = r.width / el.offsetWidth || 1, right = r.right - el.clientLeft * k;
    if (x > right || x < right - Math.max(SB_GRAB, bw * k + 8) || y < r.top || y > r.bottom) continue;
    const ctl = t.closest?.('button,input,textarea,select,a,summary,[contenteditable]');
    if (x < right - bw * k && ctl && el.contains(ctl)) return null; // control stuck to the edge: it keeps the click
    const track = ch - 2 * SB_MARGIN, th = Math.max(16, track * ch / sh), top = r.top + (el.clientTop + SB_MARGIN) * k;
    return { el, k, track, th, top, room: sh - ch };
  }
  return null;
}
function sbSetNear(el) { if (sbNear === el) return; sbNear?.classList.remove('sb-near'); sbNear = el; el?.classList.add('sb-near'); }
addEventListener('pointermove', (e) => {
  if (sbDrag || e.pointerType === 'touch' || isPhone()) return;
  sbEv = e; if (sbRaf) return;
  sbRaf = requestAnimationFrame(() => { sbRaf = 0; const ev = sbEv; sbSetNear(ev.buttons ? null : sbHit(ev.target, ev.clientX, ev.clientY)?.el || null); });
}, { capture: true, passive: true });
document.addEventListener('mouseleave', () => { if (!sbDrag) sbSetNear(null); });
addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || e.pointerType === 'touch' || isPhone()) return;
  const h = sbHit(e.target, e.clientX, e.clientY); if (!h) return;
  const { el, k, track, th, top, room } = h, bw = el.offsetWidth - el.clientWidth - el.clientLeft * 2;
  const onBar = e.clientX >= el.getBoundingClientRect().right - (el.clientLeft + bw) * k;
  const obj = el.closest('[data-obj]')?.dataset.obj; if (obj && objs.has(obj)) toFront(obj);
  if (onBar) { sbSetNear(el); return; } // on the bar itself: the native handles it
  e.preventDefault(); e.stopPropagation();
  const per = room / Math.max(1, track - th); // content px per px (of the map) of thumb movement
  const tTop = top + (el.scrollTop / room) * (track - th) * k;
  if (e.clientY < tTop || e.clientY > tTop + th * k) el.scrollTop += ((e.clientY - (tTop + th * k / 2)) / k) * per; // outside the thumb: centered under the pointer
  sbDrag = { el, y: e.clientY, s: el.scrollTop, k, per, id: e.pointerId };
  sbSetNear(el); el.classList.add('sb-drag');
  try { el.setPointerCapture(e.pointerId); } catch (_) {}
}, { capture: true });
addEventListener('pointermove', (e) => { if (sbDrag && e.pointerId === sbDrag.id) { e.preventDefault(); sbDrag.el.scrollTop = sbDrag.s + ((e.clientY - sbDrag.y) / sbDrag.k) * sbDrag.per; } }, { capture: true });
const sbEnd = (e) => {
  if (!sbDrag || e.pointerId !== sbDrag.id) return;
  const el = sbDrag.el; sbDrag = null; el.classList.remove('sb-drag');
  try { el.releasePointerCapture(e.pointerId); } catch (_) {}
  sbUpAt = performance.now(); // the click following this release does not reach the content
  sbSetNear(sbHit(e.target, e.clientX, e.clientY)?.el || null);
};
addEventListener('click', (c) => { if (performance.now() - sbUpAt < 400) { sbUpAt = -1e9; c.stopPropagation(); c.preventDefault(); } }, { capture: true });
addEventListener('pointerup', sbEnd, { capture: true }); addEventListener('pointercancel', sbEnd, { capture: true });
// Text size of an object (map px): the most frequent one, weighted by the number of visible characters
function textPx(el) {
  const n = new Map(), w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let t, k = 0; (t = w.nextNode()) && k < 3000; k++) {
    const len = t.data.trim().length, p = t.parentElement;
    if (!len || !p || !p.getClientRects().length) continue;
    const fs = parseFloat(getComputedStyle(p).fontSize);
    if (fs) n.set(fs, (n.get(fs) || 0) + len);
  }
  let best = READ_PX, most = 0;
  for (const [fs, c] of n) if (c > most) { most = c; best = fs; }
  return best;
}
function frameObj(id) { fit(rectOf(id), clamp(READ_PX / textPx(objs.get(id)), ZMIN, ZMAX)); }
const frameAll = () => fit(bounds()); // "See all": F on empty space, double-click on the floor, map button
function frameAt(x, y) {
  const t = x == null ? null : document.elementFromPoint(x, y);
  const obj = t && vp.contains(t) && !t.closest('.hud,.toast') ? t.closest('[data-obj]') : null;
  if (obj && objs.has(obj.dataset.obj)) frameObj(obj.dataset.obj); else frameAll();
}
document.addEventListener('keydown', (e) => {
  if (e.code !== 'KeyF' || e.ctrlKey || e.metaKey || e.altKey || e.isComposing || isPhone() || fBlocked()) return;
  e.preventDefault();
  if (!e.repeat) frameAt(...(ptrAt || []));
});

// ---------- mini-carte ----------
const mini = $('#mini');
// Map and zoom: a pill at bottom right (link, zoom, chevron); unfolded: the map above and, in the
// pill, − + See all, Clear drawing (if any), ? (shortcuts).
// State kept with the layout (nav); old local key maestro-nav-open taken over once.
const NAV_LS = 'maestro-nav-open';
function navOpen(on) {
  $('#nav-panel').hidden = $('#nav-tools').hidden = !on;
  $('#nav-btn').setAttribute('aria-expanded', on);
  if (navShown !== null && navShown !== on) { navShown = on; save(); } else navShown = on;
  if (on) drawMini();
}
$('#nav-btn').addEventListener('click', () => navOpen($('#nav-panel').hidden));
let miniMap = null; // {b, k, ox, oy}
function drawMini() {
  const mw = mini.clientWidth, mh = mini.clientHeight;
  if (!mw) return;
  const b = bounds(rectKept), k = Math.min(mw / b.w, mh / b.h);
  const ox = (mw - b.w * k) / 2 - b.x * k, oy = (mh - b.h * k) / 2 - b.y * k;
  miniMap = { k, ox, oy };
  const box = (x, y, w, h, cls) => `<div class="${cls}" style="left:${(x * k + ox).toFixed(1)}px;top:${(y * k + oy).toFixed(1)}px;width:${(w * k).toFixed(1)}px;height:${(h * k).toFixed(1)}px"></div>`;
  let html = '';
  for (const id of order) {
    if (!objs.has(id)) continue;
    const r = rectKept(id);
    const cls = id === 'console' ? 'mm-console' : id === AD_ID || id === AF_ID ? 'mm-q' : isMach(id) ? 'mm-mat' : 'mm-obj';
    html += box(r.x, r.y, r.w, r.h, cls);
    if (isMach(id)) { const d = objs.get(id).querySelector('.dev'); html += box(r.x + d.offsetLeft, r.y + d.offsetTop, d.offsetWidth, d.offsetHeight, 'mm-obj'); }
  }
  html += box(-V.x / V.z, -V.y / V.z, vp.clientWidth / V.z, vp.clientHeight / V.z, 'mm-view');
  mini.innerHTML = html;
}
function goMini(e) {
  if (!miniMap) return;
  stopAnim();
  const r = mini.getBoundingClientRect(), s = r.width / (mini.offsetWidth || r.width || 1); // s = --ui-k (CSS zoom outside the map)
  const wx = ((e.clientX - r.left) / s - miniMap.ox) / miniMap.k, wy = ((e.clientY - r.top) / s - miniMap.oy) / miniMap.k;
  V.x = vp.clientWidth / 2 - wx * V.z; V.y = vp.clientHeight / 2 - wy * V.z;
  applyView();
}

// ---------- pointer: drag, move, pinch ----------
const pts = new Map();
const capture = (id) => { try { vp.setPointerCapture(id); } catch (err) { /* pointer already released */ } };
let mode = null, start = null;
// summary: the drag captures the pointer (setPointerCapture) and the click would no longer reach the <details> (PC card history)
const INTERACTIVE = 'button,input,textarea,a,select,label,summary,.prow,[data-scroll],.task-detail,.twin-body';
const PI_INERT = '.pi-paper>:not(.pi-bar,.pi-face)'; // post-it: body, footer, form, menu never move the note (docs/postits.md)
function beginPan(p) { mode = 'pan'; start = { px: p.x, py: p.y }; vp.classList.add('panning'); }
function beginPinch() {
  const [a, b] = [...pts.values()];
  stopAnim(); clearTimeout(relTimer);
  mode = 'pinch';
  start = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, x: V.x, y: V.y, z: V.z };
}
vp.addEventListener('pointerdown', (e) => {
  if (isPhone() || fullId) return; // phone, window in full screen: native scrolling, nothing moves
  const middle = e.pointerType === 'mouse' && e.button === 1;
  const t = e.target;
  if (rcWants(e)) { rcBegin(e); return; } // right click on the floor: menu if released without moving
  if (e.pointerType === 'mouse' && e.button !== 0 && !middle) return;
  if (middle && !t.closest('.hud,.toast')) { // middle button: move from anywhere
    e.preventDefault();
    pts.clear(); pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    capture(e.pointerId);
    beginPan(pts.get(e.pointerId));
    return;
  }
  if (t.closest('#mini')) { mode = 'mini'; capture(e.pointerId); goMini(e); return; }
  if (t.closest('.hud,.toast')) return;
  // Move an object: by its handle, or (mouse) by grabbing it anywhere outside text areas and
  // controls. Left click never moves the view (that is the middle button).
  const obj = t.closest('[data-obj]');
  if (obj && (t.closest('.grip') || (e.pointerType === 'mouse' && !t.closest(INTERACTIVE + ',.q-text,' + PI_INERT)))) {
    const id = obj.dataset.obj;
    mode = 'move';
    start = { id, px: e.clientX, py: e.clientY, ox: pos[id][0], oy: pos[id][1], moved: false };
    toFront(id);
    capture(e.pointerId);
    e.preventDefault();
    return;
  }
  if (e.pointerType === 'mouse') return;
  // Finger: we also drag on the inert parts of objects.
  if (t.closest('[data-obj]') && t.closest(INTERACTIVE)) return;
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  capture(e.pointerId);
  if (pts.size === 2) beginPinch(); else if (pts.size === 1) beginPan(pts.get(e.pointerId));
});
vp.addEventListener('pointermove', (e) => {
  if (mode === 'rclick') return rcMove(e);
  if (mode === 'mini') return goMini(e);
  if (mode === 'move') {
    const s = start;
    if (!s.moved) {
      if (Math.hypot(e.clientX - s.px, e.clientY - s.py) < 4) return; // simple click: nothing moves
      s.moved = true; objs.get(s.id).classList.add('lift');
    }
    pos[s.id] = [s.ox + (e.clientX - s.px) / V.z, s.oy + (e.clientY - s.py) / V.z];
    placeObj(s.id); drawMini();
    s.toBox = boxOver(s.id, e.clientX, e.clientY);
    return;
  }
  if (!pts.has(e.pointerId)) return;
  pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (mode === 'pan') {
    panBy(e.clientX - start.px, e.clientY - start.py); start.px = e.clientX; start.py = e.clientY; // by deltas: a zoom in progress is not undone
  } else if (mode === 'pinch' && pts.size === 2) {
    const [a, b] = [...pts.values()], s = start;
    // Follows the fingers 1:1 (map point under the pinch center), elastic at the bounds
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, nz = Math.exp(soft(Math.log(s.z * Math.hypot(a.x - b.x, a.y - b.y) / s.d)));
    setView(nz, mx, my, (s.mx - s.x) / s.z, (s.my - s.y) / s.z);
    anchor = [mx, my]; showLevel(nz, mx, my - 70);
    applyView();
  }
});
function endPointer(e) {
  if (mode === 'rclick') { if (e.pointerId === start.pid) rcEnd(e.type === 'pointercancel'); return; }
  if (mode === 'move') {
    const id = start.id;
    if (!start.moved) { mode = null; save(); return; }
    boxOver(null);
    if (start.toBox) { objs.get(id).classList.remove('lift', 'to-box'); mode = null; boxStore(id, start.toBox.box, start.toBox.idx); return; } // filed in a box
    pos[id] = pos[id].map((v) => Math.round(v / 20) * 20); // snapped to the floor grid
    if (id === peekId) peekKeep(id); // moved preview: kept on the desk, taken out of the box
    placeObj(id); objs.get(id).classList.remove('lift', 'to-box'); drawMini(); save();
    if (id.startsWith(MB_PFX)) mbOp({ op: 'at', id: mbIdOf(id), x: pos[id][0], y: pos[id][1] });
    mode = null; return;
  }
  if (mode === 'mini') { mode = null; return; }
  pts.delete(e.pointerId);
  if (pts.size === 1) beginPan([...pts.values()][0]);
  else if (pts.size === 0) { mode = null; vp.classList.remove('panning'); release(); }
}
vp.addEventListener('pointerup', endPointer);
// No auto-scroll nor tab opening on middle click
vp.addEventListener('mousedown', (e) => { if (e.button === 1) e.preventDefault(); });
vp.addEventListener('auxclick', (e) => { if (e.button === 1) e.preventDefault(); });
vp.addEventListener('pointercancel', endPointer);
// Double-click on a card: neither controls nor fields, nor selectable text
const DBL_KEEP = 'button,input,textarea,select,a,label,summary,[contenteditable],[role=button]:not(.fcard),.con-rs,' + PI_INERT;
// Is the point on a selectable line of text (direct text of the targeted element, user-select ≠ none)?
function overText(el, x, y) {
  if (getComputedStyle(el).userSelect === 'none') return false;
  const r = document.createRange();
  for (const n of el.childNodes) {
    if (n.nodeType !== 3 || !n.data.trim()) continue;
    r.selectNodeContents(n);
    for (const q of r.getClientRects()) if (x >= q.left - 1 && x <= q.right + 1 && y >= q.top - 1 && y <= q.bottom + 1) return true;
  }
  return false;
}
vp.addEventListener('dblclick', (e) => {
  if (isPhone() || fullId) return;
  if (document.elementFromPoint(e.clientX, e.clientY)?.closest('.con-rs')) { delete sizes.console; $('#o-console').style.height = ''; drawMini(); save(); return; }
  // Element under the pointer: after a drag (setPointerCapture), the dblclick is targeted at #vp
  const t = document.elementFromPoint(e.clientX, e.clientY) || e.target;
  if (!vp.contains(t) || t.closest('.hud,.toast')) return;
  const obj = t.closest('[data-obj]');
  // Floor (outside objects and HUD): "See all", like F on empty space
  if (!obj) return frameAll();
  // Card: frame like F, except on a control or a selectable word (native selection kept)
  if (!objs.has(obj.dataset.obj) || t.closest(DBL_KEEP) || overText(t, e.clientX, e.clientY)) return;
  if (obj.contains(getSelection().anchorNode)) getSelection().removeAllRanges(); // word taken by the browser in a margin
  frameObj(obj.dataset.obj);
});
vp.addEventListener('wheel', (e) => {
  if (isPhone()) return;
  if (fullId) { if (e.ctrlKey) e.preventDefault(); return; }
  const ZONE = '[data-scroll],.task-detail,.q-text,.twin-body';
  if (!e.ctrlKey) for (let sc = e.target.closest(ZONE); sc; sc = sc.parentElement?.closest(ZONE)) if (sc.scrollHeight > sc.clientHeight) return; // native scrolling (a short text inside a zone that scrolls too)
  e.preventDefault();
  zoomWheel(e);
}, { passive: false });
// Notched wheel: one notch = ×1.12, proportional to the jump size, damped animation.
// Touchpad (small continuous deltas): soft two-finger scrolling, pinch (ctrlKey) 1:1.
function zoomWheel(e) {
  let dy = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? vp.clientHeight : 1);
  if (!dy) return;
  const notch = e.deltaMode !== 0 || (Math.abs(dy) >= 50 && Number.isInteger(dy) && !e.deltaX);
  if (notch) zoomBy(-clamp(dy / 100, -4, 4) * STEP, e.clientX, e.clientY, TAU.notch, true);
  else zoomBy(-clamp(dy, -60, 60) * (e.ctrlKey ? 0.01 : 0.002), e.clientX, e.clientY, TAU.smooth);
}
// Safari (macOS): touchpad pinch as gesture* events, without wheel.
let gScale = 1;
vp.addEventListener('gesturestart', (e) => { if (isPhone()) return; e.preventDefault(); gScale = 1; });
vp.addEventListener('gesturechange', (e) => {
  if (isPhone()) return;
  e.preventDefault();
  if (fullId) return;
  zoomBy(Math.log(e.scale / gScale), e.clientX, e.clientY, TAU.smooth); gScale = e.scale;
});
vp.addEventListener('gestureend', (e) => { if (!isPhone()) e.preventDefault(); });

// ---------- right click on the floor ----------
// Right click on the floor (outside objects and HUD), released without moving: floor menu (floorMenuOpen).
// No browser menu on the floor. Phone: nothing (no map).
let rcEndedAt = 0;
const rcOnFloor = (t) => !t.closest('[data-obj],.hud,.toast,#mini,.aside-btn');
function rcWants(e) {
  return (e.pointerType === 'mouse' || e.pointerType === 'pen') && e.button === 2 && BOOT.cls === 'desktop' && rcOnFloor(e.target);
}
function rcBegin(e) {
  e.preventDefault();
  stopAnim();
  mode = 'rclick';
  start = { pid: e.pointerId, sx: e.clientX, sy: e.clientY, moved: false };
  capture(e.pointerId);
}
function rcMove(e) {
  if (e.pointerId === start.pid && !start.moved && Math.hypot(e.clientX - start.sx, e.clientY - start.sy) >= 3) start.moved = true;
}
function rcEnd(cancel) {
  const s = start;
  mode = null; start = null; rcEndedAt = Date.now();
  if (!cancel && !s.moved) floorMenuOpen(s.sx, s.sy);
}
// No browser menu on the floor, nor at the end of a right click (Windows: menu on release)
vp.addEventListener('contextmenu', (e) => {
  if (BOOT.cls !== 'desktop') return;
  if (mode === 'rclick' || Date.now() - rcEndedAt < 400 || rcOnFloor(e.target)) e.preventDefault();
});

// ---------- utilitaires d'affichage ----------
function inline(s) {
  const codes = [];
  return esc(s)
    .replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*(?![\s*])([^*\n]*?[^\s*])\*(?![*\w])/g, '$1<em>$2</em>') // *italic* (not "2 * 3", nor "*.py")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}
// Code block (```…```): wrapper with a "copy" button (click handled by copyClick, further down)
const CP_ICON = '<svg class="cp-i" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M5 15V6.5A2.5 2.5 0 0 1 7.5 4H15"/></svg>' +
  '<svg class="cp-ok" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
// A fence whose whole info string is `run:<machine>` is marked data-run / data-n (n = index among the run blocks of
// the text): the `run` module adds its button there (docs/run.md). Same rule as modules/run/web.py (blocks).
const RUN_MARK = /^run:([\w.-]{1,40})$/;
const codeBlock = (pre, run) => `<div class="cb"${run ? ` data-run="${esc(run[0])}" data-n="${run[1]}"` : ''}>${pre}<button type="button" class="cb-copy" title="${i18n.t('ui.copier')}" aria-label="${i18n.t('ui.copier_le_bloc')}">${CP_ICON}</button></div>`;
function md(src) {
  let html = '', info = '', runs = 0;
  // Split with the info string captured: text, info, code, info (closing fence), text, info, code…
  String(src).split(/```([^\n]*)\n?/).forEach((part, i) => {
    if (i % 2) { info = part; return; }
    if (i % 4 === 2) {
      const m = RUN_MARK.exec(info.trim());
      html += codeBlock(`<pre>${esc(part.replace(/\n$/, ''))}</pre>`, m && [m[1], runs++]);
      return;
    }
    for (const para of part.split(/\n{2,}/)) {
      if (!para.trim()) continue;
      const lines = para.split('\n');
      if (lines.every((l) => l.trim().startsWith('|'))) { html += `<pre>${esc(para)}</pre>`; continue; }
      if (lines.length === 1 && /^#{1,4} /.test(lines[0])) { html += `<h3>${inline(lines[0].replace(/^#+ /, ''))}</h3>`; continue; }
      html += '<p>' + lines.map((l) => inline(l.replace(/^(\s*)[-*] /, '$1• ').replace(/^#{1,4} /, ''))).join('\n') + '</p>';
    }
  });
  return html;
}
// Questions and decisions: same rendering as Maestro's messages. Options written on a
// single line ("A: … / B: …", "A) … B) …", "1) … 2) …") each go on its own line.
function splitOptions(line) {
  if (/(^|\s)A ?: \S/.test(line) && /(^|\s)B ?: \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[A-F] ?: \S)/g, '\n');
  if (/(^|\s)A\) \S/.test(line) && /(^|\s)B\) \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[A-H]\) \S)/g, '\n');
  if (/(^|\s)1\) \S/.test(line) && /(^|\s)2\) \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[1-9]\) \S)/g, '\n');
  return line;
}
const qMd = (s) => md(String(s).trim().split('\n').map(splitOptions).join('\n'));
// Full Markdown for the "document" window: all the file's HTML is escaped, only our
// own tags are produced; links active only for http(s).
function mdInline(s) {
  const codes = [];
  const a = (href, txt) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${txt}</a>`;
  return esc(s)
    .replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`)
    .replace(/!?\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, h) => a(h, t))
    .replace(/!?\[([^\]]+)\]\(([^)\s]+)\)/g, '<span class="md-ref" title="$2">$1</span>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?])/g, (_, p, h) => p + a(h, h))
    .replace(/\*\*(.+?)\*\*|__(.+?)__/g, (_, x, y) => `<strong>${x ?? y}</strong>`)
    .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?![*\w])/g, '$1<em>$2</em>')
    .replace(/(^|\s)_(?!\s)(.+?)_(?=\s|$|[.,;:!?)])/g, '$1<em>$2</em>')
    .replace(/~~(.+?)~~/g, '<del>$1</del>')
    .replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}
const MD = {
  fence: /^\s{0,3}(`{3,}|~{3,})/, head: /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/, hr: /^\s{0,3}([-*_])(\s*\1){2,}\s*$/,
  item: /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/, quote: /^\s{0,3}>\s?/, sep: /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/,
};
const mdCells = (l) => l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));
function mdDoc(src) {
  const L = String(src).replace(/\r\n?/g, '\n').split('\n');
  let html = '', i = 0;
  const isTable = (j) => L[j]?.includes('|') && MD.sep.test(L[j + 1] || '') && L[j + 1].includes('-');
  const starts = (j) => MD.fence.test(L[j]) || MD.head.test(L[j]) || MD.hr.test(L[j]) || MD.item.test(L[j]) || MD.quote.test(L[j]) || isTable(j);
  while (i < L.length) {
    const l = L[i];
    let m;
    if (!l.trim()) { i++; continue; }
    if ((m = MD.fence.exec(l))) {
      const code = [];
      for (i++; i < L.length && !L[i].trimStart().startsWith(m[1]); i++) code.push(L[i]);
      i++;
      html += codeBlock(`<pre><code>${esc(code.join('\n'))}</code></pre>`);
    } else if ((m = MD.head.exec(l))) {
      html += `<h${m[1].length}>${mdInline(m[2])}</h${m[1].length}>`; i++;
    } else if (MD.hr.test(l)) {
      html += '<hr>'; i++;
    } else if (isTable(i)) {
      const al = mdCells(L[i + 1]).map((c) => (c.endsWith(':') ? (c.startsWith(':') ? 'center' : 'right') : ''));
      const row = (cells, tag) => '<tr>' + cells.map((c, k) => `<${tag}${al[k] ? ` style="text-align:${al[k]}"` : ''}>${mdInline(c)}</${tag}>`).join('') + '</tr>';
      html += '<div class="md-table"><table><thead>' + row(mdCells(l), 'th') + '</thead><tbody>';
      for (i += 2; i < L.length && L[i].includes('|') && L[i].trim(); i++) html += row(mdCells(L[i]), 'td');
      html += '</tbody></table></div>';
    } else if (MD.quote.test(l)) {
      const q = [];
      for (; i < L.length && L[i].trim() && (MD.quote.test(L[i]) || !starts(i)); i++) q.push(L[i].replace(MD.quote, ''));
      html += `<blockquote>${mdDoc(q.join('\n'))}</blockquote>`;
    } else if (MD.item.test(l)) {
      // Nested lists from indentation; continuation lines attached to the current item
      const st = [];
      for (; i < L.length; i++) {
        const t = L[i];
        if (!t.trim()) { if (MD.item.test(L[i + 1] || '') || /^\s{2,}\S/.test(L[i + 1] || '')) continue; break; }
        const it = MD.item.exec(t);
        if (!it) {
          if (/^\s/.test(t) || !starts(i)) { html += ' ' + mdInline(t.trim()); continue; }
          break;
        }
        let ind = it[1].replace(/\t/g, '    ').length;
        const top = st[st.length - 1];
        if (top && ind > top.ind && ind < top.ind + 2) ind = top.ind;
        const ol = /\d/.test(it[2]), n = parseInt(it[2], 10), tag = ol ? 'ol' : 'ul';
        // Deeper level, or same level but another list type: we close
        const deeper = () => st[st.length - 1].ind > ind || (st[st.length - 1].ind === ind && st[st.length - 1].tag !== tag);
        while (st.length && deeper()) html += '</li></' + st.pop().tag + '>';
        if (st.length && st[st.length - 1].ind >= ind) html += '</li>';
        else {
          html += ol ? `<ol${n !== 1 ? ` start="${n}"` : ''}>` : '<ul>';
          st.push({ ind, tag });
        }
        const task = /^\[([ xX])\]\s+(.*)$/.exec(it[3]);
        html += task ? `<li class="md-task"><span class="md-box" aria-hidden="true">${task[1] === ' ' ? '☐' : '☑'}</span> ${mdInline(task[2])}` : `<li>${mdInline(it[3])}`;
      }
      while (st.length) html += '</li></' + st.pop().tag + '>';
    } else {
      const p = [];
      for (; i < L.length && L[i].trim() && (!p.length || !starts(i)); i++) p.push(L[i].trim());
      html += '<p>' + p.map(mdInline).join(' ') + '</p>';
    }
  }
  return html;
}
function dur(s) {
  if (s == null) return '';
  if (s < 60) return i18n.t('ui.dur_s', Math.max(1, Math.round(s)));
  if (s < 3600) return i18n.t('ui.dur_min', Math.round(s / 60));
  if (s < 86400) return i18n.t('ui.dur_h', Math.round(s / 3600));
  return i18n.t('ui.dur_d', Math.round(s / 86400));
}
const hhmm = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' }); };
// maestro-events message: "[id] condition met: …" → ids concerned
const evLine = (t) => { const ids = [...t.matchAll(/^- \[([^\]]+)\] ([^:]+)/gm)].map((m) => m[1] + ' (' + m[2].trim() + ')'); return ids.length ? ids.join(', ') : t.slice(0, 80); };
const prettyModel = (m) => { const r = /claude-(\w+)-(\d+)-(\d+)/.exec(m || ''); return r ? r[1][0].toUpperCase() + r[1].slice(1) + ' ' + r[2] + '.' + r[3] : (m || ''); };
const STATES = {
  running: [i18n.t('ui.en_cours'), 'var(--o3)', 'on'], needs_input: [i18n.t('ui.a_decider'), 'var(--sig-t)', 'led-s'], done: [i18n.t('ui.etat_fait'), 'var(--t3)', 'led-t'],
  blocked: [i18n.t('ui.bloquee'), 'var(--sig-t)', 'led-s'], failed: [i18n.t('ui.echec'), 'var(--r3)', 'led-r'], interrupted: [i18n.t('ui.etat_interrompue'), 'var(--r3)', 'led-r'], cancelled: [i18n.t('ui.annulee'), 'var(--lbl)', ''], queued: [i18n.t('ui.en_attente_de_quota'), 'var(--o3)', ''], queued_task: [i18n.t('ui.attend_une_tache'), 'var(--o3)', ''], answered: [i18n.t('ui.repondu'), 'var(--lbl)', ''], dismissed: [i18n.t('ui.classee'), 'var(--lbl)', ''],
  refused: [i18n.t('ui.etat_refuse'), 'var(--lbl)', ''], // chat card of a run_task / follow_up that started nothing
};
// Quota queue and rerouting (dispatch, docs/quota.md); waits_task = follow-up waiting for the task using its session
const waitedTitle = (id) => { const w = taskById()[id]; return w ? taskTitle(w) : id; };
const waitNote = (t) => (t.waits_task ? i18n.t('ui.attend_la_fin_de_0', waitedTitle(t.waits_task)) : t.queued ? i18n.t('ui.en_attente_de_quota_0', t.queued) : '');
const quotaNote = (t, wait = waitNote(t)) => [wait, t.rerouted ? i18n.t('ui.reroutee_depuis_0', t.rerouted) : '', t.waited ? i18n.t('ui.partie_apres_0', dur(t.waited)) : ''].filter(Boolean).join(' · ');
// Lists (history, chat card): why the task failed or waits, on lines of its own that wrap, never cut
const whyHtml = (why) => (why ? `<span class="row-why">${esc(why)}</span>` : '');
const cardWhy = (t) => t.cause || (t.waits_task ? waitNote(t) : '');
const stateKey = (t) => (t.state === 'needs_input' && t.dismissed ? 'dismissed' : t.state === 'needs_input' && t.answered ? 'answered' : t.state === 'running' && t.blocked ? 'blocked' : t.state === 'queued' && t.waits_task ? 'queued_task' : t.state);
// Blocked task: the worker waits for an action from the Director (ATTENTE: line, docs/tasks.md#blocked-tasks); "It's done" = injected
// message containing "[c'est fait]": the block drops at once server-side, the worker checks and resumes
const BLK_ICO = '<path d="M18 11V6a2 2 0 0 0-4 0v5M14 10V4a2 2 0 0 0-4 0v6M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/>';
const blkIco = (cls = 'bico') => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${BLK_ICO}</svg>`;
const blkDoneBtn = (id, action) => `<button type="button" class="key blk-done" data-blk-done="${esc(id)}" data-act="${esc(action || '')}" title="${i18n.t('ui.prevenir_le_lead_que_laction_est')}">${i18n.t('ui.cest_fait')}</button>`;
const blkBand = (t) => (t && t.state === 'running' && t.blocked ? `<div class="twin-blk" role="status">${blkIco()}<div class="tx"><div class="bact"><b>${i18n.t('ui.a_toi')}</b>${esc(t.blocked.action)}</div><div class="sub">${i18n.t('ui.bloquee_depuis_le_lead_attend_et', hhmm(new Date(t.blocked.since * 1000).toISOString()))}</div></div>${blkDoneBtn(t.id, t.blocked.action)}</div>` : '');
async function blkDone(b) {
  if (b.disabled) return;
  b.disabled = true;
  const act = b.dataset.act;
  try {
    await post('/api/task/follow-up', { id: b.dataset.blkDone, text: i18n.marker('done') + ' ' + (act ? i18n.t('ui.le_director_a_fait_laction_1', act) : i18n.t('ui.le_director_a_fait_laction_0')) });
    toast(i18n.t('ui.signale_au_lead_il_verifie_et'));
    poll();
  } catch (err) { toast(i18n.t('ui.non_envoye_0', err.message)); b.disabled = false; }
}
// ---------- attachments: files produced by a task, copied from the PC on demand ----------
const fileUrl = (task, n) => `/api/file?task=${encodeURIComponent(task)}&n=${n}`;
// Director attachment (input area): saved on the homelab, served by "date/name" (rel)
const upUrl = (rel) => `/api/upload?f=${encodeURIComponent(rel)}`;
// rel "h:…": document written by Maestro under ~/.dispatch/files on the homelab (same route, read-only)
const relLbl = (f) => (String(f.rel || '').startsWith('h:') ? 'homelab' : i18n.t('ui.piece_jointe_du_director'));
function attHtml(task, files, machine, cls = '') {
  return `<div class="atts${cls}">` + files.map((f) => {
    const ft = f.task || task, src = f.rel ? upUrl(f.rel) : fileUrl(ft, f.n);
    const data = `data-att-task="${esc(ft)}" data-att-n="${f.n}" data-inline="${f.inline ? 1 : 0}" data-att-name="${esc(f.name)}" ` +
      `data-att-ext="${esc(f.ext)}" data-att-kind="${esc(f.kind)}" data-att-machine="${esc(f.machine || machine || '')}" data-att-rel="${esc(f.rel || '')}" data-att-doc="${esc(f.doc || '')}" title="${esc(f.path)}"`;
    const badge = `<span class="att-ico">${esc((f.ext || '?').slice(0, 4).toUpperCase())}</span><span class="att-name">${esc(f.name)}</span>`;
    if (AUDIO_EXT.has(f.ext)) return audChip(src, f, data, badge); // ▶ / ❚❚, time, bar; the name opens the window
    if (VIDEO_EXT.has(f.ext)) { // thumbnail (middle frame) + ▶; click = full-screen viewer
      const th = vthumbs.get(src);
      return `<div class="att-vid"><button type="button" class="att att-vthumb${th === 'none' ? ' vt-none' : ''}" ${data} aria-label="${i18n.t('ui.lire_en_grand', esc(f.name))}">` +
        `<span class="vt-pic">${th === 'none' ? '' : `<img class="vt-img" alt="" loading="lazy" draggable="false" data-vsrc="${src}" src="${typeof th === 'string' ? th : src + '&thumb=1'}">`}` +
        `<span class="vt-play" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24"><path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/></svg></span></span>` +
        `<span class="att-vid-bar">${badge}</span></button>` +
        `<div class="att-vmsg"${vtWhy.has(src) ? '' : ' hidden'}>${esc(vtWhy.get(src) || '')}</div></div>`;
    }
    if (f.dvFrame !== undefined && HTML_EXT.has(f.ext)) return dvHtmlTile(f, src, data, badge); // "To decide" strip: board preview
    return f.kind === 'image'
      ? `<button type="button" class="att att-img" ${data}><img loading="lazy" alt="${esc(f.name)}" src="${src}">${badge}</button>`
      : `<button type="button" class="att" ${data}>${badge}</button>`;
  }).join('') + '</div>';
}
// A click opens the file in a window placed on the map (movable, resizable object)
const MD_EXT = new Set(['md', 'markdown']);
const TEXT_EXT = new Set(['txt', 'log', 'json', 'jsonl', 'csv', 'tsv', 'xml', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'py', 'js', 'ts',
  'rs', 'cs', 'cpp', 'c', 'h', 'hpp', 'sh', 'ps1', 'bat', 'sql', 'diff', 'patch', 'shader', 'hlsl', 'glsl', 'wgsl']);
const HTML_EXT = new Set(['html', 'htm']); // web/files.py HTML_VIEW
const htmlView = (f) => HTML_EXT.has(f.ext) && !!f.task && !f.rel && !f.url; // task file: the server renders it in a CSP sandbox (&view=1)
// HTML page: own sandbox of the frame (no script) + the server's
function htmlFrame(f, url, cls) {
  const fr = Object.assign(document.createElement('iframe'), { className: cls, title: f.name, src: url + '&view=1', referrerPolicy: 'no-referrer' });
  fr.setAttribute('sandbox', '');
  return fr;
}
const TEXT_MAX = 2 * 1024 * 1024;
const VIDEO_EXT = new Set(['mp4', 'webm', 'mov']); // web/files.py VIDEOS
const AUDIO_EXT = new Set(['wav', 'mp3', 'ogg', 'oga', 'opus', 'flac', 'm4a']); // web/files.py AUDIOS
const viewOf = (f) => (f.kind === 'image' ? 'image' : htmlView(f) ? 'html' : VIDEO_EXT.has(f.ext) ? 'video' : AUDIO_EXT.has(f.ext) ? 'audio' : f.ext === 'pdf' ? 'pdf' : MD_EXT.has(f.ext) ? 'md' : TEXT_EXT.has(f.ext) ? 'text' : 'other');
// Identity of a document card: canonical key given by the server (f.doc = f:<task>:<n>
// of its first delivery); the same document delivered again (same path, or same name in a task's follow-up)
// = the same card, in several versions. Without doc (older server): the delivery itself.
const winId = (f) => (f.rel ? `u:${f.rel}` : f.doc || `f:${f.task}:${f.n}`);
// Versions of a document [{task, n, at, path}] (oldest first), from the survey's files; failing that, those
// kept in the window. Index rebuilt at each survey.
let docIdx = null, docIdxOf = null;
function docVers(id) {
  let st = null;
  try { st = D; } catch (e) { /* layout restoration: survey not yet declared */ }
  if (!st) return wins[id]?.vers || null;
  if (docIdxOf !== st) {
    docIdx = new Map(); docIdxOf = st;
    const add = (fl) => { for (const f of fl || []) if (f.doc && f.vers && (docIdx.get(f.doc)?.length || 0) < f.vers.length) docIdx.set(f.doc, f.vers); };
    for (const t of [...(st.tasks || []), ...(st.older || [])]) add(t.files);
    for (const it of st.chat || []) add(it.files);
  }
  return docIdx.get(id) || wins[id]?.vers || null;
}
// Version shown by window id: pinned (wins[id].v = "task:n") otherwise the most recent; → {task, n}
function docShown(id) {
  const w = wins[id], vs = docVers(id);
  if (!vs || vs.length < 2) return { task: w.task, n: w.n };
  const pin = w.v && vs.find((x) => `${x.task}:${x.n}` === w.v);
  return pin || vs[vs.length - 1];
}
// ---------- sounds: one shared player (aud.el, never in the page) so that a re-render of the thread or of a task
// window (innerHTML) never stops playback; the chips only show its state (audPaint). Started inside the tap (iOS).
const aud = { el: new Audio(), src: '', dur: new Map(), why: new Map(), q: [], tried: new Set(), probing: false, soon: 0, retry: 0 };
const mmss = (s) => (Number.isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '–:––');
const AUD_PLAY = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15L19.5 12z" fill="currentColor"/></svg>';
const AUD_PAUSE = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4.5h4v15H6zM14 4.5h4v15h-4z" fill="currentColor"/></svg>';
function audState(src) {
  const a = aud.el, on = aud.src === src, d = on && Number.isFinite(a.duration) ? a.duration : aud.dur.get(src);
  return { playing: on && !a.paused && !a.ended, t: on ? a.currentTime : 0, d, pc: d ? Math.min(100, (100 * (on ? a.currentTime : 0)) / d) : 0 };
}
const audTime = (s) => (s.t ? `${mmss(s.t)} / ${mmss(s.d)}` : mmss(s.d));
const audLbl = (s, name) => (s.playing ? i18n.t('ui.pause_0', name) : i18n.t('ui.ecouter_0', name));
function audChip(src, f, data, badge) {
  const s = audState(src), why = aud.why.get(src) || '';
  audSoon();
  return `<div class="att-aud${s.playing ? ' playing' : ''}" data-asrc="${esc(src)}">` +
    `<button type="button" class="aud-play" data-aud="${esc(src)}" data-p="${s.playing}" aria-label="${esc(audLbl(s, f.name))}">${s.playing ? AUD_PAUSE : AUD_PLAY}</button>` +
    `<button type="button" class="att att-aname" ${data}>${badge}</button><span class="aud-time">${audTime(s)}</span>` +
    `<span class="aud-bar" data-aud-seek="${esc(src)}" aria-hidden="true"><i style="width:${s.pc}%"></i></span>` +
    `<div class="aud-msg"${why ? '' : ' hidden'}>${esc(why)}</div></div>`;
}
function audPaint() {
  for (const c of document.querySelectorAll('.att-aud')) {
    const src = c.dataset.asrc, s = audState(src), why = aud.why.get(src) || '', b = c.querySelector('.aud-play'), m = c.querySelector('.aud-msg');
    c.classList.toggle('playing', s.playing);
    if (b.dataset.p !== String(s.playing)) {
      b.dataset.p = s.playing; b.innerHTML = s.playing ? AUD_PAUSE : AUD_PLAY;
      b.setAttribute('aria-label', audLbl(s, c.querySelector('.att-aname')?.dataset.attName || ''));
    }
    c.querySelector('.aud-time').textContent = audTime(s);
    c.querySelector('.aud-bar i').style.width = s.pc + '%';
    m.textContent = why; m.hidden = !why;
  }
}
for (const ev of ['play', 'pause', 'ended', 'timeupdate', 'durationchange', 'emptied']) {
  aud.el.addEventListener(ev, () => { if (aud.src && Number.isFinite(aud.el.duration)) aud.dur.set(aud.src, aud.el.duration); audPaint(); });
}
function audToggle(src) {
  const a = aud.el;
  if (aud.src === src && a.getAttribute('src') && !aud.why.get(src)) { if (a.paused || a.ended) a.play().catch(() => {}); else a.pause(); return; }
  clearTimeout(aud.retry); aud.why.delete(src);
  aud.src = src; a.src = src; a.play().catch(() => {}); // in the tap itself: iOS refuses a play() after an await
  audPaint();
}
// Error: same reasons as a video; a copy from the PC longer than COPY_WAIT (202) → retried every 3 s
aud.el.addEventListener('error', async () => {
  const src = aud.src, a = aud.el;
  if (!src || a.getAttribute('src') !== src) return;
  const me = vidErr(a);
  let why = i18n.t('ui.son_illisible_0', me ? ' (' + me + ')' : '');
  try {
    const r = await fetch(src + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
    if (aud.src !== src) return;
    if (r.status === 202) {
      aud.why.set(src, i18n.t('ui.copie_depuis_le_pc_en_cours_1')); audPaint();
      aud.retry = setTimeout(() => { if (aud.src === src) { aud.why.delete(src); a.src = src; a.play().catch(() => {}); audPaint(); } }, 3000);
      return;
    }
    if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
  } catch (e) { why = e.message; }
  if (aud.src === src) { aud.why.set(src, why); audPaint(); }
});
// Duration of the chips not played yet: metadata read one file at a time (copies it from the PC, like a video thumbnail)
function audSoon() { if (!aud.soon) aud.soon = setTimeout(audProbe, 60); }
function audProbe() {
  aud.soon = 0;
  for (const c of document.querySelectorAll('.att-aud')) { const s = c.dataset.asrc; if (!aud.tried.has(s)) { aud.tried.add(s); aud.q.push(s); } }
  if (aud.probing) return;
  const s = aud.q.shift(); if (!s) return;
  if (aud.dur.has(s)) { audProbe(); return; }
  aud.probing = true;
  const p = new Audio();
  const done = (d) => {
    clearTimeout(to); p.onloadedmetadata = p.onerror = null; p.removeAttribute('src'); p.load(); aud.probing = false;
    if (Number.isFinite(d) && !aud.dur.has(s)) aud.dur.set(s, d);
    audPaint(); audSoon();
  };
  const to = setTimeout(() => done(NaN), 60000); // iOS ignores preload: never stuck on one file
  p.onloadedmetadata = () => done(p.duration); p.onerror = () => done(NaN);
  p.preload = 'metadata'; p.src = s;
}
document.addEventListener('click', (e) => {
  const p = e.target.closest('[data-aud]');
  if (p) { audToggle(p.dataset.aud); return; }
  const bar = e.target.closest('[data-aud-seek]'), a = aud.el;
  if (bar && bar.dataset.audSeek === aud.src && Number.isFinite(a.duration)) {
    const r = bar.getBoundingClientRect();
    a.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * a.duration;
  }
});
// One sound at a time: a window's player pauses the shared one, and the other way round
document.addEventListener('play', (e) => {
  if (e.target === aud.el) { for (const m of document.querySelectorAll('audio.win-audio')) m.pause(); } else if (e.target.matches?.('audio.win-audio')) aud.el.pause();
}, true);
// Native player of a window or of the viewer, with the reason in place of it (copy in progress: retried every 3 s)
function audBox(f, url, msg, autoplay) {
  const box = Object.assign(document.createElement('div'), { className: 'win-aud' });
  const a = Object.assign(document.createElement('audio'), { className: 'win-audio', controls: true, preload: 'metadata', src: url });
  a.onerror = async () => {
    if (!a.getAttribute('src') || !a.isConnected) return;
    const me = vidErr(a);
    let why = i18n.t('ui.son_illisible_0', me ? ' (' + me + ')' : '');
    try {
      const r = await fetch(url + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (r.status === 202) {
        msg(i18n.t('ui.copie_depuis_le_pc_en_cours_1'));
        setTimeout(() => { if (a.getAttribute('src') === url) a.src = url; }, 3000);
        return;
      }
      if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
      else if (!box.querySelector('.win-dl')) box.append(Object.assign(document.createElement('a'), { className: 'key hot win-dl', href: url, download: f.name, textContent: i18n.t('ui.telecharger_0', f.name) }));
    } catch (e) { why = e.message; }
    msg(why);
  };
  box.append(Object.assign(document.createElement('div'), { className: 'win-aud-name', textContent: f.name }), a);
  if (autoplay) a.play().catch(() => {});
  return box;
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-att-task]'); if (!b) return;
  e.stopPropagation();
  if (b.dataset.attKind === 'image') { // full-screen viewer, with the other images of the same message / the same task
    const imgs = [...(b.closest('.atts') || b.parentNode).querySelectorAll('[data-att-kind="image"]')];
    lbOpen(imgs.map(attOf), Math.max(0, imgs.indexOf(b)));
    return;
  }
  if (VIDEO_EXT.has(b.dataset.attExt)) { lbOpen([attOf(b)], 0); return; } // video thumbnail: large playback
  if (HTML_EXT.has(b.dataset.attExt) && b.closest('.dv') && !b.dataset.attRel) { lbOpen([attOf(b)], 0); return; } // board: sandboxed, full screen
  openWin(attOf(b), false, false, true);
}, true);
const attOf = (b) => {
  const s = b.dataset;
  return { task: s.attTask, n: +s.attN, name: s.attName, ext: s.attExt, kind: s.attKind, inline: s.inline === '1', machine: s.attMachine, path: b.title, rel: s.attRel || undefined, doc: s.attDoc || undefined };
};
// ---------- visuals of a decision ("To decide" description, docs/registry-desk.md#visuals-of-a-decision) ----------
// Files cited by the linked task (FICHIER: / OUVRIR: lines of its report) and by the task ids quoted in the question:
// one compact row (pictures, videos, HTML boards, then other files), click = viewer / window, nothing copied until shown
// (pictures lazy, boards in a lazy sandboxed frame served with &view=1, web/files.py HTML_VIEW_CSP).
const DV_MAX = 8, DV_TASKS = 3, DV_FRAMES = 2; // tiles shown (then "+n"), tasks read per decision, live board previews
const DV_ID = /\b\d{4}-\d{6}-[0-9a-f]{4}\b/g; // dispatch new_task_id
const dvFetched = new Map(); // task outside the survey → {files, machine} from /api/task/<id>; null = asked (once per page)
function dvTask(id) {
  const t = taskById()[id] || (D?.older || []).find((x) => x.id === id);
  if (t) return { files: t.files || [], machine: t.machine };
  if (dvFetched.has(id)) return dvFetched.get(id);
  dvFetched.set(id, null);
  fetch('/api/task/' + encodeURIComponent(id), { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d?.files?.length) return;
    dvFetched.set(id, { files: d.files, machine: d.machine });
    qRender();
  }).catch(() => {});
  return null;
}
const dvRank = (f) => (f.kind === 'image' ? 0 : VIDEO_EXT.has(f.ext) ? 1 : HTML_EXT.has(f.ext) ? 2 : 3);
function dvList(task, text) {
  const ids = [...new Set([task, ...(String(text || '').match(DV_ID) || [])].filter(Boolean))].slice(0, DV_TASKS), out = [];
  for (const id of ids) for (const f of dvTask(id)?.files || []) out.push({ ...f, task: id, machine: dvTask(id).machine });
  return out.map((f, i) => [f, i]).sort((a, b) => dvRank(a[0]) - dvRank(b[0]) || a[1] - b[1]).map((x) => x[0]);
}
// skip: "task:n" of the files already shown on the card (decision-view.js)
function dvHtml(task, text, skip) {
  const all = dvList(task, text).filter((f) => !skip?.has(`${f.task}:${f.n}`));
  if (!all.length) return '';
  let frames = 0;
  const shown = all.slice(0, DV_MAX).map((f) => (HTML_EXT.has(f.ext) ? { ...f, dvFrame: frames++ < DV_FRAMES } : f)), more = all.length - shown.length;
  return `<div class="dv" role="group" aria-label="${i18n.t('ui.dv_visuels')}">${attHtml('', shown, '', ' dv-strip')}` +
    (more ? `<button type="button" class="q-more dv-more" data-open-task="${esc(task || shown[0].task)}" title="${i18n.t('ui.dv_tout_voir')}">+${more}</button>` : '') + '</div>';
}
function dvHtmlTile(f, src, data, badge) {
  const fr = f.dvFrame && !f.rel ? `<iframe class="dv-frame" sandbox="" loading="lazy" tabindex="-1" aria-hidden="true" referrerpolicy="no-referrer" src="${src}&view=1"></iframe>` : '';
  return `<div class="dv-html${fr ? '' : ' dv-nof'}">${fr}<button type="button" class="att dv-cover" ${data} aria-label="${i18n.t('ui.dv_ouvrir_planche', esc(f.name))}">${badge}</button></div>`;
}
// ---------- video thumbnails ----------
// <img> → /api/file…&thumb=1 (server cache, ffmpeg); 404 (no ffmpeg) → image grabbed here: hidden <video>, middle of
// the duration, canvas → JPEG, shown right away and sent to the server (POST /api/file/thumb) for later renders and PCs.
// vthumbs: video src → blob URL of the grabbed image, 'none' (failure: dark tile + reason), Promise (in progress).
const vthumbs = new Map(), vtWhy = new Map();
const VT_W = 480;
function vthumbGrab(src) {
  return new Promise((ok, ko) => {
    const v = Object.assign(document.createElement('video'), { muted: true, preload: 'auto', playsInline: true });
    let done = false;
    const end = (fn, x) => { if (done) return; done = true; clearTimeout(t); v.removeAttribute('src'); v.load(); fn(x); };
    const t = setTimeout(() => end(ko, new Error(i18n.t('ui.delai_depasse'))), 45000);
    v.onerror = () => end(ko, new Error(i18n.t('ui.video_illisible')));
    v.onloadedmetadata = () => {
      if (Number.isFinite(v.duration) && v.duration > 0) { v.currentTime = v.duration / 2; return; }
      v.currentTime = 1e9; // WebM without duration (MediaRecorder): seeking to the end makes it known
      v.ondurationchange = () => { if (Number.isFinite(v.duration)) { v.ondurationchange = null; v.currentTime = v.duration / 2; } };
    };
    v.onseeked = () => {
      if (!Number.isFinite(v.duration) || Math.abs(v.currentTime - v.duration / 2) > 0.5 + v.duration * 0.05) return;
      const w = Math.min(VT_W, v.videoWidth || VT_W), h = Math.round(w * (v.videoHeight || 9) / (v.videoWidth || 16));
      const c = Object.assign(document.createElement('canvas'), { width: w, height: h });
      c.getContext('2d').drawImage(v, 0, 0, w, h);
      c.toBlob((bl) => (bl ? end(ok, bl) : end(ko, new Error(i18n.t('ui.image_vide')))), 'image/jpeg', 0.8);
    };
    v.src = src;
  });
}
// Status of the file: 202 = first copy from the PC still running, the video is not unreadable, only not there yet
async function vthumbStatus(src) {
  try { return (await fetch(src + '&check=1', { cache: 'no-store' })).status; } catch { return 0; }
}
async function vthumbMake(src) {
  try {
    let bl, last = false; // last: the copy may have ended between the failure and the question, one more reading
    for (const end = Date.now() + 15 * 60e3; !bl;) {
      try { bl = await vthumbGrab(src); } catch (e) {
        const s = Date.now() > end || last ? 0 : await vthumbStatus(src);
        if (s !== 200 && s !== 202) throw e;
        last = s === 200;
        if (!last) await new Promise((r) => setTimeout(r, 3000));
      }
    }
    const url = URL.createObjectURL(bl);
    vthumbs.set(src, url);
    const q = src.split('?')[1] || '';
    fetch('/api/file/thumb?' + q, { method: 'POST', headers: { 'X-Maestro': '1', 'Content-Type': 'image/jpeg' }, body: bl }).catch(() => {});
    return url;
  } catch (e) {
    vthumbs.set(src, 'none');
    return 'none';
  }
}
async function vthumbFail(img) {
  const src = img.dataset.vsrc;
  if (!vthumbs.has(src)) vthumbs.set(src, vthumbMake(src));
  const url = await vthumbs.get(src);
  if (url === 'none' && img.classList.contains('bv-m')) BV.noThumb(src); // decision card: reason and « Retry »
  // the thread may have been rewritten meanwhile: all the thumbnails of this video
  for (const im of document.querySelectorAll('img.vt-img')) {
    if (im.dataset.vsrc !== src) continue;
    if (url !== 'none') { if (im.src !== url) im.src = url; continue; }
    const btn = im.closest('.att-vthumb'), box = im.closest('.att-vid');
    btn?.classList.add('vt-none'); im.remove();
    vthumbWhy(box, src);
  }
}
async function vthumbWhy(box, src) { // reason under the tile: file not retrieved (PC off, too large…) or unreadable
  const m = box?.querySelector('.att-vmsg'); if (!m || !m.hidden) return;
  let why = i18n.t('ui.apercu_impossible_video_illisible_dans_c');
  try { const r = await fetch(src + '&check=1', { cache: 'no-store' }); const d = await r.json().catch(() => ({})); if (!r.ok) why = i18n.t('ui.fichier_non_recupere_0', d.error || i18n.t('ui.erreur_0', r.status)); } catch (err) { why = err.message; }
  vtWhy.set(src, why); m.textContent = why; m.hidden = false;
}
document.addEventListener('error', (e) => { if (e.target.classList?.contains('vt-img') && !e.target.src.startsWith('blob:')) vthumbFail(e.target); }, true);
// ---------- image viewer (#lb): full screen, outside the map ----------
// Size: fitted to the screen (margin), never enlarged beyond actual size; click on the image =
// actual size (scrolling) / back. ‹ › and ← →: previous / next image; finger swipe;
// Esc, × or click outside: close. Non-image files do not enter the list.
const lb = { el: $('#lb'), img: $('#lb-img'), vid: $('#lb-vid'), stage: $('#lb-stage'), msg: $('#lb-msg'), doc: $('#lb-doc'), list: [], i: 0, back: null };
const lbUrl = (f) => f.url || (f.rel ? upUrl(f.rel) : fileUrl(f.task, f.n)); // url: media outside tasks (module)
function lbOpen(list, i) {
  if (!list.length) return;
  lb.list = list;
  if (lb.el.hidden) lb.back = document.activeElement;
  lb.el.hidden = false;
  lb.el.classList.toggle('lb-multi', list.length > 1);
  lbShow(i);
  if (!lb.el.contains(document.activeElement)) lb.el.focus({ preventScroll: true }); // video: focus already on the player
}
function lbClose() {
  if (lb.el.hidden) return;
  lb.el.hidden = true; lb.img.removeAttribute('src'); lb.list = []; lb.doc.replaceChildren(); lb.el.classList.remove('lb-file');
  lbVidStop();
  lb.back?.focus?.({ preventScroll: true }); lb.back = null;
}
function lbShow(i) {
  const n = lb.list.length;
  lb.i = (i + n) % n;
  const f = lb.list[lb.i], url = lbUrl(f);
  $('#lb-count').textContent = n > 1 ? `${lb.i + 1} / ${n}` : '';
  $('#lb-name').textContent = f.name; $('#lb-name').title = f.path || f.name;
  $('#lb-sub').textContent = f.sub || (f.rel ? relLbl(f) : f.machine || '');
  $('#lb-plan').hidden = !!f.url; // media outside tasks (module): no window on the map
  lb.el.classList.remove('lb-real', 'lb-ready');
  lb.msg.hidden = false; lb.msg.textContent = f.rel || f.url ? i18n.t('ui.chargement') : i18n.t('ui.copie_depuis', f.via || f.machine || i18n.t('ui.la_machine'));
  lb.img.alt = f.name;
  const isVid = VIDEO_EXT.has(f.ext), isFile = !isVid && (f.kind === 'pdf' || f.kind === 'other'); // opt-in: module media (no kind) stay images
  lb.el.classList.toggle('lb-video', isVid);
  lb.el.classList.toggle('lb-file', isFile);
  lb.doc.replaceChildren();
  if (isFile) { lbDoc(f, url); return; }
  $('#lb-plan').title = isVid ? i18n.t('ui.poser_la_video_sur_le_plan') : i18n.t('html.poser_limage_sur_le_plan_dans');
  if (isVid) { lbVideo(f, url); return; }
  lbVidStop();
  lb.img.onload = () => {
    if (lb.list[lb.i] !== f) return;
    lb.msg.hidden = true; lb.el.classList.add('lb-ready');
    // actual size only useful if the image was downscaled
    lb.el.classList.toggle('lb-zoomable', lb.img.naturalWidth > lb.img.clientWidth + 1 || lb.img.naturalHeight > lb.img.clientHeight + 1);
    for (const d of [1, -1]) if (n > 1) new Image().src = lbUrl(lb.list[(lb.i + d + n) % n]); // neighbors ahead of time
  };
  lb.img.onerror = async () => {
    if (lb.list[lb.i] !== f) return;
    let why = i18n.t('ui.image_illisible'), here = false; // here: the file is there, only not readable → download
    try { const r = await fetch(url + '&check=1', { cache: 'no-store' }); const d = await r.json().catch(() => ({})); here = r.ok; if (!r.ok) why = d.error || i18n.t('ui.erreur_0', r.status); } catch (e) { why = e.message; }
    if (lb.list[lb.i] === f) lb.msg.replaceChildren(here ? fileCard(f, url, why) : i18n.t('ui.fichier_non_recupere_1', why));
  };
  lb.img.src = url;
}
// Video in the viewer (feed thumbnail clicked): native player, started right away (the Director's click counts as a gesture)
function lbVideo(f, url) {
  const v = lb.vid;
  lb.img.removeAttribute('src');
  v.onloadeddata = () => { if (lb.list[lb.i] !== f) return; lb.msg.hidden = true; lb.el.classList.add('lb-ready'); };
  v.onerror = async () => {
    if (lb.list[lb.i] !== f || !v.getAttribute('src')) return;
    const me = vidErr(v);
    let why = i18n.t('ui.video_illisible_dans_ce_navigateur') + (me ? ' (' + me + ')' : ''), here = false;
    try {
      const r = await fetch(url + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (r.status === 202) { // large file: copy from the PC in progress, the player is restarted until it is done
        lb.msg.hidden = false; lb.msg.textContent = i18n.t('ui.copie_depuis_le_pc_en_cours_0');
        setTimeout(() => { if (lb.list[lb.i] === f && v.getAttribute('src') === url) { v.src = url; v.play().catch(() => {}); } }, 3000);
        return;
      }
      here = r.ok;
      if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
    } catch (e) { why = e.message; }
    if (lb.list[lb.i] === f) { lb.msg.hidden = false; lb.msg.replaceChildren(here ? fileCard(f, url, why) : why); }
  };
  v.dataset.vkey = url;
  v.src = url;
  v.play().catch(() => {}); // playback refused (sound without a gesture): the controls stay in place
  v.focus({ preventScroll: true }); // Espace = lecture / pause
}
// PDF or other file in the viewer: PDF frame (computer), card handing the file to the system (touch screen: no PDF
// in a frame, see pdfFrameOk), text / Markdown read in place, download card for the rest
const pdfFrameOk = () => !touchUi();
function fileCard(f, url, text, label) {
  const box = Object.assign(document.createElement('div'), { className: 'win-msg' });
  box.append(text, Object.assign(document.createElement('a'), { className: 'key hot win-dl', href: url, download: f.name, textContent: label || i18n.t('ui.telecharger_0', f.name) }));
  return box;
}
async function lbDoc(f, url) {
  lbVidStop(); lb.img.removeAttribute('src');
  const here = () => lb.list[lb.i] === f && !lb.el.hidden;
  const done = (node) => { if (!here()) return; lb.doc.replaceChildren(node); lb.msg.hidden = true; lb.el.classList.add('lb-ready'); };
  if (f.ext === 'pdf' && !pdfFrameOk()) { done(fileCard(f, url, i18n.t('ui.pdf_telephone'), i18n.t('ui.ouvrir_dans_le_lecteur'))); return; }
  if (f.ext === 'pdf') {
    const fr = Object.assign(document.createElement('iframe'), { className: 'lb-frame', title: f.name, src: url });
    lb.doc.replaceChildren(fr);
    fr.onload = () => { if (here()) { lb.msg.hidden = true; lb.el.classList.add('lb-ready'); } };
    return;
  }
  if (AUDIO_EXT.has(f.ext)) { // link to a sound in a message: player in the viewer, started by the click
    done(audBox(f, url, (text) => { if (here()) { lb.msg.hidden = false; lb.msg.textContent = text; } }, true));
    return;
  }
  if (htmlView(f)) {
    const fr = htmlFrame(f, url, 'lb-frame lb-html');
    lb.doc.replaceChildren(fr);
    fr.onload = () => { if (here()) { lb.msg.hidden = true; lb.el.classList.add('lb-ready'); } };
    return;
  }
  if (MD_EXT.has(f.ext) || TEXT_EXT.has(f.ext)) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(i18n.t('ui.erreur_0', r.status));
      if (+(r.headers.get('Content-Length') || 0) > TEXT_MAX) throw Object.assign(new Error(), { big: true });
      const text = await r.text();
      let node;
      if (MD_EXT.has(f.ext)) { node = document.createElement('article'); node.className = 'win-md'; node.innerHTML = mdDoc(text); } // mdDoc() escapes all HTML
      else { node = document.createElement('pre'); node.className = 'win-pre'; node.textContent = text; }
      done(node);
    } catch (e) {
      done(e.big ? fileCard(f, url, i18n.t('ui.trop_long_pour_etre_affiche_ici')) : fileCard(f, url, i18n.t('ui.fichier_non_recupere_1', e.message)));
    }
    return;
  }
  done(fileCard(f, url, i18n.t('ui.apercu_impossible_pour_ce_type_de')));
}
// Player error (MediaError) in plain text: shown to the Director and passed to the server in the check (&err=…,
// visible in the maestro-web journal) to find out why a browser refused a video
const VID_ERR = { 1: i18n.t('ui.arretee'), 2: i18n.t('ui.reseau'), 3: i18n.t('ui.decodage'), 4: i18n.t('ui.format_non_pris_en_charge') };
const vidErr = (v) => { const e = v.error; return e ? [VID_ERR[e.code] || 'code ' + e.code, (e.message || '').slice(0, 160)].filter(Boolean).join(' : ') : ''; };
const vidErrQ = (me) => (me ? '&err=' + encodeURIComponent(me) : '');
function lbVidStop() {
  const v = lb.vid; if (!v.getAttribute('src')) return;
  v.pause(); v.removeAttribute('src'); v.load();
}
function lbStep(d) { if (lb.list.length > 1) lbShow(lb.i + d); }
$('#lb-prev').onclick = () => lbStep(-1);
$('#lb-next').onclick = () => lbStep(1);
$('#lb-x').onclick = lbClose;
$('#lb-plan').onclick = () => { const f = lb.list[lb.i]; lbClose(); if (f) openWin(f, false, false, true); };
lb.stage.addEventListener('click', (e) => {
  if (lb.swiped) { lb.swiped = false; return; }
  if (e.target === lb.vid || e.target.closest('.win-dl')) return; // video controls, download
  if (lb.doc.contains(e.target) && e.target !== lb.doc) return; // PDF, text, card
  if (e.target !== lb.img) { lbClose(); return; } // click beside the image
  if (!lb.el.classList.contains('lb-real') && !lb.el.classList.contains('lb-zoomable')) return;
  const r = lb.img.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
  const real = lb.el.classList.toggle('lb-real');
  if (real) { // keep the clicked point under the pointer
    lb.stage.scrollLeft = fx * lb.img.offsetWidth - (e.clientX - lb.stage.getBoundingClientRect().left);
    lb.stage.scrollTop = fy * lb.img.offsetHeight - (e.clientY - lb.stage.getBoundingClientRect().top);
  }
});
// Finger swipe (screen-fitted image only: at actual size, the finger scrolls)
lb.stage.addEventListener('touchstart', (e) => {
  lb.t0 = e.touches.length === 1 && !lb.el.classList.contains('lb-real') ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
}, { passive: true });
lb.stage.addEventListener('touchend', (e) => {
  const t = lb.t0, c = e.changedTouches[0]; lb.t0 = null;
  if (!t || !c) return;
  const dx = c.clientX - t.x, dy = c.clientY - t.y;
  if (Math.abs(dx) > 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) { lb.swiped = true; setTimeout(() => { lb.swiped = false; }, 400); lbStep(dx < 0 ? 1 : -1); }
}, { passive: true });
document.addEventListener('keydown', (e) => {
  if (lb.el.hidden || e.isComposing) return;
  if (e.key === 'Escape') lbClose();
  else if (lb.list.length < 2 && (lb.el.classList.contains('lb-video') || lb.el.classList.contains('lb-file'))) return; // ← → = skip forward / back in the video, scroll in a text
  else if (e.key === 'ArrowLeft') lbStep(-1);
  else if (e.key === 'ArrowRight') lbStep(1);
  else return;
  e.preventDefault(); e.stopPropagation();
}, true);
// Placement of a window that opens: at the center of the view, cascading,
// overlaps allowed — but never over an input field (Producer's writing area, replies, meeting…),
// especially the one with focus. Costs in order: focused field ≫ other field ≫ console ≫ off-screen ≫ distance.
const WIN_KEEP = ['console']; // avoided entirely (conversation with the Producer) as long as there is room
const FIELD_SEL = 'textarea, input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button]):not([type=submit]):not([type=range]), [contenteditable=""], [contenteditable="true"]';
const isField = (e) => !!e?.matches?.(FIELD_SEL) && !e.disabled && !e.readOnly;
// Input areas (map coordinates) of all placed objects, collapsed windows excluded: the field and its
// form (send buttons), clipped to the object's frame; focus = the page's active field
function fieldZones() {
  const out = [], act = document.activeElement;
  for (const [id, o] of objs) {
    if (wins[id]?.min || !pos[id] || id === fullId) continue;
    const box = rectOf(id), or = o.getBoundingClientRect(), k = or.width / box.w || V.z; // object reference: true even if a focus scrolled #vp
    for (const f of o.querySelectorAll(FIELD_SEL)) {
      if (!isField(f) || !f.getClientRects().length) continue;
      const z = f.closest('form, .composer'), r = (z && o.contains(z) ? z : f).getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const x = box.x + (r.left - or.left) / k, y = box.y + (r.top - or.top) / k;
      const x0 = Math.max(x, box.x), y0 = Math.max(y, box.y), x1 = Math.min(x + r.width / k, box.x + box.w), y1 = Math.min(y + r.height / k, box.y + box.h);
      if (x1 > x0 && y1 > y0) out.push({ x: x0, y: y0, w: x1 - x0, h: y1 - y0, focus: f === act || (!!act && z?.contains(act)) });
    }
  }
  return out;
}
// Part of the window (x, y, w, h) that overlaps r enlarged by m
function cover(x, y, w, h, r, m = 20) {
  const ox = Math.min(x + w, r.x + r.w + m) - Math.max(x, r.x - m), oy = Math.min(y + h, r.y + r.h + m) - Math.max(y, r.y - m);
  return ox > 0 && oy > 0 ? (ox * oy) / (w * h) : 0;
}
// Best spot near (x0, y0): candidates = the origin, the preferred spots (pref, in order), then to the right /
// left / below / above each obstacle and against the view edges; onScreen: count the part outside the view
function spotNear(w, h, x0, y0, gap, { pref = [], onScreen = true } = {}) {
  const fields = fieldZones(), keep = WIN_KEEP.filter((id) => objs.has(id) && !wins[id]?.min).map(rectOf);
  const vx = -V.x / V.z, vy = -V.y / V.z, vw = vp.clientWidth / V.z, vh = vp.clientHeight / V.z, diag = Math.hypot(vw, vh);
  const cost = ([x, y], i) => {
    let c = 0;
    for (const f of fields) c += cover(x, y, w, h, f) * (f.focus ? 1e8 : 1e6);
    for (const r of keep) c += cover(x, y, w, h, r) * 1e4;
    if (onScreen) { const ox = Math.max(0, Math.min(x + w, vx + vw) - Math.max(x, vx)), oy = Math.max(0, Math.min(y + h, vy + vh) - Math.max(y, vy)); c += (1 - (ox * oy) / (w * h)) * 1e2; }
    return c + (i != null ? i : Math.hypot(x - x0, y - y0) / diag);
  };
  const cands = pref.map((p, i) => [p, cost(p, i * 0.01)]);
  if (cands.length && cands.some(([, c]) => c < 1)) return cands.find(([, c]) => c < 1)[0]; // preferred spot with no overlap
  const xs = [x0, vx + 20, vx + vw - w - 20], ys = [y0, vy + 20, vy + vh - h - 90];
  for (const r of [...fields, ...keep]) { xs.push(r.x + r.w + gap, r.x - w - gap); ys.push(r.y + r.h + gap, r.y - h - gap); }
  for (const x of xs) for (const y of ys) { const p = [x, y]; cands.push([p, cost(p) + (pref.length ? 1 : 0)]); }
  return cands.reduce((a, b) => (b[1] < a[1] ? b : a))[0];
}
// Remembered spot of a closed tool window (null: never closed). Screen of a different size than at closing:
// brought back into the visible area (margins like spotNear); same screen: as is (winEnter reframes the view if needed).
function memoPlace(id, w, h) {
  const m = memo[id]; if (!m || !Number.isFinite(m.x) || !Number.isFinite(m.y)) return null;
  let { x, y } = m;
  if (!m.s || m.s[0] !== vp.clientWidth || m.s[1] !== vp.clientHeight) {
    const vx = -V.x / V.z, vy = -V.y / V.z, vw = vp.clientWidth / V.z, vh = vp.clientHeight / V.z;
    x = clamp(x, vx + 20, Math.max(vx + 20, vx + vw - w - 20)); y = clamp(y, vy + 20, Math.max(vy + 20, vy + vh - h - 90));
  }
  return [Math.round(x), Math.round(y)];
}
const memoSize = (id, k, d) => (wins[id]?.[k] || memo[id]?.[k] || d);
// Module: one value kept with the layout for a window id, whether it is open, filed or a preview; empty value = forgotten
const keptOf = (id, k) => memo[id]?.[k];
function keepFor(id, k, v) {
  const m = { ...memo[id] }; if (v) m[k] = v; else delete m[k];
  if (Object.keys(m).length) memo[id] = m; else delete memo[id];
  save();
}
const boxed = (id) => boxHas(id) || !!mbWhere(id);
function winPlace(w, h) {
  const k = Object.keys(wins).length % 6, cx = (vp.clientWidth / 2 - V.x) / V.z, cy = (vp.clientHeight / 2 - V.y) / V.z;
  const [x, y] = spotNear(w, h, cx - w / 2 + k * 40, cy - h / 2 + k * 40, 40 + k * 40);
  return [Math.round(x / 20) * 20, Math.round(y / 20) * 20];
}
// Still view: any automatic opening, or preview of a filed card
let peekOpening = null;
const holdView = (auto, id) => !!auto || (!!id && (id === peekOpening || id === peekId));
// Entry of a new window on the map: all openings go through here. Director's rule (2026-12-08, "leave control to the
// user, always"): an automatic opening (auto: report, cited document, task, meeting,
// TO DECIDE, box…) never takes control (still view, no focus: focusGuard) but always goes above
// all the others (toFront; Director 2026-12-09: never covered by a PC card); the wave and the outline (arrived)
// signal it. Opened by the Director (click, shortcut): foreground,
// framed view (wide: window wider than the screen → fit). Restoration: order and view from the layout.
function winEnter(id, restore, auto, wide = true) {
  if (auto && !restore) focusGuard(id);
  if (!auto && !restore) winFull(null); // opened by the user from a window in full screen: shown on the desk
  toFront(id);
  drawMini(); save();
  if (restore || holdView(auto, id)) return;
  const r = rectOf(id);
  if (wide && r.w * V.z > vp.clientWidth - 16) fit(r, 1); else if (!isVisible(id)) centerOn(id); // small screen: it is seen whole
}
// Window opened on its own: a focus that would enter it without a Director gesture (content loaded afterwards, player,
// PDF…) is returned to the field it was on. Guard lifted by a click in the window or its reopening (refocus); the
// Director's Tab key goes through.
let tabAt = 0;
document.addEventListener('keydown', (e) => { if (e.key === 'Tab') tabAt = Date.now(); }, true);
function focusGuard(id) {
  const el = objs.get(id); if (!el) return;
  el.dataset.guard = '1';
  el.addEventListener('pointerdown', () => { delete el.dataset.guard; }, { capture: true, once: true });
  el.addEventListener('focusin', (e) => {
    if (!el.dataset.guard || Date.now() - tabAt < 500) return;
    const prev = e.relatedTarget && !el.contains(e.relatedTarget) ? e.relatedTarget : null;
    e.target.blur?.();
    if (prev?.isConnected) prev.focus({ preventScroll: true });
  }, true);
}
// pick: opened from its attachment (report, message) → that very version, pinned if it is not the latest
function openWin(f, restore, auto, pick) {
  const id = winId(f);
  if (objs.has(id)) { // already open: brought to the foreground (one card = one window); clicked version shown
    if (pick && !f.rel && f.task && wins[id]) docPick(id, f);
    if (isPhone()) { if (!auto) phOpen(id); return; } if (!auto) refocus(id); return;
  }
  const view = viewOf(f), old = wins[id];
  // PDF: a very large window (Director 2026-12-13), most of the visible area, within bounds (map coordinates)
  const big = (k, lo, hi) => clamp(Math.round(k / V.z), lo, hi);
  const w = old?.w || (view === 'pdf' ? big(vp.clientWidth * 0.9, 760, 1600) : view === 'video' ? 760 : view === 'audio' ? 440 : view === 'image' ? 680 : view === 'md' ? 820 : 700);
  const h = old?.h || (view === 'pdf' ? big(vp.clientHeight * 0.86, 640, 1800) : view === 'audio' ? 200 : view === 'md' ? 900 : view === 'image' || view === 'video' ? 540 : 660);
  wins[id] = { task: f.task, n: f.n, name: f.name, ext: f.ext, kind: f.kind, inline: f.inline, machine: f.machine, path: f.path, rel: f.rel, doc: f.rel ? undefined : f.doc || undefined,
    vers: f.vers || old?.vers || undefined, v: old?.v || undefined, w, h, unseen: old?.unseen || undefined, min: old?.min || undefined };
  if (pick && !f.rel && f.task) docPick(id, f, true);
  const url = f.rel ? upUrl(f.rel) : (({ task, n }) => fileUrl(task, n))(docShown(id));
  const el = document.createElement('section');
  el.className = 'dev obj win ' + (view === 'image' || view === 'video' ? 'win-photo' : 'win-sheet') + (view === 'md' ? ' win-doc' : ''); // photo print or sheet of paper
  el.setAttribute('aria-label', view === 'md' ? i18n.t('ui.document_0', f.name) : i18n.t('ui.fichier_0', f.name));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  const kind = view === 'md' ? i18n.t('ui.document') : (f.ext || i18n.t('ui.fichier_3')).slice(0, 4).toUpperCase();
  el.innerHTML = `<div class="win-bar">${winTile(view === 'md' || view === 'pdf' ? 'doc' : view === 'image' ? 'img' : view === 'text' ? 'code' : 'file')}
    <div class="win-t"><div class="win-name" title="${esc(f.path)}">${esc(f.name)}</div><div class="lbl">${esc(kind)} · ${esc(f.rel ? relLbl(f) : f.machine || '')}<span class="win-vers"></span></div></div>
    ${f.inline ? '' : `<a class="key win-btn win-open" href="${url}" download="${esc(f.name)}">${i18n.t('ui.telecharger')}</a>`}${view === 'other' ? '' : FULL_BTN}
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body"></div>${view === 'image' || view === 'video' ? '' : '<span class="win-fold" aria-hidden="true"></span>'}<div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(id, el, () => winPlace(w, h));
  winEnter(id, restore, auto, false);
  arrived(id, auto, restore);
  if (!restore && !auto) phOpen(id);
  el.dataset.ver = url;
  docVerUi(id);
  loadWin(el, f, view, url);
}
// Clicked version (attachment of an old report…): pinned if it is not the latest
function docPick(id, f, fresh) {
  const vs = docVers(id); if (!vs || vs.length < 2) return;
  const k = `${f.task}:${f.n}`, last = vs[vs.length - 1];
  const v = k === `${last.task}:${last.n}` || !vs.some((x) => `${x.task}:${x.n}` === k) ? undefined : k;
  if (v === wins[id].v) return;
  wins[id].v = v; if (!fresh) { docReload(id); save(); }
}
// Version choice in the window ("version 2 / 3"): only if the document has several
function docVerUi(id) {
  const el = objs.get(id), span = el?.querySelector('.win-vers'), vs = docVers(id); if (!span) return;
  if (!vs || vs.length < 2) { span.replaceChildren(); return; }
  if (wins[id]) wins[id].vers = vs;
  const cur = docShown(id), k = `${cur.task}:${cur.n}`;
  const sig = vs.map((x) => `${x.task}:${x.n}`).join(',') + '|' + k;
  if (span.dataset.sig === sig) return;
  span.dataset.sig = sig;
  const sel = document.createElement('select');
  sel.className = 'win-ver'; sel.title = i18n.t('ui.versions_de_ce_document_livre_plusieurs'); sel.setAttribute('aria-label', i18n.t('ui.version_du_document'));
  const vd = (x) => String(x.at || '').slice(5, 16).replace(/^(\d\d)-(\d\d)/, '$2/$1'); // MM/DD HH:MM
  vs.forEach((x, i) => {
    const o = new Option(i === vs.length - 1 ? i18n.t('ui.version_1', i + 1, vs.length, vd(x)) : i18n.t('ui.version_0', i + 1, vs.length, vd(x)), `${x.task}:${x.n}`);
    o.title = i18n.t('ui.tache', x.task, x.path || ''); sel.add(o);
  });
  sel.value = k;
  sel.addEventListener('change', () => { const last = vs[vs.length - 1]; wins[id].v = sel.value === `${last.task}:${last.n}` ? undefined : sel.value; docReload(id); save(); });
  span.replaceChildren(' · ', sel);
}
// Reloads the window if the version to show has changed (choice, new version arrived)
function docReload(id) {
  const el = objs.get(id), w = wins[id]; if (!el || !w || w.rel) return;
  const { task, n } = docShown(id), url = fileUrl(task, n);
  docVerUi(id);
  if (el.dataset.ver === url) return;
  el.dataset.ver = url;
  const a = el.querySelector('.win-open'); if (a) a.href = url;
  loadWin(el, { ...w, task, n }, viewOf(w), url);
}
function docTick() { for (const id of objs.keys()) if (id.startsWith('f:') && wins[id]?.doc) docReload(id); }
async function loadWin(el, f, view, url) {
  const body = el.querySelector('.win-body');
  const show = (node) => body.replaceChildren(node);
  const msg = (text) => show(Object.assign(document.createElement('div'), { className: 'win-msg', textContent: text }));
  msg(f.rel ? i18n.t('ui.chargement') : i18n.t('ui.copie_depuis', f.machine || i18n.t('ui.la_machine')));
  try {
    const r = await fetch(url + '&check=1', { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_0', r.status));
    if (view === 'image') {
      const im = Object.assign(new Image(), { className: 'win-img', alt: f.name, src: url, draggable: false, title: i18n.t('ui.agrandir') });
      im.onclick = () => lbOpen([f], 0);
      im.onerror = () => { if (im.isConnected) show(fileCard(f, url, i18n.t('ui.image_illisible'))); };
      show(im);
    } else if (view === 'pdf' && !pdfFrameOk()) { // touch screen: no PDF in a frame (its "open" would replace the app)
      show(fileCard(f, url, i18n.t('ui.pdf_telephone'), i18n.t('ui.ouvrir_dans_le_lecteur')));
    } else if (view === 'pdf') {
      show(Object.assign(document.createElement('iframe'), { className: 'win-frame', title: f.name, src: url }));
    } else if (view === 'html') {
      show(htmlFrame(f, url, 'win-frame'));
    } else if (view === 'video') {
      const v = Object.assign(document.createElement('video'), { className: 'win-video', controls: true, loop: true, preload: 'metadata', playsInline: true, src: url });
      v.dataset.vkey = url;
      v.onerror = async () => { // window on the map: same reason as the viewer, in place of the player
        if (!v.getAttribute('src') || !v.isConnected) return;
        const me = vidErr(v);
        let copying = false;
        try { copying = (await fetch(url + '&check=1' + vidErrQ(me), { cache: 'no-store' })).status === 202; } catch (e) { /* network */ }
        if (copying) { // large file: copy from the PC in progress, playback is restarted when it is done
          msg(i18n.t('ui.copie_depuis_le_pc_en_cours_1'));
          setTimeout(() => { if (v.isConnected && v.getAttribute('src') === url) v.src = url; }, 3000);
          return;
        }
        show(fileCard(f, url, i18n.t('ui.video_illisible_dans_ce_navigateur') + (me ? ' (' + me + ')' : '')));
      };
      show(v);
    } else if (view === 'audio') { // msg() replaces the player by the reason; a copy in progress keeps it (retry)
      const box = audBox(f, url, (text) => { const m = box.querySelector('.win-aud-msg') || box.appendChild(Object.assign(document.createElement('div'), { className: 'win-aud-msg' })); m.textContent = text; });
      show(box);
    } else if ((view === 'md' || view === 'text') && d.size <= TEXT_MAX) {
      const t = await fetch(url);
      if (!t.ok) throw new Error(i18n.t('ui.erreur_0', t.status));
      const text = await t.text();
      let node;
      if (view === 'md') { node = document.createElement('article'); node.className = 'win-md'; node.innerHTML = mdDoc(text); } // mdDoc() escapes all HTML
      else { // numbered listing: one line per item, number in ::before
        node = document.createElement('pre'); node.className = 'win-pre win-listing';
        const lines = text.replace(/\n$/, '').split('\n');
        node.append(...lines.map((l) => Object.assign(document.createElement('span'), { className: 'l', textContent: l + '\n' })));
      }
      body.dataset.scroll = '';
      show(node);
    } else {
      const box = Object.assign(document.createElement('div'), { className: 'win-msg' });
      box.append(view === 'other' ? i18n.t('ui.apercu_impossible_pour_ce_type_de') : i18n.t('ui.trop_long_pour_etre_affiche_ici'));
      box.append(Object.assign(document.createElement('a'), { className: 'key hot win-dl', href: url, download: f.name, textContent: i18n.t('ui.telecharger_0', f.name) }));
      show(box);
    }
  } catch (e) { msg(i18n.t('ui.fichier_non_recupere_1', e.message)); }
}
// Task read by the Director (expanded or opened in a window): moves to the archives, on all PCs (tasksRead, at the top)
function markRead(id, quiet) {
  if (!id || tasksRead.has(id)) return;
  tasksRead.add(id);
  if (!quiet) save();
}
// Task window: request, state, current activity (refreshed), report, files
const taskWins = new Map(); // task id -> {el, data, sig, busy, at}
const TASK_REFRESH = 4000;
function openTaskWin(id, restore, auto) {
  const wid = 't:' + id;
  if (!auto) markRead(id); // opened on its own: not read yet
  if (objs.has(wid)) { if (isPhone()) { if (!auto) phOpen(wid); return; } if (!auto) refocus(wid); return; }
  const old = wins[wid], w = old?.w || 700, h = old?.h || 760;
  wins[wid] = { type: 'task', task: id, w, h, unseen: old?.unseen || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win twin';
  el.setAttribute('aria-label', i18n.t('ui.tache_0', id));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('task', true)}
    <div class="win-t"><div class="win-name">${esc(id)}</div><div class="lbl twin-sub">${i18n.t('ui.chargement')}</div></div>
    <span class="twin-st"></span>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="twin-pills"></div>
    <div class="win-body twin-body"><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="twin-ask"><div class="twin-ans" data-scroll hidden></div>
      <form class="twin-q">${dictField('ask', ('<input class="twin-qin" maxlength="500" placeholder="' + i18n.t('ui.petite_question_facultatif') + '" aria-label="' + i18n.t('ui.question_sur_la_tache') + '">'))}
        <button type="submit" class="key win-btn" title="${i18n.t('ui.haiku_lit_lactivite_de_la_tache')}">${i18n.t('ui.ou_en_es_tu')}</button></form>
      <form class="twin-f" hidden>${dictField('follow', ('<textarea class="twin-fin" rows="2" maxlength="20000" placeholder="' + i18n.t('ui.message_au_lead_reprend_sa_session') + '" aria-label="' + i18n.t('ui.message_au_lead') + '"></textarea>'))}
        <button type="submit" class="key win-btn hot">${i18n.t('ui.envoyer_au_lead')}</button></form></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(wid, el, () => winPlace(w, h));
  winEnter(wid, restore, auto);
  arrived(wid, auto, restore);
  if (!restore && !auto) phOpen(wid);
  taskWins.set(id, { el, data: null, sig: '', busy: false, at: 0 });
  queueMicrotask(() => refreshTaskWin(id, true)); // on reload, after the whole script has been read
}
async function refreshTaskWin(id, force) {
  const tw = taskWins.get(id);
  if (!tw || tw.busy) return;
  const t = taskById()[id], d = tw.data;
  if (!force) {
    if (d && d.state !== 'running' && (!t || t.state === d.state)) { renderTaskWin(id); return; } // finished: nothing more to reread
    if (Date.now() - tw.at < TASK_REFRESH) return;
    if (!mayRead('t:' + id)) return; // out of sight: reread when it comes back (wake)
  }
  tw.busy = true;
  try {
    const r = await fetch('/api/task/' + encodeURIComponent(id), { cache: 'no-store' });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || i18n.t('ui.erreur_0', r.status));
    tw.data = data;
    renderTaskWin(id);
  } catch (e) {
    if (!tw.data) tw.el.querySelector('.twin-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.tache_illisible_0', e.message))}</div>`;
  } finally { tw.busy = false; tw.at = Date.now(); }
}
function activityHtml(list) {
  return '<div class="act">' + list.map((a) => (a.k === 'tool'
    ? `<div class="act-tool"><span class="act-name">${esc(a.name)}</span><code>${esc(a.text)}</code></div>`
    : `<div class="act-text">${esc(a.text)}</div>`)).join('') + '</div>';
}
// Model and effort of the task (dispatch: run_task / follow_up model, effort): model read from the worker's init
// event ("claude-opus-5-6" → "opus 5.6", "[1m]" suffix of older versions dropped), otherwise the requested one; effort "from the PC" = unspecified.
function modelLabel(d) {
  const m = (d.model_used || d.model || '').replace(/\[1m\]$/, '');
  const short = m.replace(/^claude-/, '').replace(/^([a-z]+)-(\d+)-(\d+)$/, '$1 $2.$3');
  if (!short && !d.effort) return '';
  return i18n.t('ui.modele_effort', short || i18n.t('ui.modele_du_pc'), d.effort || i18n.t('ui.du_pc'));
}
// Usage gauges of the task (core.task_usage, docs/tasks.md#usage-gauges): context against the follow-up
// thresholds, tokens of the main session and of the sub-agents by kind, API-equivalent cost; "≈" while estimated.
const TU_KINDS = ['read', 'write', 'out']; // input tokens are negligible: in the totals, not drawn
const tuLbl = (k) => k === 'read' ? i18n.t('ui.tu_cache_lu') : k === 'write' ? i18n.t('ui.tu_cache_ecrit') : i18n.t('ui.tu_sortie');
const tuNum = (n) => n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, '').replace('.', DECSEP) + ' M' : n >= 1e3 ? Math.round(n / 1e3) + ' k' : String(Math.round(n || 0));
const tuUsd = (c) => (c >= 100 ? String(Math.round(c)) : c.toFixed(2).replace('.', DECSEP)) + ' $';
const tuTot = (t) => t ? (t.in || 0) + (t.out || 0) + (t.read || 0) + (t.write || 0) : 0;
function tuBar(t, w) { // bar of one row, width w % of its lane: segments by kind, or one neutral segment (total only)
  const segs = t ? TU_KINDS.map((k) => t[k] ? `<i class="tu-s tu-${k}" style="flex-grow:${t[k]}" title="${esc(tuLbl(k) + ' ' + tuNum(t[k]))}"></i>` : '').join('')
    : '<i class="tu-s tu-all" style="flex-grow:1"></i>';
  return `<span class="tu-bar" style="width:${Math.max(w, 1).toFixed(1)}%">${segs}</span>`;
}
function usageHtml(u) {
  if (!u) return '';
  const ax = u.approx ? '≈ ' : '', mk = u.marks || {}, ctx = u.context || 0;
  const top = Math.max(mk.switch || 0, mk.guard || 0, mk.max || 0);
  const scale = Math.ceil(Math.max(top * 1.2, ctx * 1.05, 50000) / 50000) * 50000, pc = (n) => Math.min(100, n / scale * 100);
  const lvl = mk.max && ctx >= mk.max ? 'crit' : mk.guard && ctx >= mk.guard ? 'warn' : 'ok';
  const ticks = [['switch', ''], ['guard', i18n.t('ui.tu_lourd')], ['max', i18n.t('ui.tu_max_suite')]].filter(([k]) => mk[k] > 0 && mk[k] < scale)
    .map(([k, l]) => `<span class="tu-tick" style="left:${pc(mk[k]).toFixed(2)}%"><b>${tuNum(mk[k])}${l ? '<br>' + esc(l) : ''}</b></span>`).join('');
  const g = mk.guard > 0 ? mk.guard : scale, m = mk.max > 0 ? Math.max(mk.max, g) : scale;
  const zones = `<i class="tu-z ok" style="width:${pc(g)}%"></i><i class="tu-z warn" style="width:${pc(m) - pc(g)}%"></i><i class="tu-z crit" style="width:${100 - pc(m)}%"></i>`;
  const cap = u.context_max ? ' · ' + i18n.t('ui.tu_plafond', tuNum(u.context_max), Math.round(ctx / u.context_max * 100)) : '';
  const mt = tuTot(u.main), st = u.sub ? tuTot(u.sub) : u.sub_total || 0, hasSub = st > 0 || u.subagents > 0;
  const wide = Math.max(mt, st, 1);
  const row = (k, t, n, extra) => `<div class="tu-row"><span class="tu-k">${k}</span><span class="tu-lane">${tuBar(t, n / wide * 100)}<span class="tu-v">${ax}${tuNum(n)}${extra}</span></span></div>`;
  const subLbl = u.subagents ? i18n.t('ui.tu_sous_agents_n', u.subagents) : i18n.t('ui.tu_sous_agents');
  const tokens = row(i18n.t('ui.tu_principale'), u.main, mt, '') +
    (hasSub ? row(subLbl, u.sub, st, u.sub ? '' : ' · ' + i18n.t('ui.tu_total_seul')) : '');
  const legend = '<div class="tu-leg">' + TU_KINDS.map((k) => `<span><i class="tu-${k}"></i>${tuLbl(k)}</span>`).join('') +
    `<span class="tu-in">${i18n.t('ui.tu_entree', tuNum((u.main?.in || 0) + (u.sub?.in || 0)))}</span></div>`;
  let cost = '';
  if (u.cost != null) {
    const split = u.cost_main != null && u.cost_sub != null && u.cost > 0 && u.cost_sub >= 0.005;
    cost = `<div class="tu-h"><b>${i18n.t('ui.tu_cout')}</b><span class="tu-big">${tuUsd(u.cost)}</span></div>` +
      (split ? `<div class="tu-split"><span class="tu-cm" style="flex-grow:${u.cost_main}">${i18n.t('ui.tu_cout_principale', tuUsd(u.cost_main))}</span>` +
        `<span class="tu-cs" style="flex-grow:${u.cost_sub}">${i18n.t('ui.tu_cout_sous_agents', tuUsd(u.cost_sub))}</span></div>` : '');
  } else if (u.cost_main != null) {
    cost = `<div class="tu-h"><b>${i18n.t('ui.tu_cout')}</b><span class="tu-big">≈ ${tuUsd(u.cost_main)}</span></div>`;
  }
  return `<span class="lbl">${i18n.t('ui.tu_titre')}</span><div class="tu">` +
    `<div class="tu-h"><b>${i18n.t('ui.tu_contexte')}</b><span>${tuNum(ctx)} · ${i18n.t('ui.tu_echelle', tuNum(scale))}${cap}</span></div>` +
    `<div class="tu-ctx"><span class="tu-track"><i class="tu-fill ${lvl}" style="width:${pc(ctx).toFixed(2)}%"></i></span><span class="tu-zones">${zones}</span><span class="tu-ticks">${ticks}</span></div>` +
    `<div class="tu-h"><b>${i18n.t('ui.tu_tokens')}</b><span>${ax}${i18n.t('ui.tu_au_total', tuNum(mt + st))}</span></div>` +
    tokens + legend + cost +
    (u.approx ? `<div class="tu-note">${i18n.t('ui.tu_estimation')}</div>` : '') + '</div>';
}
function renderTaskWin(id) {
  const tw = taskWins.get(id), d = tw?.data;
  if (!d) return;
  const t = taskById()[id];
  const key = stateKey(t || d);
  const [label, color, led] = STATES[key] || STATES.running;
  const running = d.state === 'running';
  const time = t ? (running ? i18n.t('ui.depuis_0', dur(t.duration)) : i18n.t('ui.duree', dur(t.duration)) + (t.ended_ago != null ? ' · ' + i18n.t('ui.finie_il_y_a_0', dur(t.ended_ago)) : '')) : '';
  const sub = [leadOf(d.project, d.machine), d.direct ? i18n.t('ui.message_direct') : d.parent ? i18n.t('ui.suite_0') : '', d.id, d.started ? i18n.t('ui.lancee_0', d.started.slice(11, 16)) : '', time, modelLabel(d), quotaNote(d), d.interrupted ? i18n.t('ui.interrompue_0', d.interrupted) : '', d.leftover ? i18n.t('ui.processus_laisses_sur_le_pc') : ''].filter(Boolean).join(' · ');
  const bar = tw.el.querySelector('.win-bar');
  setProp(bar.querySelector('.led'), 'className', 'led ' + led);
  setText(bar.querySelector('.win-name'), d.title || d.project);
  setProp(bar.querySelector('.win-name'), 'title', d.title || '');
  setText(bar.querySelector('.twin-sub'), sub);
  const pills = `<span class="mt-chip mt-chip-p" title="${i18n.t('ui.projet')}">${meetIco('proj')}<span class="mt-chip-t">${esc(d.project || '')}</span></span>` +
    `<span class="mt-chip mt-chip-m" title="${i18n.t('ui.machine')}">${meetIco('pc')}<span class="mt-chip-t">${esc(placeOf(d.machine))}</span></span>`;
  const pe = tw.el.querySelector('.twin-pills');
  domPatch(pe, pills);
  tw.el.classList.toggle('busy', running);
  const st = bar.querySelector('.twin-st');
  setText(st, label); setStyle(st, 'color', color);
  const ff = tw.el.querySelector('.twin-f');
  setProp(ff, 'hidden', !FOLLOW_STATES.includes(d.state) && !running);
  if (ff.classList.contains('slip') !== running) { // task running: the message is injected (read as soon as possible)
    ff.classList.toggle('slip', running);
    ff.querySelector('button:not([type=button])').textContent = running ? i18n.t('ui.glisser_au_lead') : i18n.t('ui.envoyer_au_lead');
    ff.querySelector('textarea').placeholder = running ? SLIP_PH : FOLLOW_PH;
  }
  const showAct = d.activity && d.activity.length && (running || !d.result);
  const dis = t ? t.dismissed : d.dismissed; // question filed with no follow-up (dispatch.dismiss_question)
  const blk = running && t && t.blocked ? t : null; // "Your turn" banner of the blocked task
  const sig = JSON.stringify([d.state, d.prompt.length, d.result.length, d.activity, d.files, d.errors, d.cause, dis, d.slips, blk && blk.blocked, d.usage]);
  const body = tw.el.querySelector('.twin-body');
  if (sig === tw.sig) return;
  tw.sig = sig;
  const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  domPatch(body, (blkBand(blk) +
    (d.cause ? `<div class="twin-dis" role="note"><b>${esc(d.cause)}</b></div>` : '') + // PC unreachable: before the raw ssh error
    `<span class="lbl">${i18n.t('ui.demande')}</span><div class="twin-prompt">${esc(d.prompt)}</div>` +
    usageHtml(d.usage) +
    (showAct ? `<span class="lbl">${running ? i18n.t('ui.en_ce_moment_dernieres_actions') : i18n.t('ui.dernieres_actions')}</span>${activityHtml(d.activity)}` : '') +
    (running && !showAct ? ('<span class="lbl">' + i18n.t('ui.en_ce_moment') + '</span><div class="act-none">' + i18n.t('ui.pas_encore_daction_recue_du_pc') + '</div>') : '') +
    slipsHtml(d.slips) +
    (dis ? `<div class="twin-dis" role="note"><b>${i18n.t('ui.question_classee_sans_suite')}</b>${dis.at ? ' ' + i18n.t('ui.le_0', esc(dis.at.slice(0, 16))) : ''}${dis.note ? ' · ' + esc(dis.note) : ''}</div>` : '') +
    (d.result ? `<span class="lbl">${i18n.t('ui.compte_rendu')}</span><div class="b-mae twin-md">${md(d.result)}</div>` : '') +
    (d.files && d.files.length ? `<span class="lbl">${i18n.t('ui.fichiers')}</span>${attHtml(d.id, d.files, d.machine)}` : '') +
    (d.errors ? `<span class="lbl">${i18n.t('ui.erreurs')}</span><pre class="twin-err">${esc(d.errors)}</pre>` : '') +
    (d.session ? `<span class="lbl">${i18n.t('ui.reprendre_sur_le_pc')}</span><code>claude --resume ${esc(d.session)}</code>` : ''))); // in place: thumbnails and nodes kept
  if (running && atBottom) body.scrollTop = body.scrollHeight; // follows the activity if we were at the bottom
}
// Messages injected into the running task (dispatch.slip, docs/tasks.md#injecting-a-message-into-a-running-task): who, when, state.
const SLIP_STATES = { pending: i18n.t('ui.en_attente'), late: i18n.t('ui.non_lu_avant_la_fin_relance'), dropped: i18n.t('ui.jamais_lu_tache_annulee') };
function slipState(s) {
  if (s.state === 'read') return s.read_at ? i18n.t('ui.lu_a_0', hhmm(new Date(s.read_at * 1000).toISOString())) : i18n.t('ui.lu');
  if (s.state === 'sent') return i18n.t('ui.non_lu_relance_dans_0', `<button type="button" class="twin-slip-to" data-open-task="${esc(s.sent_to || '')}">${esc(s.sent_to || '?')}</button>`);
  return SLIP_STATES[s.state] || esc(s.state);
}
// State of an injected message on its chat card (text only: the card is a button)
const SLIP_CARD = { pending: i18n.t('ui.slip_card_pending'), late: i18n.t('ui.slip_card_late'), sent: i18n.t('ui.slip_card_sent'), dropped: i18n.t('ui.slip_card_dropped') };
const slipCardState = (st) => !st ? i18n.t('ui.slip_card_injected') : st.state === 'read' ? (st.read_at ? i18n.t('ui.slip_card_read_at', hhmm(new Date(st.read_at * 1000).toISOString())) : i18n.t('ui.lu'))
  : SLIP_CARD[st.state] || esc(st.state);
function slipsHtml(list) {
  if (!list || !list.length) return '';
  return ('<span class="lbl">' + i18n.t('ui.messages_glisses') + '</span><div class="twin-slips">') + list.map((s) =>
    `<div class="twin-slip ${esc(s.state)}"><div class="twin-slip-h">${esc((s.by || '').replace(/^le /, ''))} · ${hhmm(new Date(s.at * 1000).toISOString())} · <b>${slipState(s)}</b></div>` +
    `<div class="twin-slip-t">${esc(s.text)}</div></div>`).join('') + '</div>';
}
const FOLLOW_PH = i18n.t('ui.message_au_lead_reprend_sa_session');
const SLIP_PH = i18n.t('ui.message_glisse_le_lead_le_lit');
// Addressing the task: "Where are you at?" (Haiku, read-only); direct message to the worker (traced follow_up),
// injected into the session if the task is running
const FOLLOW_STATES = ['done', 'needs_input', 'failed', 'interrupted'];
const ASK_COOLDOWN = 15000;
world.addEventListener('submit', async (e) => {
  const form = e.target.closest('.twin-q,.twin-f'); if (!form) return;
  e.preventDefault();
  const id = form.closest('[data-obj]').dataset.obj.slice(2), tw = taskWins.get(id);
  const btn = form.querySelector('button:not([type=button])'); // not Cancel / dictation mic
  if (!tw || btn.disabled) return;
  const label = btn.textContent;
  btn.disabled = true;
  if (form.classList.contains('twin-q')) {
    const ans = tw.el.querySelector('.twin-ans'), input = form.querySelector('input');
    btn.textContent = i18n.t('ui.lecture');
    ans.hidden = false; ans.className = 'twin-ans wait'; ans.textContent = i18n.t('ui.haiku_lit_lactivite_de_la_tache_2');
    try {
      const r = await post('/api/task/ask', { id, question: input.value });
      ans.className = 'twin-ans';
      ans.innerHTML = `<span class="lbl">${esc(r.question)} · ${hhmm(new Date(r.at * 1000).toISOString())}</span>${esc(r.answer)}`;
      input.value = ''; dictClear(input);
    } catch (err) { ans.className = 'twin-ans err'; ans.textContent = i18n.t('ui.pas_de_reponse_0', err.message); }
    btn.textContent = label;
    setTimeout(() => { btn.disabled = false; }, ASK_COOLDOWN);
    return;
  }
  const ta = form.querySelector('textarea'), text = ta.value.trim();
  if (!text && !fpList(ta.id).length) { btn.disabled = false; return; }
  btn.textContent = i18n.t('ui.envoi');
  try {
    const up = await fpUp(ta); // pasted images: copied to the task's PC by the desk, cited by their path there
    const r = await post('/api/task/follow-up', { id, text: text ? dictPrefixOf(ta).prefix + text : '', ...up.att }); // dictated: "[voice]" at the start
    ta.value = ''; dictClear(ta); fpDrop(ta.id, up.list); fpRender(ta);
    if (r.mode === 'slip') {
      toast(r.via === 'inbox' ? i18n.t('ui.message_glisse_au_lead_il_le')
        : i18n.t('ui.message_garde_relance_au_lead_des'));
      if (r.task !== id) openTaskWin(r.task); else refreshTaskWin(id, true);
    } else {
      toast(i18n.t('ui.message_envoye_au_lead_tache_0', r.task));
      openTaskWin(r.task);
    }
    poll();
  } catch (err) { toast(i18n.t('ui.message_non_envoye_0', err.message)); }
  btn.textContent = label; btn.disabled = false;
});
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-open-task]'); if (!b) return;
  e.stopPropagation();
  hideTip();
  openTaskWin(b.dataset.openTask);
}, true);

// ---------- meetings: the Director ↔ a project's session, to build a plan ----------
// Messages go straight to the project's session (POST /api/meeting/say), never to Maestro. Window
// `mt:<id>` (type meeting): closing = suspending (nothing runs between two messages, the meeting stays in progress).
const meetWins = new Map(); // id -> {el, data, sig, busy, at, target}
const MEET_LIVE = 1500, MEET_IDLE = 10000; // reread: the session is replying / idle
const MEET_ST = {
  open: [i18n.t('ui.en_cours'), 'var(--txt-h)', ''], concluding: [i18n.t('ui.conclusion'), 'var(--txt-h)', 'mt-busy'],
  concluded: [i18n.t('ui.conclue'), 'var(--ok-t)', ''], ended: [i18n.t('ui.terminee'), 'var(--lbl)', ''],
};
// Archived meeting (plan executed): state kept (concluded / finished), ARCHIVED label in a neutral color
const meetSt = (m) => (m.archived ? [i18n.t('ui.archivee'), 'var(--lbl)', ''] : MEET_ST[m.state] || MEET_ST.open);
const meetLive = (m) => m.state === 'open' || m.state === 'concluding';
const meetById = (id) => (D?.meetings || []).find((m) => m.id === id);
// "alpha-office + beta-office": the meeting's project and associated projects (also read, same machine)
const meetProjects = (m) => [m.project, ...(m.extra_projects || [])].join(' + ');
// Project choices of the desk (meeting, associated projects): never an obsolete project (flag of /api/state, core.obsolete_of)
const liveProjects = (m) => (m?.projects || []).filter((p) => !p.obsolete);
const machineProjects = (machine) => liveProjects((D?.machines || []).find((x) => x.name === machine)).map((p) => p.name);
const meetAge = (m) => (typeof D?.now === 'number' ? D.now : Date.now() / 1000) - Date.parse(String(m.created).replace(' ', 'T')) / 1000;
function meetStateTxt(m) {
  if (m.state === 'open') return m.turn === 'running' ? i18n.t('ui.le_lead_repond') : m.turn === 'failed' || m.turn === 'interrupted' ? i18n.t('ui.reponse_coupee') : i18n.t('ui.a_toi_de_parler');
  if (m.archived) return m.state === 'concluded' ? i18n.t('ui.plan_execute_archivee') : i18n.t('ui.archivee_2');
  return { concluding: i18n.t('ui.plan_en_cours_decriture'), concluded: i18n.t('ui.plan_remis_au_producer'), ended: i18n.t('ui.terminee_sans_plan') }[m.state] || m.state;
}
// Line icons of the header: project (folder), machine (screen)
const MEET_LOCK = '<svg class="mt-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
const MEET_ICO = {
  proj: '<path d="M3.5 7.5A2 2 0 0 1 5.5 5.5h3.8l2 2.2h7.2a2 2 0 0 1 2 2v7.8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
  pc: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
};
// Window type icon, in a tile at the start of the title bar; led: state in the corner
const WIN_ICO = {
  meet: '<path d="M14 9V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v5a2 2 0 0 0 2 2h1v3l3.5-3"/><path d="M10 11a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-1v3l-4-3h-2a2 2 0 0 1-2-2z"/>',
  dec: '<path d="M12 21v-7M12 14L6 8V4M12 14l6-6V4"/><path d="M3.5 6.5 6 4l2.5 2.5M15.5 6.5 18 4l2.5 2.5"/>',
  quest: '<path d="M21 12a8.5 8.5 0 0 1-12.4 7.6L3.5 21l1.4-4.6A8.5 8.5 0 1 1 21 12z"/><path d="M9.8 9.6a2.3 2.3 0 1 1 3.2 2.1c-.6.3-1 .8-1 1.5v.3M12 16.5h.01"/>',
  task: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M7 9.5l3 2.5-3 2.5M12.5 15H17"/>',
  report: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 13l2 2 4-4"/>',
  pile: '<rect x="4" y="9" width="16" height="11" rx="2"/><path d="M6 6h12M8 3h8"/>',
  doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h4"/>',
  img: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="M21 16l-5-5-9 9"/>',
  code: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M10.5 12 8.5 14l2 2M13.5 12l2 2-2 2"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  hist: '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  mem: '<path d="M12 5.5a3 3 0 0 0-5.4-1.8A3 3 0 0 0 3.8 7.6a3.4 3.4 0 0 0 .4 6A3.4 3.4 0 0 0 7.6 19a2.8 2.8 0 0 0 4.4.9z"/><path d="M12 5.5a3 3 0 0 1 5.4-1.8 3 3 0 0 1 2.8 3.9 3.4 3.4 0 0 1-.4 6 3.4 3.4 0 0 1-3.4 5.4 2.8 2.8 0 0 1-4.4.9"/><path d="M12 5.5v14.4"/>',
  note: '<path d="M5 4h14v10l-6 6H5z"/><path d="M13 20v-6h6"/>',
  mm: '<rect x="9" y="10" width="6" height="4" rx="1"/><rect x="2" y="4" width="5" height="3" rx="1"/><rect x="17" y="4" width="5" height="3" rx="1"/><rect x="17" y="17" width="5" height="3" rx="1"/><path d="M9 11c-2 0-2-5.5-2-5.5M15 11c2 0 2-5.5 2-5.5M15 13c2 0 2 5.5 2 5.5"/>',
  upd: '<circle cx="12" cy="12" r="9"/><path d="M12 16.5v-9M8.5 11 12 7.5l3.5 3.5"/>',
};
const winTile = (k, led) => `<span class="wtile" data-ico="${k}" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${WIN_ICO[k]}</svg>${led ? '<span class="led"></span>' : ''}</span>`;
const meetIco = (k, s = 14) => `<svg class="mt-ico" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${MEET_ICO[k]}</svg>`;
// Meeting row (PC card, machine history)
function meetRow(m) {
  const [label, color, led] = meetSt(m);
  const sub = [histStart({ age: meetAge(m) }), meetStateTxt(m), m.test ? 'test' : ''].filter(Boolean).join(' · ');
  return `<button type="button" class="rpile-it hist-it meet-it" data-open-meet="${esc(m.id)}" title="${i18n.t('ui.reunion_sur', esc(m.id), esc(m.project), esc(placeOf(m.machine)))}"><span class="led ${m.turn === 'running' && meetLive(m) ? 'mt-busy' : led}"></span>` +
    `<span class="rpile-t"><b>${esc(m.subject)}</b><small><span class="mt-proj">${meetIco('proj', 12)}${esc(meetProjects(m))}</span> · ${tm(esc(sub))}</small></span><span class="twin-st" style="color:${color}">${esc(label)}</span></button>`;
}
// "Meetings" tab of the PC card: meetings in progress are absent (they have their tile among the running tasks, projRows;
// Director 2026-12-09: no duplicate), concluded or finished ones listed, then the archived ones in a collapsed group
// (open state: meetOldOpen, key "arch:<machine>", in the layout). Count: m.meetN (for the tab).
function meetsHtml(m, hidden) {
  const list = (D?.meetings || []).filter((x) => x.machine === m.name && !meetLive(x));
  const old = list.filter((x) => !x.archived), arch = list.filter((x) => x.archived);
  const key = 'arch:' + m.name;
  return `<div class="m-meet m-tabp" id="mtp-meets-${esc(m.name)}" role="tabpanel"${hidden ? ' hidden' : ''}>` +
    (old.length ? `<div class="hist-list m-meet-old">${old.map(meetRow).join('')}</div>` : '') +
    (arch.length ? `<details class="mem-grp m-hist m-meet-arch" data-meet-old="${esc(key)}"${meetOldOpen.has(key) ? ' open' : ''}><summary>${i18n.t('ui.archivees')} <span class="mem-n">${arch.length}</span></summary><div class="hist-list">${arch.map(meetRow).join('')}</div></details>` : '') +
    (!list.length ? ('<div class="act-none">' + i18n.t('ui.aucune_reunion_sur_ce_pc') + '</div>') : '') + '</div>';
}
world.addEventListener('toggle', (e) => {
  const name = e.target.dataset?.meetOld; if (name == null) return;
  if (e.target.open === meetOldOpen.has(name)) return;
  if (e.target.open) meetOldOpen.add(name); else meetOldOpen.delete(name);
  save();
}, true);

// Opening: form (PC's project, subject, context), then the meeting window
let meetForm = null;
// Refusal of a form (meeting, associated project): in the form itself (role=alert, kept until the next submit)
// and as a toast, both above the form's scrim (docs/pitfalls.md: #toast out of #vp). '' = hides the line.
function formErr(form, text) {
  const el = form.querySelector('.mn-err'); if (!el) return;
  el.textContent = text; el.hidden = !text;
  if (text) { toast(text); el.scrollIntoView?.({ block: 'nearest' }); }
}
function meetNew(machine, project) {
  const projects = (D?.machines || []).filter((x) => !machine || x.name === machine).flatMap((x) => liveProjects(x).map((p) => [p.name, x.place || x.name]));
  if (!projects.length) return toast(i18n.t('ui.aucun_projet_sur_ce_pc'));
  meetForm?.remove();
  const el = meetForm = Object.assign(document.createElement('div'), { className: 'dict-back meet-back' });
  el.innerHTML = `<form class="dict-pop meet-new" role="dialog" aria-modal="true" aria-labelledby="mn-title">
    <header class="dp-head"><span class="led led-t"></span><h2 class="lbl" id="mn-title">${i18n.t('ui.nouvelle_reunion', machine ? ' · ' + esc(placeOf(machine)) : '')}</h2></header>
    <p class="mn-help">${i18n.t('ui.discussion_en_direct_avec_le_lead_0', '<b>' + i18n.t('ui.en_lecture_seule') + '</b>')}</p>
    <label class="lbl" for="mn-proj">${i18n.t('ui.projet')}</label>
    <select id="mn-proj" class="mn-in">${projects.map(([p, pc]) => `<option value="${esc(p)}"${p === project ? ' selected' : ''}>${esc(p)}${machine ? '' : ' — ' + esc(pc)}</option>`).join('')}</select>
    <div class="mn-extra-w" hidden><span class="lbl">${i18n.t('ui.projets_associes_facultatif_lus_aussi')}</span><div class="mn-extra"></div></div>
    <label class="lbl" for="mn-subj">${i18n.t('ui.sujet')}</label>
    ${dictField('subj', ('<input id="mn-subj" class="mn-in" maxlength="200" required placeholder="' + i18n.t('ui.ex_refonte_de_limport_des_donnees') + '" autocomplete="off">'))}
    <label class="lbl" for="mn-ctx">${i18n.t('ui.contexte_facultatif')}</label>
    ${dictField('ctx', ('<textarea id="mn-ctx" class="mn-in" rows="4" maxlength="20000" placeholder="' + i18n.t('ui.ce_que_le_lead_doit_savoir') + '"></textarea>'))}
    <p class="mn-err" role="alert" hidden></p>
    <div class="dp-btns"><button type="button" class="key" data-mn-cancel>${i18n.t('ui.annuler')}</button><button type="submit" class="key hot">${i18n.t('ui.ouvrir_la_reunion')}</button></div></form>`;
  document.body.appendChild(el);
  const form = el.querySelector('form');
  const close = () => { dictLeave(el); el.remove(); if (meetForm === el) meetForm = null; };
  // Associated projects: only those of the chosen project's machine (--add-dir on the same PC)
  const sel = form.querySelector('#mn-proj');
  const extraBox = () => {
    const main = sel.value, mach = (D?.machines || []).find((x) => x.projects.some((p) => p.name === main));
    const others = liveProjects(mach).map((p) => p.name).filter((p) => p !== main);
    form.querySelector('.mn-extra').innerHTML = others.map((p) => `<label class="mn-chk"><input type="checkbox" value="${esc(p)}"> ${esc(p)}</label>`).join('');
    form.querySelector('.mn-extra-w').hidden = !others.length || !D?.meeting_extra; // desk not restarted yet: nothing
  };
  sel.addEventListener('change', extraBox); extraBox();
  el.addEventListener('click', (e) => { if (e.target === el || e.target.closest('[data-mn-cancel]')) close(); });
  el.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  form.onsubmit = async (e) => {
    e.preventDefault();
    const btn = form.querySelector('[type=submit]'); if (btn.disabled) return;
    const subject = form.querySelector('#mn-subj').value.trim(); if (!subject) return;
    btn.disabled = true; btn.textContent = i18n.t('ui.ouverture'); formErr(form, '');
    try {
      const extra = [...form.querySelectorAll('.mn-extra input:checked')].map((x) => x.value);
      const cx = form.querySelector('#mn-ctx'), context = cx.value.trim() ? dictPrefixOf(cx).prefix + cx.value.trim() : ''; // dictated context: "[voice]" (the subject is a title)
      const up = await fpUp(cx); // images of the context: copied to the project's PC
      const r = await post('/api/meeting/open', { project: sel.value, subject, context, ...(extra.length ? { extra_projects: extra } : {}), ...up.att });
      fpDrop(cx.id, up.list);
      close(); autoMark('meet', [r.meeting.id]); // opened by the Director: no second automatic opening
      await poll(); openMeetWin(r.meeting.id);
    } catch (err) { formErr(form, i18n.t('ui.reunion_non_ouverte_0', err.message)); btn.disabled = false; btn.textContent = i18n.t('ui.ouvrir_la_reunion'); }
  };
  form.querySelector(project ? '#mn-subj' : '#mn-proj').focus();
}
document.addEventListener('click', (e) => {
  const n = e.target.closest('[data-meet-new]');
  if (n) { e.stopPropagation(); meetNew(n.dataset.meetNew, n.dataset.project); return; }
  const b = e.target.closest('[data-open-meet]'); if (!b) return;
  e.stopPropagation(); hideTip();
  openMeetWin(b.dataset.openMeet);
}, true);

// Meeting window
// Meeting send button: gray (orange = it goes to Maestro); "two bubbles" icon on phone
const MEET_BUB = '<svg class="mt-snd-ico" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-4 3v-3H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="M19 9h1a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-1v3l-4-3h-3"/></svg>';
const MIC_SVG = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
// Dictation in a field (docs/modules.md#shipped-modules): same mic, Cancel and visualizer as the console, in a
// .field[data-dict=<kind>] wrapper; the target is created on first click (dictTarget). dictField: reduced field (dict-s).
const dictKit = (title) => `<canvas class="mic-viz" hidden aria-hidden="true"></canvas><button type="button" class="mic-cancel" hidden title="${i18n.t('html.annuler_la_dictee_rien_nest_envoye')}">${i18n.t('ui.annuler')}</button><button type="button" class="mic" data-state="idle" title="${title}" aria-label="${title}"${modActive('voice') ? '' : ' hidden'}>${MIC_SVG}</button>`; // no microphone without the voice module
const dictField = (kind, input) => `<div class="field dict-s${input.startsWith('<textarea') ? ' dict-ml' : ''}" data-dict="${kind}">${input}${dictKit(DICT_KINDS[kind].micTitle)}</div>${DICT_KINDS[kind].pieces ? fpStrip(input) : ''}`;
// Field kinds: to ("Dictate to the Producer", "Send to the Producer") or micTitle / okTitle; fill: Confirm puts the text in the
// field without sending (form to finish); grow: height follows the text. "[voice]" prefix: applied by the
// field's send handler when the text goes to Maestro, a worker or a session (dictPrefixOf).
const DICT_KINDS = {
  meet: { name: i18n.t('ui.le_lead'), to: i18n.t('ui.au_lead'), grow: true, pieces: true }, // pieces: fpUp, copied to the PC by the desk
  reply: { name: i18n.t('html.producer'), to: i18n.t('ui.au_producer'), pieces: true }, // to the Producer: send(text, input)
  follow: { name: i18n.t('ui.le_lead'), to: i18n.t('ui.au_lead'), pieces: true },
  ask: { micTitle: i18n.t('ui.dicter_la_question_haiku_lit_la'), okTitle: i18n.t('ui.poser_la_question_entree') },
  aside: { micTitle: i18n.t('ui.dicter_la_question_de_laparte'), okTitle: i18n.t('ui.demander_entree') },
  subj: { micTitle: i18n.t('ui.dicter_le_sujet'), okTitle: i18n.t('ui.mettre_dans_le_champ_sujet_entree'), fill: true },
  ctx: { micTitle: i18n.t('ui.dicter_le_contexte'), okTitle: i18n.t('ui.mettre_dans_le_champ_contexte_entree'), fill: true, pieces: true },
};
for (const k of Object.values(DICT_KINDS)) k.micTitle ||= (i18n.t('ui.dicter') + ' ') + k.to;
function openMeetWin(id, restore, auto) {
  const wid = 'mt:' + id;
  if (objs.has(wid)) { if (isPhone()) { if (!auto) phOpen(wid); return; } if (!auto) refocus(wid); return; }
  const old = wins[wid], w = old?.w || 680, h = old?.h || 860;
  // Restoration on load: D is not declared yet (let further down), do not read it
  wins[wid] = { type: 'meeting', meeting: id, name: (restore ? old?.name : meetById(id)?.subject) || i18n.t('ui.reunion_2'), w, h, unseen: old?.unseen || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win twin mwin';
  el.setAttribute('aria-label', i18n.t('ui.reunion_2_0', id));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar mt-bar">
    <div class="win-t"><div class="mt-kind">${winTile('meet')}<span class="eng mt-with">${i18n.t('ui.reunion_2')}</span></div><h2 class="win-name">${i18n.t('ui.chargement')}</h2>
      <div class="mt-id"><span class="mt-chip mt-chip-p" title="${i18n.t('ui.projet')}">${meetIco('proj')}<span class="mt-chip-t"></span></span><span class="mt-extra" hidden></span><button type="button" class="mt-add" hidden title="${i18n.t('ui.ajouter_un_projet_de_la_meme')}" aria-label="${i18n.t('ui.ajouter_un_projet_a_la_reunion')}">${i18n.t('ui.projet_2')}</button><span class="mt-chip mt-chip-m" title="${i18n.t('ui.machine')}">${meetIco('pc')}<span class="mt-chip-t"></span></span><span class="mt-chip mt-chip-ro" title="${i18n.t('ui.le_lead_lit_le_projet_mais')}">${MEET_LOCK}${i18n.t('ui.lecture_seule_0')}</span><span class="lbl twin-sub"></span></div></div>
    <span class="mt-st"><span class="led"></span><span class="twin-st"></span></span>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.suspendre')}" title="${i18n.t('ui.suspendre_fermer_la_fenetre_la_reunion')}">×</button></div>
    <div class="win-body twin-body mt-body" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="mt-wait" hidden role="status" aria-live="polite"><span class="mt-spin" aria-hidden="true"></span><b class="mt-wait-t">${i18n.t('ui.conclusion_en_cours')}</b><span class="mt-wait-s lbl"></span></div>
    <div class="mt-foot">
      <div class="mt-acts"><span class="mt-note lbl"></span>
        <button type="button" class="key win-btn" data-mt="stop" hidden title="${i18n.t('ui.arreter_la_reponse_en_cours_la')}">${i18n.t('ui.arreter')}</button>
        <button type="button" class="key win-btn" data-mt="end" title="${i18n.t('ui.terminer_la_reunion_sans_plan_le')}">${i18n.t('ui.terminer_sans_plan')}</button>
        <button type="button" class="key win-btn" data-mt="archive" hidden title="${i18n.t('ui.ranger_la_reunion_dans_les_archives')}">${i18n.t('ui.archiver')}</button>
        <button type="button" class="key win-btn" data-mt="unarchive" hidden title="${i18n.t('ui.remettre_la_reunion_dans_conclues_ou')}">${i18n.t('ui.sortir_des_archives')}</button>
        <button type="button" class="key win-btn hot" data-mt="conclude" title="${i18n.t('ui.le_lead_ecrit_le_plan_plan')}">${i18n.t('ui.conclure_ecrire_le_plan')}</button></div>
      <form class="composer mt-comp"><div class="field-col"><div class="field" data-dict="meet">
        <textarea class="mt-in" rows="2" maxlength="20000" placeholder="${i18n.t('ui.ecrire_a_la_reunion')}" title="${i18n.t('ui.entree_envoyer_maj_entree_aller_a')}" aria-label="${i18n.t('ui.message_au_lead_du_projet')}"></textarea>
        ${dictKit(DICT_KINDS.meet.micTitle)}
      </div></div><button type="submit" class="key send" title="${i18n.t('ui.envoyer_a_la_reunion_entree_le')}" aria-label="${i18n.t('ui.envoyer_a_la_reunion')}">${MEET_BUB}<span class="mt-snd-l">${i18n.t('ui.envoyer')}<span class="mt-snd-x"> ${i18n.t('ui.a_la_reunion')}</span></span><svg class="mt-snd-arr" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form>
    </div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(wid, el, () => winPlace(w, h));
  winEnter(wid, restore, auto);
  arrived(wid, auto, restore);
  if (!restore && !auto) phOpen(wid);
  const ta = el.querySelector('.mt-in');
  // Window's dictation target (dictTarget, created on first use: nothing declared further down is read on
  // restoration); the dictated text goes out prefixed "[voice]"
  const mw = { el, data: null, sig: '', busy: false, at: 0, sending: false, get target() { return dictTarget(el.querySelector('[data-dict]')); } };
  ta.addEventListener('input', () => autosize(ta));
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(isPhone() && touchKb.matches)) { e.preventDefault(); el.querySelector('.mt-comp').requestSubmit(); } });
  el.querySelector('.mt-comp').addEventListener('submit', async (e) => {
    e.preventDefault();
    const t = mw.target;
    const text = ta.value, was = t.prefix, fixes = t.fixes;
    if (!text.trim() && !fpList(ta.id).length) return;
    ta.value = ''; autosize(ta);
    if (await meetSay(id, was && text.trim() ? was + text.trim() : text, ta)) {
      // dictated: the voice module learns the retouches and keeps the message in its journal (as /api/send does)
      if (was && (fixes || []).some((f) => f && typeof f.said === 'string')) post('/api/m/voice/dictee/learn', { text: was + text.trim(), fixes }).catch(() => {});
      t.prefix = ''; t.fixes = [];
    } else { t.give(text); t.prefix = was; }
  });
  el.querySelector('.mt-acts').addEventListener('click', (e) => { const b = e.target.closest('[data-mt]'); if (b) meetAction(id, b.dataset.mt, b); });
  el.querySelector('.mt-add').addEventListener('click', (e) => { e.stopPropagation(); meetAddProject(id); });
  meetWins.set(id, mw);
  queueMicrotask(() => refreshMeetWin(id, true));
}
async function meetSay(id, text, inp) { // inp: the composer, its pasted images go with the text (fpUp)
  const mw = meetWins.get(id), n = inp ? fpList(inp.id).length : 0;
  text = text.trim();
  if (!(text || n) || !mw || mw.sending) return false;
  mw.sending = true; mw.pendingText = text; mw.concludeErr = ''; renderMeetWin(id, true);
  try {
    const up = inp ? await fpUp(inp) : { list: [], att: {} };
    await post('/api/meeting/say', { id, text, ...up.att });
    if (inp) { fpDrop(inp.id, up.list); fpRender(inp); }
    mw.pendingText = ''; await refreshMeetWin(id, true); return true;
  }
  catch (e) { mw.pendingText = ''; renderMeetWin(id, true); toast(i18n.t('ui.message_non_envoye_au_lead_0', e.message)); return false; }
  finally { mw.sending = false; }
}
// "+ project": a project of the same machine, read from the next turn on (the session keeps the thread: --resume)
function meetAddProject(id) {
  const d = meetWins.get(id)?.data; if (!d) return;
  const have = new Set([d.project, ...(d.extra_projects || [])]);
  const choices = machineProjects(d.machine).filter((p) => !have.has(p));
  if (!choices.length) return toast(i18n.t('ui.aucun_autre_projet_sur_0', placeOf(d.machine)));
  meetForm?.remove();
  const el = meetForm = Object.assign(document.createElement('div'), { className: 'dict-back meet-back' });
  el.innerHTML = `<form class="dict-pop meet-new" role="dialog" aria-modal="true" aria-labelledby="ma-title">
    <header class="dp-head"><span class="led led-t"></span><h2 class="lbl" id="ma-title">${i18n.t('ui.ajouter_un_projet', esc(placeOf(d.machine)))}</h2></header>
    <p class="mn-help">${i18n.t('ui.le_lead_pourra_lire_ce_projet_0', '<b>' + i18n.t('ui.en_lecture_seule') + '</b>')}</p>
    <label class="lbl" for="ma-proj">${i18n.t('ui.projet')}</label>
    <select id="ma-proj" class="mn-in">${choices.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select>
    <p class="mn-err" role="alert" hidden></p>
    <div class="dp-btns"><button type="button" class="key" data-mn-cancel>${i18n.t('ui.annuler')}</button><button type="submit" class="key">${i18n.t('ui.ajouter')}</button></div></form>`;
  document.body.appendChild(el);
  const form = el.querySelector('form');
  const close = () => { el.remove(); if (meetForm === el) meetForm = null; };
  el.addEventListener('click', (e) => { if (e.target === el || e.target.closest('[data-mn-cancel]')) close(); });
  el.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  form.onsubmit = async (e) => {
    e.preventDefault();
    const btn = form.querySelector('[type=submit]'); if (btn.disabled) return;
    btn.disabled = true; btn.textContent = i18n.t('ui.ajout'); formErr(form, '');
    try { await post('/api/meeting/add_project', { id, project: form.querySelector('#ma-proj').value }); close(); poll(); await refreshMeetWin(id, true); }
    catch (err) { formErr(form, i18n.t('ui.projet_non_ajoute_0', err.message)); btn.disabled = false; btn.textContent = i18n.t('ui.ajouter'); }
  };
  form.querySelector('#ma-proj').focus();
}
async function meetAction(id, act, btn) {
  if (act === 'end' && !confirm(i18n.t('ui.terminer_la_reunion_sans_plan_le_2'))) return;
  btn.disabled = true;
  // Conclude: spinner and "End without a plan" removed from the click on (the server launches the turn before it
  // answers); a refused request brings the buttons back with its error in the window
  const mw = act === 'conclude' ? meetWins.get(id) : null;
  if (mw) { mw.concluding = true; mw.concludeErr = ''; renderMeetWin(id, true); }
  try { await post('/api/meeting/' + (act === 'unarchive' ? 'archive' : act), { id, ...(act === 'unarchive' ? { archived: false } : {}) });
    // A read started before the click may still answer "open": dropped (seq), the window shows "concluding" at once
    if (mw) { mw.seq = (mw.seq || 0) + 1; if (mw.data?.state === 'open') { mw.data = { ...mw.data, state: 'concluding' }; renderMeetWin(id, true); } }
    poll();
    // Archive succeeded: the card closes immediately (Leave archives keeps it open)
    if (act === 'archive') { closeWin('mt:' + id); return; }
    await refreshMeetWin(id, true); }
  catch (e) {
    toast(i18n.t('ui.reunion_3_0', e.message));
    if (mw) { mw.concludeErr = i18n.t('ui.conclusion_non_lancee_0', e.message); mw.concluding = false; renderMeetWin(id, true); }
  }
  if (mw) mw.concluding = false;
  btn.disabled = false;
}
// Conclusion in progress, as the window shows it (spinner): 'send' = request on its way (local, until the server
// answers), 'plan' = the lead writes the plan (server state, survives a reload), 'notify' = plan written, the
// Producer not told yet (meetings loop, every 4 s). A failed notification ends it (note "new try").
function meetConcluding(d, mw) {
  if (mw?.concluding && d.state === 'open') return 'send';
  if (d.state === 'concluding') return 'plan';
  if (d.state === 'concluded' && !d.archived && !d.notify) return 'notify';
  return '';
}
async function refreshMeetWin(id, force) {
  const mw = meetWins.get(id);
  if (!mw || mw.busy) return;
  const s = meetById(id), d = mw.data;
  if (!force) {
    const live = d && (d.turn === 'running' || !!meetConcluding(d, mw));
    const moved = s && d && (s.state !== d.state || s.archived !== d.archived || s.turn !== d.turn || s.updated !== d.updated);
    if (!moved && Date.now() - mw.at < (live ? MEET_LIVE : MEET_IDLE)) return;
  }
  mw.busy = true;
  const seq = mw.seq;
  try {
    const r = await fetch('/api/meeting/' + encodeURIComponent(id), { cache: 'no-store' });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || i18n.t('ui.erreur_0', r.status));
    if (seq !== mw.seq) return;
    mw.data = data;
    if (wins['mt:' + id] && wins['mt:' + id].name !== data.subject) { wins['mt:' + id].name = data.subject; save(); }
    renderMeetWin(id);
  } catch (e) {
    if (!mw.data) mw.el.querySelector('.mt-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.reunion_illisible_0', e.message))}</div>`;
  } finally { mw.busy = false; mw.at = Date.now(); }
}
function meetReplyHtml(r) {
  if (r.text) return `<div class="b-mae twin-md mt-say">${md(r.text)}</div>` + (r.state === 'interrupted' ? `<div class="mt-warn">${i18n.t('ui.reponse_coupee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>` : '');
  const v = r.live || { texts: [], partial: '', tools: [] };
  const said = [...v.texts, v.partial].filter((x) => x && x.trim()).join('\n\n');
  let html = '';
  if (r.state === 'running') {
    const last = v.tools.at(-1);
    html += `<div class="mt-think"><span class="led mt-busy"></span>${r.kind === 'conclude' ? i18n.t('ui.ecrit_le_plan') : i18n.t('ui.reflechit')}${last ? ` · <span class="act-name">${esc(last.name)}</span> <code>${esc(last.text)}</code>` : '…'}</div>`;
  }
  if (said) html += `<div class="b-mae twin-md mt-say${r.state === 'running' ? ' mt-live' : ''}">${md(said)}</div>`;
  if (r.state === 'failed') html += `<div class="mt-warn">${i18n.t('ui.le_lead_na_pas_repondu', r.error ? ' :' : '.')}</div>` + (r.error ? `<pre class="twin-err">${esc(r.error)}</pre>` : '');
  else if (r.state === 'cancelled') html += ('<div class="mt-warn">' + i18n.t('ui.reponse_arretee') + '</div>');
  else if (r.state === 'interrupted') html += `<div class="mt-warn">${i18n.t('ui.reponse_coupee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>`;
  return html;
}
// Project / machine chips (display name of the PC card): redone on each poll (D absent at restoration, renaming)
function renderMeetIds(id) {
  const mw = meetWins.get(id), d = mw?.data;
  if (!d) return;
  const bar = mw.el.querySelector('.win-bar'), place = placeOf(d.machine);
  setText(bar.querySelector('.mt-chip-p .mt-chip-t'), d.project);
  setText(mw.el.querySelector('.mt-with'), i18n.t('ui.reunion_avec_le_0', leadOf(d.project, d.machine)));
  setPh(mw.el.querySelector('.mt-in'), i18n.t('ui.ecrire_a_la_reunion_0', d.project));
  setProp(bar.querySelector('.mt-chip-p'), 'title', i18n.t('ui.projet_0', d.project));
  // Associated projects in small text; "+ project" only if the desk knows how to do it (extra_projects present)
  const extra = d.extra_projects || [], ex = bar.querySelector('.mt-extra');
  setText(ex, extra.map((p) => '+ ' + p).join(' '));
  setProp(ex, 'title', extra.length ? i18n.t('ui.projets_associes_lus_aussi_en_lecture_0', extra.join(', ')) : '');
  setProp(ex, 'hidden', !extra.length);
  const have = new Set([d.project, ...extra]);
  setProp(bar.querySelector('.mt-add'), 'hidden', !D?.meeting_extra || d.state !== 'open' || !!mw.concluding || !machineProjects(d.machine).some((p) => !have.has(p)));
  setText(bar.querySelector('.mt-chip-m .mt-chip-t'), place);
  setProp(bar.querySelector('.mt-chip-m'), 'title', i18n.t('ui.machine_0', place) + (place !== d.machine ? ' (' + d.machine + ')' : ''));
  setText(bar.querySelector('.twin-sub'), [i18n.t('ui.ouverte_0', histStart({ age: meetAge(d) })), d.test ? 'test' : ''].filter(Boolean).join(' · '));
  setProp(bar.querySelector('.twin-sub'), 'title', i18n.t('ui.reunion_2_0', d.id));
}
function renderMeetWin(id, quick) {
  const mw = meetWins.get(id), d = mw?.data;
  if (!d) return;
  const [label, color, led] = meetSt(d);
  const running = d.turn === 'running' && meetLive(d);
  const bar = mw.el.querySelector('.win-bar');
  setProp(bar.querySelector('.mt-st .led'), 'className', 'led ' + (running ? 'mt-busy' : led));
  setText(bar.querySelector('.win-name'), d.subject);
  setProp(bar.querySelector('.win-name'), 'title', d.subject);
  renderMeetIds(id);
  const st = bar.querySelector('.twin-st'); st.textContent = running && d.state === 'open' ? i18n.t('ui.reponse_en_cours') : label;
  bar.querySelector('.mt-st').style.color = color;
  const busy = meetConcluding(d, mw);
  const open = d.state === 'open' && !busy;
  mw.el.querySelector('.mt-comp').hidden = !open;
  mw.el.querySelector('[data-mt=conclude]').hidden = !open;
  // Director 2026-12-15: once the plan is asked for, "End without a plan" goes away (back if the conclusion fails);
  // Stop stays: it interrupts the conclusion and reopens the meeting
  mw.el.querySelector('[data-mt=end]').hidden = !meetLive(d) || !!busy;
  mw.el.querySelector('[data-mt=stop]').hidden = !running;
  const wait = mw.el.querySelector('.mt-wait');
  setProp(wait, 'hidden', !busy);
  setText(wait.querySelector('.mt-wait-s'), { send: i18n.t('ui.demande_envoyee_au_lead'), plan: i18n.t('ui.le_lead_ecrit_le_plan'), notify: i18n.t('ui.envoi_du_plan_au_producer') }[busy] || '');
  // Archive: closed meeting, desk server able to archive (meeting_archive in /api/state)
  const closed = d.state === 'concluded' || d.state === 'ended';
  mw.el.querySelector('[data-mt=archive]').hidden = !D?.meeting_archive || !closed || !!d.archived;
  mw.el.querySelector('[data-mt=unarchive]').hidden = !D?.meeting_archive || !closed || !d.archived;
  mw.el.querySelector('.mt-comp .send').disabled = running || mw.sending;
  mw.el.querySelector('.mt-note').textContent = running ? (d.state === 'concluding' ? i18n.t('ui.le_lead_ecrit_le_plan') : i18n.t('ui.le_lead_repond_2')) : open ? i18n.t('ui.lecture_seule_le_producer_nentend_pas') :
    d.archived ? (d.state === 'concluded' ? i18n.t('ui.archivee_le_plan_execute', d.archived.slice(0, 16)) : i18n.t('ui.archivee_le_0', d.archived.slice(0, 16))) :
    d.state === 'concluded' ? (d.notify?.sent ? i18n.t('ui.plan_remis_au_producer') : d.notify?.skipped ? i18n.t('ui.test_producer_non_prevenu') : d.notify?.error ? i18n.t('ui.producer_pas_encore_prevenu_nouvel_essai') : i18n.t('ui.le_producer_va_recevoir_le_plan')) : '';
  const sig = JSON.stringify([d.state, d.archived, d.turn, d.messages, d.plan_text, d.notify, d.conclude_error, mw.pendingText, mw.concludeErr]);
  if (sig === mw.sig) return;
  mw.sig = sig;
  const body = mw.el.querySelector('.mt-body');
  const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
  let html = '<div class="mt-chat">';
  for (const m of d.messages) {
    if (m.k === 'open') html += `<div class="mt-open"><span class="lbl">${i18n.t('ui.ouverture_2', esc(hhmm(m.at.replace(' ', 'T'))))}</span><b>${esc(m.text)}</b>${m.context ? `<div class="twin-prompt">${esc(m.context)}</div>` : ''}</div>`;
    else if (m.k === 'user') html += `<div class="b-user mt-user">${esc(m.text)}</div>`;
    else if (m.k === 'conclude') html += ('<div class="b-compact">' + i18n.t('ui.conclusion_le_lead_ecrit_le_plan') + '</div>');
    else if (m.kind === 'conclude' && m.state === 'done' && d.plan_text) html += ('<div class="b-compact">' + i18n.t('ui.plan_ecrit_ci_dessous') + '</div>');
    else html += meetReplyHtml(m);
  }
  if (mw.pendingText) html += `<div class="b-user mt-user pending">${esc(mw.pendingText)}</div>`;
  html += '</div>';
  if (d.conclude_error) html += `<div class="mt-warn">${esc(d.conclude_error)}</div>`;
  if (mw.concludeErr && d.state === 'open') html += `<div class="mt-warn mt-conc-err">${esc(mw.concludeErr)}</div>`;
  if (d.plan_text) html += `<span class="lbl">${i18n.t('ui.plan', esc(d.plan || ''))}</span><article class="win-md mt-plan">${mdDoc(d.plan_text)}</article>`;
  domPatch(body, html); // in place: only the new lines are created
  if (atBottom || quick) body.scrollTop = body.scrollHeight;
}
// Meeting opened by Maestro (open_meeting): window placed on its own, once (autoSeen.meet, shared between PCs)
function autoMeetings() {
  const list = D?.meetings || [];
  if (autoList('meet') === null) { autoMark('meet', list.map((m) => m.id), true); return; } // fresh browser: nothing reopened
  const done = new Set(autoList('meet')), add = list.filter((m) => !done.has(m.id));
  if (!add.length) return;
  autoMark('meet', add.map((m) => m.id));
  for (const m of add) {
    if (m.by === 'maestro' && meetLive(m) && meetAge(m) < 3600 && !boxHas('mt:' + m.id)) autoOpen(boxItem('meet', m.id), () => openMeetWin(m.id, false, true));
  }
}

// ---------- Producer on the desk: "show" / "close" commands (docs/desk-tools.md) ----------
// The Producer queues a command (/api/state `desk.pending`); the screen that claims it first (POST /api/desk/ack,
// "won") runs it, at most once: the screen in use right away, the others after DESK_TAKE s. Quiet (default) = the usual
// automatic opening (`autoOpen`: box from BOX_AT cards placed on their own, focus never stolen); urgent =
// brought to the front, but never while the user is typing (falls back to quiet after DESK_URGENT s). No window is
// moved; "close" spares the window where the user has the focus; toast with "Undo".
const DESK_TAKE = 20, DESK_URGENT = 60, DESK_BUSY = 5000;
const deskSeen = new Set(); // commands already claimed (or being claimed) by this screen
const deskKey = (c) => (c.kind === 'meeting' ? 'mt:' : c.kind === 'task' ? 't:' : c.kind === 'report' ? 'r:' : c.kind === 'postit' ? PI_PFX : c.kind === 'mindmap' ? MMUI.PFX : 'u:') + c.target;
const deskBusy = () => {
  if (fullId) return true; // nothing opened by the Producer takes the user out of full screen
  const ae = document.activeElement, typingField = ae && (/^(INPUT|TEXTAREA)$/.test(ae.tagName) || ae.isContentEditable);
  return !!lastKey && Date.now() - lastKey < DESK_BUSY && (typingField || !!msgEl.value.trim());
};
function deskFile(c) {
  const rel = c.target, name = rel.split('/').pop(), ext = (name.split('.').pop() || '').toLowerCase();
  return { rel, name, ext, path: rel, inline: true, kind: ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'].includes(ext) ? 'image' : undefined };
}
function deskToast(text, undo, label, ms = 8000) { // label: button text (default « Annuler »)
  const el = $('#toast'); clearTimeout(toastTimer);
  el.onmouseenter = el.onmouseleave = null; el.textContent = text + ' ';
  const b = document.createElement('button'); b.type = 'button'; b.className = 'key win-btn'; b.textContent = label || i18n.t('ui.annuler');
  b.onclick = () => { undo(); el.hidden = true; };
  el.append(b); el.hidden = false;
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}
async function deskClaim(c, status) {
  try {
    const r = await fetch('/api/desk/ack', { method: 'POST', headers: { 'X-Maestro': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: c.id, status, client: isPhone() ? 'phone' : 'PC' }) });
    return r.ok && (await r.json()).won === true;
  } catch (e) { return false; }
}
function deskShow(c) {
  const wid = deskKey(c), open = c.urgent && (D.now - c.at) < DESK_URGENT && !deskBusy() ? 'now' : 'quiet';
  const label = c.kind === 'meeting' ? (meetById(c.target)?.subject || i18n.t('ui.desk_a_meeting')) : c.kind === 'file' ? c.target.split('/').pop()
    : c.kind === 'postit' ? (piNote(c.target) ? piTitle(piNote(c.target)) : i18n.t('ui.pi_kicker_court'))
    : c.kind === 'mindmap' ? (MMUI.sum(c.target) ? MMUI.titleOf(MMUI.sum(c.target)) : i18n.t('ui.mm_kicker'))
    : (c.kind === 'report' ? i18n.t('ui.desk_a_report') : i18n.t('ui.desk_a_task'));
  const opener = () => (c.kind === 'meeting' ? openMeetWin(c.target, false, open === 'quiet') : c.kind === 'task' ? openTaskWin(c.target, false, open === 'quiet')
    : c.kind === 'report' ? openReportWin(c.target, false, open === 'quiet') : c.kind === 'postit' ? openNoteWin(c.target, false, open === 'quiet')
    : c.kind === 'mindmap' ? MMUI.openCard(c.target, false, open === 'quiet') : openWin(deskFile(c), false, open === 'quiet'));
  const inBox = mbWhere(wid);
  if (inBox) { if (open === 'now') mbOpen(inBox, wid); return; } // filed by the user: floating preview, never taken out of their box
  if (boxHas(wid)) { if (open === 'now') { boxPrune((x) => boxWin(x) === wid); opener(); } return; } // already in the automatic box
  if (objs.has(wid)) { if (open === 'now') opener(); return; } // already open: brought forward only if urgent
  if (open === 'now') opener(); else autoOpen(c.kind === 'file' ? { k: 'file', f: deskFile(c), at: Date.now() } : boxItem(c.kind === 'meeting' ? 'meet' : c.kind === 'postit' ? 'note' : c.kind, c.target), opener); // mindmap: box kind 'mindmap'
  if (objs.has(wid) || boxHas(wid)) deskToast(objs.has(wid) ? i18n.t('ui.desk_opened', label) : i18n.t('ui.desk_filed', label), () => { if (objs.has(wid)) closeWin(wid); else boxPrune((x) => boxWin(x) === wid); });
}
function deskTick() {
  const list = D?.desk?.pending || [];
  for (const c of list) {
    if (deskSeen.has(c.id)) continue;
    const mine = !document.hidden && sinceUse() < 120;
    if (!mine && D.now - c.at < DESK_TAKE) continue; // a screen in use goes first
    const wid = deskKey(c);
    if (c.action === 'close') {
      const el = objs.get(wid);
      if (el && (deskBusy() || el.contains(document.activeElement) || piEditing(wid) || MMUI.st.open?.id === wid)) continue; // the user is using it (unfolded map included): wait (until it expires)
      deskSeen.add(c.id);
      deskClaim(c, el ? 'applied' : 'skipped').then((won) => { if (won && el && objs.has(wid)) closeWin(wid); });
    } else {
      if (c.urgent && D.now - c.at < DESK_URGENT && deskBusy()) continue; // typing: urgent waits (then becomes quiet)
      deskSeen.add(c.id);
      deskClaim(c, 'applied').then((won) => { if (won) pollStep(() => deskShow(c)); });
    }
  }
}

// ---------- Free discussions: the Director's disposable conversations with Claude on the homelab ----------
// Unrelated to projects and the Producer: each discussion is a separate session (web/chats.py, Opus; Sonnet
// when the Producer's quota is in caution). "Discussions" list (tool window `talks`, #dl-btn button under
// "homelab", phone menu); one window per discussion `dl:<id>` (wins type talk, reopened on reload),
// never placed on its own. GRAY send: nothing goes to the Producer, except via "Send to the Producer".
const TALKS_ID = 'talks', TALK_PFX = 'dl:';
const TALK_LIVE = 1000, TALK_IDLE = 10000; // window reread: reply in progress / idle
const TALK_UNDO = 5000; // deletion: "Cancel" for 5 s, /api/talk/delete only afterwards
const TALK_QUOTE = 3000; // "Send to the Producer": last reply quoted, truncated beyond that
WIN_ICO.talk = '<path d="M20 11.5a7.5 7.5 0 0 1-11 6.6L4 19.5l1.4-4.4A7.5 7.5 0 1 1 20 11.5z"/><path d="M8.6 11.5h.01M12.5 11.5h.01M16.4 11.5h.01"/>';
DICT_KINDS.talk = { name: i18n.t('ui.la_discussion'), to: i18n.t('ui.a_la_discussion'), micTitle: i18n.t('ui.dicter_a_la_discussion'), grow: true };
const TALK_ICO = {
  arch: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>',
  out: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M12 18v-6M9.5 14.5 12 12l2.5 2.5"/>',
  del: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/>',
  clip: '<path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9"/>',
};
const talkIco = (k, s = 16) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${TALK_ICO[k]}</svg>`;
const TALK_BUB = '<svg class="mt-snd-ico" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + WIN_ICO.talk + '</svg>';
const talkWins = new Map(); // id -> {el, data, sig, busy, at, sending, pendingText, pendingFiles, pieces, lost}
const talkList = { el: null, sig: '', gone: new Map(), ask: null }; // gone: id -> {title, timer, done} (pending deletion); ask: id whose deletion is being confirmed
const talkById = (id) => (D?.talks || []).find((t) => t.id === id);
const talkTs = (s) => Date.parse(String(s || '').replace(' ', 'T')) / 1000;
const talkNow = () => (typeof D?.now === 'number' ? D.now : Date.now() / 1000);
const talkFileUrl = (id, name) => '/api/talk/file?' + new URLSearchParams({ id, name });
const talkCap = (m) => { const s = String(m || 'opus').replace(/^claude-/, '').split(/[-\s]/)[0]; return s.charAt(0).toUpperCase() + s.slice(1); };
// Model chip: that of the last reply; next message in Sonnet (Producer's quota in caution or worse): says so
function talkModel(d) {
  const q = d.quota || {}, next = q.model || '', prudent = /sonnet/i.test(next);
  if (prudent) {
    const why = { prudence: i18n.t('ui.en_prudence'), tendu: i18n.t('ui.tendu'), plafond: i18n.t('ui.au_plafond') }[q.level] || i18n.t('ui.en_prudence');
    return [i18n.t('ui.sonnet_quota_0', why), i18n.t('ui.prochaine_reponse_en_sonnet_quota_du', why) + (d.model ? (` ` + i18n.t('ui.derniere_reponse', talkCap(d.model))) : ''), true];
  }
  return [talkCap(d.model || next || 'opus'), d.model ? i18n.t('ui.modele_de_la_derniere_reponse') : i18n.t('ui.modele_des_reponses'), false];
}

// "Discussions" list: tool window (like the Journal), reopened on reload
function openTalksWin(restore) {
  if (objs.has(TALKS_ID)) { if (isPhone()) return phOpen(TALKS_ID); winMin(TALKS_ID, false); toFront(TALKS_ID); if (!isVisible(TALKS_ID)) centerOn(TALKS_ID); return; }
  const old = wins[TALKS_ID], w = memoSize(TALKS_ID, 'w', 520), h = memoSize(TALKS_ID, 'h', 640);
  wins[TALKS_ID] = { type: 'talks', w, h, arch: old?.arch || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win wtool dlist';
  el.setAttribute('aria-label', i18n.t('html.discussions_libres'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('talk')}
    <div class="win-t"><div class="win-name">${i18n.t('ui.discussions')}</div><div class="lbl dl-sub">${i18n.t('ui.claude_sur_le_homelab_sans_les')}</div></div>
    <button type="button" class="key win-btn dl-new" title="${i18n.t('ui.nouvelle_discussion_libre_avec_claude_op')}">${i18n.t('ui.nouvelle')}</button>${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body dl-list" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(TALKS_ID, el, () => (restore ? null : memoPlace(TALKS_ID, w, h)) || winPlace(w, h));
  winEnter(TALKS_ID, restore, false); // opened by the Director
  talkList.el = el; talkList.sig = '';
  if (!restore) phOpen(TALKS_ID);
  queueMicrotask(renderTalkList); // on reload, after the whole script has been read (D)
}
function talkRowHtml(r) {
  const g = talkList.gone.get(r.id);
  if (g) return g.done ? '' : `<div class="dl-row dl-gone" data-talk-row="${esc(r.id)}" role="status"><span class="dl-gone-t">${i18n.t('ui.supprimee', esc(r.title))}</span>` +
    `<button type="button" class="key win-btn dl-undo" data-dl-undo="${esc(r.id)}" title="${i18n.t('ui.garder_la_discussion_rien_na_encore')}">${i18n.t('ui.annuler')}</button></div>`;
  if (talkList.ask === r.id) return `<div class="dl-row dl-gone dl-ask" data-talk-row="${esc(r.id)}" role="alertdialog" aria-label="${i18n.t('ui.supprimer', esc(r.title))}">` +
    `<span class="dl-gone-t"><b>${i18n.t('ui.dl_suppr_q', esc(r.title))}</b><small>${i18n.t('ui.dl_suppr_d')}</small></span>` +
    `<button type="button" class="key win-btn dl-undo" data-dl-no="${esc(r.id)}">${i18n.t('ui.non')}</button>` +
    `<button type="button" class="key win-btn dl-undo dl-yes" data-dl-yes="${esc(r.id)}">${i18n.t('ui.supprimer_3')}</button></div>`;
  const n = r.turns || 0, age = talkNow() - talkTs(r.updated);
  const sub = [isNaN(age) ? '' : ago(Math.max(0, age)), n ? (i18n.many(n) ? i18n.t('ui.n_messages', n) : i18n.t('ui.n_message', n)) : i18n.t('ui.vide'),
    r.busy ? i18n.t('ui.repond') : r.state === 'failed' || r.state === 'interrupted' ? i18n.t('ui.reponse_coupee') : ''].filter(Boolean).join(' · ');
  return `<div class="dl-row${r.busy ? ' busy' : ''}" data-talk-row="${esc(r.id)}">` +
    `<div class="dl-open" role="button" tabindex="0" data-open-talk="${esc(r.id)}" title="${i18n.t('ui.ouvrir_la_discussion', esc(r.id))}">` +
    `<span class="dl-ic"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.talk}</svg>${r.busy ? ('<span class="led mt-busy" title="' + i18n.t('ui.claude_repond') + '"></span>') : ''}</span>` +
    `<span class="dl-tx"><b class="dl-t" title="${i18n.t('ui.double_clic_renommer')}">${esc(r.title)}</b><small>${tm(esc(sub))}</small></span></div>` +
    `<button type="button" class="dl-act" data-dl-arch="${esc(r.id)}" data-on="${r.archived ? '0' : '1'}" title="${r.archived ? i18n.t('ui.sortir_des_archives') : i18n.t('ui.archiver_gardee_rangee_dans_archives')}" aria-label="${r.archived ? i18n.t('ui.sortir_des_archives_0', esc(r.title)) : i18n.t('ui.archiver_0', esc(r.title))}">${talkIco(r.archived ? 'out' : 'arch')}</button>` +
    `<button type="button" class="dl-act dl-del" data-dl-del="${esc(r.id)}" title="${i18n.t('ui.supprimer_fil_fichiers_et_session_efface')}" aria-label="${i18n.t('ui.supprimer', esc(r.title))}">${talkIco('del')}</button></div>`;
}
function renderTalkList() {
  const el = talkList.el; if (!el || !D) return;
  const rows = D.talks || [], ready = D.talk || { ok: true, why: '' };
  for (const [id, g] of talkList.gone) if (g.done && !rows.some((r) => r.id === id)) talkList.gone.delete(id); // erased: forgotten
  if (el.querySelector('.dl-ren')) return; // renaming in progress: do not rewrite
  const live = rows.filter((r) => !r.archived), arch = rows.filter((r) => r.archived);
  // Compared with the last HTML written (row times are minute-level): no rewrite every minute when nothing changed
  const html = (ready.ok ? '' : `<div class="dl-band" role="status"><b>${i18n.t('ui.discussions_indisponibles')}</b><span>${esc(ready.why || i18n.t('ui.raison_inconnue'))}</span></div>`) +
    (live.length ? `<div class="dl-rows">${live.map(talkRowHtml).join('')}</div>` : `<div class="win-msg dl-empty">${i18n.t('ui.aucune_discussion_en_cours', ready.ok ? (' ' + i18n.t('ui.nouvelle_discussion_en_ouvre_une_claude')) : '')}</div>`) +
    (arch.length ? `<details class="mem-grp dl-arch"${wins[TALKS_ID]?.arch ? ' open' : ''}><summary>${i18n.t('ui.archives')} <span class="mem-n">${arch.length}</span></summary><div class="dl-rows">${arch.map(talkRowHtml).join('')}</div></details>` : '');
  const sig = tmKey(html), body = el.querySelector('.dl-list');
  if (sig === talkList.sig && tmPatch(body, html)) return;
  talkList.sig = sig;
  const nb = el.querySelector('.dl-new'); // written with the list only (talkNew disables it during its request)
  nb.disabled = !ready.ok;
  nb.title = ready.ok ? i18n.t('ui.nouvelle_discussion_libre_avec_claude_op') : i18n.t('ui.indisponible_0', ready.why || i18n.t('ui.raison_inconnue'));
  const top = body.scrollTop;
  domPatch(body, html);
  body.scrollTop = top;
}
async function talkNew(btn) {
  if (btn?.disabled) return;
  if (btn) btn.disabled = true;
  try {
    const r = await post('/api/talk/open', { text: '', attachments: [] });
    await poll(); openTalkWin(r.talk.id);
    objs.get(TALK_PFX + r.talk.id)?.querySelector('.dl-in')?.focus({ preventScroll: true });
  } catch (e) { toast(i18n.t('ui.discussion_non_ouverte_0', e.message)); }
  if (btn) btn.disabled = !(D?.talk?.ok ?? true);
}
// Delete: the row becomes "deleted · Cancel"; /api/talk/delete goes out only after TALK_UNDO
function talkDelete(id) {
  if (talkList.gone.has(id)) return;
  const g = { title: talkById(id)?.title || i18n.t('ui.discussion'), done: false, timer: 0 };
  g.timer = setTimeout(async () => {
    g.done = true; talkList.sig = ''; renderTalkList();
    try {
      await post('/api/talk/delete', { id });
      if (objs.has(TALK_PFX + id)) { closeWin(TALK_PFX + id); if (isPhone()) phRender(true); }
      poll();
    } catch (e) { talkList.gone.delete(id); talkList.sig = ''; renderTalkList(); toast(i18n.t('ui.discussion_non_supprimee_0', e.message)); }
  }, TALK_UNDO);
  talkList.gone.set(id, g); talkList.sig = ''; renderTalkList();
}
function talkUndo(id) {
  const g = talkList.gone.get(id); if (!g || g.done) return;
  clearTimeout(g.timer); talkList.gone.delete(id); talkList.sig = ''; renderTalkList();
}
async function talkArchive(id, archived) {
  try {
    await post('/api/talk/archive', { id, archived });
    if (archived && objs.has(TALK_PFX + id)) { closeWin(TALK_PFX + id); if (isPhone()) phRender(true); } // filed: its window closes
    else await refreshTalkWin(id, true);
    await poll();
  } catch (e) { toast(i18n.t('ui.discussion_2_0', e.message)); }
}
// Rename in place (list or window header): Enter saves, Esc gives up; leaving the field saves
function talkRename(node, id) {
  if (!node || node.querySelector('.dl-ren') || node.classList.contains('dl-ren')) return;
  const old = node.textContent;
  const inp = Object.assign(document.createElement('input'), { className: 'dl-ren', value: old, maxLength: 80, type: 'text' });
  inp.setAttribute('aria-label', i18n.t('ui.nom_de_la_discussion'));
  node.replaceWith(inp); inp.focus(); inp.select();
  let done = false;
  const end = async (ok) => {
    if (done) return; done = true;
    const v = inp.value.replace(/\s+/g, ' ').trim();
    inp.replaceWith(node);
    if (!ok || !v || v === old) return;
    node.textContent = v;
    try {
      await post('/api/talk/rename', { id, title: v });
      if (wins[TALK_PFX + id]) { wins[TALK_PFX + id].name = v; save(); }
      talkList.sig = ''; await poll(); refreshTalkWin(id, true);
    } catch (e) { node.textContent = old; toast(i18n.t('ui.discussion_non_renommee_0', e.message)); }
  };
  inp.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); end(true); } else if (e.key === 'Escape') { e.preventDefault(); end(false); }
  });
  inp.addEventListener('blur', () => end(true));
  for (const ev of ['click', 'dblclick']) inp.addEventListener(ev, (e) => e.stopPropagation());
}
let talkOpenTimer = 0;
document.addEventListener('click', (e) => {
  const t = e.target;
  if (t.closest?.('#dl-btn')) { openTalksWin(); return; }
  const inList = talkList.el && talkList.el.contains(t);
  if (!inList) return;
  if (t.closest('.dl-new')) { talkNew(t.closest('.dl-new')); return; }
  const u = t.closest('[data-dl-undo]'); if (u) { talkUndo(u.dataset.dlUndo); return; }
  const a = t.closest('[data-dl-arch]'); if (a) { a.disabled = true; talkArchive(a.dataset.dlArch, a.dataset.on === '1'); return; }
  const d = t.closest('[data-dl-del]'); if (d) { talkList.ask = d.dataset.dlDel; talkList.sig = ''; renderTalkList(); talkList.el.querySelector('[data-dl-no]')?.focus({ preventScroll: true }); return; } // asked first (definitive after 5 s)
  const ny = t.closest('[data-dl-no],[data-dl-yes]');
  if (ny) { const yes = ny.dataset.dlYes; talkList.ask = null; talkList.sig = ''; if (yes) talkDelete(yes); else renderTalkList(); return; }
  const o = t.closest('[data-open-talk]'); if (!o || t.closest('.dl-ren')) return;
  clearTimeout(talkOpenTimer);
  // Click on the title: opening slightly delayed (a double-click renames instead)
  if (t.closest('.dl-t')) { if (e.detail < 2) talkOpenTimer = setTimeout(() => openTalkWin(o.dataset.openTalk), 260); return; }
  openTalkWin(o.dataset.openTalk);
});
document.addEventListener('keydown', (e) => {
  const o = e.target.closest?.('.dl-open[data-open-talk]');
  if (o && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openTalkWin(o.dataset.openTalk); }
});
document.addEventListener('dblclick', (e) => {
  const t = e.target.closest?.('.dl-t,.dlwin .dl-bar .win-name'); if (!t) return;
  e.preventDefault(); clearTimeout(talkOpenTimer);
  const id = t.closest('[data-talk-row]')?.dataset.talkRow || t.closest('[data-obj]')?.dataset.obj?.slice(TALK_PFX.length);
  if (id) talkRename(t, id);
});
world.addEventListener('toggle', (e) => {
  if (!e.target.classList?.contains('dl-arch') || !wins[TALKS_ID]) return;
  if (!!wins[TALKS_ID].arch === e.target.open) return;
  if (e.target.open) wins[TALKS_ID].arch = true; else delete wins[TALKS_ID].arch;
  save();
}, true);

// Discussion window
function openTalkWin(id, restore) {
  const wid = TALK_PFX + id;
  if (objs.has(wid)) { if (isPhone()) { phOpen(wid); return; } refocus(wid); return; }
  const old = wins[wid], w = old?.w || 660, h = old?.h || 820;
  // Restoration on load: D is not declared yet (let further down), do not read it
  wins[wid] = { type: 'talk', talk: id, name: (restore ? old?.name : talkById(id)?.title) || i18n.t('ui.discussion'), w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win twin dlwin';
  el.setAttribute('aria-label', i18n.t('ui.discussion_libre_0', id));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar dl-bar">${winTile('talk')}
    <div class="win-t"><span class="eng dl-kind">${i18n.t('ui.discussion_libre')}</span><h2 class="win-name" title="${i18n.t('ui.double_clic_renommer')}">${esc(wins[wid].name)}</h2>
      <div class="dl-id"><span class="dl-model" hidden></span><span class="lbl twin-sub"></span></div></div>
    <span class="mt-st dl-st"><span class="led"></span><span class="twin-st"></span></span>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer_la_fenetre_la_discussion_reste')}">×</button></div>
    <div class="dl-band" hidden role="status"></div>
    <details class="dl-files" hidden><summary><span>${i18n.t('ui.fichiers')}</span> <span class="mem-n"></span></summary><div class="dl-flist" data-scroll></div></details>
    <div class="win-body twin-body dl-body" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="dl-foot">
      <div class="mt-acts"><span class="mt-note lbl dl-note"></span>
        <button type="button" class="key win-btn" data-dl="stop" hidden title="${i18n.t('ui.arreter_la_reponse_en_cours_la_2')}">${i18n.t('ui.arreter')}</button>
        <button type="button" class="key win-btn" data-dl="archive" title="${i18n.t('ui.ranger_la_discussion_dans_archives_de')}">${i18n.t('ui.archiver')}</button>
        <button type="button" class="key win-btn" data-dl="unarchive" hidden title="${i18n.t('ui.remettre_la_discussion_dans_la_liste')}">${i18n.t('ui.sortir_des_archives')}</button>
        <button type="button" class="key win-btn" data-dl="producer" title="${i18n.t('ui.envoyer_au_producer_la_derniere_reponse')}">${i18n.t('html.envoyer_au_producer')}</button></div>
      <div class="pj dl-pj" hidden aria-label="${i18n.t('html.pieces_jointes_du_message')}"></div>
      <form class="composer mt-comp dl-comp"><div class="field-col"><div class="field" data-dict="talk">
        <textarea class="mt-in dl-in" rows="2" maxlength="20000" placeholder="${i18n.t('ui.ecrire_a_la_discussion')}" title="${i18n.t('ui.entree_envoyer_maj_entree_aller_a_2')}" aria-label="${i18n.t('ui.message_a_la_discussion')}"></textarea>
        ${dictKit(DICT_KINDS.talk.micTitle)}
      </div><div class="dl-under"><button type="button" class="clip dl-clip" title="${i18n.t('ui.joindre_une_image_ou_un_fichier')}" aria-label="${i18n.t('html.joindre_un_fichier')}">${talkIco('clip', 15)}<span>${i18n.t('html.joindre')}</span></button><input type="file" class="dl-file" multiple hidden></div></div>
        <button type="submit" class="key send" title="${i18n.t('ui.envoyer_a_la_discussion_entree_claude')}" aria-label="${i18n.t('ui.envoyer_a_la_discussion')}">${TALK_BUB}<span class="mt-snd-l">${i18n.t('ui.envoyer')}</span><svg class="mt-snd-arr" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form>
    </div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(wid, el, () => winPlace(w, h));
  winEnter(wid, restore, false); // always opened by the Director (never placed on its own)
  arrived(wid, false, restore);
  if (!restore) phOpen(wid);
  const tw = { el, data: null, sig: '', busy: false, at: 0, sending: false, pendingText: '', pendingFiles: [], pieces: [], lost: '',
    get target() { return dictTarget(el.querySelector('[data-dict]')); } };
  talkWins.set(id, tw);
  const ta = el.querySelector('.dl-in'), file = el.querySelector('.dl-file');
  ta.addEventListener('input', () => autosize(ta));
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(isPhone() && touchKb.matches)) { e.preventDefault(); el.querySelector('.dl-comp').requestSubmit(); } });
  el.querySelector('.dl-comp').addEventListener('submit', (e) => { e.preventDefault(); talkSay(id); });
  // Attachments: Ctrl+V (image or files, text keeps priority), drag-and-drop onto the window, paperclip
  const add = (fl) => { piecesAdd(tw.pieces, fl); renderTalkPieces(id); };
  ta.addEventListener('paste', (e) => { const fl = clipFiles(e); if (fl) { e.preventDefault(); add(fl); } });
  el.querySelector('.dl-clip').addEventListener('click', () => file.click());
  file.addEventListener('change', () => { add(file.files); file.value = ''; ta.focus({ preventScroll: true }); });
  for (const t of ['dragenter', 'dragover']) el.addEventListener(t, (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; el.classList.add('drop'); });
  el.addEventListener('dragleave', (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove('drop'); });
  el.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); el.classList.remove('drop'); add(e.dataTransfer.files); ta.focus({ preventScroll: true }); });
  el.querySelector('.dl-pj').addEventListener('click', (e) => {
    const x = e.target.closest('[data-dl-pj]'); if (!x || tw.sending) return;
    const p = tw.pieces.find((q) => q.id === +x.dataset.dlPj);
    if (p) { talkDropPiece(tw, p); renderTalkPieces(id); ta.focus({ preventScroll: true }); }
  });
  el.querySelector('.mt-acts').addEventListener('click', (e) => { const b = e.target.closest('[data-dl]'); if (b && !b.disabled) talkAction(id, b.dataset.dl, b); });
  queueMicrotask(() => refreshTalkWin(id, true));
}
function talkDropPiece(tw, p) {
  const i = tw.pieces.indexOf(p); if (i < 0) return;
  tw.pieces.splice(i, 1);
  if (p.url) URL.revokeObjectURL(p.url);
}
function renderTalkPieces(id) {
  const tw = talkWins.get(id); if (!tw) return;
  const box = tw.el.querySelector('.dl-pj');
  box.hidden = !tw.pieces.length;
  box.innerHTML = pjHtml(tw.pieces, 'data-dl-pj', tw.sending);
}
// Send: attachments first (/api/upload, kept if the message fails), then /api/talk/say; failure → toast, text given back to the field
async function talkSay(id) {
  const tw = talkWins.get(id); if (!tw || tw.sending) return;
  const ta = tw.el.querySelector('.dl-in'), t = tw.target;
  const raw = ta.value, was = t.prefix, list = tw.pieces.slice();
  const text = raw.trim() ? (was ? was + raw.trim() : raw.trim()) : '';
  if (!text && !list.length) return;
  tw.sending = true; tw.pendingText = text; tw.pendingFiles = list.map((p) => p.name);
  ta.value = ''; autosize(ta);
  renderTalkPieces(id); renderTalkWin(id, true);
  try {
    for (const p of list) if (!p.up) await uploadPiece(p, () => renderTalkPieces(id));
    await post('/api/talk/say', { id, text, attachments: list.map((p) => p.up.rel) });
    list.forEach((p) => talkDropPiece(tw, p));
    t.prefix = ''; t.fixes = [];
    tw.pendingText = ''; tw.pendingFiles = [];
    tw.sending = false; renderTalkPieces(id);
    poll(); await refreshTalkWin(id, true);
  } catch (e) {
    tw.pendingText = ''; tw.pendingFiles = [];
    if (raw.trim()) { t.give(raw); t.prefix = was; }
    toast(i18n.t('ui.message_non_envoye_a_la_discussion_0', e.message));
  } finally { tw.sending = false; renderTalkPieces(id); renderTalkWin(id, true); }
}
async function talkAction(id, act, btn) {
  const tw = talkWins.get(id), d = tw?.data;
  if (act === 'producer') return talkToProducer(id, btn);
  if (act === 'archive' || act === 'unarchive') { btn.disabled = true; await talkArchive(id, act === 'archive'); btn.disabled = false; return; }
  if (act === 'stop') {
    btn.disabled = true;
    try { await post('/api/talk/stop', { id }); await refreshTalkWin(id, true); poll(); } catch (e) { toast(i18n.t('ui.discussion_2_0', e.message)); }
    btn.disabled = false;
  }
  return d;
}
const talkLastAnswer = (d) => [...(d?.messages || [])].reverse().find((m) => m.k === 'session' && (m.text || '').trim());
// Like the aside: normal send(); failure → text given back to the Producer's input area (giveBack)
async function talkToProducer(id, btn) {
  const d = talkWins.get(id)?.data, last = talkLastAnswer(d);
  if (!last) return toast(i18n.t('ui.aucune_reponse_a_envoyer'));
  let q = last.text.trim();
  if (q.length > TALK_QUOTE) q = q.slice(0, TALK_QUOTE).trimEnd() + ' […]';
  const quote = q.split('\n').map((l) => '> ' + l).join('\n'), text = i18n.t('ui.a_propos_de_la_discussion', d.title) + '\n' + quote;
  btn.disabled = true;
  if (await send(text, false, null, [quote])) toast(i18n.t('ui.envoye_au_producer'));
  else giveBack(text, [quote]);
  setTimeout(() => { btn.disabled = false; }, 3000);
}
async function refreshTalkWin(id, force) {
  const tw = talkWins.get(id);
  if (!tw || tw.busy) return;
  if (!force) {
    const d = tw.data, s = talkById(id);
    const moved = s && d && (s.updated !== d.updated || s.busy !== d.busy || s.turns !== d.turns || s.archived !== d.archived || s.title !== d.title);
    if (!moved && Date.now() - tw.at < (d?.busy ? TALK_LIVE : TALK_IDLE)) return;
    if (!mayRead(TALK_PFX + id)) return; // out of sight: reread when it comes back (wake)
  }
  tw.busy = true;
  try {
    const r = await fetch('/api/talk/' + encodeURIComponent(id), { cache: 'no-store' });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(r.status === 404 && (!data.error || ['introuvable', 'not found'].includes(data.error)) ? i18n.t('ui.discussions_pas_encore_servies_bureau_a') : data.error || i18n.t('ui.erreur_0', r.status)); e.status = r.status; throw e; }
    tw.data = data; tw.lost = '';
    const w = wins[TALK_PFX + id];
    if (w && w.name !== data.title) { w.name = data.title; save(); }
    renderTalkWin(id);
  } catch (e) {
    tw.lost = e.message;
    if (!tw.data || /inconnue|unknown/.test(e.message)) { tw.data = null; tw.sig = ''; tw.el.querySelector('.dl-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.discussion_illisible_0', e.message))}</div>`; }
  } finally { tw.busy = false; tw.at = Date.now(); }
}
setInterval(() => { for (const id of talkWins.keys()) refreshTalkWin(id); }, TALK_LIVE);
function talkAttHtml(id, names) {
  if (!names?.length) return '';
  return `<span class="dl-att">${names.map((n) => {
    const url = talkFileUrl(id, 'pj/' + n), ext = (/\.([^.]+)$/.exec(n) || [])[1]?.toLowerCase() || '';
    return IMG_EXT_TALK.has(ext) ? `<a class="dl-att-img" href="${esc(url)}" title="${esc(n)}"><img alt="${esc(n)}" src="${esc(url)}" loading="lazy"></a>`
      : `<a class="dl-att-f" href="${esc(url)}" title="${esc(n)}"><span class="att-ico">${esc(ext.slice(0, 4).toUpperCase() || '?')}</span><span class="att-name">${esc(n)}</span></a>`;
  }).join('')}</span>`;
}
const IMG_EXT_TALK = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp']);
function talkReplyHtml(r) {
  const meta = () => {
    const bits = [talkCap(r.model), hhmm(String(r.at).replace(' ', 'T')), r.cost != null ? asideCostTxt(r.cost) : ''].filter(Boolean).join(' · ');
    return `<div class="dl-meta" title="${i18n.t('ui.modele_heure_du_message_cout_en')}">${esc(bits)}</div>`;
  };
  if (r.text) return `<div class="dl-ans"><div class="b-mae twin-md mt-say">${md(r.text)}</div>` +
    (r.state === 'interrupted' || r.state === 'cancelled' ? `<div class="mt-warn">${i18n.t('ui.reponse', r.state === 'cancelled' ? i18n.t('ui.arretee') : i18n.t('ui.coupee'), r.cause ? ' : ' + esc(r.cause) : '')}</div>` : '') + meta() + '</div>';
  const v = r.live || { texts: [], partial: '', tools: [] };
  const said = [...(v.texts || []), v.partial].filter((x) => x && x.trim()).join('\n\n');
  let html = '<div class="dl-ans">';
  if (r.state === 'running') {
    const last = (v.tools || []).at(-1);
    html += `<div class="mt-think"><span class="led mt-busy"></span>${i18n.t('ui.reflechit')}${last ? ` · <span class="act-name">${esc(last.name)}</span> <code>${esc(last.text || '')}</code>` : '…'}</div>`;
  }
  if (said) html += `<div class="b-mae twin-md mt-say${r.state === 'running' ? ' mt-live' : ''}">${md(said)}</div>`;
  if (r.state === 'failed') html += `<div class="mt-warn">${i18n.t('ui.pas_de_reponse_2', r.error ? ' :' : '.')}</div>` + (r.error ? `<pre class="twin-err">${esc(r.error)}</pre>` : '');
  else if (r.state === 'cancelled') html += `<div class="mt-warn">${i18n.t('ui.reponse_arretee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>`;
  else if (r.state === 'interrupted') html += `<div class="mt-warn">${i18n.t('ui.reponse_coupee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>`;
  else if (r.state === 'done') html += ('<div class="mt-warn dl-empty-a">' + i18n.t('ui.reponse_vide') + '</div>');
  if (r.state !== 'running') html += meta();
  return html + '</div>';
}
const TALK_ST = { running: [i18n.t('ui.reponse_en_cours'), 'var(--txt-h)'], archived: [i18n.t('ui.archivee'), 'var(--lbl)'], cut: [i18n.t('ui.reponse_coupee_3'), 'var(--r3)'], open: [i18n.t('ui.ouverte'), 'var(--txt-h)'] };
function renderTalkWin(id, quick) {
  const tw = talkWins.get(id), d = tw?.data;
  if (!d) return;
  const el = tw.el, bar = el.querySelector('.dl-bar'), q = d.quota || {}, ready = d.ready || { ok: true };
  setPh(el.querySelector('.dl-in'), i18n.t('ui.ecrire_a_la_discussion')); // after the script has been read (phRO)
  const running = !!d.busy;
  const nameEl = bar.querySelector('.win-name');
  if (nameEl) { setText(nameEl, d.title); setProp(nameEl, 'title', i18n.t('ui.double_clic_renommer_0', d.title)); }
  const [ml, mt, prudent] = talkModel(d), chip = bar.querySelector('.dl-model');
  setProp(chip, 'hidden', false); setText(chip, ml); setProp(chip, 'title', mt); chip.classList.toggle('prudent', prudent);
  const ct = talkTs(d.created);
  setText(bar.querySelector('.twin-sub'), isNaN(ct) ? '' : i18n.t('ui.ouverte_0', histStart({ age: talkNow() - ct })));
  setProp(bar.querySelector('.twin-sub'), 'title', (i18n.t('ui.discussion') + ' ') + d.id);
  const [label, color] = running ? TALK_ST.running : d.archived ? TALK_ST.archived : d.state === 'failed' || d.state === 'interrupted' ? TALK_ST.cut : TALK_ST.open;
  setText(bar.querySelector('.dl-st .twin-st'), label);
  setStyle(bar.querySelector('.dl-st'), 'color', color);
  setProp(bar.querySelector('.dl-st .led'), 'className', 'led' + (running ? ' mt-busy' : ''));
  // Banner: discussions unavailable (token…) or Producer's quota hard limit
  const band = el.querySelector('.dl-band');
  const resets = q.resets ? hhmm(new Date(q.resets * 1000).toISOString()) : '';
  const bandTxt = !ready.ok ? [i18n.t('ui.discussions_indisponibles'), ready.why || ''] : q.blocked ? [i18n.t('ui.limite_de_quota_du_producer'), resets ? i18n.t('ui.reprise_apres_0', resets) : i18n.t('ui.reprise_au_reset_de_la_fenetre')] : null;
  setProp(band, 'hidden', !bandTxt);
  if (bandTxt) { const bh = `<b>${esc(bandTxt[0])}</b><span>${esc(bandTxt[1])}</span>`; if (band.dataset.h !== bh) { band.dataset.h = bh; domPatch(band, bh); } setProp(band, 'title', q.why || ''); }
  const blocked = !ready.ok || !!q.blocked;
  el.querySelector('[data-dl=stop]').hidden = !running;
  el.querySelector('[data-dl=archive]').hidden = !!d.archived;
  el.querySelector('[data-dl=unarchive]').hidden = !d.archived;
  el.querySelector('[data-dl=producer]').disabled = !talkLastAnswer(d);
  setProp(el.querySelector('.dl-comp .send'), 'disabled', running || tw.sending || blocked);
  setText(el.querySelector('.dl-note'), tw.sending ? i18n.t('ui.envoi_2') : running ? i18n.t('ui.claude_repond_2') : blocked ? i18n.t('ui.rien_ne_part_pour_le_moment') : i18n.t('ui.a_part_le_producer_nentend_pas'));
  // Session files (written by Claude, attachments in pj/)
  const files = d.files || [], fd = el.querySelector('.dl-files');
  fd.hidden = !files.length;
  fd.querySelector('.mem-n').textContent = files.length;
  const fsig = JSON.stringify(files);
  if (fd.dataset.sig !== fsig) {
    fd.dataset.sig = fsig;
    domPatch(fd.querySelector('.dl-flist'), files.map((f) => `<a class="dl-f" href="${esc(talkFileUrl(d.id, f.name))}" title="${esc(f.name)}">` +
      `<span class="att-ico">${esc(((/\.([^.]+)$/.exec(f.name) || [])[1] || '?').slice(0, 4).toUpperCase())}</span><span class="dl-fn">${esc(f.name)}</span>` +
      `<span class="dl-fs">${f.pj ? i18n.t('ui.piece_jointe_0', sizeTxt(f.size)) : sizeTxt(f.size)}</span></a>`).join(''));
  }
  const sig = JSON.stringify([d.messages, tw.pendingText, tw.pendingFiles]);
  if (sig === tw.sig) return;
  tw.sig = sig;
  const body = el.querySelector('.dl-body');
  const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
  let html = '<div class="mt-chat dl-chat">';
  for (const m of d.messages || []) {
    if (m.k === 'user') html += `<div class="b-user mt-user dl-user">${esc(m.text || '')}${talkAttHtml(d.id, m.files)}</div>`;
    else html += talkReplyHtml(m);
  }
  if (tw.pendingText || tw.pendingFiles.length) html += `<div class="b-user mt-user dl-user pending">${esc(tw.pendingText)}${tw.pendingFiles.length ? `<span class="dl-att"><span class="dl-att-f">${esc(tw.pendingFiles.join(', '))}</span></span>` : ''}</div>`;
  if (!(d.messages || []).length && !tw.pendingText && !tw.pendingFiles.length) html += ('<div class="dl-hello"><b>' + i18n.t('ui.discussion_libre') + '</b><span>' + i18n.t('ui.claude_opus_sur_le_homelab_a') + '</span></div>');
  html += '</div>';
  domPatch(body, html); // in place: only the new lines are created
  if (atBottom || quick) body.scrollTop = body.scrollHeight;
}

// ---------- Aside: parallel, disposable discussion about a selected text ----------
// Selection in the conversation, a task, a report, a document, the Memory or a question →
// small "Ask…" button → aside window. The thread exists only in the page: closing the
// window (or reloading) erases it; nothing goes to Maestro except via "Send to Maestro".
const ASIDE_SRC = '.chat .b-mae,.chat .b-user,.twin-body,.twin-ans,.rwin-body,.win-md,.win-pre,.mem-body,.q-text,.as-body';
const ASIDE_QUOTE = 4000, ASIDE_CTX = 40000;
const ASIDE_MODES = {
  haiku: [i18n.t('ui.haiku'), i18n.t('ui.haiku_rapide_tres_peu_couteux_contexte')],
  sonnet: [i18n.t('ui.sonnet'), i18n.t('ui.sonnet_pour_une_question_plus_difficile')],
  full: [i18n.t('ui.contexte_complet'), i18n.t('ui.contexte_complet_du_producer_une_branche')],
};
const asides = new Map(); // id -> {el, quote, source, history: [{q, a}], mode, busy}
let asideSeq = 0, asideSel = null;
const asideBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'key aside-btn', textContent: i18n.t('ui.demander'), hidden: true });
asideBtn.title = i18n.t('ui.discussion_a_cote_sur_ce_passage');
document.body.appendChild(asideBtn);
// Bounded context around the excerpt (long document: the part surrounding it)
function aroundQuote(text, quote) {
  text = String(text || '').trim();
  if (text.length <= ASIDE_CTX) return text;
  const i = Math.max(0, text.indexOf(quote.slice(0, 200)));
  const s = clamp(i - ASIDE_CTX / 2, 0, text.length - ASIDE_CTX);
  return (s ? '…' : '') + text.slice(s, s + ASIDE_CTX) + (s + ASIDE_CTX < text.length ? '…' : '');
}
const bubbleText = (el) => { const c = el.cloneNode(true); c.querySelectorAll('.ts').forEach((t) => t.remove()); return c.innerText.trim(); };
// Where the selection comes from: kind, title, task (context read by the server) or context text
function asideSource(node, quote) {
  const el = node.closest?.(ASIDE_SRC); if (!el) return null;
  const obj = el.closest('[data-obj]'), oid = obj?.dataset.obj || '', name = obj?.querySelector('.win-name')?.textContent || '';
  if (el.matches('.b-mae,.b-user') && el.parentElement === chatEl) {
    let ctx = (el.classList.contains('b-mae') ? i18n.t('ui.reponse_du_producer_c1') : i18n.t('ui.message_du_director_2')) + '\n' + bubbleText(el);
    if (el.classList.contains('b-mae')) { // the Director's question that came before
      let p = el.previousElementSibling;
      while (p && !p.classList.contains('b-user')) p = p.previousElementSibling;
      if (p) ctx = i18n.t('ui.message_du_director_2') + '\n' + bubbleText(p) + '\n\n' + ctx;
    }
    return { kind: 'chat', title: '', context: aroundQuote(ctx, quote), label: i18n.t('ui.conversation_c1') };
  }
  if (oid.startsWith('t:') || oid.startsWith('r:')) {
    const report = oid.startsWith('r:');
    return { kind: report ? 'report' : 'task', task: oid.slice(2), title: name, label: report ? i18n.t('ui.rapport_nom_c1', name) : i18n.t('ui.tache_nom_c1', name) };
  }
  if (el.classList.contains('as-body')) return { kind: 'aside', title: '', context: aroundQuote(el.innerText, quote), label: i18n.t('ui.aparte') };
  if (el.classList.contains('mem-body')) {
    const tab = obj?.querySelector('.mem-tab.on,.mem-tab[aria-selected="true"]')?.textContent || '';
    return { kind: 'mem', title: tab, context: aroundQuote(el.innerText, quote), label: i18n.t('ui.memoire') + (tab ? ' · ' + tab : '') };
  }
  if (el.classList.contains('q-text')) {
    const card = el.closest('.qcard,.card,section,article') || el;
    return { kind: 'q', title: '', context: aroundQuote(card.innerText, quote), label: i18n.t('ui.question_c1') };
  }
  return { kind: 'doc', title: name, context: aroundQuote(el.innerText, quote), label: i18n.t('ui.document_nom_c1', name) };
}
function asideCheck() {
  if (!modActive('aside')) { asideBtn.hidden = true; asideSel = null; return; } // aside module off: no « Demander… »
  const s = getSelection();
  const quote = s && !s.isCollapsed && s.rangeCount ? s.toString().trim() : '';
  if (quote.length < 2) { asideBtn.hidden = true; asideSel = null; return; }
  const r = s.getRangeAt(0), start = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
  const end = r.endContainer.nodeType === 1 ? r.endContainer : r.endContainer.parentElement;
  const src = start && asideSource(start, quote);
  if (!src || start.closest(ASIDE_SRC) !== end?.closest(ASIDE_SRC)) { asideBtn.hidden = true; asideSel = null; return; } // straddling two zones
  asideSel = { quote: quote.slice(0, ASIDE_QUOTE), source: src };
  const rects = r.getClientRects(), b = rects.length ? rects[rects.length - 1] : r.getBoundingClientRect();
  asideBtn.hidden = false;
  const k = setUiZoom(asideBtn, anchorK(start)), w = asideBtn.offsetWidth * k, h = asideBtn.offsetHeight * k;
  // Below the end of the selection (with a finger, the phone menu is above); above if there is no room
  let x = clamp(b.right - w / 2, 8, innerWidth - w - 8), y = b.bottom + (touchKb.matches ? 14 : 8);
  if (y + h > innerHeight - 8) y = b.top - h - 8;
  y = clamp(y, 8, innerHeight - h - 8); // end of the selection off-screen: button kept visible
  asideBtn.style.left = x / k + 'px'; asideBtn.style.top = y / k + 'px';
}
let asideTimer = 0;
document.addEventListener('selectionchange', () => { clearTimeout(asideTimer); asideTimer = setTimeout(asideCheck, touchKb.matches ? 350 : 120); });
addEventListener('wheel', () => { asideBtn.hidden = true; }, { passive: true, capture: true });
addEventListener('scroll', () => { if (!asideBtn.hidden) asideCheck(); }, { passive: true, capture: true });
asideBtn.addEventListener('pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); }); // keep the selection
asideBtn.addEventListener('click', () => {
  const sel = asideSel; asideBtn.hidden = true; if (!sel) return;
  getSelection()?.removeAllRanges();
  openAside(sel);
});
function openAside(sel) {
  const id = `a:${Date.now().toString(36)}${++asideSeq}`, w = 560, h = 680;
  wins[id] = { type: 'aside', name: i18n.t('ui.aparte_2'), w, h }; // never reopened on reload: disposable
  const el = document.createElement('section');
  el.className = 'dev obj win aswin'; // sticky note
  el.setAttribute('aria-label', i18n.t('ui.aparte_sur_un_passage'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  const opts = Object.entries(ASIDE_MODES).map(([k, [t, tip]]) => `<option value="${k}" title="${esc(tip)}">${esc(t)}</option>`).join('');
  el.innerHTML = `<span class="as-tape" aria-hidden="true"></span><div class="win-bar">${winTile('note')}
    <div class="win-t"><div class="win-name">${i18n.t('ui.aparte_2')}</div><div class="lbl as-sub">${i18n.t('ui.jetable_rien_nest_envoye_au_producer')}</div></div>
    <select class="as-mode" aria-label="${i18n.t('ui.modele_de_laparte')}" title="${esc(ASIDE_MODES.haiku[1])}">${opts}</select>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_la_discussion_disparait')}">×</button></div>
    <div class="win-body as-body" data-scroll><blockquote class="as-quote">${esc(sel.quote)}</blockquote>
      <div class="lbl as-src">${i18n.t('ui.extrait_nom_c1', esc(sel.source.label))}</div><div class="as-log"></div></div>
    <div class="as-note" hidden>${i18n.t('ui.plus_couteux_relit_tout_le_contexte')}</div>
    <form class="as-form">${dictField('aside', ('<textarea class="as-in" rows="2" maxlength="2000" placeholder="' + i18n.t('ui.ta_question_sur_ce_passage') + '" aria-label="' + i18n.t('ui.question_de_laparte') + '"></textarea>'))}
      <button type="submit" class="key win-btn hot as-ask">${i18n.t('ui.demander_2')}</button></form>
    <div class="as-foot"><span class="as-cost"></span><button type="button" class="key win-btn as-send" title="${i18n.t('ui.envoie_la_citation_et_ta_question')}">${i18n.t('html.envoyer_au_producer')}</button></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(id, el, () => winPlace(w, h));
  winEnter(id, false, false); // opened by the Director ("Ask…")
  asides.set(id, { el, quote: sel.quote, source: sel.source, history: [], mode: 'haiku', busy: false, cost: 0 });
  if (isPhone()) phOpen(id); else wave(id);
  el.querySelector('.as-in').focus({ preventScroll: true });
}
// Estimate of a question with full context: current context × Maestro model's input price ($/M, API)
const DECSEP = (0.5).toLocaleString(i18n.locale).charAt(1); // decimal separator of the locale (toFixed gives '.')
function asideFullCost() {
  const n = D?.session?.context, m = D?.model || '';
  const p = /fable|mythos/.test(m) ? 8 : /sonnet/.test(m) ? 2 : /haiku/.test(m) ? 0.1 : 4;
  return n ? i18n.t('ui.par_question_contexte_equivalent_api_dec', (n * p / 1e6).toFixed(2).replace('.', DECSEP), kTok(n)) : i18n.t('ui.0_40_a_0_70_par');
}
function asideCostTxt(c) { return c == null ? '' : c < 0.01 ? i18n.t('ui.moins_de_cent_c1') : i18n.t('ui.environ_cout_c1', c.toFixed(c < 1 ? 2 : 1).replace('.', DECSEP)); }
world.addEventListener('change', (e) => {
  const s = e.target.closest('.as-mode'); if (!s) return;
  const a = asides.get(s.closest('[data-obj]').dataset.obj); if (!a) return;
  a.mode = s.value; s.title = ASIDE_MODES[a.mode][1];
  a.el.querySelector('.as-note').hidden = a.mode !== 'full';
  if (a.mode === 'full') a.el.querySelector('.as-note').textContent = i18n.t('ui.plus_couteux_relit_tout_le_contexte_2', asideFullCost());
});
world.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing || touchKb.matches || !e.target.closest('.as-in')) return;
  e.preventDefault(); e.target.closest('form').requestSubmit();
});
world.addEventListener('submit', async (e) => {
  const form = e.target.closest('.as-form'); if (!form) return;
  e.preventDefault();
  const id = form.closest('[data-obj]').dataset.obj, a = asides.get(id); if (!a || a.busy) return;
  const input = form.querySelector('.as-in'), btn = form.querySelector('.as-ask');
  const question = input.value.trim() || i18n.t('ui.explique_moi_ce_passage');
  const log = a.el.querySelector('.as-log'), body = a.el.querySelector('.as-body');
  a.busy = true; btn.disabled = true; btn.textContent = '…';
  const qEl = Object.assign(document.createElement('div'), { className: 'as-q', textContent: question });
  const ans = Object.assign(document.createElement('div'), { className: 'as-a wait', innerHTML: ('<div class="typing" aria-label="' + i18n.t('ui.reponse_en_cours_2') + '"><i></i><i></i><i></i></div>') });
  log.append(qEl, ans); input.value = ''; dictClear(input); body.scrollTop = body.scrollHeight;
  const mode = a.mode;
  try {
    const r = await post('/api/m/aside/ask', { aside: id.replace(/[^\w-]/g, '-'), mode, quote: a.quote, question, history: a.history,
      source: { kind: a.source.kind, title: a.source.title, task: a.source.task }, context: a.source.context || '' });
    if (!asides.has(id)) return; // closed in the meantime
    a.history.push({ q: question, a: r.answer });
    a.cost += r.cost || 0;
    ans.className = 'as-a b-mae'; ans.innerHTML = md(r.answer) + `<div class="ts">${esc(ASIDE_MODES[mode][0])} · ${hhmm(new Date(r.at * 1000).toISOString())}${r.cost != null ? ' · ' + asideCostTxt(r.cost) : ''}</div>`;
    a.el.querySelector('.as-cost').textContent = a.history.length > 1 ? i18n.t('ui.aparte_cout_c1', asideCostTxt(a.cost)) : '';
  } catch (err) {
    ans.className = 'as-a err'; ans.textContent = i18n.t('ui.pas_de_reponse_c1', err.message);
    if (!input.value) input.value = question === i18n.t('ui.explique_moi_ce_passage') ? '' : question;
  } finally {
    a.busy = false; btn.textContent = i18n.t('ui.demander_2');
    setTimeout(() => { btn.disabled = false; }, 3000); // guard against repeated clicks (3 s, like the server)
    body.scrollTop = body.scrollHeight;
  }
});
world.addEventListener('click', async (e) => {
  const b = e.target.closest('.as-send'); if (!b || b.disabled) return;
  const a = asides.get(b.closest('[data-obj]').dataset.obj); if (!a) return;
  const inp = a.el.querySelector('.as-in'), typed = inp.value.trim(), dt = typed ? dictPrefixOf(inp) : { prefix: '', fixes: [] };
  const question = typed || a.history.at(-1)?.q || '';
  const where = a.source.kind === 'chat' ? '' : ` (${a.source.label})`;
  const quote = a.quote.split('\n').map((l) => '> ' + l).join('\n');
  const text = i18n.t('ui.a_propos_de_ce_passage', where) + '\n' + quote + (question ? '\n\n' + question : '');
  b.disabled = true;
  // Dictated question: the message to the Producer starts with "[voice]" (corrections passed along, like the console)
  if (await send(dt.prefix + text, false, dt.prefix ? dt.fixes : [], [quote])) { toast(i18n.t('ui.envoye_au_producer')); if (typed) { inp.value = ''; dictClear(inp); } }
  else giveBack(text, [quote]);
  setTimeout(() => { b.disabled = false; }, 3000);
});

// "Maestro Memory" window (read-only): its registry, its memory notes, its instructions,
// its list of dictation corrections (only possible change: deleting a correction)
const MEM_ID = 'mem', MEM_REFRESH = 30000;
const MEM_TABS = [['instructions', i18n.t('ui.instructions')], ['memory', i18n.t('ui.memoire_2')], ['loops', i18n.t('ui.registre')], ['courbe', i18n.t('ui.courbe')], ['dictee', i18n.t('html.dictee')]];
const memTabs = () => MEM_TABS.filter(([k]) => k !== 'dictee' || modActive('voice')); // Dictation tab: voice module only
const LOOP_GROUPS = [ // [status, title, led, collapsed]
  ['open', i18n.t('ui.decisions_du_director'), 'led-o', false], ['todo', i18n.t('ui.actions_promises_par_le_producer'), 'led-t', false],
  ['dormant', i18n.t('ui.en_sommeil'), '', true], ['done', i18n.t('ui.faites'), '', true], ['dropped', i18n.t('ui.abandonnees'), '', true],
];
const mem = { el: null, data: null, sig: '', timer: 0, at: 0, err: '', confirm: null, busy: false };
const dayFr = (s) => { const d = new Date(String(s).length <= 10 ? s + 'T12:00' : s); return isNaN(d) ? String(s) : d.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short', year: 'numeric' }); };
const whenFr = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : dayFr(iso) + ' ' + hhmm(iso); };
function openMemWin(restore) {
  if (objs.has(MEM_ID)) { if (isPhone()) return phOpen(MEM_ID); winMin(MEM_ID, false); toFront(MEM_ID); if (!isVisible(MEM_ID)) centerOn(MEM_ID); return; }
  const old = wins[MEM_ID], w = memoSize(MEM_ID, 'w', 760), h = memoSize(MEM_ID, 'h', 820);
  wins[MEM_ID] = { type: 'mem', tab: memTabs().some(([k]) => k === old?.tab) ? old.tab : 'instructions', w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win mwin wtool';
  el.setAttribute('aria-label', i18n.t('html.memoire_du_producer'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('mem')}
    <div class="win-t"><div class="win-name">${i18n.t('html.memoire_du_producer')}</div><div class="lbl mem-sub">${i18n.t('ui.lecture_seule')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="mem-tabs" role="tablist">${memTabs().map(([k, t]) => `<button type="button" class="mem-tab" role="tab" data-mem-tab="${k}">${t}</button>`).join('')}</div>
    <div class="win-body mem-body" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(MEM_ID, el, () => (restore ? null : memoPlace(MEM_ID, w, h)) || winPlace(w, h));
  winEnter(MEM_ID, restore, false); // opened by the Director
  mem.el = el; mem.sig = '';
  if (!restore) phOpen(MEM_ID);
  clearInterval(mem.timer);
  mem.timer = setInterval(() => refreshMem(true), MEM_REFRESH);
  queueMicrotask(refreshMem);
}
async function refreshMem(tick) {
  if (!mem.el || (tick === true && !mayRead(MEM_ID))) return; // timer: only in sight
  try {
    const r = await fetch('/api/memory', { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_n_c1', r.status));
    mem.data = d; mem.err = '';
  } catch (e) { mem.err = e.message; }
  mem.at = Date.now();
  renderMem();
}
function frontMatter(text) {
  const m = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*\r?\n?/.exec(text);
  if (!m) return [{}, text];
  const meta = {};
  for (const l of m[1].split('\n')) { const r = /^\s*([\w-]+):\s*(.+?)\s*$/.exec(l); if (r) meta[r[1]] = r[2]; }
  return [meta, text.slice(m[0].length).trimStart()];
}
// "Curve" tab: memory read at every start-up (docs/registry.md). The server renders the SVG (memory_watch.chart_body,
// classes mc-*, numbers and labels escaped on the server); colours from app.css.
function memCurveHtml(c) {
  if (!c) return `<div class="win-msg">${i18n.t('ui.pas_encore_de_releve')}<br>${i18n.t('ui.releve_quotidien_memory_watch')}</div>`;
  return `<div class="mem-curve"><p class="mem-desc">${i18n.t('ui.courbe_b_definition')}${c.summary ? ' ' + esc(c.summary) : ''}</p>${c.html}` +
    `<div class="mem-foot">${i18n.t('ui.courbe_pied_c3', c.points, c.snapshots, c.last ? i18n.t('ui.dernier_releve_le_c1', whenFr(c.last)) : '')}</div></div>`;
}
// md() escapes everything; relative links to another note become jumps within the window
const memMd = (text) => md(text).replace(/\[([^\]]+)\]\(([\w.-]+\.md)\)/g, '<button type="button" class="mem-link" data-mem-jump="$2">$1</button>');
function loopHtml(it) {
  const head = [it.project, it.machine].filter(Boolean).map(esc).join(' · ');
  const dates = [it.asked_at && i18n.t('ui.demande_le_c1', dayFr(it.asked_at)), it.last_reminded && i18n.t('ui.relance_le_c1', dayFr(it.last_reminded)),
    it.dormant_at && i18n.t('ui.en_sommeil_depuis_le_c1', dayFr(it.dormant_at))].filter(Boolean).join(' · ');
  return `<div class="mem-item"><div class="mem-meta"><b>${esc(it.id || '?')}</b>${head ? ' · ' + head : ''}` +
    (it.task_id ? ` · <button type="button" class="mem-link" data-open-task="${esc(it.task_id)}">${esc(it.task_id)}</button>` : '') + '</div>' +
    (it.question ? `<div class="mem-q">${esc(it.question)}</div>` : '') +
    (it.recommendation ? `<div class="mem-reco"><span class="lbl">${i18n.t('ui.recommandation')}</span> ${esc(it.recommendation)}</div>` : '') +
    (it.note ? `<div class="mem-note"><span class="lbl">${i18n.t('ui.note')}</span> ${esc(it.note)}</div>` : '') +
    (dates ? `<div class="mem-dates">${dates}</div>` : '') + '</div>';
}
const epochFr = (n) => whenFr(new Date(n * 1000).toISOString());
function armedHtml(a) {
  const last = a.last ? (a.last.kind === 'fired' ? i18n.t('ui.declenchee_le_c1', whenFr(a.last.at)) : a.last.kind === 'expired' ? i18n.t('ui.echue_le_c1', whenFr(a.last.at)) : i18n.t('ui.en_erreur_le_c1', whenFr(a.last.at))) + (a.last.why ? ' — ' + a.last.why : '') : '';
  const state = a.error ? i18n.t('ui.condition_illisible', a.error) : a.next ? i18n.t('ui.echeance_c1', epochFr(a.next)) : i18n.t('ui.sur_evenement') + (a.why ? ' — ' + a.why : '');
  return `<div class="mem-item" data-armed="${esc(a.id)}"><div class="mem-meta"><b>${esc(a.label)}</b> · ${esc(a.id)}${a.project ? ' · ' + esc(a.project) : ''}</div>` +
    `<div class="mem-q">${esc(a.when)}</div>` +
    `<div class="mem-reco"><span class="lbl">${a.error ? i18n.t('ui.erreur_c1') : i18n.t('ui.prochaine')}</span> ${esc(state)}</div>` +
    (last ? `<div class="mem-note"><span class="lbl">${i18n.t('ui.dernier')}</span> ${esc(last)}</div>` : '') +
    (a.checked ? `<div class="mem-dates">${i18n.t('ui.evaluee_a', hhmm(new Date(a.checked * 1000).toISOString()), a.count ? ' · ' + (i18n.many(a.count) ? i18n.t('ui.n_declenchements_c1', a.count) : i18n.t('ui.n_declenchement_c1', a.count)) : '')}</div>` : '') + '</div>';
}
function memArmedHtml(loops) {
  const list = loops?.armed || [];
  if (!list.length) return ('<div class="win-msg">' + i18n.t('ui.aucune_promesse_armee_element_todo_open') + '</div>');
  const bad = list.filter((a) => a.error), ok = list.filter((a) => !a.error);
  const grp = (key, title, led, rows) => rows.length ? `<details class="mem-grp" data-key="${key}" open><summary><span class="led ${led}"></span>${esc(title)} <span class="mem-n">${rows.length}</span></summary>${rows.map(armedHtml).join('')}</details>` : '';
  return grp('armed:err', i18n.t('ui.conditions_en_erreur'), 'led-o', bad) + grp('armed:ok', i18n.t('ui.armees'), 'led-t', ok) +
    '<div class="mem-foot">' + i18n.t('ui.etat_maestro_events_c1') + '</div>';
}
function memLoopsHtml(loops, sub) {
  const nArmed = (loops?.armed || []).length;
  const bar = `<div class="mem-tabs">${[['all', i18n.t('ui.tous_c1')], ['armed', i18n.t('ui.armees_n_c1', nArmed)]].map(([k, t]) => `<button type="button" class="mem-tab" data-mem-sub="${k}" aria-selected="${sub === k}">${t}</button>`).join('')}</div>`;
  return bar + (sub === 'armed' ? memArmedHtml(loops) : memLoopsAllHtml(loops));
}
function memLoopsAllHtml(loops) {
  const items = loops?.items || [];
  if (!items.length) return ('<div class="win-msg">' + i18n.t('ui.registre_vide_ou_absent') + '</div>');
  const known = new Set(LOOP_GROUPS.map((g) => g[0]));
  const groups = [...LOOP_GROUPS, ['*', i18n.t('ui.autres_statuts'), '', true]];
  return groups.map(([st, title, led, folded]) => {
    const list = items.filter((it) => (st === '*' ? !known.has(it.status) : it.status === st))
      .sort((a, b) => String(a.asked_at || '').localeCompare(String(b.asked_at || '')) * (folded ? -1 : 1));
    if (!list.length && (folded || st === '*')) return '';
    const sum = `<span class="led ${led}"></span>${esc(title)} <span class="mem-n">${list.length}</span>`;
    const body = list.length ? list.map(loopHtml).join('') : ('<div class="mem-empty">' + i18n.t('ui.rien_c1') + '</div>');
    return `<details class="mem-grp" data-key="loops:${st}"${folded ? '' : ' open'}><summary>${sum}</summary>${body}</details>`;
  }).join('') + (loops.mtime ? `<div class="mem-foot">open-loops.json · ${i18n.t('ui.modifie_le', whenFr(loops.mtime))}</div>` : '');
}
function memDocHtml(doc, key) {
  const [meta, body] = frontMatter(doc.text);
  const info = [meta.type, meta.description].filter(Boolean).map(esc).join(' · ');
  return `<details class="mem-doc" data-key="${key}" data-file="${esc(doc.name)}" open><summary><span class="mem-file">${esc(doc.name)}</span>` +
    `<span class="mem-date">${i18n.t('ui.modifie_le', whenFr(doc.mtime))}</span></summary>` +
    (info ? `<div class="mem-desc">${info}</div>` : '') +
    `<div class="b-mae win-md mem-md">${memMd(body)}</div>` +
    (doc.cut ? ('<div class="mem-empty">' + i18n.t('ui.fichier_tronque_trop_long') + '</div>') : '') + '</details>';
}
// "Dictation" tab: heard variants → correction ("auto" badge: learnt by corrections.py --propose), date added, uses (vu, counted by the
// desk at each dictation), wrong corrections ("faux", counted by Maestro), total (no cap); × → confirmation in the row → /api/dictee/delete
function dicteeHtml(dc) {
  if (!dc) return ('<div class="win-msg">' + i18n.t('ui.liste_de_corrections_indisponible') + '</div>');
  if (dc.error === 'absent') return `<div class="win-msg">${i18n.t('ui.aucune_liste_de_corrections', esc(dc.path))}</div>`;
  if (dc.error) return `<div class="win-msg">${esc(i18n.t('ui.liste_corrections_err_c1', dc.error))}</div>`;
  const list = dc.entries || [], n = list.length;
  const head = `<div class="dic-head"><span class="dic-n"><b>${n}</b></span><span class="mem-dates">${i18n.t('ui.corrections_c1')}</span></div>`;
  const cols = ('<div class="dic-row dic-th"><span>' + i18n.t('ui.entendu') + '</span><span>' + i18n.t('ui.correction') + '</span><span>' + i18n.t('ui.ajoutee') + '</span><span title="' + i18n.t('ui.remplacements_faits_par_la_dictee') + '">' + i18n.t('ui.utilisee') + '</span><span></span></div>');
  const rows = list.map((e) => {
    const conf = mem.confirm === e.i;
    const used = e.vu ? `<b>${e.vu}</b>×` : '—'; // vu = real uses (dictee-stats.json), not the old count written in the list
    const usedT = e.last_used ? i18n.t('ui.derniere_fois_le', whenFr(e.last_used)) : i18n.t('ui.jamais_depuis_le_debut_du_compte');
    return `<div class="dic-row${conf ? ' dic-conf' : ''}" data-dic="${e.i}">` +
      `<span class="dic-de">${e.de.length ? e.de.map((v) => `<span class="dic-v">${esc(v)}</span>`).join('') : '<i>?</i>'}</span>` +
      `<span class="dic-vers"><span class="dic-arrow" aria-hidden="true">→</span>${e.vers ? esc(e.vers) : '<i>?</i>'}${e.auto ? ` <span class="dic-auto" title="${i18n.t('ui.dictee_auto_titre')}">${i18n.t('ui.dictee_auto')}</span>` : ''}</span>` +
      `<span class="dic-date"><span class="dic-k">${i18n.t('ui.ajoutee_2')} </span>${e.ajoute ? esc(dayFr(e.ajoute)) : '—'}</span>` +
      `<span class="dic-used" title="${esc(usedT)}"><span class="dic-k">${i18n.t('ui.utilisee_2')} </span>${used}${e.faux ? ` <span class="dic-faux" title="${i18n.t('ui.corrections_a_tort_constatees_par_le')}">${i18n.t('ui.dont_a_tort', e.faux)}</span>` : ''}</span>` +
      `<span class="dic-act">${conf
        ? `<span class="dic-ask">${i18n.t('ui.supprimer_2')}</span><button type="button" class="key dic-btn" data-dic-cancel>${i18n.t('ui.non')}</button><button type="button" class="key dic-btn dic-yes" data-dic-yes${mem.busy ? ' disabled' : ''}>${i18n.t('ui.supprimer_3')}</button>`
        : `<button type="button" class="dic-x" data-dic-del title="${i18n.t('ui.supprimer_cette_correction')}" aria-label="${i18n.t('ui.supprimer_la_correction_vers', esc(e.vers))}">×</button>`}</span></div>`;
  }).join('');
  const foot = `<div class="mem-foot">${esc(dc.path)}${dc.mtime ? ' ' + i18n.t('ui.modifie_le_c1', whenFr(dc.mtime)) : ''}` +
    (` ` + i18n.t('ui.utilisations_comptees', dc.since ? i18n.t('ui.depuis_le_c1', whenFr(dc.since)) : i18n.t('ui.a_partir_de_la_prochaine_dictee'))) +
    ' ' + i18n.t('ui.ecrite_par_producer_c1') + '</div>';
  return dicSusHtml(dc) + head + (n ? `<div class="dic-tab">${cols}${rows}</div>` : ('<div class="win-msg">' + i18n.t('ui.liste_vide') + '</div>')) + foot;
}
// "To check" (voice/backfill.py --suspects, each night): heard text, correction prefilled with the suggestion (typed
// values kept in mem.sus across re-renders), Correct → /api/m/voice/dictee/add, Ignore → /api/m/voice/dictee/ignore (refusals)
function dicSusHtml(dc) {
  const s = dc.suspects || [];
  if (!s.length) return '';
  const src = { candidat: i18n.t('ui.dic_src_candidat'), retouche: i18n.t('ui.dic_src_retouche'), inconnu: i18n.t('ui.dic_src_inconnu') };
  const dis = mem.busy ? ' disabled' : '';
  const rows = s.map((x, k) => `<div class="dic-row dic-sus" data-sus="${k}">` +
    `<span class="dic-de"><span class="dic-v" title="${esc((x.exemples || []).join('\n'))}">${esc(x.de)}</span></span>` +
    `<span class="dic-vers"><span class="dic-arrow" aria-hidden="true">→</span><input class="dic-in" maxlength="80" value="${esc(mem.sus?.[x.de] ?? x.vers ?? '')}" placeholder="${i18n.t('ui.dic_correction_ph')}" aria-label="${i18n.t('ui.dic_correction_ph')}"></span>` +
    `<span class="dic-used">${i18n.t('ui.dic_vu_n', x.n)}${src[x.source] ? ` <span class="dic-auto">${src[x.source]}</span>` : ''}</span>` +
    `<span class="dic-act"><button type="button" class="key dic-btn" data-sus-add${dis}>${i18n.t('ui.dic_corriger')}</button><button type="button" class="key dic-btn" data-sus-ign${dis}>${i18n.t('ui.dic_ignorer')}</button></span></div>`).join('');
  return `<details class="dic-check" data-key="dic-sus" open><summary class="dic-head"><span class="dic-n"><b>${s.length}</b></span><span class="mem-dates">${i18n.t('ui.dic_a_verifier')}</span></summary>` +
    `<div class="mem-foot">${i18n.t('ui.dic_a_verifier_aide')}</div><div class="dic-tab">${rows}</div></details>`;
}
async function dicSusAct(k, add, vers) {
  const x = mem.data?.dictee?.suspects?.[k];
  if (!x || mem.busy) return;
  vers = (vers || '').trim();
  if (add && !vers) return toast(i18n.t('ui.dic_echec', i18n.t('ui.dic_correction_ph')));
  mem.busy = true; renderMem();
  try {
    const d = await post(add ? '/api/m/voice/dictee/add' : '/api/m/voice/dictee/ignore', add ? { de: x.de, vers } : { de: x.de });
    mem.data = { ...mem.data, dictee: d.dictee };
    if (mem.sus) delete mem.sus[x.de];
    toast(add ? i18n.t('ui.dic_ajoutee', x.de, vers) : i18n.t('ui.dic_ignoree', x.de));
  } catch (err) { toast(i18n.t('ui.dic_echec', err.message)); refreshMem(); }
  mem.busy = false; renderMem();
}
async function dicteeDelete(i) {
  const e = mem.data?.dictee?.entries?.find((x) => x.i === i);
  if (!e || mem.busy) return;
  mem.busy = true; renderMem();
  try {
    const d = await post('/api/m/voice/dictee/delete', { i: e.i, vers: e.vers, de: e.de });
    mem.data = { ...mem.data, dictee: d.dictee };
    toast(i18n.t('ui.correction_supprimee', e.vers));
  } catch (err) { toast(i18n.t('ui.suppression_impossible_c1', err.message)); refreshMem(); }
  mem.busy = false; mem.confirm = null; renderMem();
}
function renderMem() {
  if (!mem.el) return;
  const d = mem.data, tab = wins[MEM_ID]?.tab || 'instructions';
  for (const b of mem.el.querySelectorAll('[data-mem-tab]')) b.setAttribute('aria-selected', b.dataset.memTab === tab);
  mem.el.querySelector('.mem-sub').textContent = (tab === 'dictee' ? i18n.t('ui.suppression_seule') : i18n.t('ui.lecture_seule_2')) + ' ' + (mem.err ? i18n.t('ui.relecture_impossible_c1', mem.err) : i18n.t('ui.relue_a_c1', hhmm(new Date(mem.at).toISOString())));
  const sub = wins[MEM_ID]?.sub === 'armed' ? 'armed' : 'all';
  const sig = JSON.stringify([tab, d, mem.confirm, mem.busy, sub]);
  if (!d || sig === mem.sig) { if (!d && mem.err) mem.el.querySelector('.mem-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.memoire_illisible_c1', mem.err))}</div>`; return; }
  const body = mem.el.querySelector('.mem-body');
  const sameTab = mem.sig && JSON.parse(mem.sig)[0] === tab, top = body.scrollTop;
  const opened = new Map([...body.querySelectorAll('details[data-key]')].map((x) => [x.dataset.key, x.open]));
  mem.sig = sig;
  if (tab === 'loops') domPatch(body, memLoopsHtml(d.loops, sub));
  else if (tab === 'memory') domPatch(body, d.memory?.length ? d.memory.map((doc) => memDocHtml(doc, 'mem:' + doc.name)).join('') : ('<div class="win-msg">' + i18n.t('ui.aucune_note_de_memoire') + '</div>'));
  else if (tab === 'dictee') domPatch(body, dicteeHtml(d.dictee));
  else if (tab === 'courbe') domPatch(body, memCurveHtml(d.courbe));
  else body.innerHTML = d.instructions ? `<div class="mem-foot">${i18n.t('ui.maestro_claude_md_modifie_le', whenFr(d.instructions.mtime))}</div><div class="b-mae win-md mem-md">${md(d.instructions.text)}</div>` : ('<div class="win-msg">' + i18n.t('ui.claude_md_introuvable_c1') + '</div>');
  for (const x of body.querySelectorAll('details[data-key]')) if (opened.has(x.dataset.key)) x.open = opened.get(x.dataset.key);
  body.scrollTop = sameTab ? top : 0;
}
$('#mem-btn').addEventListener('click', () => openMemWin());
// "To check": the correction typed survives a re-render (mem.sus); Enter = Correct
world.addEventListener('input', (e) => {
  const r = e.target.classList?.contains('dic-in') && e.target.closest('[data-sus]'), x = r && mem.data?.dictee?.suspects?.[+r.dataset.sus];
  if (x) (mem.sus ||= {})[x.de] = e.target.value;
});
world.addEventListener('keydown', (e) => {
  if (e.key !== 'Enter' || e.isComposing || !e.target.classList?.contains('dic-in')) return;
  const r = e.target.closest('[data-sus]');
  if (r) { e.preventDefault(); dicSusAct(+r.dataset.sus, true, e.target.value); }
});
world.addEventListener('click', (e) => {
  const t = e.target.closest('[data-mem-tab]');
  if (t && wins[MEM_ID]) { wins[MEM_ID].tab = t.dataset.memTab; mem.confirm = null; save(); renderMem(); return; }
  const sb = e.target.closest('[data-mem-sub]');
  if (sb && wins[MEM_ID]) { wins[MEM_ID].sub = sb.dataset.memSub; save(); renderMem(); return; }
  const sus = e.target.closest('[data-sus]');
  if (sus && e.target.closest('[data-sus-add], [data-sus-ign]')) { dicSusAct(+sus.dataset.sus, !!e.target.closest('[data-sus-add]'), sus.querySelector('.dic-in')?.value); return; }
  const row = e.target.closest('[data-dic]');
  if (row && e.target.closest('[data-dic-del]')) { mem.confirm = +row.dataset.dic; renderMem(); return; }
  if (row && e.target.closest('[data-dic-cancel]')) { mem.confirm = null; renderMem(); return; }
  if (row && e.target.closest('[data-dic-yes]')) { dicteeDelete(+row.dataset.dic); return; }
  const j = e.target.closest('[data-mem-jump]');
  if (j) {
    const body = j.closest('.mem-body'), doc = [...body.querySelectorAll('[data-file]')].find((x) => x.dataset.file === j.dataset.memJump);
    if (doc) { doc.open = true; body.scrollTop = doc.offsetTop - 8; }
  }
});

// "History" window: recent tasks (last 40 of /api/state), finished ones included;
// each row opens the task window. Archives: cancelled, answered questions, finished ones read
// on this device (task window or report open) or older than READ_AFTER.
const HIST_ID = 'hist', READ_AFTER = 12 * 3600;
const hist = { el: null, sig: '' };
const archived = (t) => t.state === 'cancelled' || (t.state === 'needs_input' ? t.answered
  : t.state !== 'running' && (tasksRead.has(t.id) || (t.ended_ago || 0) > READ_AFTER));
function openHistWin(restore) {
  if (objs.has(HIST_ID)) { if (isPhone()) return phOpen(HIST_ID); winMin(HIST_ID, false); toFront(HIST_ID); if (!isVisible(HIST_ID)) centerOn(HIST_ID); return; }
  const old = wins[HIST_ID], w = memoSize(HIST_ID, 'w', 640), h = memoSize(HIST_ID, 'h', 760);
  wins[HIST_ID] = { type: 'hist', w, h, arch: old?.arch ?? true, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win hwin wtool';
  el.setAttribute('aria-label', i18n.t('html.historique_des_taches'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('hist')}
    <div class="win-t"><div class="win-name">${i18n.t('ui.historique')}</div><div class="lbl hist-sub">${i18n.t('ui.taches_recentes')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="win-body hist-body" data-scroll></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(HIST_ID, el, () => (restore ? null : memoPlace(HIST_ID, w, h)) || winPlace(w, h));
  winEnter(HIST_ID, restore, false); // opened by the Director
  hist.el = el; hist.sig = '';
  if (!restore) phOpen(HIST_ID);
  queueMicrotask(renderHist); // on reload, after the whole script has been read (D)
}
function histStart(t) {
  const d = new Date(((typeof D?.now === 'number' ? D.now : Date.now() / 1000) - (t.age || 0)) * 1000);
  if (isNaN(d)) return '';
  const today = new Date().toDateString(), y = new Date(Date.now() - 864e5).toDateString();
  const day = d.toDateString() === today ? '' : d.toDateString() === y ? i18n.t('ui.hier_c1') + ' ' : d.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short' }) + ' ';
  return day + d.toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' });
}
// History row, shared by the History window and the PC cards' history (onPc: PC omitted)
function histRow(t, onPc) {
  const [label, color, led] = STATES[stateKey(t)] || STATES.running;
  const when = t.state === 'running' ? i18n.t('ui.depuis_duree_c1', dur(t.duration)) : t.ended_ago != null ? i18n.t('ui.finie_il_y_a_c1', dur(t.ended_ago)) : '';
  const sub = [(t.direct ? i18n.t('ui.direct_c1') + ' · ' : '') + (onPc ? i18n.t('ui.lead_projet_c1', t.project) : leadOf(t.project, t.machine)), histStart(t), when, quotaNote(t, '')].filter(Boolean).join(' · ');
  return `<button type="button" class="rpile-it hist-it" data-open-task="${esc(t.id)}" title="${esc(t.id)}"><span class="led ${led}"></span>` +
    `<span class="rpile-t"><b>${esc(taskTitle(t))}</b>${whyHtml(t.cause || waitNote(t))}<small>${tm(esc(sub))}</small></span><span class="twin-st" style="color:${color}">${esc(label)}</span></button>`;
}
function renderHist() {
  if (!hist.el || !D) return;
  const all = D.tasks, arch = all.filter(archived), live = all.filter((t) => !archived(t)), open = wins[HIST_ID]?.arch !== false;
  const run = all.filter((t) => t.state === 'running').length;
  const sub = all.length ? (i18n.many(all.length) ? i18n.t('ui.n_taches_recentes_c1', all.length) : i18n.t('ui.n_tache_recente_c1', all.length)) + (run ? (` ` + i18n.t('ui.en_cours_2', run)) : '') : i18n.t('ui.aucune_tache');
  const html = !all.length ? ('<div class="win-msg">' + i18n.t('ui.aucune_tache_pour_linstant') + '</div>') :
    `<div class="lbl hist-h">${i18n.t('ui.en_cours_et_a_lire')}</div>` + (live.map(histRow).join('') || ('<div class="act-none">' + i18n.t('ui.rien_en_cours_tout_est_dans') + '</div>')) +
    (arch.length ? `<details class="mem-grp hist-arch"${open ? ' open' : ''}><summary>${i18n.t('ui.archives')} <span class="mem-n">${arch.length}</span></summary><div class="hist-list">${arch.map(histRow).join('')}</div></details>` : '');
  const hs = hist.el.querySelector('.hist-sub'); if (hs.textContent !== sub) hs.textContent = sub;
  const sig = tmKey(html); // row times (tm) patched in place: rewritten only when a row changes
  const body = hist.el.querySelector('.hist-body');
  if (sig === hist.sig && tmPatch(body, html)) return;
  hist.sig = sig;
  const top = body.scrollTop;
  domPatch(body, html);
  body.scrollTop = top;
}
$('#hist-btn').addEventListener('click', () => openHistWin());

// ---------- Consolidated journal: "Day summary" ----------
// Tool window (button under "homelab", visible if D.journal): days on the left (mini-activity per 2 h slot),
// figures of the day, events grouped by project (or machine, or hour). Data: GET /api/journal?day=&q=
// (web/journal.py, computed on read from the traces, zero tokens). Filters kept in the layout (wins.jr).
const JR_ID = 'jr', JR_POLL = 60000, JR_SYS = new Set(['deploy', 'svc', 'health', 'hyg', 'quota', 'evt', 'desk']);
WIN_ICO.jr = '<rect x="5" y="3" width="15" height="18" rx="2"/><path d="M9 3v18M12.5 8H17M12.5 12H17M12.5 16h3"/>';
const JR_TYPES = [['all', i18n.t('ui.tout_c1')], ['task', i18n.t('ui.taches')], ['ask', i18n.t('ui.questions')], ['sys', i18n.t('ui.systeme')], ['talk', i18n.t('ui.messages')]];
const JR_GROUPS = [['p', i18n.t('ui.par_projet')], ['m', i18n.t('ui.par_machine')], ['h', i18n.t('ui.par_heure')]];
const JR_ICO = {
  task: WIN_ICO.task, dec: WIN_ICO.dec, meet: WIN_ICO.meet,
  deploy: '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/>',
  svc: '<path d="M12 3v8"/><path d="M6.4 6.6a8 8 0 1 0 11.2 0"/>',
  quota: '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-5"/>',
  hyg: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  health: '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
  evt: '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  msg: '<path d="M21 12a8.5 8.5 0 0 1-12.4 7.6L3.5 21l1.4-4.6A8.5 8.5 0 1 1 21 12z"/>',
};
const JR_ST = { ok: i18n.t('ui.finie_c1'), err: i18n.t('ui.echec_2'), ask: i18n.t('ui.question_c1'), run: i18n.t('ui.en_cours_3'), cx: i18n.t('ui.annulee_2'), int: i18n.t('ui.interrompue_c1'), queued: i18n.t('ui.en_file'), warn: i18n.t('ui.attention_c1'), todo: i18n.t('ui.promis_c1') };
const jr = { el: null, data: null, err: '', sig: '', timer: 0, at: 0, q: '', qTimer: 0, fold: {}, seq: 0 };
const jrW = () => wins[JR_ID] || {};
const jrMoney = (c) => i18n.t('ui.environ_cout_c1', c >= 100 ? Math.round(c) : c.toFixed(2).replace('.', DECSEP));
const jrTime = (e) => (e.nt ? '—' : new Date(e.at * 1000).toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' }));
const jrIco = (k, s = 15) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${JR_ICO[k] || JR_ICO.evt}</svg>`;
function jrMatch(e, ft) {
  if (ft === 'task') return e.k === 'task';
  if (ft === 'ask') return (e.k === 'task' && e.st === 'ask') || e.k === 'dec';
  if (ft === 'sys') return JR_SYS.has(e.k);
  if (ft === 'talk') return e.k === 'msg' || e.k === 'meet';
  return true;
}
function jrDayLabel(day, today) {
  const d = new Date(day + 'T12:00'), t = new Date((today || day) + 'T12:00');
  if (isNaN(d)) return day;
  const diff = Math.round((t - d) / 864e5);
  const o = { weekday: 'short', day: 'numeric' };
  if (d.getMonth() !== t.getMonth() || diff > 25) o.month = 'short';
  const s = d.toLocaleDateString(i18n.locale, o);
  return diff === 0 ? i18n.t('ui.aujourdhui') : diff === 1 ? i18n.t('ui.hier_jour_c1', s) : s.charAt(0).toUpperCase() + s.slice(1);
}
function openJrWin(restore) {
  if (objs.has(JR_ID)) { if (isPhone()) return phOpen(JR_ID); winMin(JR_ID, false); toFront(JR_ID); if (!isVisible(JR_ID)) centerOn(JR_ID); return; }
  const old = wins[JR_ID], w = memoSize(JR_ID, 'w', 1000), h = memoSize(JR_ID, 'h', 860);
  wins[JR_ID] = { type: 'jr', w, h, day: old?.day || '', ft: old?.ft || 'all', mach: old?.mach || '', grp: old?.grp || 'p', min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win jwin wtool';
  el.setAttribute('aria-label', i18n.t('html.journal'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('jr')}
    <div class="win-t"><div class="win-name">${i18n.t('html.journal')}</div><div class="lbl jr-sub">${i18n.t('ui.par_journee_machines_et_projets')}</div></div>
    <button type="button" class="key win-btn jr-copy" title="${i18n.t('ui.copier_la_vue_affichee_texte_brut')}">${i18n.t('ui.copier_c1')}</button>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="jr-tb"><label class="jr-srch"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>` +
    `<input type="search" class="jr-q" placeholder="${i18n.t('ui.chercher')}" title="${i18n.t('ui.chercher_dans_tous_les_jours_gardes')}" aria-label="${i18n.t('ui.chercher_dans_le_journal_tous_les')}" autocomplete="off"></label>
    <div class="jr-types" role="group" aria-label="${i18n.t('ui.type_devenement')}"></div>
    <label class="jr-sel"><span class="lbl">${i18n.t('ui.machine')}</span><select class="jr-mach" aria-label="${i18n.t('ui.machine')}"></select></label>
    <label class="jr-sel"><span class="lbl">${i18n.t('ui.grouper')}</span><select class="jr-grp" aria-label="${i18n.t('ui.grouper')}">${JR_GROUPS.map(([k, t]) => `<option value="${k}">${t}</option>`).join('')}</select></label></div>
    <div class="win-body jr-body"><nav class="jr-days" data-scroll aria-label="${i18n.t('ui.jours')}"></nav><div class="jr-main" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div></div>
    <div class="jr-foot"></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(JR_ID, el, () => (restore ? null : memoPlace(JR_ID, w, h)) || winPlace(w, h));
  winEnter(JR_ID, restore, false); // opened by the Director
  jr.el = el; jr.sig = ''; jr.q = '';
  if (!restore) phOpen(JR_ID);
  clearInterval(jr.timer);
  jr.timer = setInterval(() => refreshJr(true), JR_POLL);
  queueMicrotask(refreshJr);
}
async function refreshJr(tick) {
  if (!jr.el || (tick === true && !mayRead(JR_ID))) return; // timer: only in sight
  const w = jrW(), seq = ++jr.seq;
  const qs = new URLSearchParams({ day: w.day || '' });
  if (jr.q) qs.set('q', jr.q);
  try {
    const r = await fetch('/api/journal?' + qs, { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(r.status === 404 ? i18n.t('ui.journal_pas_encore_servi_bureau_a') : d.error || i18n.t('ui.erreur_n_c1', r.status));
    if (seq !== jr.seq) return; // a more recent request (other day, search) has gone out
    jr.data = d; jr.err = '';
  } catch (e) { if (seq === jr.seq) jr.err = e.message; }
  jr.at = Date.now();
  renderJr();
}
function jrSub(e) {
  const st = e.st ? `<span class="jr-st st-${e.st}">${esc(e.k === 'dec' ? { ask: i18n.t('ui.a_decider_2'), todo: i18n.t('ui.promis_c1'), ok: i18n.t('ui.tranchee'), cx: i18n.t('ui.abandonnee') }[e.st] || e.st : e.k === 'task' && e.st === 'ask' ? (e.ans ? i18n.t('ui.repondue') : i18n.t('ui.attend_c1')) : e.k === 'meet' ? (e.st === 'run' ? i18n.t('ui.en_cours_3') : i18n.t('ui.conclue_c1')) : JR_ST[e.st] || e.st)}</span>` : '';
  let bits = [];
  if (e.k === 'task') {
    bits = [e.model ? e.model.charAt(0).toUpperCase() + e.model.slice(1) : '', e.dur != null && e.st !== 'run' ? dur(e.dur) : '', e.direct ? i18n.t('ui.message_direct_c1') : '',
      e.rerouted ? i18n.t('ui.reroutee_de_c1', e.rerouted) : '', e.st === 'ask' && e.q ? e.q : '', e.st === 'err' && e.err ? e.err : ''];
  } else if (e.k === 'dec') bits = [e.ans || ''];
  else if (e.k === 'meet') bits = [e.turns ? (i18n.many(e.turns) ? i18n.t('ui.n_tours_c1', e.turns) : i18n.t('ui.n_tour_c1', e.turns)) : '', e.concluded ? i18n.t('ui.conclue_a_c1', jrTime({ at: e.concluded })) : '', e.archived ? i18n.t('ui.archivee_2') : ''];
  else bits = [e.d || ''];
  return st + esc(bits.filter(Boolean).join(' · '));
}
function jrRow(e, grp, hideM) {
  const ref = e.ref?.task ? ` data-open-task="${esc(e.ref.task)}"` : e.ref?.meeting ? ` data-open-meet="${esc(e.ref.meeting)}"` : '';
  const proj = e.p && grp !== 'p' && !JR_SYS.has(e.k) ? `<b class="jr-p">${esc(e.p)}</b> · ` : '';
  const mach = e.m && grp !== 'm' && !hideM ? `<span class="jr-mach-t">${esc(e.m)}</span>` : '';
  const tip = e.k === 'msg' ? e.x || e.t : [e.t, e.d, e.q, e.err].filter(Boolean).join('\n');
  return `<div class="jr-row${ref ? ' jr-link' : ''}"${ref} title="${esc(tip)}"><span class="jr-tm">${jrTime(e)}</span>` +
    `<span class="jr-ic">${jrIco(e.k)}${e.st ? `<i class="jr-dot d-${e.st}"></i>` : ''}</span>` +
    `<span class="jr-tx"><span class="jr-tt">${proj}${esc(e.t)}</span><span class="jr-ts">${jrSub(e)}</span></span>` +
    `<span class="jr-rt">${mach}${e.c ? `<span class="jr-c">${jrMoney(e.c)}</span>` : ''}</span></div>`;
}
function jrKey(e, grp) {
  if (grp === 'm') return e.m || (e.k === 'msg' ? i18n.t('html.producer') : JR_SYS.has(e.k) ? 'homelab' : i18n.t('html.producer'));
  if (e.k === 'msg') return '\u0001' + i18n.t('ui.conversation_groupe_c1');
  if (JR_SYS.has(e.k)) return '\u0002' + i18n.t('ui.systeme');
  return e.p || i18n.t('ui.sans_projet');
}
function jrGroupSum(list) {
  const n = (k) => list.filter((e) => e.k === k).length, pl = (x, s, p) => x + ' ' + (i18n.many(x) ? p : s);
  const tasks = n('task'), err = list.filter((e) => e.k === 'task' && e.st === 'err').length, cost = list.reduce((a, e) => a + (e.c || 0), 0);
  const bits = [tasks && pl(tasks, i18n.t('ui.tache_5'), i18n.t('ui.taches_2')), err && pl(err, i18n.t('ui.echec_nom_c1'), i18n.t('ui.echecs')), n('dec') && pl(n('dec'), i18n.t('ui.decision_2'), i18n.t('ui.decisions')),
    n('meet') && pl(n('meet'), i18n.t('ui.reunion_4'), i18n.t('ui.reunions_2')), n('msg') && pl(n('msg'), i18n.t('ui.message_c1'), i18n.t('ui.messages_c1')), n('deploy') && pl(n('deploy'), i18n.t('ui.deploiement'), i18n.t('ui.deploiements')),
    n('svc') && pl(n('svc'), i18n.t('ui.demarrage'), i18n.t('ui.demarrages')), n('evt') && pl(n('evt'), i18n.t('ui.reveil'), i18n.t('ui.reveils')), n('desk') && pl(n('desk'), i18n.t('ui.desk_action'), i18n.t('ui.desk_actions')), n('quota') && pl(n('quota'), i18n.t('ui.alerte_quota_c1'), i18n.t('ui.alertes_quota_c1')),
    (n('health') + n('hyg')) && pl(n('health') + n('hyg'), i18n.t('ui.releve'), i18n.t('ui.releves')), cost >= 0.01 && jrMoney(cost)];
  return bits.filter(Boolean).join(' · ');
}
function jrGroups(list, grp) {
  if (grp === 'h') return `<div class="jr-flat">${list.map((e) => jrRow(e, grp)).join('')}</div>`;
  const by = new Map();
  for (const e of list) { const k = jrKey(e, grp); if (!by.has(k)) by.set(k, []); by.get(k).push(e); }
  const keys = [...by.keys()].sort((a, b) => (a.charCodeAt(0) < 3) - (b.charCodeAt(0) < 3) || by.get(b)[0].at - by.get(a)[0].at);
  return keys.map((k) => {
    const rows = by.get(k), name = k.replace(/^[\u0001\u0002]/, ''), fk = grp + ':' + name;
    const open = jr.fold[fk] ?? !(k.charCodeAt(0) < 3 && rows.length > 6);
    const machs = grp === 'p' && k.charCodeAt(0) >= 3 ? [...new Set(rows.map((e) => e.m).filter(Boolean))] : [];
    return `<details class="jr-grp" data-jr-fold="${esc(fk)}"${open ? ' open' : ''}><summary><span class="jr-gn">${esc(name)}</span>` +
      machs.map((m) => `<span class="jr-mach-t">${esc(m)}</span>`).join('') + `<span class="grow"></span><span class="jr-gm">${esc(jrGroupSum(rows))}</span></summary>` +
      rows.map((e) => jrRow(e, grp, machs.length === 1)).join('') + '</details>';
  }).join('');
}
function jrKpis(list) {
  const tasks = list.filter((e) => e.k === 'task');
  const wait = tasks.filter((e) => e.st === 'ask' && !e.ans).length + list.filter((e) => e.k === 'dec' && e.st === 'ask').length;
  const cost = tasks.reduce((a, e) => a + (e.c || 0), 0), run = tasks.filter((e) => e.st === 'run').length;
  const k = [[tasks.length, i18n.t('ui.taches_2'), '', run ? (` ` + i18n.t('ui.en_cours_2', run)) : ''], [tasks.filter((e) => e.st === 'err').length, i18n.t('ui.echecs'), ''],
    [wait, i18n.t('ui.en_attente'), wait ? 'sig' : ''], [list.filter((e) => e.k === 'deploy').length, i18n.t('ui.deploiements'), ''],
    [cost >= 0.01 ? jrMoney(cost) : '—', i18n.t('ui.equiv_api'), 'cost']];
  return `<div class="jr-kpis">${k.map(([v, l, c, x]) => `<div class="jr-kpi ${c}" title="${esc(v + ' ' + l + (x || ''))}"><b>${esc(v)}${x ? `<small>${esc(x)}</small>` : ''}</b><span class="lbl">${esc(l)}</span></div>`).join('')}</div>`;
}
function jrSpark(d) {
  const max = Math.max(1, ...d.spark.map((b) => b[0]));
  return `<span class="jr-spark" aria-hidden="true">${d.spark.map(([n, e, a]) => `<i class="${e ? 'e' : a ? 'a' : ''}" style="height:${n ? 2 + Math.round(14 * n / max) : 1}px"></i>`).join('')}</span>`;
}
function jrView() {
  const d = jr.data, w = jrW();
  const src = jr.q ? d.matches || [] : d.events || [];
  return src.filter((e) => jrMatch(e, w.ft) && (!w.mach || e.m === w.mach));
}
function renderJr() {
  if (!jr.el) return;
  const d = jr.data, w = jrW();
  const sub = jr.el.querySelector('.jr-sub');
  if (!d) { if (jr.err) { jr.el.querySelector('.jr-main').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.journal_illisible_c1', jr.err))}</div>`; sub.textContent = i18n.t('ui.relecture_impossible_2'); } return; }
  const day = d.day, list = jrView(), all = jr.q ? d.matches || [] : d.events || [];
  const sig = JSON.stringify([d.day, d.q, d.now, w.ft, w.mach, w.grp, jr.q, jr.err]);
  sub.textContent = (jr.q ? i18n.t('ui.recherche_tous_les_jours') : jrDayLabel(day, d.today) + ' · ' + (i18n.many(all.length) ? i18n.t('ui.n_evenements_c1', all.length) : i18n.t('ui.n_evenement_c1', all.length))) +
    (jr.err ? ' ' + i18n.t('ui.relecture_impossible_b_c1', jr.err) : ' ' + i18n.t('ui.relu_a_c1', hhmm(new Date(jr.at).toISOString())));
  if (sig === jr.sig) return;
  jr.sig = sig;
  // Type chips (counters on the current view, machine included)
  const base = all.filter((e) => !w.mach || e.m === w.mach);
  domPatch(jr.el.querySelector('.jr-types'), JR_TYPES.map(([k, t]) => {
    const n = k === 'all' ? 0 : base.filter((e) => jrMatch(e, k)).length;
    return `<button type="button" class="jr-chip${w.ft === k ? ' on' : ''}" data-jr-ft="${k}" aria-pressed="${w.ft === k}">${t}${n ? ` <b>${n}</b>` : ''}</button>`;
  }).join(''));
  const ms = jr.el.querySelector('.jr-mach'), machs = [...new Set([...(D?.machines || []).map((m) => m.name), ...all.map((e) => e.m)].filter(Boolean))].sort();
  domPatch(ms, '<option value="">' + i18n.t('ui.toutes_c1') + '</option>' + machs.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join(''));
  ms.value = w.mach || '';
  jr.el.querySelector('.jr-grp').value = w.grp || 'p';
  const dayEl = jr.el.querySelector('.jr-days'), dtop = dayEl.scrollTop;
  domPatch(dayEl, (d.days || []).map((x) => `<button type="button" class="jr-day${x.day === day && !jr.q ? ' on' : ''}" data-jr-day="${esc(x.day === d.today ? '' : x.day)}" title="${esc(x.day)}">` +
    `<span class="jr-dn">${esc(jrDayLabel(x.day, d.today))}</span><span class="jr-dc">${x.n}</span>${jrSpark(x)}</button>`).join(''));
  dayEl.scrollTop = dtop;
  const main = jr.el.querySelector('.jr-main'), same = main.dataset.view === (jr.q ? 'q:' + jr.q : 'd:' + day), top = main.scrollTop;
  main.dataset.view = jr.q ? 'q:' + jr.q : 'd:' + day;
  let html;
  if (jr.q) {
    const byDay = new Map();
    for (const e of list) { const k = new Date(e.at * 1000).toLocaleDateString('sv-SE'); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(e); }
    html = `<div class="jr-qh">${!list.length ? i18n.t('ui.aucun_resultat_pour_c1', esc(jr.q)) : i18n.many(list.length) ? i18n.t('ui.n_resultats_pour_c1', list.length, esc(jr.q)) : i18n.t('ui.n_resultat_pour_c1', list.length, esc(jr.q))}${d.more ? (` ` + i18n.t('ui.et_de_plus_precise_la_recherche', d.more)) : ''}</div>` +
      [...byDay].map(([k, rows]) => `<div class="jr-dayh"><span class="lbl">${esc(jrDayLabel(k, d.today))}</span><hr></div><div class="jr-flat">${rows.map((e) => jrRow(e, 'h')).join('')}</div>`).join('');
  } else {
    html = jrKpis(base) + (list.length ? jrGroups(list, w.grp || 'p') : `<div class="win-msg">${all.length ? i18n.t('ui.rien_pour_ce_filtre') : i18n.t('ui.rien_ce_jour_la')}</div>`);
  }
  domPatch(main, html);
  main.scrollTop = same ? top : 0;
  const src = d.sources || {}, bad = Object.entries(src).filter(([, s]) => s.error).map(([k]) => jrSrcName(k));
  domPatch(jr.el.querySelector('.jr-foot'), `<span>${esc(jr.q ? i18n.t('ui.tous_les_jours_gardes') : jrDayLabel(day, d.today))}</span><span class="grow"></span>` +
    `<span title="${esc(Object.entries(src).map(([k, s]) => i18n.t('ui.source_etat_c1', jrSrcName(k), s.error ? i18n.t('ui.illisible_err_c1', s.error) : s.off ? i18n.t('ui.non_lu_c1') : (s.n || 0) + (s.since ? ' ' + i18n.t('ui.depuis_le_c1', s.since) : ''))).join('\n'))}">` +
    `${i18n.many(Object.keys(src).length) ? i18n.t('ui.n_sources_c1', Object.keys(src).length) : i18n.t('ui.n_source_c1', Object.keys(src).length)}${bad.length ? ' ' + i18n.t('ui.illisible_liste_c1', esc(bad.join(', '))) : ''} ${i18n.t('ui.lu_en_c1', (d.took_ms / 1000).toFixed(2).replace('.', DECSEP))}</span>`);
}
// Journal sources: ids sent by web/journal.py (SOURCES, French words), shown in the desk's language
const jrSrcName = (k) => ({ 'tâches': i18n.t('ui.src_taches'), 'réunions': i18n.t('ui.src_reunions'), 'registre': i18n.t('ui.src_registre'),
  'déploiements': i18n.t('ui.src_deploiements'), 'santé': i18n.t('ui.src_sante'), 'hygiène': i18n.t('ui.src_hygiene') }[k] || k);
function jrText() {
  const d = jr.data; if (!d) return '';
  const list = jrView();
  const head = jr.q ? i18n.t('ui.journal_recherche', jr.q) : i18n.t('ui.journal_jour_c1', jrDayLabel(d.day, d.today), d.day);
  return head + '\n' + list.slice().reverse().map((e) => {
    const sub = jrSub(e).replace(/<[^>]+>/g, ' ').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
    return `${jrTime(e)}  ${e.m ? '[' + e.m + '] ' : ''}${e.p && !JR_SYS.has(e.k) ? e.p + ' · ' : ''}${e.t}${sub ? ' — ' + sub : ''}${e.c ? ' (' + jrMoney(e.c) + ')' : ''}`;
  }).join('\n');
}
$('#jr-btn').addEventListener('click', () => openJrWin());
$('#pi-btn').addEventListener('click', () => openPisWin());
world.addEventListener('click', (e) => {
  if (!jr.el || !jr.el.contains(e.target)) return;
  const day = e.target.closest('[data-jr-day]');
  if (day) { wins[JR_ID].day = day.dataset.jrDay; jr.q = ''; jr.el.querySelector('.jr-q').value = ''; save(); jr.sig = ''; refreshJr(); return; }
  const ft = e.target.closest('[data-jr-ft]');
  if (ft) { wins[JR_ID].ft = ft.dataset.jrFt; save(); jr.sig = ''; renderJr(); return; }
  if (e.target.closest('.jr-copy')) { copyText(jrText(), e.target.closest('.jr-copy')).then((ok) => toast(ok ? i18n.t('ui.journal_copie') : i18n.t('ui.copie_impossible_2'))); return; }
});
world.addEventListener('toggle', (e) => { const g = e.target.closest?.('[data-jr-fold]'); if (g) jr.fold[g.dataset.jrFold] = g.open; }, true);
world.addEventListener('change', (e) => {
  if (!jr.el || !jr.el.contains(e.target) || !wins[JR_ID]) return;
  if (e.target.classList.contains('jr-mach')) wins[JR_ID].mach = e.target.value;
  else if (e.target.classList.contains('jr-grp')) wins[JR_ID].grp = e.target.value;
  else return;
  save(); jr.sig = ''; renderJr();
});
world.addEventListener('input', (e) => {
  if (!jr.el || !e.target.classList?.contains('jr-q') || !jr.el.contains(e.target)) return;
  clearTimeout(jr.qTimer);
  jr.qTimer = setTimeout(() => { jr.q = e.target.value.trim(); jr.sig = ''; refreshJr(); }, 350);
});

// One line of tabs at the bottom of a PC card (Director 2026-12-19): « Tâches » | « Réunions » (exclusive, none open by
// default: a click opens the tab, a 2nd click on it folds it) and the « + Réunion » button. Open tab per machine, in the
// layout: mhOpen (Tasks) or meetOldOpen key "tab:<machine>" (Meetings); opening one closes the other.
// Tasks tab: tasks of the machine (all projects), from the 40 recent ones (D.tasks) then from the older ones sent for it
// (D.older, MACHINE_HIST per machine on the server side); meetings are in their own tab. MH_FIRST rows, "See more" by
// MH_STEP, MH_MAX at most.
const MH_FIRST = 5, MH_STEP = 10, MH_MAX = 20; // MH_MAX = MACHINE_HIST (app.py)
const mhShown = {}; // machine -> displayed rows (page memory)
const machineTasks = (name) => [...(D?.tasks || []), ...(D?.older || [])].filter((t) => t.machine === name).slice(0, MH_MAX);
const mTab = (name) => (mhOpen.has(name) ? 'tasks' : meetOldOpen.has('tab:' + name) ? 'meets' : '');
function mhistHtml(m, hidden) {
  const list = machineTasks(m.name).sort((a, b) => (a.age || 0) - (b.age || 0));
  const n = Math.max(MH_FIRST, mhShown[m.name] || 0);
  const rows = !list.length ? ('<div class="act-none">' + i18n.t('ui.aucune_tache_recente_sur_ce_pc') + '</div>')
    : list.slice(0, n).map((t) => histRow(t, true)).join('') +
      (list.length > n || n > MH_FIRST ? `<div class="m-hist-foot">${list.length > n ? `<button type="button" class="key win-btn" data-mhist-more="${esc(m.name)}">${i18n.t('ui.voir_plus', Math.min(MH_STEP, list.length - n))}</button>` : ''}` +
        (n > MH_FIRST ? `<button type="button" class="key win-btn" data-mhist-less="${esc(m.name)}">${i18n.t('ui.reduire')}</button>` : '') + '</div>' : '');
  return `<div class="m-hist m-tabp" id="mtp-tasks-${esc(m.name)}" role="tabpanel" data-mhist="${esc(m.name)}"${hidden ? ' hidden' : ''}><div class="hist-list">${rows}</div></div>`;
}
function mTabsHtml(m) {
  const tab = mTab(m.name), nm = esc(m.name);
  const tasks = machineTasks(m.name), live = tasks.filter((t) => !archived(t)).length;
  const meetN = (D?.meetings || []).filter((x) => x.machine === m.name && !meetLive(x)).length;
  const btn = (k, label, count, extra = '') => `<button type="button" class="m-tab" role="tab" data-mtab="${k}" data-m="${nm}" aria-selected="${tab === k}" aria-controls="mtp-${k}-${nm}">${label} <span class="mem-n">${count}</span>${extra}</button>`;
  return `<div class="m-tabs" role="tablist">` +
    btn('tasks', i18n.t('ui.taches'), tasks.length, live ? `<span class="m-hist-live" title="${i18n.t('ui.en_cours_ou_a_lire', live)}"><span class="dot"></span>${live}</span>` : '') +
    btn('meets', i18n.t('ui.reunions'), meetN) +
    `<button type="button" class="key win-btn m-meet-new" data-meet-new="${nm}" title="${i18n.t('ui.reunion_de_reflexion_avec_le_lead')}">${i18n.t('ui.reunion')}</button></div>` +
    mhistHtml(m, tab !== 'tasks') + meetsHtml(m, tab !== 'meets');
}
world.addEventListener('click', (e) => {
  const t = e.target.closest('.m-tab[data-mtab]');
  if (t) {
    const name = t.dataset.m, k = t.dataset.mtab, cur = mTab(name);
    mhOpen.delete(name); meetOldOpen.delete('tab:' + name);
    if (cur !== k) { if (k === 'tasks') mhOpen.add(name); else meetOldOpen.add('tab:' + name); }
    if (cur !== k && !isPhone()) { const o = t.closest('[data-obj]')?.dataset.obj; if (o) toFront(o); } // opened: goes in front of the neighboring cards
    save(); delete sigs.machines; renderMachines(); return;
  }
  const b = e.target.closest('[data-mhist-more],[data-mhist-less]'); if (!b) return;
  const name = b.dataset.mhistMore ?? b.dataset.mhistLess, n = Math.max(MH_FIRST, mhShown[name] || 0);
  mhShown[name] = b.dataset.mhistMore != null ? n + MH_STEP : MH_FIRST;
  delete sigs.machines; renderMachines();
});
world.addEventListener('toggle', (e) => {
  if (!e.target.classList?.contains('hist-arch') || !wins[HIST_ID]) return;
  wins[HIST_ID].arch = e.target.open; save();
}, true);

// Window opened without a Director click (auto): soft wave from the window across the whole desk, then
// outline that pulses until it has been hovered or touched (stored: wins[id].unseen).
function arrived(id, auto, restore) {
  if (id !== BOX_ID && boxHas(id)) boxPrune((it) => boxWin(it) === id); // opened (History, Pending…): no longer in the box
  if (!restore && id !== BOX_ID) peekOn(id); // card filed in a Director's box opened here (click, History…): preview
  mbMark(id);
  if (auto && !restore && fullId && id !== fullId) fullNews(id);
  if (auto) { wins[id].unseen = true; if (boxKind(id)) wins[id].auto = true; save(); if (isPhone()) phNotify(id); else wave(id); }
  objs.get(id).classList.toggle('unseen', !!wins[id].unseen);
}
// Window already open, reopened by a click: foreground, recentered if out of view, same wave as on opening
function refocus(id) { if (id === fullId) return; winFull(null); const g = objs.get(id); if (g) delete g.dataset.guard; winMin(id, false); toFront(id); if (!isVisible(id)) centerOn(id); wave(id); }
function wave(id) {
  if (reduceMotion.matches) return;
  // On-screen position once the view has arrived (centerOn/fit animate it), brought back to the edge if out of view
  const r = rectOf(id), g = goal(), z = Math.exp(g.l), vx = g.x, vy = g.y;
  const W = vp.clientWidth, H = vp.clientHeight;
  const x = clamp(vx + (r.x + r.w / 2) * z, 0, W), y = clamp(vy + (r.y + Math.min(r.h, H / z) / 2) * z, 0, H);
  const R = Math.hypot(Math.max(x, W - x), Math.max(y, H - y)) * 1.15;
  const el = Object.assign(document.createElement('div'), { className: 'wave' });
  el.style.cssText = `left:${x - R}px;top:${y - R}px;width:${2 * R}px;height:${2 * R}px`;
  el.addEventListener('animationend', () => el.remove());
  vp.appendChild(el);
  objs.get(id).classList.add('arrive');
  setTimeout(() => objs.get(id)?.classList.remove('arrive'), 1400);
}
world.addEventListener('pointerover', (e) => {
  const w = e.target.closest('.win.unseen'); if (!w) return;
  w.classList.remove('unseen');
  const id = w.dataset.obj;
  if (wins[id]) { delete wins[id].unseen; save(); }
});

// Renames an open window (e.g. a draft window that gets its server id): element, place, state, stacking order,
// phone panels and mini-map follow. patch: fields merged into wins[b]. False if a is not open or b is taken.
function winRename(a, b, patch) {
  const el = objs.get(a); if (!el || objs.has(b)) return false;
  objs.set(b, el); objs.delete(a);
  if (pos[a]) { pos[b] = pos[a]; delete pos[a]; }
  wins[b] = { ...wins[a], ...patch }; delete wins[a];
  order = order.map((o) => (o === a ? b : o));
  phStack.forEach((x, i) => { if (x === a) phStack[i] = b; });
  if (fullId === a) fullId = b;
  el.dataset.obj = b;
  for (const o of [visObs, sizeObs]) { o?.unobserve(el); o?.observe(el); } // observed again: its first report carries b
  onView.delete(a); stale.delete(a); sizeOf.delete(a);
  drawMini(); save();
  return true;
}
function closeWin(id, quiet) { // quiet: no saving (the caller takes care of it)
  if (id === fullId) winFull(null);
  if (id === MEM_ID) { clearInterval(mem.timer); mem.el = null; mem.sig = ''; }
  if (id === HIST_ID) { hist.el = null; hist.sig = ''; }
  if (id === JR_ID) { clearInterval(jr.timer); clearTimeout(jr.qTimer); jr.el = null; jr.sig = ''; jr.data = null; }
  if (id.startsWith('t:')) taskWins.delete(id.slice(2));
  if (id.startsWith('mt:')) meetWins.delete(id.slice(3));
  if (id === TALKS_ID) { talkList.el = null; talkList.sig = ''; }
  if (id.startsWith(TALK_PFX)) { const t = talkWins.get(id.slice(TALK_PFX.length)); t?.pieces.forEach((p) => p.url && URL.revokeObjectURL(p.url)); talkWins.delete(id.slice(TALK_PFX.length)); }
  const mt = MOD.types[wins[id]?.type]; // window of a module: its own cleanup
  let later = null; // promise of the module: element hidden, then removed once it settles (3 s at most)
  if (mt?.close) { try { later = mt.close(id); } catch (e) { console.error(i18n.t('ui.module_fermeture_c1', mt.module, id), e); } }
  dictLeave(objs.get(id));
  if (id.startsWith('a:')) asides.delete(id);
  if (id.startsWith('r:')) { repWins.delete(id.slice(2)); markRead(id.slice(2), true); }
  if (id === AD_ID) { clearTimeout(ad.done?.timer); ad.el = null; ad.sig = ''; ad.lsig = ''; ad.done = null; ad.empty = 0; ad.emptyAt = 0; }
  if (id === AF_ID) { af.el = null; af.sig = ''; af.lsig = ''; af.ask = false; }
  if (id === UPD_ID) { upd.el = null; upd.sig = ''; }
  if (wins[id]?.type === 'note') piWins.delete(id);
  if (wins[id]?.type === 'mindmap') MMUI.closed(id); // unfolded: folded first, its save sent
  if (id === 'pis') { pi.list.el = null; pi.list.sig = ''; } // PIS_ID (literal: closeWin may run before its declaration)
  if (MEMO_IDS.includes(id) && pos[id] && wins[id]) memo[id] = { x: pos[id][0], y: pos[id][1], w: wins[id].w, h: wins[id].h, s: [vp.clientWidth, vp.clientHeight] };
  untrack(id);
  const gone = objs.get(id);
  if (gone && typeof later?.then === 'function') {
    delete gone.dataset.obj; gone.style.display = 'none'; gone.inert = true;
    const rm = () => gone.remove();
    later.then(rm, rm); setTimeout(rm, 3000);
  } else gone?.remove();
  objs.delete(id);
  delete pos[id]; delete wins[id];
  if (fullId) fullNews();
  order = order.filter((o) => o !== id);
  if (id === peekId) { peekId = null; peekHov = null; }
  mbMark(id);
  drawMini(); if (!quiet) save();
}
// Filed card whose window opens or closes: "open" mark of its box redrawn
function mbMark(id) { try { if (!mbFiche(id)) return; const b = mbWhere(id); if (b && objs.has(b)) renderMBox(b); } catch (e) { /* restoration before the boxes are read (let not yet set) */ } }
world.addEventListener('click', (e) => {
  const x = e.target.closest('.win-x'); if (!x) return;
  const id = x.closest('[data-obj]').dataset.obj;
  if (wins[id]?.type === 'mindmap') { MMUI.close(id); return; } // mind map: the map stays, toast « Rouvrir »
  if (wins[id]?.type === 'note') piClose(id); else closeWin(id); // post-it: never deleted, unsaved text asked first
});
// Resize handles (before object dragging: capture phase):
// corner of file windows (width and height), bottom edge of the console (height only)
vp.addEventListener('pointerdown', (e) => {
  const hd = e.target.closest('.win-rs,.con-rs'); if (!hd) return;
  e.stopPropagation(); e.preventDefault();
  const el = hd.closest('[data-obj]'), id = el.dataset.obj, con = hd.classList.contains('con-rs');
  const s = { px: e.clientX, py: e.clientY, w: el.offsetWidth, h: el.offsetHeight };
  toFront(id); el.classList.add('sizing');
  try { hd.setPointerCapture(e.pointerId); } catch (err) { /* already released */ }
  const move = (ev) => {
    const h = s.h + (ev.clientY - s.py) / V.z;
    if (con) { el.style.height = clamp(h, ...CON_H) + 'px'; drawMini(); return; }
    el.style.width = Math.max(300, s.w + (ev.clientX - s.px) / V.z) + 'px';
    el.style.height = Math.max(220, h) + 'px';
    drawMini();
  };
  const up = () => {
    hd.removeEventListener('pointermove', move); hd.removeEventListener('pointerup', up); hd.removeEventListener('pointercancel', up);
    el.classList.remove('sizing');
    const w = Math.round(el.offsetWidth / 20) * 20, h = Math.round(el.offsetHeight / 20) * 20;
    el.style.height = h + 'px';
    if (con) sizes.console = h;
    else el.style.width = w + 'px';
    if (wins[id]) { wins[id].w = w; wins[id].h = h; }
    el.classList.toggle('dwin-h', el.classList.contains('dwin')); // TO DECIDE: the text takes the chosen height
    if (id === peekId) peekKeep(id); // resized preview: kept
    drawMini(); save();
  };
  hd.addEventListener('pointermove', move); hd.addEventListener('pointerup', up); hd.addEventListener('pointercancel', up);
}, true);

// End-of-task report: a task that becomes "done" or "failed" (direct message included) places
// its window on the desk, only once (autoSeen.rep, shared between PCs), until the Director closes it.
// Question: no ("TO DECIDE" window). Desk already loaded (BOX_AT cards placed on their own): card box.
const REP_FRESH = 12 * 3600;
const repWins = new Map(); // task id -> {el, data}
const phoneSheet = (id) => { if (typeof phOpen === 'function') phOpen(id); }; // phone view: opened by hand → panel; arrived on its own → banner (arrived)
function autoReports() {
  const ended = D.tasks.filter((t) => t.state === 'done' || t.state === 'failed' || t.state === 'interrupted').reverse(); // oldest first
  const fresh = autoList('rep') === null, done = new Set(autoList('rep') || []);
  const add = ended.filter((t) => !done.has(t.id));
  if (!add.length) return;
  autoMark('rep', add.map((t) => t.id), fresh);
  if (fresh) return; // first visit: nothing old opens
  for (const t of add) {
    if ((t.ended_ago ?? 0) > REP_FRESH || tasksRead.has(t.id) || objs.has('r:' + t.id) || boxHas('r:' + t.id)) continue; // already read here
    autoOpen(boxItem('report', t.id), () => openReportWin(t.id, false, true));
  }
}
function repHead(t, d) {
  const s = t || d || {}, st = s.state, [label, , led] = STATES[st] || STATES.done;
  const time = t ? [t.duration != null ? i18n.t('ui.duree_n_c1', dur(t.duration)) : '', t.ended_ago != null ? i18n.t('ui.finie_a_c1', hhmm(new Date(Date.now() - t.ended_ago * 1000).toISOString())) : ''] : [];
  return { label, led, st, title: (t && taskTitle(t)) || d?.title || d?.project || '', time: time.filter(Boolean).join(' · '),
    sub: [(s.direct ? i18n.t('ui.message_direct_c1') + ' · ' : '') + leadOf(s.project, s.machine), ...time].filter(Boolean).join(' · ') };
}
function openReportWin(id, restore, auto) {
  const wid = 'r:' + id;
  if (objs.has(wid)) { if (!auto) { if (isPhone()) phoneSheet(wid); else refocus(wid); } return; }
  const old = wins[wid], w = old?.w || 640, h = old?.h || 720;
  const name = old?.name || (restore ? '' : taskTitle(taskById()[id])) || i18n.t('ui.rapport'); // restoration: D not declared yet
  wins[wid] = { type: 'report', task: id, name, w, h, unseen: old?.unseen || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win rwin';
  el.setAttribute('aria-label', i18n.t('ui.rapport_fin_tache_id_c1', id));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('report', true)}
    <div class="win-t"><div class="win-name"></div><div class="lbl twin-sub"></div></div>
    <span class="twin-st"></span>
    ${FULL_BTN}${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="win-body rwin-body" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="rwin-foot"><button type="button" class="key win-btn" data-open-task="${esc(id)}">${i18n.t('ui.ouvrir_la_tache')}</button></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(wid, el, () => winPlace(w, h));
  winEnter(wid, restore, auto);
  arrived(wid, auto, restore);
  if (!restore && !auto) phoneSheet(wid);
  repWins.set(id, { el, data: null });
  queueMicrotask(async () => {
    renderReportWin(id);
    try {
      const r = await fetch('/api/task/' + encodeURIComponent(id), { cache: 'no-store' });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || i18n.t('ui.erreur_n_c1', r.status));
      const rw = repWins.get(id); if (!rw) return;
      rw.data = data; renderReportWin(id);
    } catch (e) { el.querySelector('.rwin-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.rapport_illisible_c1', e.message))}</div>`; }
  });
}
// FICHIER: / FILE: lines of a report (either language, i18n.markerRe): shown as attachments, not in the text
// "FILE A:", "FILE board ABC:", "FILE before:" (dispatch/filepaths.py TAGGED): capitals only
const FILE_LINE = new RegExp('^[ \\t>*•-]*\\**(?:' + i18n.markerRe('file', true) + '|(?=[A-Z]+[ \\t])' + i18n.markerRe('file', true) + '[ \\t]+(?:[A-H]|' + i18n.markerRe('board', true) + '(?:[ \\t]+[A-H][A-H \\t,/+-]*)?|' + i18n.markerRe('before', true) + '|' + i18n.markerRe('after', true) + '))\\**[ \\t]*:.*$', 'gm');
function renderReportWin(id) {
  const rw = repWins.get(id); if (!rw) return;
  const t = taskById()[id], d = rw.data, hd = repHead(t, d);
  const bar = rw.el.querySelector('.win-bar');
  setProp(bar.querySelector('.led'), 'className', 'led ' + hd.led);
  setText(bar.querySelector('.win-name'), hd.title || wins['r:' + id]?.name || i18n.t('ui.rapport'));
  setProp(bar.querySelector('.win-name'), 'title', hd.title);
  setText(bar.querySelector('.twin-sub'), hd.sub);
  const st = bar.querySelector('.twin-st');
  setText(st, hd.label); setStyle(st, 'color', (STATES[hd.st] || STATES.done)[1]);
  if (!d || rw.shown) return;
  rw.shown = true; // the report no longer changes: written once (keeps the reading position)
  const report = (d.result || '').replace(FILE_LINE, '').trim(); // files: as attachments
  const cut = d.state === 'interrupted', failed = d.state === 'failed' || cut;
  rw.el.querySelector('.rwin-body').innerHTML =
    `<div class="rwin-stamp ${failed ? 'ko' : 'ok'}"><span class="rwin-ico" aria-hidden="true">${failed ? '!' : '✓'}</span>` +
      `<div><b>${cut ? i18n.t('ui.tache_interrompue_travail_non_termine') : failed ? i18n.t('ui.tache_en_echec') : i18n.t('ui.tache_terminee')}</b><span>${esc(d.cause || (cut && d.interrupted ? d.interrupted : hd.time || hd.sub))}</span></div></div>` +
    (report ? `<article class="win-md rwin-md">${mdDoc(report)}</article>` : `<div class="act-none">${failed ? i18n.t('ui.pas_de_compte_rendu_du_lead') : i18n.t('ui.compte_rendu_vide')}</div>`) +
    (d.files && d.files.length ? `<span class="lbl">${i18n.t('ui.fichiers_produits')}</span>${attHtml(d.id, d.files, d.machine)}` : '') +
    (d.errors ? `<span class="lbl">${i18n.t('ui.erreurs')}</span><pre class="twin-err">${esc(d.errors)}</pre>` : '');
}
// ---------- Card box ----------
// Beyond BOX_AT cards placed on their own and not yet taken in hand (wins[id].auto: neither touched, scrolled,
// nor collapsed), the following ones arrive in the box: one standing card each, its header only (tab, icon,
// title, project lead · machine, time), nothing loaded. Take out = drag a card out of the box (PC) or
// touch it (phone): it opens in full where it is dropped. File = drag a window onto the box.
const BOX_ID = 'box', BOX_AT = 4, BOX_MAX = 300, BOX_W = 496; // placed width, grab edge included (app.css .win.fbox)
const BOX_NEW_ICO = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10h18v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M7 10V6h7M9 14h6"/><path d="M18 3v6M15 6h6"/></svg>';
const BOX_TAB = { report: i18n.t('ui.rapport'), task: i18n.t('ui.tache_2'), meet: i18n.t('ui.reunion_2'), dec: i18n.t('html.a_decider') };
const BOX_SEC = 4; // cards shown per section before "+ n others"
const BOX_GRIP = '<svg class="fcard-grip" viewBox="0 0 12 20" aria-hidden="true"><g fill="currentColor"><circle cx="3.5" cy="4" r="1.6"/><circle cx="8.5" cy="4" r="1.6"/><circle cx="3.5" cy="10" r="1.6"/><circle cx="8.5" cy="10" r="1.6"/><circle cx="3.5" cy="16" r="1.6"/><circle cx="8.5" cy="16" r="1.6"/></g></svg>';
const boxWin = (it) => (it.k === 'report' ? 'r:' + it.id : it.k === 'task' ? 't:' + it.id : it.k === 'meet' ? 'mt:' + it.id : it.k === 'dec' ? 'd:' + it.id : it.k === 'gal' ? GAL_PFX + it.id : it.k === 'note' ? 'n:' + it.id : it.k === 'mindmap' ? MMUI.PFX + it.id : it.k === 'mod' ? it.id : winId(it.f));
const boxHas = (wid) => !!wins[BOX_ID]?.items?.some((it) => boxWin(it) === wid);
const boxKind = (id) => /^(r|t|mt|f|u|g|n|m):/.test(id) && !!wins[id]; // placed on their own, counted for the threshold: report, task, meeting, file, gallery, post-it, mind map (m: without wins = PC card)
// Window of a module that can be filed (desk.window `box`): same key rule as the server (web/boxes.py KEY_RE)
const boxMod = (id) => /^[a-z][a-z0-9-]{2,39}:[\w][\w.-]{0,63}$/.test(id) && Object.values(MOD.types).some((t) => t.box && t.prefix && id.startsWith(t.prefix));
const boxStorable = (id) => boxKind(id) || (boxMod(id) && !!wins[id]); // a decision has a box card (d:<key>, absent Director) but no window of its own to file
// Card of a module that is off: it stays in its box, a toast says why
const modOff = (it) => { if (it.k !== 'mod' || MOD.types[it.type]?.box) return false; toast(i18n.t('ui.fiche_module_absent', it.t)); return true; };
const autoCount = () => Object.entries(wins).filter(([id, w]) => w.auto && objs.has(id) && boxKind(id)).length;
let boxDrag = null; // card being dragged (the poll does not rewrite the box meanwhile)
// Automatic opening, a single rule (Director 2026-12-21): already BOX_AT cards placed on their own and not taken in
// hand → box (wave on the box); otherwise the window
function autoOpen(it, open) {
  if (autoCount() >= BOX_AT) boxAdd(it, true); else open();
}
// Remove cards from the box (opened elsewhere, decision closed); empty → closed
function boxPrune(fn) {
  const b = wins[BOX_ID]; if (!b?.items) return;
  const keep = b.items.filter((it) => !fn(it)); if (keep.length === b.items.length) return;
  b.items = keep;
  if (!keep.length) { if (objs.has(BOX_ID)) closeWin(BOX_ID); else delete wins[BOX_ID]; } else { renderBox(); save(); }
}
function boxItem(k, id) { return boxFill({ k, id, at: Date.now() }); }
// Card header: reread from the poll data when present, otherwise the one kept on arrival
function boxFill(it) {
  if (it.k === 'report' || it.k === 'task') {
    const t = taskById()[it.id];
    if (t) {
      it.t = taskTitle(t) || it.t; it.s = leadOf(t.project, t.machine); it.st = stateKey(t); it.p = t.project;
      if (it.k === 'report' && t.ended_ago != null && !it.end) it.end = Math.round(Date.now() - t.ended_ago * 1000);
    }
  } else if (it.k === 'meet') {
    const m = meetById(it.id); if (m) { it.t = m.subject; it.s = leadOf(m.project, m.machine); it.p = m.project; }
  } else if (it.k === 'dec') {
    const c = decItems().find((x) => x.key === it.id); if (c) { it.t = c.title; it.s = c.meta; }
  } else if (it.k === 'gal') {
    const f = it.files?.[0] || {}, t = f.task && taskById()[f.task];
    it.t = i18n.t('ui.gal_images_n', it.files?.length || 0); it.s = (it.files || []).map((x) => x.name).join(', ');
    it.p = f.rel ? relLbl(f) : t ? t.project : f.machine ? machShort(f.machine) : '';
  } else if (it.k === 'note') {
    const n = piNote(it.id); if (n) { it.t = piTitle(n); it.s = piWho(n.by) + ' · ' + piCount(n); }
  } else if (it.k === 'mindmap') {
    const m = MMUI.sum(it.id); if (m) { it.t = MMUI.titleOf(m); it.s = MMUI.ideas(m.count); }
  } else if (it.k === 'mod') {
    try { Object.assign(it, MOD.types[it.type]?.box?.head?.(it.id)); } catch (e) { /* header kept as it was */ }
  } else if (it.f && !it.s) {
    const f = it.f, t = f.task && taskById()[f.task];
    it.t = it.t || f.name; it.s = f.rel ? relLbl(f) : t ? leadOf(t.project, t.machine) : f.machine ? machShort(f.machine) : '';
    it.p = f.rel ? (relLbl(f) === 'homelab' ? 'homelab' : i18n.t('ui.pieces_jointes')) : t ? t.project : f.machine ? machShort(f.machine) : '';
  }
  it.t = it.t || it.id || i18n.t('ui.fiche');
  return it;
}
// Label holder: the cards' period ("Night of the 7th to the 8th", "Evening of the 8th"…)
function boxTitle(items) {
  const ts = items.map((it) => it.end || it.at).filter(Number.isFinite);
  if (!ts.length) return i18n.t('ui.boite_a_fiches');
  const a = new Date(Math.min(...ts)), b = new Date(Math.max(...ts)), d = (x) => x.getDate();
  if (a.toDateString() !== b.toDateString()) {
    const next = new Date(a); next.setDate(d(a) + 1);
    return next.toDateString() === b.toDateString() && a.getHours() >= 17 ? i18n.t('ui.nuit_du_au', d(a), d(b)) : `Du ${d(a)} au ${d(b)}`;
  }
  if (a.getHours() < 6) { const prev = new Date(a); prev.setDate(d(a) - 1); return i18n.t('ui.nuit_du_au', d(prev), d(a)); }
  return `${a.getHours() < 12 ? i18n.t('ui.matinee') : a.getHours() < 18 ? i18n.t('ui.apres_midi') : i18n.t('ui.soiree')} du ${d(a)}`;
}
const boxKo = (it) => it.st === 'failed' || it.st === 'interrupted';
function boxTabOf(it) {
  if (it.k === 'dec') return [BOX_TAB.dec, ' sig'];
  if (it.k === 'gal') return [i18n.t('ui.gal_images'), ''];
  if (it.k === 'note') return [i18n.t('ui.pi_kicker_court'), ''];
  if (it.k === 'mindmap') return [i18n.t('ui.mm_kicker'), ''];
  if (it.k === 'mod') return [MOD.types[it.type]?.title || i18n.t('ui.fiche'), ''];
  const ko = boxKo(it);
  if (ko) return [STATES[it.st][0], ' ko'];
  if (it.k === 'file') { const v = viewOf(it.f); return [v === 'md' ? i18n.t('ui.document') : v === 'image' ? i18n.t('ui.image') : v === 'video' ? i18n.t('ui.video_2') : v === 'audio' ? i18n.t('ui.son') : (it.f.ext || i18n.t('ui.fichier')), '']; }
  return [BOX_TAB[it.k] || i18n.t('ui.fiche'), ''];
}
const dayMonth = (ms) => { const d = new Date(ms); return isNaN(d) ? '' : d.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short' }); };
function boxCard(it, manual) {
  const st = it.st && STATES[it.st], led = st?.[2] || '';
  const v = it.k === 'file' ? viewOf(it.f) : '';
  const ico = it.k === 'file' ? (v === 'md' || v === 'pdf' ? 'doc' : v === 'image' ? 'img' : v === 'text' ? 'code' : 'file') : it.k === 'meet' ? 'meet' : it.k === 'gal' ? 'img' : it.k === 'mod' ? (WIN_ICO[MOD.types[it.type]?.box?.icon] ? MOD.types[it.type].box.icon : 'file') : it.k;
  let tile = winTile(ico, !!led || it.k === 'dec'); if (it.k === 'dec') tile = tile.replace('class="led"', 'class="led led-s"'); if (led) tile = tile.replace('class="led"', `class="led ${led}"`);
  const [tab, cls] = boxTabOf(it), key = boxWin(it);
  const hint = manual ? i18n.t('ui.cliquer_pour_louvrir_glisser_pour_la') : i18n.t('ui.glisser_hors_de_la_boite_pour');
  const open = manual && key === peekId; // in preview: same card, not a copy
  return `<div class="fcard${open ? ' is-peek' : ''}" data-box="${esc(key)}" tabindex="0" role="button" aria-label="${esc(it.t)} — ${hint}" title="${manual ? i18n.t('ui.cliquer_ouvrir_glisser_changer_de_place') : i18n.t('ui.glisser_hors_de_la_boite_pour_2')}">` +
    `<span class="fcard-tab${cls}">${esc(tab)}</span>${BOX_GRIP}${tile}<span class="fcard-t"><b>${esc(it.t)}</b><small>${esc(it.s || '')}</small></span>` +
    `<span class="fcard-h">${open ? ('<i class="fcard-open" title="' + i18n.t('ui.ouverte_en_apercu_epingler_deplacer_ou') + '">' + i18n.t('ui.apercu') + '</i>') : ''}${esc(manual ? dayMonth(it.end || it.at) : hhmm(new Date(it.end || it.at).toISOString()))}</span></div>`;
}
function boxAdd(it, auto) {
  const wid = boxWin(it);
  if (objs.has(wid) || boxHas(wid)) return false;
  const b = wins[BOX_ID]?.items ? wins[BOX_ID] : (wins[BOX_ID] = { type: 'box', items: [] });
  b.items.unshift(it); // most recent first
  if (b.items.length > BOX_MAX) b.items.length = BOX_MAX;
  openBoxWin(false, auto);
  return true;
}
function openBoxWin(restore, auto, fromId) {
  if (fromId && fromId !== BOX_ID) { // old "Reports arrived" pile (type pile): its reports move into the box
    const old = wins[fromId]; delete wins[fromId]; delete pos[fromId]; order = order.filter((o) => o !== fromId);
    const items = (old?.items || []).map((x) => (typeof x === 'string' ? { k: 'report', id: x, at: Date.now() } : x));
    wins[BOX_ID] = { type: 'box', items: [...(wins[BOX_ID]?.items || []), ...items], unseen: old?.unseen || wins[BOX_ID]?.unseen, min: old?.min || wins[BOX_ID]?.min };
  }
  const b = wins[BOX_ID];
  if (!b?.items?.length) { if (objs.has(BOX_ID)) closeWin(BOX_ID); else delete wins[BOX_ID]; return; }
  if (!objs.has(BOX_ID)) {
    wins[BOX_ID] = { ...b, type: 'box', unseen: b.unseen || undefined, min: b.min || undefined, away: undefined, back: undefined }; // fold, all kept; away / back: former absence rule, dropped
    const el = document.createElement('section');
    el.className = 'dev obj win fbox';
    el.setAttribute('aria-label', i18n.t('ui.boite_a_fiches'));
    el.innerHTML = '<div class="fbox-well" data-scroll><div class="fbox-cards"></div></div>' +
      '<div class="win-bar fbox-face"><div class="fbox-label"><b class="win-name"></b><span></span></div>' + MIN_BTN +
      ('<button type="button" class="key win-btn fbox-x" title="' + i18n.t('ui.vider_la_boite_les_fiches_restent') + '" aria-label="' + i18n.t('ui.vider_la_boite') + '">×</button></div>');
    world.appendChild(el);
    register(BOX_ID, el, boxPlace);
    winEnter(BOX_ID, restore, auto, false);
  } else save(); // card added to the placed box: it does not come to the front (wave only)
  arrived(BOX_ID, auto);
  queueMicrotask(renderBox); // restoration: after the whole script has been read (D)
}
// Box placement: next to the cards placed on their own (right, left or below), never over them nor over an input
// field or the console; in the view if possible, otherwise the nearest (the view follows it); with no card placed: the cascade
function boxPlace() {
  const H = 440, fiches = Object.keys(wins).filter((id) => wins[id].auto && objs.has(id)).map(rectOf);
  const fields = [...fieldZones(), ...WIN_KEEP.filter((id) => objs.has(id) && !wins[id]?.min).map(rectOf)];
  const [x0, y0] = winPlace(BOX_W, H), free = ([x, y]) => ![...fiches, ...fields].some((r) => cover(x, y, BOX_W, H, r));
  const vx = -V.x / V.z, vy = -V.y / V.z, vw = vp.clientWidth / V.z, vh = vp.clientHeight / V.z;
  const seen = ([x, y]) => x >= vx && y >= vy && x + BOX_W <= vx + vw && y + H <= vy + vh;
  const pref = fiches.flatMap((r) => [[r.x + r.w + 40, r.y], [r.x - BOX_W - 40, r.y], [r.x, r.y + r.h + 40]]).filter(free)
    .sort((a, b) => Math.hypot(a[0] - x0, a[1] - y0) - Math.hypot(b[0] - x0, b[1] - y0));
  const [x, y] = pref.find(seen) || pref[0] || [x0, y0];
  return [Math.round(x / 20) * 20, Math.round(y / 20) * 20];
}
// Sections: decisions first (--sig tab), then one divider per project; sections with a failure first, then
// the most recent; within a section, failures first. Divider can be folded (b.fold); beyond BOX_SEC cards,
// "+ n more" (b.all). Projects: order of the most recent card (items: most recent first).
function boxGroups(items) {
  const decs = items.filter((it) => it.k === 'dec'), by = new Map();
  for (const it of items) if (it.k !== 'dec') { const p = it.p || i18n.t('ui.autres'); if (!by.has(p)) by.set(p, []); by.get(p).push(it); }
  const secs = [...by].map(([p, list]) => ({ p, ko: list.filter(boxKo).length, list: [...list.filter(boxKo), ...list.filter((x) => !boxKo(x))] }));
  secs.sort((a, b) => (b.ko > 0) - (a.ko > 0));
  return [...(decs.length ? [{ p: BOX_TAB.dec, dec: true, ko: 0, list: decs }] : []), ...secs];
}
const BOX_CHEV = '<svg class="fsec-chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
function boxSecHtml(g, b) {
  const fold = (b.fold || []).includes(g.p), all = (b.all || []).includes(g.p), n = g.list.length;
  const cnt = (g.dec ? (i18n.many(n) ? i18n.t('ui.n_decisions_d', n) : i18n.t('ui.n_decision_d', n)) : (i18n.many(n) ? i18n.t('ui.n_fiches_d', n) : i18n.t('ui.n_fiche_d', n))) + (g.ko ? ` · <em>${i18n.many(g.ko) ? i18n.t('ui.n_echecs_d', g.ko) : i18n.t('ui.n_echec_d', g.ko)}</em>` : '');
  const shown = fold ? [] : all || n <= BOX_SEC ? g.list : g.list.slice(0, BOX_SEC - 1);
  return `<button type="button" class="fsec${g.dec ? ' sig' : ''}${fold ? ' fold' : ''}" data-sec="${esc(g.p)}" aria-expanded="${!fold}" title="${i18n.t('ui.la_section', fold ? i18n.t('ui.deplier') : i18n.t('ui.replier'))}">` +
    `<span class="fsec-tab">${esc(g.p)}</span><span class="fsec-n">${cnt}</span>${BOX_CHEV}</button>` +
    shown.map(boxCard).join('') +
    (shown.length < n && !fold ? `<button type="button" class="fsec-more" data-sec-all="${esc(g.p)}">${i18n.many(n - shown.length) ? i18n.t('ui.plus_n_autres_d', n - shown.length) : i18n.t('ui.plus_n_autre_d', n - shown.length)}</button>` : '');
}
function renderBox() {
  const b = wins[BOX_ID], el = objs.get(BOX_ID); if (!b?.items || !el || boxDrag) return;
  b.items.forEach(boxFill);
  const html = boxGroups(b.items).map((g) => boxSecHtml(g, b)).join('');
  if (el.boxSig !== html) { el.boxSig = html; domPatch(el.querySelector('.fbox-cards'), html); }
  const n = b.items.length, ts = b.items.map((it) => it.end || it.at).filter(Number.isFinite);
  const span = ts.length > 1 && Math.max(...ts) - Math.min(...ts) >= 60e3 ? ` · ${hhmm(new Date(Math.min(...ts)).toISOString())} → ${hhmm(new Date(Math.max(...ts)).toISOString())}` : '';
  el.querySelector('.fbox-label b').textContent = boxTitle(b.items);
  el.querySelector('.fbox-label span').textContent = (i18n.many(n) ? i18n.t('ui.n_fiches_d', n) : i18n.t('ui.n_fiche_d', n)) + span;
}
// Divider: fold / unfold the section; "+ n more": the whole section
world.addEventListener('click', (e) => {
  const sec = e.target.closest('.fbox [data-sec], .fbox [data-sec-all]'), b = wins[BOX_ID]; if (!sec || !b) return;
  const p = sec.dataset.sec ?? sec.dataset.secAll, key = sec.dataset.sec != null ? 'fold' : 'all', set = new Set(b[key] || []);
  if (set.has(p)) set.delete(p); else set.add(p);
  b[key] = [...set]; if (!b[key].length) delete b[key];
  renderBox(); save();
});
// Take a card out: removed from the box, full window opened at `at` (top-left corner, map coordinates) or
// to the right of the box; opened by the Director (no ripple, no edge glow). Empty box: closed.
function boxTake(key, at) {
  const b = wins[BOX_ID], it = b?.items?.find((x) => boxWin(x) === key); if (!it || modOff(it)) return;
  b.items = b.items.filter((x) => x !== it);
  const wid = boxWin(it);
  if (!objs.has(wid) && !isPhone() && it.k !== 'dec') { // decision: opens the "To decide" window, which keeps its place
    const r = objs.has(BOX_ID) ? rectOf(BOX_ID) : null, p = at || (r && [r.x + r.w + 40, r.y]);
    if (p) pos[wid] = p.map((v) => Math.round(v / 20) * 20);
    if (it.w) wins[wid] = { w: it.w, h: it.h }; // size it had before being filed
  }
  if (!b.items.length) closeWin(BOX_ID); else { renderBox(); save(); }
  boxOpenIt(it);
}
// Full window of a card (position already set in pos if wanted)
function boxOpenIt(it) {
  if (it.k === 'report') openReportWin(it.id); else if (it.k === 'task') openTaskWin(it.id);
  else if (it.k === 'meet') openMeetWin(it.id); else if (it.k === 'dec') openDecWin(it.id); else if (it.k === 'gal') openGalWin(it); else if (it.k === 'note') openNoteWin(it.id); else if (it.k === 'mindmap') MMUI.openCard(it.id); else if (it.k === 'mod') MOD.types[it.type].box.open(it.id); else openWin(it.f);
}
// Card header of an open window (to file it)
function boxItemOf(id) {
  const w = wins[id]; if (!w || !boxStorable(id)) return null;
  const it = id.startsWith('r:') ? boxItem('report', w.task) : id.startsWith('t:') ? boxItem('task', w.task) : id.startsWith('mt:') ? boxItem('meet', w.meeting)
    : id.startsWith(GAL_PFX) ? boxFill({ k: 'gal', id: w.msg, files: w.files, at: Date.now() })
    : id.startsWith(PI_PFX) ? boxFill({ k: 'note', id: w.note, at: Date.now() })
    : w.type === 'mindmap' ? boxFill({ k: 'mindmap', id: w.map, at: Date.now() })
    : boxMod(id) ? boxFill({ k: 'mod', type: w.type, id, at: Date.now() })
    : boxFill({ k: 'file', f: { task: w.task, n: w.n, name: w.name, ext: w.ext, kind: w.kind, inline: w.inline, machine: w.machine, path: w.path, rel: w.rel, doc: w.doc }, at: Date.now() });
  const name = objs.get(id)?.querySelector('.win-name')?.textContent;
  if (name && (!it.t || it.t === it.id)) it.t = name;
  if (w.w) { it.w = w.w; it.h = w.h; }
  return it;
}
// File a window (dragged onto a box): closed, its header joins the box (automatic: at the top, no
// ripple; Director box: at slot idx)
function boxStore(id, target = BOX_ID, idx = 0) {
  const it = boxItemOf(id); if (!it) return;
  if (id === peekId && mbWhere(id) === target) return closeWin(id); // preview put back in its box: simply closed
  const dup = target === BOX_ID ? boxHas(id) : mbWhere(id) === target;
  closeWin(id);
  if (dup) return boxDup(target, id); // already in this box: the window is filed, the card is not duplicated
  if (target !== BOX_ID) return mbPut(target, it, idx);
  const was = mbWhere(id); // only one box per card: leaves the Director box where it was
  if (boxAdd(it, false) && was) mbOp({ op: 'out', id: mbIdOf(was), key: id });
}
// Card already in the target box: nothing is added; discreet feedback (existing card blinks, banner)
function boxDup(target, key) {
  const el = objs.get(target), b = target === BOX_ID ? null : mbBox(mbIdOf(target));
  toast(b ? i18n.t('ui.deja_dans', b.name) : i18n.t('ui.deja_dans_la_boite'));
  const c = el?.querySelector(`.fcard[data-box="${CSS.escape(key)}"]`);
  if (c) { c.classList.remove('dup'); void c.offsetWidth; c.classList.add('dup'); c.scrollIntoView?.({ block: 'nearest' }); setTimeout(() => c.classList.remove('dup'), 1600); }
}
// Box (automatic or Director's) under screen point (cx, cy), the frontmost; except `skip`
function boxUnder(cx, cy, skip) {
  let best = null;
  for (const [id, el] of objs) {
    if ((id !== BOX_ID && !id.startsWith(MB_PFX)) || id === skip) continue;
    const r = el.getBoundingClientRect();
    if (cx >= r.left && cx <= r.right && cy >= r.top && cy <= r.bottom && (!best || order.indexOf(id) > order.indexOf(best))) best = id;
  }
  return best;
}
// Window dragged over a box: dotted outline on the box (Director box: line at the target slot), window
// faded; → {box, idx} if it is filed on release, otherwise null
function boxOver(id, cx, cy) {
  const el = id && objs.get(id), on = el && boxStorable(id) && !piEditing(id) ? boxUnder(cx, cy) : null; // post-it being edited: never filed
  for (const [k, b] of objs) if (k === BOX_ID || k.startsWith(MB_PFX)) b.classList.toggle('drop', k === on);
  el?.classList.toggle('to-box', !!on);
  const idx = on && on !== BOX_ID ? mbLine(on, cy) : mbLine(null);
  return on ? { box: on, idx } : null;
}
// Drag a card (mouse, pen, finger on PC; phone: by its grab points, within a Director box):
// outside any box = take out (window opened at the drop point); on a Director box = filed at the line's
// slot (same box: reordered); on the automatic box = filed at the top. Simple click: automatic box =
// reminder of the gesture; Director box = card opened, kept in the box.
world.addEventListener('pointerdown', (e) => {
  const c = e.target.closest('.fcard[data-box]'); if (!c) return;
  const from = c.closest('.fbox')?.dataset.obj; if (!from) return;
  const manual = from.startsWith(MB_PFX);
  if (isPhone() && !(manual && e.target.closest('.fcard-grip'))) return;
  if (e.pointerType === 'mouse' && e.button !== 0) return;
  e.stopPropagation(); e.preventDefault(); // neither box movement nor view movement
  const vr = vp.getBoundingClientRect(), r = c.getBoundingClientRect();
  const d = boxDrag = { key: c.dataset.box, from, px: e.clientX, py: e.clientY, dx: (e.clientX - r.left) / V.z, dy: (e.clientY - r.top) / V.z, ghost: null, to: from, idx: 0 };
  const at = (ev) => worldAt(ev.clientX - vr.left, ev.clientY - vr.top);
  try { c.setPointerCapture(e.pointerId); } catch (err) { /* already released */ }
  const move = (ev) => {
    if (!d.ghost) {
      if (Math.hypot(ev.clientX - d.px, ev.clientY - d.py) < 5) return;
      d.ghost = c.cloneNode(true); d.ghost.classList.add('ghost'); d.ghost.removeAttribute('data-box'); d.ghost.removeAttribute('tabindex');
      if (isPhone()) { d.ghost.style.width = r.width + 'px'; c.parentNode.appendChild(d.ghost); } else world.appendChild(d.ghost);
      c.classList.add('taken');
    }
    if (isPhone()) { // phone: inside the box only, the card follows the finger vertically
      const pr = d.ghost.offsetParent.getBoundingClientRect();
      d.ghost.style.left = '0px'; d.ghost.style.top = (ev.clientY - pr.top - d.dy * V.z) + 'px';
      d.to = from; d.idx = mbLine(from, ev.clientY, d.key);
      return;
    }
    const [wx, wy] = at(ev);
    d.ghost.style.left = (wx - d.dx) + 'px'; d.ghost.style.top = (wy - d.dy) + 'px';
    d.to = boxUnder(ev.clientX, ev.clientY);
    for (const [k, b] of objs) if (k === BOX_ID || k.startsWith(MB_PFX)) b.classList.toggle('drop', k === d.to && k !== from);
    d.idx = d.to && d.to !== BOX_ID ? mbLine(d.to, ev.clientY, d.key) : mbLine(null);
    d.ghost.classList.toggle('out', !d.to);
  };
  const up = (ev) => {
    c.removeEventListener('pointermove', move); c.removeEventListener('pointerup', up); c.removeEventListener('pointercancel', up);
    boxDrag = null; mbLine(null);
    for (const [k, b] of objs) if (k === BOX_ID || k.startsWith(MB_PFX)) b.classList.remove('drop');
    if (!d.ghost) {
      if (ev.type !== 'pointerup') return;
      if (manual) mbOpen(from, d.key, true); else toast(i18n.t('ui.glisse_la_fiche_hors_de_la'));
      return;
    }
    d.ghost.remove(); c.classList.remove('taken');
    const ok = ev.type === 'pointerup', [wx, wy] = at(ev), spot = [wx - d.dx, wy - d.dy];
    if (!ok || (d.to === from && !manual)) return renderBox();
    if (!d.to) { if (manual) mbTake(from, d.key, spot); else boxTake(d.key, spot); return; }
    const it = manual ? mbItemOf(from, d.key) : wins[BOX_ID]?.items?.find((x) => boxWin(x) === d.key);
    if (!it) return;
    if (d.to === BOX_ID) { if (boxAdd(it, false)) mbOp({ op: 'out', id: from.slice(MB_PFX.length), key: d.key }); return; }
    mbPut(d.to, it, d.idx);
  };
  c.addEventListener('pointermove', move); c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up);
}, true);
// Phone: touching a card takes it out (automatic box) or opens it (Director box); keyboard: Enter / Space
world.addEventListener('click', (e) => {
  const c = e.target.closest('.fcard[data-box]'), from = c?.closest('.fbox')?.dataset.obj;
  if (c && isPhone()) { if (from?.startsWith(MB_PFX)) mbOpen(from, c.dataset.box); else boxTake(c.dataset.box); return; }
  const x = e.target.closest('.fbox-x'); if (!x || x.closest('.fbox')?.dataset.obj !== BOX_ID) return;
  if (!x.classList.contains('arm')) { // two steps: "Vider ?" then empty
    x.classList.add('arm'); x.textContent = i18n.t('ui.vider'); clearTimeout(x._t);
    x._t = setTimeout(() => { x.classList.remove('arm'); x.textContent = '×'; }, 3000);
    return;
  }
  closeWin(BOX_ID);
});
world.addEventListener('keydown', (e) => {
  const c = e.target.closest?.('.fcard[data-box]'); if (!c) return;
  const from = c.closest('.fbox')?.dataset.obj;
  if (from?.startsWith(MB_PFX) && e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) { e.preventDefault(); mbStep(from, c.dataset.box, e.key === 'ArrowUp' ? -1 : 1); return; }
  if (e.key !== 'Enter' && e.key !== ' ') return;
  e.preventDefault();
  if (from?.startsWith(MB_PFX)) mbOpen(from, c.dataset.box); else boxTake(c.dataset.box);
});
// ---------- Director boxes ----------
// Created by hand (corner button, right-click without moving on the map, phone "Boxes" menu), named,
// shared by all PCs: /api/boxes (web/boxes.py), operations merged one by one server-side, like the pen.
// Object bx:<id>, wins {type:'mbox', box, min} (fold is per PC); position, name and cards come from the server.
// Display = server state + operations not yet confirmed (mbCompose). A card is in only one box.
const MB_PFX = 'bx:', MB_H = 300;
const mbSrvEmpty = { rev: -1, boxes: [] };
let mbSrv = mbSrvEmpty, mbPend = [], mbFlight = null, mbTimer = 0, mbGetting = false, mbView = [], mbLoaded = false;
const mbName = (v) => String(v || '').replace(/\s+/g, ' ').trim().slice(0, 60) || i18n.t('html.nouvelle_boite');
const mbBox = (bid) => mbView.find((b) => b.id === bid && !b.gone);
const mbIdOf = (id) => (id && id.startsWith(MB_PFX) ? id.slice(MB_PFX.length) : null);
// Same rule as boxes.Store._apply (the server is authoritative: its response replaces everything)
function mbApply(bs, op) {
  if (op.op === 'new') { if (!bs.some((x) => x.id === op.id)) bs.push({ id: op.id, name: mbName(op.name), x: op.x, y: op.y, at: new Date().toISOString(), items: [] }); return; }
  if (op.op === 'undel') { const g = bs.find((x) => x.id === op.id); if (g) delete g.gone; return; }
  const b = bs.find((x) => x.id === op.id && !x.gone); if (!b) return;
  if (op.op === 'name') b.name = mbName(op.name);
  else if (op.op === 'at') { b.x = op.x; b.y = op.y; }
  else if (op.op === 'del') b.gone = new Date().toISOString();
  else if (op.op === 'out') b.items = b.items.filter((x) => x.key !== op.key);
  else if (op.op === 'put') {
    const mine = b.items.find((x) => x.key === op.key);
    if (!mine && !op.it) return;
    for (const o of bs) if (o !== b) o.items = o.items.filter((x) => x.key !== op.key);
    if (mine) { mine.o = op.o; if (op.it) mine.it = op.it; } else b.items.push({ key: op.key, o: op.o, it: op.it, at: new Date().toISOString() });
  }
}
function mbCompose() {
  const bs = JSON.parse(JSON.stringify(mbSrv.boxes));
  for (const op of [...(mbFlight || []), ...mbPend]) mbApply(bs, op);
  mbView = bs;
  mbSync();
}
function mbOp(...ops) {
  mbPend.push(...ops); mbCompose();
  clearTimeout(mbTimer); mbTimer = setTimeout(mbSend, 120);
}
async function mbSend(keepalive) {
  if (mbFlight || !mbPend.length) return;
  clearTimeout(mbTimer); mbTimer = 0;
  const ops = mbPend; mbPend = []; mbFlight = ops;
  let retry = false;
  try {
    const r = await fetch('/api/boxes', { method: 'POST', keepalive: !!keepalive, headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ ops }) });
    const j = await r.json().catch(() => ({}));
    if (r.ok) { mbSrv = { rev: j.rev, boxes: j.boxes || [] }; mbLoaded = true; }
    else if (r.status >= 500 || r.status === 429) retry = true;
    else toast(i18n.t('ui.boites_err_d', j.error || i18n.t('ui.changement_refuse')));
  } catch (e) { retry = true; } // offline, session expired...: retry in 6 s
  mbFlight = null;
  if (retry) { mbPend = [...ops, ...mbPend]; mbTimer = setTimeout(mbSend, 6000); } else if (mbPend.length) mbSend();
  mbCompose();
}
async function mbFetch() {
  if (mbGetting || mbFlight) return;
  mbGetting = true;
  try {
    const r = await fetch('/api/boxes', { cache: 'no-store' });
    if (r.ok) { const j = await r.json(); if (!mbFlight && j.rev >= mbSrv.rev) { mbSrv = { rev: j.rev, boxes: j.boxes || [] }; mbLoaded = true; mbCompose(); } }
  } catch (e) { /* unreachable: re-read at the next boxes_rev */ } finally { mbGetting = false; }
}
// Called on every /api/state: another PC changed the boxes → re-read without reloading
function mbPoll() { if (D.boxes_rev != null && D.boxes_rev !== mbSrv.rev) mbFetch(); }
addEventListener('pagehide', () => mbSend(true));
// Map objects from mbView: created, placed (except during a drag), removed (deleted here or on another PC)
function mbSync() {
  mbDedup();
  const live = mbView.filter((b) => !b.gone), ids = new Set(live.map((b) => MB_PFX + b.id));
  for (const id of [...objs.keys()]) if (id.startsWith(MB_PFX) && !ids.has(id)) closeWin(id);
  if (mbLoaded) for (const [id, w] of Object.entries(wins)) if (w.type === 'mbox' && !ids.has(id)) { delete wins[id]; delete pos[id]; }
  for (const b of live) {
    const id = MB_PFX + b.id;
    if (!objs.has(id)) openMBox(b);
    else if (!(mode === 'move' && start?.id === id) && (pos[id]?.[0] !== b.x || pos[id]?.[1] !== b.y)) { pos[id] = [b.x, b.y]; placeObj(id); }
    renderMBox(id);
  }
  drawMini();
  if (isPhone()) phRender();
}
const mbItems = (b) => [...b.items].sort((a, c) => a.o - c.o);
// A card is either filed OR placed. Filed card opened here (click on the card,
// History, attachment...): temporary preview (peekId), outside the layout, replaced by the next one; kept (Pin,
// moved, resized) = taken out of the box. Any other window of a card filed in a Director box is closed
// here, the box is authoritative: filed on another PC while this tab had it open, rebuilt from a layout written by
// such a tab, or old "open and kept" window (kept mark from before 2026-12-08, migrated this way). Card of the
// automatic box filed in a Director box elsewhere: removed from the automatic one.
const mbFiche = (id) => /^(r|t|mt|f|u|d|n|m):/.test(id) || boxMod(id); // m: PC cards have no wins entry: never filed
const PEEK_PIN = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4h6l-1 6 3 3H7l3-3zM12 13v7"/></svg>';
// Window id that has just opened: filed card → preview (the previous preview is closed, its place reused)
function peekOn(id) {
  if (!mbLoaded || !mbFiche(id) || !wins[id] || !mbWhere(id) || id === peekId) return;
  const old = peekId && objs.has(peekId) ? peekId : null;
  if (old) { if (!isPhone()) { pos[id] = [...pos[old]]; placeObj(id); } closeWin(old, true); }
  peekId = id; peekOpening = null; delete wins[id].kept;
  const el = objs.get(id); el.classList.add('peek');
  const bar = el.querySelector('.win-bar') || el, name = bar.querySelector('.win-name');
  name?.insertAdjacentHTML('afterend', ('<span class="peek-badge" title="' + i18n.t('ui.apercu_temporaire_remplace_par_la_procha') + '">' + i18n.t('ui.apercu_2') + '</span>'));
  const pin = Object.assign(document.createElement('button'), { type: 'button', className: 'key win-btn peek-pin', title: i18n.t('ui.epingler_garder_sur_le_bureau_sort'), innerHTML: PEEK_PIN + ('<span>' + i18n.t('html.epingler') + '</span>') });
  pin.setAttribute('aria-label', i18n.t('ui.epingler_sur_le_bureau'));
  (bar.querySelector('.win-min') || bar.querySelector('.win-x'))?.before(pin);
  mbMark(id); peekLinkOn();
}
// Dotted line preview ↔ its card in the box (Director's choice A): SVG in #world (follows
// view pan and zoom), above the objects, no gesture (pointer-events: none); recomputed every frame while
// a preview is open (box or preview drag, list scroll), removed with it; nothing on phone
let peekFil = null, peekRaf = 0;
function peekLink() {
  peekRaf = 0;
  const el = peekId && objs.get(peekId), bx = peekId && mbWhere(peekId), box = bx && objs.get(bx);
  if (!el || !box || isPhone()) { peekFil?.remove(); peekFil = null; return; }
  peekRaf = requestAnimationFrame(peekLink);
  const W = world.getBoundingClientRect(), z = V.z, wx = (x) => (x - W.left) / z, wy = (y) => (y - W.top) / z;
  const card = box.querySelector(`.fcard[data-box="${CSS.escape(peekId)}"]`), well = box.querySelector('.fbox-well');
  const b = box.getBoundingClientRect(), p = el.getBoundingClientRect();
  let c = card && !box.classList.contains('min') ? card.getBoundingClientRect() : null;
  const wr = well?.getBoundingClientRect();
  const cy = c && wr ? clamp(c.top + c.height / 2, wr.top + 6, wr.bottom - 6) : b.top + b.height / 2; // card out of view: at the edge of the list
  const right = (p.left + p.right) / 2 >= (b.left + b.right) / 2; // preview to the right of the box (usual case) or to the left
  const x0 = wx(c ? (right ? c.right - 6 : c.left + 6) : (right ? b.right : b.left)), y0 = wy(cy);
  const x1 = wx(right ? p.left - 5 : p.right + 5), y1 = wy(p.top) + 34, mx = (x0 + x1) / 2;
  const d = `M${x0.toFixed(1)} ${y0.toFixed(1)} C${mx.toFixed(1)} ${y0.toFixed(1)} ${mx.toFixed(1)} ${y1.toFixed(1)} ${x1.toFixed(1)} ${y1.toFixed(1)}`;
  if (!peekFil) {
    peekFil = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    peekFil.setAttribute('class', 'peek-fil'); peekFil.setAttribute('aria-hidden', 'true');
    peekFil.innerHTML = '<path/><circle r="5"/><circle r="5"/>';
    world.appendChild(peekFil);
  }
  if (peekFil.dataset.d === d) return;
  peekFil.dataset.d = d;
  const [path, c0, c1] = peekFil.children;
  path.setAttribute('d', d);
  c0.setAttribute('cx', x0); c0.setAttribute('cy', y0); c1.setAttribute('cx', x1); c1.setAttribute('cy', y1);
}
const peekLinkOn = () => { if (!peekRaf) peekRaf = requestAnimationFrame(peekLink); };
// Keep the preview: normal window (in the layout), card taken out of its box
function peekKeep(id) {
  if (id !== peekId) return;
  const b = mbWhere(id);
  peekId = null; peekHov = null;
  const el = objs.get(id);
  el?.classList.remove('peek'); el?.querySelector('.peek-badge')?.remove(); el?.querySelector('.peek-pin')?.remove();
  if (b) mbOp({ op: 'out', id: mbIdOf(b), key: id }); else mbMark(id);
  save();
  if (isPhone()) phRender(true);
}
// Preview opened by a mouse click (PC): closed when the mouse leaves the box card, unless it heads toward
// the preview (distance to the window decreases: delay restarted) or is on it; pause or moving away PEEK_GRACE ms = closed.
// Pointer in the preview: it stays (read, Pin, drag the bar = kept); leaving it = same rule.
let peekT = 0, peekD = Infinity;
const PEEK_GRACE = 450;
function peekGone() {
  peekT = 0; peekD = Infinity;
  if (peekId && (peekId === fullId || modBusy(peekId))) return; // live screen: the frame hides the pointer from the page, closed by hand
  if (peekId && peekHov === peekId && !mode && !document.querySelector('.win.sizing')) closeWin(peekId);
}
function peekWatch(x, y, t) {
  if (!peekId || peekHov !== peekId || peekId === fullId || isPhone() || mode || !objs.has(peekId)) return;
  const k = CSS.escape(peekId);
  if (t?.closest?.(`[data-obj="${k}"], .fcard[data-box="${k}"]`)) { clearTimeout(peekT); peekT = 0; peekD = Infinity; return; }
  const r = objs.get(peekId).getBoundingClientRect();
  const d = x == null ? Infinity : Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom));
  if (!peekT || d < peekD - 1) { clearTimeout(peekT); peekT = setTimeout(peekGone, PEEK_GRACE); }
  peekD = d;
}
document.addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') peekWatch(e.clientX, e.clientY, e.target); }, { passive: true });
document.documentElement.addEventListener('mouseleave', () => peekWatch(null, null, null));
world.addEventListener('click', (e) => { const p = e.target.closest('.peek-pin'); if (p) peekKeep(p.closest('[data-obj]').dataset.obj); });
// Hidden tab (the other PC): fixed in memory without sending anything — its layout, left in the state of its
// load, would overwrite that of the PC where the Director is working; it goes out with its next real change.
function mbDedup() {
  if (!mbLoaded) return;
  let n = 0;
  for (const [id, w] of Object.entries(wins)) {
    if (!mbFiche(id)) continue;
    const inBox = !!mbWhere(id);
    if (id === peekId) { if (!inBox) { closeWin(id, true); } continue; } // taken out of its box elsewhere: the preview closes
    if (inBox) { closeWin(id, true); n++; } else if (w.kept) { delete w.kept; n++; }
  }
  if (n && !document.hidden) save();
  boxPrune((it) => !!mbWhere(boxWin(it)));
}
function openMBox(b) {
  const id = MB_PFX + b.id;
  wins[id] = { min: wins[id]?.min || undefined, type: 'mbox', box: b.id };
  const el = document.createElement('section');
  el.className = 'dev obj win fbox mbox';
  el.innerHTML = '<div class="fbox-well" data-scroll><div class="fbox-cards"></div><i class="mbox-line" hidden></i></div>' +
    ('<div class="win-bar fbox-face"><div class="fbox-label" title="' + i18n.t('ui.double_clic_renommer') + '"><b class="win-name"></b><span></span></div>') + MIN_BTN +
    ('<button type="button" class="key win-btn fbox-x mbox-del" title="' + i18n.t('ui.supprimer_la_boite') + '" aria-label="' + i18n.t('ui.supprimer_la_boite_2') + '">') +
    '<span class="mbox-x">×</span><svg class="mbox-bin" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg></button></div>';
  world.appendChild(el);
  pos[id] = [b.x, b.y];
  register(id, el, pos[id]);
  save();
}
function renderMBox(id) {
  const el = objs.get(id), b = mbBox(mbIdOf(id)); if (!el || !b || boxDrag) return;
  const items = mbItems(b).map((x) => boxFill({ ...x.it }));
  const html = items.length ? items.map((it) => boxCard(it, true)).join('')
    : ('<div class="mbox-empty">' + i18n.t('ui.glisse_une_fiche_ici') + '<small>' + i18n.t('ui.fenetre_ou_fiche_dune_autre_boite') + '</small></div>');
  if (el.boxSig !== html) { el.boxSig = html; domPatch(el.querySelector('.fbox-cards'), html); }
  el.setAttribute('aria-label', i18n.t('ui.boite_nom_d', b.name));
  if (!el.querySelector('.fbox-label input') && !el.classList.contains('asking')) {
    el.querySelector('.fbox-label b').textContent = b.name;
    el.querySelector('.fbox-label span').textContent = items.length ? (i18n.many(items.length) ? i18n.t('ui.n_fiches_d', items.length) : i18n.t('ui.n_fiche_d', items.length)) + (' ' + i18n.t('ui.ordre_a_la_main')) : i18n.t('ui.vide_d');
  }
}
// Order key for slot idx (cards sorted, without `skip`): between its neighbours; too close → renumbered
function mbOrder(bid, idx, skip) {
  const b = mbBox(bid), list = b ? mbItems(b).filter((x) => x.key !== skip) : [];
  idx = clamp(idx, 0, list.length);
  const a = list[idx - 1]?.o, c = list[idx]?.o;
  if (a == null && c == null) return { o: 0, renum: [] };
  if (a == null) return { o: c - 1, renum: [] };
  if (c == null) return { o: a + 1, renum: [] };
  if (c - a > 1e-6) return { o: (a + c) / 2, renum: [] };
  // renumbering: idx, idx + 1... shifted by one
  const renum = list.map((x, k) => ({ op: 'put', id: bid, key: x.key, o: k < idx ? k : k + 1, it: x.it }));
  return { o: idx, renum };
}
// File a card header into the Director box `target` (object id bx:...) at slot idx; removed from the automatic
// box (only one box per card); file: copied to the homelab by the server
function mbPut(target, it, idx) {
  const bid = mbIdOf(target), key = boxWin(it); if (!bid || !mbBox(bid)) return;
  const { o, renum } = mbOrder(bid, idx, key);
  const clean = { ...it };
  mbOp(...renum, { op: 'put', id: bid, key, o, it: clean });
  boxPrune((x) => boxWin(x) === key);
}
function mbItemOf(from, key) { const x = mbBox(mbIdOf(from))?.items.find((y) => y.key === key); return x ? { ...x.it } : null; }
// Open a card from a Director box: temporary preview (peekOn, via arrived), in place of the previous preview,
// otherwise to the right of the box; phone: preview panel, closed on return
// hover (mouse click on the card, PC): the preview follows the hover (peekHov, peekWatch); 2nd click on the same card = closed
function mbOpen(from, key, hover) {
  const it = mbItemOf(from, key); if (!it || modOff(it)) return;
  if (objs.has(key)) { if (isPhone()) phOpen(key); else if (key === peekId) closeWin(key); else refocus(key); return; }
  peekHov = hover && !isPhone() ? key : null; peekOpening = isPhone() ? null : key; // the preview does not move the view
  if (!isPhone() && objs.has(from)) {
    const r = rectOf(from);
    pos[key] = peekId && objs.has(peekId) ? [...pos[peekId]] : [Math.round((r.x + r.w + 40) / 20) * 20, Math.round(r.y / 20) * 20];
    if (it.w) wins[key] = { w: it.w, h: it.h };
  }
  boxOpenIt(it);
}
// Take a card out (dragged out of the box): removed, opened at the drop point
function mbTake(from, key, at) {
  const it = mbItemOf(from, key); if (!it || modOff(it)) return;
  mbOp({ op: 'out', id: mbIdOf(from), key });
  if (!objs.has(key) && at) { pos[key] = at.map((v) => Math.round(v / 20) * 20); if (it.w) wins[key] = { w: it.w, h: it.h }; }
  if (objs.has(key)) refocus(key); else boxOpenIt(it);
}
// Alt + ↑ / ↓: one slot up / down, focus follows the card
function mbStep(from, key, dir) {
  const b = mbBox(mbIdOf(from)); if (!b) return;
  const list = mbItems(b), k = list.findIndex((x) => x.key === key), to = k + dir;
  if (k < 0 || to < 0 || to >= list.length) return;
  mbPut(from, { ...list[k].it }, to);
  objs.get(from)?.querySelector(`.fcard[data-box="${CSS.escape(key)}"]`)?.focus();
}
// Insertion line in the Director box `id` at screen point cy (without card `skip`) → slot; mbLine(null): cleared
function mbLine(id, cy, skip) {
  for (const l of world.querySelectorAll('.mbox-line:not([hidden])')) if (!id || l.closest('.fbox')?.dataset.obj !== id) l.hidden = true;
  if (!id) return 0;
  const el = objs.get(id), line = el?.querySelector('.mbox-line'); if (!line) return 0;
  const cards = [...el.querySelectorAll('.fcard[data-box]')].filter((c) => c.dataset.box !== skip);
  let idx = cards.findIndex((c) => { const r = c.getBoundingClientRect(); return cy < r.top + r.height / 2; });
  if (idx < 0) idx = cards.length;
  const well = el.querySelector('.fbox-cards'), z = el.getBoundingClientRect().width / el.offsetWidth || 1;
  const wr = well.getBoundingClientRect(), ref = cards[idx] || cards[idx - 1];
  const y = !ref ? 0 : (cards[idx] ? ref.getBoundingClientRect().top - 7 * z : ref.getBoundingClientRect().bottom + 4 * z) - wr.top;
  line.style.top = (well.offsetTop + y / z) + 'px';
  line.hidden = false;
  return idx;
}
// Create: box at map point (x, y) = its top-left corner, name to type right away
function mbNew(x, y) {
  const bid = 'b' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  mbOp({ op: 'new', id: bid, name: i18n.t('html.nouvelle_boite'), x: Math.round(x / 20) * 20, y: Math.round(y / 20) * 20 });
  const id = MB_PFX + bid;
  if (isPhone()) phOpen(id); else { toFront(id); if (!isVisible(id)) centerOn(id); }
  mbRename(id, true);
  return id;
}
// Corner button (and phone): at the centre of the view, or the nearest free spot (never on the console or a field)
function mbNewAtView() {
  const [cx, cy] = worldAt(vp.clientWidth / 2, vp.clientHeight / 2);
  return mbNew(...(isPhone() ? [cx - BOX_W / 2, cy - MB_H / 2] : spotNear(BOX_W, MB_H, cx - BOX_W / 2, cy - MB_H / 2, 40)));
}
// Name: field on the label; Enter keeps, Esc cancels (new box: keeps "Nouvelle boîte")
function mbRename(id, fresh) {
  const el = objs.get(id), b = mbBox(mbIdOf(id)), lab = el?.querySelector('.fbox-label'); if (!lab || !b || lab.querySelector('input')) return;
  const inp = Object.assign(document.createElement('input'), { className: 'mbox-name', value: fresh ? '' : b.name, placeholder: i18n.t('html.nouvelle_boite'), maxLength: 60 });
  inp.setAttribute('aria-label', i18n.t('ui.nom_de_la_boite')); inp.setAttribute('autocomplete', 'off');
  const hint = Object.assign(document.createElement('small'), { className: 'mbox-hint', textContent: i18n.t('ui.entree_garder_echap_annuler') });
  lab.querySelector('b').hidden = true; lab.querySelector('span').hidden = true;
  lab.append(inp, hint);
  let done = false;
  const end = (keep) => {
    if (done) return; done = true;
    const v = inp.value.trim();
    inp.remove(); hint.remove(); lab.querySelector('b').hidden = false; lab.querySelector('span').hidden = false;
    if (keep && v && mbName(v) !== b.name) mbOp({ op: 'name', id: b.id, name: mbName(v) }); else renderMBox(id);
  };
  inp.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); end(true); } else if (e.key === 'Escape') { e.preventDefault(); end(false); } });
  inp.addEventListener('blur', () => end(true));
  inp.focus({ preventScroll: true }); inp.select();
}
// Double-click on the label (phone: touch): rename, before the framing of the double-click on a card
vp.addEventListener('dblclick', (e) => { // element under the pointer: after a drag (capture), the dblclick targets #vp
  const lab = (document.elementFromPoint(e.clientX, e.clientY) || e.target).closest?.('.mbox .fbox-label'); if (!lab || isPhone()) return;
  e.stopPropagation(); e.preventDefault(); mbRename(lab.closest('.fbox').dataset.obj);
}, true);
world.addEventListener('click', (e) => {
  const lab = e.target.closest('.mbox .fbox-label');
  if (lab && isPhone() && !lab.querySelector('input')) { mbRename(lab.closest('.fbox').dataset.obj); return; }
  const del = e.target.closest('.mbox-del'); if (!del) return;
  mbAsk(del.closest('.fbox').dataset.obj);
});
// Delete: empty box = right away (no confirmation, no undo); otherwise confirmation on the front with three
// choices: Keep / Drop on the desk (default, safest) / Delete all
function mbAsk(id) {
  const el = objs.get(id), b = mbBox(mbIdOf(id)); if (!el || !b || el.classList.contains('asking')) return;
  if (!b.items.length) { mbDelete(id); return; }
  const n = b.items.length, face = el.querySelector('.fbox-face'), many = i18n.many(n);
  const ask = document.createElement('div');
  ask.className = 'mbox-ask'; ask.setAttribute('role', 'alertdialog'); ask.setAttribute('aria-label', i18n.t('ui.supprimer_la_boite_2'));
  ask.innerHTML = `<b>${i18n.t('ui.supprimer_4', esc(b.name))}</b><small>${many ? i18n.t('ui.mbox_ask_many_d', n) : i18n.t('ui.mbox_ask_one_d')}</small>` +
    ('<span><button type="button" class="key" data-mb="keep">' + i18n.t('ui.garder') + '</button><button type="button" class="key hot" data-mb="drop">' + i18n.t('ui.deposer_sur_le_bureau') + '</button><button type="button" class="key mbox-kill" data-mb="kill">' + i18n.t('ui.tout_supprimer') + '</button></span>');
  el.classList.add('asking'); face.appendChild(ask);
  const close = () => { ask.remove(); el.classList.remove('asking'); renderMBox(id); };
  ask.addEventListener('click', (e) => {
    const a = e.target.closest('[data-mb]')?.dataset.mb; if (!a) return;
    e.stopPropagation(); close();
    if (a === 'drop') mbDrop(id); else if (a === 'kill') mbDelete(id);
  });
  ask.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } });
  ask.querySelector('[data-mb="drop"]').focus({ preventScroll: true });
}
// Drop on the desk: the cards form a small pile in place of the box (slight random position offset, no rotation,
// each stays a little visible under the others), then the box is
// deleted. The pile avoids input fields (spotNear, for the largest card + margin). Phone: cards filed
// in the automatic box.
function mbDrop(id) {
  const b = mbBox(mbIdOf(id)); if (!b) return;
  const items = [...b.items].sort((x, y) => (x.o ?? 0) - (y.o ?? 0)).map((x) => ({ key: x.key, it: { ...x.it } }));
  mbOp(...items.map((x) => ({ op: 'out', id: b.id, key: x.key })));
  if (isPhone()) { for (const x of items) boxAdd(x.it, false); }
  else {
    const r = objs.has(id) ? rectOf(id) : { x: 100, y: 100, w: 400, h: 300 }, rnd = (m) => (Math.random() * 2 - 1) * m;
    const W = Math.max(...items.map((x) => x.it.w || 520)) + 60, H = Math.max(...items.map((x) => x.it.h || 420)) + 60;
    const [ax, ay] = spotNear(W, H, r.x, r.y, 40, { pref: [[r.x, r.y]] });
    items.forEach(({ key, it }) => {
      if (objs.has(key)) return;
      pos[key] = [Math.round(ax + 30 + rnd(26)), Math.round(ay + 30 + rnd(26))];
      if (it.w) wins[key] = { w: it.w, h: it.h };
      boxOpenIt(it);
    });
  }
  mbDelete(id);
}
function mbDelete(id) {
  const b = mbBox(mbIdOf(id)); if (!b) return;
  if (isPhone() && phStack.at(-1) === id) phBack();
  mbOp({ op: 'del', id: b.id });
}
// Director boxes for menus (phone, File in...): most recent first
const mbList = () => mbView.filter((b) => !b.gone).sort((a, c) => String(c.at).localeCompare(String(a.at)));
// Director box that contains card `key` (object id), or null
const mbWhere = (key) => { const b = mbView.find((x) => !x.gone && x.items.some((y) => y.key === key)); return b ? MB_PFX + b.id : null; };

// Map menu: right-click without moving (pen threshold: 3 px) → "Nouvelle boîte ici", "Tout voir"
const floorMenu = document.createElement('div');
floorMenu.className = 'hud floor-menu'; floorMenu.hidden = true; floorMenu.setAttribute('role', 'menu');
floorMenu.innerHTML = `<button type="button" role="menuitem" data-fm="box">${BOX_NEW_ICO}<span>${i18n.t('ui.nouvelle_boite_ici')}<small>${i18n.t('ui.nommee_tout_de_suite')}</small></span></button>` +
  `<button type="button" role="menuitem" data-fm="note"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.note}</svg><span>${i18n.t('ui.pi_nouveau_menu')}<small>${i18n.t('ui.pi_nouveau_menu_aide')}</small></span></button>` +
  `<button type="button" role="menuitem" data-fm="mm" hidden><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.mm}</svg><span>${i18n.t('ui.mm_nouvelle_menu')}<small>${i18n.t('ui.mm_nouvelle_aide')}</small></span></button><div class="fm-mm" hidden></div>` +
  `<button type="button" role="menuitem" data-fm="pis"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.note}</svg><span>${i18n.t('ui.pi_liste')}<small></small></span></button>` +
  ('<button type="button" role="menuitem" data-fm="fit"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg><span>' + i18n.t('html.tout_voir') + '<small>' + i18n.t('ui.double_clic_sur_le_sol') + '</small></span></button>');
vp.appendChild(floorMenu);
function floorMenuOpen(cx, cy) {
  const vr = vp.getBoundingClientRect(), k = uiK();
  floorMenu.dataset.at = JSON.stringify(worldAt(cx - vr.left, cy - vr.top));
  const np = piLive().length; // post-its list: count of live notes
  setText(floorMenu.querySelector('[data-fm=pis] small'), np ? (i18n.many(np) ? i18n.t('ui.pi_n_notes', np) : i18n.t('ui.pi_n_note', np)) : i18n.t('ui.pi_aucun'));
  const mmOn = D?.mindmaps_rev != null, shut = mmOn ? MMUI.closedMaps() : []; // mind maps: new, and the closed ones to reopen
  floorMenu.querySelector('[data-fm=mm]').hidden = !mmOn;
  const fmm = floorMenu.querySelector('.fm-mm'); fmm.hidden = !shut.length;
  fmm.innerHTML = shut.map((m) => `<button type="button" role="menuitem" data-fm="mm:${esc(m.id)}"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.mm}</svg><span>${esc(i18n.t('ui.mm_rouvrir_menu', MMUI.titleOf(m)))}<small>${esc(MMUI.ideas(m.count))}</small></span></button>`).join('');
  floorMenu.hidden = false;
  const w = floorMenu.offsetWidth * k, h = floorMenu.offsetHeight * k;
  floorMenu.style.left = clamp(cx - vr.left + 6, 8, vr.width - w - 8) / k + 'px';
  floorMenu.style.top = clamp(cy - vr.top + 6, 8, vr.height - h - 8) / k + 'px';
  floorMenu.querySelector('button').focus({ preventScroll: true });
}
const floorMenuClose = () => { floorMenu.hidden = true; };
floorMenu.addEventListener('click', (e) => {
  const a = e.target.closest('[data-fm]')?.dataset.fm; if (!a) return;
  const [x, y] = JSON.parse(floorMenu.dataset.at || '[0,0]');
  floorMenuClose();
  if (a === 'box') mbNew(x, y); else if (a === 'note') piNew(x, y); else if (a === 'pis') openPisWin();
  else if (a === 'mm') MMUI.create(x, y); else if (a.startsWith('mm:')) MMUI.openCard(a.slice(3), false, false, [Math.round(x / 20) * 20, Math.round(y / 20) * 20]); else fit(bounds(), 1);
});
for (const ev of ['pointerdown', 'wheel']) document.addEventListener(ev, (e) => { if (!floorMenu.hidden && !e.target.closest?.('.floor-menu')) floorMenuClose(); }, { capture: true, passive: true });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !floorMenu.hidden) { floorMenuClose(); e.stopPropagation(); } }, true);
$('#box-new').addEventListener('click', () => mbNewAtView());
// Card taken in hand (click, drag, scroll in the window): no longer counts toward the box threshold
for (const ev of ['pointerdown', 'wheel']) {
  world.addEventListener(ev, (e) => {
    const id = e.target.closest?.('[data-obj]')?.dataset.obj;
    if (id && wins[id]?.auto) { delete wins[id].auto; save(); }
  }, { capture: true, passive: true });
}
// ---------- TO DECIDE: one window in two panes (docs/registry-desk.md) ----------
// Singleton AD_ID (wins type 'decide'): on the left the chantiers (registry items sharing `chantier`) then the decisions
// alone (worker questions included); on the right the selected chantier (one block per decision, sent in one message)
// or the decision alone (cardHtml → decision-view.js). Opened by itself when a decision is ready (dec.seen, shared between PCs),
// without taking the view nor the focus; closing or folding is not answering ("Pending (n)" list in the header).
// Box cards keep the key d:<key> (absent Director, Director boxes); taken out, they open this window at that key.
// Slate tray around the "To decide" window (.ad-tray, docs/registry-desk.md#slate-tray): AD_RIM = its width on the sides
// and bottom, then on top (engraved name); counted in the automatic placement (adPlace) so it stays off fields and screen edges
const AD_RIM = [14, 42];
const adPlace = (w, h) => { const [x, y] = winPlace(w + 2 * AD_RIM[0], h + AD_RIM[0] + AD_RIM[1]); return [x + AD_RIM[0], y + AD_RIM[1]]; };
const AD_W = 1240, AD_H = 780, DEC_DONE_MS = 1600, DEC_EMPTY_MS = 8000, DEC_SENT_TTL = 2 * 3600e3;
const decId = (key) => 'd:' + key; // key of a decision's box card (no window of its own any more)
const adPick = new Map();  // decision key → answer chosen in a chantier block (default: the recommendation)
const adSkip = new Set();  // decision keys unticked in a chantier block (left pending)
const adOther = new Map(); // decision key → free answer typed in a chantier block ("Other…")
// Answers on their way to the Producer (decision keys): out of "To decide" as soon as sent, back if the send fails
// (decLeave / decBack); once sent, dec.sent and the server mark take over (no flicker until the registry closes them)
const decSending = new Set();
let decLeftAt = -1e9; // last departure (dblSend)
const AD_OTHER = '@other@'; // choice "Other…" of a block (an answer text never takes this form)
// Stray layout entries of a box card taken out (mbOpen / boxTake prepare a place for its key): no window d:<key> any more
function decStray(key) { const id = decId(key); if (!objs.has(id)) { delete wins[id]; delete pos[id]; order = order.filter((o) => o !== id); } }
// Decisions shown: not answered (server mark or this desk's own)
const adItems = () => decItems().filter((c) => !decSent(c.key));
const chTitle = (c) => c.chT || c.ch;
// { chantiers: [{id: 'c:<key>', ch, title, items}], singles: [cards] }; a chantier keeps the order of its oldest decision
function adGroups(items = adItems()) {
  const by = new Map(), singles = [];
  for (const c of items) {
    if (!c.ch) { singles.push(c); continue; }
    if (!by.has(c.ch)) by.set(c.ch, { id: 'c:' + c.ch, ch: c.ch, title: chTitle(c), items: [] });
    by.get(c.ch).items.push(c);
  }
  return { chantiers: [...by.values()], singles };
}
// Selection target of a decision key: its chantier if it has one
function adTarget(key) { const c = decItems().find((x) => x.key === key); return c?.ch ? 'c:' + c.ch : key; }
const adIds = (g) => [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)];
function adSel(g = adGroups()) {
  const sel = wins[AD_ID]?.sel, ids = [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)];
  if (ids.includes(sel)) return sel;
  // worker question taken over in the registry (same task): the selection follows it (renderAd runs before autoDecs)
  return adHeir(sel) || ids[0] || null;
}
function adHeir(sel) { const to = typeof sel === 'string' && sel.startsWith('t:') && decItems().find((c) => c.task && 't:' + c.task === sel); return to && !decSent(to.key) ? adTarget(to.key) : null; }
function openDecWin(key, restore, auto) {
  if (key) decStray(key);
  if (isPhone()) { if (!auto) { phOpen('questions'); if (key) phDecide(adTarget(key)); } return; }
  const to = key ? adTarget(key) : null;
  if (objs.has(AD_ID)) {
    const w = wins[AD_ID], g = adGroups(), valid = [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)].includes(w.sel);
    if (to && (!auto || !valid)) { w.sel = to; ad.sig = ''; clearTimeout(ad.done?.timer); ad.done = null; save(); }
    if (key) boxPrune((it) => it.k === 'dec' && it.id === key); // opened here: no longer in the box
    if (auto) { if (!w.min) { w.unseen = true; ad.el.classList.add('unseen'); focusGuard(AD_ID); toFront(AD_ID); save(); wave(AD_ID); } } else refocus(AD_ID);
    renderAd();
    return;
  }
  const old = wins[AD_ID], w = memoSize(AD_ID, 'w', AD_W), h = memoSize(AD_ID, 'h', AD_H);
  wins[AD_ID] = { type: 'decide', w, h, sel: to || old?.sel || undefined, min: old?.min || undefined, unseen: old?.unseen || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win adwin ad-tray';
  el.setAttribute('aria-label', i18n.t('html.a_decider'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  // .ad-rim: transparent hit area under the slate tray (box-shadow is not clickable): grabbing the tray moves the window
  el.innerHTML = `<div class="ad-rim" aria-hidden="true"></div><div class="win-bar ad-band"><div class="eng ad-eng" aria-hidden="true">${i18n.t('html.a_decider')}</div>${winTile('dec')}
    <div class="win-t"><div class="lbl ad-kind">${i18n.t('html.a_decider')}</div><div class="win-name">${i18n.t('ui.ad_titre')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_d')}" title="${i18n.t('ui.fermer_reste_en_attente_en_attente')}">×</button></div>
    <div class="ad-body"><nav class="ad-list" data-scroll aria-label="${i18n.t('html.a_decider')}"></nav><div class="ad-pane dwin-body" data-scroll></div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  ad.el = el; ad.sig = ''; ad.lsig = ''; ad.done = null;
  register(AD_ID, el, () => (restore ? null : memoPlace(AD_ID, w, h)) || adPlace(w, h));
  winEnter(AD_ID, restore, auto, false);
  arrived(AD_ID, auto, restore);
  if (key) boxPrune((it) => it.k === 'dec' && it.id === key);
  queueMicrotask(() => { if (D) renderAd(); }); // restoration: D declared further below
}
// Row of the left list: chantier (title, "n decisions · age", count) or decision alone (title, origin · age)
// sub: HTML (adMeta)
function adRowHtml(id, title, sub, n, on) {
  return `<button type="button" class="ad-row${on ? ' on' : ''}" data-ad-sel="${esc(id)}" aria-current="${on}"><span class="ad-row-t"><b>${esc(title)}</b><small>${sub}</small></span>${n ? `<span class="ad-row-n">${n}</span>` : ''}</button>`;
}
const nDec = (n) => (i18n.many(n) ? i18n.t('ui.n_decisions_d', n) : i18n.t('ui.n_decision_d', n));
const oldestAge = (cs) => { const c = [...cs].sort((a, b) => (b.days ?? -1) - (a.days ?? -1))[0]; return c?.age || ''; };
// Ages of "To decide" (task questions: seconds, then minutes) in their own span: renderAd compares the HTML without
// them and only updates their text, so the list and the pane (pictures, open details, radios) are not rebuilt every reading
const adAge = (a) => (a ? `<span class="ad-age">${esc(a)}</span>` : '');
// Meta line: text parts escaped, { age } parts in an adAge span, empty ones dropped
const adMeta = (...parts) => parts.filter((x) => x && (typeof x === 'string' || x.age)).map((x) => (typeof x === 'string' ? esc(x) : adAge(x.age))).join(' · ');
const AD_AGE_RE = /<span class="ad-age">([^<]*)<\/span>/g;
const unesc = (h) => { const t = document.createElement('textarea'); t.innerHTML = h; return t.value; };
// Writes el.innerHTML only if the HTML without the ages changed (key kept in st[k]); otherwise updates the ages in place
function adPatch(el, html, st, k) {
  const key = html.replace(AD_AGE_RE, '');
  if (key !== st[k]) { st[k] = key; domPatch(el, html); return true; }
  const ages = [...html.matchAll(AD_AGE_RE)].map((m) => unesc(m[1])), spans = el.querySelectorAll('span.ad-age');
  ages.forEach((a, i) => setText(spans[i], a));
  return false;
}
function adListHtml(g, sel) {
  return (g.chantiers.length ? `<div class="lbl ad-sec">${i18n.t('ui.ad_chantiers')}</div>` + g.chantiers.map((x) => adRowHtml(x.id, x.title, adMeta(nDec(x.items.length), { age: oldestAge(x.items) }), x.items.length, x.id === sel)).join('') : '') +
    (g.singles.length ? `<div class="lbl ad-sec">${i18n.t('ui.ad_seules')}</div>` + g.singles.map((c) => adRowHtml(c.key, c.title, adMeta(c.meta, { age: c.age }), 0, c.key === sel)).join('') : '') ||
    `<div class="win-msg">${i18n.t('ui.rien_a_decider')}</div>`;
}
// Answer of a chantier block: ticked and an answer chosen (option, recommendation or free text)
function adRecAns(c) { const s = c.secs[0], o = s.opts.find((x) => x.rec); return o ? ansOf(o) : !s.opts.length && s.reco ? i18n.t('ui.je_suis_ta_recommandation_ze') : ''; }
// Choice of a block; one that is no longer among the answers (question rewritten since, choice of a former load) is not one
function adPicked(c) {
  const p = adPick.get(c.key), s = c.secs[0];
  return p === AD_OTHER || p === '' || s.opts.some((o) => ansOf(o) === p) || (p && !s.opts.length && s.reco) ? p : adRecAns(c);
}
function adAns(c) {
  const p = adPicked(c);
  return p === AD_OTHER ? (adOther.get(c.key) || '').trim() : p;
}
const adOn = (c) => !adSkip.has(c.key) && !!adAns(c);
const loopImg = (id, i) => `/api/loop/image?id=${encodeURIComponent(id)}&i=${i}`; // picture of an option of the registry
// Block of a decision in the chantier pane: tick, question, options as radios (recommended preselected) or pictures,
// "Other…" with a free answer, details (task window)
// scope: 'w' window, 'p' phone list — radio names unique per container (one document = one radio group per name:
// the hidden #questions list would otherwise uncheck the window's preselected option)
function adBlockHtml(c, scope = 'w') {
  const s = c.secs[0], pick = adPicked(c), on = adOn(c), k = esc(c.key), m = BV.model(s), pics = !BV.isPlain(m); // pictures: same stage as a decision alone
  const radio = (a, label, extra = '') => `<label class="ad-opt${pick === a ? ' on' : ''}"><input type="radio" name="adp-${scope}-${k}" data-adpick="${esc(a)}" ${pick === a ? 'checked' : ''}>${label}${extra}</label>`;
  const mark = (o) => (o.mark ? ` <span class="bv-tag">${BV.markText(o.mark)}</span>` : '');
  const opts = pics && s.opts.length ? ''
    : s.opts.length ? s.opts.map((o) => radio(ansOf(o), `<span class="q-opt-k">${esc(o.key)}</span><span class="ad-opt-l">${inline(o.label)}${mark(o)}${o.desc ? `<small>${inline(o.desc)}</small>` : ''}</span>`, o.rec ? '<span class="q-opt-rec">' + i18n.t('ui.recommande') + '</span>' : '')).join('')
      : s.reco ? radio(i18n.t('ui.je_suis_ta_recommandation_ze'), `<span class="ad-opt-l">${i18n.t('ui.suivre_la_recommandation')}</span>`) : '';
  const other = pick === AD_OTHER;
  return `<div class="ad-blk${on ? '' : ' off'}" data-blk="${k}">
    <div class="ad-blk-h"><input type="checkbox" class="ad-inc" data-inc aria-label="${i18n.t('ui.ad_inclure')}" ${on ? 'checked' : ''}><div class="ad-blk-q">
      <div class="q-text b-mae">${qMd(s.text)}</div>${s.recoLine ? `<div class="l-reco">${i18n.t('ui.recommandation_2', inline(s.recoLine))}</div>` : ''}${s.dv && !pics ? dvHtml(...s.dv) : ''}
      <div class="lbl ad-blk-m">${adMeta(c.meta, { age: c.age })}${c.task ? ' · ' + taskLink(c.task) : ''}</div></div></div>
    ${pics ? `<div class="bv-slot">${BV.banner(m)}</div><div class="bv-media">${BV.media(s, pick, 'data-adpick')}</div><div class="bv-slot">${BV.more(s)}</div>` : ''}
    <div class="ad-opts">${opts}${radio(AD_OTHER, `<span class="ad-opt-l">${i18n.t('ui.autre')}</span>`)}
      <input class="ad-other" data-adother autocomplete="off" placeholder="${i18n.t('ui.ta_reponse')}" value="${esc(adOther.get(c.key) || '')}"${other ? '' : ' hidden'}></div>
  </div>`;
}
const adTodos = (ch) => todoItems().filter((l) => l.chantier === ch);
function adChHtml(x, scope = 'w') {
  const on = x.items.filter(adOn).length, left = x.items.length - on, projs = [...new Set(x.items.map((c) => c.proj).filter(Boolean))];
  const todos = adTodos(x.ch).length;
  return `<div class="ad-ch" data-ch="${esc(x.ch)}"><div class="ad-ch-h"><div class="ad-ch-t">${esc(x.title)}</div>
      <div class="lbl ad-ch-m">${adMeta(nDec(x.items.length), projs.join(', '), { age: oldestAge(x.items) })}</div></div>
    ${todos ? `<button type="button" class="ad-todo-link" data-af-ch="${esc(x.ch)}">${i18n.t('ui.ad_a_faire_liees', todos)} ›</button>` : ''}
    ${x.items.map((c) => adBlockHtml(c, scope)).join('')}
    <div class="ad-foot"><span class="lbl ad-count">${i18n.t('ui.ad_cochees', on, left)}</span>
      <button type="button" class="key" data-ad-reco>${i18n.t('ui.ad_suivre_les_recommandations')}</button>
      <button type="button" class="key hot" data-ad-send ${on ? '' : 'disabled'}>${i18n.t('ui.ad_valider_la_selection', on)}</button></div></div>`;
}
function adPaneHtml(g, sel) {
  if (ad.done) return `<div class="dwin-ok" role="status"><span aria-hidden="true">✓</span><b>${esc(ad.done.title)}</b><small>${esc(ad.done.small)}</small></div>`;
  const x = g.chantiers.find((y) => y.id === sel);
  if (x) return adChHtml(x);
  const c = g.singles.find((y) => y.key === sel);
  if (c) return `<div class="ad-one">${cardHtml(c)}</div>`;
  return adAllHtml(); // until the window goes (renderAd)
}
// Nothing left to decide (window and phone list): "answers sent" while the Producer has not closed them yet, and a way
// to the things to do
function adAllHtml() {
  const todo = todoItems().length;
  return `<div class="dwin-ok ad-all" role="status"><span aria-hidden="true">✓</span><b>${i18n.t('ui.ad_plus_rien')}</b>${decItems().length ? `<small>${i18n.t('ui.reponses_envoyees_au_producer')}</small>` : ''}${todo ? `<button type="button" class="ad-todo-link" data-af-ch="">${i18n.t('ui.ad_a_faire_n', todo)} ›</button>` : ''}</div>`;
}
function renderAd() {
  if (!ad.el || !D) return;
  const g = adGroups(), sel = adSel(g), n = g.chantiers.reduce((a, x) => a + x.items.length, 0) + g.singles.length;
  // Nothing left to decide: "nothing left to decide" in the pane, the window goes after DEC_GONE reads (a registry
  // read during its write closes nothing) and at least DEC_EMPTY_MS (time to read it); it comes back with the next decision
  if (!n && !ad.done) {
    if (ad.emptyOf !== D) { ad.emptyOf = D; ad.empty++; } // counted once per read
    ad.emptyAt ||= Date.now();
    if (ad.empty >= DEC_GONE && Date.now() - ad.emptyAt >= DEC_EMPTY_MS) { closeWin(AD_ID); return; }
  } else { ad.empty = 0; ad.emptyAt = 0; }
  if (wins[AD_ID] && sel && wins[AD_ID].sel !== sel) { wins[AD_ID].sel = sel; save(); }
  setText(ad.el.querySelector('.ad-kind'), `${i18n.t('html.a_decider')} · ${n}`);
  const list = ad.el.querySelector('.ad-list'), pane = ad.el.querySelector('.ad-pane');
  adPatch(list, adListHtml(g, sel), ad, 'lsig');
  BV.pull(pane);
  if (adTyping(pane)) return; // left in place
  if (pane.dataset.sel !== (sel || '')) { pane.replaceChildren(); ad.sig = ''; } // another decision: no field, picture nor video of the one before
  const top = ad.sig && pane.dataset.sel === sel ? pane.scrollTop : 0;
  if (!adPatch(pane, adPaneHtml(g, sel), ad, 'sig')) return;
  pane.dataset.sel = sel || ''; pane.scrollTop = top;
  BV.after(pane);
}
// Text being typed or dictated in the pane (or the phone list): not rewritten meanwhile
function adTyping(el) { const a = document.activeElement; return dictBusyIn(el) || (el.contains(a) && a.matches('input:not([type=radio]):not([type=checkbox]),textarea')); }
// Next row when the one shown leaves: the one below, else above
const adNext = (before, now, sel) => { const i = before.indexOf(sel); return before.slice(i + 1).find((id) => now.includes(id)) || before.slice(0, Math.max(i, 0)).reverse().find((id) => now.includes(id)); };
// Chantier pane: one message, one line per decision ticked; each one marked answered (dsig) and confirmed
async function adSend(ch, reco) {
  const x = adGroups().chantiers.find((y) => y.ch === ch); if (!x) return;
  if (reco) for (const c of x.items) { const a = adRecAns(c); if (a) { adPick.set(c.key, a); adSkip.delete(c.key); } else adSkip.add(c.key); }
  const go = x.items.filter(adOn); if (!go.length) { renderAd(); return; }
  const ans = go.map(adAns), keys = go.map((c) => c.key);
  const lines = go.map((c, i) => '· ' + c.secs[0].msg(ans[i]));
  const text = (i18n.many(go.length) ? i18n.t('ui.ad_lot', ch, go.length) : i18n.t('ui.ad_lot_1', ch)) + '\n' + lines.join('\n');
  decLeave(keys); // out of the window at once; the choices (adPick / adOther) are kept until the send succeeds
  if (!await send(text, false, null, go.flatMap((c, i) => extAns(c.secs, [[c.secs[0].id, ans[i]]])), true)) { decBack(keys); return; }
  go.forEach((c, i) => {
    const s = c.secs[0];
    qAnswered.set(s.id, { a: ans[i], sig: qSig(s) });
    decAnswered(c, true);
    adPick.delete(c.key); adOther.delete(c.key); adSkip.delete(c.key);
  });
  for (const k of keys) decSending.delete(k);
  BV.save();
  qRender(); renderPend(); // counter at once (decAnswered quiet: no decClosed)
}
// Answer leaving (Enter, option, "Other…", chantier batch): the decision leaves "To decide" before the send ends;
// the pane goes to the next row (the one below, else above), or to "all answered". The field typed in belongs to the
// decision that leaves: blurred, otherwise renderAd keeps the pane in place (typing guard)
function decLeave(keys) {
  const before = adIds(adGroups()), sel = wins[AD_ID]?.sel;
  for (const k of keys) decSending.add(k);
  decLeftAt = performance.now();
  if (ad.el) {
    const a = document.activeElement; if (ad.el.contains(a)) a.blur();
    clearTimeout(ad.done?.timer); ad.done = null;
    const now = adIds(adGroups());
    if (wins[AD_ID] && !now.includes(sel)) { wins[AD_ID].sel = adNext(before, now, sel) || undefined; save(); }
  }
  if (isPhone()) { const a = document.activeElement; if ($('#questions').contains(a)) a.blur(); phDec = adNext(before, adIds(adGroups()), phDec) || phDec; }
  qRender(); renderPend();
  if (isPhone()) phRender(); // rank in the title of the panel
}
// Send failed: the decisions come back (selected in the window, choices kept) with a message
function decBack(keys) {
  for (const k of keys) decSending.delete(k);
  if (wins[AD_ID] && keys.length) { wins[AD_ID].sel = adTarget(keys[0]); save(); }
  if (keys.length) phDec = adTarget(keys[0]);
  qRender(); renderPend();
  if (isPhone()) phRender();
  const t = $('#toast'), why = t.hidden ? '' : t.textContent; // reason given by send() (refused, session expired…) kept after ours
  toast(why ? `${i18n.t('ui.ad_non_envoyee')} ${why}` : i18n.t('ui.ad_non_envoyee'));
}
// Confirmation in the right pane, then the next item (the window closes if nothing is left)
function adDone(title, small) {
  if (!ad.el) return;
  clearTimeout(ad.done?.timer);
  ad.done = { title, small, timer: setTimeout(() => { ad.done = null; ad.sig = ''; renderAd(); }, DEC_DONE_MS) };
  ad.sig = ''; renderAd();
}
function onAdClick(e) {
  if (dblSend(e)) return;
  const row = e.target.closest('[data-ad-sel]');
  if (row && isPhone()) { phDecide(row.dataset.adSel); return; }
  if (row && wins[AD_ID]) { const a = document.activeElement; if (ad.el.contains(a) && a !== row) a.blur(); wins[AD_ID].sel = row.dataset.adSel; clearTimeout(ad.done?.timer); ad.done = null; ad.sig = ''; save(); renderAd(); return; }
  const af = e.target.closest('[data-af-ch]'); if (af) { openTodoWin(false, null, af.dataset.afCh); return; }
  const chEl = e.target.closest('[data-ch]'); if (!chEl) return;
  const ch = chEl.dataset.ch;
  if (e.target.closest('[data-ad-send]')) return adSend(ch, false);
  if (e.target.closest('[data-ad-reco]')) return adSend(ch, true);
  const blk = e.target.closest('[data-blk]'); if (!blk) return;
  const key = blk.dataset.blk, c = decItems().find((y) => y.key === key); if (!c) return;
  if (BV.click(e, c, c.secs[0], blk, adPicked(c))) return;
  const inc = e.target.closest('[data-inc]');
  if (inc) { if (inc.checked) { adSkip.delete(key); if (!adAns(c)) adPick.set(key, AD_OTHER); } else adSkip.add(key); adRefresh(blk); return; }
  const p = e.target.closest('[data-adpick]');
  if (p) {
    BV.hold(blk, c.secs[0]);
    adPick.set(key, p.dataset.adpick); adSkip.delete(key);
    adRefresh(blk);
    if (p.dataset.adpick === AD_OTHER) blk.querySelector('[data-adother]')?.focus({ preventScroll: true });
  }
}
// Rewrites the pane (or the phone list) after a choice; the typed "Other…" text is kept (adOther)
function adRefresh(blk) { BV.save(); const a = document.activeElement, box = blk?.closest('#questions') || ad.el; if (box?.contains(a) && a.matches('[data-adother]')) a.blur(); qRender(); }
function onAdInput(e) {
  const inp = e.target.closest('[data-adother]'); if (!inp) return;
  const key = inp.closest('[data-blk]')?.dataset.blk; if (!key) return;
  adOther.set(key, inp.value); adPick.set(key, AD_OTHER); adSkip.delete(key); BV.save();
  const chEl = inp.closest('[data-ch]'), x = chEl && adGroups().chantiers.find((y) => y.ch === chEl.dataset.ch); if (!x) return;
  const on = x.items.filter(adOn).length; // counts and button updated without rewriting the field being typed
  chEl.querySelector('.ad-count').textContent = i18n.t('ui.ad_cochees', on, x.items.length - on);
  const b = chEl.querySelector('[data-ad-send]'); b.disabled = !on; b.textContent = i18n.t('ui.ad_valider_la_selection', on);
  const box = inp.closest('[data-blk]'); box.classList.toggle('off', !adOn(x.items.find((c) => c.key === key))); box.querySelector('[data-inc]').checked = !box.classList.contains('off');
}
world.addEventListener('click', (e) => { if (e.target.closest('.adwin:not(.afwin)')) onAdClick(e); });
world.addEventListener('input', (e) => { if (e.target.closest('.adwin:not(.afwin)')) onAdInput(e); });
world.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches?.('.adwin [data-adother]')) { e.preventDefault(); const ch = e.target.closest('[data-ch]')?.dataset.ch; if (ch) adSend(ch, false); } });
// ---------- TO DO: things the Director has to do (registry `kind: "action"` + `steps`; docs/registry-desk.md) ----------
// Singleton AF_ID (wins type 'todo'), opened only by the Director ("To do (n)" button of the console header, phone
// menu); never by itself; can stay open, folded. Left: grouped by chantier, then "without chantier"; right: steps
// (ticked = shared by every browser, POST /api/todo/step), linked decisions of the chantier, "A question…", "Mark done"
// and "Drop…" (optional why, then "Confirm the drop"): message to the Producer + the answered mark of the item, it
// leaves every desk until the Producer closes it (`done` / `dropped`: the desk never writes the registry).
const AF_W = 980, AF_H = 640;
const todoItems = () => (D?.open_loops || []).filter((l) => l.kind && !decSent('l:' + l.id));
const todoTitle = (l) => l.label || String(l.question || '').split('\n')[0].trim() || l.id;
const todoDone = (l) => (l.steps_done || []).length;
function openTodoWin(restore, id, ch) {
  const pick = id || (ch && todoItems().find((l) => l.chantier === ch)?.id);
  if (objs.has(AF_ID)) {
    if (pick) { wins[AF_ID].sel = pick; wins[AF_ID].detail = true; af.sig = ''; af.ask = false; af.drop = false; save(); }
    if (isPhone()) { phOpen(AF_ID); renderTodo(); return; }
    refocus(AF_ID); renderTodo(); return;
  }
  const old = wins[AF_ID], w = memoSize(AF_ID, 'w', AF_W), h = memoSize(AF_ID, 'h', AF_H);
  wins[AF_ID] = { type: 'todo', w, h, sel: pick || old?.sel || undefined, detail: pick ? true : undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win adwin afwin';
  el.setAttribute('aria-label', i18n.t('ui.af_a_faire'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar ad-band">${winTile('report')}
    <div class="win-t"><div class="lbl ad-kind">${i18n.t('ui.af_a_faire')}</div><div class="win-name">${i18n.t('ui.af_pour_toi')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="ad-body"><nav class="ad-list" data-scroll aria-label="${i18n.t('ui.af_a_faire')}"></nav><div class="ad-pane af-pane" data-scroll></div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  af.el = el; af.sig = ''; af.lsig = ''; af.ask = false; af.drop = false;
  register(AF_ID, el, () => (restore ? null : memoPlace(AF_ID, w, h)) || winPlace(w, h));
  winEnter(AF_ID, restore, false); // opened by the Director
  if (!restore) phOpen(AF_ID);
  queueMicrotask(() => { if (D) renderTodo(); });
}
function todoGroups(items = todoItems()) {
  const by = new Map(), none = [];
  for (const l of items) {
    if (!l.chantier) { none.push(l); continue; }
    if (!by.has(l.chantier)) by.set(l.chantier, { ch: l.chantier, title: l.chantier_titre || l.chantier, items: [] });
    by.get(l.chantier).items.push(l);
  }
  return { chantiers: [...by.values()], none };
}
function todoSel(items = todoItems()) { const s = wins[AF_ID]?.sel; return items.some((l) => l.id === s) ? s : items[0]?.id || null; }
function todoRowHtml(l, on) {
  const n = (l.steps || []).length, k = todoDone(l);
  return `<button type="button" class="ad-row${on ? ' on' : ''}" data-af-sel="${esc(l.id)}" aria-current="${on}"><span class="ad-row-t"><b>${esc(todoTitle(l))}</b>` +
    `<small>${esc([l.project, loopAge(l)].filter(Boolean).join(' · '))}</small></span>${n ? `<span class="ad-row-n${k === n ? ' full' : ''}">${k}/${n}</span>` : ''}</button>`;
}
function todoListHtml(g, sel) {
  return g.chantiers.map((x) => `<div class="af-ch">${esc(x.title)}</div>` + x.items.map((l) => todoRowHtml(l, l.id === sel)).join('')).join('') +
    (g.none.length ? `<div class="lbl ad-sec">${i18n.t('ui.af_sans_chantier')}</div>` + g.none.map((l) => todoRowHtml(l, l.id === sel)).join('') : '') ||
    `<div class="win-msg">${i18n.t('ui.af_rien_a_faire')}</div>`;
}
function todoPaneHtml(l) {
  if (!l) return `<div class="win-msg">${i18n.t('ui.af_rien_a_faire')}</div>`;
  const steps = l.steps || [], done = new Set(l.steps_done || []);
  const decs = l.chantier ? adItems().filter((c) => c.ch === l.chantier) : [];
  const chT = l.chantier_titre || l.chantier;
  const meta = [l.project, l.machine && machShort(l.machine), loopAge(l), l.due && i18n.t('ui.af_pour_le', l.due)].filter(Boolean).join(' · ');
  return `<div class="af-one" data-af="${esc(l.id)}"><button type="button" class="q-more af-back" data-af-back>‹ ${i18n.t('ui.af_a_faire')}</button><div class="ad-ch-t">${esc(todoTitle(l))}</div><div class="lbl ad-ch-m">${esc(meta)}</div>
    ${l.label && l.question ? `<div class="q-text b-mae af-q">${qMd(l.question)}</div>` : ''}
    ${steps.length ? `<div class="lbl af-h">${i18n.t('ui.af_consignes')} <span class="af-prog">${done.size}/${steps.length}</span></div><ol class="af-steps">${steps.map((s, i) =>
      `<li><div class="af-step${done.has(i) ? ' on' : ''}"><input type="checkbox" data-step="${i}" aria-labelledby="af-s-${esc(l.id)}-${i}" ${done.has(i) ? 'checked' : ''}><div class="af-st" id="af-s-${esc(l.id)}-${i}">${md(s)}</div></div></li>`).join('')}</ol>` : ''}
    ${decs.length ? `<button type="button" class="af-link" data-ad-ch="${esc(l.chantier)}"><span class="lbl">${i18n.t('ui.af_chantier', esc(chT))}</span><span>${esc(nDec(decs.length))} ${i18n.t('ui.af_en_attente')}</span><b>${i18n.t('ui.af_ouvrir')} ›</b></button>` : ''}
    ${l.task_id ? `<div class="af-task">${taskLink(l.task_id)}</div>` : ''}
    <form class="af-drop"${af.drop ? '' : ' hidden'}><label class="sr" for="af-w-${esc(l.id)}">${i18n.t('ui.af_pourquoi')}</label>${dictField('reply', `<input id="af-w-${esc(l.id)}" autocomplete="off" placeholder="${i18n.t('ui.af_pourquoi')}">`)}<button type="button" class="key" data-af-drop-no>${i18n.t('ui.annuler')}</button><button class="key hot">${i18n.t('ui.af_confirmer_abandon')}</button></form>
    <form class="af-ask"${af.ask ? '' : ' hidden'}><label class="sr" for="af-q-${esc(l.id)}">${i18n.t('ui.af_une_question')}</label>${dictField('reply', `<input id="af-q-${esc(l.id)}" autocomplete="off" placeholder="${i18n.t('ui.af_ta_question')}">`)}<button class="key hot">${i18n.t('ui.envoyer_ze')}</button></form>
    <div class="ad-foot"><button type="button" class="key" data-af-ask>${i18n.t('ui.af_une_question')}</button><button type="button" class="key" data-af-drop>${i18n.t('ui.af_abandonner')}</button><button type="button" class="key hot" data-af-done>${i18n.t('ui.af_marquer_fait')}</button></div></div>`;
}
function renderTodo() {
  renderTodoBtn();
  if (!af.el || !D) return;
  const items = todoItems(), g = todoGroups(items), sel = todoSel(items);
  if (wins[AF_ID] && sel && wins[AF_ID].sel !== sel) { wins[AF_ID].sel = sel; save(); }
  setText(af.el.querySelector('.ad-kind'), `${i18n.t('ui.af_a_faire')} · ${items.length}`);
  const list = af.el.querySelector('.ad-list'), pane = af.el.querySelector('.af-pane');
  const lh = todoListHtml(g, sel);
  if (lh !== af.lsig) { af.lsig = lh; list.innerHTML = lh; }
  af.el.classList.toggle('af-detail', !!wins[AF_ID]?.detail); // phone: list, then the detail of the chosen item
  const a = document.activeElement;
  if (dictBusyIn(pane) || (pane.contains(a) && a.matches('input:not([type=checkbox]),textarea'))) return;
  const ph = todoPaneHtml(items.find((l) => l.id === sel));
  if (ph === af.sig) return;
  const top = pane.dataset.sel === sel ? pane.scrollTop : 0;
  af.sig = ph; pane.dataset.sel = sel || '';
  pane.innerHTML = ph; pane.scrollTop = top;
}
// "To do (n)" next to "Pending (n)" in the console header (PC); phone: menu entry
const todoBtn = $('#c-todo');
function renderTodoBtn() {
  if (!D || !todoBtn) return;
  const n = todoItems().length;
  setProp(todoBtn, 'hidden', !n && !objs.has(AF_ID));
  setText(todoBtn.lastElementChild, i18n.t('ui.af_a_faire_n', n));
  todoBtn.classList.toggle('none', !n);
}
todoBtn?.addEventListener('click', () => openTodoWin());
async function todoStep(l, i, on) {
  const prev = l.steps_done || [];
  l.steps_done = on ? [...new Set([...prev, i])].sort((a, b) => a - b) : prev.filter((x) => x !== i);
  af.sig = ''; renderTodo();
  try { const r = await post('/api/todo/step', { id: l.id, i, done: on }); l.steps_done = r.steps_done || l.steps_done; }
  catch (err) { l.steps_done = prev; toast(i18n.t('ui.af_consigne_non_enregistree', err.message)); }
  af.sig = ''; renderTodo();
}
async function todoMarkDone(l, b) {
  b.disabled = true;
  const proj = l.project ? ' (' + l.project + ')' : '';
  if (!await send(i18n.t('ui.af_fait_msg', l.id, proj, todoTitle(l)), false, null, [todoTitle(l)], true)) { b.disabled = false; return; }
  const key = 'l:' + l.id;
  dec.sent[key] = Date.now(); save();
  decMark(key, l.dsig);
  toast(i18n.t('ui.af_marque_fait', todoTitle(l)));
  af.sig = ''; renderTodo(); renderPend();
}
// "Drop…" then "Confirm the drop": `Abandon : <id> (<projet>) — <titre>[ · Pourquoi : <why>]`, same answered mark as
// "Mark done". The Producer sets `dropped` and draws the consequences (a `loop … closed` promise is not run: events.md).
async function todoDrop(l, form) {
  const inp = form.querySelector('input'), v = inp.value.trim(), dp = dictPrefixOf(inp), b = form.querySelector('button.hot');
  const proj = l.project ? ' (' + l.project + ')' : '';
  b.disabled = true;
  const msg = i18n.t('ui.af_abandon_msg', l.id, proj, todoTitle(l)) + (v ? i18n.t('ui.af_abandon_pourquoi', v) : '');
  if (!await send(dp.prefix + msg, inp, dp.prefix ? dp.fixes : [], [todoTitle(l)], true)) { b.disabled = false; return; }
  dictClear(inp); inp.blur(); // a focused field freezes the pane (renderTodo): the next item must show
  const key = 'l:' + l.id;
  dec.sent[key] = Date.now(); save();
  decMark(key, l.dsig);
  toast(i18n.t('ui.af_marque_abandon', todoTitle(l)));
  af.drop = false; af.sig = ''; renderTodo(); renderPend();
}
function onTodoClick(e) {
  const row = e.target.closest('[data-af-sel]');
  if (row && wins[AF_ID]) { wins[AF_ID].sel = row.dataset.afSel; wins[AF_ID].detail = true; af.ask = false; af.drop = false; af.sig = ''; save(); renderTodo(); return; }
  const back = e.target.closest('[data-af-back]'); if (back && wins[AF_ID]) { delete wins[AF_ID].detail; save(); renderTodo(); return; }
  const chB = e.target.closest('[data-ad-ch]'); if (chB) { const c = adItems().find((x) => x.ch === chB.dataset.adCh); if (c) openDecWin(c.key); return; }
  const one = e.target.closest('[data-af]'); if (!one) return;
  const l = todoItems().find((x) => x.id === one.dataset.af); if (!l) return;
  const st = e.target.closest('[data-step]'); if (st) return todoStep(l, +st.dataset.step, st.checked);
  if (e.target.closest('[data-af-ask]')) { af.ask = !af.ask; af.drop = false; af.sig = ''; renderTodo(); if (af.ask) af.el?.querySelector('.af-ask input')?.focus({ preventScroll: true }); return; }
  if (e.target.closest('[data-af-drop]')) { af.drop = !af.drop; af.ask = false; af.sig = ''; renderTodo(); if (af.drop) af.el?.querySelector('.af-drop input')?.focus({ preventScroll: true }); return; }
  if (e.target.closest('[data-af-drop-no]')) { af.drop = false; af.sig = ''; renderTodo(); return; }
  const d = e.target.closest('[data-af-done]'); if (d) return todoMarkDone(l, d);
}
async function onTodoSubmit(e) {
  e.preventDefault();
  const inp = e.target.querySelector('input'), v = inp.value.trim(), dp = dictPrefixOf(inp);
  const l = todoItems().find((x) => x.id === e.target.closest('[data-af]')?.dataset.af);
  if (l && e.target.matches('.af-drop')) return todoDrop(l, e.target); // the why is optional
  if (!(v || fpList(inp.id).length) || !l) return;
  if (await send(dp.prefix + i18n.t('ui.af_question_msg', l.id, l.project ? ' (' + l.project + ')' : '', v), inp, dp.prefix ? dp.fixes : [], null, true)) { dictClear(inp); inp.blur(); af.ask = false; af.sig = ''; renderTodo(); }
}
world.addEventListener('click', (e) => { if (e.target.closest('.afwin')) onTodoClick(e); });
world.addEventListener('submit', (e) => { if (e.target.closest('.afwin')) onTodoSubmit(e); });
// ---------- UPDATE: a newer engine is published on GitHub (GET /api/update; docs/update-check.md) ----------
// "Update (n)" in the console header (PC) and a phone menu entry, only when the installed commit is behind its branch
// and the newest upstream commit is not hidden on this browser ("Hide until the next version": its sha in localStorage).
// Asked at load, then every hour (apart from /api/state); the window UPD_ID opens only on a click, never by itself.
const UPD_POLL = 3600e3, UPD_HIDE = 'maestro.updHide';
const updBtn = $('#c-upd');
function updHidden() { try { return localStorage.getItem(UPD_HIDE); } catch (e) { return null; } }
const updShown = () => !!upd.data?.available && !!upd.data.latest && upd.data.latest !== updHidden();
const updCount = (n) => (i18n.many(n) ? i18n.t('ui.maj_n_nouveaux', n) : i18n.t('ui.maj_un_nouveau', n));
async function updPoll(refresh) {
  try {
    const r = await fetch('/api/update' + (refresh ? '?refresh=1' : ''), { cache: 'no-store', signal: AbortSignal.timeout(25000) }); // the server may ask GitHub (10 s)
    if (r.ok) { const d = await r.json(); if (d && typeof d === 'object') { upd.data = d; upd.at = Date.now(); } }
  } catch (e) { /* desk unreachable, or a desk from before /api/update: no indicator */ }
  pollStep(renderUpd);
}
function updDate(s) {
  const d = new Date(s);
  return isNaN(d) ? '' : d.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short', year: 'numeric' });
}
function updHtml(d) {
  if (!d) return `<div class="win-msg">${i18n.t('ui.maj_inconnue')}</div>`;
  const cs = Array.isArray(d.commits) ? d.commits : [], behind = d.behind || 0;
  const rows = cs.map((c) => `<li class="upd-c"><code>${esc(c.sha)}</code><span>${esc(c.title)}</span><small>${esc(updDate(c.date))}</small></li>`).join('') +
    (behind > cs.length && cs.length ? `<li class="upd-more lbl">${i18n.t('ui.maj_et_autres', behind - cs.length)}</li>` : '');
  const state = d.available ? updCount(behind) : d.error ? i18n.t('ui.maj_erreur', d.error) : d.enabled === false ? i18n.t('ui.maj_desactivee') : i18n.t('ui.maj_a_jour');
  const link = /^https:\/\/github\.com\//.test(d.changelog_url || '') ? `<a class="upd-link" href="${esc(d.changelog_url)}" target="_blank" rel="noopener noreferrer">${i18n.t('ui.maj_changelog')} ↗</a>` : '';
  return `<div class="upd-top"><div><div class="lbl">${i18n.t('ui.maj_installee')}</div><code class="upd-ver">${esc(d.installed || '?')}</code></div>` +
    `<div class="upd-state${d.available ? ' on' : ''}">${esc(state)}</div></div>` +
    (rows ? `<ol class="upd-list">${rows}</ol>` : '') + link +
    `<div class="lbl upd-h">${i18n.t('ui.maj_commande')}</div>${codeBlock(`<pre>${esc(d.command || 'maestro update')}</pre>`)}` +
    `<div class="upd-foot"><button type="button" class="key" data-upd-check>${i18n.t('ui.maj_verifier')}</button>` +
    (d.available ? `<button type="button" class="key" data-upd-hide>${i18n.t('ui.maj_masquer')}</button>` : '') + '</div>';
}
function renderUpd() {
  const on = updShown(), n = upd.data?.behind || 0;
  setProp(updBtn, 'hidden', !on && !objs.has(UPD_ID));
  if (updBtn) { setText(updBtn.lastElementChild, i18n.t('ui.maj_n', n)); updBtn.classList.toggle('none', !on); }
  if (!upd.el) return;
  const h = updHtml(upd.data);
  if (h === upd.sig) return;
  upd.sig = h; upd.el.querySelector('.upd-body').innerHTML = h;
}
function openUpdWin(restore) {
  if (objs.has(UPD_ID)) { if (isPhone()) return phOpen(UPD_ID); winMin(UPD_ID, false); toFront(UPD_ID); if (!isVisible(UPD_ID)) centerOn(UPD_ID); return; }
  const old = wins[UPD_ID], w = memoSize(UPD_ID, 'w', 560), h = memoSize(UPD_ID, 'h', 600);
  wins[UPD_ID] = { type: 'update', w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win updwin wtool';
  el.setAttribute('aria-label', i18n.t('ui.maj_titre'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('upd')}
    <div class="win-t"><div class="win-name">${i18n.t('ui.maj_titre')}</div><div class="lbl">${i18n.t('ui.maj_sous_titre')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="win-body upd-body" data-scroll></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(UPD_ID, el, () => (restore ? null : memoPlace(UPD_ID, w, h)) || winPlace(w, h));
  winEnter(UPD_ID, restore, false); // opened by the Director
  upd.el = el; upd.sig = '';
  if (!restore) phOpen(UPD_ID);
  queueMicrotask(() => pollStep(renderUpd));
}
updBtn?.addEventListener('click', (e) => { e.stopPropagation(); openUpdWin(); });
world.addEventListener('click', (e) => {
  if (!e.target.closest('.updwin')) return;
  const chk = e.target.closest('[data-upd-check]');
  if (chk) { chk.disabled = true; updPoll(true).finally(() => { chk.disabled = false; }); return; }
  if (e.target.closest('[data-upd-hide]') && upd.data?.latest) {
    try { localStorage.setItem(UPD_HIDE, upd.data.latest); } catch (err) { /* private mode: hidden for this page only */ upd.data.available = false; }
    if (isPhone() && phStack.at(-1) === UPD_ID) { closeWin(UPD_ID); phBack(); } else closeWin(UPD_ID); // phone: like ✕ of the panel
    renderUpd();
    toast(i18n.t('ui.maj_masquee'));
  }
});
setInterval(() => { if (!document.hidden) updPoll(); }, UPD_POLL);
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - upd.at > UPD_POLL) updPoll(); });
updPoll();
// ---------- Gallery: several images of one Producer message (docs/registry-desk.md#gallery) ----------
// A message whose OUVRIR: / FICHIER: lines cite 2 images or more, one of them at least to open (OUVRIR:): one window
// g:<message id> (wins type 'gal': grid of thumbnails, caption = file name), instead of one window per image. Click =
// viewer with ‹ › across the gallery. One card for the boxes and the automatic opening (autoSeen.doc: every image marked).
const galFile = (f) => ({ task: f.task, n: f.n, name: f.name, ext: f.ext, kind: f.kind, inline: !!f.inline, machine: f.machine, path: f.path, rel: f.rel });
const galUrl = (f) => (f.rel ? upUrl(f.rel) : fileUrl(f.task, f.n));
function openGalWin(g, restore, auto) {
  const id = GAL_PFX + g.id;
  if (objs.has(id)) { if (isPhone()) { if (!auto) phOpen(id); return; } if (!auto) refocus(id); return; }
  const old = wins[id], files = (g.files || old?.files || []).slice(0, 20).map(galFile), n = files.length;
  if (!n) { delete wins[id]; delete pos[id]; return; }
  const w = old?.w || clamp(240 * Math.min(n, 3) + 60, 560, 860), h = old?.h || (n > 3 ? 640 : 420);
  wins[id] = { type: 'gal', msg: g.id, files, w, h, unseen: old?.unseen || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win win-photo galwin';
  el.setAttribute('aria-label', i18n.t('ui.gal_images_n', n));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  const sub = files[0].rel ? relLbl(files[0]) : files[0].machine ? machShort(files[0].machine) : '';
  el.innerHTML = `<div class="win-bar">${winTile('img')}
    <div class="win-t"><div class="lbl gal-kind">${i18n.t('ui.gal_images_n', n)}</div><div class="win-name">${esc(files.map((f) => f.name).join(', '))}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body gal-body" data-scroll><div class="gal-grid">${files.map((f, i) =>
      `<button type="button" class="gal-it" data-gi="${i}" title="${esc(f.path || f.name)}"><span class="gal-fig"><img loading="lazy" alt="${esc(f.name)}" src="${esc(galUrl(f))}" draggable="false"></span><span class="gal-cap">${esc(f.name)}</span></button>`).join('')}</div>
      ${sub ? `<div class="lbl gal-sub">${esc(sub)}</div>` : ''}</div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(id, el, () => winPlace(w, h));
  winEnter(id, restore, auto, false);
  arrived(id, auto, restore);
  if (!restore && !auto) phOpen(id);
}
world.addEventListener('click', (e) => {
  const b = e.target.closest('.galwin [data-gi]'); if (!b) return;
  const id = b.closest('[data-obj]')?.dataset.obj, files = wins[id]?.files || [];
  lbOpen(files.map((f) => ({ ...f })), +b.dataset.gi);
});
document.addEventListener('error', (e) => { if (e.target.closest?.('.gal-fig')) e.target.closest('.gal-it').classList.add('gal-broken'); }, true);
// Images of a Producer message that make a gallery (null: not a gallery)
// Gallery of a Producer message: 2 images or more, cited by OUVRIR: or FICHIER: (one image alone: unchanged)
function galOf(it) {
  const imgs = (it.files || []).filter((f) => f.kind === 'image');
  if (imgs.length < 2) return null;
  // message order (the server lists FICHIER: lines before OUVRIR: ones; its indexes n stay as they are)
  const text = String(it.text || ''), at = (f) => { const i = [f.path, f.name].map((x) => (x ? text.indexOf(x) : -1)).find((i) => i >= 0); return i ?? Infinity; };
  return imgs.map((f, k) => [at(f), k, f]).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map((x) => x[2]);
}
// ---------- Post-its (« pense-bêtes »): short Markdown notes of the Director or the Producer (docs/postits.md) ----------
// Server state /api/postits (web/postits.py: operations under a lock, `postits_rev` in /api/state); one window per note
// n:<id> (wins type 'note': {note, min}; place in the layout like any window), filed in a box like a card (header
// {k:'note', id, at}). New note: draft window nd:<…> in edit mode, created on the server at « Enregistrer » only (winRename).
// Edit: the `mt` the editor started from is sent; changed elsewhere → 409, text kept, a second « Enregistrer » overwrites.
// The body (Markdown, mdDoc) is inert: selectable, never drags, folds or closes the note; the note moves by its band.
const PI_PFX = 'n:', PI_DRAFT = 'nd:', PIS_ID = 'pis', PI_W = 440, PI_H = 320;
const pi = { srv: { rev: -1, notes: [] }, loaded: false, getting: false, list: { el: null, sig: '', bin: false, ask: null } }; // bin: « Supprimés » unfolded
const piWins = new Map(); // window id -> {edit: null | {mt}, sig}
const piNote = (nid) => pi.srv.notes.find((n) => n.id === nid && !n.gone) || null;
const piLive = () => pi.srv.notes.filter((n) => !n.gone).sort((a, b) => b.mt - a.mt);
const piTitle = (n) => n?.title || String(n?.body || '').split('\n').map((l) => l.replace(/^[\s#>*`~-]+/, '').trim()).find(Boolean) || i18n.t('ui.pi_sans_titre');
const piCmds = (body) => Math.floor(String(body || '').split('\n').filter((l) => /^\s{0,3}(`{3,}|~{3,})/.test(l)).length / 2); // fenced blocks
const piCount = (n) => { const k = piCmds(n?.body); return k ? (i18n.many(k) ? i18n.t('ui.pi_n_commandes', k) : i18n.t('ui.pi_n_commande', k)) : i18n.t('ui.pi_texte'); };
const piWho = (w) => (w === 'producer' ? i18n.t('html.producer') : i18n.t('ui.pi_toi'));
const piDate = (ms) => { const d = new Date(ms); return isNaN(d) ? '' : d.toLocaleString(i18n.locale, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
const piMeta = (n) => piWho(n.by) + ' · ' + piDate(n.at) + (n.mt !== n.at ? ' — ' + i18n.t('ui.pi_modifie_par', piWho(n.mby), piDate(n.mt)) : '');
const piEditing = (id) => !!piWins.get(id)?.edit;
async function piFetch() {
  if (pi.getting) return;
  pi.getting = true;
  try {
    const r = await fetch('/api/postits', { cache: 'no-store' });
    if (r.ok) { const j = await r.json(); if (j.rev >= pi.srv.rev) piSet(j); }
  } catch (e) { /* unreachable: re-read at the next postits_rev */ } finally { pi.getting = false; }
}
// Called on every /api/state: another PC or the Producer changed the post-its → re-read
function piPoll() { if (D.postits_rev != null && D.postits_rev !== pi.srv.rev) piFetch(); }
function piSet(j) { pi.srv = { rev: j.rev, notes: j.notes || [] }; pi.loaded = true; piSync(); }
// Open notes follow the server (never while the Director edits them); deleted elsewhere: closed
function piSync() {
  for (const id of [...objs.keys()]) {
    const w = wins[id]; if (w?.type !== 'note' || w.draft) continue;
    if (!piNote(w.note)) { if (!piEditing(id)) closeWin(id); continue; }
    renderNoteWin(id);
  }
  renderPiList();
  for (const id of objs.keys()) if (id.startsWith(MB_PFX)) renderMBox(id); // titles of the filed cards
  if (isPhone()) phRender();
}
async function piPost(ops) {
  const r = await fetch('/api/postits', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ ops }) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.error || String(r.status)), { status: r.status, note: j.note });
  piSet(j);
  return j;
}
const PI_EDIT_ICO = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>';
function piEl(id) {
  const el = document.createElement('section');
  el.className = 'dev obj win piwin';
  el.style.width = PI_W + 'px';
  el.innerHTML = `<div class="pi-paper"><div class="win-bar pi-bar">
    <div class="win-t"><div class="lbl pi-kick">${i18n.t('ui.pi_kicker')}</div><div class="win-name pi-title"></div></div>
    <button type="button" class="key win-btn pi-edit" title="${i18n.t('ui.pi_modifier')}" aria-label="${i18n.t('ui.pi_modifier')}">${PI_EDIT_ICO}</button>${MIN_BTN}
    <button type="button" class="key win-btn pi-more" aria-haspopup="menu" aria-expanded="false" title="${i18n.t('ui.pi_plus')}" aria-label="${i18n.t('ui.pi_plus')}">⋯</button>
    <button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.pi_fermer')}">×</button></div>
    <div class="pi-menu" role="menu" hidden><button type="button" role="menuitem" class="pi-del">${i18n.t('ui.pi_supprimer')}</button></div>
    <div class="pi-ask" role="alertdialog" hidden></div>
    <div class="pi-body win-md pi-md" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <form class="pi-form" hidden></form>
    <div class="pi-foot"></div>
    <div class="pi-face" role="button" tabindex="0" title="${i18n.t('ui.deplier')}"><b></b><small></small></div>
    <span class="pi-tape" aria-hidden="true"></span></div>`;
  world.appendChild(el);
  return el;
}
// nid: note id; at: map position (Undo of a deletion: back in its place)
function openNoteWin(nid, restore, auto, at) {
  const id = PI_PFX + nid;
  if (objs.has(id)) { if (isPhone()) { if (!auto) phOpen(id); return; } if (!auto) refocus(id); return; }
  const old = wins[id];
  wins[id] = { type: 'note', note: nid, min: old?.min || undefined, unseen: old?.unseen || undefined };
  piWins.set(id, { edit: null, sig: '' });
  const el = piEl(id);
  if (at && !pos[id]) pos[id] = at;
  register(id, el, () => winPlace(PI_W, PI_H));
  winEnter(id, restore, auto, false);
  arrived(id, auto, restore);
  if (!restore && !auto) phOpen(id);
  renderNoteWin(id);
}
function renderNoteWin(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st) return;
  el.classList.toggle('pi-editing', !!st.edit);
  if (st.edit) return; // never rewritten while the Director types
  const n = w.draft ? null : piNote(w.note);
  if (!n) { if (pi.loaded && !w.draft) el.querySelector('.pi-body').innerHTML = `<div class="win-msg">${i18n.t('ui.pi_introuvable')}</div>`; return; }
  const sig = `${n.mt}|${n.title}|${n.body.length}|${n.mby}`;
  if (st.sig === sig) return;
  st.sig = sig;
  const t = piTitle(n);
  setText(el.querySelector('.pi-title'), t);
  el.querySelector('.pi-body').innerHTML = n.body.trim() ? mdDoc(n.body) : `<div class="win-msg">${i18n.t('ui.pi_vide')}</div>`;
  setText(el.querySelector('.pi-foot'), piMeta(n));
  setText(el.querySelector('.pi-face b'), t);
  setText(el.querySelector('.pi-face small'), piCount(n));
  el.setAttribute('aria-label', i18n.t('ui.pi_aria', t));
}
// Edit mode: title + Markdown text, « Enregistrer » (the only orange key) / « Annuler »
function piEdit(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st || st.edit) return;
  const n = w.draft ? null : piNote(w.note);
  if (!w.draft && !n) return;
  st.edit = { mt: n ? n.mt : null };
  winMin(id, false);
  const f = el.querySelector('.pi-form');
  f.innerHTML = `<label class="sr" for="pi-t-${esc(id)}">${i18n.t('ui.pi_titre')}</label><input id="pi-t-${esc(id)}" class="pi-in-t" maxlength="120" autocomplete="off" placeholder="${i18n.t('ui.pi_titre')}">` +
    `<label class="sr" for="pi-b-${esc(id)}">${i18n.t('ui.pi_texte_md')}</label><textarea id="pi-b-${esc(id)}" class="pi-in-b" maxlength="20000" rows="12" spellcheck="false" placeholder="${i18n.t('ui.pi_texte_aide')}"></textarea>` +
    `<div class="pi-acts"><button type="button" class="key pi-cancel">${i18n.t('ui.annuler')}</button><button type="submit" class="key hot pi-save">${i18n.t('ui.pi_enregistrer')}</button></div>`;
  f.querySelector('.pi-in-t').value = n?.title || '';
  f.querySelector('.pi-in-b').value = n?.body || '';
  f.hidden = false;
  el.classList.add('pi-editing');
  el.querySelector('.pi-menu').hidden = true;
  (n?.title ? f.querySelector('.pi-in-b') : f.querySelector('.pi-in-t')).focus({ preventScroll: true });
}
function piEditEnd(id) {
  const el = objs.get(id), st = piWins.get(id); if (!el || !st) return;
  st.edit = null; st.sig = '';
  const f = el.querySelector('.pi-form'); f.hidden = true; f.innerHTML = '';
  renderNoteWin(id);
}
// Text typed and not saved (draft or edit): never thrown away without a confirmation
function piDirty(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st?.edit) return false;
  const n = w.draft ? null : piNote(w.note), f = el.querySelector('.pi-form');
  const t = f.querySelector('.pi-in-t')?.value ?? '', b = f.querySelector('.pi-in-b')?.value ?? '';
  return n ? t !== (n.title || '') || b !== (n.body || '') : !!(t.trim() || b.trim());
}
// Confirmation inside the note, under its band: question, « Non » (focused) / action. kind: 'del' | 'discard'
function piAsk(id, kind, onYes) {
  const el = objs.get(id); if (!el) return;
  const ask = el.querySelector('.pi-ask');
  winMin(id, false);
  el.querySelector('.pi-menu').hidden = true;
  const [q, d, yes] = kind === 'del' ? [i18n.t('ui.pi_suppr_q'), i18n.t('ui.pi_suppr_d'), i18n.t('ui.supprimer_3')]
    : [i18n.t('ui.pi_abandon_q'), i18n.t('ui.pi_abandon_d'), i18n.t('ui.pi_abandonner')];
  ask.innerHTML = `<b>${q}</b><small>${d}</small>` +
    `<span><button type="button" class="key pi-ask-no">${i18n.t('ui.non')}</button><button type="button" class="key pi-ask-yes">${yes}</button></span>`;
  ask.setAttribute('aria-label', q);
  ask.hidden = false;
  ask.onclick = (e) => {
    const b = e.target.closest('button'); if (!b) return;
    e.stopPropagation(); ask.hidden = true; ask.innerHTML = '';
    if (b.classList.contains('pi-ask-yes')) onYes();
  };
  ask.onkeydown = (e) => { if (e.key === 'Escape') { e.stopPropagation(); ask.hidden = true; ask.innerHTML = ''; } };
  ask.querySelector('.pi-ask-no').focus({ preventScroll: true });
}
// × : closes the window, the note stays (list « Pense-bêtes », toast « Rouvrir »); unsaved text: asked first
function piClose(id) {
  const w = wins[id]; if (!w) return;
  if (piDirty(id)) return piAsk(id, 'discard', () => piCloseNow(id));
  piCloseNow(id);
}
function piCloseNow(id) {
  const w = wins[id]; if (!w) return;
  if (isPhone() && phStack.at(-1) === id) phBack();
  if (w.draft) { closeWin(id); return; }
  const nid = w.note, at = pos[id] ? [...pos[id]] : null;
  closeWin(id);
  if (piNote(nid)) deskToast(i18n.t('ui.pi_ferme'), () => openNoteWin(nid, false, false, at), i18n.t('ui.pi_rouvrir'));
}
function piCancel(id, sure) {
  if (!sure && piDirty(id)) return piAsk(id, 'discard', () => piCancel(id, true));
  if (!wins[id]?.draft) return piEditEnd(id);
  if (isPhone() && phStack.at(-1) === id) phBack();
  closeWin(id);
}
async function piSave(id) {
  const el = objs.get(id), w = wins[id], st = piWins.get(id); if (!el || !w || !st?.edit) return;
  const f = el.querySelector('.pi-form'), btn = f.querySelector('.pi-save');
  const title = f.querySelector('.pi-in-t').value, body = f.querySelector('.pi-in-b').value;
  if (!title.trim() && !body.trim()) { toast(i18n.t('ui.pi_rien_a_enregistrer')); return; }
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    if (w.draft) {
      const j = await piPost([{ op: 'new', title, body, by: 'director' }]);
      const nid = j.ids?.[0], nw = PI_PFX + nid;
      if (!nid || !objs.has(id) || !winRename(id, nw, { note: nid, draft: undefined })) return;
      piWins.set(nw, st); piWins.delete(id);
      id = nw;
    } else {
      await piPost([{ op: 'edit', id: w.note, title, body, mt: st.edit.mt, by: 'director' }]);
    }
    piEditEnd(id);
    save();
  } catch (e) {
    if (e.status === 409) { if (e.note?.mt != null) st.edit.mt = e.note.mt; toast(i18n.t('ui.pi_conflit')); } // next « Enregistrer » overwrites
    else if (e.status === 404) toast(i18n.t('ui.pi_supprime_ailleurs'));
    else toast(i18n.t('ui.pi_err', e.message));
  } finally { btn.disabled = false; }
}
// Delete (⋯ menu, after piAsk): window closed, card taken out of its box, toast « Post-it supprimé · Annuler »; then
// « Supprimés » of the list (undel) until postits.GONE_KEEP
async function piDelete(id) {
  const w = wins[id]; if (!w) return;
  if (w.draft) return piCancel(id, true);
  const nid = w.note, at = pos[id] ? [...pos[id]] : null, box = mbWhere(id);
  if (isPhone() && phStack.at(-1) === id) phBack();
  closeWin(id);
  if (box) mbOp({ op: 'out', id: mbIdOf(box), key: id });
  try { await piPost([{ op: 'del', id: nid }]); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); openNoteWin(nid, false, false, at); return; }
  deskToast(i18n.t('ui.pi_supprime'), async () => {
    try { await piPost([{ op: 'undel', id: nid }]); openNoteWin(nid, false, false, at); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); }
  });
}
// Delete from the list (after its inline question): the open window of the note, if any, goes through piDelete
function piDeleteNote(nid) {
  const id = PI_PFX + nid;
  if (wins[id]) return piDelete(id);
  return piPost([{ op: 'del', id: nid }]).then(() => deskToast(i18n.t('ui.pi_supprime'), async () => {
    try { await piPost([{ op: 'undel', id: nid }]); } catch (e) { toast(i18n.t('ui.pi_err', e.message)); }
  }), (e) => toast(i18n.t('ui.pi_err', e.message)));
}
// Create: draft at map point (x, y) (floor menu), or at the centre of the view (phone menu, list)
function piNew(x, y) {
  const id = PI_DRAFT + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  wins[id] = { type: 'note', draft: true };
  piWins.set(id, { edit: null, sig: '' });
  const el = piEl(id);
  setText(el.querySelector('.pi-title'), i18n.t('ui.pi_nouveau'));
  register(id, el, [Math.round(x / 20) * 20, Math.round(y / 20) * 20]);
  winEnter(id, false, false, false);
  phOpen(id);
  piEdit(id);
  return id;
}
function piNewAtView() {
  const [cx, cy] = worldAt(vp.clientWidth / 2, vp.clientHeight / 2);
  return piNew(...(isPhone() ? [cx, cy] : spotNear(PI_W, PI_H + 120, cx - PI_W / 2, cy - PI_H / 2, 40)));
}
// List of the post-its (phone menu « Pense-bêtes »; tool window pis): title, author · date; touch = the note
function openPisWin(restore) {
  if (objs.has(PIS_ID)) { if (isPhone()) return phOpen(PIS_ID); winMin(PIS_ID, false); toFront(PIS_ID); if (!isVisible(PIS_ID)) centerOn(PIS_ID); return; }
  const old = wins[PIS_ID], w = memoSize(PIS_ID, 'w', 460), h = memoSize(PIS_ID, 'h', 560);
  wins[PIS_ID] = { type: 'pis', w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win wtool pislist';
  el.setAttribute('aria-label', i18n.t('ui.pi_liste'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile('note')}
    <div class="win-t"><div class="win-name">${i18n.t('ui.pi_liste')}</div><div class="lbl pis-sub"></div></div>
    <button type="button" class="key win-btn pis-new">${i18n.t('ui.pi_nouveau_court')}</button>${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body pis-rows" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(PIS_ID, el, () => (restore ? null : memoPlace(PIS_ID, w, h)) || winPlace(w, h));
  winEnter(PIS_ID, restore, false);
  pi.list.el = el; pi.list.sig = '';
  if (!restore) phOpen(PIS_ID);
  queueMicrotask(renderPiList);
}
function renderPiList() {
  const el = pi.list.el; if (!el) return;
  const rows = piLive(), bin = pi.srv.notes.filter((n) => n.gone).sort((a, b) => b.gone - a.gone);
  if (pi.list.ask && !rows.some((n) => n.id === pi.list.ask)) pi.list.ask = null;
  const html = !pi.loaded ? `<div class="win-msg">${i18n.t('ui.chargement')}</div>` : (rows.length ? rows.map((n) => n.id === pi.list.ask
    ? `<div class="pis-item pis-ask" role="alertdialog" aria-label="${i18n.t('ui.pi_suppr_q')}"><span class="pis-t"><b>${i18n.t('ui.pi_suppr_q')}</b><small>${esc(piTitle(n))} — ${i18n.t('ui.pi_suppr_d')}</small></span>` +
      `<button type="button" class="key win-btn" data-pi-no>${i18n.t('ui.non')}</button><button type="button" class="key win-btn pis-yes" data-pi-yes="${esc(n.id)}">${i18n.t('ui.supprimer_3')}</button></div>`
    : `<div class="pis-item"><button type="button" class="pis-row" data-pi-open="${esc(n.id)}"><span class="pis-ico" aria-hidden="true"></span><span class="pis-t"><b>${esc(piTitle(n))}</b>` +
      `<small>${esc(piWho(n.by) + ' · ' + piDate(n.mt))}</small></span><span class="lbl pis-n">${esc(piCount(n))}</span></button>` +
      `<button type="button" class="pis-del" data-pi-del="${esc(n.id)}" aria-label="${i18n.t('ui.pi_supprimer_n', esc(piTitle(n)))}" title="${i18n.t('ui.pi_supprimer')}">${phSvg('trash', 20)}</button></div>`).join('')
    : `<div class="win-msg">${i18n.t('ui.pi_aucun')}</div>`) +
    (bin.length ? `<button type="button" class="pis-bin-t" data-pi-bin aria-expanded="${pi.list.bin}">${i18n.t('ui.pi_supprimes', bin.length)}</button>` +
      (pi.list.bin ? `<div class="pis-bin"><div class="lbl pis-bin-d">${i18n.t('ui.pi_supprimes_d')}</div>` + bin.map((n) =>
        `<div class="pis-row pis-gone"><span class="pis-t"><b>${esc(piTitle(n))}</b><small>${esc(i18n.t('ui.pi_supprime_le', piDate(n.gone)))}</small></span>` +
        `<button type="button" class="key win-btn" data-pi-undel="${esc(n.id)}">${i18n.t('ui.pi_restaurer')}</button></div>`).join('') + '</div>' : '') : '');
  setText(el.querySelector('.pis-sub'), rows.length ? (i18n.many(rows.length) ? i18n.t('ui.pi_n_notes', rows.length) : i18n.t('ui.pi_n_note', rows.length)) : '');
  if (html === pi.list.sig) return;
  pi.list.sig = html;
  el.querySelector('.pis-rows').innerHTML = html;
}
// Clicks on a note: only its controls act (never the body: text selection, links, copy buttons keep their own behaviour)
world.addEventListener('click', (e) => {
  const row = e.target.closest('.pislist [data-pi-open]'); if (row) { openNoteWin(row.dataset.piOpen); return; }
  if (e.target.closest('.pislist [data-pi-bin]')) { pi.list.bin = !pi.list.bin; renderPiList(); return; }
  const dl = e.target.closest('.pislist [data-pi-del]');
  if (dl) { pi.list.ask = dl.dataset.piDel; renderPiList(); pi.list.el.querySelector('[data-pi-no]')?.focus({ preventScroll: true }); return; }
  if (e.target.closest('.pislist [data-pi-no]')) { pi.list.ask = null; renderPiList(); return; }
  const yes = e.target.closest('.pislist [data-pi-yes]');
  if (yes) { pi.list.ask = null; renderPiList(); piDeleteNote(yes.dataset.piYes); return; }
  const un = e.target.closest('.pislist [data-pi-undel]');
  if (un) { un.disabled = true; piPost([{ op: 'undel', id: un.dataset.piUndel }]).then(() => toast(i18n.t('ui.pi_restaure')), (er) => { un.disabled = false; toast(i18n.t('ui.pi_err', er.message)); }); return; }
  if (e.target.closest('.pislist .pis-new')) { piNewAtView(); return; }
  const el = e.target.closest('.piwin'); if (!el) return;
  const id = el.dataset.obj;
  const b = e.target.closest('button'); if (!b || !el.contains(b)) return;
  const menu = el.querySelector('.pi-menu');
  if (b.classList.contains('pi-edit')) piEdit(id);
  else if (b.classList.contains('pi-more')) { menu.hidden = !menu.hidden; b.setAttribute('aria-expanded', String(!menu.hidden)); if (!menu.hidden) menu.querySelector('button').focus({ preventScroll: true }); }
  else if (b.classList.contains('pi-del')) { menu.hidden = true; piAsk(id, 'del', () => piDelete(id)); }
  else if (b.classList.contains('pi-cancel')) piCancel(id);
});
world.addEventListener('submit', (e) => { const f = e.target.closest('.pi-form'); if (!f) return; e.preventDefault(); piSave(f.closest('.piwin').dataset.obj); });
world.addEventListener('keydown', (e) => {
  const el = e.target.closest?.('.piwin'); if (!el) return;
  if (e.target.closest('.pi-face') && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); winMin(el.dataset.obj, false); return; }
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && e.target.closest('.pi-form')) { e.preventDefault(); piSave(el.dataset.obj); return; }
  if (e.key === 'Enter' && !e.isComposing && e.target.matches('.pi-in-t')) { e.preventDefault(); el.querySelector('.pi-in-b').focus(); return; } // title: Enter goes to the text, never saves
  if (e.key === 'Escape' && !el.querySelector('.pi-menu').hidden) { e.stopPropagation(); el.querySelector('.pi-menu').hidden = true; }
});
// Folded square: a click unfolds it, a drag moves it. The mouse drag captures the pointer on #vp (setPointerCapture), so
// the click is targeted at #vp: the face is found under the pointer, like the dblclick handler does
world.addEventListener('pointerdown', (e) => { const f = e.target.closest?.('.pi-face'); if (f) f._at = [e.clientX, e.clientY]; }, true);
vp.addEventListener('click', (e) => {
  const f = e.target.closest?.('.pi-face') || (e.target === vp ? document.elementFromPoint(e.clientX, e.clientY)?.closest('.pi-face') : null);
  if (!f) return;
  const at = f._at; f._at = null;
  if (at && Math.hypot(e.clientX - at[0], e.clientY - at[1]) > 4) return; // end of a drag
  const sel = getSelection(); if (!sel.isCollapsed && f.contains(sel.anchorNode)) return; // end of a text selection
  winMin(f.closest('.piwin').dataset.obj, false);
});
document.addEventListener('pointerdown', (e) => {
  for (const m of world.querySelectorAll('.pi-menu:not([hidden])')) if (!m.parentNode.contains(e.target) || !e.target.closest('.pi-menu,.pi-more')) { m.hidden = true; m.parentNode.querySelector('.pi-more')?.setAttribute('aria-expanded', 'false'); }
}, { capture: true, passive: true });
// Fold of all windows ("–" / "+"): header bar only (PC; nothing on
// phone), kept in the layout (wins[id].min). Content left in place (display:none); content rewritten
// during the fold (meeting thread, Memory...) would lose its position: noted at fold, restored at unfold (left at bottom = at bottom).
function winMin(id, on) {
  const w = wins[id], el = objs.get(id); if (!w || !el || !!w.min === !!on) return;
  if (on && id === fullId) winFull(null);
  delete w.auto; // folded: taken in hand (box threshold)
  if (on) {
    el._scr = [...el.querySelectorAll('*')].filter((n) => n.scrollTop || n.scrollLeft)
      .map((n) => [n, n.scrollTop, n.scrollLeft, n.scrollTop + n.clientHeight >= n.scrollHeight - 4]);
    w.min = true;
  } else delete w.min;
  minSync(id);
  const mt = MOD.types[w.type]; // window of a module: told about the fold
  if (mt?.min) { try { mt.min(id, !!on); } catch (e) { console.error('module', mt.module, id, e); } }
  if (!on && el._scr) { for (const [n, t, l, end] of el._scr) { n.scrollTop = end ? n.scrollHeight : t; n.scrollLeft = l; } el._scr = null; }
  drawMini(); save();
}
function minSync(id) {
  const el = objs.get(id), on = !!wins[id]?.min, b = el?.querySelector('.win-min'); if (!el) return;
  el.classList.toggle('min', on);
  if (!on) wake(id);
  if (!b) return;
  b.dataset.t ??= b.title;
  b.innerHTML = MIN_ICO(!on); b.setAttribute('aria-label', on ? i18n.t('ui.deplier') : i18n.t('ui.reduire')); b.title = on ? i18n.t('ui.deplier') : b.dataset.t;
}
world.addEventListener('click', (e) => { const b = e.target.closest('.win-min'); if (b) { const id = b.closest('[data-obj]').dataset.obj; winMin(id, !wins[id]?.min); } });
// ---------- full screen of a window, inside the app ----------
// Button "Full screen" (FULL_BTN) of the windows that show a content (file, report); again or Esc: back to the size and place
// of before. Styles only (class full on the window, winfull on <html>: app.css): the element is not moved in the page, so
// frame, player, text being typed and scroll go on. Not the browser's own full screen, which would leave the toast,
// the viewer and the dictation unusable behind. Never entered by itself. View, places and sizes (V, pos, wins) are not touched.
// Phone: no button, the panel of a window already fills the screen. docs/desk-fullscreen.md
let fullBack = null, fullSeen = []; // fullBack: scroll of before; fullSeen: windows arrived behind
function winFull(id) {
  if (id === fullId || (id && (isPhone() || !objs.get(id)?.querySelector('.win-full')))) return;
  if (fullId) {
    const el = objs.get(fullId), keep = scrollKeep(el), back = fullBack;
    fullId = fullBack = null; fullSeen = [];
    el.classList.remove('full'); el.querySelector('.win-new')?.remove(); fullBtn(el, false);
    document.documentElement.classList.remove('winfull');
    keep(back);
    drawMini();
  }
  if (!id) return;
  winMin(id, false); toFront(id); hideTip(); stopAnim();
  clearTimeout(peekT); peekT = 0; // preview: no longer closed by the pointer
  const el = objs.get(id), keep = scrollKeep(el);
  fullId = id;
  document.documentElement.classList.add('winfull'); el.classList.add('full'); fullBtn(el, true);
  fullBack = keep();
  save();
}
function fullBtn(el, on) {
  const b = el.querySelector('.win-full');
  b.textContent = on ? i18n.t('ui.ecran_plein_quitter') : i18n.t('ui.ecran_plein');
  b.setAttribute('aria-pressed', String(on));
}
// Reading position across a change of width: the block at the top of each scrolled area stays there. Returns the function
// to call after the change; back = what it returned the previous time: area not scrolled since → exactly as it was then.
function scrollKeep(el) {
  const at = [...el.querySelectorAll('*')].filter((n) => n.scrollTop || n.scrollLeft).map((n) => {
    const top = n.getBoundingClientRect().top;
    let a = null;
    for (let p = n, c; (c = [...p.children].find((x) => x.getBoundingClientRect().bottom > top + 1)); p = c) { a = c; if (c.getBoundingClientRect().top >= top) break; }
    const r = a?.getBoundingClientRect();
    return { n, a, f: r?.height ? (top - r.top) / r.height : 0, top: n.scrollTop, left: n.scrollLeft };
  });
  return (back) => {
    for (const s of at) {
      const b = back?.find((x) => x.n === s.n), r = s.a?.getBoundingClientRect(), o = s.n.getBoundingClientRect();
      if (b && Math.abs(b.now - s.top) < 2) { s.n.scrollTop = b.top; s.n.scrollLeft = b.left; }
      else if (r) s.n.scrollTop += (r.top + s.f * r.height - o.top) / (o.width / s.n.offsetWidth || 1);
    }
    return at.map((s) => ({ n: s.n, top: s.top, left: s.left, now: s.n.scrollTop }));
  };
}
// Window arrived by itself behind the one in full screen: said in its bar until it is left; a click goes to the last one
function fullNews(id) {
  if (id) fullSeen = [...fullSeen.filter((x) => x !== id), id];
  fullSeen = fullSeen.filter((x) => objs.has(x));
  const btn = objs.get(fullId).querySelector('.win-full'), n = fullSeen.length;
  let b = btn.parentNode.querySelector('.win-new');
  if (!n) { b?.remove(); return; }
  if (!b) { b = Object.assign(document.createElement('button'), { type: 'button', className: 'key win-btn win-new' }); btn.before(b); }
  b.textContent = i18n.many(n) ? i18n.t('ui.fenetres_arrivees', n) : i18n.t('ui.fenetre_arrivee', n);
  b.title = i18n.t('ui.fenetre_arrivee_aide');
}
world.addEventListener('mousedown', (e) => { if (e.target.closest('.win-full') && isField(document.activeElement)) e.preventDefault(); }); // the field being typed in keeps the cursor
world.addEventListener('click', (e) => {
  const b = e.target.closest('.win-full,.win-new'); if (!b) return;
  if (b.matches('.win-new')) { refocus(fullSeen.at(-1)); return; }
  const id = b.closest('[data-obj]').dataset.obj;
  winFull(id === fullId ? null : id);
  fullAt = fullId ? performance.now() : 0;
});
// Double-click on the button: its second click would land on what has just come under the pointer (image, link)
let fullAt = 0;
for (const ev of ['click', 'dblclick']) world.addEventListener(ev, (e) => { if (e.detail > 1 && fullAt && performance.now() - fullAt < 600) { e.preventDefault(); e.stopPropagation(); } }, true);
document.addEventListener('keydown', (e) => { // after the viewer, the dictation and the small forms, which keep their Esc
  if (e.key !== 'Escape' || !fullId || e.defaultPrevented || e.isComposing) return;
  e.preventDefault(); winFull(null);
});
// Windows open before the reload (the file comes from the homelab cache, otherwise re-copied)
// Restoration: an invalid entry of the layout (shared between PCs) is forgotten instead of stopping the script
const CORE_TYPES = new Set(['aside', 'task', 'mem', 'hist', 'jr', 'report', 'box', 'pile', 'mbox', 'meeting', 'talks', 'talk', 'decision', 'decide', 'todo', 'gal', 'update', 'note', 'pis', 'mindmap']);
function restoreWin(id, w) {
  if (w.type && !CORE_TYPES.has(w.type)) { MOD.parked.push(id); return; } // module window: reopened once its script ran (modLoad)
  if (w.type === 'aside') { delete wins[id]; delete pos[id]; } else if (w.type === 'task') openTaskWin(w.task, true); else if (w.type === 'mem') openMemWin(true); else if (w.type === 'hist') openHistWin(true); else if (w.type === 'jr') openJrWin(true);
  else if (w.type === 'report') openReportWin(w.task, true); else if (w.type === 'box' || w.type === 'pile') openBoxWin(true, false, id);
  else if (w.type === 'mbox') { /* Director box: built at the first /api/boxes (mbSync) */ }
  else if (w.type === 'meeting') { if (w.meeting) openMeetWin(w.meeting, true); else { delete wins[id]; delete pos[id]; } }
  else if (w.type === 'talks') openTalksWin(true);
  else if (w.type === 'talk') { if (w.talk) openTalkWin(w.talk, true); else { delete wins[id]; delete pos[id]; } }
  else if (w.type === 'decision') { delete wins[id]; delete pos[id]; order = order.filter((o) => o !== id); layMigrated = true; } // window of one decision (before the "To decide" window): removed, never shown
  else if (w.type === 'decide') { if (isPhone()) { delete wins[id]; delete pos[id]; } else openDecWin(null, true); } // rebuilt now, emptied / closed at the 1st poll if nothing is pending
  else if (w.type === 'todo') openTodoWin(true);
  else if (w.type === 'update') openUpdWin(true);
  else if (w.type === 'gal') openGalWin({ id: w.msg, files: w.files }, true);
  else if (w.type === 'note') { if (w.draft || !w.note) { delete wins[id]; delete pos[id]; } else openNoteWin(w.note, true); } // draft never created: forgotten; missing note: closed at the 1st read (piSync)
  else if (w.type === 'pis') openPisWin(true);
  else if (w.type === 'mindmap') { if (w.map) MMUI.openCard(w.map, true); else { delete wins[id]; delete pos[id]; } } // map gone: closed at the 1st read (MMUI sync)
  else openWin(w, true);
}
BV.init(); // decision cards (decision-view.js): drafts of the last load, loading of the pictures and videos
MMUI.init(); // mind maps (mindmap-ui.js): keyboard / mouse wiring of the card and of the unfolded map
// Each opener writes its own entry again: what it does not know is put back here (auto: placed on its own and not yet taken
// in hand, otherwise the count of BOX_AT would start again from zero at each load)
for (const [id, w] of Object.entries(wins)) {
  try { restoreWin(id, w); if (w.auto && wins[id]) wins[id].auto = true; } catch (e) { console.error(i18n.t('ui.bureau_fenetre_non_restauree_d', id), e); delete wins[id]; delete pos[id]; }
}
// Thumbnail impossible (PC off, file missing...): keep the chip with the name
document.addEventListener('error', (e) => { const b = e.target.closest?.('.att-img'); if (b) b.classList.add('att-broken'); }, true);

// Markdown document re-copied by Maestro (FICHIER: line), or any file of an OUVRIR: / OPEN: line (f.open, any format):
// opened only once in its window, without reopening old messages (new browser); closed, it reopens via its attachment.
const DOCS_FRESH = 30 * 60e3;
function autoDocs() {
  const done = new Set(autoList('doc') || []), add = [];
  let opened = false;
  const docKey = (it, f) => (f.rel ? `${it.id}|${f.rel}` : `${it.id}|${f.task}|${f.n}`);
  for (const it of D.chat) {
    if (it.k !== 'maestro' || !it.files) continue;
    const gal = galOf(it); // several images to open: one gallery window, all its images marked
    if (gal) {
      const fresh = gal.map((f) => docKey(it, f)).filter((k) => !done.has(k));
      if (fresh.length) {
        for (const k of fresh) { done.add(k); add.push(k); }
        const g = { id: it.id, files: gal.map(galFile) }, gid = GAL_PFX + it.id;
        if (Date.now() - Date.parse(it.ts) < DOCS_FRESH && !boxHas(gid) && !mbWhere(gid)) { opened = true; autoOpen({ k: 'gal', id: it.id, files: g.files, at: Date.now() }, () => openGalWin(g, false, true)); }
      }
    }
    for (const f of it.files) {
      if (gal && f.kind === 'image') continue; // in the gallery
      const key = docKey(it, f);
      if (!(MD_EXT.has(f.ext) || f.open) || done.has(key)) continue;
      done.add(key); add.push(key);
      const g = { ...f, inline: !!f.inline }; // already filed (new version of a document in a box): the box is authoritative
      if (Date.now() - Date.parse(it.ts) < DOCS_FRESH && !boxHas(winId(g)) && !mbWhere(winId(g))) { opened = true; autoOpen({ k: 'file', f: g, at: Date.now() }, () => openWin(g, false, true)); }
    }
  }
  if (add.length) autoMark('doc', add, !opened);
}

let toastTimer = 0;
function toast(text) { const el = $('#toast'); el.onmouseenter = el.onmouseleave = null; el.textContent = text; el.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 5000); }
// ---------- copy: code block button, click on short inline code ----------
// Clipboard API (https); otherwise (http://homelab:8740) execCommand on a selection, and failing that
// the text stays selected with "Ctrl+C to copy".
const MD_ROOT = '.b-mae,.win-md,.q-text,.twin-md,.mem-md,.af-st,.pi-md';
let cpTip = null, cpTipTimer = 0;
function cpBubble(el, text) {
  if (!cpTip) { cpTip = document.createElement('div'); cpTip.className = 'cp-tip'; cpTip.setAttribute('role', 'status'); document.body.append(cpTip); }
  const r = el.getBoundingClientRect();
  cpTip.textContent = text; cpTip.hidden = false;
  const k = setUiZoom(cpTip, anchorK(el)), w = cpTip.offsetWidth * k, h = cpTip.offsetHeight * k;
  cpTip.style.left = Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2)) / k + 'px';
  cpTip.style.top = (r.top - h - 8 < 4 ? r.bottom + 8 : r.top - h - 8) / k + 'px';
  clearTimeout(cpTipTimer); cpTipTimer = setTimeout(() => { cpTip.hidden = true; }, text === i18n.t('ui.copie_2') ? 1500 : 4000);
}
function selectNode(node) {
  const sel = getSelection(), rg = document.createRange();
  rg.selectNodeContents(node); sel.removeAllRanges(); sel.addRange(rg);
  return sel;
}
async function copyText(text, node) {
  if (navigator.clipboard?.writeText && isSecureContext) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* refus : repli */ }
  }
  const sel = selectNode(node);
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  if (ok) sel.removeAllRanges();
  return ok;
}
async function copyFrom(src, node, anchor, done) {
  const ok = await copyText(src.textContent, node);
  if (ok) { done?.(); cpBubble(anchor, i18n.t('ui.copie_2')); } else { selectNode(node); cpBubble(anchor, i18n.t('ui.ctrl_c_pour_copier')); }
}
document.addEventListener('click', (e) => {
  const btn = e.target.closest('.cb-copy');
  if (btn) {
    e.preventDefault(); e.stopPropagation();
    const pre = btn.parentElement.querySelector('pre');
    copyFrom(pre, pre, btn, () => {
      btn.classList.add('ok'); btn.title = i18n.t('ui.copie_2');
      clearTimeout(btn._t); btn._t = setTimeout(() => { btn.classList.remove('ok'); btn.title = i18n.t('ui.copier_d'); }, 1500);
    });
    return;
  }
  // Short inline code (file name, command): a simple click copies it; a selection in
  // progress (drag, double-click) is left as is.
  const code = e.target.closest('code');
  if (!code || code.closest('pre,a,button') || !code.closest(MD_ROOT)) return;
  const t = code.textContent;
  if (!t.trim() || t.length > 200 || e.detail > 1 || !getSelection().isCollapsed) return;
  copyFrom(code, code, code, () => { code.classList.add('cp-done'); setTimeout(() => code.classList.remove('cp-done'), 1500); });
});

// ---------- envoyer ----------
const pending = []; // sent messages not yet seen in the transcript: {text, at, known (ids already there), ok, okAt}
// Accepted but never seen, while Maestro has replied since: after 3 min, no longer greyed
// ("sent (unconfirmed)"); forgotten after 30 min
const PENDING_UNSURE = 180000;
// Comparison ignoring whitespace (the server already strips paste tags from long messages)
const norm = (t) => t.replace(/\s+/g, ' ').trim();
async function post(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(d.error || i18n.t('ui.erreur_http_d', r.status)); e.status = r.status; e.sent = d.sent; e.data = d; throw e; }
  return d;
}
// Send without a clear response (desk restarted during sending, proxy error, 503 "not taken"
// while the message arrives late): ask the server whether it reached the transcript,
// every 2 s for 40 s. Seen → sent (the text never returns to the field).
const SEND_CHECK_MS = 40000;
async function sentAfterAll(p) {
  const end = Date.now() + SEND_CHECK_MS;
  while (Date.now() < end) {
    await new Promise((res) => setTimeout(res, 2000));
    if (p.seen) return true; // already seen in the conversation
    try { if ((await post('/api/send/check', { text: p.text, age: (Date.now() - p.at) / 1000 })).seen) return true; } catch (e) { /* desk not back yet */ }
  }
  return false;
}
// withPieces: attach the pieces from the input field, sent first to the homelab then cited
// by their path after the text, one "[pièce jointe : …]" line each (Maestro reads them)
// Result: true = message sent (the field stays empty); false = not sent (error message shown,
// the caller gives the text back to the field with giveBack)
// fixes: replacements from the corrections list made by dictation ([{de, vers}], see dictFixes), and {said} per reviewed dictation;
// the desk cites to Maestro those still visible in the text, hidden from the Director
// withPieces: true = the console's pieces; an input element = the pieces pasted into that dictation field (fieldPieces)
// external: parts of the text the user did not write (option label, ticket title, quote), in order, exactly as in the
// text: the desk server frames them for the Producer (dispatch/guard.py mark), the message shown stays the same
// kept: the caller keeps the text where it was typed or chosen (answer card, "To do", suggestion): the failure message
// does not say that it went back to the input box
async function send(text, withPieces, fixes, external, kept) {
  text = text.trim();
  const fid = withPieces instanceof Element ? withPieces.id : '', fld = fid ? () => { const i = fpEl(fid); if (i) fpRender(i); } : null;
  const list = fid ? fpList(fid).slice() : withPieces === true ? pieces.slice() : [];
  if (!text && !list.length) return false;
  if (sending) { toast(kept ? i18n.t('ui.envoi_deja_en_cours') : i18n.t('ui.envoi_deja_en_cours_texte_remis')); return false; }
  sending = true;
  try {
    if (list.length) {
      try { for (const p of list) if (!p.up) await uploadPiece(p, fld || renderPieces); } catch (e) { toast(i18n.t('ui.piece_jointe_non_envoyee_d', e.message)); return false; }
      text = [text, ...list.map((p) => i18n.marker('attachment', p.up.path))].filter(Boolean).join('\n');
    }
    const p = { text, at: Date.now(), known: new Set(D ? D.chat.map((it) => it.id) : []), ok: false };
    pending.push(p); renderChat(true);
    try { await post('/api/send', { text, ...(fixes?.length ? { fixes } : {}), ...(external?.length ? { external } : {}) }); } catch (e) {
      // Safe failure (refused, Maestro stopped, desk restarting): nothing was sent. Otherwise: verify
      let arrived = false;
      if (e.sent !== false) { p.checking = true; renderChat(true); arrived = await sentAfterAll(p); }
      if (!arrived) {
        if (pending.includes(p)) pending.splice(pending.indexOf(p), 1);
        renderChat(true);
        const why = e.status ? e.message : i18n.t('ui.bureau_injoignable_d');
        toast(kept ? i18n.t('ui.message_non_envoye_raison', why) : i18n.t('ui.message_non_envoye_d', why, isPhone() ? i18n.t('ui.texte_garde_dans_la_relecture') : i18n.t('ui.texte_remis_dans_la_zone_de')));
        return false;
      }
    }
    p.ok = true; p.okAt = Date.now(); p.checking = false; renderChat(true);
    if (fid) fpDrop(fid, list); else list.forEach(dropPiece);
    return true;
  } finally { sending = false; renderPieces(); fld?.(); }
}
// Send failure: the text returns to the field, before anything the Director may have retyped in the meantime
let backExt = []; // external parts of a text given back: sent with it again, unless edited (the server skips what it does not find)
function giveBack(text, external) {
  if (external) backExt = external;
  const cur = msgEl.value.trim();
  msgEl.value = cur && cur !== text.trim() ? text.trim() + '\n' + cur : text;
  autosize();
}
$('#composer').addEventListener('submit', async (e) => {
  e.preventDefault();
  // During dictation: Send (button or Enter) stops the mic and sends the transcription without a pop-up
  if (rec && CX === consoleTarget) { audioCtx(); rec.direct = true; rec.recorder.stop(); return; }
  if (dictDirect && CX === consoleTarget) return toast(i18n.t('ui.dictee_en_cours_de_transcription_elle'));
  const text = msgEl.value, wasDictated = dictPrefix, fixes = dictFixes;
  msgEl.value = ''; autosize();
  // Text from a dictation (even edited): prefixed on send, not in the field
  if (await send(text.trim() && wasDictated ? wasDictated + text.trim() : text, true, wasDictated ? fixes : [], backExt.filter((x) => text.includes(x)))) { dictPrefix = ''; dictFixes = []; backExt = []; }
  else if (text.trim()) { giveBack(text); dictPrefix = wasDictated; dictFixes = fixes; } // real failure only: nothing was sent
});

// ---------- attachments: Ctrl+V, drag and drop, paperclip ----------
const PIECE_MAX = 20 * 1024 * 1024, PIECES_MAX = 10;
const PIECE_EXT = new Set(['png', 'jpg', 'jpeg', 'jpe', 'gif', 'webp', 'bmp', 'pdf', 'html', 'css', 'java', 'go', ...MD_EXT, ...TEXT_EXT]);
const MIME_EXT = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/gif': 'gif', 'image/webp': 'webp', 'image/bmp': 'bmp', 'application/pdf': 'pdf', 'text/plain': 'txt' };
const pieces = []; // {id, file, name, ext, url (local preview), up (server response once sent), busy}
let sending = false, pieceSeq = 0;
const pjEl = $('#pj'), pjFile = $('#pj-file');
const sizeTxt = (n) => (n < 1024 ? i18n.t('ui.taille_o_d', n) : n < 1048576 ? i18n.t('ui.taille_ko_d', Math.round(n / 1024)) : i18n.t('ui.taille_mo_d', (n / 1048576).toLocaleString(i18n.locale, { minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false })));
// Pieces of a list (console: pieces; free discussion: tw.pieces): name, type, size checked before sending
function piecesAdd(list, fileList) {
  for (const file of fileList) {
    if (list.length >= PIECES_MAX) { toast(i18n.t('ui.pieces_jointes_au_plus_par_message', PIECES_MAX)); break; }
    const ext = (/\.([^.]+)$/.exec(file.name || '') || [])[1]?.toLowerCase() || MIME_EXT[file.type] || '';
    const name = /\.[^.]+$/.test(file.name || '') && !/^image\.\w+$/.test(file.name) ? file.name : (file.type.startsWith('image/') ? 'capture' : 'fichier') + (ext ? '.' + ext : '');
    if (!PIECE_EXT.has(ext)) { toast(i18n.t('ui.type_refuse_images_pdf_texte_ou', name)); continue; }
    if (file.size > PIECE_MAX) { toast(i18n.t('ui.piece_trop_grosse_d', name, sizeTxt(file.size))); continue; }
    if (!file.size) { toast(i18n.t('ui.fichier_vide', name)); continue; }
    list.push({ id: ++pieceSeq, file, name, ext, url: file.type.startsWith('image/') ? URL.createObjectURL(file) : '' });
  }
}
function addPieces(fileList) { piecesAdd(pieces, fileList); renderPieces(); }
function dropPiece(p) {
  const i = pieces.indexOf(p); if (i < 0) return;
  pieces.splice(i, 1);
  if (p.url) URL.revokeObjectURL(p.url);
}
function renderPieces() {
  setTimeout(renderSugg); // an attachment hides the suggestion
  pjEl.hidden = !pieces.length;
  pjEl.innerHTML = pjHtml(pieces, 'data-pj', sending);
}
// Send a piece to the homelab (POST /api/upload) → p.up = {rel, path, ...}; render: redraw of its strip
async function uploadPiece(p, render = renderPieces) {
  p.busy = true; render();
  try {
    const r = await fetch('/api/upload', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1', 'X-Filename': encodeURIComponent(p.name) }, body: p.file });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(`${p.name} : ${d.error || i18n.t('ui.erreur_http_d', r.status)}`);
    p.up = d;
  } finally { p.busy = false; render(); }
}
pjEl.addEventListener('click', (e) => {
  const x = e.target.closest('[data-pj]'); if (!x || sending) return;
  const p = pieces.find((q) => q.id === +x.dataset.pj);
  if (p) { dropPiece(p); renderPieces(); msgEl.focus(); }
});
$('#pj-add').onclick = () => pjFile.click();
pjFile.addEventListener('change', () => { addPieces(pjFile.files); pjFile.value = ''; msgEl.focus(); });
// Ctrl+V of an image or files; if there is also text (spreadsheet, word processor), the text is what gets pasted
// (clipFiles: null when the paste is text or holds no file; then the browser pastes as usual)
function clipFiles(e) {
  const cd = e.clipboardData; if (!cd || cd.types.includes('text/plain')) return null;
  const fl = [...cd.files];
  if (!fl.length) for (const it of cd.items || []) if (it.kind === 'file') { const f = it.getAsFile(); if (f) fl.push(f); }
  return fl.length ? fl : null;
}
msgEl.addEventListener('paste', (e) => { const fl = clipFiles(e); if (fl) { e.preventDefault(); addPieces(fl); } });
// Strip of thumbnails of a piece list (console, discussion, dictation field): attr = data attribute of the × button
const pjHtml = (list, attr, off) => list.map((p) => `<div class="pj-it${p.busy ? ' busy' : ''}" title="${esc(p.name)}">` +
  (p.url ? `<img alt="" src="${p.url}">` : `<span class="att-ico">${esc(p.ext.slice(0, 4).toUpperCase())}</span>`) +
  `<span class="pj-t"><span class="att-name">${esc(p.name)}</span><span class="pj-s">${p.busy ? i18n.t('ui.envoi_2') : p.up ? i18n.t('ui.envoyee') : sizeTxt(p.file.size)}</span></span>` +
  `<button type="button" class="pj-x" ${attr}="${p.id}" aria-label="${i18n.t('ui.retirer', esc(p.name))}" title="${i18n.t('ui.retirer_2')}"${off ? ' disabled' : ''}>×</button></div>`).join('');
// Ctrl+V of an image in a [data-dict] field whose kind takes pieces (DICT_KINDS[k].pieces; docs/architecture.md):
// same pieces as the console (piecesAdd, uploadPiece, one attachment line each, sent by send(text, input)), kept
// per field id across re-renders of the card (fieldPieces), strip .fld-pj under the field. A field with its own
// paste handler (discussion, module) has already called preventDefault: left alone.
const fieldPieces = new Map(); // input id → pieces
let fieldSeq = 0;
const fpList = (id) => fieldPieces.get(id) || [];
function fpRender(inp) {
  const list = fpList(inp.id), wrap = inp.closest('[data-dict]'); if (!wrap) return;
  let box = wrap.nextElementSibling?.classList.contains('fld-pj') ? wrap.nextElementSibling : null;
  if (!box && !list.length) return;
  if (!box) { box = Object.assign(document.createElement('div'), { className: 'pj fld-pj' }); wrap.after(box); }
  box.hidden = !list.length; box.dataset.fpj = inp.id;
  box.innerHTML = pjHtml(list, 'data-fpj-x', sending);
}
// HTML of the strip at the render of a field (dictField): pieces pasted before a re-render stay in sight
function fpStrip(input) {
  const id = /\bid="([^"]+)"/.exec(input)?.[1], list = id ? fieldPieces.get(id) : null;
  return list?.length ? `<div class="pj fld-pj" data-fpj="${esc(id)}">${pjHtml(list, 'data-fpj-x', sending)}</div>` : '';
}
function fpDrop(id, list) {
  const all = fieldPieces.get(id); if (!all) return;
  for (const p of list) { const i = all.indexOf(p); if (i >= 0) { all.splice(i, 1); if (p.url) URL.revokeObjectURL(p.url); } }
  if (!all.length) fieldPieces.delete(id);
}
const fpEl = (id) => document.getElementById(id);
// Pieces of a field that goes to a worker (follow, meet, ctx): uploaded, then their "date/name" go in the request
// as `attachments`; the desk copies them to the PC (web/app.py worker_attachments). fpDrop(id, list) after success.
async function fpUp(inp) {
  const list = fpList(inp.id).slice();
  for (const p of list) if (!p.up) await uploadPiece(p, () => fpRender(inp));
  return { list, att: list.length ? { attachments: list.map((p) => p.up.rel) } : {} };
}
document.addEventListener('paste', (e) => {
  if (e.defaultPrevented) return;
  const inp = e.target.closest?.('[data-dict] input, [data-dict] textarea'); if (!inp) return;
  if (!DICT_KINDS[inp.closest('[data-dict]').dataset.dict]?.pieces) return;
  const fl = clipFiles(e); if (!fl) return;
  e.preventDefault();
  if (!inp.id) inp.id = 'fld-' + ++fieldSeq;
  const list = fieldPieces.get(inp.id) || [];
  piecesAdd(list, fl);
  if (list.length) fieldPieces.set(inp.id, list);
  fpRender(inp);
});
document.addEventListener('click', (e) => {
  const x = e.target.closest('[data-fpj-x]'); if (!x || sending) return;
  const id = x.closest('[data-fpj]')?.dataset.fpj, p = fpList(id).find((q) => q.id === +x.dataset.fpjX);
  if (!p) return;
  fpDrop(id, [p]);
  const inp = fpEl(id); if (inp) { fpRender(inp); inp.focus({ preventScroll: true }); }
});
// Drag and drop onto the console; elsewhere, the browser would open the file in place of the desk
const conEl = $('#o-console');
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes(i18n.t('ui.files'));
for (const t of ['dragenter', 'dragover']) conEl.addEventListener(t, (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; conEl.classList.add('drop'); });
conEl.addEventListener('dragleave', (e) => { if (!conEl.contains(e.relatedTarget)) conEl.classList.remove('drop'); });
conEl.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); conEl.classList.remove('drop'); addPieces(e.dataTransfer.files); msgEl.focus(); });
window.addEventListener('dragover', (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener('drop', (e) => { if (hasFiles(e)) e.preventDefault(); });
const touchKb = matchMedia('(pointer: coarse)');
// Phone: keyboard button = restores the text field (hidden by default), dictation tucks away
$('#kb-btn').addEventListener('click', () => {
  const c = $('#composer'), on = c.classList.toggle('typing');
  $('#kb-btn').setAttribute('aria-pressed', on);
  if (on) { msgEl.focus(); msgEl.setSelectionRange(msgEl.value.length, msgEl.value.length); } else msgEl.blur();
});
msgEl.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(isPhone() && touchKb.matches)) { e.preventDefault(); $('#composer').requestSubmit(); } });
// Help text of input fields on one line: Chromium ignores text-overflow on
// ::placeholder (hard cut) → "…" set here at the field's usable width, redone on resize and once
// fonts are loaded; full text in data-ph
const phCtx = document.createElement('canvas').getContext('2d');
const phRO = new ResizeObserver((es) => es.forEach((e) => fitPh(e.target)));
function setPh(el, text) {
  if (!el) return;
  if (!el.dataset.ph) phRO.observe(el);
  // Same text and font as last time: nothing measured (called at every reading; resizes go through phRO)
  const k = text + (el.classList.contains('ghost') ? '' : '');
  if (el._phk === k) return;
  el._phk = k; el.dataset.ph = text; fitPh(el);
}
document.fonts?.addEventListener?.('loadingdone', () => document.querySelectorAll('[data-ph]').forEach(fitPh)); // web font arrived: refit
function fitPh(el) {
  const full = el.dataset.ph, s = getComputedStyle(el);
  const w = el.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - 2;
  if (!full || !el.clientWidth) return; // hidden: redone when the field takes its size
  phCtx.font = `${el.classList.contains('ghost') ? 'italic ' : ''}${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  let t = full;
  if (phCtx.measureText(full).width > w) {
    let lo = 0, hi = full.length;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (phCtx.measureText(full.slice(0, m).trimEnd() + '…').width <= w) lo = m; else hi = m - 1; }
    t = full.slice(0, lo).trimEnd() + '…';
    if (phCtx.measureText(t).width > w) t = ''; // not even "…"
  }
  if (el.placeholder !== t) el.placeholder = t;
}
document.fonts?.ready.then(() => document.querySelectorAll('textarea[data-ph]').forEach(fitPh));
function autosize(el = msgEl) { if (el.tagName !== 'TEXTAREA') return; el.style.height = 'auto'; el.style.height = Math.min(220, el.scrollHeight + 2) + 'px'; }
msgEl.addEventListener('input', () => { autosize(); if (!msgEl.value.trim()) { dictPrefix = ''; dictFixes = []; } });
// Mobile keyboard: the map slides to keep the input field above the keyboard (visualViewport)
function keepComposerVisible() {
  const vv = window.visualViewport;
  if (!vv || document.activeElement !== msgEl || isPhone()) return; // phone: the console already follows the visible part
  const r = $('#composer').getBoundingClientRect(), top = vv.offsetTop + 8, bottom = vv.offsetTop + vv.height - 8;
  const dy = r.bottom > bottom ? Math.max(bottom - r.bottom, top - r.top) : r.top < top ? top - r.top : 0;
  const g = goal();
  if (Math.abs(dy) > 2) goView(g.x, g.y + dy, Math.exp(g.l));
}
window.visualViewport?.addEventListener('resize', keepComposerVisible);
msgEl.addEventListener('focus', () => setTimeout(keepComposerVisible, 350));
$('#stop').onclick = () => post('/api/interrupt').catch((e) => toast(i18n.t('ui.echec_d', e.message)));

// ---------- dictation ----------
// Mic: the browser records, Parakeet (homelab) transcribes, the text arrives in a pop-up:
// Validate (sent as is, prefixed "[voice]": Maestro corrects listening errors), Edit
// (in the input field) or Reject. Without a dictation service: the conversation opens on
// claude.ai / the Claude app.
const sendBtn = $('#send'), mic = $('#mic'), micCancel = $('#mic-cancel'), field = $('#field'), viz = $('#mic-viz');
const DICTATE_MAX_MS = 180000;
let rec = null; // recording in progress
let dictDirect = false; // transcription in progress of a dictation stopped by Send (send without pop-up)
let dictPrefix = ''; // "[voice]" as long as the field contains dictated text (cleared on send or if the field is emptied)
let dictFixes = []; // replacements of the field's dictations ([{de, vers}], /api/dictate), cleared with dictPrefix
// Dictation target: the console (Maestro) or a [data-dict] field (meeting, TO DECIDE, task, aside, meeting
// form: docs/modules.md#shipped-modules). Same mic, same pop-up, same corrections; only sending changes (target's send:
// send(text, fixes, prefix, direct)). One dictation at a time.
const consoleTarget = {
  name: i18n.t('html.producer'), to: i18n.t('ui.au_producer'), msg: msgEl, mic, micCancel, field, viz, sendBtn,
  get prefix() { return dictPrefix; }, set prefix(v) { dictPrefix = v; },
  get fixes() { return dictFixes; }, set fixes(v) { dictFixes = v; },
  send: (text, fixes, prefix) => send(prefix + text, true, fixes),
  give: (text) => (isPhone() ? queueMicrotask(() => { dpOpen(); dpFill(text, dictPrefix || '[voice] ', dictFixes); dictPrefix = ''; dictFixes = []; }) : giveBack(text)),
  edited: () => keepComposerVisible(),
};
let CX = consoleTarget;
// Target of a [data-dict] field: text put back in the field then sent by the form (requestSubmit: its handler
// reads the field and adds dictPrefixOf); fill without direct send: text left in the field (form to finish).
const dictTargets = new WeakMap();
function dictTarget(f) {
  let t = dictTargets.get(f);
  if (t) return t;
  const k = DICT_KINDS[f.dataset.dict] || {}, msg = f.querySelector('input,textarea'), form = f.closest('form');
  t = {
    name: k.name || '', to: k.to || '', micTitle: k.micTitle, okTitle: k.okTitle, fill: !!k.fill, msg, field: f, mic: f.querySelector('.mic'), micCancel: f.querySelector('.mic-cancel'),
    viz: f.querySelector('.mic-viz'), sendBtn: form?.querySelector('button:not([type=button])') || null, prefix: '', fixes: [],
    send: async (text, fixes, prefix, direct) => {
      if (!msg.isConnected) { toast(i18n.t('ui.dictee_perdue_le_champ_a_ete')); return true; }
      msg.value = text; t.prefix = prefix; t.fixes = fixes; if (k.grow) autosize(msg);
      if (k.fill && !direct) { msg.focus({ preventScroll: true }); msg.setSelectionRange(text.length, text.length); return true; }
      form.requestSubmit(); return true;
    },
    give: (text) => { const cur = msg.value.trim(); msg.value = cur && cur !== text.trim() ? text.trim() + (msg.tagName === 'TEXTAREA' ? '\n' : ' ') + cur : text; if (k.grow) autosize(msg); },
    edited: () => {},
  };
  dictTargets.set(f, t);
  return t;
}
// Prefix to put before the text of field el ("[voice]" if the field contains dictated text) and its corrections;
// dictClear: after a successful send
const dictPrefixOf = (el) => dictTargets.get(el?.closest('[data-dict]')) || { prefix: '', fixes: [] };
function dictClear(el) { const t = dictTargets.get(el?.closest('[data-dict]')); if (t) { t.prefix = ''; t.fixes = []; } }
// Window or form closed (el removed) during a dictation of one of its fields: recording cancelled
function dictLeave(el) {
  if (!dictReady || !el || CX === consoleTarget || !el.contains(CX.field)) return;
  if (rec && CX === rec.target) { rec.cancelled = true; rec.recorder.stop(); }
  if (dpEl.hidden && !dictDirect) CX = consoleTarget;
}
// A dictation in this container (listening, transcription or pop-up open): do not rewrite it (innerHTML)
const dictBusyIn = (el) => dictReady && CX !== consoleTarget && !!el && el.contains(CX.field) && (!!rec || dictDirect || !dpEl.hidden);
document.addEventListener('click', (e) => {
  const b = e.target.closest?.('[data-dict] .mic,[data-dict] .mic-cancel'); if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const t = dictTarget(b.closest('[data-dict]'));
  if (b.classList.contains('mic')) micClick(t); else micCancelClick(t);
}, true);
document.addEventListener('input', (e) => { if (!e.target.value?.trim?.()) dictClear(e.target); }, true);
// Send (button or Enter) while a field is listening: stops the mic and sends without pop-up (dictateDirect).
// Click and Enter taken before form validation (a still-empty "required" field would block submit).
function dictDirectStop(e, form) {
  const t = CX;
  if (t === consoleTarget || !(rec || dictDirect) || !form?.contains(t.field)) return;
  e.preventDefault(); e.stopImmediatePropagation();
  if (rec) { audioCtx(); rec.direct = true; rec.recorder.stop(); }
}
document.addEventListener('submit', (e) => dictDirectStop(e, e.target), true);
document.addEventListener('click', (e) => { const b = e.target.closest?.('button:not([type=button])'); if (b) dictDirectStop(e, b.form); }, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.closest?.('[data-dict]')) dictDirectStop(e, e.target.form); }, true);
var dictReady = true; // CX, rec, dpEl readable (dictLeave / dictBusyIn may be called at restoration)
function micState(st, title) {
  setTimeout(renderSugg); // no suggestion during a dictation
  const c = CX, b = c.sendBtn;
  c.mic.dataset.state = st; c.micCancel.hidden = c.viz.hidden = st !== 'rec';
  if (st === 'rec') c.field.dataset.rec = '1'; else delete c.field.dataset.rec;
  c.mic.title = title || (st === 'rec' ? i18n.t('ui.terminer_le_texte_saffiche_pour_validati') : c.micTitle || i18n.t('ui.dicter_ze', c.to));
  const l = c.mic.querySelector('.mic-l'); // phone (audio only): label of the big button
  if (l) l.textContent = { idle: i18n.t('ui.parler_ze', c.to), opening: i18n.t('ui.ouverture_du_micro'), rec: i18n.t('ui.terminer'), busy: i18n.t('ui.transcription') }[st] || i18n.t('ui.parler_ze', c.to);
  if (c === consoleTarget) micHint(st === 'rec');
  if (!b) return;
  // While listening, the send button sends without rereading: red ring and bubble; original title restored afterwards
  if (st === 'rec') { b.dataset.rec = '1'; if (b.dataset.t0 == null) b.dataset.t0 = b.title; b.title = i18n.t('ui.envoyer_sans_relire_la_dictee_part'); }
  else { delete b.dataset.rec; if (b.dataset.t0 != null) { b.title = b.dataset.t0; delete b.dataset.t0; } }
}
// Phone, open mic: "Listening" + duration between Cancel and Finish (CSS under html.phone only);
// the text fades while a voice is heard (micVoice), "No sound picked up" if the level stays flat
const mhEl = $('#mic-hint');
let mhTimer = 0, mhT0 = 0;
function micHint(on) {
  clearInterval(mhTimer); mhEl.hidden = !on; mhEl.classList.remove('voice');
  if (!on) return;
  mhT0 = Date.now();
  const tick = () => { const s = Math.floor((Date.now() - mhT0) / 1000); mhEl.lastElementChild.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  tick(); mhTimer = setInterval(tick, 500);
  mhEl.style.setProperty('--mh-r', mic.offsetWidth ? mic.offsetWidth + 14 + 'px' : '');
}
function micVoice(lvl, flat) {
  if (mhEl.hidden) return;
  const v = mhEl.classList.contains('voice');
  if (!v && lvl > 0.6 && !flat) mhEl.classList.add('voice'); else if (v && (lvl < 0.45 || flat)) mhEl.classList.remove('voice');
  const t = flat ? i18n.t('ui.aucun_son_capte') : i18n.t('ui.je_tecoute');
  if (mhEl.firstElementChild.textContent !== t) mhEl.firstElementChild.textContent = t;
}
// Recording (webm/opus, mp4/aac...) → 16-bit mono 16 kHz PCM, what Parakeet expects
async function toPcm16k(blob) {
  const ctx = new AudioContext();
  let audio;
  try { audio = await ctx.decodeAudioData(await blob.arrayBuffer()); } finally { ctx.close(); }
  const off = new OfflineAudioContext(1, Math.ceil(audio.duration * 16000), 16000);
  const src = off.createBufferSource(); src.buffer = audio; src.connect(off.destination); src.start();
  const x = (await off.startRendering()).getChannelData(0);
  const pcm = new Int16Array(x.length);
  for (let i = 0; i < x.length; i++) pcm[i] = Math.max(-1, Math.min(1, x[i])) * 32767;
  return pcm.buffer;
}
async function dictate(blob) {
  micState('busy', i18n.t('ui.transcription'));
  const job = dpOpen(); // pop-up right away ("Transcription…"), Validate active when the text arrives
  try {
    const r = await fetch('/api/m/voice/dictate', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1' }, body: await toPcm16k(blob) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.error || i18n.t('ui.erreur_ze', r.status)), { status: r.status });
    if (job !== dp.job) return; // rejected during transcription
    // {said}: the text as received, carried with the fixes up to /api/send, where the Director's retouches are learnt (voice module, dictee.learn)
    dpFill(d.text, d.message.slice(0, d.message.length - d.text.length) || '[voice] ', (d.fixes || []).concat(d.text ? [{ said: d.text }] : []));
    beep('send');
  } catch (e) {
    if (job !== dp.job) return;
    dpClose(); beep('cancel');
    // Phone: service down (unreachable or 5xx) → message in the bar, touched = retry
    if (isPhone() && CX === consoleTarget && (!e.status || e.status >= 500)) { voiceErr = i18n.t('ui.dictee_en_panne_touche_ici_pour', e.message); renderVoice(); }
    else toast(i18n.t('ui.dictee_msg_ze', e.message));
  } finally { micState('idle'); }
}
// Stop by Send: no pop-up; text already typed + transcription, prefixed "[voice]", sent
// as is (like Validate). Empty transcription or service failure: nothing is sent, toast.
async function dictateDirect(blob) {
  micState('busy', i18n.t('ui.transcription_envoi_direct'));
  dictDirect = true;
  try {
    const r = await fetch('/api/m/voice/dictate', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1' }, body: await toPcm16k(blob) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_ze', r.status));
    const said = (d.text || '').trim();
    if (!said) throw new Error(i18n.t('ui.rien_na_ete_compris_rien_nest'));
    const prefix = d.message.slice(0, d.message.length - d.text.length) || '[voice] ';
    const c = CX, typed = c.msg.value.trim(), text = [typed, said].filter(Boolean).join(' ');
    // {said}: kept with the sent text in the voice module's private journal, even without retouch (dictee.learn)
    const fixes = (c.prefix ? c.fixes : []).concat(d.fixes || [], [{ said: d.text }]);
    beep('send');
    c.msg.value = ''; c.prefix = ''; c.fixes = []; autosize(c.msg);
    dictDirect = false;
    if (!(await c.send(text, fixes, prefix, true))) { c.give(text); c.prefix = prefix; c.fixes = fixes; } // real failure: nothing was sent
  } catch (e) { beep('cancel'); toast(i18n.t('ui.dictee_non_envoyee_ze', e.message)); }
  finally { dictDirect = false; micState('idle'); }
}

// Review pop-up: centred modal, dictated text editable in place (#dp-in), Send (#dp-ok), "To the input box"
// (#dp-edit, PC and fields: text put in the field without sending), Reject. PC: Enter = Send, Shift+Enter = new
// line; phone (touch keyboard): Enter = new line, only the button sends. Esc = Reject (edited text: a 2nd Esc within
// 3 s). Size adjustable on PC (grip, Enlarge button), kept in DP_SIZE_LS.
const dpEl = $('#dict-pop'), dpBox = $('#dp-box'), dpIn = $('#dp-in'), dpTyped = $('#dp-typed'), dpWait = $('#dp-wait');
const dpOk = $('#dp-ok'), dpLed = $('#dp-led'), dpKeys = $('#dp-keys'), dpBig = $('#dp-big'), dpGrip = $('#dp-grip');
const dp = { job: 0, text: '', prefix: '', fixes: [], esc: 0 };
const dpEditBtn = $('#dp-edit');
const DP_KEYS = dpKeys.textContent, DP_SIZE_LS = 'maestro-dict-pop-size', DP_MIN = [380, 240], DP_TA_MAX = 360;
const dpSaid = () => (dpIn.hidden ? '' : dpIn.value).trim(); // dictated text as edited in the pop-up
const dpDirty = () => !dpIn.hidden && dpIn.value.trim() !== dp.text.trim();
const dpTouchKb = () => isPhone() && touchKb.matches;
function dpSync() { // Send greyed out when there is nothing to send; text area height follows the text (normal size)
  if (!dpIn.hidden) dpOk.disabled = !dpSaid() && !dpTyped.textContent.trim();
  if (!dpBox.classList.contains('sized')) {
    dpIn.style.height = 'auto';
    const max = Math.max(96, Math.min(innerHeight / uiK() * 0.46, DP_TA_MAX));
    dpIn.style.height = Math.min(dpIn.scrollHeight + 2, max) + 'px';
  } else dpIn.style.height = '';
  if (dp.esc) { dp.esc = 0; dpKeys.textContent = DP_KEYS; dpKeys.classList.remove('warn'); }
}
// Size: null = normal; {w, h} in unzoomed px (--ui-k), bounded by the browser window
function dpSizeGet() { try { const v = JSON.parse(localStorage.getItem(DP_SIZE_LS) || 'null'); return v && v.w > 0 && v.h > 0 ? v : null; } catch (e) { return null; } }
function dpClamp(w, h) {
  const k = uiK(), W = innerWidth / k - 32, H = innerHeight / k - 40;
  return { w: Math.round(Math.max(Math.min(DP_MIN[0], W), Math.min(w, W))), h: Math.round(Math.max(Math.min(DP_MIN[1], H), Math.min(h, H))) };
}
function dpSizeApply(sz = dpSizeGet()) {
  const on = !!sz && !isPhone(), big = on && sz.big;
  dpBox.classList.toggle('sized', on);
  if (on) { const c = dpClamp(sz.w, sz.h); dpBox.style.width = c.w + 'px'; dpBox.style.height = c.h + 'px'; }
  else { dpBox.style.width = ''; dpBox.style.height = ''; }
  dpBig.setAttribute('aria-pressed', String(!!big));
  dpBig.title = big ? i18n.t('ui.taille_normale') : i18n.t('ui.agrandir_la_fenetre'); dpBig.setAttribute('aria-label', dpBig.title);
  dpSync();
}
function dpSizeSet(sz) { try { if (sz) localStorage.setItem(DP_SIZE_LS, JSON.stringify(sz)); else localStorage.removeItem(DP_SIZE_LS); } catch (e) { /* full */ } dpSizeApply(sz); }
dpBig.onclick = () => {
  const k = uiK();
  dpSizeSet(dpSizeGet()?.big ? null : { ...dpClamp(Math.min(1000, innerWidth / k * 0.8), innerHeight / k * 0.8), big: true });
  dpIn.focus({ preventScroll: true });
};
// Grip (bottom right corner): the window is centred, it grows on both sides → 2 × the move, divided by --ui-k
dpGrip.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 || isPhone()) return;
  e.preventDefault();
  const k = uiK(), w0 = dpBox.offsetWidth, h0 = dpBox.offsetHeight, x0 = e.clientX, y0 = e.clientY; // offset*: no transform, no zoom
  dpGrip.setPointerCapture(e.pointerId); dpBox.classList.add('resizing');
  let sz = null;
  const move = (ev) => { sz = dpClamp(w0 + 2 * (ev.clientX - x0) / k, h0 + 2 * (ev.clientY - y0) / k); dpSizeApply(sz); };
  const up = () => {
    dpGrip.removeEventListener('pointermove', move); dpGrip.removeEventListener('pointerup', up); dpGrip.removeEventListener('pointercancel', up);
    dpBox.classList.remove('resizing');
    if (sz) dpSizeSet(sz);
  };
  dpGrip.addEventListener('pointermove', move); dpGrip.addEventListener('pointerup', up); dpGrip.addEventListener('pointercancel', up);
});
dpGrip.addEventListener('dblclick', () => dpSizeSet(null));
addEventListener('resize', () => { if (!dpEl.hidden) dpSizeApply(); });
dpIn.addEventListener('input', dpSync);
function dpOpen() {
  dp.job++; dp.text = ''; dp.esc = 0; dpEditBtn.disabled = false;
  dpOk.disabled = true; dpLed.className = 'led on';
  dpTyped.hidden = true; dpTyped.textContent = ''; dpIn.hidden = true; dpIn.value = ''; dpWait.textContent = i18n.t('ui.transcription'); dpWait.hidden = false;
  dpEditBtn.hidden = isPhone() && CX === consoleTarget; // phone: no input box, the text is edited here
  dpOk.textContent = CX.fill ? i18n.t('ui.valider') : i18n.t('ui.envoyer');
  dpKeys.textContent = DP_KEYS; dpKeys.classList.remove('warn');
  dpEl.hidden = false; dpSizeApply(); setTimeout(renderSugg);
  return dp.job;
}
function dpFill(text, prefix, fixes) {
  dp.text = text; dp.prefix = prefix; dp.fixes = Array.isArray(fixes) ? fixes : [];
  const typed = CX.msg.value.trim();
  dpOk.title = CX.okTitle || i18n.t('ui.envoyer_ok_ze', CX.to);
  dpTyped.textContent = typed; dpTyped.hidden = !typed;
  dpWait.hidden = true; dpIn.hidden = false; dpIn.value = text;
  dpLed.className = 'led led-t';
  dpSync();
  if (dpTouchKb()) dpOk.focus({ preventScroll: true }); // phone: no keyboard over the pop-up; touch the text to edit it
  else { dpIn.focus({ preventScroll: true }); dpIn.setSelectionRange(dpIn.value.length, dpIn.value.length); dpIn.scrollTop = dpIn.scrollHeight; }
}
function dpClose() { dp.job++; dp.esc = 0; dpEditBtn.disabled = false; dpEl.hidden = true; dpIn.blur(); setTimeout(renderSugg); }
async function dpValidate() {
  if (dpOk.disabled || dpEl.hidden || dpIn.hidden) return;
  const said = dpSaid(), c = CX, typed = c.msg.value.trim(), text = [typed, said].filter(Boolean).join(' '), prefix = dp.prefix;
  if (!text) return;
  const fixes = (c.prefix ? c.fixes : []).concat(dp.fixes);
  dpClose(); c.msg.value = ''; c.prefix = ''; c.fixes = []; autosize(c.msg);
  if (!(await c.send(text, fixes, prefix)) && text) { c.give(text); c.prefix = prefix; c.fixes = fixes; } // real failure only: nothing was sent
}
function dpEdit() { // "To the input box": text (edited or not) appended to the field, cursor at the end, nothing is sent
  if (dpEl.hidden || dpIn.hidden || dpEditBtn.hidden) return;
  const said = dpSaid();
  dpClose();
  const c = CX, el = c.msg, cur = el.value;
  if (!said) return;
  el.value = cur.trim() ? cur.replace(/\s*$/, ' ') + said : said;
  c.fixes = (c.prefix ? c.fixes : []).concat(dp.fixes);
  c.prefix = dp.prefix;
  autosize(el); el.focus({ preventScroll: true });
  el.setSelectionRange(el.value.length, el.value.length); el.scrollTop = el.scrollHeight;
  c.edited();
}
function dpReject() { if (dpEl.hidden) return; dpClose(); audioCtx(); beep('cancel'); }
dpOk.onclick = dpValidate;
dpEditBtn.onclick = dpEdit;
$('#dp-reject').onclick = dpReject;
document.addEventListener('keydown', (e) => {
  if (dpEl.hidden || e.isComposing) return;
  if (e.key === 'Enter' && !e.shiftKey) {
    if (e.target === dpIn && dpTouchKb()) return; // phone: new line, like the input box
    if (e.target !== dpIn && e.target.closest?.('#dict-pop button')) return; // focused button: its own click
    dpValidate();
  } else if (e.key === 'Escape') {
    if (dpDirty() && !(dp.esc && Date.now() - dp.esc < 3000)) { // edited text: not lost on a single key
      dp.esc = Date.now(); dpKeys.textContent = i18n.t('ui.echap_encore_jeter'); dpKeys.classList.add('warn');
    } else dpReject();
  } else return;
  e.preventDefault(); e.stopPropagation();
}, true);

// Audio feedback and visualizer: a single AudioContext, created / resumed in the click (iOS only allows
// sound following a gesture). Synthesized sounds, moderate volume.
let actx = null;
function audioCtx() {
  if (!actx) { try { actx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return null; } }
  if (actx.state !== 'running') actx.resume().catch(() => {});
  return actx;
}
// start: two rising notes (mic ready); send: three higher notes (text ready); cancel: low note
const BEEPS = { start: [[660, 0], [990, 0.09]], send: [[880, 0], [1320, 0.08], [1760, 0.16]], cancel: [[392, 0], [294, 0.1]] };
function beep(kind) {
  const c = actx;
  if (!c) return;
  const t0 = c.currentTime + 0.01;
  for (const [f, dt] of BEEPS[kind]) {
    const o = c.createOscillator(), g = c.createGain();
    o.type = 'sine'; o.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t0 + dt);
    g.gain.exponentialRampToValueAtTime(0.07, t0 + dt + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dt + 0.11);
    o.connect(g).connect(c.destination); o.start(t0 + dt); o.stop(t0 + dt + 0.12);
  }
}

// "Graphite" visualizer (Canvas 2D) (mockup B, 2026-12-09): translucent Gaussian bells (gradient fill +
// thin outline) in the theme slate (--viz-*), which add up ("lighter") in dark theme. The 26 log bands
// of the analyser (unchanged) are grouped into VIZ_NB background bells (low ones near the centre, alternating left / right);
// the live bell = the voice (bands 0..VIZ_VOICE−1 ≈ 90–900 Hz), the lightest; triangles on the 3 highest peaks.
// Per frame: (NB + 1) × (1 fill + 1 outline), 1 halo, ≤ 4 triangles; no blur or filter; gradients redone on
// resize / every 30 frames (theme), colours re-read at the same pace.
const VIZ_N = 26; // bandes de l'analyseur
const VIZ_VOICE = 14; // bandes 0..13 ≈ 90–900 Hz
const VIZ_FADE = 0.25; // faded bottom: share of the drawing height (base − top) where the drawing goes from opaque to transparent
const VIZ_NB = 8, VIZ_NBS = 6; // background bells: PC console / reduced field and phone
function vizBell(ctx, x, sig, amp, base, H) {
  ctx.beginPath(); ctx.moveTo(x - 3 * sig, base);
  for (let k = -11; k <= 11; k++) { const dx = k / 11 * 3 * sig; ctx.lineTo(x + dx, base - amp * H * Math.exp(-(dx * dx) / (2 * sig * sig))); }
}
function vizDraw(ctx, bands, lvl, flat, t) {
  const viz = CX.viz;
  const dpr = Math.min(2, devicePixelRatio || 1), w = viz.clientWidth, h = viz.clientHeight;
  if (!w || !h) return;
  let K = viz._k;
  if (!K || K.w !== w || K.h !== h || ++K.n >= 30) {
    if (viz.width !== Math.round(w * dpr) || viz.height !== Math.round(h * dpr)) { viz.width = Math.round(w * dpr); viz.height = Math.round(h * dpr); }
    const cs = getComputedStyle(viz), rgb = (v) => cs.getPropertyValue(v).trim().split(/\s+/).map(Number);
    const add = cs.getPropertyValue('--viz-add').trim() === '1', cancel = CX.micCancel, mic = CX.mic;
    // Free zone: between Cancel (left) and the mic (right)
    let left = cancel && !cancel.hidden ? cancel.offsetLeft + cancel.offsetWidth + 8 : 0, right = mic ? mic.offsetLeft - 8 : w;
    if (right - left < 80) { left = 0; right = w; }
    const small = h < 56, phone = isPhone(), top = small ? 7 : phone ? 8 : 16, base = h - (small ? 3 : 4);
    const B = rgb('--viz-b'), BL = rgb('--viz-bl'), H = rgb('--viz-h'), HL = rgb('--viz-hl');
    const c = (v, a) => `rgba(${v[0]},${v[1]},${v[2]},${a})`, fa = add ? 0.27 : 0.16, la = 0.75, hfa = add ? 0.42 : 0.38;
    const gB = ctx.createLinearGradient(0, top, 0, base), gH = ctx.createLinearGradient(0, top, 0, base);
    gB.addColorStop(0, c(B, fa)); gB.addColorStop(1, c(B, 0.02)); gH.addColorStop(0, c(H, hfa)); gH.addColorStop(1, c(H, 0.03));
    const fz = VIZ_FADE * (base - top), gF = ctx.createLinearGradient(0, base - fz, 0, base); // faded bottom: opaque at the top of the band, erased at the base
    gF.addColorStop(0, 'rgba(0,0,0,0)'); gF.addColorStop(1, 'rgba(0,0,0,1)');
    K = viz._k = { w, h, n: 0, add, left, right, span: right - left, nb: small || phone ? VIZ_NBS : VIZ_NB, top, base, gB, gH, B, BL, H, HL, c, la, gF, fz };
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  const { nb, top, base, span, c } = K, Hh = base - top, cx = K.left + span / 2, nSide = Math.ceil(nb / 2), sig0 = span / 14;
  ctx.globalAlpha = flat ? 0.5 : 1; ctx.lineJoin = 'round';
  ctx.globalCompositeOperation = K.add ? 'lighter' : 'source-over';
  const amps = [], pos = [];
  for (let i = 0; i < nb; i++) {
    let m = 0; for (let b = Math.floor(i * VIZ_N / nb); b < Math.floor((i + 1) * VIZ_N / nb); b++) m = Math.max(m, bands[b]);
    amps.push(m);
    pos.push(cx + (i % 2 ? 1 : -1) * ((Math.floor(i / 2) + 1) / (nSide + 0.35)) * span / 2 * (1 + (i % 3 - 1) * 0.05));
  }
  // background bells, from weakest to strongest
  const order = amps.map((_, i) => i).sort((a, b) => amps[a] - amps[b]), peaks = [];
  for (const i of order) {
    const breath = 0.5 + 0.5 * Math.sin(t / 420 - i * 0.9), a = Math.max(amps[i], 0.035 + 0.035 * breath);
    const x = pos[i] + Math.sin(t / 900 + i) * 3;
    vizBell(ctx, x, sig0 * (0.75 + 0.45 * a), a, base, Hh);
    ctx.fillStyle = K.gB; ctx.fill();
    ctx.strokeStyle = c(K.BL, K.la * (0.45 + 0.55 * Math.min(1, a * 2))); ctx.lineWidth = 1.1; ctx.stroke();
    peaks.push([x, a]);
  }
  // voice bell (the lightest) + halo (same path, wide stroke, low alpha)
  let va = 0; for (let b = 0; b < VIZ_VOICE; b++) va = Math.max(va, bands[b]);
  va = Math.max(va, 0.05);
  const vs = sig0 * (0.9 + 0.5 * va), hot = !flat, quiet = va < 0.08;
  if (hot && !quiet) { vizBell(ctx, cx, vs, va, base, Hh); ctx.strokeStyle = c(K.HL, 0.1 + 0.12 * lvl); ctx.lineWidth = 7; ctx.stroke(); }
  vizBell(ctx, cx, vs, va, base, Hh);
  ctx.fillStyle = hot ? K.gH : K.gB; ctx.fill();
  ctx.strokeStyle = c(hot ? K.HL : K.BL, quiet ? 0.55 : 1); ctx.lineWidth = 1.5; ctx.stroke();
  ctx.globalCompositeOperation = 'source-over';
  // faded bottom: erases strokes and fills increasingly toward the base (triangles, drawn afterwards, stay intact)
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = K.gF; ctx.fillRect(0, base - K.fz, w, h - base + K.fz);
  ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = flat ? 0.5 : 1;
  // marker triangles above the voice and the 3 highest peaks (> 0.25)
  if (!flat && !quiet) {
    const small = h < 56, ts = small ? 2.6 : 3.6, gap = small ? 3 : 5;
    const tri = (x, a, col) => { const y = base - Math.min(1, a + 0.12) * Hh - gap; ctx.beginPath(); ctx.moveTo(x - ts, y - ts * 1.1); ctx.lineTo(x + ts, y - ts * 1.1); ctx.lineTo(x, y); ctx.closePath(); ctx.fillStyle = col; ctx.fill(); };
    tri(cx, va, c(K.HL, 0.95));
    peaks.sort((a, b) => b[1] - a[1]).slice(0, 3).filter((p) => p[1] > 0.25).forEach((p) => tri(p[0], p[1], c(K.BL, 0.85)));
  }
  ctx.globalAlpha = 1;
}

// Level: smoothed RMS (fast attack, slow release) → visualizer; start beep at the first
// non-zero sample (stream really open); "no sound" if flat for more than 3 s.
const FLAT_RMS = 0.003, FLAT_MS = 3000, READY_MS = 1500;
function vuMeter(r, stream) {
  const c = actx;
  if (!c) { micState('rec'); return; }
  const src = c.createMediaStreamSource(stream), an = c.createAnalyser();
  an.fftSize = 1024; an.smoothingTimeConstant = 0.6; src.connect(an);
  const buf = new Float32Array(an.fftSize), freq = new Float32Array(an.frequencyBinCount), t0 = performance.now();
  const mic = CX.mic, viz = CX.viz;
  const hz = c.sampleRate / an.fftSize, bands = new Float32Array(VIZ_N), ctx = viz.getContext('2d');
  // Log-scale bands from 90 Hz to 6 kHz (the voice)
  const edges = Array.from({ length: VIZ_N + 1 }, (_, i) => Math.max(1, Math.round(90 * (6000 / 90) ** (i / VIZ_N) / hz)));
  let lvl = 0, ready = false, flatSince = t0, warned = false;
  viz._k = null; // geometry and colors re-read at the first draw
  r.stopMeter = () => { cancelAnimationFrame(r.raf); src.disconnect(); delete mic.dataset.flat; };
  const tick = () => {
    if (!mic.isConnected) { r.cancelled = true; r.recorder.stop(); return; } // field closed while listening
    an.getFloatTimeDomainData(buf);
    let s = 0, any = false;
    for (let i = 0; i < buf.length; i++) { s += buf[i] * buf[i]; if (buf[i]) any = true; }
    const rms = Math.sqrt(s / buf.length), now = performance.now();
    if (!ready && (any || now - t0 > READY_MS)) { ready = true; flatSince = now; beep('start'); micState('rec'); }
    const target = Math.max(0, Math.min(1, (20 * Math.log10(rms + 1e-9) + 60) / 50));
    lvl += (target - lvl) * (target > lvl ? 0.5 : 0.12);
    an.getFloatFrequencyData(freq);
    for (let b = 0; b < VIZ_N; b++) {
      let m = -140;
      for (let k = edges[b]; k <= Math.max(edges[b], edges[b + 1] - 1); k++) m = Math.max(m, freq[k]);
      // −95…−35 dB → 0..1, weighted by the overall volume so the whole follows the intensity
      const v = Math.max(0, Math.min(1, (m + 95) / 60)) ** 1.4 * (0.35 + 0.65 * lvl);
      bands[b] += (v - bands[b]) * (v > bands[b] ? 0.55 : 0.14);
    }
    if (rms > FLAT_RMS) { flatSince = now; if (mic.dataset.flat) { delete mic.dataset.flat; mic.title = i18n.t('ui.terminer_le_texte_saffiche_pour_validati'); } }
    else if (ready && now - flatSince > FLAT_MS && !mic.dataset.flat) {
      mic.dataset.flat = '1'; mic.title = i18n.t('ui.aucun_son_capte_verifier_le_micro');
      if (!warned) { warned = true; toast(i18n.t('ui.dictee_aucun_son_capte_depuis_3')); }
    }
    if (!viz.hidden) vizDraw(ctx, bands, lvl, !!mic.dataset.flat, now);
    if (CX === consoleTarget) micVoice(lvl, !!mic.dataset.flat);
    r.raf = requestAnimationFrame(tick);
  };
  r.raf = requestAnimationFrame(tick);
}

// Microphone opening or recording
const micOpen = () => !!rec || CX?.mic?.dataset.state === 'opening';
async function startRec() {
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast(i18n.t('ui.micro_indisponible_ici_ouvrir_le_bureau', httpsHost()));
  micState('opening', i18n.t('ui.ouverture_du_micro'));
  for (const fn of MOD.mic) { try { fn(); } catch (e) { console.error('modules', e); } } // sounds of the modules cut first
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (e) {
    micState('idle');
    if (isPhone() && CX === consoleTarget) { voiceErr = e.name === 'NotAllowedError' ? i18n.t('ui.micro_refuse_par_le_navigateur_autorise') : i18n.t('ui.micro_inutilisable_touche_ici_pour_reess', e.message); return renderVoice(); }
    return toast(i18n.t('ui.micro_refuse_ze', e.message));
  }
  voiceErr = '';
  const r = rec = { recorder: new MediaRecorder(stream), chunks: [], cancelled: false, stopMeter: () => {}, target: CX };
  r.recorder.ondataavailable = (e) => { if (e.data.size) r.chunks.push(e.data); };
  r.recorder.onstop = () => {
    clearTimeout(r.timer); r.stopMeter(); stream.getTracks().forEach((t) => t.stop()); rec = null;
    if (r.cancelled || !r.chunks.length) return micState('idle');
    (r.direct ? dictateDirect : dictate)(new Blob(r.chunks, { type: r.recorder.mimeType }));
  };
  r.timer = setTimeout(() => r.recorder.stop(), DICTATE_MAX_MS);
  r.recorder.start();
  vuMeter(r, stream); // switches to "rec" (and beeps) when sound actually arrives
}
// Click on a mic (console or meeting): starts a dictation for that target, or ends the one in progress
function micClick(target) {
  if (!modActive('voice') || !D?.voice) { if (target === consoleTarget && D?.rc_url) window.open(D.rc_url, '_blank', 'noopener'); else if (target !== consoleTarget) toast(i18n.t('ui.dictee_indisponible_service_de_dictee_ar')); return; }
  audioCtx(); // inside the gesture: unlocks audio (iOS)
  if (rec) { if (CX === target && target.mic.dataset.state === 'rec') rec.recorder.stop(); else if (CX !== target) toast(i18n.t('ui.une_dictee_est_deja_en_cours')); }
  else if (target.mic.dataset.state === 'idle' && dpEl.hidden && !dictDirect) { CX = target; startRec(); }
}
mic.onclick = () => micClick(consoleTarget);
// Phone, audio only: if dictation cannot work, a clear message in the bar in place of the button
const voiceMsg = $('#voice-msg');
let voiceErr = ''; // mic denied or dictation down on this phone (message; tap = retry)
function renderVoice() {
  const phone = isPhone();
  let msg = '', link = '';
  if (phone && D && modActive('voice')) { // without the voice module the phone opens on the keyboard (modSetList)
    if (!D.voice) { msg = i18n.t('ui.dictee_indisponible_le_service_de_dictee'); if (D.rc_url) link = `<a href="${esc(D.rc_url)}" target="_blank" rel="noopener">${i18n.t('ui.ouvrir_lapp_claude')}</a>`; }
    else if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) msg = i18n.t('ui.micro_indisponible_ici_ouvre_le_bureau', httpsHost());
    else if (voiceErr) msg = voiceErr;
  }
  const html = msg ? `<span>${esc(msg)}</span>${link}` : '';
  if (voiceMsg.dataset.h !== html) { voiceMsg.dataset.h = html; voiceMsg.innerHTML = html; }
  voiceMsg.hidden = !msg;
  voiceMsg.classList.toggle('retry', !!msg && !!voiceErr && msg === voiceErr);
  mic.hidden = phone ? (!D || !!msg || !modActive('voice')) : (!D || ((!modActive('voice') || !D.voice) && !D.rc_url));
}
voiceMsg.onclick = (e) => { if (!voiceErr || e.target.closest('a')) return; voiceErr = ''; renderVoice(); micClick(consoleTarget); };
phoneMQ.addEventListener?.('change', () => { if (D) renderVoice(); });
function micCancelClick(target) { if (rec && CX === target) { audioCtx(); beep('cancel'); rec.cancelled = true; rec.recorder.stop(); } }
micCancel.onclick = () => micCancelClick(consoleTarget);

function writeAbout(project) {
  const v = msgEl.value.replace(/^Sur (?:ce PC \([^)]*\)|[\w.-]+), /, '');
  msgEl.value = i18n.t('ui.sur', project, v);
  phHome();
  if (!isVisible('console')) centerOn('console');
  msgEl.focus({ preventScroll: true });
  msgEl.setSelectionRange(msgEl.value.length, msgEl.value.length);
  autosize();
}

// ---------- rendu ----------
let D = null;
const sigs = {};
const changed = (k, v) => { const s = JSON.stringify(v); if (sigs[k] === s) return false; sigs[k] = s; return true; };
const placeOf = (name) => (D?.machines || []).find((m) => m.name === name)?.place || name || '';
// Session of a project (worker, meeting) = "the lead <project> · <machine>"; machine as a short lowercase name
// (studio, maison, 4090, homelab: display name of the PC card, otherwise the machine name)
const machShort = (name) => String(placeOf(name)).toLowerCase();
const leadOf = (project, machine) => ['lead ' + (project || '?'), machine && machShort(machine)].filter(Boolean).join(' · ');
const taskTitle = (t) => t?.title || t?.project || '';
const taskById = () => Object.fromEntries((D?.tasks || []).map((t) => [t.id, t]));
const openQs = () => (D?.tasks || []).filter((t) => t.state === 'needs_input' && !t.answered);
// Tasks whose question is taken over by an open registry item (same task_id): Maestro
// reworded it for the Director, only its version is shown ("TO DECIDE", no duplicate).
const loopTasks = () => new Set((D?.open_loops || []).map((l) => l.task_id).filter(Boolean));

function renderHead() {
  const online = D.online, busy = online && D.busy;
  const run = D.tasks.filter((t) => t.state === 'running').length;
  const qs = openQs().length;
  const exp = D.maestro_expires ? Math.floor((Date.parse(D.maestro_expires) - Date.now()) / 864e5) : null;
  setText($('#con-sub'), ['homelab', prettyModel(D.model), exp != null && exp < 7 ? i18n.t('ui.connexion_ze', exp) : ''].filter(Boolean).join(' · '));
  window.MaestroLogo?.set(!online ? 'erreur' : qs ? 'attend' : busy ? 'travaille' : run ? 'taches' : 'repos');
  const Q = quotaParts(D.maestro_quota, i18n.t('ui.du_producer'));
  if (changed('mq', [D.maestro_quota, busy, Math.floor(Date.now() / 6e4)])) {
    $('#c-quota').innerHTML = dialHtml(Q, busy, Q.aria + Q.seen, 'sm') + `<div class="m-q">${chipsHtml(Q, i18n.t('ui.quota_pas_encore_releve'), true)}</div>`;
  }
  const b = $('#c-busy');
  setProp(b.firstElementChild, 'className', 'led ' + (!online ? 'led-r' : busy ? 'on' : 'led-t'));
  setProp(b, 'title', !online ? i18n.t('ui.producer_hors_ligne') : busy ? i18n.t('ui.le_producer_reflechit') : i18n.t('ui.le_producer_est_a_lecoute')); // indicator light only: detail in a tooltip
  setText(b.lastElementChild, b.title);
  setText($('#c-run span:last-child'), i18n.t('ui.en_cours_4', run));
  setProp($('#c-run .led'), 'className', 'led' + (run ? ' on' : ''));
  renderPend();
  renderCtx();
  setProp($('#stop'), 'hidden', !busy);
  renderVoice();
  if (mic.dataset.state === 'idle') mic.title = modActive('voice') && D.voice ? i18n.t('html.dicter_au_producer') : i18n.t('ui.dicter_dans_lapp_claude_meme_conversatio');
}

// Size of Maestro's session context + session cleanup (reset with a handover note)
const kTok = (n) => n >= 1e6 ? (n / 1e6).toFixed(1).replace('.', ',') + 'M' : Math.round(n / 1000) + 'k';
let ctxAsk = 0; // button confirmation open since (ms)
function renderCtx() {
  const S = D.session;
  const box = $('#c-ctx');
  box.hidden = !S;
  if (!S) return;
  const confirm = Date.now() - ctxAsk < 6000;
  const fresh = S.last && Date.now() / 1000 - S.last.at < 600 ? S.last : null;
  if (!changed('ctx', [S, confirm, fresh, D.online])) return;
  const n = S.context, pc = n ? Math.min(100, (n / S.window) * 100) : 0;
  $('.ctx-v b', box).textContent = n ? kTok(n) : '—';
  const bar = $('.ctx-bar', box);
  bar.className = 'bar ctx-bar' + (pc >= 90 ? ' alert' : pc >= 75 ? ' warn' : '');
  bar.innerHTML = `<i style="width:${pc}%"></i>` + (S.mode === 'auto' ? `<b style="left:${(S.auto_context / S.window) * 100}%"></b>` + (S.auto_high ? `<b style="left:${Math.min(100, (S.auto_high / S.window) * 100)}%"></b>` : '') : '');
  const off = S.mode === 'off';
  let acts;
  if (S.step) {
    const what = S.step === 'pending' ? i18n.t('ui.prevu') : S.step === 'handoff' ? i18n.t('ui.passation') : i18n.t('ui.nettoyage');
    // why not yet: "1 task running", "Maestro is working"... (in a tooltip and beside it, small)
    const why = S.step === 'pending' && S.wait ? i18n.t('ui.en_attente_2', S.wait) : S.step === 'handoff' ? i18n.t('ui.le_producer_ecrit_sa_note_de') : '';
    acts = `<span class="ctx-st" title="${esc(why)}"><span class="led led-o"></span>${what}${S.step === 'pending' && S.wait ? ` <small>· ${esc(S.wait)}</small>` : ''}</span>` + (S.step !== 'clearing' ? ('<button type="button" class="ctx-btn ctx-x" data-ctx="cancel" title="' + i18n.t('ui.annuler_le_nettoyage') + '" aria-label="' + i18n.t('ui.annuler_le_nettoyage') + '">×</button>') : '');
  } else if (confirm) {
    acts = ('<button type="button" class="ctx-btn on" data-ctx="yes" title="' + i18n.t('ui.nettoyer_la_session_maintenant_sans_clic') + '">' + i18n.t('ui.confirmer') + '</button>');
  } else {
    acts = `<button type="button" class="ctx-btn" data-ctx="ask" title="${off ? i18n.t('ui.nettoyer_la_session_pas_encore_active') : i18n.t('ui.nettoyer_la_session_note_de_passation')}"${off ? ' disabled' : ''}>${i18n.t('ui.nettoyer_ze')}${off ? (' <small>' + i18n.t('ui.bientot') + '</small>') : ''}</button>`;
  }
  $('#ctx-acts').innerHTML = acts;
  const by = S.by === 'auto' ? i18n.t('ui.regle_automatique') : i18n.t('ui.ta_demande_ze');
  $('#ctx-tip').innerHTML = `<b>${i18n.t('ui.contexte_de_la_session', n ? n.toLocaleString(i18n.locale) + ' tokens' : i18n.t('ui.pas_encore_mesure'))}</b>`
    + `<p>${i18n.t('ui.tout_ce_que_le_producer_relit', kTok(S.window))}</p>`
    + `<p>${i18n.t('ui.nettoyer_la_session_repart_dun_contexte')}</p>`
    + (S.mode === 'auto' ? `<p>${i18n.t('ui.automatique_contexte_au_dela_de_trait', kTok(S.auto_context), kTok(S.base || 45000), S.growth || 600, Math.round((S.auto_idle || 600) / 60), kTok(S.auto_context2 || 55000), Math.round((S.auto_idle2 || 3000) / 60), kTok(S.auto_high || 200000))}</p>` : '')
    + (off ? ('<p class="ctx-off">' + i18n.t('ui.pas_encore_active_il_faut_ton') + '</p>') : '')
    + (S.step ? `<p>${i18n.t('ui.en_cours_depuis_ze', by, hhmm(new Date(S.since * 1000).toISOString()), S.step === 'pending' && S.wait ? (` ` + i18n.t('ui.en_attente_3', esc(S.wait))) : '')}</p>` : '')
    + (fresh ? `<p class="${fresh.ok ? '' : 'ctx-err'}">${fresh.ok ? (fresh.error ? i18n.t('ui.dernier_nettoyage_err_ze', hhmm(new Date(fresh.at * 1000).toISOString()), esc(fresh.error)) : i18n.t('ui.dernier_nettoyage_ze', hhmm(new Date(fresh.at * 1000).toISOString()))) : (fresh.error ? i18n.t('ui.echec_du_nettoyage_err_ze', hhmm(new Date(fresh.at * 1000).toISOString()), esc(fresh.error)) : i18n.t('ui.echec_du_nettoyage_ze', hhmm(new Date(fresh.at * 1000).toISOString())))}</p>` : '');
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && ctxAsk && D) { ctxAsk = 0; renderCtx(); } });
$('#c-ctx').addEventListener('click', async (e) => {
  const b = e.target.closest('[data-ctx]');
  if (!b) return;
  const a = b.dataset.ctx;
  if (a === 'ask') { ctxAsk = Date.now(); setTimeout(() => D && renderCtx(), 6100); }
  else if (a === 'no') ctxAsk = 0;
  else {
    ctxAsk = 0;
    try { const r = await post('/api/session/reset', { action: a === 'cancel' ? 'cancel' : 'request' }); D.session = { ...D.session, ...r.session }; }
    catch (err) { toast(err.message); }
  }
  renderCtx();
});

// « [pièce jointe : …] » / « [attachment: …] » lines, in either language (i18n.markerRe)
const PIECE_LINE = new RegExp('^' + i18n.markerRe('attachment') + '(\\S.*?)\\]$', 'gm');
const withoutPieces = (t) => t.replace(PIECE_LINE, '').trim();
// Buttons of the modules on a message of the Producer (desk.messageButton), after its time: in `.ts`, which bubbleText leaves out
const msgActsHtml = (it) => MOD.msgs.map((b) => {
  try {
    if (b.visible && !b.visible(it)) return '';
    const label = String(b.label(it));
    return `<button type="button" class="msg-act${b.active?.(it) ? ' on' : ''}" data-msg-btn="${esc(b.module + ':' + b.id)}" title="${esc(b.title?.(it) || label)}"><svg viewBox="0 0 24 24" aria-hidden="true">${WIN_ICO[b.icon?.(it)] || ''}</svg><span>${esc(label)}</span></button>`;
  } catch (e) { return ''; }
}).join('');
let menuClosing = false; // "Close the menu" request in progress (menuHtml)
function renderChat(force) {
  if (!D && !pending.length) return;
  const items = D ? D.chat : [];
  const now = Date.now();
  // A pending copy gives way to the first identical message that arrived since it was sent (once
  // each: two "Yes" in a row stay two); accepted by the server but not yet
  // read (Maestro busy: message queued), it stays "queued" for up to 30 min
  const used = new Set();
  for (const p of pending.slice()) {
    const n = norm(p.text);
    const it = items.find((x) => x.k === 'user' && !p.known.has(x.id) && !used.has(x.id) && norm(x.text) === n);
    if (it) { used.add(it.id); p.seen = true; }
    if (it || now - p.at > (p.ok ? 1800000 : 120000)) pending.splice(pending.indexOf(p), 1);
    else p.unsure = p.ok && now - p.okAt > PENDING_UNSURE && items.some((x) => x.k === 'maestro' && !p.known.has(x.id));
  }
  const tasks = taskById(), typing = !!(D && D.online && D.busy);
  // Producer's turn (typing dots) outside the signature: toggled on its own below, the conversation is not rebuilt
  const sig = [items.map((i) => i.id + (i.task_id || '') + (i.slip_st ? i.slip_st.state + (i.slip_st.read_at || '') : '') + (i.files ? i.files.length : '') + (i.uploads ? 'u' + i.uploads.length : '')), pending.map((p) => p.at + (p.ok ? 'ok' : '') + (p.unsure ? '?' : '') + (p.checking ? 'c' : '')), items.length || pending.length ? null : typing, D && D.online && D.menu, menuClosing,
    items.filter((i) => i.task_id).map((i) => tasks[i.task_id] && stateKey(tasks[i.task_id]) + cardWhy(tasks[i.task_id])), MOD.msgs.length, MOD.msgN];
  renderSugg();
  if (!changed('chat', sig) && !force) return chatTyping(typing);
  const atBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 120;
  let html = '';
  for (const it of items) {
    if (it.k === 'user') {
      const text = it.uploads ? withoutPieces(it.text) : it.text;
      if (text) html += `<div class="b-user">${esc(text)}<div class="ts">${hhmm(it.ts)}</div></div>`;
      if (it.uploads) html += attHtml('', it.uploads, '', ' atts-user') + (text ? '' : `<div class="ts ts-user">${hhmm(it.ts)}</div>`);
    }
    else if (it.k === 'compact') html += `<div class="b-compact">${i18n.t('ui.conversation_resumee_automatiquement', hhmm(it.ts))}</div>`;
    else if (it.k === 'session') html += `<div class="b-compact">${i18n.t('ui.nouvelle_session', hhmm(it.ts))}</div>`;
    else if (it.k === 'meeting') html += `<button type="button" class="b-compact b-meet"${it.meeting ? ` data-open-meet="${esc(it.meeting)}"` : ''} title="${esc(it.text)}">${i18n.t('ui.reunion_conclue', esc(it.text.split('\n')[0].replace(/\s*\((?:réunion|meeting) [^)]*\)\s*$/, '')), hhmm(it.ts))}</button>`;
    else if (it.k === 'event') html += `<div class="b-compact" title="${esc(it.text)}">${i18n.t('ui.evenement_2', esc(evLine(it.text)), hhmm(it.ts))}</div>`;
    else if (it.k === 'handoff') html += `<div class="b-compact">${i18n.t('ui.note_de_passation_demandee', hhmm(it.ts))}</div>`;
    else if (it.k === 'interrupt') html += `<div class="b-compact">${i18n.t('ui.producer_interrompu_ze', hhmm(it.ts))}</div>`;
    else if (it.k === 'auto') html += `<div class="b-compact" title="${esc(it.text)}">${i18n.t('ui.message_automatique_ze', hhmm(it.ts))}</div>`;
    else if (it.k === 'maestro') html += `<div class="b-mae" data-item="${esc(it.id)}">${md(it.text)}<div class="ts">${hhmm(it.ts)}${msgActsHtml(it)}</div></div>` + (it.files ? attHtml('', it.files) : '');
    else if (it.k === 'task' && it.slip) { // follow_up injected into a running task: the message, then its state in small
      const t = tasks[it.slip], st = it.slip_st;
      html += `<button type="button" class="card slip ${esc(st ? st.state : '')}" data-task="${esc(it.slip)}" title="${esc(it.msg)}">
        <div class="slip-ico" aria-hidden="true">↪</div>
        <div style="flex:1;min-width:0"><div class="slip-t">${esc(it.msg)}</div><div class="slip-to">${i18n.t('ui.slip_card_into', esc(t ? taskTitle(t) : it.slip) + (t ? ' · ' + esc(placeOf(t.machine)) : ''))}</div></div>
        <span class="lbl slip-st">${slipCardState(st)}</span></button>`;
    }
    else if (it.k === 'task') {
      const t = tasks[it.task_id];
      const [label, color, led] = STATES[t ? stateKey(t) : it.refused ? 'refused' : 'running'];
      const pc = !t ? (it.refused ? 100 : 15) : t.state === 'running' ? Math.min(90, 10 + t.duration / 6) : 100;
      html += `<button type="button" class="card" data-task="${esc(it.task_id || '')}"${it.refused ? ` title="${esc(it.refused)}"` : ''}>
        <div class="ring" style="background:conic-gradient(${color} 0 ${pc}%,var(--track) ${pc}% 100%)"><div></div></div>
        <div style="flex:1;min-width:0"><div class="t1">${esc(t ? taskTitle(t) : it.project || it.text || '')}</div><div class="t2">${it.parent ? i18n.t('ui.suite_ze', esc(it.project || it.parent)) : esc(it.project || '')}${t ? ' · ' + esc(placeOf(t.machine)) : it.refused ? ' · ' + esc(it.refused) : ''}</div>${t ? whyHtml(cardWhy(t)) : ''}</div>
        <span class="lbl" style="color:${color}">${label}${t && t.state === 'running' ? ' · ' + dur(t.duration) : ''}</span><span class="led ${led}"></span></button>`;
      if (t && t.files && t.files.length) html += attHtml(t.id, t.files, t.machine);
    }
  }
  for (const p of pending) {
    const names = [...p.text.matchAll(PIECE_LINE)].map((m) => m[1].split('/').pop());
    const text = withoutPieces(p.text), clips = names.map((n) => '📎 ' + esc(n)).join('<br>');
    html += `<div class="b-user${p.unsure ? '' : ' pending'}">${esc(text)}${clips ? `<div class="pj-names">${clips}</div>` : ''}<div class="ts">${p.unsure ? i18n.t('ui.envoye_non_confirme') : p.ok ? i18n.t('ui.en_file') : p.checking ? i18n.t('ui.verification_2') : i18n.t('ui.envoi_2')}</div></div>`;
  }
  if (D && D.online && D.menu) html += menuHtml(); // before the typing dots: chatTyping() appends those at the end
  if (typing) html += TYPING_HTML();
  domPatch(chatEl, html || ('<div class="empty">' + i18n.t('ui.la_conversation_apparaitra_ici') + '</div>')); // in place: only the new messages are created
  if (atBottom || force) chatEl.scrollTop = chatEl.scrollHeight;
}
const TYPING_HTML = () => '<div class="typing" aria-label="' + i18n.t('ui.le_producer_reflechit') + '"><i></i><i></i><i></i></div>';
// Typing dots at the end of the conversation, added or removed alone (kept at the bottom if the reader was there)
function chatTyping(on) {
  const ty = chatEl.querySelector(':scope > .typing');
  if (on === !!ty) return;
  if (!on) { ty.remove(); return; }
  const atBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 120;
  chatEl.insertAdjacentHTML('beforeend', TYPING_HTML());
  if (atBottom) chatEl.scrollTop = chatEl.scrollHeight;
}
// ---------- suggested reply ----------
// Maestro sometimes ends a message with `<!-- suggestion: … -->` (removed by the server → `suggest`).
// Only the one on Maestro's last message counts, as long as the Director has sent nothing since. PC: ghost text
// (placeholder) in the empty field, Tab accepts it; phone / touch: "↳ …" chip above.
const suggEl = $('#sugg'), MSG_PH = msgEl.placeholder;
setPh(msgEl, MSG_PH);
function suggestion() {
  if (!D || pending.length) return null;
  for (let i = D.chat.length - 1; i >= 0; i--) {
    const it = D.chat[i];
    if (it.k === 'user') return null;
    if (it.k === 'maestro') return it.suggest ? { id: it.id, text: it.suggest } : null;
  }
  return null;
}
let suggNow = null; // suggestion displayed (null: none)
function renderSugg() {
  const s = suggestion();
  const show = s && !msgEl.value && !pieces.length && !rec && !dictDirect && dpEl.hidden ? s : null;
  suggNow = show;
  const chip = !!show && (isPhone() || touchKb.matches);
  const ph = show && !chip ? `${show.text}   ⇥ Tab` : MSG_PH;
  msgEl.classList.toggle('ghost', !!show && !chip);
  setPh(msgEl, ph);
  if (suggEl.hidden === chip) suggEl.hidden = !chip;
  if (chip && suggEl.dataset.id !== show.id + show.text) {
    suggEl.dataset.id = show.id + show.text;
    suggEl.innerHTML = `<span aria-hidden="true">↳</span> <span class="sugg-t">${esc(show.text)}</span>`;
    suggEl.title = i18n.t('ui.reprendre_cette_reponse_ze', show.text);
  }
}
function takeSugg() {
  const s = suggNow; if (!s) return false;
  if (isPhone()) { suggNow = null; suggEl.hidden = true; send(s.text, true, null, null, true).then(renderSugg); return true; } // no field: the chip is sent as is
  msgEl.value = s.text; dictPrefix = ''; dictFixes = [];
  autosize(); msgEl.focus({ preventScroll: true });
  msgEl.setSelectionRange(msgEl.value.length, msgEl.value.length);
  renderSugg();
  return true;
}
suggEl.addEventListener('click', takeSugg);
msgEl.addEventListener('keydown', (e) => {
  if (e.key === 'Tab' && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && !e.isComposing && !msgEl.value && suggNow && takeSugg()) e.preventDefault();
});
for (const t of ['input', 'paste', 'focus', 'blur']) msgEl.addEventListener(t, () => setTimeout(renderSugg));
phoneMQ.addEventListener?.('change', renderSugg);
phoneMQ.addEventListener?.('change', () => { if (D) { sigs.questions = null; renderQuestions(); } }); // phone list: rendered on the phone layout only

chatEl.addEventListener('click', (e) => { // button of a module on a message
  const b = e.target.closest('[data-msg-btn]'); if (!b) return;
  const id = b.closest('.b-mae')?.dataset.item, it = D?.chat.find((x) => x.id === id);
  if (it) MOD.msgs.find((x) => x.module + ':' + x.id === b.dataset.msgBtn)?.click(it);
});
chatEl.addEventListener('click', (e) => { const c = e.target.closest('[data-task]'); if (c && c.dataset.task) openTaskWin(c.dataset.task); });
// Claude Code menu left open on the Producer's screen (/mcp, /config…: `menu` of /api/state): it receives nothing
// until it is closed. Banner at the bottom of the conversation, button = Escape until the menu is gone.
function menuHtml() {
  return `<div class="b-menu" role="alert"><span class="led led-r"></span><div><b>${i18n.t('ui.producer_bloque_dans_un_menu')}</b>`
    + `<small>${i18n.t('ui.menu_ouvert_detail', esc(D.menu))}</small></div>`
    + `<button type="button" class="ctx-btn" data-menu-close${menuClosing ? ' disabled' : ''}>${menuClosing ? i18n.t('ui.fermeture') : i18n.t('ui.fermer_le_menu')}</button></div>`;
}
chatEl.addEventListener('click', async (e) => {
  if (!e.target.closest('[data-menu-close]') || menuClosing) return;
  menuClosing = true;
  renderChat();
  try {
    const r = await post('/api/menu/close');
    D.menu = r.menu || null;
    if (r.menu) toast(i18n.t('ui.menu_toujours_ouvert'));
  } catch (err) { toast(err.message); }
  menuClosing = false;
  renderChat();
});

// ---------- TO DECIDE: choice cards ----------
// One card per worker question not taken over by Maestro or per open registry item, one section
// per question. Options of a question → one button each + "Other…". The answer goes into the
// conversation, as if the Director had typed it.
// Option written on its own line (after splitOptions): "A : …", "A) …", "1) …", "- B : …",
// short label before "—", detail after; "(recommended)" marks the suggested option.
const OPT_LINE = /^\s*(?:[-*•]\s+)?\**([A-H]|[1-9])\**\s?[):]\**\s+(\S.*)$/;
const REC_MARK = /\s*[([]\s*(?:option\s+)?(?:[Rr]ecommand[ée]e?|[Mm]a recommandation|[Rr]ecommended|[Cc]onseill[ée]e?)\s*[)\]]|\s+[—–-]\s+(?:[Rr]ecommand[ée]e?|[Rr]ecommended|[Mm]a recommandation)\s*$/;
const REC_REF = /(?:[Rr]ecommandation|[Rr]ecommand[ée]e?|[Mm]a recommandation|[Jj]e recommande|[Jj]e conseille)\s*(?:est\s*)?:?\s*(?:l[’']option\s*)?\(?\**([A-H1-9])\b/;
const REC_TAIL = /[.;,]?\s+((?:[Mm]a recommandation|[Jj]e recommande|[Jj]e conseille|[Rr]ecommandation|[Rr]ecommand[ée]e?)\s*:?\s*\(?\**[A-H1-9]\b.*)$/;
// Recommendation sentence in a question's text: line "Recommandation : …" or end of sentence
// "… ? Recommandation : A, parce que …" → taken out of the text, shown on its own line (.l-reco).
const REC_LINE = /^\s*[-*•>]?\s*\**(?:[Mm]a )?[Rr]ecommandation\**\s*:\s*\**\s*(\S.*)$/;
const REC_SENT = /([.!?])\s+(?:[Mm]a )?[Rr]ecommandation\s*:\s*(\S.*)$/;
const optSplit = (s) => s.match(/^(.+?)\s+[—–]\s+(.+)$/) || s.match(/^(.+?)\s+-\s+(.+)$/);
// The button already shows the letter: "A — Red", "A · Red", "A : Red" under button A → "Red". Only the button's own letter,
// followed by one of these signs and a space ("A new look", "A/B test", "C:\\dir", "B — …" under A: untouched)
function noKey(key, s) {
  const m = String(s).match(/^\s*\**([A-H])\**\s*[—–·:]\**\s+(\S.*)$/s);
  return m && m[1] === key ? m[2] : s;
}
// Options as the server read them (`card`, dispatch/decision_card.py): letter written in the label given to the button,
// label cleaned, one recommendation. Another number of options (older server, texts read otherwise): the page's own
function cardOpts(card, opts) {
  if (!opts.length || card?.options?.length !== opts.length) return opts;
  return opts.map((o, i) => {
    const c = card.options[i];
    return { ...o, key: c.key, label: c.label, desc: c.description, mark: c.mark || '', rec: c.key === card.recommended };
  });
}
function optOf(key, s) {
  const rec = REC_MARK.test(s);
  s = noKey(key, s.replace(REC_MARK, '').trim()); // before the split: "A — Red — warmer" is not the label "A"
  const m = optSplit(s);
  return { key, label: m ? m[1].trim() : s, desc: m ? m[2].trim() : '', rec };
}
// Letters of the option lines that follow one another from line i (blank and recommendation lines skipped), in the order written
// ("B : …" then "A : …"), when they are exactly A, B, C… or 1, 2, 3…; otherwise null: options read in order only
function optRun(lines, i) {
  const keys = [];
  for (; i < lines.length; i++) {
    const m = lines[i].match(OPT_LINE);
    if (m) keys.push(m[1]); else if (lines[i].trim() && !REC_LINE.test(lines[i])) break;
  }
  const base = /\d/.test(keys[0]) ? 49 : 65;
  return keys.length > 1 && [...keys].sort().every((k, j) => k.charCodeAt(0) === base + j) ? keys : null;
}
// Text → { text (without the option lines), opts[], subs[] }; a sequence "1) … ? 2) … ?" is a
// list of sub-questions (each Yes / No), not options. Fewer than 2 options: none.
function parseQuestion(src) {
  const lines = String(src || '').trim().split('\n').map(splitOptions).join('\n').split('\n');
  const opts = [], rest = [];
  let first = null, closed = false, reco = '', run = null;
  for (const [i, l] of lines.entries()) {
    const m = !closed && l.match(OPT_LINE);
    if (m && !first) run = optRun(lines, i);
    const want = run ? run[opts.length] : first && String.fromCharCode(first.charCodeAt(0) + opts.length);
    if (m && (first || run ? m[1] === want : m[1] === 'A' || m[1] === '1')) {
      // "B) Postgres. Ma recommandation : B": the recommendation sentence goes back to the text
      const tail = m[2].match(REC_TAIL);
      first = first || m[1]; opts.push(optOf(m[1], tail ? m[2].slice(0, tail.index) : m[2]));
      if (tail) { const r = tail[1].match(REC_LINE); if (r) reco = r[1]; else rest.push(tail[1]); }
      continue;
    }
    const r = l.match(REC_LINE), sent = !r && l.match(REC_SENT);
    if (r) { reco = r[1]; continue; }
    if (sent) { reco = sent[2]; rest.push(l.slice(0, sent.index + 1)); continue; }
    if (first && l.trim()) closed = true;
    rest.push(l);
  }
  if (opts.length < 2) { // not an option list: whole text, except the recommendation sentence
    const text = lines.filter((l) => !REC_LINE.test(l)).map((l) => { const m = l.match(REC_SENT); return m ? l.slice(0, m.index + 1) : l; });
    return { text: text.join('\n').trim(), opts: [], subs: [], reco };
  }
  const text = rest.join('\n').trim();
  if (/\d/.test(first) && opts.every((o) => /\?\s*$/.test([o.label, o.desc].filter(Boolean).join(' — ')))) {
    return { text, opts: [], subs: opts.map((o) => ({ key: o.key, text: [o.label, o.desc].filter(Boolean).join(' — ') })), reco };
  }
  const ref = text.match(REC_REF)?.[1] || recKey(reco);
  if (ref && !opts.some((o) => o.rec)) opts.forEach((o) => { o.rec = o.key === ref; });
  return { text, opts, subs: [], reco };
}
// Registry: field `options` [{label, description}] (otherwise extracted from the text); `recommended` =
// index (0 = first), letter or label; failing that, the recommendation starting with the letter.
function loopOptions(l) {
  if (!Array.isArray(l.options) || l.options.length < 1) {
    const p = parseQuestion(l.question);
    if (!p.opts.length) return { text: p.subs.length ? String(l.question || '') : p.text, opts: [], reco: p.reco }; // sub-questions: whole text
    if (p.opts.length && l.recommendation && !p.opts.some((o) => o.rec)) {
      const k = recKey(l.recommendation);
      p.opts.forEach((o) => { o.rec = o.key === k; });
    }
    return { text: p.text, opts: p.opts, reco: p.reco };
  }
  const opts = l.options.slice(0, 8).map((o, i) => {
    const key = String.fromCharCode(65 + i);
    return { ...(typeof o === 'string' ? optOf(key, o) : { key, label: noKey(key, String(o?.label || '')), desc: String(o?.description || ''), rec: false }), i, img: !!o?.has_image };
  }).filter((o) => o.label); // i: index of the option on the server (GET /api/loop/image), img: it has a picture
  const r = l.recommended;
  const hit = typeof r === 'number' ? opts[r]
    : typeof r === 'string' && r.trim() ? opts.find((o) => o.key === r.trim().toUpperCase() || [o.label, String(l.options[o.i]?.label ?? l.options[o.i])].some((x) => x.trim().toLowerCase() === r.trim().toLowerCase()))
      : opts.find((o) => o.key === recKey(l.recommendation));
  if (hit) hit.rec = true;
  return { text: String(l.question || ''), opts };
}
const recKey = (s) => (String(s || '').match(/^\s*\**\(?([A-H])\b(?![’'])/) || String(s || '').match(REC_REF) || [])[1];

const qAnswered = new Map(); // section id → {a: answer sent from this device, sig: question answered}
// Answer sent to THIS question: an item re-posted under the same id (text, options or recommendation
// changed — e.g. `audit-reprise` of 2026-12-08) is not answered; closed decision → forgotten (autoDecs)
// Same fingerprint as the server's mark (`dsig` of the card), so that a card it gives back (reasked) is never greyed:
// a description or the recommended option alone may change. Without dsig (old server): the text shown.
const qSig = (s) => s.dsig || JSON.stringify([s.text, s.opts.map((o) => o.label), s.reco || '']);
const qDone = (s) => { const e = qAnswered.get(s.id); return e && e.sig === qSig(s) ? e.a : ''; };
const qPicks = new Map();    // section id → checked choice (multi-question card)
const qCards = {};           // card key → model (for clicks)
const ansOf = (o) => `${o.key} — ${o.label}`;
// Answers that are the label of an option (written by a task or the Producer), not typed by the user: `external` of send()
const extAns = (secs, ids) => ids.filter(([id, a]) => secs.find((s) => s.id === id)?.opts.some((o) => ansOf(o) === a)).map(([, a]) => a);

// Worker question alone (not taken over in the registry): options "A : … / B : …" extracted from the
// text; recommendation without options → "Follow the recommendation". Answer: "Réponse à la question
// de la tâche …" (Maestro relays it via follow_up).
function taskCard(t) {
  const p = parseQuestion(t.question || i18n.t('ui.question_sans_texte_voir_le_compte'));
  p.opts = cardOpts(t.card, p.opts);
  const hasReco = !p.opts.length && !p.subs.length && !!p.reco;
  const head = i18n.t('ui.reponse_a_la_question_de_la', t.id, t.project);
  const secs = p.subs.length
    ? p.subs.map((s) => ({ id: `${t.id}#${s.key}`, label: i18n.t('ui.question', s.key), text: s.text, opts: [], yesNo: true,
      part: (a) => `${s.key}) ${a}`, msg: (a) => `${head} : ${s.key}) ${a}` }))
    : [{ id: t.id, text: p.text, opts: p.opts, yesNo: !p.opts.length && !hasReco, reco: hasReco ? p.reco : '', recoLine: p.reco, part: (a) => a, msg: (a) => `${head} : ${a}` }];
  secs[0].card = t.card || null;
  secs[0].dv = [t.id, '']; // visuals of the task, once (first section)
  for (const s of secs) s.dsig = t.dsig || '';
  return { key: 't:' + t.id, dsig: t.dsig || '', proj: t.project || '', title: taskTitle(t) || t.project || t.id, meta: decOrigin(t.id, t.project, t.machine),
    age: t.ended_ago != null ? i18n.t('ui.il_y_a_ze', dur(t.ended_ago)) : '', asked: t.ended_ago != null ? i18n.t('ui.bv_demande', dur(t.ended_ago)) : '',
    rep: t.id, dismiss: t.id, intro: p.subs.length ? p.text : '', secs, all: (parts) => `${head} :\n${parts.join('\n')}` };
}
// Origin in small text: "task <id> · <project> · <machine>" or "Maestro · <project>" (+ linked task)
function decOrigin(task, proj, machine, loop) {
  return (loop ? [i18n.t('html.producer'), proj, task && i18n.t('ui.tache_ze', task)] : [i18n.t('ui.tache_ze', task), leadOf(proj, machine)]).filter(Boolean).join(' · ');
}
// "File without action": outdated question (settled elsewhere) removed without follow_up — first click = "Confirm?"
const dismissBtn = (id) => `<button type="button" class="q-more q-dismiss" data-dismiss="${esc(id)}" title="${i18n.t('ui.question_depassee_la_retirer_sans_relanc')}">${i18n.t('ui.classer_sans_suite')}</button>`;
const taskLink = (id) => `<button type="button" class="q-more" data-open-task="${esc(id)}" title="${i18n.t('ui.ouvrir_la_tache_demande_compte_rendu')}">${i18n.t('ui.details')}</button>`;
// Dates of a registry item, on hover
function loopTip(l) {
  const tip = l.pushed ? i18n.t('ui.rappel_envoye_ze', new Date(l.pushed).toLocaleString(i18n.locale, { dateStyle: 'short', timeStyle: 'short' })) : '';
  return [i18n.t('ui.demande_le_ze', l.asked_at || l.date || '?'), l.last_reminded ? i18n.t('ui.relance_producer_ze', l.last_reminded) : '', tip].filter(Boolean).join(' · ');
}
// A registry decision = one card (one window on PC)
// History of a registry item (`historique`, steps separated by " | ", oldest first): collapsed
const histSteps = (h) => String(h || '').split(/\s+\|\s+/).map((x) => x.trim()).filter(Boolean);
function loopCard(l, tasks) {
  const proj = l.project || '', o = loopOptions(l), m = (a) => i18n.t('ui.decision_en_attente', l.id, proj ? ' (' + proj + ')' : '', a);
  const reco = l.recommendation || o.reco || '', opts = cardOpts(l.card, o.opts);
  // Title: the item's own `label`, otherwise the linked task (absent once old), otherwise the project
  const t = tasks[l.task_id], title = l.label || taskTitle(t) || proj || i18n.t('html.producer');
  return { key: 'l:' + l.id, dsig: l.dsig || '', task: l.task_id || '', title, meta: decOrigin(l.task_id, proj, l.machine, true),
    proj, ch: l.chantier || '', chT: l.chantier_titre || '', days: l.age_days,
    age: loopAge(l), asked: l.age_days == null ? '' : l.age_days < 1 ? i18n.t('ui.bv_demande_auj') : i18n.t('ui.bv_demande', dur(l.age_days * 86400)), tip: loopTip(l), rep: t ? t.id : '', intro: '',
    secs: [{ id: l.id, card: l.card || null, dsig: l.dsig || '', loop: l.id, label: '', age: '', text: o.text || i18n.t('ui.sans_texte'), opts, reco, recoLine: reco, hist: histSteps(l.historique), part: m, msg: m, dv: [l.task_id || '', `${l.question || ''} ${reco}`] }], all: (parts) => parts.join('\n') };
}
// Everything waiting for an answer from the Director ("TO DECIDE"): worker questions not taken over by
// Maestro, then open registry items (one card each)
function decItems() {
  const covered = loopTasks(), tasks = taskById();
  return [...openQs().filter((t) => !covered.has(t.id)).map(taskCard), ...(D?.open_loops || []).filter((l) => !l.kind).map((l) => loopCard(l, tasks))]; // kind "action": To do window
}
// Row of the state behind a card: registry item (l:<id>) or worker question (t:<task>), with the server's mark
// (answered_at: answered from any browser, PC or phone; reasked: the Producer rewrote it after the answer; dsig)
const decRow = (key) => { const id = String(key).slice(2); return String(key).startsWith('l:') ? (D?.open_loops || []).find((l) => l.id === id) : (D?.tasks || []).find((t) => t.id === id); };
// Answer sent, not yet closed by the Producer: mark of the server (no time limit), otherwise this desk's
// own mark for DEC_SENT_TTL (server without the mark, or mark not recorded), for the question answered only
function decSent(key) {
  if (decSending.has(key)) return true;
  const r = decRow(key);
  if (r?.answered_at) return true;
  const m = decMine.get(key);
  if (m && r?.dsig && m.sig !== r.dsig) return false; // rewritten since this tab's answer
  if (r?.reasked && (!m || m.ok)) return false; // m not ok: the server still compares with the answer before
  return (dec.sent[key] || 0) > Date.now() - DEC_SENT_TTL;
}
// Answered (server mark, any browser) and not re-asked: its window and box card leave every desk
const decDone = (key) => { const r = decRow(key); return !!r?.answered_at && !r.reasked; };
// Last answer of this tab: key → {sig: question answered, ok: the server has the mark, readings started before it are over}
const decMine = new Map();
// Mark kept on the server (answered.json), for the fingerprint of the question answered; failure = local mark only
function decMark(key, sig) {
  const r = decRow(key); sig = sig || r?.dsig;
  if (!sig) return;
  if (r && r.dsig === sig) { r.answered_at = Date.now(); r.reasked = false; } // rewritten during the send: still to decide
  const m = { sig, ok: false }; decMine.set(key, m);
  post('/api/decision/answered', { key, sig }).then(() => setTimeout(() => { m.ok = true; }, POLL_TIMEOUT)).catch(() => {});
}

// Buttons of a question without options: Yes / No, or "Follow the recommendation"; one click answers (picks, when the card
// has several questions)
function directBtns(s) {
  const done = qDone(s), pick = qPicks.get(s.id), dis = done ? 'disabled' : '', other = `<button type="button" class="key" data-other ${dis}>${i18n.t('ui.repondre')}</button>`;
  if (s.yesNo) return `<div class="q-btns">${[i18n.t('ui.oui'), i18n.t('ui.non')].map((a, i) => `<button type="button" class="key${i ? '' : ' hot'}${(done || pick) === a ? ' on' : ''}" data-ans="${a}" ${dis}>${a}</button>`).join('')}
      ${other}</div>`;
  return `<div class="q-btns">${s.reco ? `<button type="button" class="key hot${pick === i18n.t('ui.je_suis_ta_recommandation_ze') ? ' on' : ''}" data-ans="${i18n.t('ui.je_suis_ta_recommandation_ze')}" ${dis}>${i18n.t('ui.suivre_la_recommandation')}</button>` : ''}
      ${other}</div>`;
}
// One question of a card that has several (sub-questions "1) … ? 2) … ?")
function secHtml(s) {
  const done = qDone(s);
  return `<div class="q-sec" data-sec="${esc(s.id)}">${s.label ? `<div class="q-sec-head"><span class="lbl">${esc(s.label)}</span></div>` : ''}
    <div class="q-text b-mae">${qMd(s.text)}</div>${s.dv ? dvHtml(...s.dv) : ''}
    ${directBtns(s)}${done ? ('<div class="q-sent">' + i18n.t('ui.envoye_au_producer_2') + '</div>') : ''}
    ${BV.reply(s, true)}
  </div>`;
}
// Card of a decision, alone in the pane of "To decide" or in the phone panel: decision-view.js; several questions: one
// section each, sent together
function cardHtml(c) {
  qCards[c.key] = c;
  // Fully answered yet still to decide (local mark expired, asked again): usable again, never greyed until a reload
  if (!decSent(c.key) && c.secs.every((s) => qDone(s))) for (const s of c.secs) qAnswered.delete(s.id);
  if (c.secs.length === 1) return BV.html(c, c.secs[0], c.secs[0].opts.length ? '' : directBtns(c.secs[0]));
  const n = c.secs.filter((s) => qPicks.has(s.id) && !qDone(s)).length;
  return `<div class="bv bv-multi" data-card="${esc(c.key)}"><div class="bv-scroll" data-scroll>${BV.head(c)}
    ${c.intro ? `<div class="q-text b-mae">${qMd(c.intro)}</div>` : ''}${c.secs.map(secHtml).join('')}</div>
    <div class="bv-foot"><div class="q-btns"><button type="button" class="key hot" data-send-all ${n ? '' : 'disabled'}>${i18n.many(n) ? i18n.t('ui.envoyer_les_reponses', n) : i18n.t('ui.envoyer_la_reponse')}</button></div></div>
  </div>`;
}

// Phone: list of what is to decide (#o-questions, panel "questions"), then one at a time (panel "decision": « ‹ To decide »,
// « 1 of 4 »), as in the two panes of the PC. phDec: row shown (c:<chantier> or the decision key)
let phDec = null;
function phDecide(sel) { phDec = sel; phOpen('decision'); }
function phPending() { phOpen('questions'); const ids = D ? adIds(adGroups()) : []; if (ids.length === 1) phDecide(ids[0]); } // one only: shown at once
// « 1 of 4 »: rank of the decision shown among all of them, « 1–3 of 4 » for a chantier
function phDecPos() {
  if (!D) return i18n.t('html.a_decider');
  const g = adGroups(), x = g.chantiers.find((y) => y.id === phDec), all = [...g.chantiers.flatMap((y) => y.items), ...g.singles];
  const i = all.findIndex((c) => (x ? x.items[0].key : phDec) === c.key), n = x ? x.items.length : 1;
  return i < 0 ? i18n.t('html.a_decider') : i18n.t('ui.bv_pos', n > 1 ? `${i + 1}–${i + n}` : i + 1, all.length);
}
function renderQuestions() {
  const box = $('#questions');
  // PC: the list is not shown ("To decide" window); not rendered either — otherwise every block exists twice in the page
  // (pictures loaded twice, same radio groups, selectors matching both). Rendered again on a switch to the phone layout.
  if (!isPhone()) { if (box.firstChild) { box.innerHTML = ''; sigs.questions = null; } return; }
  BV.pull(box);
  if (adTyping(box)) return; // typing or dictation in an answer: the card stays in place
  const items = decItems(), live = items.filter((c) => !decSent(c.key)), g = adGroups(live); // answered = out, as in the "To decide" window (adItems)
  $('#q-title').innerHTML = `<span class="led ${live.length ? 'led-s' : ''}"></span>${live.length ? i18n.t('ui.a_decider_3', live.length) : i18n.t('ui.rien_a_decider')}`;
  let html, at = 'list';
  if (!live.length) html = items.length ? adAllHtml() : '<div class="none">' + i18n.t('ui.quand_une_decision_tattend_question_dun') + '</div>';
  else if (phStack.at(-1) === 'decision') {
    const ids = adIds(g);
    if (!ids.includes(phDec)) phDec = adHeir(phDec) || ids[0];
    const x = g.chantiers.find((y) => y.id === phDec);
    at = phDec; html = x ? `<div class="bv"><div class="bv-scroll" data-scroll>${adChHtml(x, 'p')}</div></div>` : cardHtml(g.singles.find((c) => c.key === phDec));
  } else html = `<nav class="ph-decs">${adListHtml(g, null)}</nav>`;
  if (box.dataset.at !== at) { box.replaceChildren(); sigs.questions = null; box.dataset.at = at; } // another decision: nothing kept of the one before
  if (adPatch(box, html, sigs, 'questions')) BV.after(box);
}
// Pending: decisions noted by Maestro in its registry (read-only; the answer goes into the conversation)
function loopAge(l) {
  if (l.age_days == null) return '';
  return l.age_days < 1 ? i18n.t('ui.aujourdhui_2') : i18n.t('ui.depuis_j_ze', l.age_days);
}
// New decision → shown once in the "To decide" window (dec.seen, shared between PCs). Closed decisions
// (absent from DEC_GONE consecutive reads: a registry read during its write closes nothing):
// box card and dec entries removed; the window drops them at its next rendering.
const decGone = new Map(), DEC_GONE = 3;
// Deferred placement: a decision is placed only once the state is stable — seen for
// DEC_SETTLE, Producer out of turn (D.busy: it may still take it over in the registry, answer it, file it),
// worker question already read by it (t.seen); at the latest DEC_WAIT_MAX after the first sighting (Producer
// absent, very long turn). Not ready: nothing placed, re-examined at the next read.
const decFirst = new Map(), DEC_SETTLE = 8e3, DEC_WAIT_MAX = 180e3;
function decReady(c, now) {
  if (!decFirst.has(c.key)) decFirst.set(c.key, now);
  const age = now - decFirst.get(c.key);
  if (age < DEC_SETTLE) return false;
  if (age >= DEC_WAIT_MAX || !D.online) return true;
  if (D.busy) return false;
  const t = c.key.startsWith('t:') && taskById()[c.key.slice(2)];
  return !t || !!t.seen;
}
// Worker question taken over in the registry by the Producer: its box card and the selection of the "To decide"
// window become those of the registry item, in place (no ripple) — never closed then reopened
function decRekey(from, to) {
  for (const it of wins[BOX_ID]?.items || []) if (it.k === 'dec' && it.id === from) { it.id = to; boxFill(it); if (objs.has(BOX_ID)) renderBox(); }
  if (wins[AD_ID]?.sel === from) { wins[AD_ID].sel = adTarget(to); ad.sig = ''; save(); renderAd(); }
}
function autoDecs() {
  const items = decItems(), keys = new Set(items.map((c) => c.key)), now = Date.now();
  // Taken over in the registry: new item linked to a still-open question whose window (or box card)
  // is there; not yet placed: normal placement of the item
  const prev = new Set(dec.seen || []), qOpen = new Set(openQs().map((t) => t.id)), handed = [];
  for (const c of items) {
    if (!c.task || prev.has(c.key) || !qOpen.has(c.task)) continue;
    const from = 't:' + c.task;
    if (wins[AD_ID]?.sel !== from && wins[AD_ID]?.sel !== adTarget(c.key) && !boxHas(decId(from))) continue; // selection already moved by renderAd (adSel)
    decRekey(from, c.key); handed.push(c.key);
  }
  for (const k of [...decFirst.keys()]) if (!keys.has(k)) decFirst.delete(k);
  // Worker question taken over by Maestro (hidden, not closed): its window closes, but it stays in
  // dec.seen / dec.sent; once the registry item is closed, it does not reopen by itself
  const alive = new Set([...keys, ...openQs().map((t) => 't:' + t.id)]);
  const before = JSON.stringify({ ...dec, seen: dec.seen || [] }); // null → [] only: not a change to send
  const known = [...(dec.seen || []), ...Object.keys(dec.sent)];
  for (const k of [...decGone.keys()]) if (keys.has(k)) decGone.delete(k);
  for (const k of new Set(known)) if (!keys.has(k)) decGone.set(k, (decGone.get(k) || 0) + 1);
  const hidden = (k) => !keys.has(k) && decGone.get(k) >= DEC_GONE, gone = (k) => hidden(k) && !alive.has(k);
  const seen = new Set([...(dec.seen || []), ...handed].filter((k) => !gone(k)));
  for (const k of alive) if (!keys.has(k)) seen.add(k);
  boxPrune((it) => it.k === 'dec' && (hidden(it.id) || decDone(it.id))); // decision closed or answered: its card leaves the box
  for (const k of Object.keys(dec.sent)) if (gone(k)) delete dec.sent[k];
  for (const k of Object.keys(dec.reask)) if (gone(k)) delete dec.reask[k];
  for (const k of [...decMine.keys()]) if (gone(k)) decMine.delete(k);
  // decision closed: this tab's answer is forgotten (re-posted later under the same id = new question)
  for (const k of Object.keys(qCards)) if (gone(k)) { for (const x of qCards[k].secs) { qAnswered.delete(x.id); qPicks.delete(x.id); } delete qCards[k]; }
  for (const k of [...decGone.keys()]) if (gone(k)) decGone.delete(k);
  if (!isPhone()) {
    let shown = false;
    for (const c of items) {
      // Rewritten by the Producer after the Director's answer: new question, placed again once (dec.reask, shared between PCs)
      const r = decRow(c.key);
      if (r?.reasked && r.dsig && dec.reask[c.key] !== r.dsig && seen.has(c.key)) { seen.delete(c.key); dec.reask[c.key] = r.dsig; }
      if (seen.has(c.key) || !decReady(c, now)) continue;
      seen.add(c.key);
      if (decSent(c.key)) continue;
      if (!shown || !objs.has(AD_ID)) openDecWin(c.key, false, true); // one wave per read
      shown = true;
    }
  } else for (const c of items) seen.add(c.key); // phone: nothing opens, badge and list
  if (dec.seen || seen.size) dec.seen = [...seen]; // nothing pending on a new desk: layout unchanged
  if (JSON.stringify({ ...dec, seen: dec.seen || [] }) !== before) save();
  renderAd(); renderPend();
}
// Answer sent: marked here and on the server, the decision is out of "To decide" (window and phone list) until the
// Producer closes or rewrites it
// c: the card as answered (its dsig), not the current one: the Producer may have rewritten it during the send
function decAnswered(c, quiet) {
  const { key, task } = c;
  dec.sent[key] = Date.now();
  if (task) dec.sent['t:' + task] = dec.sent[key]; // item linked to a task: its question is answered too
  decMark(key, c.dsig);
  if (task && !decRow('t:' + task)?.answered) decMark('t:' + task);
  save();
  if (!quiet) decClosed(key, i18n.t('ui.reponse_envoyee_au_producer'), i18n.t('ui.ad_decision_suivante'));
}
// Answer sent or question filed: confirmation in the "To decide" window when it shows this decision, then the next one
function decClosed(key, title, small) {
  const sel = wins[AD_ID]?.sel;
  if (ad.el && (sel === key || sel === adTarget(key))) adDone(title, small);
  renderPend();
}
const qRender = () => { sigs.questions = null; renderQuestions(); ad.sig = ''; renderAd(); };
async function qSend(text, ids, c, fixes, inp = false) { // inp: answer field, its pasted pieces go with the text
  if (c && decSending.has(c.key)) return false; // its answer is already leaving
  // this send answers the whole card: it leaves "To decide" at once (decLeave), back on failure
  const leave = c && c.secs.every((s) => qDone(s) || ids.some(([id]) => id === s.id)) ? [c.key] : [];
  if (leave.length) decLeave(leave);
  if (!await send(text, inp, fixes, extAns(c?.secs || [], ids), true)) { if (leave.length) decBack(leave); return false; }
  for (const [id, a] of ids) { const s = c?.secs.find((x) => x.id === id); qAnswered.set(id, { a, sig: s ? qSig(s) : '' }); qPicks.delete(id); BV.drop(id); }
  if (c && c.secs.every((s) => qDone(s))) decAnswered(c);
  for (const k of leave) decSending.delete(k);
  qRender();
  return true;
}

// "Pending (n)" counter in the header: a click opens "To decide" directly (PC; phone: the list), no intermediate list
const pendBtn = $('#c-pend');
function pendCounts(items = decItems()) {
  const live = items.filter((c) => !decSent(c.key));
  return { items, n: live.length };
}
function renderPend() {
  if (!D) return;
  const { items, n } = pendCounts();
  setProp(pendBtn, 'hidden', !items.length);
  setProp(pendBtn.firstElementChild, 'className', 'led ' + (n ? 'led-s' : ''));
  setText(pendBtn.lastElementChild, i18n.t('ui.en_attente_5', n));
  pendBtn.classList.toggle('none', !n);
  renderTodoBtn();
}
function pendGo() {
  if (isPhone()) { phPending(); return; }
  const keys = new Set(adItems().map((c) => c.key));
  if (!keys.size) { toast(i18n.t('ui.rien_en_attente')); return; } // only answered ones left: no empty window
  boxPrune((it) => it.k === 'dec' && keys.has(it.id)); // shown in the window: no longer in a box
  openDecWin(null); // open: selection kept, unfolded, brought forward; closed: the first chantier / decision
}
pendBtn.addEventListener('click', (e) => { e.stopPropagation(); pendGo(); });
const DISMISS_ARM_MS = 5000;
async function qDismiss(b, c) {
  if (b.disabled) return;
  if (!b.classList.contains('arm')) { // light confirmation: second click within 5 s
    b.classList.add('arm'); b.textContent = i18n.t('ui.confirmer_classer_sans_suite');
    b._arm = setTimeout(() => { b.classList.remove('arm'); b.textContent = i18n.t('ui.classer_sans_suite'); }, DISMISS_ARM_MS);
    return;
  }
  clearTimeout(b._arm); b.disabled = true; b.textContent = i18n.t('ui.classement');
  try {
    const r = await post('/api/task/dismiss', { id: c.dismiss });
    const t = (D?.tasks || []).find((x) => x.id === c.dismiss);
    if (t) { t.answered = true; t.dismissed = r.dismissed || { at: '', note: '' }; }
    decClosed(c.key, i18n.t('ui.question_classee_sans_suite'), i18n.t('ui.le_lead_nest_pas_relance'));
    qRender(); renderHist(); renderMachines();
    for (const id of taskWins.keys()) if (id === c.dismiss) renderTaskWin(id);
  } catch (err) {
    b.disabled = false; b.classList.remove('arm'); b.textContent = i18n.t('ui.classer_sans_suite');
    toast(i18n.t('ui.question_non_classee_ze', err.message));
  }
}
// Second click of a double click: the first one sent, the next decision is already under the pointer
// (phone: some browsers count every tap as a first one, so a tap right after a departure is refused too)
const DBL_TAP_MS = 400;
const dblSend = (e) => (e.detail > 1 || (isPhone() && performance.now() - decLeftAt < DBL_TAP_MS)) && !!e.target.closest('[data-ans],[data-send-pick],[data-bv-other],[data-send-all],[data-ad-send],[data-ad-reco]');
function onQClick(e) {
  if (dblSend(e)) return;
  const cardEl = e.target.closest('[data-card]'); if (!cardEl) return;
  const c = qCards[cardEl.dataset.card]; if (!c) return;
  const dm = e.target.closest('[data-dismiss]'); if (dm) return qDismiss(dm, c);
  if (e.target.closest('[data-send-all]')) {
    const ss = c.secs.filter((s) => qPicks.has(s.id) && !qDone(s));
    if (!ss.length) return;
    const ids = ss.map((s) => [s.id, qPicks.get(s.id)]);
    return qSend(ss.length === 1 ? ss[0].msg(ids[0][1]) : c.all(ss.map((s, i) => s.part(ids[i][1]))), ids, c);
  }
  const secEl = e.target.closest('[data-sec]'), s = c.secs.find((x) => x.id === secEl?.dataset.sec); if (!s) return;
  const v = e.target.closest('[data-send-pick]');
  if (v) { const a = v.dataset.sendPick; return a ? qSend(s.msg(a), [[s.id, a]], c) : undefined; }
  if (BV.click(e, c, s, secEl, BV.chosen(s))) return;
  const b = e.target.closest('[data-ans]'); if (!b) return;
  const a = b.dataset.ans;
  if (c.secs.length === 1) return qSend(s.msg(a), [[s.id, a]], c);
  if (qPicks.get(s.id) === a) qPicks.delete(s.id); else qPicks.set(s.id, a);
  qRender();
}
async function onQSubmit(e) {
  e.preventDefault();
  const inp = e.target.querySelector('input'), v = inp.value.trim(), d = dictPrefixOf(inp); // dictated answer: "[voice]" at the start
  const c = qCards[e.target.closest('[data-card]')?.dataset.card], s = c?.secs.find((x) => x.id === e.target.closest('[data-sec]').dataset.sec);
  if (!(v || fpList(inp.id).length) || !s) return;
  Object.assign(BV.S(s), { open: true }); BV.typed(s, inp.value); // kept if the send fails
  if (await qSend(d.prefix + s.msg(v), [[s.id, v]], c, d.prefix ? d.fixes : [], inp)) { dictClear(inp); return; }
  // not sent: the card was rewritten when it came back; the typed answer returns to its field
  const back = [...document.querySelectorAll(`[data-card="${CSS.escape(c.key)}"] [data-sec="${CSS.escape(s.id)}"] .q-reply`)].find((f) => f.isConnected);
  const bi = back?.querySelector('input');
  if (bi) { back.hidden = false; if (bi !== inp) bi.value = inp.value; bi.focus({ preventScroll: true }); } // same field when the card was patched in place
}
$('#questions').addEventListener('click', onQClick); $('#questions').addEventListener('submit', onQSubmit);
$('#questions').addEventListener('click', onAdClick); $('#questions').addEventListener('input', onAdInput);
world.addEventListener('click', (e) => { if (e.target.closest('.dwin-body')) onQClick(e); });
world.addEventListener('submit', (e) => { if (e.target.closest('.dwin-body')) onQSubmit(e); });

// ---------- Web Push notifications (reminders of pending decisions) ----------
// Per-device subscription: server VAPID key, subscription sent to /api/push/subscribe (which
// sends a test notification). On iPhone: only from the home screen icon.
const pushBtn = $('#push-btn');
const pushOk = 'serviceWorker' in navigator && 'PushManager' in window && i18n.t('ui.notification') in window && isSecureContext;
let swReg = null;
async function pushState() {
  let sub = null;
  if (pushOk) {
    try { swReg = swReg || await navigator.serviceWorker.register('/sw.js'); sub = await swReg.pushManager.getSubscription(); } catch (e) { /* denied */ }
  }
  pushBtn.classList.toggle('on', !!sub);
  pushBtn.classList.toggle('off', !sub);
  pushBtn.title = !pushOk ? i18n.t('ui.notifications_indisponibles_ici') : sub ? i18n.t('ui.notifications_activees_sur_cet_appareil_') : i18n.t('ui.notifications_desactivees_sur_cet_appare');
  pushBtn.setAttribute('aria-label', pushBtn.title);
  pushBtn.setAttribute('aria-pressed', !!sub);
  return sub;
}
pushBtn.addEventListener('click', async () => {
  if (!pushOk) {
    const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    return toast(ios ? i18n.t('ui.sur_iphone_partager_sur_lecran_daccueil')
      : !isSecureContext ? i18n.t('ui.notifications_ouvre_le_bureau_en_https', httpsHost()) : i18n.t('ui.ce_navigateur_ne_gere_pas_les'));
  }
  try {
    const cur = await pushState();
    if (cur) {
      if (!confirm(i18n.t('ui.desactiver_les_notifications_sur_cet_app'))) return;
      await post('/api/push/unsubscribe', { endpoint: cur.endpoint }).catch(() => {});
      await cur.unsubscribe();
      toast(i18n.t('ui.notifications_desactivees_sur_cet_appare_2'));
    } else {
      if (await Notification.requestPermission() !== 'granted') return toast(i18n.t('ui.notifications_refusees_a_autoriser_dans_'));
      const k = await (await fetch('/api/push/key')).json();
      if (!k.key) throw new Error(k.error || i18n.t('ui.cle_indisponible'));
      const raw = Uint8Array.from(atob(k.key.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
      pushBtn.classList.add('wait'); pushBtn.title = i18n.t('ui.activation_des_notifications');
      toast(i18n.t('ui.activation_des_notifications_abonnement_'));
      const sub = await swReg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: raw });
      let r;
      try { r = await post('/api/push/subscribe', { subscription: sub.toJSON(), label: (navigator.userAgent.match(/iPhone|iPad|Android|Windows|Mac OS X|Linux/) || ['appareil'])[0] }); }
      catch (err) { await sub.unsubscribe().catch(() => {}); throw new Error(i18n.t('ui.le_homelab_refuse_labonnement_service_de', err.message, new URL(sub.endpoint).host)); }
      if (r.test === 404 || r.test === 410) { await sub.unsubscribe().catch(() => {}); throw new Error(i18n.t('ui.le_service_de_push_refuse_cet', r.test)); }
      toast(r.test >= 200 && r.test < 300 ? i18n.t('ui.notifications_activees_sur_cet_appareil__2')
        : i18n.t('ui.abonnement_enregistre_mais_la_notificati', r.test ? i18n.t('ui.erreur_0', r.test) : i18n.t('ui.injoignable')));
    }
  } catch (e) { toast((i18n.t('ui.notifications') + ' ') + (e.message || e)); }
  pushBtn.classList.remove('wait');
  pushState();
});
pushState();

const ago = (sec) => (sec < 90 ? i18n.t('ui.a_linstant') : sec < 5400 ? i18n.t('ui.il_y_a_0_min', Math.round(sec / 60)) : sec < 129600 ? i18n.t('ui.il_y_a_0_h', Math.round(sec / 3600)) : i18n.t('ui.il_y_a_0_j', Math.round(sec / 86400)));
function resetAt(sec) {
  const d = new Date(sec * 1000);
  const opt = d - Date.now() < 20 * 36e5 ? { hour: '2-digit', minute: '2-digit' } : { weekday: 'short', hour: '2-digit', minute: '2-digit' };
  return d.toLocaleString(i18n.locale, opt);
}
// Quota window: share used (0-100), or 0 if the window restarted since the reading.
// pace = ideal pace (0-100) = share of the window already elapsed; ahead = consumption ahead of it.
const WIN = { five_hour: 5 * 3600, seven_day: 7 * 86400 };
const left = (sec) => {
  const m = Math.max(1, Math.round(sec / 60));
  return m < 60 ? i18n.t('ui.0_min', m) : m < 1440 ? i18n.t('ui.0_h_1', Math.floor(m / 60), m % 60 ? ' ' + String(m % 60).padStart(2, '0') : '') : i18n.t('ui.0_j_1_h', Math.floor(m / 1440), Math.floor((m % 1440) / 60));
};
function win(w, len) {
  if (!w || w.used == null) return null;
  const done = w.resets && w.resets * 1000 < Date.now();
  const pc = done ? 0 : clamp(Math.round(w.used * 100), 0, 100);
  const rest = !done && w.resets ? w.resets - Date.now() / 1000 : null;
  const pace = rest != null ? clamp(Math.round(100 * (1 - rest / len)), 0, 100) : null;
  const tip = i18n.t('ui.utilises', pc) + (pace != null ? (` ` + i18n.t('ui.rythme_ideal_reset_dans', pace, left(rest))) : done ? (' ' + i18n.t('ui.fenetre_repartie')) : '');
  return { pc, reset: done ? null : w.resets, fresh: done, pace, ahead: pace != null && pc > pace, tip };
}
function quotaParts(q, account) {
  const five = win(q && q.five_hour, WIN.five_hour), week = win(q && q.seven_day, WIN.seven_day);
  const hot = (w) => (w && w.pc >= 85 ? 'var(--r)' : null);
  const p5 = five ? five.pc : 0, p7 = week ? week.pc : 0;
  const tips = [five && i18n.t('ui.5_h_0', five.tip), week && i18n.t('ui.7_jours_0', week.tip)].filter(Boolean);
  return {
    q, five, week, p5, p7, c5: hot(five) || 'var(--o)', c7: hot(week) || 'var(--v)', tips,
    crit: p5 > CRIT || p7 > CRIT,
    stale: q && Date.now() / 1000 - q.at > 12 * 3600,
    seen: q ? ' ' + i18n.t('ui.releve_0', ago(Date.now() / 1000 - q.at)) : '',
    aria: five ? i18n.t('ui.quota_du_compte_sur_5_heures', account || '', p5, p7) : i18n.t('ui.quota_pas_encore_releve_2'),
  };
}
// Cards are rebuilt when what they show changes (renderMachines, machKey): without alignment, the orbit and indicator lights would restart from
// zero (jump). --ph = negative delay that aligns their phase with the animation clock (1.6 s period).
// Beyond CRIT % (95; 5 h or 7 d window), the red gauge (≥ 85 %) pulses: halo aligned on the animation clock
// (3.2 s period) so it does not restart from zero at each reading.
const CRIT = 95;
const critPhase = () => `;--pc:-${Math.round((document.timeline?.currentTime ?? performance.now()) % 3200)}ms`;
const phase = () => `--ph:-${Math.round((document.timeline?.currentTime ?? performance.now()) % 1600)}ms`;
// Pace marker: small dot placed on the ring at the angle of elapsed time; the share consumed beyond it
// (--k = start of the lead) takes the --ahead tint.
const paceDot = (w, ring) => (w && w.pace != null ? `<i class="pace ${ring}${w.ahead ? ' ahead' : ''}" style="--a:${w.pace / 100}turn"></i>` : '');
const kOf = (w) => (w && w.ahead ? w.pace : w ? w.pc : 0);
function dialHtml(Q, busy, title, cls = '') {
  return `<div class="dial ${cls}${busy ? ' busy' : ''}${Q.five ? '' : ' dim'}${Q.stale ? ' stale' : ''}${Q.crit ? ' crit' : ''}" data-tm role="img" aria-label="${esc([Q.aria, ...Q.tips].join('. '))}" title="${esc([title, ...Q.tips].join('\n'))}"
    style="--c5:${Q.c5};--c7:${Q.c7};--p5:${Q.p5}%;--p7:${Q.p7}%;--k5:${kOf(Q.five)}%;--k7:${kOf(Q.week)}%;${phase()}${critPhase()}">
    <div class="dial-gap"><div class="dial-wk"><div class="dial-core"><b>${Q.five ? Q.p5 : '—'}</b>${Q.five ? '<small>%</small>' : ''}</div></div></div>
    ${paceDot(Q.five, 'p5')}${paceDot(Q.week, 'p7')}
  </div>`;
}
function chipsHtml(Q, none, short) { // short: console header, resume time in the tooltip only
  const chip = (c, k, p, w) => `<span class="q-chip${w.ahead ? ' ahead' : ''}${p > CRIT ? ' crit' : ''}" data-tm title="${esc(w.tip)}"${p > CRIT ? ` style="${critPhase()}"` : ''}><i style="background:${c}"></i>${k} <b>${p} %</b>${w.ahead ? `<span class="q-ahead" aria-label="${i18n.t('ui.en_avance_de_points_sur_le', p - w.pace)}">+${p - w.pace}</span>` : ''}${short ? '' : `<span class="q-r">${w.fresh ? i18n.t('ui.repartie') : '↻ ' + resetAt(w.reset)}</span>`}</span>`;
  return Q.five ? chip(Q.c5, '5 h', Q.p5, Q.five) + (Q.week ? chip(Q.c7, i18n.t('ui.sem'), Q.p7, Q.week) : '') : `<span class="q-none">${none}</span>`;
}
// PC resources (metrics_probe.py, every minute): gauge color based on SEUILS (seuils.js)
const GiB = 2 ** 30;
const GO_DEC = (0.5).toLocaleString(i18n.locale).charAt(1); // decimal separator of the locale
const go = (b) => i18n.t('ui.0_go', b >= 100 * GiB ? Math.round(b / GiB) : (b / GiB).toFixed(1).replace('.', GO_DEC));
const pair = (a, b) => i18n.t('ui.0_1_go', (a / GiB).toFixed(1).replace('.', GO_DEC), Math.round(b / GiB));
function resParts(x) {
  if (!x || !x.at) return null;
  const h = x.hist || [];
  const cpuAvg = moyenneRecente(h, 1);
  const peak = (i) => h.reduce((a, r) => Math.max(a, r[i] ?? 0), 0);
  const ramPc = x.ram && x.ram.total ? (100 * x.ram.used) / x.ram.total : null;
  const libre = x.commit && x.commit.total ? x.commit.total - x.commit.used : null; // reservable memory (docs/memory.md)
  const g = (x.gpus || [])[0];
  const vram = g && g.mem_total ? (100 * g.mem_used) / g.mem_total : null;
  const disks = (x.disks || []).map((d) => ({ ...d, pc: d.size ? 100 - (100 * d.free) / d.size : 0 }));
  const dlvl = (d) => niveauDisque(d.pc, d.free);
  const tlvl = g ? niveau(g.temp, SEUILS.gpuTemp) : '';
  const worst = disks.slice().sort((a, b) => NIV.indexOf(dlvl(b)) - NIV.indexOf(dlvl(a)) || a.free - b.free)[0];
  const r = {
    age: Date.now() / 1000 - x.at, offline: !!x.offline,
    cpu: { v: x.cpu, peak: peak(1), lvl: niveau(cpuAvg, SEUILS.cpu) },
    ram: { v: ramPc, peak: peak(2), lvl: x.commit_low ? 'alert' : niveau(ramPc, SEUILS.ram),
      txt: x.commit_low ? i18n.t('ui.memoire_reservable_court', go(libre)) : x.ram ? pair(x.ram.used, x.ram.total) : '',
      tip: libre == null ? '' : i18n.t('ui.memoire_reservable', go(libre)) },
    gpu: g && { v: g.util, peak: peak(3), vram, temp: g.temp, name: g.name,
      lvl: pire(niveau(vram, SEUILS.vram), tlvl),
      txt: pair(g.mem_used * 2 ** 20, g.mem_total * 2 ** 20) },
    disk: worst && { ...worst, lvl: dlvl(worst), others: disks.filter((d) => d !== worst) },
  };
  r.alerts = [];
  if (r.cpu.lvl === 'alert') r.alerts.push(`CPU ${Math.round(cpuAvg)} %`);
  if (x.commit_low) r.alerts.push(i18n.t('ui.memoire_reservable_court', go(libre)));
  else if (r.ram.lvl === 'alert') r.alerts.push(i18n.t('ui.memoire_3', Math.round(ramPc)));
  if (r.gpu && r.gpu.lvl === 'alert') r.alerts.push(tlvl === 'alert' ? `GPU ${g.temp} °C` : `VRAM ${Math.round(vram)} %`);
  if (r.disk && r.disk.lvl === 'alert') r.alerts.push(i18n.t('ui.0_1_libres', r.disk.id, go(r.disk.free)));
  return r;
}
function meter(v, peak, lv) {
  const w = clamp(v ?? 0, 0, 100);
  return `<div class="bar ${lv}"><i style="width:${w}%"></i>${peak > w + 2 ? `<b style="left:${clamp(peak, 0, 100)}%" title="${i18n.t('ui.pic_sur_30_min', Math.round(peak))}"></b>` : ''}</div>`;
}
function resHtml(R) {
  if (!R) return ('<div class="m-res none">' + i18n.t('ui.ressources_premier_releve_dans_la_minute') + '</div>');
  const pc = (v) => (v == null ? '—' : Math.round(v) + ' %');
  const cell = (k, val, bar, sub, lv, title = '') => `<div class="res ${lv}" title="${esc(title)}"><div class="res-h"><span class="res-k">${k}</span><span class="res-v">${val}</span></div>${bar}<div class="res-s">${sub}</div></div>`;
  const cells = [
    cell('CPU', pc(R.cpu.v), meter(R.cpu.v, R.cpu.peak, R.cpu.lvl), i18n.t('ui.pic_0', pc(R.cpu.peak)), R.cpu.lvl, i18n.t('ui.charge_processeur_trait_pic_sur_30')),
    cell(i18n.t('ui.memoire_2'), pc(R.ram.v), meter(R.ram.v, R.ram.peak, R.ram.lvl), R.ram.txt, R.ram.lvl, R.ram.tip),
    R.gpu ? cell('GPU', pc(R.gpu.v), meter(R.gpu.vram, 0, R.gpu.lvl) , R.gpu.temp >= 75 ? `${R.gpu.temp} °C · ${R.gpu.txt}` : R.gpu.txt, R.gpu.lvl, i18n.t('ui.calcul_pic_c_barre_memoire_video', R.gpu.name, pc(R.gpu.v), pc(R.gpu.peak), R.gpu.temp ?? '?')) : '',
    R.disk ? cell(i18n.t('ui.disque'), go(R.disk.free), meter(R.disk.pc, 0, R.disk.lvl), i18n.t('ui.libres_sur', esc(R.disk.id)), R.disk.lvl, i18n.t('ui.espace_libre_barre_place_occupee') + (R.disk.others.length ? ' · ' + i18n.t('ui.autres_0', R.disk.others.map((d) => i18n.t('ui.0_1_libres', d.id, go(d.free))).join(', ')) : '')) : '',
  ].filter(Boolean);
  const stale = R.offline || R.age > 180;
  return `<div class="m-res${stale ? ' stale' : ''}" style="--n:${cells.length}">${cells.join('')}${stale ? `<div class="res-note">${i18n.t('ui.dernier_releve', tm(esc(ago(R.age))))}</div>` : ''}</div>`;
}
// Projects of a PC card: active ones (waiting for the Director > working > meeting) on top, the first
// in the card header; recent finishes (< 1 h) in a thin line; sleeping ones collapsed in a one-line drawer.
const PROJ_TAG = /-(studio|4090|maison|desktop|homelab)$/;
const projShort = (n) => n.replace(PROJ_TAG, '');
const oneLine = (x, n = 160) => String(x || '').replace(/\s+/g, ' ').trim().slice(0, n);
function projRows(m) {
  const tasks = (D?.tasks || []).filter((t) => t.machine === m.name);
  const meets = (D?.meetings || []).filter((x) => x.machine === m.name && meetLive(x));
  const act = [], recent = [], seen = new Set();
  // One tile per running task (more than one per project possible), oldest first; click = task window.
  // Never a question on the card (they have their own "TO DECIDE" card): a project waiting for an answer does not rise to the top.
  let ask = false, blk = false;
  for (const t of tasks.slice().reverse()) {
    if (t.state === 'running' && t.blocked) { act.push({ k: 'blk', n: t.project, t: oneLine(taskTitle(t)), d: dur(Math.max(0, Date.now() / 1000 - t.blocked.since)), id: t.id, a: t.blocked.action }); seen.add(t.project); blk = true; }
    else if (t.state === 'running') { act.push({ k: 'run', n: t.project, t: oneLine(taskTitle(t)), d: dur(t.duration), id: t.id }); seen.add(t.project); }
    else if (t.state === 'needs_input' && !t.answered) ask = true;
  }
  for (const x of meets) { act.push({ k: 'meet', n: x.project, t: oneLine(x.subject, 120), st: meetStateTxt(x), pj: meetProjects(x), d: dur(meetAge(x)), meet: x.id, led: x.turn === 'running' ? 'mt-busy' : meetSt(x)[2] }); seen.add(x.project); }
  const W = { blk: 0, run: 1, meet: 2 }; // blocked (waiting for a Director action) on top
  act.sort((a, b) => W[a.k] - W[b.k]);
  const idle = [];
  for (const p of m.projects) {
    if (seen.has(p.name) || p.state === 'question') continue;
    if (p.obsolete && p.state === 'idle') continue; // obsolete project at rest: not in « En veille » (nothing to start there)
    if (p.state === 'done' || p.state === 'failed' || p.state === 'interrupted') {
      const t = tasks.find((x) => x.project === p.name && x.state === p.state);
      const w = { done: i18n.t('ui.terminee_2'), failed: i18n.t('ui.echec_2'), interrupted: i18n.t('ui.interrompue') }[p.state];
      recent.push({ k: p.state === 'done' ? 'done' : 'fail', n: p.name, a: t ? ago(t.ended_ago ?? t.age) : '', t: oneLine(t ? taskTitle(t) : '', 80), w, id: t?.id });
    } else idle.push(p.name);
  }
  return { act, recent, idle, ask, blk };
}
// Click attributes of a row: task (task window), meeting (meeting window); write to the Producer = click on the PC name ("Sur ce PC (…), ")
// State lights from before the redesign: running = orange pulsing (.led.on), question = slate, finished = turquoise, failed = red; meeting = its card's light
const LED = { run: 'on', done: 'led-t', fail: 'led-r', blk: 'led-s' };
const ledOf = (p) => (p.k === 'meet' ? p.led : LED[p.k]) || '';
const goAttr = (p) => (p.id ? ` data-task="${esc(p.id)}" title="${i18n.t('ui.ouvrir_la_tache_0', esc(p.id))}"` : p.meet ? ` data-meet="${esc(p.meet)}" title="${i18n.t('ui.ouvrir_la_reunion')}"` : ` data-project="${esc(p.n)}" title="${i18n.t('ui.ecrire_au_producer_au_sujet_de', esc(p.n))}"`);
// Card header: PC state only (Working / In meeting + account, Idle, Off); running tasks and meetings
// are all in the "Running" list (variant A chosen by the Director on 2026-12-10)
function heroHtml(m, act, off, offTxt, lastTxt, ok) {
  const h1 = (led, txt) => `<div class="h1"><span class="led ${led}"></span><span class="st">${txt}</span>${stateActsHtml(m)}</div>`;
  if (off) return `<div class="hero off">${h1('', offTxt)}${lastTxt ? `<div class="h2" title="${i18n.t('ui.derniere_tache')}">${lastTxt}</div>` : ''}</div>`;
  if (!act.length) return `<div class="hero idle">${h1(ok ? 'led-t' : '', i18n.t('ui.au_repos'))}${lastTxt ? `<div class="h2" title="${i18n.t('ui.derniere_tache')}">${lastTxt}</div>` : ''}</div>`;
  const nT = act.filter((a) => a.k === 'run' || a.k === 'blk').length, nM = act.length - nT, nB = act.filter((a) => a.k === 'blk').length;
  const st = [nT ? (i18n.many(nT) ? i18n.t('ui.0_taches_en_cours', nT) : i18n.t('ui.0_tache_en_cours', nT)) : '', nB ? `<span class="bk">${i18n.many(nB) ? i18n.t('ui.0_attendent_ton_action', nB) : i18n.t('ui.0_attend_ton_action', nB)}</span>` : '', nM ? (i18n.many(nM) ? i18n.t('ui.0_reunions_ouvertes', nM) : i18n.t('ui.0_reunion_ouverte', nM)) : ''].filter(Boolean).join(' · ');
  return `<div class="hero busy">${h1(nT ? 'on' : ledOf(act[0]), nT ? i18n.t('ui.au_travail') : i18n.t('ui.en_reunion'))}<div class="h2">${st}</div></div>`;
}
// Row of the "Running" list: title (2 lines at most), project (meeting: "Meeting with you · project · state"); on the right RUNNING / MEETING + duration
// Meeting: its card icon (WIN_ICO.meet) in place of the round dot; the dot state becomes the color (`.mico`, `mt-busy` = the lead is answering: orange pulsing)
const meetMark = (p) => `<span class="mico ${ledOf(p)}" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${WIN_ICO.meet}</svg></span>`;
// Blocked task (k: 'blk'): slate row on top, "YOUR TURN" + the requested action, on the right BLOCKED + block duration + "Done"
const blkRowHtml = (p) => `<div class="prow blk" role="button" tabindex="0"${goAttr(p)}>${blkIco()}<div class="tx"><div class="pt">${esc(p.t)}</div><div class="bact"><b>${i18n.t('ui.a_toi')}</b>${esc(p.a)}</div><div class="sub">${i18n.t('ui.reprend_seule_des_que_cest_fait', esc(projShort(p.n)))}</div></div><div class="pr"><span class="pst">${i18n.t('ui.bloquee_2')}</span>${p.d ? `<span class="dur">${tm(p.d)}</span>` : ''}${blkDoneBtn(p.id, p.a)}</div></div>`;
const rowHtml = (p) => p.k === 'blk' ? blkRowHtml(p) : `<div class="prow ${p.k}" role="button" tabindex="0"${goAttr(p)}>${p.k === 'meet' ? meetMark(p) : `<span class="led ${ledOf(p)}"></span>`}<div class="tx"><div class="pt">${esc(p.t)}</div><div class="sub">${p.k === 'meet' ? i18n.t('ui.reunion_avec_toi', esc(p.pj || projShort(p.n)), p.st ? ' · ' + esc(p.st) : '') : esc(projShort(p.n))}</div></div><div class="pr"><span class="pst">${p.k === 'meet' ? i18n.t('ui.reunion_4') : i18n.t('ui.en_cours_3')}</span>${p.d ? `<span class="dur">${tm(p.d)}</span>` : ''}</div></div>`;
const recentHtml = (p) => `<div class="prow recent ${p.k}" role="button" tabindex="0"${goAttr(p)}><span class="led ${ledOf(p)}"></span><span class="nm">${esc(projShort(p.n))}</span><span class="s">${p.w}${p.a ? ' ' + tm(esc(p.a)) : ''}${p.t ? (p.a ? ' · ' : ' ') + esc(p.t) : ''}</span></div>`;
function drawerHtml(m, idle) {
  if (!idle.length) return '';
  const key = 'veille:' + m.name, ph = isPhone();
  return `<details class="drawer" data-meet-old="${esc(key)}"${meetOldOpen.has(key) ? ' open' : ''}><summary><span class="chev" aria-hidden="true"></span><b>${i18n.t('ui.en_veille', idle.length)}</b><span class="names">${idle.map(projShort).map(esc).join(' · ')}</span></summary>` +
    `<div class="drawer-list">${idle.map((n) => `<button type="button" class="dchip" data-project="${esc(n)}" title="${i18n.t('ui.ecrire_au_producer_au_sujet_de', esc(n))}"><span class="led"></span><span>${esc(ph ? projShort(n) : n)}</span></button>`).join('')}</div></details>`;
}
const HEALTH_FRESH = 600;  // s: maximum age of health.json (daily check) to say off / online
const LAST = { running: i18n.t('ui.en_cours_3'), done: i18n.t('ui.terminee_2'), failed: i18n.t('ui.en_echec'), interrupted: i18n.t('ui.interrompue'), needs_input: i18n.t('ui.attend_une_reponse'), cancelled: i18n.t('ui.annulee_2') };
// PC off or unreachable. Online according to the minute's reading; failing that, the daily check (8 am) as long as it is
// less than HEALTH_FRESH s old: beyond that, stale → neither "off" nor "online" on its basis (incident of 2026-12-09)
function machPower(m) {
  const h = m.health || {}, R = resParts(m.metrics), live = !!R && !R.offline && R.age < 180;
  const hFresh = (Date.now() - (Date.parse(D?.health_checked) || 0)) / 1000 < HEALTH_FRESH;
  return { off: !m.running && (R ? !live : hFresh && h.state === 'offline'), ok: live || (hFresh && h.state === 'ok') };
}
// Links and buttons of the modules on a PC card (desk.cardLink, desk.cardButton), http(s) only; one that fails is left
// out. `state`: on the first line, after the state of the PC (icon, word on hover); there, `off` = PC off, `on` = active(m), `no` = blocked(m)
const cardLinks = (m) => MOD.cards.flatMap((c) => {
  try {
    const href = c.click ? '' : String(c.href(m, D) || '');
    if (c.click ? c.visible && !c.visible(m, D) : !/^https?:\/\//i.test(href)) return [];
    const state = c.place === 'state', off = state && machPower(m).off, on = state && !!c.active?.(m, D), no = state && !!c.blocked?.(m, D);
    return [{ key: c.module + ':' + c.id, btn: !!c.click, href, label: c.label, title: String(c.title?.(m, { off, on, blocked: no }) || c.label), state, icon: c.icon, off, on, no }];
  } catch (e) { return []; }
});
function cardLinksHtml(m) {
  const l = cardLinks(m).filter((c) => !c.state);
  return l.length ? `<div class="m-links">${l.map((c) => c.btn ? `<button type="button" class="key win-btn" data-card-btn="${esc(c.key)}" data-machine="${esc(m.name)}" title="${esc(c.title)}" aria-label="${esc(c.title)}">${esc(c.label)}</button>` : `<a class="key win-btn" data-card-link="${esc(c.key)}" href="${esc(c.href)}" target="_blank" rel="noopener noreferrer" title="${esc(c.title)}" aria-label="${esc(c.title)}">${esc(c.label)} ↗</a>`).join('')}</div>` : '';
}
// First line of the card. PC off or action blocked: always a disabled button (a link cannot be disabled); off: icon struck through
const stateActsHtml = (m) => cardLinks(m).filter((c) => c.state).map((c) => {
  const at = `class="hact${c.on ? ' on' : ''}" title="${esc(c.title)}" aria-label="${esc(c.title)}"`;
  const kids = `<svg viewBox="0 0 24 24" aria-hidden="true">${WIN_ICO[c.icon] || ''}${c.off ? '<path d="M4 21 20 2"/>' : ''}</svg><span class="w">${esc(c.label)}</span>`;
  if (c.btn || c.off || c.no) return `<button type="button" ${at} data-card-${c.btn ? 'btn' : 'link'}="${esc(c.key)}" data-machine="${esc(m.name)}"${c.off || c.no ? ' disabled' : ''}>${kids}</button>`;
  return `<a ${at} data-card-link="${esc(c.key)}" href="${esc(c.href)}" target="_blank" rel="noopener noreferrer">${kids}</a>`;
}).join('');
// Lines of the modules under the state of the PC (desk.cardNote): text(m, D) empty = no line; click = the line is a button
const cardNotes = (m) => MOD.notes.flatMap((c) => {
  try { const text = String(c.text(m, D) || ''); return text ? [{ key: c.module + ':' + c.id, text, tone: String(c.tone?.(m, D) || ''), btn: !!c.click && (!c.clickable || !!c.clickable(m, D)) }] : []; } catch (e) { return []; }
});
const cardNotesHtml = (m) => cardNotes(m).map((c) => c.btn
  ? `<button type="button" class="m-note ${esc(c.tone)}" data-card-note="${esc(c.key)}" data-machine="${esc(m.name)}">${esc(c.text)}</button>`
  : `<div class="m-note ${esc(c.tone)}">${esc(c.text)}</div>`).join('');
// What a module says of its links and buttons changed (desk.cardsChanged): cards redrawn once, after the current code
let cardsDue = false;
function cardsChanged() {
  if (cardsDue) return;
  cardsDue = true;
  queueMicrotask(() => { cardsDue = false; if (D) renderMachines(); });
}
function machineHtml(m) {
  const h = m.health || {};
  const Q = quotaParts(m.quota, m.account);
  const R = resParts(m.metrics);
  const { off, ok } = machPower(m);
  const l = m.last;
  const lastTxt = l && l.state !== 'running' ? `${esc(l.title || l.project)} · ${LAST[l.state] || esc(l.state)} ${tm(esc(ago(l.ended_ago ?? l.age)))}` : '';
  // Connection: only if it requires an action
  const days = h.expires ? (Date.parse(h.expires) - Date.now()) / 864e5 : null;
  let badge = '';
  if (days != null && days < 7) badge = `<span class="m-badge" title="${i18n.t('ui.lancer_claude_auth_login_sur_ce')}">${i18n.t('ui.connexion_0', days < 1 ? i18n.t('ui.expire_aujourdhui') : i18n.t('ui.0_j', Math.floor(days)))}</span>`;
  else if (h.state === 'error') badge = `<span class="m-badge" title="${i18n.t('ui.lancer_claude_auth_login_sur_ce')}">${i18n.t('ui.connexion_a_refaire')}</span>`;
  const conn = days != null ? i18n.t('ui.connexion_valable_jusquau_0', new Date(h.expires).toLocaleDateString(i18n.locale, { day: 'numeric', month: 'long' })) : '';
  const alerts = (R && !R.offline ? R.alerts : []).map((a) => `<span class="m-badge" title="${i18n.t('ui.limite_atteinte_les_performances_peuvent')}">${esc(a)}</span>`).join('');
  const P = projRows(m);
  const offTxt = R ? i18n.t('ui.eteint_ou_injoignable') : i18n.t('ui.eteint_a_la_derniere_verification');
  const badges = alerts + badge ? `<div class="m-badges">${alerts}${badge}</div>` : '';
  return `<div class="dev machine${off ? ' is-off' : ''}${P.ask || P.blk ? ' c-ask' : ''}${P.blk ? ' c-blk' : ''}" style="${phase()}">
    <div class="m-head">
      ${dialHtml(Q, m.running, Q.aria + Q.seen + (conn ? ' · ' + conn : ''))}
      <div class="m-id">
        ${heroHtml(m, P.act, off, offTxt, lastTxt, ok)}${cardNotesHtml(m)}${badges}
        <div class="m-q" data-tm title="${esc((i18n.t('ui.compte') + ' ') + (m.account || m.name) + Q.seen)}">${chipsHtml(Q, i18n.t('ui.quota_releve_a_la_prochaine_tache'))}</div>${cardLinksHtml(m)}
      </div>
    </div>
    ${resHtml(R)}
    <div class="m-proj">${P.act.length ? `<div class="runs"><div class="lbl runs-h">${i18n.t('ui.en_cours_5')}</div>${P.act.map(rowHtml).join('')}</div>` : ''}${P.recent.map(recentHtml).join('')}${drawerHtml(m, P.idle)}</div>
    ${mTabsHtml(m)}</div>`;
}
// Engraved name of a PC: click = write to the Producer about it ("Sur ce PC (…), "), Shift + click = rename
// (no double-click: the 1st click brings the view back to the input area)
world.addEventListener('click', (e) => {
  const b = e.target.closest('[data-rename]');
  if (!b || b.querySelector('input')) return;
  if (!e.shiftKey) { writeAbout(`ce PC (${b.textContent.trim()})`); return; }
  const name = b.dataset.rename, old = b.textContent;
  const inp = document.createElement('input');
  inp.className = 'eng eng-in'; inp.value = old; inp.maxLength = 40; inp.setAttribute('aria-label', (i18n.t('ui.nom_affiche_de') + ' ') + name);
  b.replaceWith(inp); inp.focus({ preventScroll: true }); inp.select();
  let done = false;
  const finish = async (save) => {
    if (done) return; done = true;
    const v = inp.value.trim();
    if (save && v && v !== old) {
      try { await post('/api/machine', { name, place: v }); } catch (err) { toast((i18n.t('ui.renommage_impossible') + ' ') + err.message); }
    }
    const card = inp.closest('.obj'); if (card) card._mk = null; // name button to put back: rewrite even if nothing else changed
    inp.remove(); delete sigs.machines; renderMachines();
  };
  inp.addEventListener('keydown', (k) => { if (k.key === 'Enter') finish(true); if (k.key === 'Escape') finish(false); });
  inp.addEventListener('blur', () => finish(true));
});
// Card HTML without the animation phases (--ph / --pc, read from the animation clock at each build) nor the
// time strings (tm / data-tm, patched in place by tmPatch): the key that says whether a PC card must be rewritten
const machKey = (html) => tmKey(html).replace(/--p[hc]:-\d+ms/g, '');
function renderMachines() {
  if (!changed('machines', [D.machines, D.machines.map((m) => [cardLinks(m), cardNotes(m)]), D.machines.map((m) => machineTasks(m.name).map((t) => [t.id, t.state, t.answered, tasksRead.has(t.id), t.title, t.blocked])), D.meetings, mhShown, Math.floor(Date.now() / 6e4)])) return;
  const fresh = [];
  let dirty = false;
  for (const m of D.machines) {
    const id = 'm:' + m.name;
    let el = objs.get(id);
    if (!el) {
      el = document.createElement('section');
      el.className = 'mat obj';
      el.setAttribute('aria-label', (i18n.t('ui.machine') + ' ') + m.name);
      world.appendChild(el);
      fresh.push([id, el]);
    }
    if (el.querySelector('.eng-in')) { el._mk = null; continue; }
    const html = `<div class="grip" title="${i18n.t('html.deplacer_double_clic_cadrer')}"><i></i></div><button type="button" class="eng eng-btn" data-rename="${esc(m.name)}" title="${i18n.t('ui.ecrire_au_producer_a_propos_de_2', esc(m.name))}">${esc(m.place || m.name)}</button>${machineHtml(m)}`;
    // Rewritten only if what is shown changed: the signature above moves at every reading (task ages in
    // seconds, metrics), and a rebuilt card is repainted whole (visible flicker on big desks, 2026-12-14)
    // Same key: only durations / ages moved → patched in place (2026-12-15: a task's seconds rewrote the card every reading)
    const key = machKey(html);
    if (el._mk === key && tmPatch(el, html)) continue;
    el._mk = key; domPatch(el, html); dirty = true; // in place: a changed metric does not recreate the card
  }
  const gone = [...objs.keys()].filter((id) => isMach(id) && !D.machines.some((m) => 'm:' + m.name === id));
  if (!dirty && !fresh.length && !gone.length) return; // nothing rewritten: no layout reads (offsetHeight, restack, minimap)
  // New machines: half on the left, half on the right of the console, stacked
  const names = D.machines.map((m) => 'm:' + m.name);
  const left = Math.ceil(names.length / 2);
  let yl = 60, yr = 60;
  names.forEach((id, i) => {
    const el = objs.get(id) || fresh.find((f) => f[0] === id)[1];
    const h = el.offsetHeight;
    const def = i < left ? [60, yl] : [1900, yr];
    if (i < left) yl += h + 40; else yr += h + 40;
    if (!objs.has(id)) register(id, el, def);
  });
  for (const id of gone) { untrack(id); objs.get(id).remove(); objs.delete(id); }
  restack(); drawMini();
  if (tipFor) placeTip(); // anchor rebuilt with its card
}
world.addEventListener('click', (e) => {
  const bd = e.target.closest('[data-blk-done]');
  if (bd) { blkDone(bd); return; } // "Done" of a blocked task (PC card, task window)
  const cb = e.target.closest('.machine [data-card-btn]');
  if (cb) { // button of a module (desk.cardButton)
    const c = MOD.cards.find((x) => x.click && x.module + ':' + x.id === cb.dataset.cardBtn), m = D.machines.find((x) => x.name === cb.dataset.machine);
    if (c && m) c.click(m, D);
    return;
  }
  const cn = e.target.closest('.machine [data-card-note]');
  if (cn) { // line of a module (desk.cardNote)
    const c = MOD.notes.find((x) => x.module + ':' + x.id === cn.dataset.cardNote), m = D.machines.find((x) => x.name === cn.dataset.machine);
    if (c?.click && m) c.click(m, D);
    return;
  }
  if (e.target.closest('.drawer > summary')) return;
  const k = e.target.closest('.machine [data-project]');
  if (k) { writeAbout(k.dataset.project); return; }
  const t = e.target.closest('.machine [data-task]');
  if (t) { hideTip(); openTaskWin(t.dataset.task); return; }
  const mt = e.target.closest('.machine [data-meet]');
  if (mt) openMeetWin(mt.dataset.meet);
});
world.addEventListener('keydown', (e) => { const k = (e.key === 'Enter' || e.key === ' ') && e.target.closest('.prow'); if (k && e.target === k) { e.preventDefault(); k.click(); } });

// ---------- tooltip: running tasks of a PC (mouse hover, touch on mobile) ----------
// Placed in the HUD (outside the map): readable at any zoom, survives card re-rendering.
let tipPinned = false, tipTimer = 0;
const runAnchor = (name) => world.querySelector(`[data-run="${CSS.escape(name)}"]`);
function tipHtml(name) {
  const m = (D?.machines || []).find((x) => x.name === name);
  const list = (D?.tasks || []).filter((t) => t.machine === name && t.state === 'running');
  const head = `<div class="lbl tip-h">${i18n.t('ui.en_cours_sur', esc(m?.place || name))}</div>`;
  if (!list.length) return head + ('<div class="tip-none">' + i18n.t('ui.plus_aucune_tache_en_cours') + '</div>');
  return head + list.map((t) => `<button type="button" class="tip-row" data-open-task="${esc(t.id)}" title="${i18n.t('ui.ouvrir_la_tache')}">
    <span class="led on"></span><span class="tip-main"><span class="tip-top"><b>${esc(taskTitle(t))}</b><span class="tip-dur">${tm(dur(t.duration))}</span></span>
    <span class="tip-p">${t.direct ? i18n.t('ui.message_direct') + ' · ' : t.parent ? i18n.t('ui.suite_2') + ' · ' : ''}${esc(t.project)} · <span class="tip-id">${esc(t.id)}</span></span></span></button>`).join('');
}
function placeTip() {
  const tip = $('#tip'), a = tipFor && runAnchor(tipFor);
  if (!a) return hideTip();
  const r = a.getBoundingClientRect(), W = vp.clientWidth, H = vp.clientHeight;
  const k = setUiZoom(tip, anchorK(a)), w = tip.offsetWidth * k, h = tip.offsetHeight * k; // at the card size (anchorK)
  const below = r.bottom + 8 + h <= H - 8 || r.top - 8 - h < 8;
  tip.style.left = clamp(r.left, 8, W - w - 8) / k + 'px';
  tip.style.top = clamp(below ? r.bottom + 8 : r.top - 8 - h, 8, H - h - 8) / k + 'px';
}
function showTip(name, pin) {
  clearTimeout(tipTimer);
  const tip = $('#tip');
  if (tipFor !== name) { tipFor = name; tip.innerHTML = tipHtml(name); }
  tipPinned = tipPinned || !!pin;
  tip.hidden = false;
  world.querySelectorAll('[data-run]').forEach((b) => b.setAttribute('aria-expanded', b.dataset.run === name));
  placeTip();
}
function hideTip() {
  clearTimeout(tipTimer);
  tipFor = null; tipPinned = false;
  const tip = $('#tip'); tip.hidden = true; tip.innerHTML = '';
  world.querySelectorAll('[data-run]').forEach((b) => b.setAttribute('aria-expanded', 'false'));
}
function renderTip() {
  if (!tipFor) return;
  const tip = $('#tip'), html = tipHtml(tipFor);
  // Durations patched in place; rewritten (and placed again) only when the list changes
  if (changed('tip', [tipFor, tmKey(html)]) || !tmPatch(tip, html)) { domPatch(tip, html); placeTip(); }
}
const tipLater = () => { clearTimeout(tipTimer); if (!tipPinned) tipTimer = setTimeout(hideTip, 300); };
world.addEventListener('pointerover', (e) => { const a = e.pointerType === 'mouse' && e.target.closest('[data-run]'); if (a) showTip(a.dataset.run); });
world.addEventListener('pointerout', (e) => { if (e.pointerType === 'mouse' && e.target.closest('[data-run]')) tipLater(); });
$('#tip').addEventListener('pointerover', () => clearTimeout(tipTimer));
$('#tip').addEventListener('pointerout', (e) => { if (e.pointerType === 'mouse') tipLater(); });
// Click or touch: pins the tooltip (click again, click elsewhere or Esc close it)
world.addEventListener('click', (e) => {
  const a = e.target.closest('[data-run]'); if (!a) return;
  if (tipFor === a.dataset.run && tipPinned) hideTip(); else { tipFor = null; showTip(a.dataset.run, true); }
});
document.addEventListener('pointerdown', (e) => { if (tipFor && !e.target.closest('#tip,[data-run]')) hideTip(); }, true);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && tipFor) hideTip(); });

// ---------- boucle ----------
let first = true, failures = 0, lastKey = 0;
// Last gesture in the page, 0 = none since it was loaded: opening or reloading a page (by itself: layRefresh) is not a use
let lastUse = 0;
const pageAt = Date.now();
msgEl.addEventListener('input', () => { lastKey = Date.now(); });
// Last interaction with the page: the desk infers from it where the Director is writing from (docs/modules.md#shipped-modules);
// a tab left open with nobody in front does not count
for (const ev of ['pointerdown', 'keydown', 'wheel', 'touchstart']) {
  document.addEventListener(ev, () => { lastUse = Date.now(); }, { passive: true, capture: true });
}
const sinceUse = () => (Date.now() - lastUse) / 1000;
// Sent with each reading while the page is used: only this header tells the place of the user (module presence)
const activeHeaders = () => (!document.hidden && sinceUse() < 120 ? { 'X-Maestro-Active': sinceUse().toFixed(1) } : {});
// For the modules (onPoll): counted from the loading at the latest, a page reloaded by itself keeps its turn to speak (module speak)
const screenIdle = () => (Date.now() - Math.max(lastUse, pageAt)) / 1000;
const POLL_TIMEOUT = 15000; // ms: /api/state answers in < 1 s; beyond that the request is aborted (counts as a failure)
window.__pollErrs = []; // render errors (the last 20): console + read by the tests
function pollErr(name, e) {
  console.error(i18n.t('ui.bureau_rendu_0_en_erreur', name), e);
  window.__pollErrs.push(name + ' : ' + (e?.message || e));
  if (window.__pollErrs.length > 20) window.__pollErrs.shift();
}
function pollStep(fn) { try { fn(); } catch (e) { pollErr(fn.name || 'rendu', e); } }
// One timer for the loop, whoever called poll(). Back in the foreground (phone woken up, tab shown again): read at once
// instead of waiting for the hidden-tab delay, otherwise a decision answered elsewhere stays shown meanwhile
let pollT = 0;
function pollNext() {
  clearTimeout(pollT);
  pollT = setTimeout(poll, document.hidden ? 15000 : 2000);
}
async function poll() {
  clearTimeout(pollT); pollT = 0; // 0: a reading is running
  try {
    // Draft typed recently: maestro-events waits before writing to Maestro (docs/events.md)
    // Dictation in progress for the console (recording, transcription, pop-up open) = the Director is writing: nothing is sent
    // (session cleanup)
    const dicting = CX === consoleTarget && (rec || dictDirect || !dpEl.hidden);
    const typing = dicting ? 0 : msgEl.value.trim() && lastKey ? (Date.now() - lastKey) / 1000 : null;
    const headers = typing !== null && typing < 600 ? { 'X-Maestro-Typing': typing.toFixed(1) } : {};
    Object.assign(headers, activeHeaders());
    for (const fn of MOD.poll) pollStep(() => Object.assign(headers, fn({ idle: screenIdle() })));
    // Maximum delay: a pending request (tunnel, half-cut Tailscale) no longer freezes the loop
    const r = await fetch('/api/state', { cache: 'no-store', headers, signal: AbortSignal.timeout(POLL_TIMEOUT) });
    if (!r.ok) throw new Error(r.status);
    D = await r.json();
    failures = 0;
    $('#net-led').className = 'led led-t';
    $('#net-led').title = i18n.t('ui.liaison_avec_homelab_ok');
  } catch (e) {
    if (e.expired) { $('#net-led').className = 'led led-r'; $('#net-led').title = i18n.t('ui.session_cloudflare_expiree_recharge_la_p'); window.MaestroLogo?.set('erreur'); }
    else if (++failures > 1) { $('#net-led').className = 'led led-r'; $('#net-led').title = i18n.t('ui.homelab_injoignable'); window.MaestroLogo?.set('erreur'); }
    pollNext();
    return;
  }
  // Renders: each isolated (an error no longer skips the following ones nor passes for a network failure), reported in the console
  try {
    pollStep(renderMachines); pollStep(renderHead); pollStep(renderChat); pollStep(renderHist); pollStep(renderQuestions); pollStep(renderAd); pollStep(renderTodo); pollStep(renderUpd);
    pollStep(() => { $('#jr-btn').hidden = !D.journal; }); // Journal button: only if the desk serves /api/journal
    pollStep(() => { $('#dl-btn').hidden = !Array.isArray(D.talks); }); // Discussions button: desk restarted with web/chats.py
    pollStep(() => { $('#pi-btn').hidden = D.postits_rev == null; }); // Post-its button: desk with web/postits.py
    pollStep(renderTalkList);
    pollStep(renderTip); pollStep(phRender); pollStep(mbPoll); pollStep(piPoll); pollStep(() => MMUI.poll(D));
    pollStep(modButtons); for (const fn of MOD.state) pollStep(() => fn(D)); // modules: buttons, state handlers
    for (const id of taskWins.keys()) pollStep(() => refreshTaskWin(id));
    for (const id of meetWins.keys()) pollStep(() => { renderMeetIds(id); refreshMeetWin(id); });
    for (const id of talkWins.keys()) pollStep(() => refreshTalkWin(id));
    for (const id of repWins.keys()) pollStep(() => renderReportWin(id));
    pollStep(renderBox); pollStep(docTick);
    if (first) { first = false; pollStep(() => { layoutAdapt(); if (view) applyView(); else fit(bounds(), 1, true); layoutStart(); chatEl.scrollTop = chatEl.scrollHeight; }); }
    pollStep(autoDocs);
    pollStep(autoReports);
    pollStep(autoDecs);
    pollStep(autoMeetings);
    pollStep(deskTick);
    pollStep(cfRestoreFields);
    pollStep(stabTick);
  } catch (e) {
    pollErr('poll', e);
  } finally {
    pollNext();
  }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) { sigs.chat = null; if (pollT) poll(); } });

// ---------- phone: the conversation alone; Questions, PC, History, Memory, files as panels ----------
// The panel (#ph-sheet) is in #world: the map objects are moved into it for the time of reading
// (handlers delegated to world remain valid), then returned to the map. Panel stack tied to
// the history: the phone's back returns to the previous panel, then to the conversation.
const phSheet = $('#ph-sheet'), phBody = $('#ph-body'), phMenu = $('#ph-menu'), phMenuIn = $('#ph-menu-in'), phNote = $('#ph-note'), phQ = $('#ph-q');
const phStack = []; // 'questions', 'pc', MEM_ID, HIST_ID, or a window id (f:…, u:…, t:…)
const PH_TITLES = { questions: i18n.t('html.a_decider'), pc: 'PC', [MEM_ID]: i18n.t('ui.memoire_2'), [HIST_ID]: i18n.t('ui.historique'), [JR_ID]: i18n.t('html.journal'), [TALKS_ID]: i18n.t('ui.discussions'), [AF_ID]: i18n.t('ui.af_a_faire'), [UPD_ID]: i18n.t('ui.maj_titre'), [PIS_ID]: i18n.t('ui.pi_liste') }; // + tool windows of modules
let phMenuSig = '';
// Short title for the panel bar (the window already shows its name); long: full name
function phTitle(id, long) {
  if (id === 'decision') return phDecPos();
  if (PH_TITLES[id]) return PH_TITLES[id];
  const w = wins[id];
  if (!long) return { task: i18n.t('ui.tache_2'), report: i18n.t('ui.rapport'), box: i18n.t('ui.boite_2'), mbox: i18n.t('ui.boite_2'), aside: i18n.t('ui.aparte_2'), meeting: i18n.t('ui.reunion_2'), talk: i18n.t('ui.discussion'), gal: i18n.t('ui.gal_images'), note: i18n.t('ui.pi_kicker_court'), mindmap: i18n.t('ui.mm_kicker') }[w?.type] || MOD.types[w?.type]?.title || (MD_EXT.has(w?.ext) ? i18n.t('ui.document') : i18n.t('ui.fichier'));
  if (w?.type === 'box') return (i18n.t('ui.boite_3') + ' ') + boxTitle(w.items || []);
  if (w?.type === 'mbox') return mbBox(w.box)?.name || i18n.t('ui.boite_2');
  if (w?.type === 'gal') return i18n.t('ui.gal_images_n', (w.files || []).length);
  if (w?.type === 'note') return w.draft ? i18n.t('ui.pi_nouveau') : piTitle(piNote(w.note));
  if (w?.type === 'mindmap') return MMUI.titleOf(MMUI.sum(w.map));
  if (w?.type === 'task') { const t = taskById()[w.task]; return t ? taskTitle(t) : i18n.t('ui.tache_2'); }
  return w?.name || '';
}
const phEls = (id) => (id === 'pc' ? [...objs.keys()].filter((k) => isMach(k)).map((k) => objs.get(k)) : id === 'questions' || id === 'decision' ? [$('#o-questions')] : objs.has(id) ? [objs.get(id)] : []);
const PH_FIXED = new Set(['pc', 'questions', 'decision']); // panels that are not windows
function phOpen(id) {
  if (!isPhone()) return;
  phMenuClose(); phNote.hidden = true;
  if (phStack.at(-1) !== id) { phStack.push(id); history.pushState({ ph: phStack.length }, ''); }
  if (wins[id]?.unseen) { delete wins[id].unseen; objs.get(id)?.classList.remove('unseen'); save(); }
  if (id.startsWith('t:')) markRead(id.slice(2));
  phRender(true);
}
// Back: via the history when it is in phase with the stack (Android's back button goes through it too)
function phBack() {
  if (!phStack.length) return;
  if ((history.state?.ph || 0) === phStack.length) history.back();
  else { phStack.pop(); phRender(true); }
}
function phHome() {
  if (!phStack.length) return;
  const n = history.state?.ph || 0;
  if (n === phStack.length) history.go(-n);
  else { phStack.length = 0; phRender(true); }
}
addEventListener('popstate', (e) => {
  phMenuClose();
  const n = e.state?.ph || 0;
  if (phStack.length > n) { phStack.length = n; phRender(true); }
});
// move: (re)mounts the panel at the top of the stack; otherwise only updates titles and badges
function phRender(move) {
  if (isPhone() && peekId && !phStack.includes(peekId)) closeWin(peekId, true); // preview left (back): closed, the card stays filed
  while (phStack.length && !PH_FIXED.has(phStack.at(-1)) && !objs.has(phStack.at(-1))) phStack.pop(); // window closed
  const id = phStack.at(-1);
  if (move) {
    for (const el of [...phBody.children]) if (el.dataset.obj) world.appendChild(el); else el.remove();
    phSheet.hidden = !id;
    if (id) {
      const els = phEls(id), isWin = !PH_FIXED.has(id) && objs.get(id).classList.contains('win');
      phBody.append(...els);
      if (!els.length) phBody.innerHTML = ('<div class="none">' + i18n.t('ui.aucun_pc_enregistre') + '</div>');
      phBody.classList.toggle('fill', isWin || id === 'decision'); phBody.classList.toggle('ph-dec', id === 'decision');
      if (id === 'questions' || id === 'decision') { const a = document.activeElement; if (phBody.contains(a)) a.blur(); if (D) renderQuestions(); }
      $('#ph-close').hidden = !isWin || id === MEM_ID || id === HIST_ID || id === AF_ID || MOD.tools.has(id) || id === JR_ID || id === TALKS_ID || id === PIS_ID || id.startsWith(MB_PFX);
      $('#ph-file').hidden = !boxStorable(id) || id === peekId;
      $('#ph-pin').hidden = id !== peekId;
      $('#ph-sheet').classList.toggle('peek', id === peekId);
      phBody.scrollTop = 0;
      $('#ph-back').focus({ preventScroll: true });
    }
  } else if (id === 'pc') for (const el of phEls('pc')) if (el.parentNode !== phBody) phBody.append(el); // PC apparu entre-temps
  if (id) { $('#ph-title').textContent = id.startsWith(MB_PFX) ? phTitle(id, true) : phTitle(id); $('#ph-back-t').textContent = phStack.length > 1 ? phTitle(phStack.at(-2)) : i18n.t('html.producer'); }
  if (!D) return;
  // Header: Maestro state, badge of questions and decisions, dot on the menu (window not yet seen)
  const online = D.online, busy = online && D.busy, run = D.tasks.filter((t) => t.state === 'running').length;
  const P = pendCounts();
  const st = $('#ph-status');
  st.firstElementChild.className = 'led ' + (!online ? 'led-r' : busy ? 'on' : 'led-t');
  st.lastElementChild.textContent = (!online ? i18n.t('ui.hors_ligne') : busy ? i18n.t('ui.reflechit_2') : i18n.t('ui.a_lecoute')) + (run ? (` ` + i18n.t('ui.en_cours_2', run)) : '');
  phQ.hidden = !P.n;
  phQ.querySelector('b').textContent = P.n;
  phQ.setAttribute('aria-label', i18n.t('ui.a_decider_3', P.n));
  $('.ph-dot').hidden = !Object.values(wins).some((w) => w.unseen);
  if (!phMenu.hidden) { const h = phFiling ? phFileHtml(phFiling) : phMenuHtml(); if (h !== phMenuSig) phMenuIn.innerHTML = phMenuSig = h; }
}
$('#ph-back').onclick = phBack;
$('#ph-close').onclick = () => { const id = phStack.at(-1); if (id && wins[id]) { closeWin(id); phBack(); } };
phQ.onclick = phPending;

// Menu: bottom sheet, secondary access to everything else
const PH_ICON = {
  questions: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/><path d="M9.8 9.6a2.3 2.3 0 0 1 4.4.9c0 1.6-2.2 1.9-2.2 3.2M12 16.6h.01"/>',
  hist: '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  pc: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  mem: '<path d="M12 5.5a3 3 0 0 0-5.4-1.8A3 3 0 0 0 3.8 7.6a3.4 3.4 0 0 0 .4 6A3.4 3.4 0 0 0 7.6 19a2.8 2.8 0 0 0 4.4.9z"/><path d="M12 5.5a3 3 0 0 1 5.4-1.8 3 3 0 0 1 2.8 3.9 3.4 3.4 0 0 1-.4 6 3.4 3.4 0 0 1-3.4 5.4 2.8 2.8 0 0 1-4.4.9"/><path d="M12 5.5v14.4M7.2 8.4c1.3.1 2.2 1 2.3 2.3M6.3 13.6c1.2.2 2.3-.3 2.9-1.3M16.8 8.4c-1.3.1-2.2 1-2.3 2.3M17.7 13.6c-1.2.2-2.3-.3-2.9-1.3"/>',
  jr: '<rect x="5" y="3" width="15" height="18" rx="2"/><path d="M9 3v18M12.5 8H17M12.5 12H17M12.5 16h3"/>',
  todo: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 13l2 2 4-4"/>',
  upd: WIN_ICO.upd,
  talk: WIN_ICO.talk,
  note: WIN_ICO.note,
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/>',
  theme: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 0 0 17z" fill="currentColor"/>',
  push: '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9M10 20a2 2 0 0 0 4 0"/>',
};
const phSvg = (k, s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PH_ICON[k]}</svg>`;
const nFiches = (k) => (i18n.many(k) ? i18n.t('ui.0_fiches', k) : i18n.t('ui.0_fiche', k));
function phMenuHtml() {
  const tasks = D?.tasks || [], machines = D?.machines || [];
  const run = tasks.filter((t) => t.state === 'running').length, items = D ? decItems() : [];
  const P = D ? pendCounts(items) : { n: 0 };
  const item = (act, ico, label, sub, n, cls = '', extra = '') => `<button type="button" class="ph-it${extra}" data-ph="${esc(act)}">${ico}<span>${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ''}</span>${n ? `<span class="ph-n ${cls}">${n}</span>` : ''}</button>`;
  const qsub = P.n ? i18n.t('ui.a_decider_3', P.n) : i18n.t('ui.rien_a_decider_2');
  const busyPc = machines.filter((m) => m.running).length;
  let html = phHead(i18n.t('html.menu'));
  if (D) { const Q = quotaParts(D.maestro_quota, i18n.t('ui.du_producer')); html += `<div class="ph-quota"><span class="lbl">${i18n.t('ui.quota_du_producer')}</span><div class="m-q">${chipsHtml(Q, i18n.t('ui.pas_encore_releve'))}</div></div>`; }
  const todo = D ? todoItems().length : 0;
  html += item('questions', phSvg('questions'), i18n.t('ui.en_attente_4'), qsub, P.n, 'v') +
    item(AF_ID, phSvg('todo'), i18n.t('ui.af_a_faire'), todo ? i18n.t('ui.af_a_faire_n', todo) : i18n.t('ui.af_rien_a_faire'), todo, 'v') +
    item('pc', phSvg('pc'), 'PC', `${machines.length} PC${busyPc ? (` ` + i18n.t('ui.au_travail_2', busyPc)) : ''}`) +
    item(HIST_ID, phSvg('hist'), i18n.t('ui.historique'), run ? i18n.t('ui.en_cours_terminees_comprises', run) : i18n.t('ui.taches_recentes_terminees_comprises')) +
    item(MEM_ID, phSvg('mem'), i18n.t('html.memoire_du_producer'), i18n.t('ui.registre_notes_instructions')) +
    MOD.menu.filter((m) => modShown(m, D)).map((m) => item('mod:' + m.id, phSvg(m.icon), m.label, m.sub || '')).join('') + // modules
    (D?.journal ? item(JR_ID, phSvg('jr'), i18n.t('html.journal'), i18n.t('ui.qui_a_fait_quoi_jour_par')) : '') + // desk from before the journal: absent
    (Array.isArray(D?.talks) ? item(TALKS_ID, phSvg('talk'), i18n.t('ui.discussions'), i18n.t('ui.conversations_libres_sans_les_projets'), D.talks.filter((t) => t.busy).length) : '') + // desk from before the discussions: absent
    (D?.postits_rev != null ? item(PIS_ID, phSvg('note'), i18n.t('ui.pi_liste'), piLive().length ? (i18n.many(piLive().length) ? i18n.t('ui.pi_n_notes', piLive().length) : i18n.t('ui.pi_n_note', piLive().length)) : i18n.t('ui.pi_aucun')) +
      item('pi-new', phSvg('note'), i18n.t('ui.pi_nouveau_menu'), '', 0, '', ' ph-new') : '') + // desk from before the post-its: absent
    (updShown() ? item(UPD_ID, phSvg('upd'), i18n.t('ui.maj_titre'), updCount(upd.data.behind), upd.data.behind, 'v') : ''); // only when a newer version is published
  html += ('<div class="lbl ph-sep">' + i18n.t('ui.boites_2') + '</div>') + phBoxesHtml(item) + item('box-new', BOX_NEW_ICO, i18n.t('html.nouvelle_boite'), '', 0, '', ' ph-new');
  const open = Object.entries(wins).filter(([id, w]) => id !== MEM_ID && id !== HIST_ID && !MOD.tools.has(id) && id !== JR_ID && id !== TALKS_ID && id !== AF_ID && id !== UPD_ID && id !== PIS_ID && w.type !== 'decision' && w.type !== 'decide' && w.type !== 'mbox' && w.type !== 'box' && objs.has(id));
  if (open.length) {
    html += ('<div class="lbl ph-sep">' + i18n.t('ui.ouverts') + '</div>') + open.map(([id, w]) => item(id,
      `<span class="att-ico">${w.type === 'task' ? i18n.t('ui.tache_6') : w.type === 'meeting' ? i18n.t('ui.reun') : w.type === 'talk' ? i18n.t('ui.disc') : w.type === 'aside' ? i18n.t('ui.apar') : w.type === 'report' ? i18n.t('ui.fin') : w.type === 'box' ? i18n.t('ui.boite_4') : w.type === 'gal' ? 'IMG' : w.type === 'note' ? i18n.t('ui.pi_ico') : w.type === 'mindmap' ? i18n.t('ui.mm_ico') : PH_ICON[MOD.types[w.type]?.box?.icon] ? phSvg(MOD.types[w.type].box.icon) : esc((w.ext || '?').slice(0, 4).toUpperCase())}</span>`,
      phTitle(id, true), w.type === 'box' ? nFiches(w.items?.length || 0) : w.type === 'note' ? i18n.t('ui.pi_kicker_court') : w.type === 'mindmap' ? i18n.t('ui.mm_ouvrir_pc_court') : w.type === 'meeting' ? i18n.t('ui.reunion_4') : w.type === 'talk' ? i18n.t('ui.discussion_libre_2') : w.task ? w.task : w.rel ? (String(w.rel).startsWith('h:') ? 'homelab' : i18n.t('ui.piece_jointe_2')) : w.machine || '', 0, '', w.unseen ? ' unseen' : '')).join('');
  }
  const light = document.documentElement.getAttribute('data-theme') === 'light', pushOn = pushBtn.classList.contains('on');
  html += `<div class="ph-row"><button type="button" class="key" data-ph="theme">${phSvg('theme', 18)}${light ? i18n.t('ui.theme_sombre') : i18n.t('ui.theme_clair')}</button>` +
    `<button type="button" class="key${pushOn ? ' on' : ''}" id="push-mirror" data-ph="push">${phSvg('push', 18)}${pushOn ? i18n.t('ui.notifications_oui') : i18n.t('ui.notifications_2')}</button></div>`;
  return html;
}
// Sticky header of the menu sheets: grip + title + a clearly visible "✕ Close" button (the ☰ that opened it is under the veil)
function phHead(title) {
  return '<div class="ph-mhead"><div class="ph-grab" aria-hidden="true"></div><div class="ph-mbar"><span>' + esc(title) + '</span>' +
    '<button type="button" class="key ph-mclose" data-ph="close" aria-label="' + esc(i18n.t('ui.fermer_le_menu')) + '"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>' + esc(i18n.t('ui.fermer')) + '</button></div></div>';
}
// Boxes: the automatic one (if there is one), then the Director's; `pre`: action prefix (File in…)
function phBoxesHtml(item, pre = '', skip = null) {
  const n = nFiches, ico = ('<span class="box-ico">' + i18n.t('ui.boite_4') + '</span>');
  const auto = wins[BOX_ID]?.items?.length && objs.has(BOX_ID) && skip !== BOX_ID ? item(pre + BOX_ID, ico, boxTitle(wins[BOX_ID].items), i18n.t('ui.automatique_0', n(wins[BOX_ID].items.length))) : '';
  return auto + mbList().filter((b) => MB_PFX + b.id !== skip).map((b) => item(pre + MB_PFX + b.id, ico, b.name, n(b.items.length))).join('');
}
// "File in…" (phone): menu sheet for card `id`; already in a Director box: "Remove"
let phFiling = null;
function phFileHtml(id) {
  const item = (act, ico, label, sub, n, cls = '', extra = '') => `<button type="button" class="ph-it${extra}" data-ph="${esc(act)}">${ico}<span>${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ''}</span></button>`;
  const where = mbWhere(id);
  return phHead(i18n.t('html.ranger')) + `<div class="lbl ph-sep">${i18n.t('ui.ranger_dans', esc(phTitle(id, true) || i18n.t('ui.la_fiche')))}</div>` +
    phBoxesHtml(item, 'file:', where) + item('file-new', BOX_NEW_ICO, i18n.t('ui.nouvelle_boite'), '', 0, '', ' ph-new') +
    (where ? item('file-out', '<span class="box-ico">×</span>', i18n.t('ui.retirer_de', mbBox(mbIdOf(where))?.name || i18n.t('ui.la_boite')), i18n.t('ui.la_fiche_reste_ouverte')) : '');
}
function phFileOpen(id) {
  phFiling = id;
  phMenuIn.innerHTML = phMenuSig = phFileHtml(id);
  phMenu.hidden = false;
}
// File the open card: Director's box (first) or automatic; panel closed
function phFileTo(target) {
  const id = phFiling; phFiling = null; phMenuClose();
  if (!id || !wins[id]) return;
  phBack();
  boxStore(id, target, 0);
  phRender(true); // window closed before the history returned: the panel below rises right away
  toast(i18n.t('ui.rangee_dans', target === BOX_ID ? i18n.t('ui.la_boite_automatique') : mbBox(mbIdOf(target))?.name || i18n.t('ui.la_boite')));
}
$('#ph-pin').onclick = () => { const id = phStack.at(-1); if (id === peekId) peekKeep(id); };
$('#ph-file').onclick = () => { const id = phStack.at(-1); if (id && wins[id]) phFileOpen(id); };
function phMenuOpen() {
  phFiling = null;
  phMenuIn.innerHTML = phMenuSig = phMenuHtml();
  phMenu.hidden = false; $('#ph-menu-btn').setAttribute('aria-expanded', 'true');
}
function phMenuClose() {
  phFiling = null;
  if (phMenu.hidden) return;
  phMenu.hidden = true; $('#ph-menu-btn').setAttribute('aria-expanded', 'false');
}
$('#ph-menu-btn').onclick = () => (phMenu.hidden ? phMenuOpen() : phMenuClose());
phMenu.addEventListener('click', (e) => {
  if (e.target === phMenu) return phMenuClose(); // voile
  const b = e.target.closest('[data-ph]'); if (!b) return;
  const a = b.dataset.ph;
  if (a === 'close') return phMenuClose();
  if (a === 'theme') { $('#theme-btn').click(); phMenuIn.innerHTML = phMenuSig = phMenuHtml(); return; }
  if (a === 'push') { phMenuClose(); pushBtn.click(); return; }
  if (a === MEM_ID) { phMenuClose(); openMemWin(); return; }
  if (a === HIST_ID) { phMenuClose(); openHistWin(); return; }
  if (a === AF_ID) { phMenuClose(); openTodoWin(); return; }
  if (a === UPD_ID) { phMenuClose(); openUpdWin(); return; }
  if (a.startsWith('mod:')) { const m = MOD.menu.find((x) => 'mod:' + x.id === a); phMenuClose(); m?.click(); return; }
  if (a === JR_ID) { phMenuClose(); openJrWin(); return; }
  if (a === TALKS_ID) { phMenuClose(); openTalksWin(); return; }
  if (a === PIS_ID) { phMenuClose(); openPisWin(); return; }
  if (a === 'pi-new') { phMenuClose(); piNewAtView(); return; }
  if (a === 'box-new') { phMenuClose(); mbNewAtView(); return; }
  if (a.startsWith('file:')) return phFileTo(a.slice(5));
  if (a === 'file-new') { const id = phFiling; phFiling = null; phMenuClose(); if (!id || !wins[id]) return; phBack(); const nb = mbNew(...worldAt(vp.clientWidth / 2, vp.clientHeight / 2)); boxStore(id, nb, 0); phRender(true); return; }
  if (a === 'file-out') { const id = phFiling, w = mbWhere(id); phMenuClose(); if (w) { mbOp({ op: 'out', id: mbIdOf(w), key: id }); toast(i18n.t('ui.retiree_de_la_boite')); } return; }
  phMenuClose();
  phOpen(a);
});
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || !isPhone() || !dpEl.hidden || tipFor) return;
  if (!phMenu.hidden) phMenuClose(); else phBack();
});
// Window opened by itself (document, task): discreet banner, the conversation stays in place
// Several arrivals while the banner is displayed: it counts them, and a touch opens the menu ("Open" list)
let phNoteTimer = 0, phNoteIds = [];
function phNotify(id) {
  if (phNote.hidden) phNoteIds = [];
  phNoteIds = [...phNoteIds.filter((x) => x !== id), id];
  const ids = phNoteIds.filter((x) => wins[x]), n = ids.length, type = wins[id]?.type;
  const nb = wins[BOX_ID]?.items?.length || 0;
  const text = n > 1
    ? (ids.every((x) => wins[x].type === 'report') ? i18n.t('ui.taches_finies', n) : i18n.t('ui.nouveautes', n))
    : type === 'box' ? (i18n.many(nb) ? i18n.t('ui.boite_a_fiches_0_fiches', nb) : i18n.t('ui.boite_a_fiches_0_fiche', nb))
    : `${{ task: i18n.t('ui.tache_2'), report: i18n.t('ui.tache_finie'), meeting: i18n.t('ui.reunion_2'), note: i18n.t('ui.pi_kicker_court') }[type] || i18n.t('ui.nouveau_document')} : ${esc(phTitle(id, true))}`;
  phNote.innerHTML = `<span>${text}</span><b>${n > 1 ? i18n.t('ui.voir') : i18n.t('ui.ouvrir_2')}</b>`;
  phNote.dataset.id = n > 1 ? '' : id; phNote.hidden = false;
  clearTimeout(phNoteTimer); phNoteTimer = setTimeout(() => { phNote.hidden = true; }, 12000);
  phRender();
}
phNote.onclick = () => { phNote.hidden = true; const id = phNote.dataset.id; if (!id) phMenuOpen(); else if (objs.has(id)) phOpen(id); };
// Visible part of the screen (keyboard open): the console and panels stay within it, the thread stays at the bottom
function phViewport() {
  const vv = window.visualViewport, root = document.documentElement;
  if (!isPhone() || !vv) { root.style.removeProperty('--vvh'); root.style.removeProperty('--vvt'); root.classList.remove('kb'); return; }
  const atBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 60;
  root.style.setProperty('--vvh', vv.height + 'px');
  root.style.setProperty('--vvt', vv.offsetTop + 'px');
  root.classList.toggle('kb', innerHeight - vv.height > 120);
  if (atBottom) requestAnimationFrame(() => { chatEl.scrollTop = chatEl.scrollHeight; });
}
window.visualViewport?.addEventListener('resize', phViewport);
window.visualViewport?.addEventListener('scroll', phViewport);
function phMode() {
  const on = isPhone();
  if (on) winFull(null); // the phone layout moves the windows into its own panel, which fills the screen
  document.documentElement.classList.toggle('phone', on);
  msgEl.rows = on ? 1 : 2;
  if (!on) { phMenuClose(); phNote.hidden = true; phStack.length = 0; phRender(true); applyView(); }
  phViewport();
}
phoneMQ.addEventListener('change', phMode);
phMode();
navOpen(typeof saved.nav === 'boolean' ? saved.nav : localStorage.getItem(NAV_LS) === '1');
applyView();

// ---------- Cloudflare session expired: drafts kept until reload ----------
// Kept in localStorage (survives the detour through the Cloudflare login page), restored at the next load
// (≤ 12 h): console text (PC: input area; phone: dictation review) and [data-dict] fields of the
// windows (TO DECIDE, task, meeting, aside), found by object id and field rank.
const CF_FIELDS = '[data-dict] input, [data-dict] textarea';
function cfSaveDrafts(why) { // why: 'layout' (reload to take over the layout from another PC), 'leave' (leaveTo)
  if (!cfExpired && !why) return;
  let main = msgEl.value.trim(), prefix = dictPrefix;
  if (!dpEl.hidden && dp.text && CX === consoleTarget) { // review open (phone: the text returns there after a failure)
    const said = dpSaid() || dp.text.trim();
    main = [main, said].filter(Boolean).join(' '); prefix = prefix || dp.prefix;
  }
  const fields = [];
  for (const el of objs.values()) {
    el.querySelectorAll(CF_FIELDS).forEach((f, i) => { if (f !== msgEl && f.value.trim()) fields.push({ obj: el.dataset.obj, i, v: f.value }); });
  }
  try {
    if (main || fields.length || why) localStorage.setItem(CF_DRAFT_LS, JSON.stringify({ at: Date.now(), main, prefix, fields, why, shown: !document.hidden }));
    else localStorage.removeItem(CF_DRAFT_LS);
  } catch (e) { /* plein */ }
}
document.addEventListener('input', () => { if (cfExpired) cfSaveDrafts(); }, true);
addEventListener('pagehide', () => cfSaveDrafts());
$('#cf-reload').onclick = () => { cfSaveDrafts(); location.reload(); };
let cfFields = [], cfTries = 0;
function cfRestore() {
  let d = null;
  try { d = JSON.parse(localStorage.getItem(CF_DRAFT_LS) || 'null'); localStorage.removeItem(CF_DRAFT_LS); } catch (e) { return; }
  if (!d || !(Date.now() - d.at < CF_DRAFT_MAX)) return;
  const where = isPhone() ? i18n.t('ui.dans_la_relecture') : i18n.t('ui.remis_dans_la_zone_de_saisie');
  if (d.main) {
    if (isPhone()) { dpOpen(); dpFill(d.main, d.prefix || '[voice] ', []); }
    else { giveBack(d.main); dictPrefix = d.prefix || ''; }
  }
  if (d.why === 'layout') { if (d.shown || d.main) toast(d.main ? i18n.t('ui.bureau_mis_a_jour_0', where) : i18n.t('ui.bureau_mis_a_jour_la_disposition')); }
  else if (d.main) toast(d.why === 'leave' ? i18n.t('ui.bureau_retrouve_0', where) : i18n.t('ui.session_renouvelee_0', where));
  cfFields = Array.isArray(d.fields) ? d.fields : [];
}
// Window fields: restored when the window is there (after the first /api/state), collapsed form reopened
function cfRestoreFields() {
  if (!cfFields.length) return;
  cfFields = cfFields.filter(({ obj, i, v }) => {
    const f = objs.get(obj)?.querySelectorAll(CF_FIELDS)[i];
    if (!f) return true;
    if (!f.value.trim()) { f.value = v; const form = f.closest('form[hidden]'); if (form) form.hidden = false; if (f.closest('[data-sec]')) f.dispatchEvent(new Event('input', { bubbles: true })); } // BV: its draft
    return false;
  });
  if (++cfTries > 15) cfFields = [];
}
// ---------- outside page in place of the desk, then Back (desk.leaveTo, module screen: sign-in) ----------
// Same window: neither tab nor popup. Back reloads the desk (layout + drafts above) or, when the browser kept the page
// alive (pageshow persisted), shows it untouched. What a reload would lose is named first (docs/desk-fullscreen.md).
function leaveLoss() {
  const l = [], has = (x) => !!x?.length;
  if (has(pieces) || [...fieldPieces.values()].some(has) || [...talkWins.values()].some((t) => has(t.pieces))) l.push(i18n.t('ui.quitter_perd_pieces'));
  if ([...piWins.values()].some((s) => s.edit)) l.push(i18n.t('ui.quitter_perd_postit'));
  if (adPick.size || adOther.size || adSkip.size || qPicks.size) l.push(i18n.t('ui.quitter_perd_choix'));
  if (asides.size) l.push(i18n.t('ui.quitter_perd_aparte'));
  if (rec || dictDirect || (!dpEl.hidden && !(dp.text && CX === consoleTarget))) l.push(i18n.t('ui.quitter_perd_dictee'));
  if (sending) l.push(i18n.t('ui.quitter_perd_envoi'));
  return l;
}
function leaveTo(url) { // true: the page is leaving
  let u; try { u = new URL(url); } catch (e) { return false; }
  if (!/^https?:$/.test(u.protocol)) return false;
  const lost = leaveLoss();
  if (lost.length && !confirm(i18n.t('ui.quitter_perd_0', lost.join(', ')))) return false;
  cfSaveDrafts('leave');
  location.assign(u.href);
  return true;
}
// Page kept alive: nothing was lost, the copy must not come back at a later load
addEventListener('pageshow', (e) => { if (e.persisted && !cfExpired) try { localStorage.removeItem(CF_DRAFT_LS); } catch (err) { /* unavailable */ } });

// ---------- layout changed on another PC ----------
// Director's choice (2026-12-08, answer A): on returning to a tab, the desk takes over the up-to-date layout if another
// PC (or tab) changed it, drafts kept. Detection: D.layout_at ("at" kept on the homelab) ≠ base of the
// send (MaestroLayout.sync.base: "at" read at startup or returned by our last send). Takeover = page reload
// (same path as startup), drafts restored by cfRestore, "Desk updated" banner. When:
//  - on return only (tab became visible again, or pointer / key after LAY_IDLE with nothing here): layout
//    re-read (layCheck), reloaded if it changed. Never by itself on a neglected tab: two PCs left on would
//    reload each other at every automatic change (task end, box…);
//  - never during a drag, a dictation, a send, with attachments pending or an aside open
//    (disposable: it would be lost), nor twice within LAY_GAP.
// Send refused (409, sync.onConflict): the Director is using this tab (gesture < LAY_IDLE ago) → their change
// is sent by force (last write wins); otherwise (automatic change from a neglected tab) → kept here,
// nothing more is sent until the takeover on return.
const LAY_IDLE = 10e3, LAY_GAP = 20e3, LAY_SS = 'maestro.layout-reload';
var laySeen = Date.now(), layReloading = false, layChecking = false; // var: read by saveNow / saveFlush (above)
function laySync() { return MaestroLayout.sync; }
function layInUse() { return Date.now() - lastUse < LAY_IDLE; }
// A module window that a reload would interrupt (live screen: the page sees no gesture made inside the frame)
const modBusy = (one) => Object.entries(wins).some(([id, w]) => { try { return (!one || id === one) && !!MOD.types[w.type]?.busy?.(id, !!one); } catch (e) { return false; } });
function laySafe() {
  return !(fullId || modBusy() || mode || boxDrag || rec || dictDirect || !dpEl.hidden || sending || pieces.length || asides.size || mbPend.length || mbFlight);
}
function layRefresh() {
  if (layReloading || !laySafe()) return false;
  try {
    if (Date.now() - (+sessionStorage.getItem(LAY_SS) || 0) < LAY_GAP) return false;
    sessionStorage.setItem(LAY_SS, String(Date.now()));
  } catch (e) { /* no sessionStorage: without rate guard */ }
  layReloading = true;
  laySync()?.stop?.(); clearTimeout(saveTimer); saveTimer = 0; // nothing from this tab is sent anymore
  cfSaveDrafts('layout');
  stabReload('layout');
  location.reload();
  return true;
}
const layBehind = (at) => !!at && !!laySync() && !laySync().busy && at !== laySync().base;
// Return to this tab: layout re-read right away (the hidden reading only runs every 15 s)
async function layCheck() {
  if (layChecking || layReloading || !laySync()) return;
  if (layBehind(D?.layout_at?.[BOOT.cls])) { layRefresh(); return; } // already seen at the reading (/api/state)
  layChecking = true;
  try {
    const r = await fetch('/api/layout?c=' + BOOT.cls, { cache: 'no-store' });
    if (r.ok && layBehind((await r.json()).at)) layRefresh();
  } catch (e) { /* unreachable: the next reading will tell */ } finally { layChecking = false; }
}
for (const ev of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'touchstart']) {
  document.addEventListener(ev, () => { const idle = Date.now() - laySeen; laySeen = Date.now(); if (idle >= LAY_IDLE) layCheck(); }, { passive: true, capture: true });
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) { laySeen = Date.now(); layCheck(); } });
if (laySync()) laySync().onConflict = () => { if (!layReloading && layInUse()) laySync().force(); };

// ---------- stability measure (docs/pitfalls.md: flicker) ----------
// Always on, read-only, in memory: window.__stab.report() in the console (or ?stab=1 / localStorage
// maestro.stab=1: small counter in the corner). Counts, per desk object (data-obj): rebuilds = DOM elements
// removed inside it in one render pass (innerHTML rewrite; a duration patched in place by tmPatch does not count),
// opens / closes of the object itself; moves = position, size or stacking changed without a Director gesture
// in the last STAB_GEST ms (pointer, wheel, key); reloads = whole page reloaded by the layout sync (layRefresh).
const STAB_GEST = 5000, STAB_KEEP = 600, STAB_SS = 'maestro.stab.reloads';
const stab = { t0: Date.now(), objs: new Map(), moves: [], snap: null, gest: 0 };
for (const ev of ['pointerdown', 'pointerup', 'keydown', 'wheel', 'touchstart']) document.addEventListener(ev, () => { stab.gest = Date.now(); }, { passive: true, capture: true });
document.addEventListener('pointermove', (e) => { if (e.buttons) stab.gest = Date.now(); }, { passive: true, capture: true });
const stabOf = (id) => { let o = stab.objs.get(id); if (!o) stab.objs.set(id, o = { rebuilds: [], opens: 0, closes: 0, moves: 0 }); return o; };
function stabReload(why) {
  try { const l = JSON.parse(sessionStorage.getItem(STAB_SS) || '[]'); l.push([Date.now(), why]); sessionStorage.setItem(STAB_SS, JSON.stringify(l.slice(-50))); } catch (e) { /* no sessionStorage */ }
}
new MutationObserver((recs) => {
  const hit = new Set(), now = Date.now();
  for (const r of recs) {
    for (const n of r.removedNodes) {
      if (n.nodeType !== 1) continue;
      if (n.dataset?.obj && r.target === world) { stabOf(n.dataset.obj).closes++; continue; }
      const id = r.target.closest?.('[data-obj]')?.dataset.obj; if (id) hit.add(id);
    }
    for (const n of r.addedNodes) if (n.nodeType === 1 && r.target === world && n.dataset?.obj) stabOf(n.dataset.obj).opens++;
  }
  for (const id of hit) { const b = stabOf(id).rebuilds; b.push(now); if (b.length > STAB_KEEP) b.shift(); }
}).observe(world, { childList: true, subtree: true });
// Opens: read when the observer runs (after the task), so data-obj set by register() just after appendChild is seen
function stabTick() {
  const now = Date.now(), snap = {};
  order.forEach((id, i) => { if (objs.has(id) && pos[id]) snap[id] = [pos[id][0], pos[id][1], wins[id]?.w ?? 0, wins[id]?.h ?? 0, i === order.length - 1 ? 1 : 0]; });
  if (stab.snap && now - stab.gest > STAB_GEST) {
    for (const [id, v] of Object.entries(snap)) {
      const was = stab.snap[id]; if (!was) continue;
      const what = [v[0] !== was[0] || v[1] !== was[1] ? 'pos' : '', v[2] !== was[2] || v[3] !== was[3] ? 'size' : '', v[4] && !was[4] ? 'front' : ''].filter(Boolean);
      if (!what.length) continue;
      stabOf(id).moves++;
      stab.moves.push({ at: new Date(now).toLocaleTimeString(), id, what: what.join('+'), from: was.slice(0, 4), to: v.slice(0, 4) });
      if (stab.moves.length > 100) stab.moves.shift();
    }
  }
  stab.snap = snap;
  stabHud();
}
function stabReport(quiet) {
  const now = Date.now(), min = Math.max(1 / 60, (now - stab.t0) / 6e4);
  const rows = [...stab.objs].map(([id, o]) => ({ id, rebuilds: o.rebuilds.length, per_min: +(o.rebuilds.length / min).toFixed(1),
    last_min: o.rebuilds.filter((t) => now - t < 6e4).length, opens: o.opens, closes: o.closes, moves_no_gesture: o.moves }))
    .sort((a, b) => b.last_min - a.last_min || b.rebuilds - a.rebuilds);
  let reloads = []; try { reloads = JSON.parse(sessionStorage.getItem(STAB_SS) || '[]').map(([t, w]) => ({ at: new Date(t).toLocaleString(), why: w })); } catch (e) { /* none */ }
  const r = { since: new Date(stab.t0).toLocaleTimeString(), minutes: +min.toFixed(1), rebuilds_last_min: rows.reduce((a, x) => a + x.last_min, 0),
    moves_no_gesture: stab.moves.length, objects: rows, moves: stab.moves.slice(-20), reloads };
  if (!quiet) { console.table(rows); if (stab.moves.length) console.table(r.moves); if (reloads.length) console.table(reloads); }
  return r;
}
let stabEl = null;
function stabHud() {
  let on = false; try { on = new URLSearchParams(location.search).has('stab') || localStorage.getItem('maestro.stab') === '1'; } catch (e) { /* private mode */ }
  if (!on) { stabEl?.remove(); stabEl = null; return; }
  if (!stabEl) { stabEl = document.createElement('div'); stabEl.id = 'stab-hud'; stabEl.setAttribute('aria-hidden', 'true'); document.body.appendChild(stabEl); }
  const r = stabReport(true), top = r.objects.filter((x) => x.last_min).slice(0, 3).map((x) => `${x.id} ${x.last_min}`).join(' · ');
  stabEl.textContent = `stab · /min ${r.rebuilds_last_min}${top ? ' (' + top + ')' : ''} · moves ${r.moves_no_gesture} · reloads ${r.reloads.length}`;
}
window.__stab = { report: () => stabReport(), reset: () => { stab.t0 = Date.now(); stab.objs.clear(); stab.moves = []; try { sessionStorage.removeItem(STAB_SS); } catch (e) { /* none */ } } };

// ---------- Maestro.modules: what a module script can declare (docs/modules.md#desk-side) ----------
// A module script (manifest `static`, served at /api/m/<id>/static/) runs after this file and calls
//   Maestro.modules.define(id, (desk) => { ...; return exports; })
// desk: the declarations below, the page state (D, wins, objs, pos, phStack) and the helpers listed in DESK.
// Declarations: desk.window(type, {restore(id, w), close(id), min(id, on), busy(id), title, tool, prefix,
// box: {icon, head(id), open(id)}}), desk.button({id, icon, title,
// label, visible(D), click}), desk.menu({id, icon, label, sub, visible(D), click}), desk.cardLink({id, label, title(m),
// href(m, D)}), desk.cardButton({id, label, title(m), visible(m, D), click(m, D)}) (both: place: 'state' = first line of the
// card, with icon and active(m, D)), desk.cardNote({id, text(m, D), tone(m, D), click(m, D), clickable(m, D)}), desk.cardsChanged(), desk.messageButton({id, label(it), icon(it), title(it), visible(it),
// active(it), click(it)}), desk.messagesChanged(), desk.onMic(fn), desk.onState(fn(D)), desk.onPoll(fn({idle})),
// desk.icon(name, svgPaths), desk.dictKind(name, spec). Exports: Maestro.modules.get(id).
const MOD_RESERVED = ['t:', 'r:', 'mt:', 'd:', 'a:', 'f:', 'u:', 'm:', 'q:', 'g:', TALK_PFX, MB_PFX]; // window keys of the core
const modShown = (x, d) => { try { return x.visible ? !!x.visible(d) : true; } catch (e) { return false; } };
function modWindow(mid, type, spec) {
  const pre = spec.prefix || '';
  if (CORE_TYPES.has(type) || MOD.types[type]) throw new Error(i18n.t('ui.type_de_fenetre_deja_pris', type));
  if (spec.tool && (objs.has(type) || PH_TITLES[type] || MOD_RESERVED.some((r) => type.startsWith(r)))) throw new Error(i18n.t('ui.fenetre_deja_prise', type));
  if (pre && (MOD_RESERVED.some((r) => pre.startsWith(r) || r.startsWith(pre)) || Object.values(MOD.types).some((t) => t.prefix && (t.prefix.startsWith(pre) || pre.startsWith(t.prefix))))) throw new Error(i18n.t('ui.prefixe_deja_pris', pre));
  MOD.types[type] = { ...spec, module: mid };
  if (spec.tool) { MOD.tools.add(type); MEMO_IDS.push(type); PH_TITLES[type] = spec.title || type; }
}
function modButton(mid, b) {
  if (!b.id || $('#' + CSS.escape(b.id))) throw new Error(i18n.t('ui.bouton_deja_pris', b.id));
  const el = Object.assign(document.createElement('button'), { type: 'button', className: 'key mem-btn', id: b.id, hidden: true, title: b.title || '' });
  el.setAttribute('aria-label', b.label || b.title || b.id);
  el.innerHTML = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO[b.icon] || ''}</svg>`;
  el.addEventListener('click', () => b.click());
  $('.con-tools').insertBefore(el, $('#jr-btn')); // after History and Memory, before the core's Journal and Discussions
  MOD.buttons.push({ ...b, el, module: mid });
  if (D) el.hidden = !modShown(b, D);
}
function modButtons() { for (const b of MOD.buttons) b.el.hidden = !modShown(b, D); }
// ---------- desk.find: where something is on the desk now, without touching anything (docs/modules.md) ----------
// ref {kind, id}: kind '' = id of a task, of an open registry item or of a meeting, whatever it is by now; 'question', 'decision',
// 'todo' = waits for the user (null once answered, filed or closed); 'blocked', 'failed', 'done', 'start' = task; 'back' = PC;
// 'ready' = item of the registry; 'message' = reply of the Producer. -> null or {kind (as it is now), key, title, win: window it is
// shown in, shown: that window is open, unfolded and in sight, up: open and unfolded, marks: selectors to point at (the window and the item inside, else
// what leads there), open(): for a click only (may move the view)}.
function deskFind(ref) {
  if (!D) return null;
  const { kind = '', id } = ref, q = (a, v) => `[${a}="${CSS.escape(v)}"]`, ph = isPhone();
  const ask = kind === '' || kind === 'question' || kind === 'decision' || kind === 'todo';
  // inside: item in the window; ways: what leads there (PC); phWays: same on the phone; also: other windows that show it
  const spot = (k, title, win, { inside = [], ways = [], phWays = ['#ph-menu-btn'], also = [], box = [], open }) => {
    const seen = (w) => (ph ? phStack.at(-1) === w || (w === AD_ID && ['questions', 'decision'].includes(phStack.at(-1))) || (isMach(w) && phStack.at(-1) === 'pc') || (w === 'console' && !phStack.length)
      : objs.has(w) && !wins[w]?.min && (!fullId || fullId === w) && (fullId === w || isVisible(w)));
    const at = [win, ...also].find(seen), shown = !!at;
    const rim = at === AD_ID ? '.adwin.ad-tray>.ad-rim' : q('data-obj', at || ''); // "To decide": around its tray
    const marks = shown ? [...(ph || at === 'console' ? [] : [rim]), ...inside]
      : ph ? phWays : [...[win, ...also].filter((w) => wins[w]?.min && objs.has(w)).map((w) => q('data-obj', w)), ...box.map((w) => '.fcard' + q('data-box', w)), ...ways];
    const up = ph ? shown : [win, ...also].some((w) => objs.has(w) && !wins[w]?.min);
    return { kind: k, key: win + ' ' + (inside[0] || ''), title: title || '', win: at || win, shown, up, marks, open };
  };
  if (ask) {
    const c = adItems().find((x) => x.key === 'l:' + id || x.key === 't:' + id || x.task === id);
    if (c) return spot(c.key.startsWith('t:') ? 'question' : 'decision', c.title, AD_ID, { inside: [q('data-ad-sel', adTarget(c.key)), q('data-blk', c.key)], ways: ['#c-pend'], phWays: ['#ph-q'], box: [decId(c.key)], open: () => openDecWin(c.key) });
    const l = todoItems().find((x) => x.id === id || x.task_id === id);
    if (l) return spot('todo', todoTitle(l), AF_ID, { inside: [q('data-af-sel', l.id)], ways: ['#c-todo'], phWays: ['#ph-menu-btn', '[data-ph="' + AF_ID + '"]'], open: () => openTodoWin(false, l.id) });
    if (kind) return null;
  }
  if (kind === 'message') {
    const it = (D.chat || []).find((x) => x.id === id);
    return it ? spot('message', '', 'console', { inside: ['#chat ' + q('data-item', id)], phWays: [], open: () => {
      if (ph) phHome(); else refocus('console');
      const el = chatEl.querySelector(q('data-item', id)); if (!el) return;
      const r = el.getBoundingClientRect(), b = chatEl.getBoundingClientRect(), k = b.height / chatEl.offsetHeight || 1;
      chatEl.scrollTop += (r.top - b.top) / k - 20;
    } }) : null;
  }
  if (kind === 'back') {
    const m = D.machines.find((x) => x.name === id), w = 'm:' + id;
    return m ? spot('machine', m.place || id, w, { phWays: ['#ph-menu-btn', '[data-ph="pc"]'], open: () => { if (ph) phOpen('pc'); else { winFull(null); toFront(w); if (!isVisible(w)) centerOn(w); wave(w); } } }) : null;
  }
  if (kind === 'ready') return spot('memory', '', MEM_ID, { ways: ['#mem-btn'], phWays: ['#ph-menu-btn', '[data-ph="' + MEM_ID + '"]'], open: () => openMemWin() });
  const m = kind === '' && meetById(id);
  if (m) return spot('meeting', m.subject, 'mt:' + id, { box: ['mt:' + id], ways: ['.mat ' + q('data-meet', id)], open: () => openMeetWin(id) });
  const t = [...D.tasks, ...(D.older || [])].find((x) => x.id === id);
  if (!t || (kind === 'blocked' && !(t.state === 'running' && t.blocked))) return null;
  const row = '.mat ' + q('data-task', id); // line of the task on the card of its PC, else the History button
  return spot(t.state === 'running' && t.blocked ? 'blocked' : 'task', taskTitle(t), 't:' + id, { also: ['r:' + id], box: ['t:' + id, 'r:' + id],
    ways: [world.querySelector(row) ? row : '#hist-btn'], phWays: ['#ph-menu-btn', '[data-ph="' + HIST_ID + '"]'], open: () => openTaskWin(id) });
}
const DESK = {
  get D() { return D; }, get zoom() { return V.z; }, find: deskFind, wins, objs, pos, phStack, world, msgEl,
  $, esc, md, hhmm, whenFr, dur, toast, post, send, poll, save, copyText, cpBubble, autosize, isPhone, placeOf, lbOpen,
  keptOf, keepFor, boxed, register, winEnter, winPlace, memoSize, memoPlace, winTile, winMin, toFront, isVisible, centerOn, closeWin, drawMini, winRename, arrived, refocus, deskToast,
  leaveTo, phOpen, phBack, phHome, dictKit, dictPrefixOf, dictClear, dictTarget, micClick, touchKb, fieldPieces, micOpen,
  MIN_BTN, MIC_SVG, MEET_LOCK, STATES, DICT_KINDS,
  active: modActive,
  // texts of the desk (i18n.js): desk.t with a key and arguments, language and Intl locale of the `lang` setting
  t: i18n.t, lang: i18n.lang, locale: i18n.locale,
};
function modCard(mid, c) {
  if (!c.id || MOD.cards.some((x) => x.module === mid && x.id === c.id)) throw new Error(i18n.t('ui.bouton_deja_pris', c.id));
  MOD.cards.push({ ...c, module: mid });
}
function modMessage(mid, b) {
  if (!b.id || typeof b.click !== 'function' || typeof b.label !== 'function') throw new Error('messageButton: id, label, click');
  if (MOD.msgs.some((x) => x.module === mid && x.id === b.id)) throw new Error(i18n.t('ui.bouton_deja_pris', b.id));
  MOD.msgs.push({ ...b, module: mid });
}
function deskFor(mid) {
  const d = Object.create(DESK);
  Object.assign(d, {
    id: mid, api: '/api/m/' + mid,
    window: (type, spec) => modWindow(mid, type, spec || {}),
    button: (b) => modButton(mid, b),
    menu: (m) => { MOD.menu.push({ ...m, id: mid + ':' + m.id, module: mid }); },
    cardLink: ({ click, ...c }) => modCard(mid, c),
    cardButton: ({ href, ...c }) => { if (typeof c.click !== 'function') throw new Error('cardButton: click'); modCard(mid, c); },
    cardNote: (c) => { if (!c.id || typeof c.text !== 'function' || MOD.notes.some((x) => x.module === mid && x.id === c.id)) throw new Error('cardNote: id, text'); MOD.notes.push({ ...c, module: mid }); },
    cardsChanged,
    messageButton: (b) => modMessage(mid, b),
    messagesChanged: () => { MOD.msgN++; renderChat(); },
    onMic: (fn) => { MOD.mic.push(fn); },
    onState: (fn) => { MOD.state.push((d2) => fn(d2)); },
    onPoll: (fn) => { MOD.poll.push(fn); },
    icon: (name, paths) => { WIN_ICO[name] ??= paths; PH_ICON[name] ??= paths; },
    dictKind: (name, spec) => { if (DICT_KINDS[name]) throw new Error(i18n.t('ui.sorte_de_champ_deja_prise', name)); DICT_KINDS[name] = { ...spec, micTitle: spec.micTitle || (i18n.t('ui.dicter') + ' ') + (spec.to || '') }; },
  });
  return Object.freeze(d);
}
window.Maestro = Object.assign(window.Maestro || {}, {
  modules: Object.freeze({
    define(mid, setup) {
      if (MOD.defs.has(mid)) return console.error(i18n.t('ui.module_deja_defini', mid));
      try { MOD.defs.set(mid, setup(deskFor(mid)) || {}); } catch (e) { MOD.failed = true; console.error(i18n.t('ui.module_non_branche', mid), e); }
    },
    get: (mid) => MOD.defs.get(mid),
    active: modActive,
    list: () => MOD.list.map((m) => ({ ...m })),
    get ready() { return MOD.ready; },
  }),
});
// One script after the other (manifest order); a script that fails or hangs never blocks the desk
function modScript(src) {
  return new Promise((done) => {
    const s = Object.assign(document.createElement('script'), { src, async: false });
    const t = setTimeout(() => { MOD.failed = true; console.error(i18n.t('ui.module_0_sans_reponse', src)); done(); }, 8000);
    s.onload = () => { clearTimeout(t); done(); };
    s.onerror = () => { clearTimeout(t); MOD.failed = true; console.error(i18n.t('ui.module_0_illisible', src)); done(); };
    document.body.appendChild(s);
  });
}
async function modLoad() {
  if (!Array.isArray(MaestroLayout.modules)) { // not prefetched (layout.js timed out): asked here, CSS linked here
    try { const r = await fetch('/api/modules', { cache: 'no-store' }); modSetList(r.ok ? (await r.json()).modules : []); } catch (e) { modSetList([]); }
    for (const m of MOD.list) if (modActive(m.id)) for (const href of m.css || []) document.head.appendChild(Object.assign(document.createElement('link'), { rel: 'stylesheet', href }));
  }
  for (const m of MOD.list) if (modActive(m.id)) for (const src of m.js || []) await modScript(src);
  // Module windows of the saved layout: reopened by their module; type of no module (module off) = forgotten,
  // unless a module script failed (kept for the next load)
  let drop = false;
  for (const id of MOD.parked.splice(0)) {
    const w = wins[id], t = MOD.types[w?.type];
    try { if (t?.restore && t.restore(id, w) !== false) continue; } catch (e) { console.error(i18n.t('ui.bureau_fenetre_0_non_restauree', id), e); }
    if (t || !MOD.failed) { delete wins[id]; delete pos[id]; drop = true; }
  }
  if (drop) save();
  MOD.ready = true;
}
cfRestore();
modLoad().catch((e) => console.error('modules', e)).finally(poll);
