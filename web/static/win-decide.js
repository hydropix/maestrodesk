'use strict';
/* MaestroDesk: "To decide" window (list, chantier pane, answers sent together, what leaves and comes back). Loaded before
   app.js, whose names it uses at the call only; app.js calls decideInit() to add the listeners. */

// ---------- TO DECIDE: one window in two panes (docs/registry-desk.md) ----------
// Singleton AD_ID (wins type 'decide'): on the left the chantiers (registry items sharing `chantier`) then the decisions
// alone (worker questions included); on the right the selected chantier (one block per decision, sent in one message)
// or the decision alone (cardHtml → decision-view.js). Opened by itself when a decision is ready (dec.seen, shared between PCs),
// without taking the view nor the focus; closing or folding is not answering ("Pending (n)" list in the header).
// Box cards keep the key d:<key> (absent Director, Director boxes); taken out, they open this window at that key.
// Slate tray around the "To decide" window (.ad-tray, docs/registry-desk.md#slate-tray): AD_RIM = its width on the sides
// and bottom, then on top (engraved name); counted in the automatic placement (adPlace) so it stays off fields and screen edges
const AD_RIM = [14, 42];
const adPlace = (w, h) => { const [x, y] = winPlace(w + 2 * AD_RIM[0], h + AD_RIM[0] + AD_RIM[1]); return [x + AD_RIM[0], y + AD_RIM[1]]; };
const AD_W = 1240, AD_H = 780, DEC_DONE_MS = 1600, DEC_EMPTY_MS = 8000, DEC_SENT_TTL = 2 * 3600e3;
const decId = (key) => 'd:' + key; // key of a decision's box card (no window of its own any more)
const adPick = new Map();  // decision key → answer chosen in a chantier block (default: the recommendation)
const adSkip = new Set();  // decision keys unticked in a chantier block (left pending)
const adOther = new Map(); // decision key → free answer typed in a chantier block ("Other…")
// Answers on their way to the Producer (decision keys): out of "To decide" as soon as sent, back if the send fails
// (decLeave / decBack); once sent, dec.sent and the server mark take over (no flicker until the registry closes them)
const decSending = new Set();
let decLeftAt = -1e9; // last departure (dblSend)
const AD_OTHER = '@other@'; // choice "Other…" of a block (an answer text never takes this form)
// Stray layout entries of a box card taken out (mbOpen / boxTake prepare a place for its key): no window d:<key> any more
function decStray(key) { const id = decId(key); if (!objs.has(id)) { delete wins[id]; delete pos[id]; order = order.filter((o) => o !== id); } }
// Decisions shown: not answered (server mark or this desk's own)
const adItems = () => decItems().filter((c) => !decSent(c.key));
const chTitle = (c) => c.chT || c.ch;
// { chantiers: [{id: 'c:<key>', ch, title, items}], singles: [cards] }; a chantier keeps the order of its oldest decision
function adGroups(items = adItems()) {
  const by = new Map(), singles = [];
  for (const c of items) {
    if (!c.ch) { singles.push(c); continue; }
    if (!by.has(c.ch)) by.set(c.ch, { id: 'c:' + c.ch, ch: c.ch, title: chTitle(c), items: [] });
    by.get(c.ch).items.push(c);
  }
  return { chantiers: [...by.values()], singles };
}
// Selection target of a decision key: its chantier if it has one
function adTarget(key) { const c = decItems().find((x) => x.key === key); return c?.ch ? 'c:' + c.ch : key; }
const adIds = (g) => [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)];
function adSel(g = adGroups()) {
  const sel = wins[AD_ID]?.sel, ids = [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)];
  if (ids.includes(sel)) return sel;
  // worker question taken over in the registry (same task): the selection follows it (renderAd runs before autoDecs)
  return adHeir(sel) || ids[0] || null;
}
function adHeir(sel) { const to = typeof sel === 'string' && sel.startsWith('t:') && decItems().find((c) => c.task && 't:' + c.task === sel); return to && !decSent(to.key) ? adTarget(to.key) : null; }
function openDecWin(key, restore, auto) {
  if (key) decStray(key);
  if (isPhone()) { if (!auto) { phOpen('questions'); if (key) phDecide(adTarget(key)); } return; }
  const to = key ? adTarget(key) : null;
  if (objs.has(AD_ID)) {
    const w = wins[AD_ID], g = adGroups(), valid = [...g.chantiers.map((x) => x.id), ...g.singles.map((c) => c.key)].includes(w.sel);
    if (to && (!auto || !valid)) { w.sel = to; ad.sig = ''; clearTimeout(ad.done?.timer); ad.done = null; save(); }
    if (key) boxPrune((it) => it.k === 'dec' && it.id === key); // opened here: no longer in the box
    if (auto) { if (!w.min) { w.unseen = true; ad.el.classList.add('unseen'); focusGuard(AD_ID); toFront(AD_ID); save(); wave(AD_ID); } } else refocus(AD_ID);
    renderAd();
    return;
  }
  const old = wins[AD_ID], w = memoSize(AD_ID, 'w', AD_W), h = memoSize(AD_ID, 'h', AD_H);
  wins[AD_ID] = { type: 'decide', w, h, sel: to || old?.sel || undefined, min: old?.min || undefined, unseen: old?.unseen || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win adwin ad-tray';
  el.setAttribute('aria-label', i18n.t('html.a_decider'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  // .ad-rim: transparent hit area under the slate tray (box-shadow is not clickable): grabbing the tray moves the window
  el.innerHTML = `<div class="ad-rim" aria-hidden="true"></div><div class="win-bar ad-band"><div class="eng ad-eng" aria-hidden="true">${i18n.t('html.a_decider')}</div>${winTile('dec')}
    <div class="win-t"><div class="lbl ad-kind">${i18n.t('html.a_decider')}</div><div class="win-name">${i18n.t('ui.ad_titre')}</div></div>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_d')}" title="${i18n.t('ui.fermer_reste_en_attente_en_attente')}">×</button></div>
    <div class="ad-body"><nav class="ad-list" data-scroll aria-label="${i18n.t('html.a_decider')}"></nav><div class="ad-pane dwin-body" data-scroll></div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  ad.el = el; ad.sig = ''; ad.lsig = ''; ad.done = null;
  register(AD_ID, el, () => (restore ? null : memoPlace(AD_ID, w, h)) || adPlace(w, h));
  winEnter(AD_ID, restore, auto, false);
  arrived(AD_ID, auto, restore);
  if (key) boxPrune((it) => it.k === 'dec' && it.id === key);
  queueMicrotask(() => { if (D) renderAd(); }); // restoration: D declared further below
}
// Row of the left list: chantier (title, "n decisions · age", count) or decision alone (title, origin · age)
// sub: HTML (adMeta)
function adRowHtml(id, title, sub, n, on) {
  return `<button type="button" class="ad-row${on ? ' on' : ''}" data-ad-sel="${esc(id)}" aria-current="${on}"><span class="ad-row-t"><b>${esc(title)}</b><small>${sub}</small></span>${n ? `<span class="ad-row-n">${n}</span>` : ''}</button>`;
}
const nDec = (n) => (i18n.many(n) ? i18n.t('ui.n_decisions_d', n) : i18n.t('ui.n_decision_d', n));
const oldestAge = (cs) => { const c = [...cs].sort((a, b) => (b.days ?? -1) - (a.days ?? -1))[0]; return c?.age || ''; };
// Ages of "To decide" (task questions: seconds, then minutes) in their own span: renderAd compares the HTML without
// them and only updates their text, so the list and the pane (pictures, open details, radios) are not rebuilt every reading
const adAge = (a) => (a ? `<span class="ad-age">${esc(a)}</span>` : '');
// Meta line: text parts escaped, { age } parts in an adAge span, empty ones dropped
const adMeta = (...parts) => parts.filter((x) => x && (typeof x === 'string' || x.age)).map((x) => (typeof x === 'string' ? esc(x) : adAge(x.age))).join(' · ');
const AD_AGE_RE = /<span class="ad-age">([^<]*)<\/span>/g;
const unesc = (h) => { const t = document.createElement('textarea'); t.innerHTML = h; return t.value; };
// Writes el.innerHTML only if the HTML without the ages changed (key kept in st[k]); otherwise updates the ages in place
function adPatch(el, html, st, k) {
  const key = html.replace(AD_AGE_RE, '');
  if (key !== st[k]) { st[k] = key; domPatch(el, html); return true; }
  const ages = [...html.matchAll(AD_AGE_RE)].map((m) => unesc(m[1])), spans = el.querySelectorAll('span.ad-age');
  ages.forEach((a, i) => setText(spans[i], a));
  return false;
}
function adListHtml(g, sel) {
  return (g.chantiers.length ? `<div class="lbl ad-sec">${i18n.t('ui.ad_chantiers')}</div>` + g.chantiers.map((x) => adRowHtml(x.id, x.title, DX.tag(x.items) + adMeta(nDec(x.items.length), { age: oldestAge(x.items) }), x.items.length, x.id === sel)).join('') : '') +
    (g.singles.length ? `<div class="lbl ad-sec">${i18n.t('ui.ad_seules')}</div>` + g.singles.map((c) => adRowHtml(c.key, c.title, DX.tag([c]) + adMeta(c.meta, { age: c.age }), 0, c.key === sel)).join('') : '') ||
    `<div class="win-msg">${i18n.t('ui.rien_a_decider')}</div>`;
}
// Answer of a chantier block: ticked and an answer chosen (option, recommendation or free text)
function adRecAns(c) { const s = c.secs[0], o = s.opts.find((x) => x.rec); return o ? ansOf(o) : !s.opts.length && s.reco ? i18n.t('ui.je_suis_ta_recommandation_ze') : ''; }
// Choice of a block; one that is no longer among the answers (question rewritten since, choice of a former load) is not one
function adPicked(c) {
  const p = adPick.get(c.key), s = c.secs[0];
  return p === AD_OTHER || p === '' || s.opts.some((o) => ansOf(o) === p) || (p && !s.opts.length && s.reco) ? p : adRecAns(c);
}
function adAns(c) {
  const p = adPicked(c);
  return p === AD_OTHER ? (adOther.get(c.key) || '').trim() : p;
}
const adOn = (c) => !adSkip.has(c.key) && !!adAns(c) && (decFree(c.key) == null || adPick.has(c.key)); // free answer sent: only a new choice
const loopImg = (id, i) => `/api/loop/image?id=${encodeURIComponent(id)}&i=${i}`; // picture of an option of the registry
// Block of a decision in the chantier pane: tick, question, options as radios (recommended preselected) or pictures,
// "Other…" with a free answer, details (task window)
// scope: 'w' window, 'p' phone list — radio names unique per container (one document = one radio group per name:
// the hidden #questions list would otherwise uncheck the window's preselected option)
function adBlockHtml(c, scope = 'w') {
  const s = c.secs[0], pick = adPicked(c), on = adOn(c), k = esc(c.key), m = BV.model(s), pics = !BV.isPlain(m); // pictures: same stage as a decision alone
  const radio = (a, label, extra = '') => `<label class="ad-opt${pick === a ? ' on' : ''}"><input type="radio" name="adp-${scope}-${k}" data-adpick="${esc(a)}" ${pick === a ? 'checked' : ''}>${label}${extra}</label>`;
  const mark = (o) => (o.mark ? ` <span class="bv-tag">${BV.markText(o.mark)}</span>` : '');
  const opts = pics && s.opts.length ? ''
    : s.opts.length ? s.opts.map((o) => radio(ansOf(o), `<span class="q-opt-k">${esc(o.key)}</span><span class="ad-opt-l">${inline(o.label)}${mark(o)}${o.desc ? `<small>${inline(o.desc)}</small>` : ''}</span>`, o.rec ? '<span class="q-opt-rec">' + i18n.t('ui.recommande') + '</span>' : '')).join('')
      : s.reco ? radio(i18n.t('ui.je_suis_ta_recommandation_ze'), `<span class="ad-opt-l">${i18n.t('ui.suivre_la_recommandation')}</span>`) : '';
  const other = pick === AD_OTHER;
  return `<div class="ad-blk${on ? '' : ' off'}" data-blk="${k}">
    <div class="ad-blk-h"><input type="checkbox" class="ad-inc" data-inc aria-label="${i18n.t('ui.ad_inclure')}" ${on ? 'checked' : ''}><div class="ad-blk-q">
      <div class="q-text b-mae">${qMd(s.text)}</div>${s.recoLine ? `<div class="l-reco">${i18n.t('ui.recommandation_2', inline(s.recoLine))}</div>` : ''}<div class="bv-slot">${DX.notes(c)}</div>${s.dv && !pics ? dvHtml(...s.dv) : ''}
      <div class="lbl ad-blk-m">${adMeta(c.meta, { age: c.age })}${c.task ? ' · ' + taskLink(c.task) : ''}</div></div></div>
    ${pics ? `<div class="bv-slot">${BV.banner(m)}</div><div class="bv-media">${BV.media(s, pick, 'data-adpick')}</div><div class="bv-slot">${BV.more(s)}</div>` : ''}
    <div class="ad-opts">${opts}${radio(AD_OTHER, `<span class="ad-opt-l">${i18n.t('ui.autre')}</span>`)}
      <input class="ad-other" data-adother autocomplete="off" placeholder="${i18n.t('ui.ta_reponse')}" value="${esc(adOther.get(c.key) || '')}"${other ? '' : ' hidden'}>${DX.btn(s, 'q-more')}${DX.form(s)}</div>
  </div>`;
}
const adTodos = (ch) => todoItems().filter((l) => l.chantier === ch);
function adChHtml(x, scope = 'w') {
  const on = x.items.filter(adOn).length, left = x.items.length - on, projs = [...new Set(x.items.map((c) => c.proj).filter(Boolean))];
  const todos = adTodos(x.ch).length;
  return `<div class="ad-ch" data-ch="${esc(x.ch)}"><div class="ad-ch-h"><div class="ad-ch-t">${esc(x.title)}</div>
      <div class="lbl ad-ch-m">${adMeta(nDec(x.items.length), projs.join(', '), { age: oldestAge(x.items) })}</div></div>
    ${todos ? `<button type="button" class="ad-todo-link" data-af-ch="${esc(x.ch)}">${i18n.t('ui.ad_a_faire_liees', todos)} ›</button>` : ''}
    ${x.items.map((c) => adBlockHtml(c, scope)).join('')}
    <div class="ad-foot"><span class="lbl ad-count">${i18n.t('ui.ad_cochees', on, left)}</span>
      <button type="button" class="key" data-ad-reco>${i18n.t('ui.ad_suivre_les_recommandations')}</button>
      <button type="button" class="key hot" data-ad-send ${on ? '' : 'disabled'}>${i18n.t('ui.ad_valider_la_selection', on)}</button></div></div>`;
}
function adPaneHtml(g, sel) {
  if (ad.done) return `<div class="dwin-ok" role="status"><span aria-hidden="true">✓</span><b>${esc(ad.done.title)}</b><small>${esc(ad.done.small)}</small></div>`;
  const x = g.chantiers.find((y) => y.id === sel);
  if (x) return adChHtml(x);
  const c = g.singles.find((y) => y.key === sel);
  if (c) return `<div class="ad-one">${cardHtml(c)}</div>`;
  return adAllHtml(); // until the window goes (renderAd)
}
// Nothing left to decide (window and phone list): "answers sent" while the Producer has not closed them yet, and a way
// to the things to do
function adAllHtml() {
  const todo = todoItems().length;
  return `<div class="dwin-ok ad-all" role="status"><span aria-hidden="true">✓</span><b>${i18n.t('ui.ad_plus_rien')}</b>${decItems().length ? `<small>${i18n.t('ui.reponses_envoyees_au_producer')}</small>` : ''}${todo ? `<button type="button" class="ad-todo-link" data-af-ch="">${i18n.t('ui.ad_a_faire_n', todo)} ›</button>` : ''}</div>`;
}
function renderAd() {
  if (!ad.el || !D) return;
  const g = adGroups(), sel = adSel(g), n = g.chantiers.reduce((a, x) => a + x.items.length, 0) + g.singles.length;
  // Nothing left to decide: "nothing left to decide" in the pane, the window goes after DEC_GONE reads (a registry
  // read during its write closes nothing) and at least DEC_EMPTY_MS (time to read it); it comes back with the next decision
  if (!n && !ad.done) {
    if (ad.emptyOf !== D) { ad.emptyOf = D; ad.empty++; } // counted once per read
    ad.emptyAt ||= Date.now();
    if (ad.empty >= DEC_GONE && Date.now() - ad.emptyAt >= DEC_EMPTY_MS) { closeWin(AD_ID); return; }
  } else { ad.empty = 0; ad.emptyAt = 0; }
  if (wins[AD_ID] && sel && wins[AD_ID].sel !== sel) { wins[AD_ID].sel = sel; save(); }
  setText(ad.el.querySelector('.ad-kind'), `${i18n.t('html.a_decider')} · ${n}`);
  const list = ad.el.querySelector('.ad-list'), pane = ad.el.querySelector('.ad-pane');
  adPatch(list, adListHtml(g, sel), ad, 'lsig');
  BV.pull(pane);
  if (adTyping(pane)) return; // left in place
  if (pane.dataset.sel !== (sel || '')) { pane.replaceChildren(); ad.sig = ''; } // another decision: no field, picture nor video of the one before
  const top = ad.sig && pane.dataset.sel === sel ? pane.scrollTop : 0;
  if (!adPatch(pane, adPaneHtml(g, sel), ad, 'sig')) return;
  pane.dataset.sel = sel || ''; pane.scrollTop = top;
  BV.after(pane);
}
// Text being typed or dictated in the pane (or the phone list): not rewritten meanwhile
function adTyping(el) { const a = document.activeElement; return dictBusyIn(el) || (el.contains(a) && a.matches('input:not([type=radio]):not([type=checkbox]),textarea')); }
// Next row when the one shown leaves: the one below, else above
const adNext = (before, now, sel) => { const i = before.indexOf(sel); return before.slice(i + 1).find((id) => now.includes(id)) || before.slice(0, Math.max(i, 0)).reverse().find((id) => now.includes(id)); };
// Chantier pane: one message, one line per decision ticked; each one marked answered (dsig) and confirmed
async function adSend(ch, reco) {
  const x = adGroups().chantiers.find((y) => y.ch === ch); if (!x) return;
  if (reco) for (const c of x.items) { if (decFree(c.key) != null) continue; const a = adRecAns(c); if (a) { adPick.set(c.key, a); adSkip.delete(c.key); } else adSkip.add(c.key); }
  const go = x.items.filter(adOn); if (!go.length) { renderAd(); return; }
  // words of one's own: these cards stay, with them; the others leave the window at once
  const ans = go.map(adAns), free = go.map((c) => adPicked(c) === AD_OTHER), keys = go.filter((c, i) => !free[i]).map((c) => c.key);
  const lines = go.map((c, i) => '· ' + c.secs[0].msg(ans[i]));
  const text = (i18n.many(go.length) ? i18n.t('ui.ad_lot', ch, go.length) : i18n.t('ui.ad_lot_1', ch)) + '\n' + lines.join('\n');
  const a = document.activeElement; if (a?.matches?.('[data-adother]')) a.blur();
  if (keys.length) decLeave(keys); // the choices (adPick / adOther) are kept until the send succeeds
  if (!await send(text, false, null, go.flatMap((c, i) => extAns(c.secs, [[c.secs[0].id, ans[i]]])), true, go.map(decCard))) { if (keys.length) decBack(keys); return; }
  go.forEach((c, i) => {
    const s = c.secs[0];
    qAnswered.set(s.id, { a: ans[i], sig: qSig(s) });
    decAnswered(c, true, free[i] ? ans[i] : undefined);
    adPick.delete(c.key); adOther.delete(c.key); adSkip.delete(c.key);
  });
  for (const k of keys) decSending.delete(k);
  BV.save();
  qRender(); renderPend(); // counter at once (decAnswered quiet: no decClosed)
}
// Answer leaving (Enter, option, "Other…", chantier batch): the decision leaves "To decide" before the send ends;
// the pane goes to the next row (the one below, else above), or to "all answered". The field typed in belongs to the
// decision that leaves: blurred, otherwise renderAd keeps the pane in place (typing guard)
function decLeave(keys) {
  const before = adIds(adGroups()), sel = wins[AD_ID]?.sel;
  for (const k of keys) decSending.add(k);
  decLeftAt = performance.now();
  if (ad.el) {
    const a = document.activeElement; if (ad.el.contains(a)) a.blur();
    clearTimeout(ad.done?.timer); ad.done = null;
    const now = adIds(adGroups());
    if (wins[AD_ID] && !now.includes(sel)) { wins[AD_ID].sel = adNext(before, now, sel) || undefined; save(); }
  }
  if (isPhone()) { const a = document.activeElement; if ($('#questions').contains(a)) a.blur(); phDec = adNext(before, adIds(adGroups()), phDec) || phDec; }
  qRender(); renderPend();
  if (isPhone()) phRender(); // rank in the title of the panel
}
// Send failed: the decisions come back (selected in the window, choices kept) with a message
function decBack(keys) {
  for (const k of keys) decSending.delete(k);
  if (wins[AD_ID] && keys.length) { wins[AD_ID].sel = adTarget(keys[0]); save(); }
  if (keys.length) phDec = adTarget(keys[0]);
  qRender(); renderPend();
  if (isPhone()) phRender();
  const t = $('#toast'), why = t.hidden ? '' : t.textContent; // reason given by send() (refused, session expired…) kept after ours
  toast(why ? `${i18n.t('ui.ad_non_envoyee')} ${why}` : i18n.t('ui.ad_non_envoyee'));
}
// Confirmation in the right pane, then the next item (the window closes if nothing is left)
function adDone(title, small) {
  if (!ad.el) return;
  clearTimeout(ad.done?.timer);
  ad.done = { title, small, timer: setTimeout(() => { ad.done = null; ad.sig = ''; renderAd(); }, DEC_DONE_MS) };
  ad.sig = ''; renderAd();
}
function onAdClick(e) {
  if (dblSend(e)) return;
  const row = e.target.closest('[data-ad-sel]');
  if (row && isPhone()) { phDecide(row.dataset.adSel); return; }
  if (row && wins[AD_ID]) { const a = document.activeElement; if (ad.el.contains(a) && a !== row) a.blur(); wins[AD_ID].sel = row.dataset.adSel; clearTimeout(ad.done?.timer); ad.done = null; ad.sig = ''; save(); renderAd(); return; }
  const af = e.target.closest('[data-af-ch]'); if (af) { openTodoWin(false, null, af.dataset.afCh); return; }
  const chEl = e.target.closest('[data-ch]'); if (!chEl) return;
  const ch = chEl.dataset.ch;
  if (e.target.closest('[data-ad-send]')) return adSend(ch, false);
  if (e.target.closest('[data-ad-reco]')) return adSend(ch, true);
  const blk = e.target.closest('[data-blk]'); if (!blk) return;
  const key = blk.dataset.blk, c = decItems().find((y) => y.key === key); if (!c) return;
  if (BV.click(e, c, c.secs[0], blk, adPicked(c))) return;
  const inc = e.target.closest('[data-inc]');
  if (inc) { if (inc.checked) { adSkip.delete(key); if (!adAns(c)) adPick.set(key, AD_OTHER); else if (!adOn(c)) adPick.set(key, adPicked(c)); } else adSkip.add(key); adRefresh(blk); return; }
  const p = e.target.closest('[data-adpick]');
  if (p) {
    BV.hold(blk, c.secs[0]);
    adPick.set(key, p.dataset.adpick); adSkip.delete(key);
    adRefresh(blk);
    if (p.dataset.adpick === AD_OTHER) blk.querySelector('[data-adother]')?.focus({ preventScroll: true });
  }
}
// Rewrites the pane (or the phone list) after a choice; the typed "Other…" text is kept (adOther)
function adRefresh(blk) { BV.save(); const a = document.activeElement, box = blk?.closest('#questions') || ad.el; if (box?.contains(a) && a.matches('[data-adother]')) a.blur(); qRender(); }
function onAdInput(e) {
  const inp = e.target.closest('[data-adother]'); if (!inp) return;
  const key = inp.closest('[data-blk]')?.dataset.blk; if (!key) return;
  adOther.set(key, inp.value); adPick.set(key, AD_OTHER); adSkip.delete(key); BV.save();
  const chEl = inp.closest('[data-ch]'), x = chEl && adGroups().chantiers.find((y) => y.ch === chEl.dataset.ch); if (!x) return;
  const on = x.items.filter(adOn).length; // counts and button updated without rewriting the field being typed
  chEl.querySelector('.ad-count').textContent = i18n.t('ui.ad_cochees', on, x.items.length - on);
  const b = chEl.querySelector('[data-ad-send]'); b.disabled = !on; b.textContent = i18n.t('ui.ad_valider_la_selection', on);
  const box = inp.closest('[data-blk]'); box.classList.toggle('off', !adOn(x.items.find((c) => c.key === key))); box.querySelector('[data-inc]').checked = !box.classList.contains('off');
}

function decideInit() {
  world.addEventListener('click', (e) => { if (e.target.closest('.adwin:not(.afwin)')) onAdClick(e); });
  world.addEventListener('input', (e) => { if (e.target.closest('.adwin:not(.afwin)')) onAdInput(e); });
  world.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches?.('.adwin [data-adother]')) { e.preventDefault(); const ch = e.target.closest('[data-ch]')?.dataset.ch; if (ch) adSend(ch, false); } });
}
