'use strict';
/* MaestroDesk: asides of the desk (Ask button on a selected text, aside window, cost of a question). Loaded before app.js,
   whose names it uses at the call only; app.js calls asideInit() to put the button in the page and add the listeners. */

// ---------- Aside: parallel, disposable discussion about a selected text ----------
// Selection in the conversation, a task, a report, a document, the Memory or a question →
// small "Ask…" button → aside window. The thread exists only in the page: closing the
// window (or reloading) erases it; nothing goes to Maestro except via "Send to Maestro".
const ASIDE_SRC = '.chat .b-mae,.chat .b-user,.twin-body,.twin-ans,.rwin-body,.win-md,.win-pre,.mem-body,.q-text,.as-body';
const ASIDE_QUOTE = 4000, ASIDE_CTX = 40000;
const ASIDE_MODES = {
  haiku: [i18n.t('ui.haiku'), i18n.t('ui.haiku_rapide_tres_peu_couteux_contexte')],
  sonnet: [i18n.t('ui.sonnet'), i18n.t('ui.sonnet_pour_une_question_plus_difficile')],
  full: [i18n.t('ui.contexte_complet'), i18n.t('ui.contexte_complet_du_producer_une_branche')],
};
const asides = new Map(); // id -> {el, quote, source, history: [{q, a}], mode, busy}
WIN_KINDS.aside = { // never reopened: disposable
  pfx: 'a:', title: i18n.t('ui.aparte_2'), icon: 'note', restore: (id) => winForget(id), close: (id) => { asides.delete(id); },
};
let asideSeq = 0, asideSel = null;
const asideBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'key aside-btn', textContent: i18n.t('ui.demander'), hidden: true });
// Bounded context around the excerpt (long document: the part surrounding it)
function aroundQuote(text, quote) {
  text = String(text || '').trim();
  if (text.length <= ASIDE_CTX) return text;
  const i = Math.max(0, text.indexOf(quote.slice(0, 200)));
  const s = clamp(i - ASIDE_CTX / 2, 0, text.length - ASIDE_CTX);
  return (s ? '…' : '') + text.slice(s, s + ASIDE_CTX) + (s + ASIDE_CTX < text.length ? '…' : '');
}
const bubbleText = (el) => { const c = el.cloneNode(true); c.querySelectorAll('.ts').forEach((t) => t.remove()); return c.innerText.trim(); };
// Where the selection comes from: kind, title, task (context read by the server) or context text
function asideSource(node, quote) {
  const el = node.closest?.(ASIDE_SRC); if (!el) return null;
  const obj = el.closest('[data-obj]'), oid = obj?.dataset.obj || '', name = obj?.querySelector('.win-name')?.textContent || '';
  if (el.matches('.b-mae,.b-user') && el.parentElement === chatEl) {
    let ctx = (el.classList.contains('b-mae') ? i18n.t('ui.reponse_du_producer_c1') : i18n.t('ui.message_du_director_2')) + '\n' + bubbleText(el);
    if (el.classList.contains('b-mae')) { // the Director's question that came before
      let p = el.previousElementSibling;
      while (p && !p.classList.contains('b-user')) p = p.previousElementSibling;
      if (p) ctx = i18n.t('ui.message_du_director_2') + '\n' + bubbleText(p) + '\n\n' + ctx;
    }
    return { kind: 'chat', title: '', context: aroundQuote(ctx, quote), label: i18n.t('ui.conversation_c1') };
  }
  if (oid.startsWith('t:') || oid.startsWith('r:')) {
    const report = oid.startsWith('r:');
    return { kind: report ? 'report' : 'task', task: oid.slice(2), title: name, label: report ? i18n.t('ui.rapport_nom_c1', name) : i18n.t('ui.tache_nom_c1', name) };
  }
  if (el.classList.contains('as-body')) return { kind: 'aside', title: '', context: aroundQuote(el.innerText, quote), label: i18n.t('ui.aparte') };
  if (el.classList.contains('mem-body')) {
    const tab = obj?.querySelector('.mem-tab.on,.mem-tab[aria-selected="true"]')?.textContent || '';
    return { kind: 'mem', title: tab, context: aroundQuote(el.innerText, quote), label: i18n.t('ui.memoire') + (tab ? ' · ' + tab : '') };
  }
  if (el.classList.contains('q-text')) {
    const card = el.closest('.qcard,.card,section,article') || el;
    return { kind: 'q', title: '', context: aroundQuote(card.innerText, quote), label: i18n.t('ui.question_c1') };
  }
  return { kind: 'doc', title: name, context: aroundQuote(el.innerText, quote), label: i18n.t('ui.document_nom_c1', name) };
}
function asideCheck() {
  if (!modActive('aside')) { asideBtn.hidden = true; asideSel = null; return; } // aside module off: no « Demander… »
  const s = getSelection();
  const quote = s && !s.isCollapsed && s.rangeCount ? s.toString().trim() : '';
  if (quote.length < 2) { asideBtn.hidden = true; asideSel = null; return; }
  const r = s.getRangeAt(0), start = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentElement;
  const end = r.endContainer.nodeType === 1 ? r.endContainer : r.endContainer.parentElement;
  const src = start && asideSource(start, quote);
  if (!src || start.closest(ASIDE_SRC) !== end?.closest(ASIDE_SRC)) { asideBtn.hidden = true; asideSel = null; return; } // straddling two zones
  asideSel = { quote: quote.slice(0, ASIDE_QUOTE), source: src };
  const rects = r.getClientRects(), b = rects.length ? rects[rects.length - 1] : r.getBoundingClientRect();
  asideBtn.hidden = false;
  const k = setUiZoom(asideBtn, anchorK(start)), w = asideBtn.offsetWidth * k, h = asideBtn.offsetHeight * k;
  // Below the end of the selection (with a finger, the phone menu is above); above if there is no room
  let x = clamp(b.right - w / 2, 8, innerWidth - w - 8), y = b.bottom + (touchKb.matches ? 14 : 8);
  if (y + h > innerHeight - 8) y = b.top - h - 8;
  y = clamp(y, 8, innerHeight - h - 8); // end of the selection off-screen: button kept visible
  asideBtn.style.left = x / k + 'px'; asideBtn.style.top = y / k + 'px';
}
let asideTimer = 0;
function openAside(sel) {
  const id = `a:${Date.now().toString(36)}${++asideSeq}`, w = 560, h = 680;
  wins[id] = { type: 'aside', name: i18n.t('ui.aparte_2'), w, h }; // never reopened on reload: disposable
  const el = document.createElement('section');
  el.className = 'dev obj win aswin'; // sticky note
  el.setAttribute('aria-label', i18n.t('ui.aparte_sur_un_passage'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  const opts = Object.entries(ASIDE_MODES).map(([k, [t, tip]]) => `<option value="${k}" title="${esc(tip)}">${esc(t)}</option>`).join('');
  el.innerHTML = `<span class="as-tape" aria-hidden="true"></span><div class="win-bar">${winTile(WIN_KINDS.aside.icon)}
    <div class="win-t"><div class="win-name">${i18n.t('ui.aparte_2')}</div><div class="lbl as-sub">${i18n.t('ui.jetable_rien_nest_envoye_au_producer')}</div></div>
    <select class="as-mode" aria-label="${i18n.t('ui.modele_de_laparte')}" title="${esc(ASIDE_MODES.haiku[1])}">${opts}</select>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer_c1')}" title="${i18n.t('ui.fermer_la_discussion_disparait')}">×</button></div>
    <div class="win-body as-body" data-scroll><blockquote class="as-quote">${esc(sel.quote)}</blockquote>
      <div class="lbl as-src">${i18n.t('ui.extrait_nom_c1', esc(sel.source.label))}</div><div class="as-log"></div></div>
    <div class="as-note" hidden>${i18n.t('ui.plus_couteux_relit_tout_le_contexte')}</div>
    <form class="as-form">${dictField('aside', ('<textarea class="as-in" rows="2" maxlength="2000" placeholder="' + i18n.t('ui.ta_question_sur_ce_passage') + '" aria-label="' + i18n.t('ui.question_de_laparte') + '"></textarea>'))}
      <button type="submit" class="key win-btn hot as-ask">${i18n.t('ui.demander_2')}</button></form>
    <div class="as-foot"><span class="as-cost"></span><button type="button" class="key win-btn as-send" title="${i18n.t('ui.envoie_la_citation_et_ta_question')}">${i18n.t('html.envoyer_au_producer')}</button></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(id, el, () => winPlace(w, h));
  winEnter(id, false, false); // opened by the Director ("Ask…")
  asides.set(id, { el, quote: sel.quote, source: sel.source, history: [], mode: 'haiku', busy: false, cost: 0 });
  if (isPhone()) phOpen(id); else wave(id);
  el.querySelector('.as-in').focus({ preventScroll: true });
}
const kTok = (n) => n >= 1e6 ? (n / 1e6).toFixed(1).replace('.', DECSEP) + 'M' : Math.round(n / 1000) + 'k';
// Estimate of a question with full context: current context × Maestro model's input price ($/M, API)
const DECSEP = (0.5).toLocaleString(i18n.locale).charAt(1); // decimal separator of the locale (toFixed gives '.')
function asideFullCost() {
  const n = D?.session?.context, m = D?.model || '';
  const p = /fable|mythos/.test(m) ? 8 : /sonnet/.test(m) ? 2 : /haiku/.test(m) ? 0.1 : 4;
  return n ? i18n.t('ui.par_question_contexte_equivalent_api_dec', (n * p / 1e6).toFixed(2).replace('.', DECSEP), kTok(n)) : i18n.t('ui.0_40_a_0_70_par');
}
function asideCostTxt(c) { return c == null ? '' : c < 0.01 ? i18n.t('ui.moins_de_cent_c1') : i18n.t('ui.environ_cout_c1', c.toFixed(c < 1 ? 2 : 1).replace('.', DECSEP)); }

// Load-time code of this file, run by app.js (same order as before)
function asideInit() {
  asideBtn.title = i18n.t('ui.discussion_a_cote_sur_ce_passage');
  document.body.appendChild(asideBtn);
  document.addEventListener('selectionchange', () => { clearTimeout(asideTimer); asideTimer = setTimeout(asideCheck, touchKb.matches ? 350 : 120); });
  addEventListener('wheel', () => { asideBtn.hidden = true; }, { passive: true, capture: true });
  addEventListener('scroll', () => { if (!asideBtn.hidden) asideCheck(); }, { passive: true, capture: true });
  asideBtn.addEventListener('pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); }); // keep the selection
  asideBtn.addEventListener('click', () => {
    const sel = asideSel; asideBtn.hidden = true; if (!sel) return;
    getSelection()?.removeAllRanges();
    openAside(sel);
  });
  world.addEventListener('change', (e) => {
    const s = e.target.closest('.as-mode'); if (!s) return;
    const a = asides.get(s.closest('[data-obj]').dataset.obj); if (!a) return;
    a.mode = s.value; s.title = ASIDE_MODES[a.mode][1];
    a.el.querySelector('.as-note').hidden = a.mode !== 'full';
    if (a.mode === 'full') a.el.querySelector('.as-note').textContent = i18n.t('ui.plus_couteux_relit_tout_le_contexte_2', asideFullCost());
  });
  world.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing || touchKb.matches || !e.target.closest('.as-in')) return;
    e.preventDefault(); e.target.closest('form').requestSubmit();
  });
  world.addEventListener('submit', async (e) => {
    const form = e.target.closest('.as-form'); if (!form) return;
    e.preventDefault();
    const id = form.closest('[data-obj]').dataset.obj, a = asides.get(id); if (!a || a.busy) return;
    const input = form.querySelector('.as-in'), btn = form.querySelector('.as-ask');
    const question = input.value.trim() || i18n.t('ui.explique_moi_ce_passage');
    const log = a.el.querySelector('.as-log'), body = a.el.querySelector('.as-body');
    a.busy = true; btn.disabled = true; btn.textContent = '…';
    const qEl = Object.assign(document.createElement('div'), { className: 'as-q', textContent: question });
    const ans = Object.assign(document.createElement('div'), { className: 'as-a wait', innerHTML: ('<div class="typing" aria-label="' + i18n.t('ui.reponse_en_cours_2') + '"><i></i><i></i><i></i></div>') });
    log.append(qEl, ans); input.value = ''; dictClear(input); body.scrollTop = body.scrollHeight;
    const mode = a.mode;
    try {
      const r = await post('/api/m/aside/ask', { aside: id.replace(/[^\w-]/g, '-'), mode, quote: a.quote, question, history: a.history,
        source: { kind: a.source.kind, title: a.source.title, task: a.source.task }, context: a.source.context || '' });
      if (!asides.has(id)) return; // closed in the meantime
      a.history.push({ q: question, a: r.answer });
      a.cost += r.cost || 0;
      ans.className = 'as-a b-mae'; ans.innerHTML = md(r.answer) + `<div class="ts">${esc(ASIDE_MODES[mode][0])} · ${hhmm(new Date(r.at * 1000).toISOString())}${r.cost != null ? ' · ' + asideCostTxt(r.cost) : ''}</div>`;
      a.el.querySelector('.as-cost').textContent = a.history.length > 1 ? i18n.t('ui.aparte_cout_c1', asideCostTxt(a.cost)) : '';
    } catch (err) {
      ans.className = 'as-a err'; ans.textContent = i18n.t('ui.pas_de_reponse_c1', err.message);
      if (!input.value) input.value = question === i18n.t('ui.explique_moi_ce_passage') ? '' : question;
    } finally {
      a.busy = false; btn.textContent = i18n.t('ui.demander_2');
      setTimeout(() => { btn.disabled = false; }, 3000); // guard against repeated clicks (3 s, like the server)
      body.scrollTop = body.scrollHeight;
    }
  });
  world.addEventListener('click', async (e) => {
    const b = e.target.closest('.as-send'); if (!b || b.disabled) return;
    const a = asides.get(b.closest('[data-obj]').dataset.obj); if (!a) return;
    const inp = a.el.querySelector('.as-in'), typed = inp.value.trim(), dt = typed ? dictPrefixOf(inp) : { prefix: '', fixes: [] };
    const question = typed || a.history.at(-1)?.q || '';
    const where = a.source.kind === 'chat' ? '' : ` (${a.source.label})`;
    const quote = a.quote.split('\n').map((l) => '> ' + l).join('\n');
    const text = i18n.t('ui.a_propos_de_ce_passage', where) + '\n' + quote + (question ? '\n\n' + question : '');
    b.disabled = true;
    // Dictated question: the message to the Producer starts with "[voice]" (corrections passed along, like the console)
    if (await send(dt.prefix + text, false, dt.prefix ? dt.fixes : [], [quote])) { toast(i18n.t('ui.envoye_au_producer')); if (typed) { inp.value = ''; dictClear(inp); } }
    else giveBack(text, [quote]);
    setTimeout(() => { b.disabled = false; }, 3000);
  });
}
