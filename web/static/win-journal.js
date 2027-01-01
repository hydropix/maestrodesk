'use strict';
/* MaestroDesk: "Journal" window of the desk (day summary). Loaded before app.js, whose names it uses at the call only;
   app.js calls jrInit() to set its icon and add the listeners. JR_ICO is in app.js. */

// ---------- Consolidated journal: "Day summary" ----------
// Tool window (button under "homelab", visible if D.journal): days on the left (mini-activity per 2 h slot),
// figures of the day, events grouped by project (or machine, or hour). Data: GET /api/journal?day=&q=
// (web/journal.py, computed on read from the traces, zero tokens). Filters kept in the layout (wins.jr).
const JR_ID = 'jr', JR_POLL = 60000, JR_SYS = new Set(['deploy', 'svc', 'health', 'hyg', 'quota', 'evt', 'desk']);
const JR_TYPES = [['all', i18n.t('ui.tout_c1')], ['task', i18n.t('ui.taches')], ['ask', i18n.t('ui.questions')], ['sys', i18n.t('ui.systeme')], ['talk', i18n.t('ui.messages')]];
const JR_GROUPS = [['p', i18n.t('ui.par_projet')], ['m', i18n.t('ui.par_machine')], ['h', i18n.t('ui.par_heure')]];
const JR_ST = { ok: i18n.t('ui.finie_c1'), err: i18n.t('ui.echec_2'), ask: i18n.t('ui.question_c1'), run: i18n.t('ui.en_cours_3'), cx: i18n.t('ui.annulee_2'), int: i18n.t('ui.interrompue_c1'), queued: i18n.t('ui.en_file'), warn: i18n.t('ui.attention_c1'), todo: i18n.t('ui.promis_c1') };
const jr = { el: null, data: null, err: '', sig: '', timer: 0, at: 0, q: '', qTimer: 0, fold: {}, seq: 0, soon: 0 };
WIN_KINDS.jr = {
  id: JR_ID, title: i18n.t('html.journal'), icon: 'jr', tool: true, stay: true, memo: true,
  open: () => openJrWin(), restore: () => openJrWin(true), wake: () => refreshJr(),
  close: () => { clearInterval(jr.timer); clearTimeout(jr.qTimer); clearTimeout(jr.soon); jr.el = null; jr.sig = ''; jr.data = null; },
  tile: { at: 30, show: () => D?.journal, sub: () => i18n.t('ui.ph_par_jour') }, // desk from before the journal: absent
};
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
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.jr.icon)}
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
  clearTimeout(jr.soon); // first reading of the Producer's transcripts still going on: ask again shortly
  if (jr.data?.producer?.ready === false && !jr.err) jr.soon = setTimeout(() => refreshJr(true), 2000);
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
  if (grp === 'm') return e.m || (e.k === 'msg' ? i18n.t('html.producer') : JR_SYS.has(e.k) ? i18n.t('html.hote') : i18n.t('html.producer'));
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
// Fourteen days in columns (docs/journal.md): tasks above, the Producer below, its share in percent under each column.
const jrDayName = (day) => new Date(day + 'T12:00').toLocaleDateString(i18n.locale, { weekday: 'short', day: 'numeric', month: 'short' });
function jrColumn(x, max, H, on, today) {
  const px = (v) => (v > 0 ? Math.max(2, v / max * H).toFixed(1) : 0);
  const none = x.share == null, share = none ? '—' : x.share;
  const tip = i18n.t('ui.jr_pu_tip', jrDayName(x.day), x.p == null ? '—' : jrMoney(x.p), jrMoney(x.t), none ? '—' : i18n.t('ui.pourcent', x.share)) +
    (x.open ? '\n' + i18n.t('ui.jr_pu_open') : '');
  return `<button type="button" class="jr-pu-c${x.day === on ? ' on' : ''}" data-jr-day="${esc(x.day === today ? '' : x.day)}" title="${esc(tip)}" aria-label="${esc(tip)}"${x.day === on ? ' aria-current="date"' : ''}>` +
    `<span class="jr-pu-st">${x.t > 0 ? `<i class="jr-pu-t" style="height:${px(x.t)}px"></i>` : ''}${x.p > 0 ? `<i class="jr-pu-p" style="height:${px(x.p)}px"></i>` : ''}${!(x.t > 0) && !(x.p > 0) ? '<i class="jr-pu-0"></i>' : ''}</span>` +
    `<b>${share}</b><span>${+x.day.slice(8)}</span></button>`;
}
function jrHead(d) {
  const pu = d.producer, x = pu.days.find((v) => v.day === d.day);
  if (!pu.ready) return { money: '', text: i18n.t('ui.jr_pu_reading') };
  if (!x || x.p == null) return { money: '—', text: i18n.t('ui.jr_pu_none') };
  const text = x.share == null ? i18n.t('ui.jr_pu_nothing') :
    i18n.t('ui.jr_pu_share', x.share) + (pu.usual == null ? '' : i18n.t('ui.jr_pu_usual', pu.usual));
  return { money: jrMoney(x.p), text, note: !x.open ? '' : x.day === d.today ? i18n.t('ui.jr_pu_today') : i18n.t('ui.jr_pu_open') };
}
function jrBand(d) {
  const pu = d.producer;
  if (!pu) return ''; // desk server from before the band
  const max = Math.max(0.01, ...pu.days.map((x) => (x.p || 0) + x.t)), H = isPhone() ? 72 : 90, h = jrHead(d);
  const key = (c, t) => `<span><i class="${c}"></i>${t}</span>`;
  return `<section class="jr-pu" aria-label="${esc(i18n.t('ui.jr_pu_label'))}"><div class="jr-pu-h">${h.money ? `<b>${esc(h.money)}</b>` : ''}<span>${h.text}</span>` +
    `<span class="jr-pu-leg">${key('jr-pu-p', i18n.t('html.producer'))}${key('jr-pu-t', i18n.t('ui.taches_2'))}<span>${i18n.t('ui.jr_pu_bold')}</span></span></div>` +
    (h.note ? `<div class="jr-pu-note">${esc(h.note)}</div>` : '') +
    `<div class="jr-pu-cols">${pu.days.map((x) => jrColumn(x, max, H, d.day, d.today)).join('')}</div></section>`;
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
    // The band is a figure of the whole day: hidden when one machine is shown, its share would be wrong
    html = jrKpis(base) + (w.mach ? '' : jrBand(d)) + (list.length ? jrGroups(list, w.grp || 'p') : `<div class="win-msg">${all.length ? i18n.t('ui.rien_pour_ce_filtre') : i18n.t('ui.rien_ce_jour_la')}</div>`);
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
  'déploiements': i18n.t('ui.src_deploiements'), 'santé': i18n.t('ui.src_sante'), 'hygiène': i18n.t('ui.src_hygiene'),
  producer_usage: i18n.t('ui.src_producer_usage') }[k] || k);
function jrText() {
  const d = jr.data; if (!d) return '';
  const list = jrView();
  const head = jr.q ? i18n.t('ui.journal_recherche', jr.q) : i18n.t('ui.journal_jour_c1', jrDayLabel(d.day, d.today), d.day);
  const h = d.producer?.ready && !jr.q && !jrW().mach ? jrHead(d) : null;
  const band = h ? `${h.money} ${h.text.replace(/<[^>]+>/g, '')}\n` : '';
  return head + '\n' + band + list.slice().reverse().map((e) => {
    const sub = jrSub(e).replace(/<[^>]+>/g, ' ').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
    return `${jrTime(e)}  ${e.m ? '[' + e.m + '] ' : ''}${e.p && !JR_SYS.has(e.k) ? e.p + ' · ' : ''}${e.t}${sub ? ' — ' + sub : ''}${e.c ? ' (' + jrMoney(e.c) + ')' : ''}`;
  }).join('\n');
}

// Icon and listeners of this file, added by app.js (same order as before among its own listeners; the post-it
// list button sits between them for that reason)
function jrInit() {
  WIN_ICO.jr = '<rect x="5" y="3" width="15" height="18" rx="2"/><path d="M9 3v18M12.5 8H17M12.5 12H17M12.5 16h3"/>';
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
}
