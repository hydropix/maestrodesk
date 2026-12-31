'use strict';
/* Maestro — card of a decision, "big view" (docs/decision-view.md): title, question, pictures of the options at one place and one
   size, options, fixed foot "Your choice / Other… / Validate". Same HTML in the "To decide" window (PC) and in the phone panel;
   a chantier block reuses the pictures and the options (media). Data: `card` of /api/state (docs/decision-card.md).
   Loaded before layout.js (which loads app.js): everything here runs at call time and uses the globals of the desk scripts (i18n, esc,
   inline, qMd, ansOf, dvHtml, lbOpen, qRender...); app.js calls BV.init(). Nothing is sent from here. One global: BV. */
const BV = (() => {
  const LS = 'maestro.dec-drafts', KEEP = 14 * 86400e3, MAX = 80, RETRY_MS = 3000, SAME_LEN = 0.3; // s: videos of the same length
  const st = new Map();   // section id → what the user is doing on this question (S)
  const fail = new Map(); // address of a picture that did not come → reason
  const came = new Set(); // addresses already loaded once
  const ready = new Set(); // videos already shown by the player once
  const size = new Map(); // address → proportion read from the picture itself (not known by the server yet)
  let saveT = 0;

  // ---------- state of a question: choice, view, free answer, video; kept across renders and reloads ----------
  // Another question under the same id (qSig): choice and view forgotten, the text typed stays
  function S(s) {
    const sig = qSig(s);
    let x = st.get(s.id);
    if (!x) st.set(s.id, x = { sig });
    else if (x.sig !== sig) st.set(s.id, x = { sig, other: x.other, open: x.open, ask: x.ask, askText: x.askText });
    return x;
  }
  function save() { clearTimeout(saveT); saveT = setTimeout(flush, 250); }
  function flush() {
    clearTimeout(saveT);
    const q = {}, ad = {};
    for (const [id, x] of [...st].slice(-MAX)) {
      if (x.pick || x.view || x.other || x.open || x.ask || x.askText || x.t) q[id] = { sig: x.sig, pick: x.pick, view: x.view, other: x.other, open: x.open, ask: x.ask, askText: x.askText, t: x.t, d: x.d, at: x.at ||= Date.now() };
    }
    const live = D ? new Set(decItems().map((c) => c.key)) : null; // chantier blocks: choices of the decisions still there
    for (const k of new Set([...adPick.keys(), ...adOther.keys(), ...adSkip])) if (!live || live.has(k)) ad[k] = [adPick.get(k), adOther.get(k), adSkip.has(k)];
    try {
      if (Object.keys(q).length || Object.keys(ad).length) localStorage.setItem(LS, JSON.stringify({ q, ad })); else localStorage.removeItem(LS);
    } catch (e) { /* full or private: this page only */ }
  }
  function load() {
    let d = null;
    try { d = JSON.parse(localStorage.getItem(LS) || 'null'); } catch (e) { return; }
    for (const [id, x] of Object.entries(d?.q || {})) if (Date.now() - x.at < KEEP) st.set(id, x);
    for (const [k, [p, o, skip]] of Object.entries(d?.ad || {})) { if (p) adPick.set(k, p); if (o) adOther.set(k, o); if (skip) adSkip.add(k); }
  }
  // Answer sent: nothing left to keep; its field, if still shown (several questions on one card), is emptied
  function drop(id) {
    st.delete(id); save();
    for (const i of document.querySelectorAll('.q-reply input')) if (i.closest('[data-sec]')?.dataset.sec === id) i.value = '';
  }
  function typed(s, text) { S(s).other = text; save(); }
  // The fields on screen are the truth (dictation and draft restore write there without an event): read before a render,
  // written after it
  const FIELDS = '[data-sec] .q-reply input,.q-explain input'; // "Other…" (other), "Explain" (askText)
  const fieldOf = (i) => { const f = i.closest('.q-explain'); return [st.get(f ? f.dataset.q : i.closest('[data-sec]').dataset.sec), f ? 'askText' : 'other']; };
  function pull(root) {
    for (const i of root.querySelectorAll(FIELDS)) { const [x, k] = fieldOf(i); if (x && (x[k] || '') !== i.value) { x[k] = i.value; save(); } }
  }
  function after(root) {
    for (const i of root.querySelectorAll(FIELDS)) {
      const [x, k] = fieldOf(i), v = x?.[k] || '';
      if (i.value !== v && i !== document.activeElement) i.value = v;
    }
    for (const v of root.querySelectorAll('video.bv-vid')) { // a new address only: a render never restarts a video
      const url = v.getAttribute('src'), x = st.get(v.dataset.of);
      if (v.bvUrl === url) continue;
      v.bvUrl = url; v.bvAt = x ? { t: x.t || 0, d: x.d || 0 } : null;
      if (!x?.paused) v.play().catch(() => {}); // refused: the controls stay
      if (!document.activeElement || document.activeElement === document.body) v.focus({ preventScroll: true }); // the play button is gone
    }
  }
  // Instant of the video on screen, for the next option (same length) and for a reload
  function hold(root, s) {
    const v = root?.querySelector('video.bv-vid'); if (!v || !Number.isFinite(v.duration) || v.bvAt?.t) return;
    const x = S(s); x.t = v.currentTime; x.d = v.duration; x.paused = v.paused;
  }

  // ---------- model ----------
  const url = (v) => (!v ? '' : v.loop != null ? loopImg(v.loop, v.i) : v.n != null ? fileUrl(v.task, v.n) : '');
  const there = (v) => !!v && !v.missing && !!url(v);
  // Card of the server if it read as many options as the page; otherwise the pictures of the registry only
  function model(s) {
    const k = s.card && s.card.options.length === s.opts.length ? s.card : null;
    const opts = s.opts.map((o, i) => ({ ...o, views: k ? k.options[i].views : o.img ? [{ loop: s.loop, i: o.i, kind: 'image', ext: 'png', caption: '' }] : [] }));
    const none = { boards: [], proofs: [], before: null, after: null, annexes: [], defects: [] };
    return k ? { ...k, opts } : { ...none, model: opts.some((o) => o.views.length) ? 'views' : 'choice', opts };
  }
  const isPlain = (m) => m.model === 'choice' && !m.proofs.length && !annexes(m).length; // no picture in its place: former report, or nothing
  const norm = (t) => String(t || '').trim().toLowerCase();
  // Views of the options: same name = same view, whatever the order; names that differ (defect) = same place
  function viewsOf(m) {
    const by = new Map(), place = m.defects.some((d) => d.code === 'views_differ');
    for (const o of m.opts) {
      const seen = {};
      o.views.forEach((v, i) => {
        const n = norm(v.caption), k = place ? String(i) : `${n}#${seen[n] = (seen[n] || 0) + 1}`;
        if (!by.has(k)) by.set(k, { key: k, label: v.caption || '', of: new Map() });
        by.get(k).of.set(o.key, v);
      });
    }
    const all = [...by.values()];
    all.forEach((w, i) => { if (!w.label) w.label = i18n.t('ui.bv_vue_n', i + 1); });
    return all;
  }
  const shownKey = (m, a, x) => (m.opts.find((o) => ansOf(o) === a) || m.opts.find((o) => o.key === x.pick) || m.opts.find((o) => o.rec) || m.opts[0])?.key;
  const name = (o, cap) => [`${o.key} · ${o.label}`, cap].filter(Boolean).join(', ');
  // Answer of a decision alone: clicked, otherwise the recommendation; AD_OTHER = free answer; '' = nothing chosen yet
  function chosen(s) {
    const x = S(s); if (x.open) return AD_OTHER;
    const o = s.opts.find((y) => y.key === x.pick) || s.opts.find((y) => y.rec);
    return o ? ansOf(o) : '';
  }
  // Named attachments, and the pictures of the card that its model does not show at their place
  function annexes(m) {
    const lost = m.defects.some((d) => d.code === 'unlinked'), out = []; // letters of the other question: not shown as ours
    if (m.model !== 'views') for (const o of m.opts) for (const v of o.views) out.push({ v, name: name(o, v.caption) });
    if (m.model !== 'board') for (const v of m.boards) out.push({ v, name: v.caption || i18n.t('ui.bv_planche', (v.letters || []).join(' ')) });
    for (const v of m.annexes) {
      const o = !lost && m.opts.find((y) => y.key === v.option);
      if (v.caption || o) out.push({ v, name: o ? name(o, v.caption) : v.caption });
    }
    return out;
  }

  // ---------- pictures ----------
  const vid = (v) => v.kind === 'video';
  // Box of one size for every picture shown at the same place: proportion known first, kept (never a jump while comparing)
  function box(x, k, list) {
    x.box ||= {};
    if (!x.box[k]) { const v = list.find((y) => y && y.w && y.h), r = v ? v.w / v.h : size.get(list.map(url).find((u) => size.has(u))); if (r) x.box[k] = Math.min(2.6, Math.max(1, r)); }
    return `style="aspect-ratio:${(x.box[k] || 16 / 9).toFixed(4)}"`;
  }
  function pic(v, alt) {
    const u = url(v);
    if (!vid(v)) return `<img class="bv-m" alt="${esc(alt)}" loading="lazy" decoding="sync" draggable="false" data-u="${u}" src="${u}">`;
    const th = vthumbs.get(u);
    return th === 'none' ? '<span class="bv-m bv-dark"></span>'
      : `<img class="bv-m vt-img" alt="${esc(alt)}" loading="lazy" draggable="false" data-vsrc="${u}" data-u="${u}" src="${typeof th === 'string' ? th : u + '&thumb=1'}">`;
  }
  // Not on screen yet (first copy from the PC…): the picture, the thumbnail of a video, or the video itself once played
  const waits = (v, play) => { const u = url(v); return play ? !ready.has(u) : !came.has(u) && !(vid(v) && vthumbs.get(u) === 'none'); };
  // Empty frame: name, then why there is nothing to see
  function empty(title, v, mark) {
    const u = url(v), why = fail.get(u);
    const text = why && there(v) ? i18n.t('ui.bv_indispo', why) : mark ? markText(mark) : i18n.t('ui.bv_pas_image');
    return `<div class="bv-empty"><b>${esc(title)}</b><span>${esc(text)}</span>${why && there(v) ? `<button type="button" class="q-more" data-bv-retry="${esc(u)}">${i18n.t('ui.bv_reessayer')}</button>` : ''}</div>`;
  }
  const markText = (m) => (m === 'untried' ? i18n.t('ui.card_untried') : i18n.t('ui.card_no_picture'));
  const over = (title, zoom, text) => `<span class="bv-cap">${esc(title)}</span>${zoom ? `<button type="button" class="bv-zoom" data-bv-zoom="${zoom}" aria-label="${esc(text)} : ${esc(title)}">${esc(text)}</button>` : ''}`;
  const PLAY = '<svg width="26" height="26" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/></svg>';
  const playBtn = (title, attr) => `<button type="button" class="bv-play" ${attr} aria-label="${esc(i18n.t('ui.bv_lire', title))}">${PLAY}</button>`;

  // Stage of the options: one cell per option and view, all at the same place, only one visible. The other options of the same
  // view are loaded behind it (instant change); the other views wait until asked (hidden + lazy). The cells and .bv-wait are always
  // there: domPatch compares by position, a cell missing would put the picture of an option in the place of another
  function stage(s, m, x, views, w, cur) {
    const o = m.opts.find((y) => y.key === cur), v = w?.of.get(cur), u = url(v), ok = there(v) && !fail.has(u), title = name(o, v?.caption);
    const play = ok && vid(v) && x.play;
    const all = views.map((y) => m.opts.map((p) => { const z = y.of.get(p.key), on = y === w && p.key === cur && !play; return `<span class="bv-cell${on ? ' on' : ''}"${y === w ? '' : ' hidden'}>${there(z) && !fail.has(url(z)) ? pic(z, name(p, z.caption)) : ''}</span>`; }).join('')).join('');
    return `<div class="bv-stage${play ? ' playing' : ''}" ${box(x, 'v', m.opts.flatMap((p) => p.views))}>
      <span class="bv-wait"${ok && waits(v, play) ? '' : ' hidden'}>${i18n.t('ui.chargement')}</span>${all}
      ${play ? `<video class="bv-vid" controls loop playsinline data-of="${esc(s.id)}" src="${u}"></video>` : ''}
      ${ok ? (vid(v) && !play ? playBtn(title, 'data-bv-play') : '') + over(title, 'v', i18n.t('ui.agrandir')) : empty(name(o), v, !o.views.length && o.mark)}</div>`;
  }
  // One picture alone (board, before, after, proof): image, thumbnail of a video (played in the viewer), HTML board, else its name
  function fig(x, v, title, zoom, text, pair, cls = '') {
    const u = url(v);
    if (!there(v) || fail.has(u)) return `<div class="bv-stage${cls}" ${box(x, zoom, pair)}>${empty(title, v)}</div>`;
    const html = HTML_EXT.has(v.ext) && v.task;
    const body = html ? `<iframe class="bv-frame" sandbox="" loading="lazy" title="${esc(title)}" referrerpolicy="no-referrer" src="${u}&view=1"></iframe>`
      : v.kind === 'other' ? `<span class="bv-empty"><b>${esc(v.name || title)}</b></span>` : pic(v, title);
    const wait = `<span class="bv-wait"${html || v.kind === 'other' || !waits(v) ? ' hidden' : ''}>${i18n.t('ui.chargement')}</span>`;
    return `<div class="bv-stage${html ? ' bv-html' : ''}${cls}" ${box(x, zoom, pair)}>${wait}${body}${vid(v) ? playBtn(title, `data-bv-zoom="${zoom}"`) : ''}${over(title, zoom, text)}</div>`;
  }
  // Pictures opened by "Enlarge" (viewer of the desk, never a tab): the same view of every option, before with after…
  function zoomList(s, m, x, id, a) {
    const [k, i] = [id[0], +id.slice(1) || 0];
    if (k === 'v') {
      const w = curView(m, x), cur = shownKey(m, a, x), rows = m.opts.filter((o) => there(w?.of.get(o.key)) && !fail.has(url(w.of.get(o.key))));
      return [rows.map((o) => [w.of.get(o.key), name(o, w.of.get(o.key).caption)]), rows.findIndex((o) => o.key === cur)];
    }
    if (k === 'b') return [m.boards.map((v) => [v, boardName(v)]), i];
    if (k === 'p') return [m.proofs.map((v) => [v, proofName(m, v)]), i];
    if (k === 'r') return [[[m.before, i18n.t('ui.bv_avant')], [m.after, i18n.t('ui.bv_apres')]], i];
    return [annexes(m).map((y) => [y.v, y.name]), i];
  }
  function zoom(c, s, id, a) {
    const m = model(s), [rows, i] = zoomList(s, m, S(s), id, a), at = rows[Math.max(0, i)], list = rows.filter(([v]) => there(v));
    if (!list.length) return;
    lbOpen(list.map(([v, title]) => {
      if (v.loop != null) return { url: url(v), name: title, sub: c.proj || '', ext: 'png', kind: 'image' };
      const t = dvTask(v.task);
      return { ...(t?.files?.find((f) => f.n === v.n) || { kind: v.kind === 'image' ? 'image' : 'other', path: v.name }), task: v.task, n: v.n, ext: v.ext, name: title, machine: t?.machine || '' };
    }), Math.max(0, list.indexOf(at)));
  }
  const boardName = (v) => v.caption || i18n.t('ui.bv_planche', (v.letters || []).join(' '));
  const proofName = (m, v) => { const o = m.opts.find((y) => y.key === v.option), side = v.side === 'before' ? i18n.t('ui.bv_avant') : v.side === 'after' ? i18n.t('ui.bv_apres') : ''; return o ? name(o, v.caption) : [side, v.caption].filter(Boolean).join(', ') || v.name || ''; };
  const curView = (m, x, all = viewsOf(m)) => all.find((w) => w.key === x.view) || all[0]; // all: list already made, the views are compared by identity

  // ---------- options ----------
  // attr: attribute that carries the answer (data-bv-pick: decision alone; data-adpick: chantier block)
  function row(o, a, attr, w, tag) {
    const ans = ansOf(o), on = ans === a, v = w?.of.get(o.key), u = url(v);
    const th = w && isPhone() && there(v) && !fail.has(u) ? `<span class="bv-th">${pic(v, '')}</span>` : '';
    return `<button type="button" class="bv-opt${on ? ' on' : ''}" ${attr}="${esc(ans)}" data-k="${esc(o.key)}" aria-pressed="${on}"><span class="bv-k">${esc(o.key)}</span>` +
      `<span class="bv-b"><span class="bv-l">${inline(o.label)}</span>${o.desc ? `<span class="bv-d">${inline(o.desc)}</span>` : ''}${tag && o.mark ? `<span class="bv-tag">${markText(o.mark)}</span>` : ''}</span>` +
      `${o.rec ? `<span class="bv-rec">${i18n.t('ui.recommande')}</span>` : ''}${th}</button>`;
  }
  function options(m, a, attr, w) {
    const apart = (o) => m.model === 'views' && o.mark && !o.views.length, rows = (l) => l.map((o) => row(o, a, attr, w, true)).join('');
    const main = m.opts.filter((o) => !apart(o)), rest = m.opts.filter(apart);
    return `<div class="bv-opts" role="group" aria-label="${i18n.t('ui.bv_options')}">${rows(main)}${rest.length ? `<div class="bv-sub">${i18n.t('ui.bv_sans_image')}</div>${rows(rest)}` : ''}</div>`;
  }

  // Pictures and options, by model. a: answer chosen; opts false: no option on this question (its buttons are in the foot)
  function media(s, a, attr) {
    const m = model(s), x = S(s), opt = m.opts.length ? options(m, a, attr, m.model === 'views' ? curView(m, x) : null) : '';
    const cols = (left) => `<div class="bv-cols${opt ? '' : ' bv-solo'}"><div class="bv-left">${left}</div>${opt}</div>`;
    const proofs = `<div class="bv-pair bv-proofs${m.proofs.length === 1 ? ' bv-one' : ''}">${m.proofs.map((v, i) => fig(x, v, proofName(m, v), 'p' + i, i18n.t('ui.agrandir'), m.proofs)).join('')}</div>`;
    if (m.model === 'views') {
      const views = viewsOf(m), w = curView(m, x, views), cur = shownKey(m, a, x);
      const tabs = views.length > 1 ? `<div class="bv-tabs" role="group" aria-label="${i18n.t('ui.bv_vues')}">${views.map((y) => `<button type="button" class="bv-tab${y === w ? ' on' : ''}" data-bv-view="${esc(y.key)}" aria-pressed="${y === w}">${esc(y.label)}</button>`).join('')}</div>` : '';
      return proofs + cols(stage(s, m, x, views, w, cur) + tabs);
    }
    if (m.model === 'board') return proofs + cols(m.boards.map((v, i) => fig(x, v, boardName(v), 'b' + i, i18n.t('ui.bv_agrandir_planche'), [v], ' bv-board')).join(''));
    if (m.model === 'result') {
      const two = [m.before, m.after];
      return proofs + `<div class="bv-pair">${two.map((v, i) => fig(x, v, i ? i18n.t('ui.bv_apres') : i18n.t('ui.bv_avant'), 'r' + i, i18n.t('ui.agrandir'), two)).join('')}</div>${opt}`;
    }
    return proofs + opt;
  }
  // "See also": named attachments; then the files without a name, folded (dvHtml strip minus what is shown)
  function more(s) {
    const m = model(s), x = S(s), an = annexes(m);
    const also = an.length ? `<div class="bv-sub">${i18n.t('ui.bv_voir_aussi')}</div><div class="bv-also">${an.map(({ v, name: t }, i) => {
      const ok = there(v) && !fail.has(url(v));
      return `<button type="button" class="bv-ann" data-bv-zoom="a${i}"${ok ? '' : ' disabled'} title="${esc(t)}"><span class="bv-th">${ok && v.kind !== 'other' ? pic(v, '') : `<span class="att-ico">${esc((v.ext || '?').slice(0, 4).toUpperCase())}</span>`}</span><span class="bv-al">${esc(t)}</span></button>`;
    }).join('')}</div>` : '';
    if (!s.dv || isPlain(m)) return also;
    // A file that is missing has its own frame or mention: not counted again here
    const shown = new Set([...m.opts.flatMap((o) => o.views), ...m.boards, ...m.proofs, m.before, m.after, ...an.map((y) => y.v)].filter(Boolean).map((v) => `${v.task}:${v.n}`));
    const n = dvList(...s.dv).filter((f) => !shown.has(`${f.task}:${f.n}`)).length;
    return also + (n ? `<div class="bv-files"><button type="button" class="q-more" data-bv-files aria-expanded="${!!x.files}">${i18n.many(n) ? i18n.t('ui.bv_n_autres', n) : i18n.t('ui.bv_1_autre')}</button>` +
      `${s.dv[0] ? ` : <button type="button" class="q-more" data-open-task="${esc(s.dv[0])}">${i18n.t('ui.bv_voir_cr')}</button>` : ''}</div>${x.files ? dvHtml(...s.dv, shown) : ''}` : '');
  }
  // What is missing, in plain words; what only matters to the author of the report is not repeated here (docs/decision-view.md)
  function banner(m) {
    const by = Object.fromEntries(m.defects.map((d) => [d.code, d])), t = [], l = (d) => d.options.join(', ');
    const gone = [...new Set([...(by.no_picture?.options || []), ...(by.missing_file?.options || [])])].sort();
    if (gone.length) t.push(i18n.t('ui.bv_d_image', gone.join(', '))); else if (by.missing_file) t.push(i18n.t('ui.bv_d_fichier'));
    if (by.unlinked) t.push(i18n.t('ui.bv_d_unlinked'));
    if (by.letters) t.push(i18n.t('ui.bv_d_letters', l(by.letters)));
    if (by.board_letters) t.push(i18n.t('ui.bv_d_board'));
    if (by.views_differ) t.push(i18n.t('ui.bv_d_views'));
    if (by.proportions) t.push(i18n.t('ui.bv_d_formes'));
    if (by.many_recommended) t.push(i18n.t('ui.bv_d_reco', l(by.many_recommended)));
    return t.length ? `<div class="bv-warn" role="note">${esc(t.join(' '))} ${i18n.t('ui.bv_quand_meme')}</div>` : '';
  }

  // ---------- whole card ----------
  const head = (c) => `<div class="bv-t">${esc(c.title)}</div><div class="bv-meta" title="${esc([c.meta, c.tip].filter(Boolean).join(' · '))}"><span>${adMeta(c.proj, { age: c.asked })}</span>` +
    `${c.rep ? `<span aria-hidden="true">·</span><button type="button" class="q-more" data-open-task="${esc(c.rep)}">${i18n.t('ui.bv_cr')}</button>` : ''}${c.dismiss ? dismissBtn(c.dismiss) : ''}</div>`;
  const hist = (s) => (s.hist?.length ? `<details class="q-hist" data-keep><summary>${i18n.t('ui.historique_n_ze', s.hist.length)}</summary><ol>${s.hist.map((y) => `<li>${inline(y)}</li>`).join('')}</ol></details>` : '');
  const reply = (s, send) => `<form class="q-reply"${S(s).open ? '' : ' hidden'}><label class="sr" for="r-${esc(s.id)}">${i18n.t('ui.ta_reponse_2')}</label>${dictField('reply', `<input id="r-${esc(s.id)}" autocomplete="off" placeholder="${i18n.t('ui.ta_reponse')}">`)}${send ? `<button class="key hot">${i18n.t('ui.envoyer_ze')}</button>` : ''}</form>`;
  // The recommendation in words, unless it only repeats the letter ("Recommended" is already on the option)
  const reco = (s) => (s.recoLine && !(s.opts.length && /^\W*[A-H1-9]\W*$/.test(s.recoLine)) ? `<div class="l-reco">${i18n.t('ui.recommandation_2', inline(s.recoLine))}</div>` : '');
  const question = (s) => `<div class="q-text b-mae${s.text.length > 240 ? ' q-long' : ''}">${qMd(s.text)}</div>${reco(s)}`;
  // The slots are always there: a note that appears must not shift the pictures (domPatch compares by position)
  // Card of one question. Options: foot "Your choice / Other… / Validate"; without option: its buttons (direct), as before
  function html(c, s, direct) {
    const m = model(s), a = chosen(s), other = a === AD_OTHER, o = m.opts.find((y) => ansOf(y) === a);
    const foot = m.opts.length ? `${reply(s)}${DX.form(s)}<div class="bv-act"><span class="bv-choice" aria-live="polite">${other ? i18n.t('ui.bv_choix', i18n.t('ui.autre')) : o ? i18n.t('ui.bv_choix', esc(name(o))) : i18n.t('ui.bv_choisis')}</span>${DX.btn(s)}` +
      `<button type="button" class="key${other ? ' on' : ''}" data-other aria-expanded="${other}">${i18n.t('ui.autre')}</button>` +
      `<button type="button" class="key hot" ${other ? 'data-bv-other' : `data-send-pick="${esc(a)}"`} ${a ? '' : 'disabled'}>${i18n.t('ui.qi_valider')}</button></div>`
      : reply(s, true) + DX.form(s) + direct;
    return `<div class="bv" data-card="${esc(c.key)}"><div class="bv-sec" data-sec="${esc(s.id)}"><div class="bv-scroll" data-scroll>${head(c)}${question(s)}<div class="bv-slot">${DX.notes(c)}</div><div class="bv-slot">${banner(m)}</div>` +
      `<div class="bv-slot">${s.dv && isPlain(m) ? dvHtml(...s.dv) : ''}</div><div class="bv-media">${media(s, a, 'data-bv-pick')}</div><div class="bv-slot">${more(s)}</div>${hist(s)}</div><div class="bv-foot">${foot}</div></div></div>`;
  }

  // ---------- events: true = handled. root: card or chantier block; a: answer chosen there ----------
  function click(e, c, s, root, a) {
    const b = e.target.closest('[data-bv-pick],[data-bv-view],[data-bv-play],[data-bv-files],[data-bv-retry],[data-bv-other],[data-bv-zoom],[data-other],[data-explain],.bv-stage');
    if (!b || !s || !root.contains(b)) return false;
    const x = S(s), d = b.dataset, show = () => { save(); refresh(); return true; };
    x.at = Date.now();
    if (d.bvPick != null) { hold(root, s); x.pick = d.k; x.open = false; return show(); }
    if (d.bvView != null) { hold(root, s); x.view = d.bvView; return show(); }
    if ('bvPlay' in d) { x.play = true; x.paused = false; return show(); }
    if ('bvFiles' in d) { x.files = !x.files; return show(); }
    if (d.bvRetry != null) { retry(b, d.bvRetry); return true; }
    if ('bvOther' in d) { const f = root.querySelector('.q-reply'), i = f.querySelector('input'); if (i.value.trim() || fpList(i.id).length) f.requestSubmit(); else i.focus({ preventScroll: true }); return true; }
    if ('other' in d) {
      x.open = !x.open; x.ask = false; show();
      if (x.open) document.getElementById('r-' + s.id)?.focus({ preventScroll: true });
      return true;
    }
    if ('explain' in d) { // one field at a time
      x.ask = !x.ask; if (x.ask) x.open = false;
      show();
      if (x.ask) document.getElementById('x-' + s.id)?.focus({ preventScroll: true });
      return true;
    }
    // "Enlarge", or a click on the picture itself
    const z = d.bvZoom || (!e.target.closest('video,button') && b.querySelector('[data-bv-zoom]')?.dataset.bvZoom);
    if (z) { const v = root.querySelector('video.bv-vid'); if (v && z === 'v') v.pause(); zoom(c, s, z, a); return true; }
    return false;
  }
  function refresh() { const a = document.activeElement; if (a?.matches?.('input,textarea') && a.closest('.bv,.ad-blk')) a.blur(); qRender(); }

  // A picture or a video that does not come: copy still running on the PC (202) = asked again; otherwise its reason in the frame
  async function lost(el, u) {
    if (!u || el.bvAsk) return;
    el.bvAsk = true;
    let why = el.tagName === 'VIDEO' ? i18n.t('ui.video_illisible') : i18n.t('ui.image_illisible'), again = false;
    try {
      const r = await fetch(u + '&check=1', { cache: 'no-store' }), d = await r.json().catch(() => ({}));
      again = r.status === 202 || (r.ok && !el.bvTwice && el.tagName !== 'VIDEO'); // there now: read once more
      if (r.ok && r.status !== 202) el.bvTwice = true;
      if (!r.ok) why = d.error || i18n.t('ui.erreur_0', r.status);
    } catch (err) { why = err.message; }
    if (again) { setTimeout(() => { el.bvAsk = false; if (el.isConnected && (el.dataset.u || el.getAttribute('src')) === u) { el.src = u; if (el.tagName === 'VIDEO') el.play().catch(() => {}); } }, RETRY_MS); return; }
    el.bvAsk = false; fail.set(u, why); qRender();
  }
  // "Retry": the host forgets the failure it keeps for a minute, then the picture is asked again
  async function retry(b, u) {
    if (b.disabled) return;
    b.disabled = true; b.textContent = i18n.t('ui.chargement');
    let why = '';
    try {
      const r = await fetch(u + '&check=1&retry=1', { cache: 'no-store' }), d = await r.json().catch(() => ({}));
      if (!r.ok) why = d.error || i18n.t('ui.erreur_0', r.status);
    } catch (err) { why = err.message; }
    b.disabled = false; b.textContent = i18n.t('ui.bv_reessayer');
    if (why) fail.set(u, why); else { fail.delete(u); came.delete(u); ready.delete(u); vthumbs.delete(u); vtWhy.delete(u); }
    qRender();
  }
  // Video without a thumbnail: file not retrieved = its reason and "Retry"; otherwise unreadable here, dark frame with its button
  async function noThumb(u) {
    try {
      const r = await fetch(u + '&check=1', { cache: 'no-store' }), d = await r.json().catch(() => ({}));
      if (!r.ok) fail.set(u, d.error || i18n.t('ui.erreur_0', r.status));
    } catch { /* desk not reachable: next render */ }
    qRender();
  }
  function init() {
    load();
    document.addEventListener('load', (e) => {
      const el = e.target, u = el.dataset?.u; if (!u || !el.classList.contains('bv-m')) return;
      const first = !came.has(u) || !size.has(u);
      came.add(u); if (el.naturalWidth) size.set(u, el.naturalWidth / el.naturalHeight);
      if (first && !el.closest('.bv-th')) qRender();
    }, true);
    document.addEventListener('loadeddata', (e) => {
      const u = e.target.classList?.contains('bv-vid') && e.target.getAttribute('src');
      if (u && !ready.has(u)) { ready.add(u); qRender(); }
    }, true);
    document.addEventListener('error', (e) => {
      const c = e.target.classList; if (!c) return;
      if (c.contains('bv-vid')) lost(e.target, e.target.getAttribute('src'));
      else if (c.contains('bv-m') && !c.contains('vt-img')) lost(e.target, e.target.dataset.u); // vt-img: vthumbFail (desk-media.js)
    }, true);
    document.addEventListener('loadedmetadata', (e) => {
      const v = e.target, at = v.bvAt; if (!v.classList?.contains('bv-vid')) return;
      v.bvAt = null;
      if (at?.t && Math.abs(at.d - v.duration) < SAME_LEN) v.currentTime = at.t;
    }, true);
    document.addEventListener('input', (e) => {
      const i = e.target.closest?.(FIELDS), [x, k] = i ? fieldOf(i) : [];
      if (x) { x[k] = i.value; x[k === 'other' ? 'open' : 'ask'] = true; x.at = Date.now(); save(); }
    });
    addEventListener('pagehide', () => {
      for (const v of document.querySelectorAll('video.bv-vid')) { const x = st.get(v.dataset.of); if (x && Number.isFinite(v.duration)) { x.t = v.currentTime; x.d = v.duration; } }
      for (const r of document.querySelectorAll('.ad-pane,#questions')) pull(r);
      flush();
    });
  }
  return { init, noThumb, S, save, flush, drop, typed, pull, after, hold, html, head, reply, media, more, banner, markText, model, isPlain, chosen, viewsOf, annexes, click, st };
})();
