'use strict';
/* MaestroDesk: "To do" window (list, steps, question, mark done, drop) and its button in the console header. Loaded before
   app.js, whose names it uses at the call only; app.js calls todoInit() to add the listeners. */

// ---------- TO DO: things the Director has to do (registry `kind: "action"` + `steps`; docs/registry-desk.md) ----------
// Singleton AF_ID (wins type 'todo'), opened only by the Director ("To do (n)" button of the console header, phone
// menu); never by itself; can stay open, folded. Left: grouped by chantier, then "without chantier"; right: steps
// (ticked = shared by every browser, POST /api/todo/step), linked decisions of the chantier, "A question…", "Mark done"
// and "Drop…" (optional why, then "Confirm the drop"): message to the Producer + the answered mark of the item, it
// leaves every desk until the Producer closes it (`done` / `dropped`: the desk never writes the registry).
const AF_W = 980, AF_H = 640;
// "Why" and "A question…": same multi-line field with microphone as elsewhere (dictField + textarea). What is typed is a
// draft kept per field id across renders and reloads, like the "Other…" field of a decision card.
const AF_FIELDS = '.af-ask textarea, .af-drop textarea', AF_LS = 'maestro.todo-drafts', AF_KEEP = 7 * 86400e3;
const afDrafts = new Map(); // field id → {v, at}
function todoKeep(id, v) {
  if ((afDrafts.get(id)?.v || '') === v) return;
  if (v) afDrafts.set(id, { v, at: Date.now() }); else afDrafts.delete(id);
  try { if (afDrafts.size) localStorage.setItem(AF_LS, JSON.stringify(Object.fromEntries(afDrafts))); else localStorage.removeItem(AF_LS); } catch (e) { /* full or private: this page only */ }
}
function todoLoadDrafts() {
  try { for (const [id, d] of Object.entries(JSON.parse(localStorage.getItem(AF_LS) || '{}'))) if (Date.now() - d.at < AF_KEEP) afDrafts.set(id, d); } catch (e) { /* unreadable: none */ }
}
// The fields on screen are the truth (dictation writes there without an event): read before a render, written after it
const todoPull = (root) => { for (const t of root.querySelectorAll(AF_FIELDS)) todoKeep(t.id, t.value); };
function todoFill(root) {
  for (const t of root.querySelectorAll(AF_FIELDS)) {
    t.value = afDrafts.get(t.id)?.v || '';
    if (t.value && t.offsetParent) autosize(t); // a hidden field has no height to measure
  }
}
// Sent: no draft left, and the field emptied before the next render reads it
function todoSent(inp) {
  const now = document.getElementById(inp.id);
  dictClear(inp); inp.value = ''; if (now) now.value = '';
  todoKeep(inp.id, ''); inp.blur(); // a focused field freezes the pane (renderTodo)
}
const todoItems = () => (D?.open_loops || []).filter((l) => l.kind && !decSent('l:' + l.id));
const todoTitle = (l) => l.label || String(l.question || '').split('\n')[0].trim() || l.id;
const todoDone = (l) => (l.steps_done || []).length;
function openTodoWin(restore, id, ch) {
  const pick = id || (ch && todoItems().find((l) => l.chantier === ch)?.id);
  if (objs.has(AF_ID)) {
    if (pick) { wins[AF_ID].sel = pick; wins[AF_ID].detail = true; af.sig = ''; af.ask = false; af.drop = false; save(); }
    if (isPhone()) { phOpen(AF_ID); renderTodo(); return; }
    refocus(AF_ID); renderTodo(); return;
  }
  const old = wins[AF_ID], w = memoSize(AF_ID, 'w', AF_W), h = memoSize(AF_ID, 'h', AF_H);
  wins[AF_ID] = { type: 'todo', w, h, sel: pick || old?.sel || undefined, detail: pick ? true : undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win adwin afwin';
  el.setAttribute('aria-label', i18n.t('ui.af_a_faire'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar ad-band">${winTile('report')}
    <div class="win-t"><div class="lbl ad-kind">${i18n.t('ui.af_a_faire')}</div><div class="win-name">${i18n.t('ui.af_pour_toi')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_c1')}">×</button></div>
    <div class="ad-body"><nav class="ad-list" data-scroll aria-label="${i18n.t('ui.af_a_faire')}"></nav><div class="ad-pane af-pane" data-scroll></div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  af.el = el; af.sig = ''; af.lsig = ''; af.ask = false; af.drop = false;
  register(AF_ID, el, () => (restore ? null : memoPlace(AF_ID, w, h)) || winPlace(w, h));
  winEnter(AF_ID, restore, false); // opened by the Director
  if (!restore) phOpen(AF_ID);
  queueMicrotask(() => { if (D) renderTodo(); });
}
function todoGroups(items = todoItems()) {
  const by = new Map(), none = [];
  for (const l of items) {
    if (!l.chantier) { none.push(l); continue; }
    if (!by.has(l.chantier)) by.set(l.chantier, { ch: l.chantier, title: l.chantier_titre || l.chantier, items: [] });
    by.get(l.chantier).items.push(l);
  }
  return { chantiers: [...by.values()], none };
}
function todoSel(items = todoItems()) { const s = wins[AF_ID]?.sel; return items.some((l) => l.id === s) ? s : items[0]?.id || null; }
function todoRowHtml(l, on) {
  const n = (l.steps || []).length, k = todoDone(l);
  return `<button type="button" class="ad-row${on ? ' on' : ''}" data-af-sel="${esc(l.id)}" aria-current="${on}"><span class="ad-row-t"><b>${esc(todoTitle(l))}</b>` +
    `<small>${esc([l.project, loopAge(l)].filter(Boolean).join(' · '))}</small></span>${n ? `<span class="ad-row-n${k === n ? ' full' : ''}">${k}/${n}</span>` : ''}</button>`;
}
function todoListHtml(g, sel) {
  return g.chantiers.map((x) => `<div class="af-ch">${esc(x.title)}</div>` + x.items.map((l) => todoRowHtml(l, l.id === sel)).join('')).join('') +
    (g.none.length ? `<div class="lbl ad-sec">${i18n.t('ui.af_sans_chantier')}</div>` + g.none.map((l) => todoRowHtml(l, l.id === sel)).join('') : '') ||
    `<div class="win-msg">${i18n.t('ui.af_rien_a_faire')}</div>`;
}
function todoPaneHtml(l) {
  if (!l) return `<div class="win-msg">${i18n.t('ui.af_rien_a_faire')}</div>`;
  const steps = l.steps || [], done = new Set(l.steps_done || []);
  const decs = l.chantier ? adItems().filter((c) => c.ch === l.chantier) : [];
  const chT = l.chantier_titre || l.chantier;
  const meta = [l.project, l.machine && machShort(l.machine), loopAge(l), l.due && i18n.t('ui.af_pour_le', l.due)].filter(Boolean).join(' · ');
  return `<div class="af-one" data-af="${esc(l.id)}"><button type="button" class="q-more af-back" data-af-back>‹ ${i18n.t('ui.af_a_faire')}</button><div class="ad-ch-t">${esc(todoTitle(l))}</div><div class="lbl ad-ch-m">${esc(meta)}</div>
    ${l.label && l.question ? `<div class="q-text b-mae af-q">${qMd(l.question)}</div>` : ''}
    ${steps.length ? `<div class="lbl af-h">${i18n.t('ui.af_consignes')} <span class="af-prog">${done.size}/${steps.length}</span></div><ol class="af-steps">${steps.map((s, i) =>
      `<li><div class="af-step${done.has(i) ? ' on' : ''}"><input type="checkbox" data-step="${i}" aria-labelledby="af-s-${esc(l.id)}-${i}" ${done.has(i) ? 'checked' : ''}><div class="af-st" id="af-s-${esc(l.id)}-${i}">${md(s)}</div></div></li>`).join('')}</ol>` : ''}
    ${decs.length ? `<button type="button" class="af-link" data-ad-ch="${esc(l.chantier)}"><span class="lbl">${i18n.t('ui.af_chantier', esc(chT))}</span><span>${esc(nDec(decs.length))} ${i18n.t('ui.af_en_attente')}</span><b>${i18n.t('ui.af_ouvrir')} ›</b></button>` : ''}
    ${l.task_id ? `<div class="af-task">${taskLink(l.task_id)}</div>` : ''}
    <form class="af-drop"${af.drop ? '' : ' hidden'}><label class="sr" for="af-w-${esc(l.id)}">${i18n.t('ui.af_pourquoi')}</label>${dictField('reply', `<textarea id="af-w-${esc(l.id)}" rows="2" maxlength="20000" placeholder="${i18n.t('ui.af_pourquoi')}"></textarea>`)}<button type="button" class="key" data-af-drop-no>${i18n.t('ui.annuler')}</button><button class="key hot">${i18n.t('ui.af_confirmer_abandon')}</button></form>
    <form class="af-ask"${af.ask ? '' : ' hidden'}><label class="sr" for="af-q-${esc(l.id)}">${i18n.t('ui.af_une_question')}</label>${dictField('reply', `<textarea id="af-q-${esc(l.id)}" rows="2" maxlength="20000" placeholder="${i18n.t('ui.af_ta_question')}"></textarea>`)}<button class="key hot">${i18n.t('ui.envoyer_ze')}</button></form>
    <div class="ad-foot"><button type="button" class="key" data-af-ask>${i18n.t('ui.af_une_question')}</button><button type="button" class="key" data-af-drop>${i18n.t('ui.af_abandonner')}</button><button type="button" class="key hot" data-af-done>${i18n.t('ui.af_marquer_fait')}</button></div></div>`;
}
function renderTodo() {
  renderTodoBtn();
  if (!af.el || !D) return;
  const items = todoItems(), g = todoGroups(items), sel = todoSel(items);
  if (wins[AF_ID] && sel && wins[AF_ID].sel !== sel) { wins[AF_ID].sel = sel; save(); }
  setText(af.el.querySelector('.ad-kind'), `${i18n.t('ui.af_a_faire')} · ${items.length}`);
  const list = af.el.querySelector('.ad-list'), pane = af.el.querySelector('.af-pane');
  const lh = todoListHtml(g, sel);
  if (lh !== af.lsig) { af.lsig = lh; list.innerHTML = lh; }
  af.el.classList.toggle('af-detail', !!wins[AF_ID]?.detail); // phone: list, then the detail of the chosen item
  const a = document.activeElement;
  if (dictBusyIn(pane) || (pane.contains(a) && a.matches('input:not([type=checkbox]),textarea'))) return;
  const ph = todoPaneHtml(items.find((l) => l.id === sel));
  if (ph === af.sig) return;
  const top = pane.dataset.sel === sel ? pane.scrollTop : 0;
  af.sig = ph; pane.dataset.sel = sel || '';
  todoPull(pane);
  pane.innerHTML = ph; todoFill(pane); pane.scrollTop = top;
}
// "To do (n)" next to "Pending (n)" in the console header (PC); phone: menu entry
const todoBtn = $('#c-todo');
function renderTodoBtn() {
  if (!D || !todoBtn) return;
  const n = todoItems().length;
  setProp(todoBtn, 'hidden', !n && !objs.has(AF_ID));
  setText(todoBtn.querySelector('b'), n);
  todoBtn.classList.toggle('none', !n);
}
async function todoStep(l, i, on) {
  const prev = l.steps_done || [];
  l.steps_done = on ? [...new Set([...prev, i])].sort((a, b) => a - b) : prev.filter((x) => x !== i);
  af.sig = ''; renderTodo();
  try { const r = await post('/api/todo/step', { id: l.id, i, done: on }); l.steps_done = r.steps_done || l.steps_done; }
  catch (err) { l.steps_done = prev; toast(i18n.t('ui.af_consigne_non_enregistree', err.message)); }
  af.sig = ''; renderTodo();
}
async function todoMarkDone(l, b) {
  b.disabled = true;
  const proj = l.project ? ' (' + l.project + ')' : '';
  if (!await send(i18n.t('ui.af_fait_msg', l.id, proj, todoTitle(l)), false, null, [todoTitle(l)], true)) { b.disabled = false; return; }
  const key = 'l:' + l.id;
  dec.sent[key] = Date.now(); save();
  decMark(key, l.dsig);
  toast(i18n.t('ui.af_marque_fait', todoTitle(l)));
  af.sig = ''; renderTodo(); renderPend();
}
// "Drop…" then "Confirm the drop": `Abandon : <id> (<projet>) — <titre>[ · Pourquoi : <why>]`, same answered mark as
// "Mark done". The Producer sets `dropped` and draws the consequences (a `loop … closed` promise is not run: events.md).
async function todoDrop(l, form) {
  const inp = form.querySelector('textarea'), v = inp.value.trim(), dp = dictPrefixOf(inp), b = form.querySelector('button.hot');
  const proj = l.project ? ' (' + l.project + ')' : '';
  b.disabled = true;
  const msg = i18n.t('ui.af_abandon_msg', l.id, proj, todoTitle(l)) + (v ? i18n.t('ui.af_abandon_pourquoi', v) : '');
  if (!await send(dp.prefix + msg, inp, dp.prefix ? dp.fixes : [], [todoTitle(l)], true)) { b.disabled = false; return; }
  todoSent(inp); // the next item must show
  const key = 'l:' + l.id;
  dec.sent[key] = Date.now(); save();
  decMark(key, l.dsig);
  toast(i18n.t('ui.af_marque_abandon', todoTitle(l)));
  af.drop = false; af.sig = ''; renderTodo(); renderPend();
}
function onTodoClick(e) {
  const row = e.target.closest('[data-af-sel]');
  if (row && wins[AF_ID]) { wins[AF_ID].sel = row.dataset.afSel; wins[AF_ID].detail = true; af.ask = false; af.drop = false; af.sig = ''; save(); renderTodo(); return; }
  const back = e.target.closest('[data-af-back]'); if (back && wins[AF_ID]) { delete wins[AF_ID].detail; save(); renderTodo(); return; }
  const chB = e.target.closest('[data-ad-ch]'); if (chB) { const c = adItems().find((x) => x.ch === chB.dataset.adCh); if (c) openDecWin(c.key); return; }
  const one = e.target.closest('[data-af]'); if (!one) return;
  const l = todoItems().find((x) => x.id === one.dataset.af); if (!l) return;
  const st = e.target.closest('[data-step]'); if (st) return todoStep(l, +st.dataset.step, st.checked);
  if (e.target.closest('[data-af-ask]')) { af.ask = !af.ask; af.drop = false; af.sig = ''; renderTodo(); if (af.ask) af.el?.querySelector('.af-ask textarea')?.focus({ preventScroll: true }); return; }
  if (e.target.closest('[data-af-drop]')) { af.drop = !af.drop; af.ask = false; af.sig = ''; renderTodo(); if (af.drop) af.el?.querySelector('.af-drop textarea')?.focus({ preventScroll: true }); return; }
  if (e.target.closest('[data-af-drop-no]')) { af.drop = false; af.sig = ''; renderTodo(); return; }
  const d = e.target.closest('[data-af-done]'); if (d) return todoMarkDone(l, d);
}
async function onTodoSubmit(e) {
  e.preventDefault();
  const inp = e.target.querySelector('textarea'), v = inp.value.trim(), dp = dictPrefixOf(inp);
  const l = todoItems().find((x) => x.id === e.target.closest('[data-af]')?.dataset.af);
  if (l && e.target.matches('.af-drop')) return todoDrop(l, e.target); // the why is optional
  if (!(v || fpList(inp.id).length) || !l) return;
  if (await send(dp.prefix + i18n.t('ui.af_question_msg', l.id, l.project ? ' (' + l.project + ')' : '', v), inp, dp.prefix ? dp.fixes : [], null, true)) { todoSent(inp); af.ask = false; af.sig = ''; renderTodo(); }
}

function todoInit() {
  todoBtn?.addEventListener('click', () => openTodoWin());
  world.addEventListener('click', (e) => { if (e.target.closest('.afwin')) onTodoClick(e); });
  world.addEventListener('submit', (e) => { if (e.target.closest('.afwin')) onTodoSubmit(e); });
  // Keys of the multi-line fields, as in the input box: Enter sends, Shift+Enter new line (phone keyboard: new line)
  world.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || (isPhone() && touchKb.matches) || !e.target.closest('.afwin') || !e.target.matches(AF_FIELDS)) return;
    e.preventDefault();
    const f = e.target.form; if (!f.querySelector('button.hot').disabled) f.requestSubmit();
  });
  world.addEventListener('input', (e) => { if (e.target.closest('.afwin') && e.target.matches(AF_FIELDS)) { autosize(e.target); todoKeep(e.target.id, e.target.value); } });
  addEventListener('pagehide', () => { if (af.el) todoPull(af.el); });
  todoLoadDrafts();
}
