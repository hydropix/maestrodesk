'use strict';
/* MaestroDesk: "Explain" on a decision card (docs/decision-explain.md). A request is never an answer: the card stays, its choices
   too. Also what a card shows above its choices: last explanation, requests that wait, free answer sent ("Other…").
   Used by decision-view.js, decisions-chat.js and win-decide.js at the call only; app.js calls DX.init(). Nothing is sent
   but by submit() and see(). One global: DX. */
const DX = (() => {
  const busy = new Set(); // cards whose request is leaving
  const time = (at) => { const d = new Date(typeof at === 'string' ? at.replace(' ', 'T') : at); return isNaN(d) ? String(at || '') : d.toLocaleString(i18n.locale, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); };
  const more = () => i18n.t('ui.dx_details');

  // ---------- what the card shows ----------
  const head = (label, at) => `<div class="lbl dx-h">${label}${at ? ` · ${esc(time(at))}` : ''}</div>`;
  const exchange = (e) => `${e.question ? `<div class="dx-q">${i18n.t('ui.dx_citation', esc(e.question))}</div>` : ''}<div class="q-text b-mae">${qMd(e.answer)}</div>`;
  function notes(c) {
    const r = decRow(c.key); if (!r) return '';
    const all = r.explanations || [], last = all.at(-1), old = all.slice(0, -1), free = decFree(c.key);
    const seen = r.explained ? ` data-dx-key="${esc(c.key)}" data-dx-new="${esc(r.explained)}"` : '';
    return (last ? `<div class="dx${r.explained ? ' new' : ''}"${seen}>${head(r.explained ? i18n.t('ui.dx_recue') : i18n.t('ui.dx_explication'), last.at)}${exchange(last)}` +
        (old.length ? `<details class="q-hist" data-keep><summary>${i18n.t('ui.dx_avant', old.length)}</summary>${old.map((e) => `<div class="dx-old">${head(i18n.t('ui.dx_explication'), e.at)}${exchange(e)}</div>`).join('')}</details>` : '') + '</div>' : '') +
      (r.asks || []).map((a) => `<div class="dx" role="status">${head(i18n.t('ui.dx_demandee'), a.at)}<div class="dx-q">${i18n.t('ui.dx_citation', esc(a.q))}</div></div>`).join('') +
      (free != null ? `<div class="dx" role="status">${head(i18n.t('ui.dx_envoyee'), r.answered_at)}<div class="dx-q">${i18n.t('ui.dx_citation', esc(free))}</div></div>` : '');
  }
  // Mention on the row of the list: the one that matters most among the decisions of the row
  function tag(cards) {
    const rows = cards.map((c) => [decRow(c.key), c.key]).filter(([r]) => r);
    const text = rows.some(([r]) => r.explained) ? i18n.t('ui.dx_recue') : rows.some(([r]) => r.asks?.length) ? i18n.t('ui.dx_demandee') : rows.some(([, k]) => decFree(k) != null) ? i18n.t('ui.dx_envoyee') : '';
    return text ? `<em class="dx-tag">${text}</em> · ` : '';
  }
  const fresh = () => (D?.open_loops || []).some((l) => l.explained);

  // ---------- button and field ----------
  const btn = (s, cls = 'key') => `<button type="button" class="${cls}${BV.S(s).ask ? ' on' : ''}" data-explain aria-expanded="${!!BV.S(s).ask}" title="${i18n.t('ui.dx_aide')}">${i18n.t('ui.dx_expliquer')}</button>`;
  const form = (s) => `<form class="q-explain" data-q="${esc(s.id)}"${BV.S(s).ask ? '' : ' hidden'}><label class="sr" for="x-${esc(s.id)}">${i18n.t('ui.dx_champ')}</label>${dictField('reply', `<input id="x-${esc(s.id)}" autocomplete="off" placeholder="${i18n.t('ui.dx_champ')}">`)}<button class="key hot">${i18n.t('ui.dx_demander')}</button></form>`;
  function message(c, q) {
    const item = c.key.startsWith('l:'), id = c.key.slice(2), task = item ? c.task : id;
    return i18n.t('ui.dx_msg', i18n.marker('explain'), (item ? id : i18n.t('ui.dx_sans_element')) + (c.proj ? ` (${c.proj})` : ''), task || i18n.t('ui.dx_sans_tache'), q);
  }
  async function submit(e) {
    const f = e.target, inp = f.querySelector('input'), d = dictPrefixOf(inp), box = f.closest('[data-card],[data-blk]');
    const c = decItems().find((x) => x.key === (box.dataset.card || box.dataset.blk)), s = c?.secs.find((x) => x.id === f.dataset.q);
    if (!s || busy.has(c.key)) return;
    const q = (s.label ? s.label + ' : ' : '') + (inp.value.trim() || more());
    busy.add(c.key);
    try {
      if (!await send(d.prefix + message(c, q), inp, d.prefix ? d.fixes : [], null, true, { explain: { key: c.key, q } })) return; // the field keeps its text
    } finally { busy.delete(c.key); }
    dictClear(inp); inp.value = ''; inp.blur();
    Object.assign(BV.S(s), { ask: false, askText: '' }); BV.save();
    const r = decRow(c.key);
    if (r && !(r.asks || []).some((a) => a.q === q)) r.asks = [...(r.asks || []), { q, at: Date.now() }];
    toast(i18n.t('ui.dx_partie'));
    qRender();
  }

  // ---------- novelty: over at the first gesture made with the explanation in sight, on every screen ----------
  function see(key, sig) {
    post('/api/decision/explained', { key, sig }).then(() => { const r = decRow(key); if (r?.explained === sig) r.explained = null; }).catch(() => {});
  }
  function init() {
    document.addEventListener('pointerdown', (e) => {
      const box = isPhone() ? $('#questions') : e.target.closest?.('.adwin:not(.afwin)');
      for (const el of box?.querySelectorAll('[data-dx-new]') || []) if (el.offsetParent) see(el.dataset.dxKey, el.dataset.dxNew);
    }, true);
  }
  return { init, notes, tag, fresh, btn, form, message, submit };
})();
