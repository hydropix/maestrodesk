'use strict';
/* MaestroDesk: decisions (cards, answers, marks, automatic opening, phone list, "Pending" button). Loaded before app.js,
   whose names it uses at the call only; app.js calls decisionsInit() to add the listeners. */

// ---------- TO DECIDE: choice cards ----------
// One card per worker question not taken over by Maestro or per open registry item, one section
// per question. Options of a question → one button each + "Other…". The answer goes into the
// conversation, as if the Director had typed it.

// Worker question alone (not taken over in the registry): options "A : … / B : …" extracted from the
// text; recommendation without options → "Follow the recommendation". Answer: "Réponse à la question
// de la tâche …" (Maestro relays it via follow_up).
function taskCard(t) {
  const p = parseQuestion(t.question || i18n.t('ui.question_sans_texte_voir_le_compte'));
  p.opts = cardOpts(t.card, p.opts);
  const hasReco = !p.opts.length && !p.subs.length && !!p.reco;
  const head = i18n.t('ui.reponse_a_la_question_de_la', t.id, t.project);
  const secs = p.subs.length
    ? p.subs.map((s) => ({ id: `${t.id}#${s.key}`, label: i18n.t('ui.question', s.key), text: s.text, opts: [], yesNo: true,
      part: (a) => `${s.key}) ${a}`, msg: (a) => `${head} : ${s.key}) ${a}` }))
    : [{ id: t.id, text: p.text, opts: p.opts, yesNo: !p.opts.length && !hasReco, reco: hasReco ? p.reco : '', recoLine: p.reco, part: (a) => a, msg: (a) => `${head} : ${a}` }];
  secs[0].card = t.card || null;
  secs[0].dv = [t.id, '']; // visuals of the task, once (first section)
  for (const s of secs) s.dsig = t.dsig || '';
  return { key: 't:' + t.id, dsig: t.dsig || '', proj: t.project || '', title: taskTitle(t) || t.project || t.id, meta: decOrigin(t.id, t.project, t.machine),
    age: t.ended_ago != null ? i18n.t('ui.il_y_a_ze', dur(t.ended_ago)) : '', asked: t.ended_ago != null ? i18n.t('ui.bv_demande', dur(t.ended_ago)) : '',
    at: t.asked_ts, rep: t.id, dismiss: t.id, intro: p.subs.length ? p.text : '', secs, all: (parts) => `${head} :\n${parts.join('\n')}` };
}
// Origin in small text: "task <id> · <project> · <machine>" or "Maestro · <project>" (+ linked task)
function decOrigin(task, proj, machine, loop) {
  return (loop ? [i18n.t('html.producer'), proj, task && i18n.t('ui.tache_ze', task)] : [i18n.t('ui.tache_ze', task), leadOf(proj, machine)]).filter(Boolean).join(' · ');
}
// "File without action": outdated question (settled elsewhere) removed without follow_up — first click = "Confirm?"
const dismissBtn = (id) => `<button type="button" class="q-more q-dismiss" data-dismiss="${esc(id)}" title="${i18n.t('ui.question_depassee_la_retirer_sans_relanc')}">${i18n.t('ui.classer_sans_suite')}</button>`;
const taskLink = (id) => `<button type="button" class="q-more" data-open-task="${esc(id)}" title="${i18n.t('ui.ouvrir_la_tache_demande_compte_rendu')}">${i18n.t('ui.details')}</button>`;
// Dates of a registry item, on hover
function loopTip(l) {
  const tip = l.pushed ? i18n.t('ui.rappel_envoye_ze', new Date(l.pushed).toLocaleString(i18n.locale, { dateStyle: 'short', timeStyle: 'short' })) : '';
  return [i18n.t('ui.demande_le_ze', l.asked_at || l.date || '?'), l.last_reminded ? i18n.t('ui.relance_producer_ze', l.last_reminded) : '', tip].filter(Boolean).join(' · ');
}
// A registry decision = one card (one window on PC)
// History of a registry item (`historique`, steps separated by " | ", oldest first): collapsed
const histSteps = (h) => String(h || '').split(/\s+\|\s+/).map((x) => x.trim()).filter(Boolean);
function loopCard(l, tasks) {
  const proj = l.project || '', o = loopOptions(l), m = (a) => i18n.t('ui.decision_en_attente', l.id, proj ? ' (' + proj + ')' : '', a);
  const reco = l.recommendation || o.reco || '', opts = cardOpts(l.card, o.opts);
  // Title: the item's own `label`, otherwise the linked task (absent once old), otherwise the project
  const t = tasks[l.task_id], title = l.label || taskTitle(t) || proj || i18n.t('html.producer');
  return { key: 'l:' + l.id, dsig: l.dsig || '', task: l.task_id || '', title, meta: decOrigin(l.task_id, proj, l.machine, true),
    proj, ch: l.chantier || '', chT: l.chantier_titre || '', days: l.age_days, at: l.asked_ts,
    age: loopAge(l), asked: l.age_days == null ? '' : l.age_days < 1 ? i18n.t('ui.bv_demande_auj') : i18n.t('ui.bv_demande', dur(l.age_days * 86400)), tip: loopTip(l), rep: t ? t.id : '', intro: '',
    secs: [{ id: l.id, card: l.card || null, dsig: l.dsig || '', loop: l.id, label: '', age: '', text: o.text || i18n.t('ui.sans_texte'), opts, reco, recoLine: reco, hist: histSteps(l.historique), part: m, msg: m, dv: [l.task_id || '', `${l.question || ''} ${reco}`] }], all: (parts) => parts.join('\n') };
}
// Everything waiting for an answer from the Director ("TO DECIDE"): worker questions not taken over by
// Maestro and open registry items (one card each), the one asked first on top (docs/registry-desk.md#order)
function decItems() {
  const covered = loopTasks(), tasks = taskById();
  const qs = openQs().filter((t) => !covered.has(t.id)).sort((a, b) => (a.id < b.id ? -1 : 1)); // state: newest first
  return [...(D?.open_loops || []).filter((l) => !l.kind).map((l) => loopCard(l, tasks)), ...qs.map(taskCard)].sort(byAsked); // kind "action": To do window
}
// Oldest question first, undated ones last; equal: order received kept (registry, then tasks by id)
const byAsked = (a, b) => (a.at == null || b.at == null ? (a.at == null) - (b.at == null) : a.at - b.at);
// Row of the state behind a card: registry item (l:<id>) or worker question (t:<task>), with the server's mark
// (answered_at: answered from any browser, PC or phone; reasked: the Producer rewrote it after the answer; dsig)
const decRow = (key) => { const id = String(key).slice(2); return String(key).startsWith('l:') ? (D?.open_loops || []).find((l) => l.id === id) : [...(D?.tasks || []), ...(D?.older || [])].find((t) => t.id === id); };
// Text of the free answer given to this question ("Other…"), null without one: the card stays, with this text, until the item is
// closed or the task goes on (docs/registry-desk.md#answered-marks). This tab's own answer first: its mark may not be read yet
const decFree = (key) => {
  const r = decRow(key), m = decMine.get(key);
  if (r && m && !m.ok && m.sig === r.dsig) return m.free ?? null;
  return r?.answered_at ? r.free ?? null : null;
};
// Card that stands for the question of a task: the registry item that took it up, else the question itself
const askKey = (t) => { const l = (D?.open_loops || []).find((x) => x.task_id === t.id && !x.kind); return l ? 'l:' + l.id : 't:' + t.id; };
const taskOpen = (t) => t.state === 'needs_input' && !t.answered;
const taskAsks = (t) => taskOpen(t) && !decSent(askKey(t));                             // still in "To decide"
const taskSent = (t) => taskOpen(t) && (decSent(askKey(t)) || decFree(askKey(t)) != null); // answered, not passed on yet
// Answer sent, not yet closed by the Producer: mark of the server (no time limit), otherwise this desk's
// own mark for DEC_SENT_TTL (server without the mark, or mark not recorded), for the question answered only
function decSent(key) {
  if (decSending.has(key)) return true;
  const r = decRow(key);
  if (decFree(key) != null) return false;
  if (r?.answered_at) return true;
  const m = decMine.get(key);
  if (m && r?.dsig && m.sig !== r.dsig) return false; // rewritten since this tab's answer
  if (r?.reasked && (!m || m.ok)) return false; // m not ok: the server still compares with the answer before
  return (dec.sent[key] || 0) > Date.now() - DEC_SENT_TTL;
}
// Answered (server mark, any browser) and not re-asked: its window and box card leave every desk
const decDone = (key) => { const r = decRow(key); return !!r?.answered_at && !r.reasked && decFree(key) == null; };
// Last answer of this tab: key → {sig: question answered, free: text of a free answer, ok: the server has the mark, readings started before it are over}
const decMine = new Map();
// Mark kept on the server (answered.json), for the fingerprint of the question answered; failure = local mark only
function decMark(key, sig, free) {
  const r = decRow(key); sig = sig || r?.dsig;
  if (!sig) return;
  if (r && r.dsig === sig) { r.answered_at = Date.now(); r.free = free ?? null; r.reasked = false; } // rewritten during the send: still to decide
  const m = { sig, free, ok: false }; decMine.set(key, m);
  post('/api/decision/answered', { key, sig, ...(free == null ? {} : { free }) }).then((a) => {
    const now = decRow(key); if (a?.at && now?.dsig === sig) now.answered_at = a.at; // told back by the next answer (decCard)
    setTimeout(() => { m.ok = true; }, POLL_TIMEOUT);
  }).catch(() => {});
}

// Card as this page knows it, for the send: a free answer already given (its time) may be followed by a choice
const decCard = (c) => [c.key, c.dsig, decFree(c.key) != null ? decRow(c.key)?.answered_at : 0];

// Buttons of a question without options: Yes / No, or "Follow the recommendation"; one click answers (picks, when the card
// has several questions)
function directBtns(s) {
  const done = qDone(s), pick = qPicks.get(s.id), dis = done ? 'disabled' : '', other = `<button type="button" class="key" data-other ${dis}>${i18n.t('ui.repondre')}</button>${DX.btn(s)}`;
  if (s.yesNo) return `<div class="q-btns">${[i18n.t('ui.oui'), i18n.t('ui.non')].map((a, i) => `<button type="button" class="key${i ? '' : ' hot'}${(done || pick) === a ? ' on' : ''}" data-ans="${a}" ${dis}>${a}</button>`).join('')}
      ${other}</div>`;
  return `<div class="q-btns">${s.reco ? `<button type="button" class="key hot${pick === i18n.t('ui.je_suis_ta_recommandation_ze') ? ' on' : ''}" data-ans="${i18n.t('ui.je_suis_ta_recommandation_ze')}" ${dis}>${i18n.t('ui.suivre_la_recommandation')}</button>` : ''}
      ${other}</div>`;
}
// One question of a card that has several (sub-questions "1) … ? 2) … ?")
function secHtml(s) {
  const done = qDone(s);
  return `<div class="q-sec" data-sec="${esc(s.id)}">${s.label ? `<div class="q-sec-head"><span class="lbl">${esc(s.label)}</span></div>` : ''}
    <div class="q-text b-mae">${qMd(s.text)}</div>${s.dv ? dvHtml(...s.dv) : ''}
    ${directBtns(s)}${done ? ('<div class="q-sent">' + i18n.t('ui.envoye_au_producer_2') + '</div>') : ''}
    ${BV.reply(s, true)}${DX.form(s)}
  </div>`;
}
// Card of a decision, alone in the pane of "To decide" or in the phone panel: decision-view.js; several questions: one
// section each, sent together
function cardHtml(c) {
  qCards[c.key] = c;
  // Fully answered yet still to decide (local mark expired, asked again): usable again, never greyed until a reload
  if (!decSent(c.key) && c.secs.every((s) => qDone(s))) for (const s of c.secs) qAnswered.delete(s.id);
  if (c.secs.length === 1) return BV.html(c, c.secs[0], c.secs[0].opts.length ? '' : directBtns(c.secs[0]));
  const n = c.secs.filter((s) => qPicks.has(s.id) && !qDone(s)).length;
  return `<div class="bv bv-multi" data-card="${esc(c.key)}"><div class="bv-scroll" data-scroll>${BV.head(c)}<div class="bv-slot">${DX.notes(c)}</div>
    ${c.intro ? `<div class="q-text b-mae">${qMd(c.intro)}</div>` : ''}${c.secs.map(secHtml).join('')}</div>
    <div class="bv-foot"><div class="q-btns"><button type="button" class="key hot" data-send-all ${n ? '' : 'disabled'}>${i18n.many(n) ? i18n.t('ui.envoyer_les_reponses', n) : i18n.t('ui.envoyer_la_reponse')}</button></div></div>
  </div>`;
}

// Phone: list of what is to decide (#o-questions, panel "questions"), then one at a time (panel "decision": « ‹ To decide »,
// « 1 of 4 »), as in the two panes of the PC. phDec: row shown (c:<chantier> or the decision key)
let phDec = null;
function phDecide(sel) { phDec = sel; phOpen('decision'); }
function phPending() { phOpen('questions'); const ids = D ? adIds(adGroups()) : []; if (ids.length === 1) phDecide(ids[0]); } // one only: shown at once
// « 1 of 4 »: rank of the decision shown among all of them, « 1–3 of 4 » for a chantier
function phDecPos() {
  if (!D) return i18n.t('html.a_decider');
  const g = adGroups(), x = g.chantiers.find((y) => y.id === phDec), all = [...g.chantiers.flatMap((y) => y.items), ...g.singles];
  const i = all.findIndex((c) => (x ? x.items[0].key : phDec) === c.key), n = x ? x.items.length : 1;
  return i < 0 ? i18n.t('html.a_decider') : i18n.t('ui.bv_pos', n > 1 ? `${i + 1}–${i + n}` : i + 1, all.length);
}
function renderQuestions() {
  const box = $('#questions');
  // PC: the list is not shown ("To decide" window); not rendered either — otherwise every block exists twice in the page
  // (pictures loaded twice, same radio groups, selectors matching both). Rendered again on a switch to the phone layout.
  if (!isPhone()) { if (box.firstChild) { box.innerHTML = ''; sigs.questions = null; } return; }
  BV.pull(box);
  if (adTyping(box)) return; // typing or dictation in an answer: the card stays in place
  const items = decItems(), live = items.filter((c) => !decSent(c.key)), g = adGroups(live); // answered = out, as in the "To decide" window (adItems)
  $('#q-title').innerHTML = `<span class="led ${live.length ? 'led-s' : ''}"></span>${live.length ? i18n.t('ui.a_decider_3', live.length) : i18n.t('ui.rien_a_decider')}`;
  let html, at = 'list';
  if (!live.length) html = items.length ? adAllHtml() : '<div class="none">' + i18n.t('ui.quand_une_decision_tattend_question_dun') + '</div>';
  else if (phStack.at(-1) === 'decision') {
    const ids = adIds(g);
    if (!ids.includes(phDec)) phDec = adHeir(phDec) || ids[0];
    const x = g.chantiers.find((y) => y.id === phDec);
    at = phDec; html = x ? `<div class="bv"><div class="bv-scroll" data-scroll>${adChHtml(x, 'p')}</div></div>` : cardHtml(g.singles.find((c) => c.key === phDec));
  } else html = `<nav class="ph-decs">${adListHtml(g, null)}</nav>`;
  if (box.dataset.at !== at) { box.replaceChildren(); sigs.questions = null; box.dataset.at = at; } // another decision: nothing kept of the one before
  if (adPatch(box, html, sigs, 'questions')) BV.after(box);
}
// Pending: decisions noted by Maestro in its registry (read-only; the answer goes into the conversation)
function loopAge(l) {
  if (l.age_days == null) return '';
  return l.age_days < 1 ? i18n.t('ui.aujourdhui_2') : i18n.t('ui.depuis_j_ze', l.age_days);
}
// New decision → shown once in the "To decide" window (dec.seen, shared between PCs). Closed decisions
// (absent from DEC_GONE consecutive reads: a registry read during its write closes nothing):
// box card and dec entries removed; the window drops them at its next rendering.
const decGone = new Map(), DEC_GONE = 3;
// Deferred placement: a decision is placed only once the state is stable — seen for
// DEC_SETTLE, Producer out of turn (D.busy: it may still take it over in the registry, answer it, file it),
// worker question already read by it (t.seen); at the latest DEC_WAIT_MAX after the first sighting (Producer
// absent, very long turn). Not ready: nothing placed, re-examined at the next read.
const decFirst = new Map(), DEC_SETTLE = 8e3, DEC_WAIT_MAX = 180e3;
function decReady(c, now) {
  if (!decFirst.has(c.key)) decFirst.set(c.key, now);
  const age = now - decFirst.get(c.key);
  if (age < DEC_SETTLE) return false;
  if (age >= DEC_WAIT_MAX || !D.online) return true;
  if (D.busy) return false;
  const t = c.key.startsWith('t:') && taskById()[c.key.slice(2)];
  return !t || !!t.seen;
}
// Worker question taken over in the registry by the Producer: its box card and the selection of the "To decide"
// window become those of the registry item, in place (no ripple) — never closed then reopened
function decRekey(from, to) {
  for (const it of wins[BOX_ID]?.items || []) if (it.k === 'dec' && it.id === from) { it.id = to; boxFill(it); if (objs.has(BOX_ID)) renderBox(); }
  if (wins[AD_ID]?.sel === from) { wins[AD_ID].sel = adTarget(to); ad.sig = ''; save(); renderAd(); }
}
function autoDecs() {
  const items = decItems(), keys = new Set(items.map((c) => c.key)), now = Date.now();
  // Taken over in the registry: new item linked to a still-open question whose window (or box card)
  // is there; not yet placed: normal placement of the item
  const prev = new Set(dec.seen || []), qOpen = new Set(openQs().map((t) => t.id)), handed = [];
  for (const c of items) {
    if (!c.task || prev.has(c.key) || !qOpen.has(c.task)) continue;
    const from = 't:' + c.task;
    if (wins[AD_ID]?.sel !== from && wins[AD_ID]?.sel !== adTarget(c.key) && !boxHas(decId(from))) continue; // selection already moved by renderAd (adSel)
    decRekey(from, c.key); handed.push(c.key);
  }
  for (const k of [...decFirst.keys()]) if (!keys.has(k)) decFirst.delete(k);
  // Worker question taken over by Maestro (hidden, not closed): its window closes, but it stays in
  // dec.seen / dec.sent; once the registry item is closed, it does not reopen by itself
  const alive = new Set([...keys, ...openQs().map((t) => 't:' + t.id)]);
  const before = JSON.stringify({ ...dec, seen: dec.seen || [] }); // null → [] only: not a change to send
  const known = [...(dec.seen || []), ...Object.keys(dec.sent)];
  for (const k of [...decGone.keys()]) if (keys.has(k)) decGone.delete(k);
  for (const k of new Set(known)) if (!keys.has(k)) decGone.set(k, (decGone.get(k) || 0) + 1);
  const hidden = (k) => !keys.has(k) && decGone.get(k) >= DEC_GONE, gone = (k) => hidden(k) && !alive.has(k);
  const seen = new Set([...(dec.seen || []), ...handed].filter((k) => !gone(k)));
  for (const k of alive) if (!keys.has(k)) seen.add(k);
  boxPrune((it) => it.k === 'dec' && (hidden(it.id) || decDone(it.id))); // decision closed or answered: its card leaves the box
  for (const k of Object.keys(dec.sent)) if (gone(k)) delete dec.sent[k];
  for (const k of Object.keys(dec.reask)) if (gone(k)) delete dec.reask[k];
  for (const k of [...decMine.keys()]) if (gone(k)) decMine.delete(k);
  // decision closed: this tab's answer is forgotten (re-posted later under the same id = new question)
  for (const k of Object.keys(qCards)) if (gone(k)) { for (const x of qCards[k].secs) { qAnswered.delete(x.id); qPicks.delete(x.id); } delete qCards[k]; }
  for (const k of [...decGone.keys()]) if (gone(k)) decGone.delete(k);
  if (!isPhone()) {
    let shown = false;
    for (const c of items) {
      // Rewritten by the Producer after the Director's answer: new question, placed again once (dec.reask, shared between PCs)
      const r = decRow(c.key);
      if (r?.reasked && r.dsig && dec.reask[c.key] !== r.dsig && seen.has(c.key)) { seen.delete(c.key); dec.reask[c.key] = r.dsig; }
      if (seen.has(c.key) || !decReady(c, now)) continue;
      seen.add(c.key);
      if (decSent(c.key)) continue;
      if (!shown || !objs.has(AD_ID)) openDecWin(c.key, false, true); // one wave per read
      shown = true;
    }
  } else for (const c of items) seen.add(c.key); // phone: nothing opens, badge and list
  if (dec.seen || seen.size) dec.seen = [...seen]; // nothing pending on a new desk: layout unchanged
  if (JSON.stringify({ ...dec, seen: dec.seen || [] }) !== before) save();
  renderAd(); renderPend();
}
// Answer sent: marked here and on the server, the decision is out of "To decide" (window and phone list) until the
// Producer closes or rewrites it
// c: the card as answered (its dsig), not the current one: the Producer may have rewritten it during the send
// free: text of a free answer: the card stays, with it. The question of its task is covered by the item, and does not come back
// once the item is closed
function decAnswered(c, quiet, free) {
  const { key, task } = c;
  if (free == null) dec.sent[key] = Date.now(); else delete dec.sent[key];
  if (task) dec.sent['t:' + task] = Date.now(); // item linked to a task: its question is answered too
  decMark(key, c.dsig, free);
  if (task && !decRow('t:' + task)?.answered) decMark('t:' + task);
  save();
  if (!quiet && free == null) decClosed(key, i18n.t('ui.reponse_envoyee_au_producer'), i18n.t('ui.ad_decision_suivante'));
}
// Answer sent or question filed: confirmation in the "To decide" window when it shows this decision, then the next one
function decClosed(key, title, small) {
  const sel = wins[AD_ID]?.sel;
  if (ad.el && (sel === key || sel === adTarget(key))) adDone(title, small);
  renderPend();
}
const qRender = () => { sigs.questions = null; renderQuestions(); ad.sig = ''; renderAd(); };
const qFlying = new Set(); // cards whose free answer is leaving
async function qSend(text, ids, c, fixes, inp = false) { // inp: field of a free answer, its pasted pieces go with the text
  if (c && (decSending.has(c.key) || qFlying.has(c.key))) return false; // its answer is already leaving
  // this send answers the whole card: it leaves "To decide" at once (decLeave), back on failure; not after words of one's own
  const free = !!inp || !!c?.secs.some((s) => qDone(s) && qAnswered.get(s.id).free);
  const leave = c && !free && c.secs.every((s) => qDone(s) || ids.some(([id]) => id === s.id)) ? [c.key] : [];
  if (leave.length) decLeave(leave);
  if (c && free) qFlying.add(c.key);
  const ok = await send(text, inp, fixes, extAns(c?.secs || [], ids), true, c ? [decCard(c)] : []);
  if (c) qFlying.delete(c.key);
  if (!ok) { if (leave.length) decBack(leave); return false; }
  if (inp) inp.blur(); // the card stays: a focused field would keep it as it was
  for (const [id, a] of ids) { const s = c?.secs.find((x) => x.id === id); qAnswered.set(id, { a, sig: s ? qSig(s) : '', free: !!inp }); qPicks.delete(id); BV.drop(id); }
  if (c && c.secs.every((s) => qDone(s))) decAnswered(c, false, free ? (c.secs.length === 1 ? qDone(c.secs[0]) : c.secs.map((s) => s.part(qDone(s))).join('\n')) : undefined);
  for (const k of leave) decSending.delete(k);
  qRender();
  return true;
}

// "Pending (n)" counter in the header: a click opens "To decide" directly (PC; phone: the list), no intermediate list
const pendBtn = $('#c-pend');
function pendCounts(items = decItems()) {
  const live = items.filter((c) => !decSent(c.key));
  return { items, n: live.length };
}
function renderPend() {
  if (!D) return;
  const { items, n } = pendCounts();
  setProp(pendBtn, 'hidden', !items.length);
  setProp(pendBtn.firstElementChild, 'className', 'led ' + (n ? 'led-s' : ''));
  setText(pendBtn.querySelector('b'), n); setText(pendBtn.querySelector('i'), DX.fresh() ? ' •' : '');
  setProp(pendBtn, 'title', DX.fresh() ? i18n.t('ui.dx_recue') : i18n.t('html.a_decider_questions_des_pc_et'));
  pendBtn.classList.toggle('none', !n);
  renderTodoBtn();
}
function pendGo() {
  if (isPhone()) { phPending(); return; }
  const keys = new Set(adItems().map((c) => c.key));
  if (!keys.size) { toast(i18n.t('ui.rien_en_attente')); return; } // only answered ones left: no empty window
  boxPrune((it) => it.k === 'dec' && keys.has(it.id)); // shown in the window: no longer in a box
  openDecWin(null); // open: selection kept, unfolded, brought forward; closed: the first chantier / decision
}
const DISMISS_ARM_MS = 5000;
async function qDismiss(b, c) {
  if (b.disabled) return;
  if (!b.classList.contains('arm')) { // light confirmation: second click within 5 s
    b.classList.add('arm'); b.textContent = i18n.t('ui.confirmer_classer_sans_suite');
    b._arm = setTimeout(() => { b.classList.remove('arm'); b.textContent = i18n.t('ui.classer_sans_suite'); }, DISMISS_ARM_MS);
    return;
  }
  clearTimeout(b._arm); b.disabled = true; b.textContent = i18n.t('ui.classement');
  try {
    const r = await post('/api/task/dismiss', { id: c.dismiss });
    const t = (D?.tasks || []).find((x) => x.id === c.dismiss);
    if (t) { t.answered = true; t.dismissed = r.dismissed || { at: '', note: '' }; }
    decClosed(c.key, i18n.t('ui.question_classee_sans_suite'), i18n.t('ui.le_lead_nest_pas_relance'));
    qRender(); renderHist(); renderMachines();
    for (const id of taskWins.keys()) if (id === c.dismiss) renderTaskWin(id);
  } catch (err) {
    b.disabled = false; b.classList.remove('arm'); b.textContent = i18n.t('ui.classer_sans_suite');
    toast(i18n.t('ui.question_non_classee_ze', err.message));
  }
}
// Second click of a double click: the first one sent, the next decision is already under the pointer
// (phone: some browsers count every tap as a first one, so a tap right after a departure is refused too)
const DBL_TAP_MS = 400;
const dblSend = (e) => (e.detail > 1 || (isPhone() && performance.now() - decLeftAt < DBL_TAP_MS)) && !!e.target.closest('[data-ans],[data-send-pick],[data-bv-other],[data-send-all],[data-ad-send],[data-ad-reco]');
function onQClick(e) {
  if (dblSend(e)) return;
  const cardEl = e.target.closest('[data-card]'); if (!cardEl) return;
  const c = qCards[cardEl.dataset.card]; if (!c) return;
  const dm = e.target.closest('[data-dismiss]'); if (dm) return qDismiss(dm, c);
  if (e.target.closest('[data-send-all]')) {
    const ss = c.secs.filter((s) => qPicks.has(s.id) && !qDone(s));
    if (!ss.length) return;
    const ids = ss.map((s) => [s.id, qPicks.get(s.id)]);
    return qSend(ss.length === 1 ? ss[0].msg(ids[0][1]) : c.all(ss.map((s, i) => s.part(ids[i][1]))), ids, c);
  }
  const secEl = e.target.closest('[data-sec]'), s = c.secs.find((x) => x.id === secEl?.dataset.sec); if (!s) return;
  const v = e.target.closest('[data-send-pick]');
  if (v) { const a = v.dataset.sendPick; return a ? qSend(s.msg(a), [[s.id, a]], c) : undefined; }
  if (BV.click(e, c, s, secEl, BV.chosen(s))) return;
  const b = e.target.closest('[data-ans]'); if (!b) return;
  const a = b.dataset.ans;
  if (c.secs.length === 1) return qSend(s.msg(a), [[s.id, a]], c);
  if (qPicks.get(s.id) === a) qPicks.delete(s.id); else qPicks.set(s.id, a);
  qRender();
}
async function onQSubmit(e) {
  e.preventDefault();
  if (e.target.matches('.q-explain')) { DX.submit(e); return; }
  const inp = e.target.querySelector('input'), v = inp.value.trim(), d = dictPrefixOf(inp); // dictated answer: "[voice]" at the start
  const c = qCards[e.target.closest('[data-card]')?.dataset.card], s = c?.secs.find((x) => x.id === e.target.closest('[data-sec]').dataset.sec);
  if (!(v || fpList(inp.id).length) || !s) return;
  Object.assign(BV.S(s), { open: true }); BV.typed(s, inp.value); // kept if the send fails
  if (await qSend(d.prefix + s.msg(v), [[s.id, v || i18n.t('ui.piece_jointe_2')]], c, d.prefix ? d.fixes : [], inp)) { dictClear(inp); return; }
  // not sent: the card was rewritten when it came back; the typed answer returns to its field
  const back = [...document.querySelectorAll(`[data-card="${CSS.escape(c.key)}"] [data-sec="${CSS.escape(s.id)}"] .q-reply`)].find((f) => f.isConnected);
  const bi = back?.querySelector('input');
  if (bi) { back.hidden = false; if (bi !== inp) bi.value = inp.value; bi.focus({ preventScroll: true }); } // same field when the card was patched in place
}

function decisionsInit() {
  DX.init();
  pendBtn.addEventListener('click', (e) => { e.stopPropagation(); pendGo(); });
  $('#questions').addEventListener('click', onQClick); $('#questions').addEventListener('submit', onQSubmit);
  $('#questions').addEventListener('click', onAdClick); $('#questions').addEventListener('input', onAdInput);
  world.addEventListener('click', (e) => { if (e.target.closest('.dwin-body')) onQClick(e); });
  world.addEventListener('submit', (e) => { if (e.target.closest('.dwin-body')) onQSubmit(e); });
}
