'use strict';
/* MaestroDesk: task window of the desk (request, state, activity, usage, injected messages, report) and its two fields.
   Loaded before app.js, whose names it uses at the call only; app.js calls taskInit() to add the listeners. */

// Task window: request, state, current activity (refreshed), report, files
const taskWins = new Map(); // task id -> {el, data, sig, busy, at}
WIN_KINDS.task = {
  pfx: 't:', title: i18n.t('ui.tache_2'), icon: 'task',
  name: (w) => { const t = taskById()[w.task]; return t ? taskTitle(t) : i18n.t('ui.tache_2'); },
  restore: (id, w) => openTaskWin(w.task, true), close: (id) => { taskWins.delete(id.slice(2)); },
  each: () => taskWins.keys(), poll: (task) => refreshTaskWin(task), wake: (id) => refreshTaskWin(id.slice(2), true),
};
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
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.task.icon, true)}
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
const tuUsd = (c) => i18n.t('ui.cout_usd', c >= 100 ? Math.round(c) : c.toFixed(2).replace('.', DECSEP));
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
    `<div class="twin-slip ${esc(s.state)}"><div class="twin-slip-h">${esc((s.by || '').replace(/^(le|the) /, ''))} · ${hhmm(new Date(s.at * 1000).toISOString())} · <b>${slipState(s)}</b></div>` +
    `<div class="twin-slip-t">${esc(s.text)}</div></div>`).join('') + '</div>';
}
const FOLLOW_PH = i18n.t('ui.message_au_lead_reprend_sa_session');
const SLIP_PH = i18n.t('ui.message_glisse_le_lead_le_lit');
// Addressing the task: "Where are you at?" (Haiku, read-only); direct message to the worker (traced follow_up),
// injected into the session if the task is running
const FOLLOW_STATES = ['done', 'needs_input', 'failed', 'interrupted'];
const ASK_COOLDOWN = 15000;

// Listeners of this file, added by app.js (same order as before)
function taskInit() {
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
}
