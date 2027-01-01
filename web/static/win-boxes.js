'use strict';
/* MaestroDesk: boxes of the desk (automatic box, Director's boxes, preview of a card) and menu of the map. Loaded before
   app.js, whose names it uses at the call only; app.js calls boxesInit() to build the menu and add the listeners. */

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
    it.p = f.rel ? (String(f.rel).startsWith('h:') ? relLbl(f) : i18n.t('ui.pieces_jointes')) : t ? t.project : f.machine ? machShort(f.machine) : '';
  }
  it.t = it.t || it.id || i18n.t('ui.fiche');
  return it;
}
// Label holder: the cards' period ("Night of the 7th to the 8th", "Evening of the 8th"…)
function boxTitle(items) {
  const ts = items.map((it) => it.end || it.at).filter(Number.isFinite);
  if (!ts.length) return i18n.t('ui.boite_a_fiches');
  const a = new Date(Math.min(...ts)), b = new Date(Math.max(...ts)), d = (x) => x.getDate();
  const day = (x) => (i18n.t('lang.box_day') === 'day' ? d(x) : dayMonth(x)); // "du 8" needs no month in French; elsewhere "8 Jan"
  if (a.toDateString() !== b.toDateString()) {
    const next = new Date(a); next.setDate(d(a) + 1);
    return next.toDateString() === b.toDateString() && a.getHours() >= 17 ? i18n.t('ui.nuit_du_au', day(a), day(b)) : i18n.t('ui.boite_du_au', day(a), day(b));
  }
  if (a.getHours() < 6) { const prev = new Date(a); prev.setDate(d(a) - 1); return i18n.t('ui.nuit_du_au', day(prev), day(a)); }
  return i18n.t('ui.boite_moment_du', a.getHours() < 12 ? i18n.t('ui.matinee') : a.getHours() < 18 ? i18n.t('ui.apres_midi') : i18n.t('ui.soiree'), day(a));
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
WIN_KINDS.box = {
  id: BOX_ID, title: i18n.t('ui.boite_2'), name: (w) => (i18n.t('ui.boite_3') + ' ') + boxTitle(w.items || []), docs: false,
  restore: (id) => openBoxWin(true, false, id),
};
WIN_KINDS.pile = { restore: (id) => openBoxWin(true, false, id) }; // old « Reports arrived » pile: poured into the box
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
// ---------- Director boxes ----------
// Created by hand (corner button, right-click without moving on the map, phone "Boxes" menu), named,
// shared by all PCs: /api/boxes (web/boxes.py), operations merged one by one server-side, like the pen.
// Object bx:<id>, wins {type:'mbox', box, min} (fold is per PC); position, name and cards come from the server.
// Display = server state + operations not yet confirmed (mbCompose). A card is in only one box.
const MB_PFX = 'bx:', MB_H = 300;
WIN_KINDS.mbox = {
  pfx: MB_PFX, title: i18n.t('ui.boite_2'), name: (w) => mbBox(w.box)?.name || i18n.t('ui.boite_2'), stay: true, docs: false,
  restore: () => {}, // built at the first /api/boxes (mbSync)
};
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

function boxesInit() {
  // Divider: fold / unfold the section; "+ n more": the whole section
  world.addEventListener('click', (e) => {
    const sec = e.target.closest('.fbox [data-sec], .fbox [data-sec-all]'), b = wins[BOX_ID]; if (!sec || !b) return;
    const p = sec.dataset.sec ?? sec.dataset.secAll, key = sec.dataset.sec != null ? 'fold' : 'all', set = new Set(b[key] || []);
    if (set.has(p)) set.delete(p); else set.add(p);
    b[key] = [...set]; if (!b[key].length) delete b[key];
    renderBox(); save();
  });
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
  addEventListener('pagehide', () => mbSend(true));
  document.addEventListener('pointermove', (e) => { if (e.pointerType === 'mouse') peekWatch(e.clientX, e.clientY, e.target); }, { passive: true });
  document.documentElement.addEventListener('mouseleave', () => peekWatch(null, null, null));
  world.addEventListener('click', (e) => { const p = e.target.closest('.peek-pin'); if (p) peekKeep(p.closest('[data-obj]').dataset.obj); });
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
  floorMenu.className = 'hud floor-menu'; floorMenu.hidden = true; floorMenu.setAttribute('role', 'menu');
  floorMenu.innerHTML = `<button type="button" role="menuitem" data-fm="box">${BOX_NEW_ICO}<span>${i18n.t('ui.nouvelle_boite_ici')}<small>${i18n.t('ui.nommee_tout_de_suite')}</small></span></button>` +
    `<button type="button" role="menuitem" data-fm="note"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.note}</svg><span>${i18n.t('ui.pi_nouveau_menu')}<small>${i18n.t('ui.pi_nouveau_menu_aide')}</small></span></button>` +
    `<button type="button" role="menuitem" data-fm="mm" hidden><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.mm}</svg><span>${i18n.t('ui.mm_nouvelle_menu')}<small>${i18n.t('ui.mm_nouvelle_aide')}</small></span></button><div class="fm-mm" hidden></div>` +
    `<button type="button" role="menuitem" data-fm="pis"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.note}</svg><span>${i18n.t('ui.pi_liste')}<small></small></span></button>` +
    ('<button type="button" role="menuitem" data-fm="fit"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg><span>' + i18n.t('html.tout_voir') + '<small>' + i18n.t('ui.double_clic_sur_le_sol') + '</small></span></button>');
  vp.appendChild(floorMenu);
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
}
