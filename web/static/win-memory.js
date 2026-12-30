'use strict';
/* MaestroDesk: "Maestro Memory" and "History" windows of the desk. Loaded before app.js, whose names it uses at
   the call only; app.js calls memInit() to add the listeners. */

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
WIN_KINDS.mem = {
  id: MEM_ID, title: i18n.t('ui.memoire_2'), icon: 'mem', tool: true, stay: true, memo: true,
  open: () => openMemWin(), restore: () => openMemWin(true), wake: () => refreshMem(),
  close: () => { clearInterval(mem.timer); mem.el = null; mem.sig = ''; },
  tile: { at: 50 },
};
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
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.mem.icon)}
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

// "History" window: recent tasks (last 40 of /api/state), finished ones included;
// each row opens the task window. Archives: cancelled, answered questions, finished ones read
// on this device (task window or report open) or older than READ_AFTER.
const HIST_ID = 'hist', READ_AFTER = 12 * 3600;
const hist = { el: null, sig: '' };
WIN_KINDS.hist = {
  id: HIST_ID, title: i18n.t('ui.historique'), icon: 'hist', tool: true, stay: true, memo: true,
  open: () => phHistOpen(HIST_ID), restore: () => openHistWin(true),
  close: () => { hist.el = null; hist.sig = ''; },
  tile: { at: 20, sub: () => i18n.t('ui.ph_finies') }, panel: () => renderHist(), panelTitle: () => phHistTitle(),
};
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
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.hist.icon)}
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
  const phone = isPhone(); // its own rows: phone-menu.js
  const all = D.tasks, arch = all.filter(archived), live = all.filter((t) => !archived(t)), open = wins[HIST_ID]?.arch !== false;
  const run = all.filter((t) => t.state === 'running').length;
  const sub = all.length ? (i18n.many(all.length) ? i18n.t('ui.n_taches_recentes_c1', all.length) : i18n.t('ui.n_tache_recente_c1', all.length)) + (run ? (` ` + i18n.t('ui.en_cours_2', run)) : '') : i18n.t('ui.aucune_tache');
  const html = phone ? phHistHtml() : !all.length ? ('<div class="win-msg">' + i18n.t('ui.aucune_tache_pour_linstant') + '</div>') :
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

// Listeners of this file, added by app.js (same order as before among its own listeners)
function memInit() {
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
  $('#hist-btn').addEventListener('click', () => openHistWin());
}
