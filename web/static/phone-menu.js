'use strict';
/* Maestro — phone: menu (dashboard), "To read" / History, open documents, boxes (docs/phone.md).
   Loaded before app.js, whose names it uses at the call only; the panels and their stack stay in app.js (phone). */

// ---------- finished reports: to read, then archived ----------
// To read = finished, not opened here (tasksRead), for READ_AFTER at most; a failure stays until it is opened. A failure can
// leave the tasks that /api/state sends: the unread ones are kept in the phone layout (`inbox`), with what a row shows.
const PH_KO_MAX = 100;
const phIn = { since: 0, ko: [] }; // since (s, clock of the desk): a failure that ended before it and is not in ko is archived
const phNow = () => (typeof D?.now === 'number' ? D.now : Date.now() / 1000);
const phKo = (t) => t.state === 'failed' || t.state === 'interrupted';
const phOver = (t) => t.state === 'done' || phKo(t);
const phEnd = (t) => t.end ?? phNow() - (t.ended_ago || 0);
// Every task the phone knows, one row each: recent ones, older ones per PC, failures kept
function phTasks() {
  const by = new Map();
  for (const t of [...(D?.tasks || []), ...(D?.older || []), ...phIn.ko]) if (!by.has(t.id)) by.set(t.id, t);
  return [...by.values()];
}
const phUnread = (t) => phOver(t) && !tasksRead.has(t.id)
  && (phNow() - phEnd(t) <= READ_AFTER || (phKo(t) && phIn.ko.some((x) => x.id === t.id)));
const phUnreads = () => phTasks().filter(phUnread).sort((a, b) => phEnd(b) - phEnd(a));
// At each reading, phone layout only: failures not seen yet are kept, those opened or finally finished are dropped.
// First time (new since): what is older than READ_AFTER is archived, failures included.
function phInTick() {
  const old = phNow() - READ_AFTER, first = !phIn.since, rows = new Map([...(D.tasks || []), ...(D.older || [])].map((t) => [t.id, t]));
  if (first) phIn.since = old;
  const kept = phIn.ko.filter((x) => !tasksRead.has(x.id) && phKo(rows.get(x.id) || x)), have = new Set(kept.map((x) => x.id));
  const add = [...rows.values()].filter((t) => phKo(t) && !tasksRead.has(t.id) && !have.has(t.id) && phEnd(t) > phIn.since)
    .map((t) => ({ id: t.id, title: taskTitle(t), project: t.project, machine: t.machine, state: t.state, cause: t.cause || '', end: Math.round(phEnd(t)) }));
  const moved = add.length > 0 || kept.length !== phIn.ko.length;
  if (moved) phIn.ko = [...kept, ...add].sort((a, b) => a.end - b.end).slice(-PH_KO_MAX);
  phIn.since = Math.max(phIn.since, old); // goes out with the next save
  if (moved || (first && BOOT.source === 'server')) save();
}
// Reports that have just ended (autoReports, phone layout): banner only, no window
function phArrived(tasks) {
  for (const t of tasks) if (phUnread(t)) phNotify('r:' + t.id);
  save();
}
// Before the windows are restored: a report is no longer kept open on the phone. First time: also the reports of the automatic
// box. Nothing is marked read here: they are to read, or archived by their age.
function phReportsOut() {
  if (BOOT.cls !== 'phone') return;
  const v = saved.inbox, first = !Number.isFinite(v?.since);
  if (!first) { phIn.since = v.since; phIn.ko = (Array.isArray(v.ko) ? v.ko : []).filter((x) => x && typeof x.id === 'string' && Number.isFinite(x.end)); }
  const out = Object.entries(wins).filter(([, w]) => (w?.type === 'report' ? !w.pin && (first || !w.unseen) : first && w?.type === 'pile')).map(([id]) => id);
  for (const id of out) { delete wins[id]; delete pos[id]; }
  order = order.filter((o) => !out.includes(o));
  const b = first && wins[BOX_ID];
  if (b?.items) { b.items = b.items.filter((it) => it.k !== 'report'); if (!b.items.length) { delete wins[BOX_ID]; delete pos[BOX_ID]; } }
  if (first && BOOT.source === 'server') layMigrated = true;
}
// A report opened by hand closes when its panel is left; kept: pinned, or shown by the Producer and not opened yet
function phReportsLeft() {
  if (BOOT.cls !== 'phone') return;
  const out = Object.keys(wins).filter((id) => wins[id].type === 'report' && objs.has(id) && id !== peekId && !wins[id].pin && !wins[id].unseen && !phStack.includes(id));
  for (const id of out) closeWin(id, true);
  if (out.length) save();
}

// ---------- rows ----------
const phWhen = (s) => (phNow() - s < READ_AFTER || new Date(s * 1000).toDateString() === new Date().toDateString() ? hhmm(new Date(s * 1000).toISOString()) : dayMonth(s * 1000));
const phRow = (attr, title, sub, when, tag = '', cls = '', why = '') => `<button type="button" class="ph-line${cls}" ${attr}><span class="ph-line-t"><b>${esc(title)}</b>` +
  `${why}<small>${tag}${esc(sub)}</small></span><span class="ph-line-h">${when}</span></button>`;
const phKoLbl = (t) => (t.state === 'failed' ? i18n.t('ui.echec_2') : i18n.t('ui.interrompue_c1'));
const phTag = (label, sub, cls) => `<em class="${cls}">${esc(label)}</em>${sub ? ' · ' : ''}`;
const phSec = (title, rows, none, act = '') => `<div class="ph-sec"><h3>${esc(title)}${rows.length ? ` <span>${rows.length}</span>` : ''}</h3>${act}</div>` +
  (rows.length ? `<div class="ph-lines">${rows.join('')}</div>` : `<div class="ph-none">${esc(none)}</div>`);
function phTaskRow(t) {
  const ko = phKo(t), k = stateKey(t), why = whyHtml(t.cause || waitNote(t)), attr = phUnread(t) ? `data-ph-rep="${esc(t.id)}"` : `data-open-task="${esc(t.id)}"`;
  const tag = ko ? phTag(phKoLbl(t), t.project, 'ko')
    : k === 'done' || k === 'running' || why ? '' : phTag((STATES[k] || STATES.running)[0].toLowerCase(), t.project, k === 'blocked' || k === 'needs_input' ? 'sig' : '');
  return phRow(attr, taskTitle(t), t.project || '', phOver(t) || t.end || t.ended_ago != null ? phWhen(phEnd(t)) : tm(esc(dur(t.duration || 0))), tag, '', why);
}

// ---------- "To read" / History (window `hist`, phone rendering) ----------
let phHistAt = 'hist'; // way in: 'unread', 'run' (its section first) or 'hist'
const phHistTitle = () => (phHistAt === 'unread' ? i18n.t('ui.ph_a_lire') : phHistAt === 'run' ? i18n.t('ui.en_cours_5') : i18n.t('ui.historique'));
const phRunning = (t) => t.state === 'running' || t.state === 'queued';
function phHistHtml() {
  const all = phTasks(), un = phUnreads(), ids = new Set(un.map((t) => t.id)), run = all.filter(phRunning);
  const ask = all.filter((t) => t.state === 'needs_input' && !t.answered), arch = all.filter((t) => !ids.has(t.id) && !run.includes(t) && !ask.includes(t));
  const read = phSec(i18n.t('ui.ph_a_lire'), un.map(phTaskRow), i18n.t('ui.ph_rien_a_lire'),
    un.length ? `<button type="button" class="key" data-ph-read>${i18n.t('ui.ph_tout_lu')}</button>` : '');
  const now = phSec(i18n.t('ui.en_cours_5'), run.map(phTaskRow), i18n.t('ui.ph_rien_en_cours'));
  return (phHistAt === 'run' ? now + read : read + now) + (ask.length ? phSec(i18n.t('ui.questions'), ask.map(phTaskRow), '') : '') +
    (arch.length ? `<details class="hist-arch ph-arch"${wins[HIST_ID]?.arch !== false ? ' open' : ''}><summary>${i18n.t('ui.archives')} <span>${arch.length}</span></summary><div class="ph-lines">${arch.map(phTaskRow).join('')}</div></details>` : '');
}
function phHistOpen(at) {
  phHistAt = at; hist.sig = '';
  openHistWin();
  renderHist();
  const b = hist.el?.querySelector('.hist-body'); if (b) b.scrollTop = 0;
}
function phReadAll() {
  const un = phUnreads(); if (!un.length) return;
  for (const t of un) markRead(t.id, true);
  phIn.ko = [];
  save(); renderHist(); phRender();
  toast(i18n.many(un.length) ? i18n.t('ui.ph_n_lus', un.length) : i18n.t('ui.ph_un_lu', un.length));
}

// ---------- panels "Open documents" and "Boxes" ----------
const PH_DOCS = 'ph-docs', PH_BOXES = 'ph-boxes', PH_LISTS = new Set([PH_DOCS, PH_BOXES]);
const phList = { el: null, id: '', html: '' };
// Windows left open that are contents: no tool window, no box, no "To decide"
function phDocs() {
  const tool = new Set([MEM_ID, HIST_ID, TALKS_ID, AF_ID, UPD_ID, PIS_ID]), kept = (k) => !k || !(k.tool || k.docs === false);
  return Object.entries(wins).filter(([id, w]) => objs.has(id) && kept(WIN_KINDS[w.type]) && !tool.has(id) && !MOD.tools.has(id) && !['decision', 'decide', 'mbox', 'box'].includes(w.type));
}
function phDocsHtml() {
  const by = { task: [], file: [], more: [] }, rows = new Map(phTasks().map((t) => [t.id, t]));
  for (const [id, w] of phDocs()) {
    const t = rows.get(w.task), kind = w.type === 'task' || w.type === 'report' ? 'task' : !w.type || w.type === 'gal' ? 'file' : 'more';
    const day = /(\d{4}-\d\d-\d\d)/.exec(w.rel || '')?.[1]; // attachment: its folder is its day
    const at = w.at || (t ? (phOver(t) ? phEnd(t) : phNow() - (t.age || 0)) : day ? Date.parse(day + 'T12:00') / 1000 : 0);
    const sub = w.type === 'gal' ? (w.files || []).map((f) => f.name).join(', ') : t ? t.project : w.rel ? relLbl(w) : w.machine ? machShort(w.machine) : kind === 'more' ? phTitle(id) : '';
    by[kind].push([at, phRow(`data-ph="${esc(id)}"`, phTitle(id, true) || t?.title || '', sub, at ? phWhen(at) : '',
      kind === 'task' && t && phKo(t) ? phTag(phKoLbl(t), sub, 'ko') : '', w.unseen ? ' unseen' : '')]);
  }
  const rowsOf = (k) => by[k].sort((a, b) => b[0] - a[0]).map((x) => x[1]);
  return phSec(i18n.t('ui.ph_taches_ouvertes'), rowsOf('task'), i18n.t('ui.ph_aucune_tache')) + phSec(i18n.t('ui.fichiers'), rowsOf('file'), i18n.t('ui.ph_aucun_fichier')) +
    (by.more.length ? phSec(i18n.t('ui.autres'), rowsOf('more'), '') : '');
}
const phItem = (act, ico, label, sub, n, cls = '', extra = '') => `<button type="button" class="ph-it${extra}" data-ph="${esc(act)}">${ico}<span>${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ''}</span></button>`;
// Element of the panel, written again only when its rows change
function phListEl(id) {
  phList.el ??= Object.assign(document.createElement('div'), { className: 'ph-list' });
  const html = id === PH_DOCS ? phDocsHtml() : phBoxesHtml(phItem) + phItem('box-new', BOX_NEW_ICO, i18n.t('html.nouvelle_boite'), '', 0, '', ' ph-new');
  if (phList.id !== id || phList.html !== html) { phList.el.innerHTML = html; phList.id = id; phList.html = html; }
  return phList.el;
}

// ---------- menu ----------
// Tiles of the menu: those given [place, html], and those of the tools of WIN_KINDS, by place
function phTiles(rows, tile) {
  const own = Object.values(WIN_KINDS).filter((k) => k.tile && (!k.tile.show || k.tile.show()))
    .map((k) => [k.tile.at, tile(k.id, k.icon, k.title, k.tile.sub?.(), k.tile.n?.(), k.tile.tip?.())]);
  return [...rows, ...own].sort((a, b) => a[0] - b[0]).map((r) => r[1]).join('');
}
function phMenuHtml() {
  const run = phTasks().filter(phRunning).length, busy = (D?.machines || []).filter((m) => m.running).length, talks = Array.isArray(D?.talks) ? D.talks : null;
  const docs = phDocs().length, Q = D ? quotaParts(D.maestro_quota, i18n.t('ui.du_producer')) : {};
  const pct = (label, p) => `${label} <b${p > CRIT ? ' class="crit"' : ''}>${p} %</b>`;
  const quota = Q.five ? pct('5 h', Q.p5) + (Q.week ? ' · ' + pct(i18n.t('ui.ph_7j'), Q.p7) : '') : i18n.t('ui.pas_encore_releve');
  const count = (act, n, label, cls = '') => `<button type="button" class="ph-count${n ? cls : ' zero'}" data-ph="${act}"><b>${n}</b><span>${esc(label)}</span></button>`;
  const tile = (act, icon, label, sub = '', n = 0, tip = '') => `<button type="button" class="ph-tile" data-ph="${esc(act)}"${tip ? ` title="${esc(tip)}"` : ''}>${phSvg(icon, 24)}<b>${esc(label).replace(/\S+-\S+/g, '<span>$&</span>')}</b>` +
    `${sub ? `<small>${esc(sub)}</small>` : ''}${n ? `<span class="ph-n v">${n}</span>` : ''}</button>`;
  const light = document.documentElement.getAttribute('data-theme') === 'light', on = pushBtn.classList.contains('on');
  return phHead(i18n.t('html.menu')) + (D ? `<div class="ph-quota">${i18n.t('ui.ph_quota', quota)}</div>` : '') +
    `<div class="ph-counts">${count('questions', D ? pendCounts().n : 0, i18n.t('html.a_decider'), ' sig')}${count(AF_ID, D ? todoItems().length : 0, i18n.t('ui.af_a_faire'))}` +
      `${count('run', run, i18n.t('ui.en_cours_5'))}${count('unread', phUnreads().length, i18n.t('ui.ph_a_lire'))}</div>` +
    '<div class="ph-tiles">' + phTiles([
    [10, tile('pc', 'pc', 'PC', busy ? i18n.t('ui.ph_au_travail', busy) : '')],
    [20, tile(HIST_ID, 'hist', i18n.t('ui.historique'), i18n.t('ui.ph_finies'))],
    [40, talks ? tile(TALKS_ID, 'talk', i18n.t('ui.discussions'), talks.some((t) => t.busy) ? i18n.t('ui.en_cours_4', talks.filter((t) => t.busy).length) : '') : ''],
    [50, tile(MEM_ID, 'mem', i18n.t('ui.memoire_2'))],
    [60, tile(PH_DOCS, 'docs', i18n.t('ui.ph_documents'), docs ? (i18n.many(docs) ? i18n.t('ui.ph_n_ouverts', docs) : i18n.t('ui.ph_n_ouvert', docs)) : '')],
    [70, D?.postits_rev != null ? tile(PIS_ID, 'note', i18n.t('ui.pi_liste')) + tile('pi-new', 'note_new', i18n.t('ui.pi_nouveau')) : ''],
    [80, tile(PH_BOXES, 'box', i18n.t('ui.boites_2'))],
    [90, MOD.menu.filter((m) => modShown(m, D)).map((m) => tile('mod:' + m.id, m.icon, m.label, '', 0, m.sub)).join('')],
    [100, updShown() ? tile(UPD_ID, 'upd', i18n.t('ui.maj_titre'), updCount(upd.data.behind), upd.data.behind) : '']], tile) + '</div>' + // only when a newer version is published
    `<div class="ph-row"><button type="button" class="key" data-ph="theme">${phSvg('theme', 18)}${light ? i18n.t('ui.theme_sombre') : i18n.t('ui.theme_clair')}</button>` +
      `<button type="button" class="key${on ? ' on' : ''}" id="push-mirror" data-ph="push">${phSvg('push', 18)}${on ? i18n.t('ui.notifications_oui') : i18n.t('ui.notifications_2')}</button></div>`;
}
// Way back: a panel opened from the menu returns to it (« ‹ Menu », the phone's back too); set by phOpen from phViaNext
let phVia = false, phViaNext = false;
const PH_MAKE = new Set(['pi-new', 'box-new']); // creations: back to the conversation
// Entry of the menu or of a panel (data-ph)
function phAct(a) {
  if (a === 'theme') { $('#theme-btn').click(); phMenuIn.innerHTML = phMenuSig = phMenuHtml(); return; }
  phMenuClose();
  if (a === 'push') { pushBtn.click(); return; }
  phViaNext = !PH_MAKE.has(a);
  const kind = Object.values(WIN_KINDS).find((k) => k.tool && k.id === a);
  try {
    if (a === 'unread' || a === 'run' || a === HIST_ID) phHistOpen(a);
    else if (a === MEM_ID) openMemWin();
    else if (a === AF_ID) openTodoWin();
    else if (a === UPD_ID) openUpdWin();
    else if (kind) kind.open();
    else if (a === TALKS_ID) openTalksWin();
    else if (a === PIS_ID) openPisWin();
    else if (a === 'pi-new') piNewAtView();
    else if (a === 'box-new') mbNewAtView();
    else if (a.startsWith('mod:')) MOD.menu.find((x) => 'mod:' + x.id === a)?.click();
    else if (a !== 'close') phOpen(a);
  } finally { phViaNext = false; }
}
// Touch in a panel: row of a list, report to read, "Mark all read"
function phListClick(e) {
  const b = e.target.closest('#ph-body [data-ph],#ph-body [data-ph-rep],#ph-body [data-ph-read]'); if (!b) return;
  if (b.dataset.ph) phAct(b.dataset.ph); else if (b.dataset.phRep) openReportWin(b.dataset.phRep); else phReadAll();
}
