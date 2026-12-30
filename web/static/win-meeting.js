'use strict';
/* MaestroDesk: meetings on the desk (rows of the PC cards, new meeting form, meeting window). Loaded before app.js, whose
   names it uses at the call only; app.js calls meetInit() to add the listeners. */

// ---------- meetings: the Director ↔ a project's session, to build a plan ----------
// Messages go straight to the project's session (POST /api/meeting/say), never to Maestro. Window
// `mt:<id>` (type meeting): closing = suspending (nothing runs between two messages, the meeting stays in progress).
const meetWins = new Map(); // id -> {el, data, sig, busy, at, target}
WIN_KINDS.meeting = {
  pfx: 'mt:', title: i18n.t('ui.reunion_2'), icon: 'meet',
  restore: (id, w) => { if (w.meeting) openMeetWin(w.meeting, true); else winForget(id); }, close: (id) => { meetWins.delete(id.slice(3)); },
  each: () => meetWins.keys(), poll: (meet) => { renderMeetIds(meet); refreshMeetWin(meet); },
};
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
// Meeting window
// Meeting send button: gray (orange = it goes to Maestro); "two bubbles" icon on phone
const MEET_BUB = '<svg class="mt-snd-ico" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H9l-4 3v-3H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path d="M19 9h1a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-1v3l-4-3h-3"/></svg>';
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
    <div class="win-t"><div class="mt-kind">${winTile(WIN_KINDS.meeting.icon)}<span class="eng mt-with">${i18n.t('ui.reunion_2')}</span></div><h2 class="win-name">${i18n.t('ui.chargement')}</h2>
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

// Listeners of this file, added by app.js (same order as before)
function meetInit() {
  world.addEventListener('toggle', (e) => {
    const name = e.target.dataset?.meetOld; if (name == null) return;
    if (e.target.open === meetOldOpen.has(name)) return;
    if (e.target.open) meetOldOpen.add(name); else meetOldOpen.delete(name);
    save();
  }, true);

  document.addEventListener('click', (e) => {
    const n = e.target.closest('[data-meet-new]');
    if (n) { e.stopPropagation(); meetNew(n.dataset.meetNew, n.dataset.project); return; }
    const b = e.target.closest('[data-open-meet]'); if (!b) return;
    e.stopPropagation(); hideTip();
    openMeetWin(b.dataset.openMeet);
  }, true);
}
