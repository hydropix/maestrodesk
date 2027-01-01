'use strict';
/* MaestroDesk: "Update" window of the desk and gallery of the images of a Producer message. Loaded before app.js,
   whose names it uses at the call only; app.js calls updInit() to add the listeners and the hourly check. */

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
  const to = d.compare_url || d.changelog_url || ''; // behind: what the branch adds; else the CHANGELOG of the releases
  const link = /^https:\/\/github\.com\//.test(to) ? `<a class="upd-link" href="${esc(to)}" target="_blank" rel="noopener noreferrer">${d.compare_url ? i18n.t('ui.maj_compare') : i18n.t('ui.maj_changelog')} ↗</a>` : '';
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
  if (updBtn) { setText(updBtn.querySelector('b'), n); updBtn.classList.toggle('none', !on); updBtn.setAttribute('aria-label', i18n.t('ui.maj_titre') + (on ? ' · ' + updCount(n) : '')); }
  if (!upd.el) return;
  const h = updHtml(upd.data);
  if (h === upd.sig) return;
  upd.sig = h; upd.el.querySelector('.upd-body').innerHTML = h;
}
WIN_KINDS.update = {
  id: 'upd', title: i18n.t('ui.maj_titre'), icon: 'upd', tool: true, stay: true, memo: true, // UPD_ID: not read yet (app.js)
  open: () => openUpdWin(), restore: () => openUpdWin(true),
  close: () => { upd.el = null; upd.sig = ''; },
  tile: { at: 100, show: () => updShown(), sub: () => updCount(upd.data.behind), n: () => upd.data.behind }, // only when a newer version is published
};
function openUpdWin(restore) {
  if (objs.has(UPD_ID)) { if (isPhone()) return phOpen(UPD_ID); winMin(UPD_ID, false); toFront(UPD_ID); if (!isVisible(UPD_ID)) centerOn(UPD_ID); return; }
  const old = wins[UPD_ID], w = memoSize(UPD_ID, 'w', 560), h = memoSize(UPD_ID, 'h', 600);
  wins[UPD_ID] = { type: 'update', w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win updwin wtool';
  el.setAttribute('aria-label', i18n.t('ui.maj_titre'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.update.icon)}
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
// ---------- Gallery: several images of one Producer message (docs/registry-desk.md#gallery) ----------
// A message whose OUVRIR: / OPEN: lines name 2 images or more: one window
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
// Images of a Producer message that make a gallery (null: not a gallery): 2 or more to open (OUVRIR:). An image only cited
// (FICHIER:) never opens by itself: it stays a thumbnail of the message
function galOf(it) {
  const imgs = (it.files || []).filter((f) => f.kind === 'image' && f.open);
  if (imgs.length < 2) return null;
  // message order (the server lists a file also cited by FICHIER: before the others; its indexes n stay as they are)
  const text = String(it.text || ''), at = (f) => { const i = [f.path, f.name].map((x) => (x ? text.indexOf(x) : -1)).find((i) => i >= 0); return i ?? Infinity; };
  return imgs.map((f, k) => [at(f), k, f]).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map((x) => x[2]);
}

// Listeners and timer of this file, added by app.js (same order as before among its own listeners); first check
function updInit() {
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
  world.addEventListener('click', (e) => {
    const b = e.target.closest('.galwin [data-gi]'); if (!b) return;
    const id = b.closest('[data-obj]')?.dataset.obj, files = wins[id]?.files || [];
    lbOpen(files.map((f) => ({ ...f })), +b.dataset.gi);
  });
  document.addEventListener('error', (e) => { if (e.target.closest?.('.gal-fig')) e.target.closest('.gal-it').classList.add('gal-broken'); }, true);
}
