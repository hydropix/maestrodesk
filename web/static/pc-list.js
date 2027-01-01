'use strict';
/* MaestroDesk: card « Machines » (docs/machines-card.md): one row of fixed height per PC, in the order the user gave, and a
   pane for the chosen one (a second one when wide). Tasks never change its size, its place nor the order of its rows. A PC
   can leave it for a card of its own (m:<machine>, pc-cards.js) and come back, dropped on it (pcsBackDrag); its row stays. A row only informs: nothing in it has an action
   or a cursor of its own; tooltips give the details. Three gestures: click = choose the PC, drag = order, drag onto the floor = card of its own. On the phone: the list, then one panel per PC.
   Each row and each pane is written on its own (machPut), so that scroll, selection and a drag go on.
   Loaded after pc-cards.js and before app.js, whose names it uses at the call only. */

const PCS_ID = 'pcs', PCS_SIZE = [1000, 560], PCS_MIN = [380, 320], PCS_OWN = [580, 620]; // map px: card, smallest, card of one PC
const PCS_COLS = [900, 1500]; // width from which the pane goes beside the list, from which a second pane shows
// Kept in the layout (key `pcs`): order (PCs gone from the registry included: they come back to their place), sel and prev
// (panes), out (PCs in their own card). common: order of the desktop layout, read by the phone
const pcs = { order: [], sel: '', prev: '', out: new Set(), common: null, cols: 0, drag: null, upAt: -1e9, el: null, list: null, sum: null, live: null, rows: new Map(), panes: [], tabs: new Map() }; // tabs: PC -> tab of its pane, not kept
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
const pcsPc = (v) => (v == null ? '—' : i18n.t('ui.pourcent', Math.round(v)));
const pcsGo = (id) => { winFull(null); toFront(id); if (!isVisible(id)) centerOn(id); wave(id); };
const pcsN = (n, many, one) => (n ? (i18n.many(n) ? many : one) : '');
// « Detach » and « Put back »: a card, and an arrow that leaves it or comes back to it
const PCS_ICO = { out: '<path d="M12 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-6"/><path d="M15 3h6v6M21 3l-9 9"/>', back: '<path d="M12 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-6"/><path d="M18 12h-6V6M12 12l9-9"/>' };
const pcsIco = (k, m, cls = '') => {
  const t = k === 'out' ? i18n.t('ui.pcs_detacher') : i18n.t('ui.pcs_remettre'), tip = k === 'out' ? i18n.t('ui.pcs_detacher_aide') : i18n.t('ui.pcs_remettre_aide');
  return `<button type="button" class="pcs-ico ${cls}" data-pcs-${k}="${esc(m.name)}" title="${t}\n${tip}" aria-label="${t}, ${esc(m.place || m.name)}"><svg viewBox="0 0 24 24" aria-hidden="true">${PCS_ICO[k]}</svg></button>`;
};
const pcsBackHtml = (m) => pcsIco('back', m, 'pcs-back');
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
// full = panel of the phone: all of them, with their buttons. 'act' = pane: only those with a button, nothing without one. Row: text
// only, the first one and how many more (all on hover); a line of a module that can be clicked in the pane (a shutdown under way) comes first
function pcsNotice(m, f, full, calm) {
  const all = [...f.P.act.filter((a) => a.k === 'blk').map((a) => ({ c: 'bk', t: `${i18n.t('ui.a_toi')} : ${a.a}`, btn: blkDoneBtn(a.id, a.a) })),
    ...cardNotes(m).map((n) => ({ c: n.tone === 'warn' ? 'al' : '', t: n.text, note: n })), ...f.badges.map((b) => ({ c: 'al', t: b.t, title: b.title }))];
  const it = full === 'act' ? all.filter((x) => x.btn || x.note?.btn) : all;
  if (!it.length && full === 'act') return '';
  if (!it.length) return `<div class="pcs-av"><span>${calm}</span></div>`;
  if (!full) {
    const top = it.find((x) => x.note?.btn) || it[0];
    return `<div class="pcs-av ${top.c}" title="${esc(it.map((x) => x.t + (x.title ? '\n' + x.title : '')).join('\n'))}"><span>${esc(top.t)}</span>${it.length > 1 ? `<b>+${it.length - 1}</b>` : ''}</div>`;
  }
  return `<div class="pcs-av">${it.map((x) => (x.note?.btn ? `<button type="button" class="m-note ${esc(x.note.tone)}" data-card-note="${esc(x.note.key)}" data-machine="${esc(m.name)}">${esc(x.t)}</button>`
    : `<span class="${x.c}" title="${esc(x.title || x.t)}">${esc(x.t)}</span>${x.btn || ''}`)).join('')}</div>`;
}
// Small gauges of a row; `text`: the same in words (phone), with the details in the panel of a PC. On hover, what they do not
// show: the pane does not repeat them. data-tm: a tooltip that changes does not rewrite the row
function pcsMini(R) {
  if (!R) return '<div class="pcs-mini"></div>';
  const stale = R.offline || R.age > 180, old = stale ? i18n.t('ui.dernier_releve', ago(R.age)) : '';
  const one = (k, v, bar, lv, tip) => `<div class="${lv}" data-tm title="${esc([...tip, old].filter(Boolean).join('\n'))}">${k}<b>${v}</b>${meter(bar, 0, lv)}</div>`;
  const free = (d) => i18n.t('ui.0_1_libres', d.id, go(d.free));
  return `<div class="pcs-mini${stale ? ' stale' : ''}">${one('CPU', pcsPc(R.cpu.v), R.cpu.v, R.cpu.lvl, [`CPU ${pcsPc(R.cpu.v)}`, i18n.t('ui.pic_sur_30_min', Math.round(R.cpu.peak))])}` +
    `${one(i18n.t('ui.pcs_mem'), pcsPc(R.ram.v), R.ram.v, R.ram.lvl, [`${i18n.t('ui.memoire_2')} ${R.ram.txt}`, R.ram.tip])}` +
    `${R.gpu ? one('VRAM', pcsPc(R.gpu.vram), R.gpu.vram, R.gpu.lvl, [`VRAM ${R.gpu.txt}`, i18n.t('ui.calcul_pic_c_barre_memoire_video', R.gpu.name, pcsPc(R.gpu.v), pcsPc(R.gpu.peak), R.gpu.temp ?? '?')]) : '<div></div>'}` +
    `${R.disk ? one(i18n.t('ui.disque'), go(R.disk.free), R.disk.pc, R.disk.lvl, [free(R.disk), R.disk.others.length ? i18n.t('ui.autres_0', R.disk.others.map(free).join(', ')) : '']) : ''}</div>`;
}
function pcsText(R, long) {
  if (!R) return `<div class="pcs-tx">${i18n.t('ui.ressources_premier_releve_dans_la_minute')}</div>`;
  const one = (k, v, lv, more) => `${k} <b class="${lv}">${v}</b>${long && more ? ` (${esc(more)})` : ''}`;
  return `<div class="pcs-tx">${[one('CPU', pcsPc(R.cpu.v), R.cpu.lvl, i18n.t('ui.pic_0', pcsPc(R.cpu.peak))), one(i18n.t('ui.pcs_mem_c1'), pcsPc(R.ram.v), R.ram.lvl, R.ram.txt),
    long && R.gpu ? one('GPU', pcsPc(R.gpu.v), '', R.gpu.temp ? `${R.gpu.temp} °C` : '') : '', R.gpu ? one('VRAM', pcsPc(R.gpu.vram), R.gpu.lvl, R.gpu.txt) : '',
    R.disk ? one(i18n.t('ui.pcs_disque_c1'), go(R.disk.free), R.disk.lvl, i18n.t('ui.libres_sur', R.disk.id)) : ''].filter(Boolean).join(', ')}</div>`;
}
function pcsRowHtml(m, f) {
  const ph = isPhone(), P = f.P, first = pcsActs(P)[0], nm = esc(m.place || m.name), dial = dialHtml(f.Q, m.running, null, 'sm');
  const notice = pcsNotice(m, f, false, first ? esc(first.t) : f.lastTxt);
  if (ph) return `<div class="pcs-hd">${dial}<div class="pcs-id"><div class="pcs-l1"><span class="eng">${nm}</span>${pcsLed(f)}<span class="st">${pcsState(f)}</span></div>` +
    `${P.act.length ? `<div class="pcs-cn">${pcsCounts(P)}</div>` : ''}${notice}</div></div>${pcsText(f.R)}`;
  return `<span class="pcs-grab" aria-hidden="true"><i></i></span>${dial}` +
    `<div class="pcs-id"><div class="pcs-l1"><span class="eng">${nm}</span>${pcsLed(f)}${pcs.out.has(m.name) ? `<svg class="pcs-mark" viewBox="0 0 24 24" role="img" aria-label="${i18n.t('ui.pcs_a_part')}">${PCS_ICO.out}</svg>` : ''}</div><div class="pcs-cn"><span>${P.act.length ? pcsCounts(P) : pcsState(f)}</span></div>${notice}</div>${pcsMini(f.R)}`;
}
const pcsTile = (p, done) => {
  const run = p.k === 'blk' || p.k === 'run' || p.k === 'meet';
  const sub = p.k === 'meet' ? esc(p.pj || projShort(p.n)) + (p.st ? ' · ' + esc(p.st) : '') : esc(projShort(p.n)) + (run ? '' : ' · ' + p.w);
  return `<div class="pcs-t ${p.k}" role="button" tabindex="0"${goAttr(p)}>${p.k === 'meet' ? meetMark(p) : `<span class="led ${ledOf(p)}"></span>`}<span class="ti">${esc(p.t || projShort(p.n))}</span>` +
    `<span class="su"><span>${sub}</span>${run ? (p.d ? `<b>${tm(p.d)}</b>` : '') : p.a ? `<b>${tm(esc(p.a))}</b>` : ''}</span>${done ? blkDoneBtn(p.id, p.a) : ''}</div>`;
};
const pcsTab = (name) => pcs.tabs.get(name) || 'tasks'; // one tab is always open; Tasks each time a PC comes to its pane
// Head of a PC. In the card, its row is always in the list next to the pane: its name, its commands and its quotas (share and reset of
// each window). On the phone the list is on another screen: all of it
function paneHead(m, f, ph) {
  const { P } = f, off = f.off && P.act.length; // off with a meeting open: the row counts the meeting
  if (ph) return `<div class="pcs-hd">${machDial(m, f, 'sm')}<div class="pcs-id"><div class="pcs-l1">${machName(m)}${pcsLed(f)}<span class="st">${pcsState(f)}</span>${stateActsHtml(m)}</div>
      ${pcsNotice(m, f, true, P.act.length ? pcsCounts(P) : f.lastTxt)}</div></div>`;
  return `<div class="pcs-hd"><div class="pcs-id"><div class="pcs-l1">${machName(m)}<span class="st">${off ? pcsState(f) : ''}</span>${pcsIco('out', m)}${stateActsHtml(m)}</div>
      ${machChips(m, f, true)}</div></div>`;
}
// Pane of a PC in the card, and its panel on the phone
function paneHtml(m) {
  const f = machFacts(m), { P, Q } = f, ph = isPhone(), nm = esc(m.name), tab = pcsTab(m.name) === 'idle' && !P.idle.length ? 'tasks' : pcsTab(m.name);
  const tasks = machineTasks(m.name), live = tasks.filter((t) => !archived(t)).length;
  const meets = (D?.meetings || []).filter((x) => x.machine === m.name && !meetLive(x)).length;
  const btn = (k, label, n, extra = '') => `<button type="button" class="pcs-tab" role="tab" data-pcs-tab="${k}" data-m="${nm}" aria-selected="${tab === k}">${label} <b>${n}</b>${extra}</button>`;
  const quota = (w) => `<b>${i18n.t('ui.pourcent', w.pc)}</b> ${w.fresh ? i18n.t('ui.repartie') : '↻ ' + resetAt(w.reset)}`;
  const first = P.act.find((a) => a.k === 'blk'); // its « Done » is on the line of the notices
  const list = tab === 'tasks' ? mhistHtml(m, false, new Set([...P.act, ...P.recent].map((p) => p.id))) : tab === 'meets' ? meetsHtml(m, false)
    : tab === 'idle' ? `<div class="drawer-list m-tabp" role="tabpanel">${P.idle.map((n) => `<button type="button" class="dchip" data-project="${esc(n)}" title="${i18n.t('ui.ecrire_au_producer_au_sujet_de', esc(n))}"><span class="led"></span><span>${esc(projShort(n))}</span></button>`).join('')}</div>` : '';
  return `<div class="machine pcs-m${f.off ? ' is-off' : ''}${P.ask || P.blk ? ' c-ask' : ''}" style="${phase()}">
    ${paneHead(m, f, ph)}
    ${ph ? `${pcsText(f.R, true)}<div class="pcs-tx" data-tm title="${esc((i18n.t('ui.compte') + ' ') + (m.account || m.name) + Q.seen)}">${Q.five ? i18n.t('ui.pcs_quota', quota(Q.five)) + (Q.week ? ', ' + i18n.t('ui.pcs_semaine', quota(Q.week)) : '') : i18n.t('ui.quota_releve_a_la_prochaine_tache')}</div>` : ''}
    <div class="pcs-body" data-scroll>${ph ? '' : pcsNotice(m, f, 'act')}<div class="pcs-wells">${pcsActs(P).map((p) => pcsTile(p, p.k === 'blk' && p !== first)).join('')}${P.recent.map((p) => pcsTile(p)).join('')}</div>${list}</div>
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
    `<div class="dev pcs-b"><div class="pcs-li" data-scroll></div></div><div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div><div class="pcs-live" role="status"></div>`;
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
  if (!ph) for (const name of pcs.tabs.keys()) if (!shown.includes(name)) pcs.tabs.delete(name); // back in a pane: Tasks again
  if (!pcs.drag?.moved) { // a row being dragged: rows come, go and move once it is dropped
    for (const [name, el] of pcs.rows) if (!F.has(name)) { el.remove(); pcs.rows.delete(name); dirty = true; }
    list.forEach((m, i) => {
      let el = pcs.rows.get(m.name);
      if (!el) {
        el = Object.assign(document.createElement('div'), { tabIndex: 0 });
        el.dataset.pc = m.name; el.setAttribute('role', 'group'); el.setAttribute('aria-keyshortcuts', 'Alt+ArrowUp Alt+ArrowDown'); el.setAttribute('aria-description', i18n.t('ui.pcs_ordre'));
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
  if (isPhone()) { if (pcs.tabs.delete(name)) pcsRedraw(); phOpen('m:' + name); return; }
  if (pcs.out.has(name)) { pcsGo('m:' + name); return; }
  if (pcs.panes.some((p) => p.dataset.pcPane === name)) return;
  pcs.prev = pcs.sel; pcs.sel = name;
  pcsRedraw(); save();
}
// Own card of a PC: at the place it had last (old layouts: the card it had before « Machines ») if nothing is there now, else at
// a free one. Checked at the click only: a card the user then moves over another window stays there after a reload.
// `at`: dropped there by hand (map coordinates), kept as it is and the view does not move
function pcsOut(name, on, at) {
  if (on) {
    const id = 'm:' + name;
    if (at) pos[id] = at;
    else if (pos[id] && !objs.has(id) && !pcsFree(pos[id], ...(sizes[id] || PCS_OWN), pcsTaken())) pos[id] = pcsOwnPlace(id);
    pcs.out.add(name);
  } else { pcs.out.delete(name); if (pcs.sel !== name) { pcs.prev = pcs.sel; pcs.sel = name; } }
  pcsRedraw(); save();
  if (on) { if (at) toFront('m:' + name); else pcsGo('m:' + name); objs.get('m:' + name)?.querySelector('.pcs-back')?.focus({ preventScroll: true }); } else pcs.rows.get(name)?.focus({ preventScroll: true });
}

// ---------- drag of a row ----------
// Mouse: the row anywhere; finger, stylus: its handle. The rows only slide (transform) until the drop.
// Where the pointer is says what the drop does: 'list' (over the card) = order, 'floor' = card of its own, drawn there at its
// size, 'none' (another window, a bar, outside the page, a PC already detached) = nothing
function pcsZone(x, y, name) {
  const t = document.elementFromPoint(x, y);
  if (t && pcs.el.contains(t)) return 'list';
  return t && vp.contains(t) && rcOnFloor(t) && !pcs.out.has(name) ? 'floor' : 'none';
}
function pcsDragStart(e, ln) {
  const rows = [...pcs.list.children], r = rows.map((el) => ({ el, y: el.offsetTop + el.offsetHeight / 2 }));
  const d = pcs.drag = { name: ln.dataset.pc, ln, id: e.pointerId, x: e.clientX, y: e.clientY, sc: pcs.list.scrollTop, r, from: rows.indexOf(ln), to: rows.indexOf(ln), step: ln.offsetHeight + (rows[1] ? rows[1].offsetTop - rows[0].offsetTop - rows[0].offsetHeight : 0), moved: false, zone: 'list', at: null, ghost: null };
  const zone = (z) => { d.zone = z; pcs.el.classList.toggle('to-floor', z === 'floor'); pcs.el.classList.toggle('to-none', z === 'none'); };
  // Outline of the card to come: held by its top, as far from its left edge as the row is
  const floor = (ev) => {
    const [w, h] = sizes['m:' + d.name] || PCS_OWN, [x, y] = worldAt(ev.clientX, ev.clientY), r = ln.getBoundingClientRect();
    d.at = [x - clamp((d.x - r.left) / V.z, 0, w - 20), y - 28].map((v) => Math.round(v / 20) * 20);
    if (!d.ghost) {
      d.ghost = Object.assign(document.createElement('div'), { className: 'pcs-ghost' });
      d.ghost.innerHTML = `<span class="eng">${esc(placeOf(d.name))}</span><span>${i18n.t('ui.pcs_detacher_ici')}</span>`;
      world.appendChild(d.ghost);
    }
    Object.assign(d.ghost.style, { left: d.at[0] + 'px', top: d.at[1] + 'px', width: w + 'px', height: h + 'px' });
  };
  const end = (drop) => {
    removeEventListener('pointermove', move, true); removeEventListener('pointerup', up, true); removeEventListener('pointercancel', stop, true); removeEventListener('keydown', key, true);
    pcs.drag = null;
    if (!d.moved) return;
    pcs.upAt = performance.now(); // the click that follows chooses nothing
    pcs.el.classList.remove('sorting', 'to-floor', 'to-none');
    d.ghost?.remove();
    for (const x of d.r) x.el.style.transform = '';
    d.ln.classList.remove('lift');
    if (drop && d.zone === 'floor' && D.machines.some((m) => m.name === d.name)) pcsOut(d.name, true, d.at);
    else if (!drop || d.zone !== 'list' || !pcsPut(d.name, d.to)) pcsRedraw();
  };
  const move = (ev) => {
    if (ev.pointerId !== d.id) return;
    if (!d.moved) {
      if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) < 4) return;
      d.moved = true; ln.classList.add('lift'); pcs.el.classList.add('sorting');
      try { ln.setPointerCapture(d.id); } catch (err) { /* already released */ }
    }
    ev.preventDefault();
    zone(pcsZone(ev.clientX, ev.clientY, d.name));
    if (d.zone === 'floor') floor(ev); else { d.ghost?.remove(); d.ghost = null; }
    if (d.zone !== 'list') { d.to = d.from; for (const x of d.r) x.el.style.transform = ''; return; } // its row stays where it is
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

// ---------- a card put back by dropping it on « Machines » ----------
// The move itself is the one of every window (app.js, mode 'move'; s = its `start`). The pointer decides, not the card: « Machines »
// must be what is under it, the held card aside; another window in front, a bar or an overlap alone do nothing. Shown: the
// place it goes back to (its row) and « Machines » outlined. Escape, a second finger: the card where it was taken
function pcsBackDrag(s, pid) {
  const el = objs.get(s.id), name = s.id.slice(2);
  let ghost = null;
  const clear = () => { ghost?.remove(); ghost = null; pcs.el.classList.remove('to-back'); el.classList.remove('to-pcs'); };
  const off = () => { removeEventListener('keydown', key, true); removeEventListener('pointerdown', other, true); clear(); };
  // The place it had is kept in the layout, as with the button: « Detach » finds it again
  const cancel = () => { off(); mode = null; pos[s.id] = [s.ox, s.oy]; if (objs.has(s.id)) placeObj(s.id); el.classList.remove('lift', 'to-box'); drawMini(); save(); };
  const key = (ev) => { if (ev.key === 'Escape' && s.moved) { ev.preventDefault(); ev.stopPropagation(); cancel(); } };
  const other = (ev) => { if (ev.pointerId !== pid) cancel(); };
  addEventListener('keydown', key, true); addEventListener('pointerdown', other, true);
  return {
    over(x, y) {
      const t = document.elementsFromPoint(x, y).find((n) => !el.contains(n)), ln = pcs.rows.get(name);
      if (!t || !ln || !pcs.el.contains(t)) { clear(); return; }
      if (!ghost) {
        ghost = Object.assign(document.createElement('div'), { className: 'pcs-ghost row' });
        ghost.innerHTML = `<span class="eng">${esc(placeOf(name))}</span><span>${i18n.t('ui.pcs_remettre_ici')}</span>`;
        world.appendChild(ghost);
        pcs.el.classList.add('to-back'); el.classList.add('to-pcs');
        const a = ln.getBoundingClientRect(), b = pcs.list.getBoundingClientRect(); // its row brought into the view of the list
        pcs.list.scrollTop += (a.top < b.top ? a.top - b.top : a.bottom > b.bottom ? a.bottom - b.bottom : 0) / V.z;
      }
      const c = pcs.el.getBoundingClientRect(), r = ln.getBoundingClientRect();
      Object.assign(ghost.style, { left: pos[PCS_ID][0] + (r.left - c.left) / V.z + 'px', top: pos[PCS_ID][1] + (r.top - c.top) / V.z + 'px', width: r.width / V.z + 'px', height: r.height / V.z + 'px' });
    },
    end(drop) { // -> true: nothing left to do for the move
      const on = !!ghost;
      if (on) cancel(); else off();
      if (on && drop) pcsOut(name, false);
      return on;
    },
  };
}

function pcsInit() {
  // Before the move of a card (capture)
  vp.addEventListener('pointerdown', (e) => {
    const ln = e.target.closest('.pcs-ln'); if (!ln || e.button !== 0 || isPhone() || fullId || pcs.drag) return;
    const grab = e.target.closest('.pcs-grab');
    if (!grab && e.pointerType !== 'mouse') return;
    e.stopPropagation();
    toFront(PCS_ID); pcsDragStart(e, ln);
  }, true);
  addEventListener('click', (e) => { if (performance.now() - pcs.upAt < 400) { pcs.upAt = -1e9; e.stopPropagation(); e.preventDefault(); } }, true);
  world.addEventListener('click', (e) => {
    const o = e.target.closest('[data-pcs-out],[data-pcs-back]');
    if (o) { pcsOut(o.dataset.pcsOut ?? o.dataset.pcsBack, o.dataset.pcsOut != null); return; }
    const t = e.target.closest('.pcs-tab');
    if (t) { // Tasks, Meetings, Asleep: one at a time, one always open
      if (pcsTab(t.dataset.m) !== t.dataset.pcsTab) { pcs.tabs.set(t.dataset.m, t.dataset.pcsTab); pcsRedraw(); }
      return;
    }
    const ln = e.target.closest('.pcs-ln');
    if (ln) pcsPick(ln.dataset.pc);
  });
  world.addEventListener('keydown', (e) => {
    const ln = e.target.closest?.('.pcs-ln'), up = e.key === 'ArrowUp', down = e.key === 'ArrowDown';
    if (e.target !== ln || !ln || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const rows = [...pcs.list.children], i = rows.indexOf(ln);
    if ((up || down) && !isPhone() && e.altKey) { // moves the PC; the focus follows it
      pcsPut(ln.dataset.pc, i + (up ? -1 : 1)); ln.focus({ preventScroll: true }); ln.scrollIntoView({ block: 'nearest' });
    } else if (up || down) rows[i + (up ? -1 : 1)]?.focus();
    else if (e.key === 'Enter' || e.key === ' ') pcsPick(ln.dataset.pc);
    else return;
    e.preventDefault(); e.stopPropagation();
  });
}
