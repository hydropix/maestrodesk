'use strict';
/* Maestro — mind maps on the desk (docs/mindmap-desk.md): folded card m:<id> (layout window, type 'mindmap'),
   unfolded map drawn in #world above a darkened veil, keyboard editing, autosave with the `mt` check.
   Loaded before layout.js (which loads app.js): everything here runs at call time and uses the globals of app.js
   (vp, world, V, objs, wins, pos, register, closeWin, panBy, goView, toast, i18n...); app.js calls MMUI.init() before
   it restores the windows. Model: MindMap (mindmap.js). One global: MMUI. */
const MMUI = (() => {
  const PFX = 'm:', SAVE_MS = 500, CARD_W = 240, CARD_H = 140, ZOOM_MIN = 0.5, ZOOM_MAX = 1;
  const MM = () => MindMap;
  const st = {
    srv: { rev: -1, maps: [] }, loaded: false, getting: false,
    open: null, // session of the unfolded map (one at a time), see unfold()
    folding: null, // save sent by the last fold: awaited before the next unfold reads the map (else its mt is stale)
    measure: new Map(), // 'R|text' / 'N|text' -> {w, h}
  };
  const isCard = (id) => typeof id === 'string' && id.startsWith(PFX) && wins[id]?.type === 'mindmap';
  const sum = (mid) => st.srv.maps.find((m) => m.id === mid && !m.gone) || null;
  const live = () => st.srv.maps.filter((m) => !m.gone).sort((a, b) => b.mt - a.mt);
  const untitled = () => i18n.t('ui.mm_sans_titre');
  const opt = () => ({ by: 'director', untitled: untitled() });
  const ideas = (n) => (i18n.many(n) ? i18n.t('ui.mm_n_idees', n) : i18n.t('ui.mm_n_idee', n));
  const props = (n) => (i18n.many(n) ? i18n.t('ui.mm_n_props', n) : i18n.t('ui.mm_n_prop', n));
  const titleOf = (s) => (s && s.title) || untitled();

  // ---------- server ----------
  async function post(ops, keepalive) {
    const r = await fetch('/api/mindmaps', { method: 'POST', keepalive: !!keepalive,
      headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ ops }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(j.error || String(r.status)), { status: r.status, map: j.map });
    if (Array.isArray(j.maps)) setList({ rev: j.rev, maps: j.maps });
    return j;
  }
  async function getMap(mid) {
    const r = await fetch('/api/mindmaps?id=' + encodeURIComponent(mid), { cache: 'no-store' });
    if (!r.ok) throw Object.assign(new Error(String(r.status)), { status: r.status });
    return (await r.json()).map;
  }
  async function fetchList() {
    if (st.getting) return;
    st.getting = true;
    try {
      const r = await fetch('/api/mindmaps', { cache: 'no-store' });
      if (r.ok) { const j = await r.json(); if (j.rev >= st.srv.rev) setList(j); }
    } catch (e) { /* unreachable: re-read at the next mindmaps_rev */ } finally { st.getting = false; }
  }
  // Every /api/state: another PC or the Producer changed the maps → re-read the summaries
  function poll(D) { if (D && D.mindmaps_rev != null && D.mindmaps_rev !== st.srv.rev) fetchList(); }
  function setList(j) { st.srv = { rev: j.rev, maps: j.maps || [] }; st.loaded = true; sync(); }
  // Cards follow the summaries; a card whose map no longer exists is closed (never the unfolded one)
  function sync() {
    for (const id of [...objs.keys()]) {
      if (!isCard(id)) continue;
      if (!sum(wins[id].map)) { if (st.open?.id !== id) closeWin(id); continue; }
      renderCard(id);
    }
    for (const id of objs.keys()) if (id.startsWith(MB_PFX)) renderMBox(id); // titles of the filed cards
    if (isPhone()) phRender();
    const s = st.open, m = s && sum(s.mid);
    if (m && (m.mt !== s.baseMt || m.pmt !== s.map.pmt)) reread(s);
  }
  // Live re-read of the unfolded map: nodes adopted only when nothing of ours is waiting (otherwise our save gets 409
  // and reloads); a move of pmt alone only refreshes the proposals
  async function reread(s) {
    if (s.dirty || s.saving || s.edit || s.reading) return;
    s.reading = true;
    try {
      const m = await getMap(s.mid);
      if (st.open !== s || s.dirty || s.saving || s.edit) return;
      if (m.mt !== s.baseMt) adopt(s, m);
      else { s.map = { ...s.map, pending: m.pending || [], pmt: m.pmt }; render(s); }
    } catch (e) { /* next poll */ } finally { s.reading = false; }
  }
  function adopt(s, m) {
    s.map = m; s.baseMt = m.mt; s.hist.clear();
    if (!m.nodes[s.sel]) s.sel = m.rootId;
    render(s);
  }

  // ---------- folded card ----------
  function cardEl() {
    const el = document.createElement('section');
    el.className = 'dev obj win mmap-card';
    el.style.width = CARD_W + 'px';
    el.innerHTML = `<div class="win-bar mmap-bar"><div class="win-t"><div class="lbl mmap-kick">${i18n.t('ui.mm_kicker')}</div></div>
      <button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.mm_fermer')}">×</button></div>
      <div class="mmap-face" role="button" tabindex="0" title="${i18n.t('ui.mm_deplier')}"><b class="win-name mmap-name"></b>
      <small class="mmap-count"></small><span class="mmap-badge" hidden></span></div>
      <div class="mmap-phone">${i18n.t('ui.mm_ouvrir_pc')}</div>`;
    world.appendChild(el);
    return el;
  }
  // mid: map id; at: map position (Reopen: back in its place)
  function openCard(mid, restore, auto, at) {
    const id = PFX + mid;
    if (objs.has(id)) { if (isPhone()) { if (!auto) phOpen(id); return id; } if (!auto) refocus(id); return id; }
    const old = wins[id];
    wins[id] = { type: 'mindmap', map: mid, unseen: old?.unseen || undefined };
    const el = cardEl();
    if (at && !pos[id]) pos[id] = at;
    register(id, el, () => winPlace(CARD_W, CARD_H));
    winEnter(id, restore, auto, false);
    arrived(id, auto, restore);
    if (!restore && !auto) phOpen(id);
    renderCard(id);
    return id;
  }
  function renderCard(id) {
    const el = objs.get(id), w = wins[id]; if (!el || !w) return;
    const m = sum(w.map);
    const t = m ? titleOf(m) : st.loaded ? i18n.t('ui.mm_introuvable') : i18n.t('ui.chargement');
    setText(el.querySelector('.mmap-name'), t);
    setText(el.querySelector('.mmap-count'), m ? ideas(m.count) : '');
    const b = el.querySelector('.mmap-badge'), np = m?.pending || 0;
    b.hidden = !np; setText(b, np ? props(np) : '');
    el.setAttribute('aria-label', i18n.t('ui.mm_aria', t));
  }
  // × : the map stays on the server; toast « Rouvrir », and the floor menu lists the closed maps
  function close(id) {
    const w = wins[id]; if (!w) return;
    const mid = w.map, at = pos[id] ? [...pos[id]] : null;
    closeWin(id);
    if (sum(mid)) deskToast(i18n.t('ui.mm_fermee'), () => openCard(mid, false, false, at), i18n.t('ui.pi_rouvrir'));
  }
  // closeWin of a card (any path): an unfolded map is folded first, its save sent
  function closed(id) { if (st.open?.id === id) fold(true); }
  // New map (floor menu): created on the server, card at (x, y), unfolded with the root in edit mode
  async function create(x, y) {
    try {
      const j = await post([{ op: 'new', title: untitled(), by: 'director' }]);
      const mid = j.ids?.[0]; if (!mid) return;
      const id = openCard(mid, false, false, [Math.round((x - CARD_W / 2) / 20) * 20, Math.round((y - CARD_H / 2) / 20) * 20]);
      await unfold(id, true);
    } catch (e) { toast(i18n.t('ui.mm_err', e.message)); }
  }
  // Closed maps (live, no card on the desk nor in a box), most recent first: floor menu « Rouvrir »
  const closedMaps = (n = 6) => live().filter((m) => !objs.has(PFX + m.id) && !mbWhere(PFX + m.id)).slice(0, n);

  // ---------- unfolded map ----------
  /* Session s: {id: window, mid, map, baseMt (server mt the next save starts from), hist, sel, edit: null |
     {id, before, created, ta}, dirty, timer, saving (promise), cam: desk view before, origin: [x, y] card centre,
     scene, veil, layer, svg, meas, els: Map(node id -> el), lay (last layout), drag} */
  async function unfold(id, editRoot) {
    if (isPhone() || !isCard(id)) return;
    if (st.open) { if (st.open.id === id) return; fold(); }
    let map;
    if (st.folding) await st.folding;
    if (st.open || !isCard(id)) return;
    try { map = await getMap(wins[id].map); } catch (e) { toast(e.status === 404 ? i18n.t('ui.mm_introuvable') : i18n.t('ui.mm_err', e.message)); return; }
    if (map.gone) { toast(i18n.t('ui.mm_introuvable')); return; }
    if (st.open || !isCard(id)) return; // folded or closed meanwhile
    const r = rectOf(id), s = {
      id, mid: map.id, map, baseMt: map.mt, hist: MM().history(), sel: map.rootId, edit: null, dirty: false, timer: 0,
      saving: null, cam: { x: V.x, y: V.y, z: V.z }, origin: [r.x + r.w / 2, r.y + r.h / 2], els: new Map(), lay: null, drag: null,
    };
    s.scene = document.createElement('div');
    s.scene.className = 'mmap-scene';
    s.scene.innerHTML = `<div class="mmap-veil"></div><div class="mmap-layer" tabindex="-1" role="tree" aria-label="${esc(i18n.t('ui.mm_carte_aria'))}">` +
      `<svg class="mmap-links" width="1" height="1" aria-hidden="true"></svg><div class="mmap-node mmap-meas" aria-hidden="true"></div>` +
      `<button type="button" class="key win-btn mmap-fold" title="${esc(i18n.t('ui.mm_replier_t'))}">${i18n.t('ui.mm_replier')}</button></div>`;
    s.veil = s.scene.firstChild; s.layer = s.scene.querySelector('.mmap-layer');
    s.svg = s.scene.querySelector('.mmap-links'); s.meas = s.scene.querySelector('.mmap-meas');
    s.layer.style.left = s.origin[0] + 'px'; s.layer.style.top = s.origin[1] + 'px';
    world.appendChild(s.scene);
    s.hint = document.createElement('div');
    s.hint.className = 'mmap-hint'; s.hint.textContent = i18n.t('ui.mm_aide');
    vp.appendChild(s.hint);
    sceneEvents(s);
    st.open = s;
    document.body.classList.add('mmap-on');
    objs.get(id).classList.add('mmap-open');
    floorMenuClose();
    view();
    render(s);
    camera(s);
    s.layer.focus({ preventScroll: true });
    if (editRoot) startEdit(s, s.map.rootId, null, true);
  }
  // Fold: edit validated, pending save sent, desk camera given back (selection of the desk untouched)
  function fold(quick) {
    const s = st.open; if (!s) return;
    if (s.edit) commitEdit(s);
    if (s.dirty || s.saving) { const p = (st.folding = flush(s).catch(() => {})); p.then(() => { if (st.folding === p) st.folding = null; }); }
    st.open = null;
    s.scene.remove(); s.hint.remove();
    document.body.classList.remove('mmap-on');
    objs.get(s.id)?.classList.remove('mmap-open');
    if (document.activeElement && s.scene.contains(document.activeElement)) document.activeElement.blur();
    if (!quick) goView(s.cam.x, s.cam.y, s.cam.z);
    renderCard(s.id);
  }
  // Veil: covers exactly the screen whatever the zoom (called by applyView)
  function view() {
    const s = st.open; if (!s) return;
    const z = V.z, st2 = s.veil.style;
    st2.left = (-V.x / z - 2) + 'px'; st2.top = (-V.y / z - 2) + 'px';
    st2.width = (vp.clientWidth / z + 4) + 'px'; st2.height = (vp.clientHeight / z + 4) + 'px';
  }
  // Opening camera: root and first level framed, never zoomed out below ZOOM_MIN (big maps: centred on the root)
  function camera(s) {
    const L = s.lay; if (!L) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const k in L.pos) {
      const p = L.pos[k]; if (p.depth > 1) continue;
      x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + p.w); y1 = Math.max(y1, p.y + p.h);
    }
    const W = vp.clientWidth, H = vp.clientHeight, pad = 60;
    const fz = Math.min((W - 2 * pad) / (x1 - x0 || 1), (H - 2 * pad - 70) / (y1 - y0 || 1));
    const z = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, fz));
    const fits = fz >= ZOOM_MIN, rp = L.pos[s.map.rootId];
    const cx = s.origin[0] + (fits ? (x0 + x1) / 2 : rp.x + rp.w / 2), cy = s.origin[1] + (fits ? (y0 + y1) / 2 : rp.y + rp.h / 2);
    goView(W / 2 - cx * z, (H - 70) / 2 - cy * z, z);
  }
  // Node sizes: measured on a hidden node of the same style, main branches in their bold font (cache by style + text).
  // Fractional width rounded up + 1 px: offsetWidth rounds (71.48 -> 71) and the text would wrap out of its box
  function measure(s) {
    return (text, isRoot, depth) => {
      const d1 = !isRoot && depth === 1, k = (isRoot ? 'R|' : d1 ? 'B|' : 'N|') + text;
      let v = st.measure.get(k);
      if (v) return v;
      if (st.measure.size > 6000) st.measure.clear();
      s.meas.classList.toggle('mmap-root', !!isRoot); s.meas.classList.toggle('mmap-d1', d1);
      s.meas.textContent = text || '​';
      const cs = getComputedStyle(s.meas), L = MM().LAYOUT; // used size in layout px, fractional, not zoomed
      v = { w: Math.min(L.maxW, Math.max(L.minW, Math.ceil(parseFloat(cs.width)) + 1)), h: Math.ceil(parseFloat(cs.height)) };
      st.measure.set(k, v);
      return v;
    };
  }
  const colorCss = (c) => (!c ? '' : c[0] === '#' ? c : `var(--mmap-${c})`);
  function render(s) {
    if (st.open !== s) return;
    const map = s.map, L = (s.lay = MM().layoutTree(map, { measure: measure(s) }));
    const seen = new Set();
    for (const id in L.pos) {
      const p = L.pos[id], n = map.nodes[id];
      let el = s.els.get(id);
      if (!el) {
        el = document.createElement('div');
        el.className = 'mmap-node';
        el.dataset.n = id;
        el.setAttribute('role', 'treeitem');
        el.innerHTML = '<span class="mmap-t"></span>';
        s.layer.appendChild(el);
        s.els.set(id, el);
      }
      seen.add(id);
      const sig = `${p.x}|${p.y}|${p.w}|${p.h}|${p.color}|${p.depth}|${p.folded || 0}|${id === s.sel}`;
      if (el._sig !== sig) {
        el._sig = sig;
        el.style.left = p.x + 'px'; el.style.top = p.y + 'px'; el.style.width = p.w + 'px'; el.style.height = p.h + 'px';
        el.style.setProperty('--mmc', colorCss(p.color) || 'var(--mmap-root)');
        el.classList.toggle('mmap-root', !!p.root); el.classList.toggle('mmap-d1', p.depth === 1);
        el.classList.toggle('sel', id === s.sel);
        el.setAttribute('aria-selected', String(id === s.sel));
        let more = el.querySelector('.mmap-more');
        if (p.folded) { if (!more) { more = document.createElement('span'); more.className = 'mmap-more'; el.appendChild(more); } more.textContent = '+' + p.folded; more.classList.toggle('left', p.side === 'left'); }
        else more?.remove();
        if (p.folded) el.setAttribute('aria-expanded', 'false'); else if (n.children.length) el.setAttribute('aria-expanded', 'true'); else el.removeAttribute('aria-expanded');
      }
      if (!(s.edit && s.edit.id === id) && el._txt !== n.text) { el._txt = n.text; el.firstChild.textContent = n.text; }
    }
    for (const [id, el] of s.els) if (!seen.has(id)) { el.remove(); s.els.delete(id); }
    // Links: from the parent's outer edge to the child's inner edge (cubic curve)
    let d = '';
    const paths = [];
    for (const id in L.pos) {
      const n = map.nodes[id]; if (!n.parentId || !L.pos[n.parentId]) continue;
      const a = L.pos[n.parentId], b = L.pos[id], left = b.side === 'left';
      const x1 = left ? a.x : a.x + a.w, y1 = a.y + a.h / 2, x2 = left ? b.x + b.w : b.x, y2 = b.y + b.h / 2, mx = (x1 + x2) / 2;
      d = `M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`;
      paths.push(`<path d="${d}" style="stroke:${colorCss(b.color) || 'var(--mmap-line)'}"/>`);
    }
    const html = paths.join('');
    if (s.svg._html !== html) { s.svg._html = html; s.svg.innerHTML = html; }
    const rp = L.pos[map.rootId], fb = s.scene.querySelector('.mmap-fold');
    fb.style.left = (rp.x + rp.w / 2) + 'px'; fb.style.top = (rp.y - 40) + 'px';
    if (s.edit) placeEdit(s);
  }
  // Selected node kept in view (keyboard moves): the camera follows only when it leaves the screen
  function reveal(s, id) {
    const p = s.lay?.pos[id]; if (!p) return;
    const z = V.z, sx = (s.origin[0] + p.x) * z + V.x, sy = (s.origin[1] + p.y) * z + V.y, m = 40;
    let dx = 0, dy = 0;
    if (sx < m) dx = m - sx; else if (sx + p.w * z > vp.clientWidth - m) dx = vp.clientWidth - m - (sx + p.w * z);
    if (sy < m) dy = m - sy; else if (sy + p.h * z > vp.clientHeight - 90) dy = vp.clientHeight - 90 - (sy + p.h * z);
    if (dx || dy) goView(V.x + dx, V.y + dy, z);
  }
  function select(s, id) { if (!s.map.nodes[id]) return; s.sel = id; render(s); reveal(s, id); }

  // ---------- changes, undo, save ----------
  // r: result of a MindMap operation; recorded as one undo step from `before` (default: the current map)
  function apply(s, r, before = s.map) {
    if (r.err) { if (r.err === 'limit') toast(i18n.t('ui.mm_limite', MM().LIMITS.nodes)); return false; }
    if (r.map === s.map && before === s.map) return false;
    s.hist.record(before, r.map);
    s.map = r.map;
    changed(s);
    return true;
  }
  function changed(s) {
    s.dirty = true;
    clearTimeout(s.timer); s.timer = setTimeout(() => flush(s), SAVE_MS);
    if (!s.map.nodes[s.sel]) s.sel = s.map.rootId;
    render(s);
  }
  // Undo / redo: the proposals waiting in the current map are kept (otherwise one that arrived since would vanish)
  function undo(s, redo) {
    if (s.edit) commitEdit(s);
    const m = redo ? s.hist.redo(s.map) : s.hist.undo(s.map); if (!m) return;
    s.map = { ...m, pending: s.map.pending, pmt: s.map.pmt };
    changed(s);
  }
  // Whole map, ~500 ms after the last change; one save at a time, each from the mt the previous answer gave.
  // 409: changed elsewhere → toast, server version shown (undo history cleared)
  function flush(s, keepalive) {
    clearTimeout(s.timer); s.timer = 0;
    if (s.saving) { s.again = true; return s.saving; }
    if (!s.dirty) return Promise.resolve();
    const m = s.map;
    s.dirty = false;
    s.saving = (async () => {
      try {
        const j = await post([{ op: 'save', id: s.mid, mt: s.baseMt, rootId: m.rootId, nodes: m.nodes, by: 'director' }], keepalive);
        if (j.map) { s.baseMt = j.map.mt; s.map = { ...s.map, pending: j.map.pending || [], pmt: j.map.pmt }; }
      } catch (e) {
        if (e.status === 409 && e.map) { toast(i18n.t('ui.mm_conflit')); s.dirty = false; s.again = false; if (s.edit) cancelEdit(s); adopt(s, e.map); }
        else if (e.status === 404) { toast(i18n.t('ui.mm_introuvable')); s.dirty = false; s.again = false; }
        else { toast(i18n.t('ui.mm_err', e.message)); s.dirty = true; clearTimeout(s.timer); s.timer = setTimeout(() => flush(s), 4000); }
      } finally {
        s.saving = null;
        if (s.again) { s.again = false; if (s.dirty) flush(s); }
      }
    })();
    return s.saving;
  }
  // Pending save of the unfolded map sent now (before an `accept`, at pagehide): resolves once the server answered
  function flushOpen(keepalive) { const s = st.open; return s ? flush(s, keepalive) : Promise.resolve(); }

  // ---------- edit ----------
  // Text field over the node; text applied live (layout follows, no undo step), validated by finishEdit as ONE step
  // from `before` (for a node just created by Tab / Enter: the map before the creation)
  function startEdit(s, id, seed, selectAll, before, created) {
    if (s.edit) commitEdit(s);
    const el = s.els.get(id), n = s.map.nodes[id]; if (!el || !n) return;
    s.sel = id;
    const ta = document.createElement('textarea');
    ta.className = 'mmap-edit'; ta.rows = 1; ta.spellcheck = false;
    ta.maxLength = MM().LIMITS.text;
    ta.setAttribute('aria-label', i18n.t('ui.mm_texte'));
    ta.value = seed != null ? seed : n.text;
    s.edit = { id, before: before || s.map, created: !!created, prev: created, ta };
    el.classList.add('editing');
    el.firstChild.textContent = '';
    el.appendChild(ta);
    ta.addEventListener('input', () => {
      if (s.edit?.ta !== ta) return;
      const r = MM().rename(s.map, id, ta.value, opt());
      if (!r.err) { s.map = r.map; render(s); }
    });
    ta.addEventListener('blur', () => { if (s.edit?.ta === ta && st.open === s) commitEdit(s); });
    if (seed != null && seed !== n.text) { const r = MM().rename(s.map, id, seed, opt()); if (!r.err) s.map = r.map; }
    render(s);
    ta.focus({ preventScroll: true });
    if (selectAll) ta.select(); else ta.setSelectionRange(ta.value.length, ta.value.length);
    reveal(s, id);
  }
  function placeEdit(s) { s.els.get(s.edit.id)?.classList.add('editing'); }
  function endEditDom(s) {
    const e = s.edit; s.edit = null;
    const el = s.els.get(e.id);
    if (el) { el.classList.remove('editing'); el._txt = null; }
    e.ta.remove();
    if (st.open === s && document.activeElement !== s.layer) s.layer.focus({ preventScroll: true });
    return e;
  }
  function commitEdit(s) {
    if (!s.edit) return;
    const e = endEditDom(s), parent = s.map.nodes[e.id]?.parentId;
    const r = MM().finishEdit(s.map, e.id, opt());
    if (r.err) { render(s); return; }
    const was = e.before.nodes[e.id], now = r.map.nodes[e.id];
    if (e.created && !now) { // created then left empty: as if nothing happened
      s.map = { ...e.before, pending: s.map.pending, pmt: s.map.pmt };
      s.sel = s.map.nodes[e.prev] ? e.prev : s.map.rootId;
      render(s); return;
    }
    if (was && now && was.text === now.text) { s.map = { ...e.before, pending: s.map.pending, pmt: s.map.pmt }; render(s); return; } // text unchanged
    if (!now) s.sel = parent && r.map.nodes[parent] ? parent : r.map.rootId; // emptied leaf: deleted
    apply(s, r, e.before);
  }
  function cancelEdit(s) { if (s.edit) endEditDom(s); }
  // New node (Tab: child, Enter: sibling) in edit mode, one undo step with its text
  function addNode(s, kind) {
    if (s.edit) commitEdit(s);
    const before = s.map, id = s.sel;
    const r = kind === 'child' || id === s.map.rootId ? MM().addChild(s.map, id, '', undefined, opt()) : MM().addSibling(s.map, id, '', opt());
    if (r.err) { if (r.err === 'limit') toast(i18n.t('ui.mm_limite', MM().LIMITS.nodes)); return; }
    s.map = r.map; s.sel = r.id;
    render(s);
    startEdit(s, r.id, null, false, before, id);
  }

  // ---------- keyboard ----------
  // Spatial arrows: → / ← go to the first child on the right side / left side (root: first main branch of that side),
  // or to the parent when it lies that way; ↑ / ↓ to the previous / next sibling (main branches: same side)
  function neighbour(s, key) {
    const m = s.map, n = m.nodes[s.sel], L = s.lay.pos, p = L[s.sel]; if (!n || !p) return null;
    const visKids = (x) => (x.collapsed ? [] : x.children.filter((k) => L[k]));
    if (key === 'ArrowLeft' || key === 'ArrowRight') {
      const toLeft = key === 'ArrowLeft';
      if (n.id === m.rootId) return visKids(n).find((k) => (L[k].side === 'left') === toLeft) || null;
      const outward = (p.side === 'left') === toLeft;
      if (outward) return visKids(n)[0] || null;
      return n.parentId;
    }
    if (n.id === m.rootId) return null;
    const sibs = m.nodes[n.parentId].children.filter((k) => L[k] && (n.parentId !== m.rootId || L[k].side === p.side));
    const i = sibs.indexOf(n.id) + (key === 'ArrowUp' ? -1 : 1);
    return sibs[i] || null;
  }
  const passKey = (e) => (e.ctrlKey || e.metaKey) && !e.altKey && ['+', '=', '-', '_', '0', 'Add', 'Subtract'].includes(e.key); // desk zoom
  function onKey(e) {
    const s = st.open; if (!s) return;
    if (passKey(e)) return;
    e.stopImmediatePropagation();
    const k = e.key, ctrl = e.ctrlKey || e.metaKey;
    if (s.edit && e.target === s.edit.ta) {
      if (e.isComposing) return;
      if (k === 'Enter' && !e.shiftKey && !ctrl) { e.preventDefault(); commitEdit(s); }
      else if (k === 'Escape') { e.preventDefault(); commitEdit(s); }
      else if (k === 'Tab') { e.preventDefault(); commitEdit(s); if (e.shiftKey) apply(s, MM().outdent(s.map, s.sel, opt())); else addNode(s, 'child'); }
      return; // anything else: the field (Shift+Enter: line break, folded to a space at the end of the edit)
    }
    if (s.edit) commitEdit(s); // focus elsewhere (toast button...)
    const done = () => e.preventDefault();
    if (ctrl && !e.altKey && (k === 'z' || k === 'Z')) { done(); undo(s, e.shiftKey); return; }
    if (ctrl && !e.altKey && (k === 'y' || k === 'Y')) { done(); undo(s, true); return; }
    if (ctrl) return; // Ctrl+C / Ctrl+V: copy / paste events below; others: nothing on the map
    if (e.altKey && (k === 'ArrowUp' || k === 'ArrowDown')) { done(); apply(s, MM().reorder(s.map, s.sel, k === 'ArrowUp' ? -1 : 1, opt())); reveal(s, s.sel); return; }
    if (e.altKey) return;
    if (k === 'Escape') { done(); fold(); return; }
    if (k === 'Tab') { done(); if (e.shiftKey) { apply(s, MM().outdent(s.map, s.sel, opt())); reveal(s, s.sel); } else addNode(s, 'child'); return; }
    if (k === 'Enter') { done(); addNode(s, 'sibling'); return; }
    if (k === 'F2') { done(); startEdit(s, s.sel); return; }
    if (k === 'Delete' || k === 'Backspace') {
      done();
      const n = s.map.nodes[s.sel]; if (!n || s.sel === s.map.rootId) return;
      const p = s.map.nodes[n.parentId], i = p.children.indexOf(s.sel);
      if (apply(s, MM().remove(s.map, s.sel, opt()))) select(s, p.children[i + 1] || p.children[i - 1] || p.id);
      return;
    }
    if (k === ' ' || k === 'Spacebar') { done(); apply(s, MM().toggleCollapse(s.map, s.sel, undefined, opt())); return; }
    if (k.startsWith('Arrow')) { done(); const t = neighbour(s, k); if (t) select(s, t); return; }
    if (k.length === 1 && !e.isComposing) { done(); startEdit(s, s.sel, k, false); return; } // typing on a node: replaces its text
    if (k === 'Process' || k === 'Dead') startEdit(s, s.sel, '', false); // IME / dead key: the field takes the composition
  }
  // Copy / paste of a branch as an indented list (works over plain http: no navigator.clipboard)
  function onCopy(e) {
    const s = st.open; if (!s) return;
    if (s.edit && e.target === s.edit.ta) { e.stopImmediatePropagation(); return; }
    e.stopImmediatePropagation(); e.preventDefault();
    e.clipboardData?.setData('text/plain', MM().exportOutline(s.map, { from: s.sel }));
  }
  function onPaste(e) {
    const s = st.open; if (!s) return;
    e.stopImmediatePropagation();
    if (s.edit && e.target === s.edit.ta) return; // pasted into the field as text
    e.preventDefault();
    const text = e.clipboardData?.getData('text/plain') || '';
    if (!text.trim()) return;
    const r = MM().insertOutline(s.map, s.sel, text, opt());
    if (r.err === 'limit') toast(i18n.t('ui.mm_limite', MM().LIMITS.nodes));
    if (r.ids?.length && apply(s, { map: r.map })) select(s, r.ids[0]);
  }

  // ---------- mouse on the unfolded map ----------
  // Veil: drag = pan, click without moving = fold, right button: nothing (no floor menu). Wheel and middle button go
  // on to the desk (zoom, pan). Node: click selects, double-click edits. Never the desk's dblclick (See all).
  function sceneEvents(s) {
    const sc = s.scene;
    sc.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button === 1) return;
      e.stopPropagation();
      if (e.target.closest('.mmap-edit,.mmap-fold')) return;
      e.preventDefault();
      const n = e.target.closest('.mmap-node');
      if (n && n.dataset.n) { if (s.edit && s.edit.id !== n.dataset.n) commitEdit(s); select(s, n.dataset.n); s.layer.focus({ preventScroll: true }); return; }
      if (s.edit) commitEdit(s);
      s.layer.focus({ preventScroll: true });
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      s.drag = { pid: e.pointerId, x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: false };
      try { sc.setPointerCapture(e.pointerId); } catch (er) { /* released */ }
    });
    sc.addEventListener('pointermove', (e) => {
      const d = s.drag; if (!d || d.pid !== e.pointerId) return;
      if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 3) return;
      d.moved = true;
      panBy(e.clientX - d.x, e.clientY - d.y); d.x = e.clientX; d.y = e.clientY;
    });
    const end = (e) => {
      const d = s.drag; if (!d || d.pid !== e.pointerId) return;
      s.drag = null;
      if (e.type === 'pointerup' && !d.moved) fold();
    };
    sc.addEventListener('pointerup', end); sc.addEventListener('pointercancel', end);
    for (const t of ['click', 'contextmenu', 'auxclick']) sc.addEventListener(t, (e) => {
      e.stopPropagation();
      if (t === 'contextmenu') e.preventDefault();
      if (t === 'click' && e.target.closest('.mmap-fold')) fold();
    });
    sc.addEventListener('dblclick', (e) => {
      e.stopPropagation(); e.preventDefault();
      const n = e.target.closest('.mmap-node'); if (n && n.dataset.n && !e.target.closest('.mmap-edit')) startEdit(s, n.dataset.n);
    });
  }

  // ---------- wiring (called once by app.js) ----------
  function init() {
    addEventListener('keydown', onKey, true);
    addEventListener('copy', onCopy, true);
    addEventListener('paste', onPaste, true);
    // A font that arrives after the first measures: cached sizes are those of the fallback font
    document.fonts?.addEventListener?.('loadingdone', () => { st.measure.clear(); if (st.open) render(st.open); });
    addEventListener('pagehide', () => { if (st.open?.edit) commitEdit(st.open); flushOpen(true); }); // text being typed too
    // Card: double-click unfolds. The drag of the card captures the pointer on #vp, so the dblclick is targeted at #vp:
    // the card is found under the pointer (capture phase: before the desk's framing on double-click)
    vp.addEventListener('dblclick', (e) => {
      if (isPhone() || st.open) return;
      const t = document.elementFromPoint(e.clientX, e.clientY);
      const c = t?.closest?.('.mmap-card'); if (!c || t.closest('button')) return;
      e.stopImmediatePropagation(); e.preventDefault();
      getSelection().removeAllRanges();
      unfold(c.dataset.obj);
    }, true);
    // Click on the card without moving: its face takes the focus (Enter then unfolds)
    world.addEventListener('pointerdown', (e) => { const c = e.target.closest?.('.mmap-card'); if (c) c._at = [e.clientX, e.clientY]; }, true);
    vp.addEventListener('click', (e) => {
      if (st.open || isPhone()) return;
      const t = e.target === vp ? document.elementFromPoint(e.clientX, e.clientY) : e.target;
      const c = t?.closest?.('.mmap-card'); if (!c || t.closest('button')) return;
      const at = c._at; c._at = null;
      if (at && Math.hypot(e.clientX - at[0], e.clientY - at[1]) > 4) return;
      c.querySelector('.mmap-face').focus({ preventScroll: true });
    });
    world.addEventListener('keydown', (e) => {
      const f = e.target.closest?.('.mmap-face'); if (!f || (e.key !== 'Enter' && e.key !== ' ')) return;
      e.preventDefault(); e.stopPropagation();
      unfold(f.closest('.mmap-card').dataset.obj);
    });
  }

  return { PFX, st, init, poll, sum, live, titleOf, ideas, isCard, openCard, close, closed, create, closedMaps, unfold, fold,
    view, flush: flushOpen, isOpen: () => !!st.open };
})();
