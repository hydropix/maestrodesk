'use strict';
/* MaestroDesk: card « Machines » (docs/machines-card.md): one row of fixed height per PC, in the order the user gave, and a
   pane for the chosen one (a second one when wide). Tasks never change its size, its place nor the order of its rows. A PC
   can leave it for a card of its own (m:<machine>, pc-cards.js); its row stays. On the phone: the list, then one panel per PC.
   Each row and each pane is written on its own (machPut), so that scroll, selection and a drag go on.
   Loaded after pc-cards.js and before app.js, whose names it uses at the call only. */

const PCS_ID = 'pcs', PCS_SIZE = [1000, 560], PCS_MIN = [380, 320], PCS_OWN = [580, 620]; // map px: card, smallest, card of one PC
const PCS_COLS = [900, 1500]; // width from which the pane goes beside the list, from which a second pane shows
// Kept in the layout (key `pcs`): order (PCs gone from the registry included: they come back to their place), sel and prev
// (panes), out (PCs in their own card). common: order of the desktop layout, read by the phone
const pcs = { order: [], sel: '', prev: '', out: new Set(), common: null, cols: 0, drag: null, upAt: -1e9, el: null, list: null, sum: null, live: null, rows: new Map(), panes: [] };
function pcsLoad(s) {
  const names = (x) => (Array.isArray(x) ? [...new Set(x.filter((n) => typeof n === 'string'))] : []);
  Object.assign(pcs, { order: names(s?.order), sel: String(s?.sel || ''), prev: String(s?.prev || ''), out: new Set(names(s?.out)) });
}
const pcsSaved = () => ({ order: pcs.order, sel: pcs.sel, prev: pcs.prev, out: [...pcs.out] });
const pcsRow = (name) => `.pcs-ln[data-pc="${CSS.escape(name)}"]`; // selector
const pcsRedraw = () => { delete sigs.machines; renderMachines(); };

// ---------- order ----------
// PCs in the order of the user; one never seen goes last. Nothing else moves a row
function pcsSorted() {
  for (const m of D.machines) if (!pcs.order.includes(m.name)) pcs.order.push(m.name);
  const o = isPhone() && pcs.common ? [...pcs.common, ...pcs.order] : pcs.order;
  return [...D.machines].sort((a, b) => o.indexOf(a.name) - o.indexOf(b.name));
}
// Puts PC `name` at place `to` among those shown; the ones gone from the registry keep their place
function pcsPut(name, to) {
  const shown = pcsSorted().map((m) => m.name), from = shown.indexOf(name);
  to = clamp(to, 0, shown.length - 1);
  if (from < 0 || from === to) return false;
  shown.splice(from, 1);
  pcs.order = pcs.order.filter((n) => n !== name);
  pcs.order.splice(to < shown.length ? pcs.order.indexOf(shown[to]) : pcs.order.indexOf(shown.at(-1)) + 1, 0, name);
  pcsRedraw(); save();
  pcs.live.textContent = i18n.t('ui.pcs_place', placeOf(name), to + 1, shown.length + 1);
  return true;
}
// The phone has a layout of its own: it reads the order of the desktop one, never writes it
async function pcsCommon() {
  if (BOOT.cls !== 'phone') return;
  try {
    const r = await fetch('/api/layout?c=desktop', { cache: 'no-store' }), o = r.ok && (await r.json()).layout?.pcs?.order;
    if (Array.isArray(o)) { pcs.common = o; if (D) renderMachines(); }
  } catch (e) { /* unreachable: the order already known */ }
}

// ---------- drawing ----------
const pcsPc = (v) => (v == null ? '—' : Math.round(v) + ' %');
const pcsGo = (id) => { winFull(null); toFront(id); if (!isVisible(id)) centerOn(id); wave(id); };
const pcsN = (n, many, one) => (n ? (i18n.many(n) ? many : one) : '');
const pcsBackHtml = (m) => `<button type="button" class="key win-btn pcs-back" data-pcs-back="${esc(m.name)}" title="${i18n.t('ui.pcs_remettre_aide')}">${i18n.t('ui.pcs_remettre')}</button>`;
function pcsCounts(P) {
  const meets = P.act.filter((a) => a.k === 'meet').length, n = P.act.length - meets;
  return [pcsN(n, i18n.t('ui.pcs_0_taches', n), i18n.t('ui.pcs_0_tache', n)), pcsN(meets, i18n.t('ui.pcs_0_reunions', meets), i18n.t('ui.pcs_0_reunion', meets))].filter(Boolean).join(', ');
}
const pcsBusy = (P) => P.act.some((a) => a.k !== 'meet');
const pcsLed = (f) => `<span class="led ${f.off ? '' : pcsBusy(f.P) ? 'on' : f.P.act.length ? ledOf(f.P.act[0]) : f.ok ? 'led-t' : ''}"></span>`;
const pcsState = (f) => (f.off ? (f.R ? i18n.t('ui.pcs_eteint_releve', tm(esc(ago(f.R.age)))) : f.offTxt) : pcsBusy(f.P) ? i18n.t('ui.au_travail') : f.P.act.length ? i18n.t('ui.en_reunion') : i18n.t('ui.au_repos'));
// Running tasks and meetings, oldest first: one that starts goes last, one that waits for the user stays where it is
const pcsActs = (P) => [...P.act].sort((a, b) => (b.s || 0) - (a.s || 0));
// One line, always there: what waits for the user, lines of the modules (shutting down...), alerts, sign-in; else `calm`.
// full = pane: all of them, with their buttons. Row: the first one, and how many more
function pcsNotice(m, f, full, calm) {
  const it = [...f.P.act.filter((a) => a.k === 'blk').map((a) => ({ c: 'bk', t: `${i18n.t('ui.a_toi')} : ${a.a}`, btn: blkDoneBtn(a.id, a.a) })),
    ...cardNotes(m).map((n) => ({ c: n.tone === 'warn' ? 'al' : '', t: n.text, note: n })), ...f.badges.map((b) => ({ c: 'al', t: b.t, title: b.title }))];
  if (!it.length) return `<div class="pcs-av"><span>${calm}</span></div>`;
  const all = esc(it.map((x) => x.t).join('\n'));
  if (!full) return `<div class="pcs-av ${it[0].c}" title="${all}"><span>${esc(it[0].t)}</span>${it.length > 1 ? `<b>+${it.length - 1}</b>` : ''}</div>`;
  return `<div class="pcs-av">${it.map((x) => (x.note?.btn ? `<button type="button" class="m-note ${esc(x.note.tone)}" data-card-note="${esc(x.note.key)}" data-machine="${esc(m.name)}">${esc(x.t)}</button>`
    : `<span class="${x.c}" title="${esc(x.title || x.t)}">${esc(x.t)}</span>${x.btn || ''}`)).join('')}</div>`;
}
// Small gauges of a row; `text`: the same in words (phone), with the details in the panel of a PC
function pcsMini(R) {
  if (!R) return '<div class="pcs-mini"></div>';
  const one = (k, v, bar, lv) => `<div class="${lv}">${k}<b>${v}</b>${meter(bar, 0, lv)}</div>`;
  return `<div class="pcs-mini${R.offline || R.age > 180 ? ' stale' : ''}">${one('CPU', pcsPc(R.cpu.v), R.cpu.v, R.cpu.lvl)}${one(i18n.t('ui.pcs_mem'), pcsPc(R.ram.v), R.ram.v, R.ram.lvl)}` +
    `${R.gpu ? one('VRAM', pcsPc(R.gpu.vram), R.gpu.vram, R.gpu.lvl) : '<div></div>'}${R.disk ? one(i18n.t('ui.disque'), go(R.disk.free), R.disk.pc, R.disk.lvl) : ''}</div>`;
}
function pcsText(R, long) {
  if (!R) return `<div class="pcs-tx">${i18n.t('ui.ressources_premier_releve_dans_la_minute')}</div>`;
  const one = (k, v, lv, more) => `${k} <b class="${lv}">${v}</b>${long && more ? ` (${esc(more)})` : ''}`;
  return `<div class="pcs-tx">${[one('CPU', pcsPc(R.cpu.v), R.cpu.lvl, i18n.t('ui.pic_0', pcsPc(R.cpu.peak))), one(i18n.t('ui.pcs_mem_c1'), pcsPc(R.ram.v), R.ram.lvl, R.ram.txt),
    long && R.gpu ? one('GPU', pcsPc(R.gpu.v), '', R.gpu.temp ? `${R.gpu.temp} °C` : '') : '', R.gpu ? one('VRAM', pcsPc(R.gpu.vram), R.gpu.lvl, R.gpu.txt) : '',
    R.disk ? one(i18n.t('ui.pcs_disque_c1'), go(R.disk.free), R.disk.lvl, i18n.t('ui.libres_sur', R.disk.id)) : ''].filter(Boolean).join(', ')}</div>`;
}
function pcsRowHtml(m, f) {
  const ph = isPhone(), P = f.P, first = pcsActs(P)[0], nm = esc(m.place || m.name);
  const notice = pcsNotice(m, f, false, first ? esc(first.t) : f.lastTxt);
  if (ph) return `<div class="pcs-hd">${machDial(m, f, 'sm')}<div class="pcs-id"><div class="pcs-l1"><span class="eng">${nm}</span>${pcsLed(f)}<span class="st">${pcsState(f)}</span>${stateActsHtml(m)}</div>` +
    `${P.act.length ? `<div class="pcs-cn">${pcsCounts(P)}</div>` : ''}${notice}</div></div>${pcsText(f.R)}`;
  return `<button type="button" class="pcs-grab" title="${i18n.t('ui.pcs_ordre')}" aria-label="${i18n.t('ui.pcs_ordre_0', nm)}"><i></i></button>${machDial(m, f, 'sm')}` +
    `<div class="pcs-id"><div class="pcs-l1">${machName(m)}${pcsLed(f)}${stateActsHtml(m)}</div><div class="pcs-cn"><span>${P.act.length ? pcsCounts(P) : pcsState(f)}</span>${pcs.out.has(m.name) ? `<button type="button" class="pcs-pin" data-pcs-back="${esc(m.name)}" title="${i18n.t('ui.pcs_remettre_aide')}">${i18n.t('ui.pcs_remettre')}</button>` : ''}</div>${notice}</div>${pcsMini(f.R)}`;
}
const pcsTile = (p, done) => {
  const run = p.k === 'blk' || p.k === 'run' || p.k === 'meet';
  const sub = p.k === 'meet' ? esc(p.pj || projShort(p.n)) + (p.st ? ' · ' + esc(p.st) : '') : esc(projShort(p.n)) + (run ? '' : ' · ' + p.w);
  return `<div class="pcs-t ${p.k}" role="button" tabindex="0"${goAttr(p)}>${p.k === 'meet' ? meetMark(p) : `<span class="led ${ledOf(p)}"></span>`}<span class="ti">${esc(p.t || projShort(p.n))}</span>` +
    `<span class="su"><span>${sub}</span>${run ? (p.d ? `<b>${tm(p.d)}</b>` : '') : p.a ? `<b>${tm(esc(p.a))}</b>` : ''}</span>${done ? blkDoneBtn(p.id, p.a) : ''}</div>`;
};
const pcsTab = (name) => mTab(name) || (meetOldOpen.has('veille:' + name) ? 'idle' : '');
// Pane of a PC in the card, and its panel on the phone
function paneHtml(m) {
  const f = machFacts(m), { P, Q } = f, ph = isPhone(), nm = esc(m.name), tab = pcsTab(m.name);
  const tasks = machineTasks(m.name), live = tasks.filter((t) => !archived(t)).length;
  const meets = (D?.meetings || []).filter((x) => x.machine === m.name && !meetLive(x)).length;
  const btn = (k, label, n, extra = '') => `<button type="button" class="pcs-tab" role="tab" data-pcs-tab="${k}" data-m="${nm}" aria-selected="${tab === k}">${label} <b>${n}</b>${extra}</button>`;
  const quota = (w) => `<b>${w.pc} %</b> ${w.fresh ? i18n.t('ui.repartie') : '↻ ' + resetAt(w.reset)}`;
  const first = P.act.find((a) => a.k === 'blk'); // its « Done » is on the line of the header
  const list = tab === 'tasks' ? mhistHtml(m, false) : tab === 'meets' ? meetsHtml(m, false)
    : tab === 'idle' ? `<div class="drawer-list m-tabp" role="tabpanel">${P.idle.map((n) => `<button type="button" class="dchip" data-project="${esc(n)}" title="${i18n.t('ui.ecrire_au_producer_au_sujet_de', esc(n))}"><span class="led"></span><span>${esc(projShort(n))}</span></button>`).join('')}</div>` : '';
  return `<div class="machine pcs-m${f.off ? ' is-off' : ''}${P.ask || P.blk ? ' c-ask' : ''}" style="${phase()}">
    <div class="pcs-hd">${machDial(m, f, ph ? 'sm' : '')}<div class="pcs-id"><div class="pcs-l1">${machName(m)}${pcsLed(f)}<span class="st">${pcsState(f)}</span>${ph ? '' : `<button type="button" class="pcs-pin" data-pcs-out="${nm}" title="${i18n.t('ui.pcs_detacher_aide')}">${i18n.t('ui.pcs_detacher')}</button>`}${stateActsHtml(m)}</div>
      ${pcsNotice(m, f, true, P.act.length ? pcsCounts(P) : f.lastTxt)}${ph ? '' : machChips(m, f)}</div></div>
    ${ph ? `${pcsText(f.R, true)}<div class="pcs-tx" data-tm title="${esc((i18n.t('ui.compte') + ' ') + (m.account || m.name) + Q.seen)}">${Q.five ? i18n.t('ui.pcs_quota', quota(Q.five)) + (Q.week ? ', ' + i18n.t('ui.pcs_semaine', quota(Q.week)) : '') : i18n.t('ui.quota_releve_a_la_prochaine_tache')}</div>` : resHtml(f.R)}
    <div class="pcs-body" data-scroll><div class="pcs-wells">${pcsActs(P).map((p) => pcsTile(p, p.k === 'blk' && p !== first)).join('')}${P.recent.map((p) => pcsTile(p)).join('')}</div>${list}</div>
    <div class="pcs-ft" role="tablist">${btn('tasks', i18n.t('ui.taches'), tasks.length, live ? `<span class="m-hist-live" title="${i18n.t('ui.en_cours_ou_a_lire', live)}"><span class="dot"></span>${live}</span>` : '')}${btn('meets', i18n.t('ui.reunions'), meets)}${P.idle.length ? btn('idle', i18n.t('ui.pcs_en_veille'), P.idle.length) : ''}
      <span class="pcs-sp"></span>${cardLinksHtml(m)}<button type="button" class="key win-btn m-meet-new" data-meet-new="${nm}" title="${i18n.t('ui.reunion_de_reflexion_avec_le_lead')}">${i18n.t('ui.reunion')}</button></div></div>`;
}
// Number of columns, from the width of the card only -> true if it changed
function pcsCols() {
  const w = parseFloat(pcs.el.style.width), n = isPhone() ? 0 : w < PCS_COLS[0] ? 1 : w < PCS_COLS[1] ? 2 : 3;
  if (n === +pcs.el.dataset.cols) return false;
  pcs.el.dataset.cols = pcs.cols = n;
  return true;
}
const pcsFit = () => { if (pcsCols()) pcsRedraw(); }; // while the corner is pulled
// PCs of the panes: the chosen one, and beside it (wide) the one chosen before. Both kept, so that a new order changes no pane
function pcsPanes(list) {
  const names = list.map((m) => m.name).filter((n) => !pcs.out.has(n));
  if (!pcs.cols || !names.length) return [];
  if (!names.includes(pcs.sel)) { pcs.sel = names.find((n) => n === pcs.prev) || names[0]; }
  if (pcs.cols < 3) return [pcs.sel];
  if (pcs.prev === pcs.sel || !names.includes(pcs.prev)) pcs.prev = names.find((n) => n !== pcs.sel) || '';
  return [pcs.sel, pcs.prev].filter(Boolean);
}
const pcsTaken = () => [...objs.keys()].filter((id) => pos[id]).map(rectOf);
const pcsFree = ([x, y], w, h, taken) => !taken.some((r) => x < r.x + r.w && x + w > r.x && y < r.y + r.h && y + h > r.y);
// First free place among these for a card of w × h, else to the right of everything
function pcsSpot(w, h, cands) {
  const taken = pcsTaken(), free = (at) => pcsFree(at, w, h, taken);
  return [...cands, [Math.max(0, ...taken.map((r) => r.x + r.w)) + 60, Math.min(...taken.map((r) => r.y), 200)]].find(free).map((v) => Math.round(v / 20) * 20);
}
function pcsBuild() {
  const el = pcs.el = document.createElement('section');
  el.className = 'mat obj pcs';
  el.setAttribute('aria-label', i18n.t('ui.pcs_titre'));
  el.innerHTML = `<div class="grip" title="${i18n.t('html.deplacer_double_clic_cadrer')}"><i></i></div><div class="pcs-top"><span class="eng">${i18n.t('ui.pcs_titre')}</span><span class="pcs-sum"></span></div>` +
    `<div class="pcs-b"><div class="pcs-li" data-scroll></div></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div><div class="pcs-live" role="status"></div>`;
  [pcs.list, pcs.sum, pcs.live] = ['.pcs-li', '.pcs-sum', '.pcs-live'].map((s) => el.querySelector(s));
  const [w, h] = sizes[PCS_ID] || PCS_SIZE;
  el.style.width = Math.max(PCS_MIN[0], w) + 'px'; el.style.height = Math.max(PCS_MIN[1], h) + 'px';
  world.appendChild(el);
  const c = rectOf('console');
  register(PCS_ID, el, () => pcsSpot(w, h, [[c.x - w - 60, c.y], [c.x + c.w + 60, c.y], [c.x - w - 60, c.y - h - 60]]));
}
function pcsOwnSize(id, el) { const [w, h] = sizes[id] || PCS_OWN; el.style.width = w + 'px'; el.style.height = h + 'px'; }
function pcsOwnPlace(id) {
  const r = rectOf(PCS_ID), [w, h] = sizes[id] || PCS_OWN;
  return pcsSpot(w, h, [[r.x + r.w + 40, r.y], [r.x - w - 40, r.y], [r.x, r.y + r.h + 40], [r.x, r.y - h - 40]]);
}
// -> true if something was rewritten
function renderPcs() {
  const fresh = !pcs.el, list = pcsSorted();
  if (fresh) pcsBuild();
  pcsCols();
  let dirty = fresh;
  const F = new Map(list.map((m) => [m.name, machFacts(m)])), shown = pcsPanes(list), ph = isPhone();
  if (!pcs.drag?.moved) { // a row being dragged: rows come, go and move once it is dropped
    for (const [name, el] of pcs.rows) if (!F.has(name)) { el.remove(); pcs.rows.delete(name); dirty = true; }
    list.forEach((m, i) => {
      let el = pcs.rows.get(m.name);
      if (!el) {
        el = Object.assign(document.createElement('div'), { tabIndex: 0 });
        el.dataset.pc = m.name; el.setAttribute('role', 'group');
        pcs.rows.set(m.name, el);
      }
      if (pcs.list.children[i] !== el) { pcs.list.insertBefore(el, pcs.list.children[i] || null); dirty = true; }
    });
  }
  for (const m of list) {
    const el = pcs.rows.get(m.name), f = F.get(m.name); if (!el) continue;
    const cls = ['pcs-ln', shown.includes(m.name) && 'sel', pcs.out.has(m.name) && !ph && 'out', f.off && 'is-off', f.P.act.length && 'busy', (f.P.ask || f.P.blk) && 'nd', pcs.drag?.moved && pcs.drag.name === m.name && 'lift'].filter(Boolean).join(' ');
    setProp(el, 'className', cls);
    if (el.getAttribute('aria-label') !== (m.place || m.name)) el.setAttribute('aria-label', m.place || m.name);
    if (shown.includes(m.name)) el.setAttribute('aria-current', 'true'); else el.removeAttribute('aria-current');
    if (machPut(el, pcsRowHtml(m, f))) dirty = true;
  }
  const box = pcs.list.parentElement;
  while (pcs.panes.length > Math.max(shown.length, pcs.cols ? 1 : 0)) { pcs.panes.pop().remove(); dirty = true; }
  while (pcs.panes.length < shown.length || (pcs.cols && !pcs.panes.length)) {
    const el = Object.assign(document.createElement('div'), { className: 'pcs-pane' });
    pcs.panes.push(el); box.appendChild(el);
  }
  pcs.panes.forEach((el, i) => {
    const m = list.find((x) => x.name === shown[i]);
    if (el.dataset.pcPane !== (m?.name || '')) { el.dataset.pcPane = m?.name || ''; el._mk = null; el.textContent = ''; } // another PC: read from the top
    if (machPut(el, m ? paneHtml(m) : `<div class="act-none">${i18n.t('ui.pcs_tout_a_part')}</div>`)) dirty = true;
  });
  const sum = (fn) => [...F.values()].reduce((n, f) => n + fn(f), 0), off = sum((f) => (f.off ? 1 : 0));
  const meets = sum((f) => f.P.act.filter((a) => a.k === 'meet').length), n = sum((f) => f.P.act.length) - meets;
  setText(pcs.sum, [pcsN(n, i18n.t('ui.0_taches_en_cours', n), i18n.t('ui.0_tache_en_cours', n)), pcsN(meets, i18n.t('ui.pcs_0_reunions', meets), i18n.t('ui.pcs_0_reunion', meets)),
    pcsN(off, i18n.t('ui.pcs_0_eteintes', off), i18n.t('ui.pcs_0_eteinte', off))].filter(Boolean).join(', '));
  return dirty;
}

// ---------- choosing, detaching ----------
function pcsPick(name) {
  if (isPhone()) { phOpen('m:' + name); return; }
  if (pcs.out.has(name)) { pcsGo('m:' + name); return; }
  if (pcs.panes.some((p) => p.dataset.pcPane === name)) return;
  pcs.prev = pcs.sel; pcs.sel = name;
  pcsRedraw(); save();
}
// Own card of a PC: at the place it had last (old layouts: the card it had before « Machines ») if nothing is there now, else at
// a free one. Checked at the click only: a card the user then moves over another window stays there after a reload
function pcsOut(name, on) {
  if (on) {
    const id = 'm:' + name;
    if (pos[id] && !objs.has(id) && !pcsFree(pos[id], ...(sizes[id] || PCS_OWN), pcsTaken())) pos[id] = pcsOwnPlace(id);
    pcs.out.add(name);
  } else { pcs.out.delete(name); if (pcs.sel !== name) { pcs.prev = pcs.sel; pcs.sel = name; } }
  pcsRedraw(); save();
  if (on) { pcsGo('m:' + name); objs.get('m:' + name)?.querySelector('.pcs-back')?.focus({ preventScroll: true }); } else pcs.rows.get(name)?.focus({ preventScroll: true });
}

// ---------- drag of a row ----------
// Mouse: the row anywhere but on its buttons; finger, stylus: its handle. The rows only slide (transform) until the drop
function pcsDragStart(e, ln) {
  const rows = [...pcs.list.children], r = rows.map((el) => ({ el, y: el.offsetTop + el.offsetHeight / 2 }));
  const d = pcs.drag = { name: ln.dataset.pc, ln, id: e.pointerId, y: e.clientY, sc: pcs.list.scrollTop, r, from: rows.indexOf(ln), to: rows.indexOf(ln), step: ln.offsetHeight + (rows[1] ? rows[1].offsetTop - rows[0].offsetTop - rows[0].offsetHeight : 0), moved: false };
  const end = (drop) => {
    removeEventListener('pointermove', move, true); removeEventListener('pointerup', up, true); removeEventListener('pointercancel', stop, true); removeEventListener('keydown', key, true);
    pcs.drag = null;
    if (!d.moved) return;
    pcs.upAt = performance.now(); // the click that follows chooses nothing
    pcs.el.classList.remove('sorting');
    for (const x of d.r) x.el.style.transform = '';
    d.ln.classList.remove('lift');
    if (!drop || !pcsPut(d.name, d.to)) pcsRedraw();
  };
  const move = (ev) => {
    if (ev.pointerId !== d.id) return;
    if (!d.moved) {
      if (Math.abs(ev.clientY - d.y) < 4) return;
      d.moved = true; ln.classList.add('lift'); pcs.el.classList.add('sorting');
      try { ln.setPointerCapture(d.id); } catch (err) { /* already released */ }
    }
    ev.preventDefault();
    const b = pcs.list.getBoundingClientRect(), edge = 24 * V.z;
    if (ev.clientY < b.top + edge) pcs.list.scrollTop -= 12; else if (ev.clientY > b.bottom - edge) pcs.list.scrollTop += 12;
    const first = d.r[0].y - d.r[d.from].y, last = d.r.at(-1).y - d.r[d.from].y;
    const dy = clamp((ev.clientY - d.y) / V.z + pcs.list.scrollTop - d.sc, first, last), at = d.r[d.from].y + dy;
    d.to = d.r.reduce((n, x, i) => (i < d.from && x.y > at ? Math.min(n, i) : i > d.from && x.y < at ? Math.max(n, i) : n), d.from);
    d.r.forEach((x, i) => { const s = i === d.from ? dy : i > d.from && i <= d.to ? -d.step : i < d.from && i >= d.to ? d.step : 0; x.el.style.transform = s ? `translateY(${s}px)` : ''; });
  };
  const up = (ev) => { if (ev.pointerId === d.id) end(true); }, stop = (ev) => { if (ev.pointerId === d.id) end(false); };
  const key = (ev) => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); end(false); } };
  addEventListener('pointermove', move, true); addEventListener('pointerup', up, true); addEventListener('pointercancel', stop, true); addEventListener('keydown', key, true);
}

function pcsInit() {
  // Before the move of a card (capture)
  vp.addEventListener('pointerdown', (e) => {
    const ln = e.target.closest('.pcs-ln'); if (!ln || e.button !== 0 || isPhone() || fullId || pcs.drag) return;
    const grab = e.target.closest('.pcs-grab');
    if (!grab && (e.pointerType !== 'mouse' || e.target.closest('button,a,input'))) return;
    e.stopPropagation();
    toFront(PCS_ID); pcsDragStart(e, ln);
  }, true);
  addEventListener('click', (e) => { if (performance.now() - pcs.upAt < 400) { pcs.upAt = -1e9; e.stopPropagation(); e.preventDefault(); } }, true);
  world.addEventListener('click', (e) => {
    const o = e.target.closest('[data-pcs-out],[data-pcs-back]');
    if (o) { pcsOut(o.dataset.pcsOut ?? o.dataset.pcsBack, o.dataset.pcsOut != null); return; }
    const t = e.target.closest('.pcs-tab');
    if (t) { // Tasks, Meetings, Asleep: one at a time, a second click folds it (same keys as the tabs and the drawer of a card)
      const name = t.dataset.m, k = t.dataset.pcsTab, on = pcsTab(name) !== k;
      mhOpen.delete(name); meetOldOpen.delete('tab:' + name); meetOldOpen.delete('veille:' + name);
      if (on) { if (k === 'tasks') mhOpen.add(name); else meetOldOpen.add((k === 'meets' ? 'tab:' : 'veille:') + name); }
      pcsRedraw(); save(); return;
    }
    const ln = e.target.closest('.pcs-ln');
    if (ln && !e.target.closest('button,a,input')) pcsPick(ln.dataset.pc);
  });
  world.addEventListener('keydown', (e) => {
    const ln = e.target.closest?.('.pcs-ln'), up = e.key === 'ArrowUp', down = e.key === 'ArrowDown';
    if (!ln || e.ctrlKey || e.metaKey || e.shiftKey || e.target.closest('input')) return;
    const grab = !!e.target.closest('.pcs-grab'), rows = [...pcs.list.children], i = rows.indexOf(ln);
    if ((up || down) && !isPhone() && (grab || (e.target === ln && e.altKey))) { // moves the PC; the focus follows it
      const at = e.target;
      pcsPut(ln.dataset.pc, i + (up ? -1 : 1)); at.focus({ preventScroll: true }); ln.scrollIntoView({ block: 'nearest' });
    } else if (e.target !== ln) return;
    else if (up || down) rows[i + (up ? -1 : 1)]?.focus();
    else if (e.key === 'Enter' || e.key === ' ') pcsPick(ln.dataset.pc);
    else return;
    e.preventDefault(); e.stopPropagation();
  });
}
