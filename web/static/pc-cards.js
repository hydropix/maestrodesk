'use strict';
/* MaestroDesk: PC cards (state, tasks and meetings in progress, links and notes of the modules) and their tabs « Tâches » /
   « Réunions ». Loaded after pc-gauges.js and before app.js, whose names it uses at the call only; app.js calls pcTabsInit()
   and pcCardsInit() to add the listeners. */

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
// skip: ids already shown above the list (tiles of pc-list.js)
function mhistHtml(m, hidden, skip) {
  const all = machineTasks(m.name), list = all.filter((t) => !skip?.has(t.id)).sort((a, b) => (a.age || 0) - (b.age || 0));
  const n = Math.max(MH_FIRST, mhShown[m.name] || 0);
  if (!list.length && all.length) return '';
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
function pcTabsInit() {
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
}

// Projects of a PC card: active ones (waiting for the Director > working > meeting) on top, the first
// in the card header; recent finishes (< 1 h) in a thin line; sleeping ones collapsed in a one-line drawer.
const PROJ_TAG = /-(studio|4090|maison|desktop|homelab)$/;
const projShort = (n) => n.replace(PROJ_TAG, '');
const oneLine = (x, n = 160) => String(x || '').replace(/\s+/g, ' ').trim().slice(0, n);
function projRows(m) {
  const tasks = (D?.tasks || []).filter((t) => t.machine === m.name);
  const meets = (D?.meetings || []).filter((x) => x.machine === m.name && meetLive(x));
  const act = [], recent = [], seen = new Set(); // s: seconds since the start (pane of pc-list.js: oldest first)
  // One tile per running task (more than one per project possible), oldest first; click = task window.
  // Never a question on the card (they have their own "TO DECIDE" card): a project waiting for an answer does not rise to the top.
  let ask = false, blk = false;
  for (const t of tasks.slice().reverse()) {
    if (t.state === 'running' && t.blocked) { act.push({ k: 'blk', n: t.project, t: oneLine(taskTitle(t)), d: dur(Math.max(0, Date.now() / 1000 - t.blocked.since)), id: t.id, a: t.blocked.action, s: t.duration }); seen.add(t.project); blk = true; }
    else if (t.state === 'running') { act.push({ k: 'run', n: t.project, t: oneLine(taskTitle(t)), d: dur(t.duration), id: t.id, s: t.duration }); seen.add(t.project); }
    else if (t.state === 'needs_input' && !t.answered) ask = true;
  }
  for (const x of meets) { act.push({ k: 'meet', n: x.project, t: oneLine(x.subject, 120), st: meetStateTxt(x), pj: meetProjects(x), d: dur(meetAge(x)), s: meetAge(x), meet: x.id, led: x.turn === 'running' ? 'mt-busy' : meetSt(x)[2] }); seen.add(x.project); }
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
// Click attributes of a row: task (task window), meeting (meeting window)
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
// Claude login of a PC (health.json): conn = sentence of the dial, badge only if it requires an action. `login: 'token'` =
// one-year token (docs/worker-token.md): `expires` is its declared end, `warn_days` the threshold of the daily check
function loginFacts(h, now) {
  const days = h.expires ? (Date.parse(h.expires) - now) / 864e5 : null;
  const day = (opt) => (days != null ? new Date(h.expires).toLocaleDateString(i18n.locale, { day: 'numeric', month: 'long', ...opt }) : '');
  if (h.login === 'token') {
    const date = day({ year: 'numeric' });
    const left = days == null || days >= h.warn_days ? '' : days < 0 ? i18n.t('ui.jeton_date_passee') : days < 1 ? i18n.t('ui.expire_aujourdhui') : i18n.t('ui.0_j', Math.floor(days));
    const t = h.state === 'error' ? i18n.t('ui.jeton_a_verifier') : days == null ? i18n.t('ui.jeton_sans_date') : left && i18n.t('ui.jeton_0', left);
    return { conn: date && i18n.t('ui.jeton_valable_jusquau_0', date),
      badge: t ? { t, title: h.state === 'error' ? i18n.t('ui.jeton_a_verifier_aide') : days == null ? i18n.t('ui.jeton_sans_date_aide') : i18n.t('ui.jeton_renouveler_aide') } : null };
  }
  const t = days != null && days < 7 ? i18n.t('ui.connexion_0', days < 1 ? i18n.t('ui.expire_aujourdhui') : i18n.t('ui.0_j', Math.floor(days))) : h.state === 'error' ? i18n.t('ui.connexion_a_refaire') : '';
  const date = day();
  return { conn: date && i18n.t('ui.connexion_valable_jusquau_0', date), badge: t ? { t, title: i18n.t('ui.lancer_claude_auth_login_sur_ce') } : null };
}
// What the card of a PC, its row and its pane in the card « Machines » (pc-list.js) all show
function machFacts(m) {
  const Q = quotaParts(m.quota, m.account);
  const R = resParts(m.metrics);
  const { off, ok } = machPower(m);
  const l = m.last;
  const lastTxt = l && l.state !== 'running' ? `${esc(l.title || l.project)} · ${LAST[l.state] || esc(l.state)} ${tm(esc(ago(l.ended_ago ?? l.age)))}` : '';
  const { conn, badge } = loginFacts(m.health || {}, Date.now());
  const badges = [...(R && !R.offline ? R.alerts : []).map((t) => ({ t, title: i18n.t('ui.limite_atteinte_les_performances_peuvent') })),
    ...(badge ? [badge] : [])];
  const offTxt = R ? i18n.t('ui.eteint_ou_injoignable') : i18n.t('ui.eteint_a_la_derniere_verification');
  return { Q, R, off, ok, lastTxt, conn, badges, offTxt, P: projRows(m) };
}
const badgeHtml = (b) => `<span class="m-badge" title="${b.title}">${esc(b.t)}</span>`;
const machDial = (m, f, cls) => dialHtml(f.Q, m.running, f.Q.aria + f.Q.seen + (f.conn ? ' · ' + f.conn : ''), cls);
// conn: end of the login in the tooltip too (pane: no dial to say it)
const machChips = (m, f, conn) => `<div class="m-q" data-tm title="${esc((i18n.t('ui.compte') + ' ') + (m.account || m.name) + f.Q.seen + (conn && f.conn ? ' · ' + f.conn : ''))}">${chipsHtml(f.Q, i18n.t('ui.quota_releve_a_la_prochaine_tache'), false)}</div>`;
// Name of a PC: Shift + click = rename (pcCardsInit), nothing on a plain click. Phone: text
const machName = (m) => (isPhone() ? `<span class="eng">${esc(m.place || m.name)}</span>`
  : `<button type="button" class="eng eng-btn" data-rename="${esc(m.name)}" title="${i18n.t('ui.renommer_la_machine', esc(m.name))}">${esc(m.place || m.name)}</button>`);
function machineHtml(m) {
  const f = machFacts(m), { P } = f;
  return `<div class="dev machine${f.off ? ' is-off' : ''}${P.ask || P.blk ? ' c-ask' : ''}${P.blk ? ' c-blk' : ''}" style="${phase()}">
    <div class="m-head">
      ${machDial(m, f)}
      <div class="m-id">
        ${heroHtml(m, P.act, f.off, f.offTxt, f.lastTxt, f.ok)}${cardNotesHtml(m)}${f.badges.length ? `<div class="m-badges">${f.badges.map(badgeHtml).join('')}</div>` : ''}
        ${machChips(m, f)}${cardLinksHtml(m)}
      </div>
    </div>
    ${resHtml(f.R)}
    <div class="m-low"><div class="m-proj">${P.act.length ? `<div class="runs"><div class="lbl runs-h">${i18n.t('ui.en_cours_5')}</div>${P.act.map(rowHtml).join('')}</div>` : ''}${P.recent.map(recentHtml).join('')}${drawerHtml(m, P.idle)}</div>
    ${mTabsHtml(m)}</div></div>`;
}
// Card HTML without the animation phases (--ph / --pc, read from the animation clock at each build) nor the
// time strings (tm / data-tm, patched in place by tmPatch): the key that says whether a PC card must be rewritten
const machKey = (html) => tmKey(html).replace(/--p[hc]:-\d+ms/g, '');
// Writes the HTML of a PC (card, row, pane) only if what it shows changed: the signature of renderMachines moves at every
// reading (task ages in seconds, metrics), and a rebuilt card is repainted whole (visible flicker on big desks,
// 2026-12-14). Same key: only durations / ages moved -> patched in place (2026-12-15). -> true if something was rewritten
function machPut(el, html) {
  if (el.querySelector('.eng-in')) { el._mk = null; return false; } // being renamed
  const key = machKey(html);
  if (el._mk === key && tmPatch(el, html)) return false;
  el._mk = key; domPatch(el, html); // in place: a changed metric does not recreate the card
  return true;
}
// The card « Machines » (pc-list.js), then the PCs that have a card of their own: the detached ones; on the phone, all (panel of a PC)
function renderMachines() {
  if (!changed('machines', [D.machines, D.machines.map((m) => [cardLinks(m), cardNotes(m)]), D.machines.map((m) => machineTasks(m.name).map((t) => [t.id, t.state, t.answered, tasksRead.has(t.id), t.title, t.blocked])), D.meetings, mhShown, pcsSaved(), pcs.common, pcs.cols, isPhone(), Math.floor(Date.now() / 6e4)])) return;
  let dirty = renderPcs();
  const ph = isPhone(), own = D.machines.filter((m) => ph || pcs.out.has(m.name));
  for (const m of own) {
    const id = 'm:' + m.name;
    let el = objs.get(id);
    if (!el) {
      el = document.createElement('section');
      el.className = 'mat obj pc-own';
      el.setAttribute('aria-label', (i18n.t('ui.machine') + ' ') + m.name);
      world.appendChild(el);
      pcsOwnSize(id, el);
      register(id, el, () => pcsOwnPlace(id));
      dirty = true;
    }
    if (el._ph !== ph) { el._ph = ph; el._mk = null; el.textContent = ''; } // the phone has its own drawing
    if (machPut(el, ph ? paneHtml(m) : `<div class="grip" title="${i18n.t('html.deplacer_double_clic_cadrer')}"><i></i></div>${machName(m)}${pcsBackHtml(m)}${machineHtml(m)}<div class="win-rs" title="${i18n.t('ui.redimensionner')}"></div>`)) dirty = true;
  }
  const gone = [...objs.keys()].filter((id) => isMach(id) && !own.some((m) => 'm:' + m.name === id));
  if (!dirty && !gone.length) return; // nothing rewritten: no layout reads (restack, minimap)
  for (const id of gone) { untrack(id); objs.get(id).remove(); objs.delete(id); } // its place stays in the layout (pos)
  restack(); drawMini();
  if (tipFor) placeTip(); // anchor rebuilt with its card
}

function pcCardsInit() {
  // Engraved name of a PC: Shift + click = rename
  world.addEventListener('click', (e) => {
    const b = e.target.closest('[data-rename]');
    if (!b || !e.shiftKey) return;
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
      const card = inp.closest('.pcs-pane,.obj'); if (card) card._mk = null; // name button to put back: rewrite even if nothing else changed
      inp.remove(); delete sigs.machines; renderMachines();
    };
    inp.addEventListener('keydown', (k) => { if (k.key === 'Enter') finish(true); if (k.key === 'Escape') finish(false); });
    inp.addEventListener('blur', () => finish(true));
  });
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
  world.addEventListener('keydown', (e) => { const k = (e.key === 'Enter' || e.key === ' ') && e.target.closest('.prow,.pcs-t'); if (k && e.target === k) { e.preventDefault(); k.click(); } });
}
