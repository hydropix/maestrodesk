'use strict';
/* Maestro — mind maps on the desk (docs/mindmap-desk.md): folded card m:<id> (layout window, type 'mindmap'),
   unfolded map drawn in #world in a desk window (chassis, inset screen, title bar with « Replier » and ×) above a darkened veil, keyboard editing, autosave with the `mt` check.
   Loaded before layout.js (which loads app.js): everything here runs at call time and uses the globals of app.js
   (vp, world, V, objs, wins, pos, register, closeWin, panBy, goView, toast, i18n...); app.js calls MMUI.init() before
   it restores the windows. Model: MindMap (mindmap.js). One global: MMUI. */
const MMUI = (() => {
  const PFX = 'm:', SAVE_MS = 500, CARD_W = 240, CARD_H = 140, ZOOM_MIN = 0.5, ZOOM_MAX = 1;
  const TWEEN_MS = 180, OUT_MS = 200, DRAG_PX = 4, EDGE_PX = 28; // layout tween, fade out, drag threshold, auto-pan band
  // Unfolded window: margin to the viewport, chassis padding, title bar height (.mmap-frame / .mmap-wbar in app.css), in px of
  // the interface: × uiK() on the screen, like the title bar, the hint and the proposals, which are in #vp (--ui-k)
  const WIN_M = 20, WIN_PAD = 12, WIN_BAR = 46;
  // Inset screen of the unfolded window, in viewport px: the map is framed, revealed and clipped to it
  const scr = () => { const k = uiK(), e = (WIN_M + WIN_PAD) * k; return { x0: e, y0: (WIN_M + WIN_BAR) * k, x1: vp.clientWidth - e, y1: vp.clientHeight - e }; };
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const MM = () => MindMap;
  const st = {
    srv: { rev: -1, maps: [] }, loaded: false, getting: false,
    open: null, // session of the unfolded map (one at a time), see unfold()
    folding: null, // save sent by the last fold: awaited before the next unfold reads the map (else its mt is stale)
    measure: new Map(), // 'R|text' / 'N|text' -> {w, h}
    drops: new Map(), // 'mid|pid' -> Set of refs / node ids the Director removed from that proposal (kept across folds)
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
    if (s.dirty || s.saving || s.edit || s.reading || s.nd || s.accepting) return;
    s.reading = true;
    try {
      const m = await getMap(s.mid);
      if (st.open !== s || s.dirty || s.saving || s.edit || s.nd || s.accepting) return;
      const had = new Set((s.map.pending || []).map((q) => q.pid));
      if (m.mt !== s.baseMt) adopt(s, m);
      else { s.map = { ...s.map, pending: m.pending || [], pmt: m.pmt }; render(s); }
      if ((m.pending || []).some((q) => !had.has(q.pid))) toast(i18n.t('ui.mm_p_nouvelle')); // shown live in the panel
    } catch (e) { /* next poll */ } finally { s.reading = false; }
  }
  function adopt(s, m) {
    s.map = m; s.baseMt = m.mt; s.hist.clear();
    if (!m.nodes[s.sel]) s.sel = m.rootId;
    prune(s);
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
  /* Session s: {id: window, mid, map, baseMt (server mt the next save starts from), hist, sel (focused node),
     multi: Set (multiple selection, empty = sel alone), edit: null | {id, before, created, ta}, dirty, timer, saving
     (promise), cam: desk view before, origin: [x, y] card centre, scene, veil, layer, svg, meas, els: Map(node id ->
     el), paths: Map(node id -> link to its parent), lay (last layout), shown (positions drawn now), tw (tween), drag
     (pan of the veil), nd (drag of nodes), menu (context menu), pv (pid of the proposal previewed on the map, or null),
     pvc (its preview, see preview()), drawn (map drawn: s.map, or the preview's), panel (proposals panel in #vp),
     accepting (accept / refuse waiting for the server: edits and re-reads held)} */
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
      multi: new Set(), paths: new Map(), shown: null, tw: null, nd: null, menu: null,
      pv: editRoot ? null : (map.pending || [])[0]?.pid || null, pvc: null, drawn: map, panel: null, ghosts: new Map(), accepting: false, dropv: 0,
    };
    s.scene = document.createElement('div');
    s.scene.className = 'mmap-scene' + (calm() ? '' : ' mmap-enter');
    s.scene.innerHTML = `<div class="mmap-veil"></div><div class="mmap-frame" aria-hidden="true"><div class="mmap-win"></div><div class="mmap-scr"></div></div><div class="mmap-layer" tabindex="-1" role="tree" aria-multiselectable="true" aria-label="${esc(i18n.t('ui.mm_carte_aria'))}">` +
      `<svg class="mmap-links" width="1" height="1" aria-hidden="true"></svg><div class="mmap-node mmap-meas" aria-hidden="true"></div><div class="mmap-drop" hidden></div></div>`;
    s.veil = s.scene.firstChild; s.layer = s.scene.querySelector('.mmap-layer'); s.dropEl = s.scene.querySelector('.mmap-drop');
    s.svg = s.scene.querySelector('.mmap-links'); s.meas = s.scene.querySelector('.mmap-meas'); s.frame = s.scene.querySelector('.mmap-frame');
    s.layer.style.left = s.origin[0] + 'px'; s.layer.style.top = s.origin[1] + 'px';
    world.appendChild(s.scene);
    s.hint = document.createElement('div');
    s.hint.className = 'mmap-hint'; s.hint.textContent = i18n.t('ui.mm_aide');
    vp.appendChild(s.hint);
    s.bar = winBar(s);
    vp.appendChild(s.bar);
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
  // Fold: edit validated, pending save sent, desk camera given back (selection of the desk untouched). The scene fades
  // out (class mmap-leave: no pointer events, removed by a timer, at once with reduced motion)
  function fold(quick) {
    const s = st.open; if (!s) return;
    if (s.nd) dragEnd(s, false);
    closeMenu(s);
    if (s.edit) commitEdit(s);
    if (s.dirty || s.saving) { const p = (st.folding = flush(s).catch(() => {})); p.then(() => { if (st.folding === p) st.folding = null; }); }
    st.open = null;
    if (s.tw) { cancelAnimationFrame(s.tw.raf); s.tw = null; }
    if (calm() || quick) s.scene.remove();
    else { s.scene.classList.remove('mmap-enter'); s.scene.classList.add('mmap-leave'); setTimeout(() => s.scene.remove(), OUT_MS); }
    s.hint.remove();
    s.bar.remove();
    s.panel?.remove();
    document.body.classList.remove('mmap-on');
    objs.get(s.id)?.classList.remove('mmap-open');
    if (document.activeElement && s.scene.contains(document.activeElement)) document.activeElement.blur();
    if (!quick) goView(s.cam.x, s.cam.y, s.cam.z);
    renderCard(s.id);
  }
  // Title bar of the unfolded window (in #vp, screen px): map icon, title, « Mind map · n idées », « Replier », ×
  // (leaves the map like « Replier »: the card stays on the desk, at its place; only the card's own × closes it).
  // Its events never reach the desk
  function winBar(s) {
    const b = document.createElement('div');
    b.className = 'win-bar mmap-wbar';
    b.innerHTML = `<span class="wtile" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${WIN_ICO.mm}</svg></span>` +
      `<div class="win-t"><div class="win-name mmap-wname"></div><div class="lbl mmap-wsub"></div></div>` +
      `<button type="button" class="key win-btn mmap-fold" title="${esc(i18n.t('ui.mm_replier_t'))}">${esc(i18n.t('ui.mm_replier'))}</button>` +
      `<button type="button" class="key win-btn win-x mmap-wx" aria-label="${esc(i18n.t('ui.fermer'))}" title="${esc(i18n.t('ui.mm_quitter'))}">×</button>`;
    for (const t of ['pointerdown', 'click', 'dblclick', 'contextmenu', 'auxclick']) b.addEventListener(t, (e) => {
      e.stopPropagation();
      if (t === 'contextmenu') e.preventDefault();
      if (t !== 'click' || st.open !== s) return;
      if (e.target.closest('.mmap-fold,.mmap-wx')) fold();
    });
    return b;
  }
  function barText(s, map) {
    setText(s.bar.querySelector('.mmap-wname'), map.nodes[map.rootId]?.text || untitled());
    setText(s.bar.querySelector('.mmap-wsub'), `${i18n.t('ui.mm_kicker')} · ${ideas(Object.keys(map.nodes).length)}`);
  }
  // Veil: covers exactly the screen whatever the zoom; window frame: size of the interface (scaled by uiK / zoom); the map
  // layer clipped to the inset screen (called by applyView)
  function view() {
    const s = st.open; if (!s) return;
    const z = V.z, st2 = s.veil.style, W = vp.clientWidth, H = vp.clientHeight;
    st2.left = (-V.x / z - 2) + 'px'; st2.top = (-V.y / z - 2) + 'px';
    st2.width = (W / z + 4) + 'px'; st2.height = (H / z + 4) + 'px';
    const f = s.frame.style, k = uiK(), m = WIN_M * k;
    f.left = ((m - V.x) / z) + 'px'; f.top = ((m - V.y) / z) + 'px';
    f.width = (W / k - 2 * WIN_M) + 'px'; f.height = (H / k - 2 * WIN_M) + 'px'; f.transform = `scale(${k / z})`;
    const r = scr(), lx = (x) => ((x - V.x) / z - s.origin[0]).toFixed(1) + 'px', ly = (y) => ((y - V.y) / z - s.origin[1]).toFixed(1) + 'px';
    s.layer.style.clipPath = `polygon(${lx(r.x0)} ${ly(r.y0)}, ${lx(r.x1)} ${ly(r.y0)}, ${lx(r.x1)} ${ly(r.y1)}, ${lx(r.x0)} ${ly(r.y1)})`;
  }
  // Opening camera: root and first level framed, never zoomed out below ZOOM_MIN (big maps: centred on the root)
  function camera(s) {
    const L = s.lay; if (!L) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const k in L.pos) {
      const p = L.pos[k]; if (p.depth > 1) continue;
      x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + p.w); y1 = Math.max(y1, p.y + p.h);
    }
    const r = scr(), W = r.x1 - r.x0, H = r.y1 - r.y0, pad = 50;
    const fz = Math.min((W - 2 * pad) / (x1 - x0 || 1), (H - 2 * pad - 50) / (y1 - y0 || 1));
    const z = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, fz));
    const fits = fz >= ZOOM_MIN, rp = L.pos[s.map.rootId];
    const cx = s.origin[0] + (fits ? (x0 + x1) / 2 : rp.x + rp.w / 2), cy = s.origin[1] + (fits ? (y0 + y1) / 2 : rp.y + rp.h / 2);
    goView(r.x0 + W / 2 - cx * z, r.y0 + (H - 50) / 2 - cy * z, z);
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
  const SVGNS = 'http://www.w3.org/2000/svg';
  const isSel = (s, id) => id === s.sel || s.multi.has(id);
  // Selection acted on (Delete, colour, copy, drag): its top nodes in tree order
  const selIds = (s) => (s.multi.size ? MM().topLevel(s.map, [...s.multi]) : [s.sel]);
  function prune(s) { for (const k of [...s.multi]) if (!s.map.nodes[k]) s.multi.delete(k); if (s.multi.size < 2) s.multi.clear(); }
  // Colour shown: the node's own or its branch's; a main branch without one (accepted proposal) takes the palette in
  // the order of the root's children, so every main branch has its colour
  function shownColors(map, L) {
    const P = MM().PALETTE, root = map.nodes[map.rootId], main = {}, out = {};
    root.children.forEach((k, i) => { main[k] = map.nodes[k].color || P[i % P.length]; });
    for (const id in L) {
      if (L[id].color) { out[id] = L[id].color; continue; }
      let n = map.nodes[id];
      while (n && n.parentId && n.parentId !== map.rootId) n = map.nodes[n.parentId];
      out[id] = n && main[n.id] ? main[n.id] : null;
    }
    return out;
  }
  // A node leaving the map (deleted, branch folded): fades where it is, then removed
  function out(el) {
    if (calm()) { el.remove(); return; }
    el.classList.add('mmap-out'); el.classList.remove('sel');
    setTimeout(() => el.remove(), OUT_MS);
  }
  function nodeEl(s, id, isRoot) {
    const el = document.createElement('div');
    el.className = 'mmap-node';
    el.dataset.n = id;
    el.setAttribute('role', 'treeitem');
    const plus = (side) => `<button type="button" class="mmap-plus${side === 'left' ? ' left' : ''}" tabindex="-1" data-side="${side}" title="${esc(i18n.t('ui.mm_plus'))}" aria-label="${esc(i18n.t('ui.mm_plus'))}">+</button>`;
    el.innerHTML = '<span class="mmap-t"></span>' + (isRoot ? plus('right') + plus('left') : plus('right')); // the text first: el.firstChild
    s.layer.appendChild(el);
    s.els.set(id, el);
    return el;
  }
  function render(s) {
    if (st.open !== s) return;
    const pv = preview(s), mk = pv ? pv.marks : {}, map = (s.drawn = pv ? pv.map : s.map);
    const L = (s.lay = MM().layoutTree(map, { measure: measure(s) })).pos, col = shownColors(map, L);
    const seen = new Set(), fresh = !!s.shown;
    for (const id in L) {
      const p = L[id], n = map.nodes[id];
      let el = s.els.get(id);
      if (!el) { el = nodeEl(s, id, !!p.root); if (fresh && !calm()) el.classList.add('mmap-in'); }
      seen.add(id);
      const c = colorCss(col[id]), kids = n.children.length, sel = isSel(s, id);
      const sig = `${p.w}|${p.h}|${c}|${p.depth}|${p.side}|${p.folded || 0}|${kids}|${sel}|${id === s.sel}`;
      if (el._sig !== sig) {
        el._sig = sig;
        el.style.width = p.w + 'px'; el.style.height = p.h + 'px';
        el.style.setProperty('--mmc', c || 'var(--mmap-root)');
        el.classList.toggle('mmap-root', !!p.root); el.classList.toggle('mmap-d1', p.depth === 1);
        el.classList.toggle('sel', sel); el.classList.toggle('cur', id === s.sel && s.multi.size > 0);
        el.setAttribute('aria-selected', String(sel));
        if (!p.root) el.querySelector('.mmap-plus').classList.toggle('left', p.side === 'left');
        // Chevron: folded = always shown with the count of hidden ideas; unfolded = on hover, folds the branch
        let ch = el.querySelector('.mmap-chev');
        if (kids && !p.root) {
          if (!ch) { ch = document.createElement('button'); ch.type = 'button'; ch.className = 'mmap-chev'; ch.tabIndex = -1; el.appendChild(ch); }
          const left = p.side === 'left', f = p.folded || 0;
          ch.classList.toggle('left', left); ch.classList.toggle('folded', !!f);
          ch.textContent = f ? (left ? `${f} ‹` : `› ${f}`) : (left ? '›' : '‹');
          const t = f ? (i18n.many(f) ? i18n.t('ui.mm_chev_deplier_n', f) : i18n.t('ui.mm_chev_deplier_1', f)) : i18n.t('ui.mm_chev_plier');
          ch.title = t; ch.setAttribute('aria-label', t);
        } else ch?.remove();
        if (p.folded) el.setAttribute('aria-expanded', 'false'); else if (kids) el.setAttribute('aria-expanded', 'true'); else el.removeAttribute('aria-expanded');
      }
      if (!(s.edit && s.edit.id === id) && el._txt !== n.text) { el._txt = n.text; el.firstChild.textContent = n.text; }
      markNode(el, mk[id]);
    }
    for (const [id, el] of s.els) if (!seen.has(id)) { out(el); s.els.delete(id); }
    // Links: one path per child, keyed (moved with the nodes by draw), stroke = branch colour
    for (const id in L) {
      const n = map.nodes[id]; if (!n.parentId || !L[n.parentId]) continue;
      let path = s.paths.get(id);
      if (!path) { path = document.createElementNS(SVGNS, 'path'); s.svg.appendChild(path); s.paths.set(id, path); }
      const stroke = colorCss(col[id]) || 'var(--mmap-line)';
      if (path._c !== stroke) { path._c = stroke; path.style.stroke = stroke; }
      const m = mk[id], pc = !m ? '' : m.add ? 'p-add' : m.del || m.sub ? 'p-del' : '';
      if (path._pc !== pc) { path._pc = pc; path.setAttribute('class', pc); }
    }
    for (const [id, path] of s.paths) if (!L[id] || !L[map.nodes[id]?.parentId]) { path.remove(); s.paths.delete(id); }
    // Moves of the previewed proposal: the node stays in its place, a ghost link goes to its new parent
    for (const id in mk) {
      if (!mk[id].move || !L[id] || !L[mk[id].move] || s.ghosts.has(id)) continue;
      const g = document.createElementNS(SVGNS, 'path'); g.setAttribute('class', 'mmap-pghost'); s.svg.appendChild(g); s.ghosts.set(id, g);
    }
    for (const [id, g] of s.ghosts) if (!mk[id]?.move || !L[id] || !L[mk[id].move]) { g.remove(); s.ghosts.delete(id); }
    s.scene.classList.toggle('mmap-pv', !!pv);
    const hint = (pv ? i18n.t('ui.mm_p_aide') : i18n.t('ui.mm_aide'));
    if (s.hint.textContent !== hint) s.hint.textContent = hint;
    panel(s, pv);
    barText(s, map);
    if (s.edit) placeEdit(s);
    tween(s);
  }
  // Layout changes move the nodes and their links together (rAF, TWEEN_MS, ease-out) from where they are drawn now;
  // a new node starts from its parent. No tween at the first render nor with reduced motion
  function tween(s) {
    const L = s.lay.pos, to = {};
    for (const id in L) to[id] = { x: L[id].x, y: L[id].y };
    if (s.tw) { cancelAnimationFrame(s.tw.raf); s.tw = null; }
    const from = s.shown;
    if (!from || calm()) { s.shown = to; draw(s, to); return; }
    const start = {}; let moving = false;
    for (const id in to) { // layoutTree fills pos parents first
      const par = s.drawn.nodes[id].parentId;
      const f = from[id] || (par && start[par] ? { x: start[par].x + (L[par].w - L[id].w) / 2, y: start[par].y + (L[par].h - L[id].h) / 2 } : to[id]);
      start[id] = f;
      if (f.x !== to[id].x || f.y !== to[id].y) moving = true;
    }
    if (!moving) { s.shown = to; draw(s, to); return; }
    const t0 = performance.now(), tw = (s.tw = { raf: 0 });
    const step = (now) => {
      if (s.tw !== tw || st.open !== s) return;
      const k = Math.min(1, (now - t0) / TWEEN_MS), e = 1 - (1 - k) ** 3, cur = {};
      for (const id in to) cur[id] = k >= 1 ? to[id] : { x: start[id].x + (to[id].x - start[id].x) * e, y: start[id].y + (to[id].y - start[id].y) * e };
      s.shown = cur; draw(s, cur);
      if (k < 1) tw.raf = requestAnimationFrame(step); else s.tw = null;
    };
    s.shown = start; draw(s, start);
    tw.raf = requestAnimationFrame(step);
  }
  // Positions P {id: {x, y}} (sizes: last layout) applied to the nodes and their links (parent's outer edge to the
  // child's inner edge, cubic curve)
  function draw(s, P) {
    const L = s.lay.pos, N = s.drawn.nodes;
    for (const [id, el] of s.els) {
      const p = P[id]; if (!p) continue;
      if (el._x !== p.x) { el._x = p.x; el.style.left = p.x + 'px'; }
      if (el._y !== p.y) { el._y = p.y; el.style.top = p.y + 'px'; }
    }
    for (const [id, path] of s.paths) {
      const pid = N[id]?.parentId, a = P[pid], b = P[id]; if (!a || !b) continue;
      const A = L[pid], B = L[id], left = B.side === 'left';
      const x1 = left ? a.x : a.x + A.w, y1 = a.y + A.h / 2, x2 = left ? b.x + B.w : b.x, y2 = b.y + B.h / 2, mx = (x1 + x2) / 2;
      const d = `M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`;
      if (path._d !== d) { path._d = d; path.setAttribute('d', d); }
    }
    for (const [id, g] of s.ghosts) {
      const pid = s.pvc?.marks[id]?.move, a = P[pid], b = P[id]; if (!a || !b) continue;
      const A = L[pid], B = L[id], right = b.x + B.w / 2 >= a.x + A.w / 2;
      const x1 = right ? a.x + A.w : a.x, y1 = a.y + A.h / 2, x2 = right ? b.x : b.x + B.w, y2 = b.y + B.h / 2, mx = (x1 + x2) / 2;
      const d = `M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`;
      if (g._d !== d) { g._d = d; g.setAttribute('d', d); }
    }
  }
  // Selected node kept in view (keyboard moves): the camera follows only when it leaves the screen
  function reveal(s, id) {
    const p = s.lay?.pos[id]; if (!p) return;
    const z = V.z, sx = (s.origin[0] + p.x) * z + V.x, sy = (s.origin[1] + p.y) * z + V.y, m = 30, r = scr();
    let dx = 0, dy = 0;
    if (sx < r.x0 + m) dx = r.x0 + m - sx; else if (sx + p.w * z > r.x1 - m) dx = r.x1 - m - (sx + p.w * z);
    if (sy < r.y0 + m) dy = r.y0 + m - sy; else if (sy + p.h * z > r.y1 - 60) dy = r.y1 - 60 - (sy + p.h * z);
    if (dx || dy) goView(V.x + dx, V.y + dy, z);
  }
  function select(s, id) { if (!s.map.nodes[id]) return; s.sel = id; s.multi.clear(); render(s); reveal(s, id); }
  // Ctrl / Shift + click: adds or removes the node from the selection (the focused node follows)
  function toggleSel(s, id) {
    if (!s.multi.size) s.multi.add(s.sel);
    if (s.multi.has(id)) { s.multi.delete(id); if (s.sel === id) s.sel = [...s.multi][0] ?? s.map.rootId; } else { s.multi.add(id); s.sel = id; }
    if (s.multi.size < 2) { if (s.multi.size) s.sel = [...s.multi][0]; s.multi.clear(); }
    render(s);
  }

  // ---------- changes, undo, save ----------
  // r: result of a MindMap operation; recorded as one undo step from `before` (default: the current map)
  function apply(s, r, before = s.map) {
    if (s.accepting) return false; // the server's answer to accept / refuse replaces the map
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
    prune(s);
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
  // New node (Tab: child, Enter: sibling; « + » of a node: child, on the root on the button's side) in edit mode,
  // one undo step with its text
  function addNode(s, kind, at = s.sel, side) {
    if (s.edit) commitEdit(s);
    const before = s.map, id = at, root = s.map.rootId;
    let r = kind === 'child' || id === root ? MM().addChild(s.map, id, '', undefined, opt()) : MM().addSibling(s.map, id, '', opt());
    if (r.err) { if (r.err === 'limit') toast(i18n.t('ui.mm_limite', MM().LIMITS.nodes)); return; }
    if (id === root && side && r.map.nodes[r.id].side !== side) { const m = MM().move(r.map, r.id, root, undefined, side, opt()); if (!m.err) r = { map: m.map, id: r.id }; }
    s.map = r.map; s.sel = r.id; s.multi.clear();
    render(s);
    startEdit(s, r.id, null, false, before, id);
  }
  // Operations on the whole selection (top nodes), one undo step
  function removeSel(s) {
    const ids = selIds(s).filter((k) => k !== s.map.rootId); if (!ids.length) return;
    const n = s.map.nodes[ids[0]], p = s.map.nodes[n.parentId], i = p.children.indexOf(ids[0]), gone = new Set(ids);
    let m = s.map;
    for (const k of ids) { const r = MM().remove(m, k, opt()); if (!r.err) m = r.map; }
    const next = ids.length === 1 ? p.children[i + 1] || p.children[i - 1] || p.id : p.id;
    if (apply(s, { map: m })) { s.multi.clear(); select(s, gone.has(next) || !m.nodes[next] ? p.id : next); }
  }
  function foldSel(s) {
    const ids = selIds(s).filter((k) => k !== s.map.rootId && s.map.nodes[k].children.length); if (!ids.length) return;
    const v = !s.map.nodes[ids[0]].collapsed;
    let m = s.map;
    for (const k of ids) { const r = MM().toggleCollapse(m, k, v, opt()); if (!r.err) m = r.map; }
    apply(s, { map: m });
  }
  function colorSel(s, c) {
    let m = s.map;
    for (const k of selIds(s)) if (k !== s.map.rootId) { const r = MM().setColor(m, k, c, opt()); if (!r.err) m = r.map; }
    apply(s, { map: m });
  }
  // Indented list of the selection (each top node with its branch, folded ones included)
  const selText = (s) => selIds(s).map((k) => MM().exportOutline(s.map, { from: k })).join('\n');
  // « Copier en texte » (menu): through the copy event (works over plain http), from the click (user gesture)
  function copySel(s) {
    st.copyText = selText(s);
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    const n = st.copyText === null ? selIds(s).reduce((a, k) => a + countOf(s.map, k), 0) : 0;
    st.copyText = null;
    if (ok && n) toast(i18n.many(n) ? i18n.t('ui.mm_copie_n', n) : i18n.t('ui.mm_copie_1', n)); else toast(i18n.t('ui.mm_copie_ko'));
  }
  const countOf = (m, id) => 1 + m.nodes[id].children.reduce((a, k) => a + countOf(m, k), 0);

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
    if (s.panel && s.panel.contains(e.target)) { if (k === 'Escape') { e.preventDefault(); s.layer.focus({ preventScroll: true }); } return; } // its buttons: native keys
    if (s.accepting) { e.preventDefault(); return; }
    if (s.menu) { menuKey(s, e); return; }
    if (s.nd) { e.preventDefault(); if (k === 'Escape') dragEnd(s, false); return; } // dragging: Escape cancels
    if (s.pv) { // a proposal previewed: no editing; Ctrl+Z / Ctrl+Y, Tab to its panel, Escape back to the map
      e.preventDefault();
      if (ctrl && !e.altKey && (k === 'z' || k === 'Z')) undo(s, e.shiftKey);
      else if (ctrl && !e.altKey && (k === 'y' || k === 'Y')) undo(s, true);
      else if (k === 'Escape') showProp(s, null);
      else if (k === 'Tab') s.panel?.querySelector('.mmap-lot.cur button')?.focus({ preventScroll: true });
      return;
    }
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
    if (k === 'ContextMenu' || (k === 'F10' && e.shiftKey)) { done(); menuAt(s, null); return; }
    if (k === 'Escape') { done(); if (s.multi.size) { s.multi.clear(); render(s); } else fold(); return; }
    if (s.multi.size && (k === 'Tab' || k === 'Enter' || k === 'F2' || (k.length === 1 && k !== ' '))) { s.multi.clear(); render(s); } // acts on the focused node
    if (k === 'Tab') { done(); if (e.shiftKey) { apply(s, MM().outdent(s.map, s.sel, opt())); reveal(s, s.sel); } else addNode(s, 'child'); return; }
    if (k === 'Enter') { done(); addNode(s, 'sibling'); return; }
    if (k === 'F2') { done(); startEdit(s, s.sel); return; }
    if (k === 'Delete' || k === 'Backspace') { done(); removeSel(s); return; }
    if (k === ' ' || k === 'Spacebar') { done(); foldSel(s); return; }
    if (k.startsWith('Arrow')) { done(); const t = neighbour(s, k); if (t) select(s, t); return; }
    if (k.length === 1 && !e.isComposing) { done(); startEdit(s, s.sel, k, false); return; } // typing on a node: replaces its text
    if (k === 'Process' || k === 'Dead') startEdit(s, s.sel, '', false); // IME / dead key: the field takes the composition
  }
  // Copy / paste of a branch as an indented list (works over plain http: no navigator.clipboard)
  function onCopy(e) {
    const s = st.open; if (!s) return;
    if (s.edit && e.target === s.edit.ta) { e.stopImmediatePropagation(); return; }
    e.stopImmediatePropagation(); e.preventDefault();
    const t = st.copyText != null ? st.copyText : selText(s); st.copyText = null; // menu « Copier en texte » or Ctrl+C
    e.clipboardData?.setData('text/plain', t);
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
  // Veil: drag = pan, click without moving = nothing (the open map is a window: only « Replier » / × fold it), right button: nothing (no floor menu). Wheel and middle button go
  // on to the desk (zoom, pan). Node: click selects (Ctrl / Shift: adds to the selection), drag moves it (or the
  // selection) to another place, double-click edits, right click opens its menu. « + » adds a child, the chevron
  // folds / unfolds. Never the desk's dblclick (See all).
  const ctl = (t) => t.closest('.mmap-plus,.mmap-chev,.mmap-px');
  function sceneEvents(s) {
    const sc = s.scene;
    sc.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button === 1) return;
      e.stopPropagation();
      if (s.menu) { // a click beside the menu only closes it (a right click on a node opens that node's menu)
        closeMenu(s, true);
        if (!(e.button === 2 && e.target.closest('.mmap-node'))) { e.preventDefault(); return; }
      }
      if (e.target.closest('.mmap-edit,.mmap-fold')) return;
      e.preventDefault();
      if (ctl(e.target)) { const n = e.target.closest('.mmap-node'); if (s.edit && s.edit.id !== n?.dataset.n) commitEdit(s); return; } // acts on click
      const n = e.target.closest('.mmap-node');
      if (n && n.dataset.n) {
        const id = n.dataset.n;
        if (s.edit && s.edit.id !== id) commitEdit(s);
        s.layer.focus({ preventScroll: true });
        if (s.pv || !s.map.nodes[id]) return; // preview: nodes are looked at, not edited
        if (e.button === 2) { if (!isSel(s, id)) select(s, id); return; } // its menu at contextmenu
        if (e.pointerType === 'mouse' && e.button !== 0) return;
        if (e.ctrlKey || e.metaKey || e.shiftKey) { toggleSel(s, id); return; }
        if (!isSel(s, id)) select(s, id); else if (s.sel !== id) { s.sel = id; render(s); }
        if (id !== s.map.rootId && !s.edit) {
          s.nd = { pid: e.pointerId, id, sx: e.clientX, sy: e.clientY, moved: false, ids: null, drop: null };
          try { sc.setPointerCapture(e.pointerId); } catch (er) { /* released */ }
        }
        return;
      }
      if (s.edit) commitEdit(s);
      s.layer.focus({ preventScroll: true });
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      s.drag = { pid: e.pointerId, x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: false };
      try { sc.setPointerCapture(e.pointerId); } catch (er) { /* released */ }
    });
    sc.addEventListener('pointermove', (e) => {
      const nd = s.nd;
      if (nd && nd.pid === e.pointerId) { dragMove(s, e); return; }
      const d = s.drag; if (!d || d.pid !== e.pointerId) return;
      if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 3) return;
      d.moved = true;
      panBy(e.clientX - d.x, e.clientY - d.y); d.x = e.clientX; d.y = e.clientY;
    });
    const end = (e) => {
      const nd = s.nd;
      if (nd && nd.pid === e.pointerId) {
        if (nd.moved) dragEnd(s, e.type === 'pointerup');
        else { s.nd = null; if (e.type === 'pointerup' && s.multi.size && !(e.ctrlKey || e.metaKey || e.shiftKey)) select(s, nd.id); } // plain click in a selection: that node alone
        return;
      }
      const d = s.drag; if (!d || d.pid !== e.pointerId) return;
      s.drag = null; // a click without moving on the void does nothing (edit already validated at pointerdown)
    };
    sc.addEventListener('pointerup', end); sc.addEventListener('pointercancel', end);
    for (const t of ['click', 'contextmenu', 'auxclick']) sc.addEventListener(t, (e) => {
      e.stopPropagation();
      if (t === 'contextmenu') {
        e.preventDefault();
        const n = e.target.closest('.mmap-node');
        if (n && n.dataset.n && !s.nd && !s.pv && !e.target.closest('.mmap-edit')) menuAt(s, [e.clientX, e.clientY]);
        return;
      }
      if (t !== 'click') return;
      if (e.target.closest('.mmap-fold')) { fold(); return; }
      const b = ctl(e.target), id = b?.closest('.mmap-node')?.dataset.n;
      if (b?.classList.contains('mmap-px')) { removeFromProp(s, b.dataset.k); return; }
      if (!b || !id || !s.map.nodes[id] || s.pv) return;
      if (b.classList.contains('mmap-plus')) { addNode(s, 'child', id, id === s.map.rootId ? b.dataset.side : undefined); return; } // focus: its field
      s.sel = id; s.multi.clear(); apply(s, MM().toggleCollapse(s.map, id, undefined, opt()));
      s.layer.focus({ preventScroll: true });
    });
    sc.addEventListener('dblclick', (e) => {
      e.stopPropagation(); e.preventDefault();
      if (ctl(e.target)) return;
      const n = e.target.closest('.mmap-node'); if (n && n.dataset.n && !s.pv && !e.target.closest('.mmap-edit')) startEdit(s, n.dataset.n);
    });
    sc.addEventListener('wheel', () => { if (s.menu) closeMenu(s); }, { passive: true });
  }

  // ---------- drag and drop of nodes ----------
  // Client point -> layout coordinates of the map (the layer sits at the card centre, inside #world)
  function toMap(s, cx, cy) {
    const r = vp.getBoundingClientRect();
    return [(cx - r.left - V.x) / V.z - s.origin[0], (cy - r.top - V.y) / V.z - s.origin[1]];
  }
  function dragMove(s, e) {
    const nd = s.nd;
    if (!nd.moved) {
      if (Math.hypot(e.clientX - nd.sx, e.clientY - nd.sy) < DRAG_PX) return;
      nd.moved = true;
      nd.ids = isSel(s, nd.id) ? selIds(s).filter((k) => k !== s.map.rootId) : [nd.id];
      const p = s.lay.pos[nd.id], [mx, my] = toMap(s, nd.sx, nd.sy);
      nd.off = [mx - p.x, my - p.y];
      nd.ghost = s.els.get(nd.id).cloneNode(true);
      nd.ghost.className = 'mmap-node mmap-ghost' + (p.depth === 1 ? ' mmap-d1' : '');
      nd.ghost.querySelectorAll('button,textarea').forEach((x) => x.remove());
      nd.ghost.removeAttribute('data-n'); nd.ghost.removeAttribute('role');
      if (nd.ids.length > 1) { const c = document.createElement('span'); c.className = 'mmap-gcount'; c.textContent = String(nd.ids.length); nd.ghost.appendChild(c); }
      s.layer.appendChild(nd.ghost);
      for (const k of nd.ids) s.els.get(k)?.classList.add('mmap-dragging');
      s.scene.classList.add('mmap-dnd');
    }
    // Auto-pan when the pointer nears the edge of the screen
    const r = vp.getBoundingClientRect(), ex = e.clientX - r.left, ey = e.clientY - r.top;
    const dx = ex < EDGE_PX ? 12 : ex > r.width - EDGE_PX ? -12 : 0, dy = ey < EDGE_PX ? 12 : ey > r.height - EDGE_PX ? -12 : 0;
    if (dx || dy) panBy(dx, dy);
    const [x, y] = toMap(s, e.clientX, e.clientY);
    nd.ghost.style.left = (x - nd.off[0]) + 'px'; nd.ghost.style.top = (y - nd.off[1]) + 'px';
    const t = (nd.drop = MM().dropTarget(s.map, s.lay.pos, nd.ids, x, y));
    showDrop(s, t);
  }
  // Drop indicator: frame around the new parent (child), bar between siblings (before / after), red frame = refused
  function showDrop(s, t) {
    const el = s.dropEl, p = t && t.target && s.lay.pos[t.target];
    s.scene.classList.toggle('mmap-dnd-no', !!(t && t.err === 'cycle'));
    if (!p) { el.hidden = true; return; }
    el.hidden = false;
    el.className = 'mmap-drop' + (t.err ? ' no' : t.mode === 'child' ? ' in' : ' bar');
    const gy = MM().LAYOUT.gapY;
    if (t.err || t.mode === 'child') { el.style.left = (p.x - 5) + 'px'; el.style.top = (p.y - 5) + 'px'; el.style.width = (p.w + 10) + 'px'; el.style.height = (p.h + 10) + 'px'; }
    else { el.style.left = p.x + 'px'; el.style.width = p.w + 'px'; el.style.height = '4px'; el.style.top = (t.mode === 'before' ? p.y - gy / 2 - 2 : p.y + p.h + gy / 2 - 2) + 'px'; }
  }
  // ok: dropped (pointerup) -> one move of the whole selection; otherwise (Escape, cancel) nothing changes
  function dragEnd(s, ok) {
    const nd = s.nd; s.nd = null; if (!nd) return;
    nd.ghost?.remove();
    for (const k of nd.ids || []) s.els.get(k)?.classList.remove('mmap-dragging');
    s.scene.classList.remove('mmap-dnd', 'mmap-dnd-no');
    s.dropEl.hidden = true;
    const t = nd.drop; if (!ok || !t) return;
    if (t.err === 'cycle') { toast(i18n.t('ui.mm_depot_non')); return; }
    if (t.err) return;
    if (apply(s, MM().moveNodes(s.map, nd.ids, t.parentId, t.index, t.side, opt()))) reveal(s, nd.id);
  }

  // ---------- context menu ----------
  // at: client point (right click) or null (keyboard: at the focused node). Acts on the selection
  function menuAt(s, at) {
    closeMenu(s);
    if (s.edit) commitEdit(s);
    const id = s.sel, n = s.map.nodes[id]; if (!n) return;
    const root = id === s.map.rootId && !s.multi.size, ids = selIds(s), kids = ids.some((k) => k !== s.map.rootId && s.map.nodes[k].children.length);
    const folded = kids && s.map.nodes[ids.find((k) => s.map.nodes[k].children.length && k !== s.map.rootId)].collapsed;
    const own = ids.length === 1 ? s.map.nodes[ids[0]].color || null : null, single = !s.multi.size;
    const it = (act, label, keys, hide) => (hide ? '' : `<button type="button" class="mmap-mi" role="menuitem" data-act="${act}"><span>${esc(label)}</span><kbd>${esc(keys)}</kbd></button>`);
    const sw = MM().PALETTE.map((c, i) => `<button type="button" class="mmap-sw${own === c ? ' on' : ''}" role="menuitemradio" aria-checked="${own === c}" data-act="color" data-c="${c}" style="--sw:var(--mmap-${c})" title="${esc(i18n.t('ui.mm_m_couleur_n', i + 1))}" aria-label="${esc(i18n.t('ui.mm_m_couleur_n', i + 1))}"></button>`).join('');
    const m = document.createElement('div');
    m.className = 'mmap-menu'; m.setAttribute('role', 'menu'); m.setAttribute('aria-label', i18n.t('ui.mm_m_aria'));
    m.innerHTML = it('edit', i18n.t('ui.mm_m_modifier'), 'F2', !single) + it('child', i18n.t('ui.mm_m_enfant'), 'Tab', !single) +
      it('sibling', i18n.t('ui.mm_m_soeur'), i18n.t('ui.mm_k_entree'), !single || root) +
      it('fold', folded ? i18n.t('ui.mm_m_deplier') : i18n.t('ui.mm_m_plier'), i18n.t('ui.mm_k_espace'), !kids) +
      (root ? '' : `<div class="mmap-mcol" role="group" aria-label="${esc(i18n.t('ui.mm_m_couleur'))}"><span>${esc(i18n.t('ui.mm_m_couleur'))}</span><div class="mmap-sws">${sw}` +
        `<button type="button" class="mmap-sw auto${own ? '' : ' on'}" role="menuitemradio" aria-checked="${!own}" data-act="color" data-c="" title="${esc(i18n.t('ui.mm_m_couleur_auto'))}" aria-label="${esc(i18n.t('ui.mm_m_couleur_auto'))}"></button></div></div>`) +
      it('copy', i18n.t('ui.mm_m_copier'), 'Ctrl+C') + it('del', i18n.t('ui.mm_m_supprimer'), i18n.t('ui.mm_k_suppr'), root);
    for (const t of ['pointerdown', 'click', 'dblclick', 'contextmenu', 'wheel', 'auxclick']) m.addEventListener(t, (e) => {
      e.stopPropagation();
      if (t === 'contextmenu') e.preventDefault();
      if (t === 'pointerdown') e.preventDefault(); // focus stays on the menu / map
      if (t !== 'click') return;
      const b = e.target.closest('[data-act]'); if (b) menuDo(s, b.dataset.act, b.dataset.c);
    }, t === 'wheel' ? { passive: true } : undefined);
    vp.appendChild(m);
    s.menu = m;
    const r = vp.getBoundingClientRect();
    let x, y;
    if (at) { x = at[0] - r.left; y = at[1] - r.top; } else { const e = s.els.get(id).getBoundingClientRect(); x = e.left - r.left + Math.min(e.width, 40); y = e.bottom - r.top + 4; }
    const k = uiK(), w = m.offsetWidth * k, h = m.offsetHeight * k; // the menu is in #vp: CSS zoom --ui-k (desk-dom.js)
    x = Math.max(8, Math.min(x, r.width - w - 8)); y = Math.max(8, Math.min(y, r.height - h - 8));
    m.style.left = x / k + 'px'; m.style.top = y / k + 'px';
    m.querySelector('button')?.focus({ preventScroll: true });
  }
  function closeMenu(s, refocus) {
    if (!s.menu) return;
    s.menu.remove(); s.menu = null;
    if (refocus && st.open === s) s.layer.focus({ preventScroll: true });
  }
  function menuDo(s, act, c) {
    if (act === 'copy') { copySel(s); closeMenu(s, true); return; } // inside the click: user gesture for the copy
    closeMenu(s, true);
    if (act === 'edit') startEdit(s, s.sel);
    else if (act === 'child') addNode(s, 'child');
    else if (act === 'sibling') addNode(s, 'sibling');
    else if (act === 'fold') foldSel(s);
    else if (act === 'color') colorSel(s, c || null);
    else if (act === 'del') removeSel(s);
  }
  // Keys while the menu is open: arrows / Tab move between its buttons, Enter / Space press one, Escape closes it
  function menuKey(s, e) {
    const k = e.key, bs = [...s.menu.querySelectorAll('button')], i = bs.indexOf(document.activeElement);
    if (k === 'Escape') { e.preventDefault(); closeMenu(s, true); return; }
    if (k === 'ArrowDown' || k === 'ArrowRight' || (k === 'Tab' && !e.shiftKey)) { e.preventDefault(); bs[(i + 1) % bs.length]?.focus(); return; }
    if (k === 'ArrowUp' || k === 'ArrowLeft' || (k === 'Tab' && e.shiftKey)) { e.preventDefault(); bs[(i - 1 + bs.length) % bs.length]?.focus(); return; }
    if ((k === 'Enter' || k === ' ') && i >= 0) { e.preventDefault(); bs[i].click(); return; }
    e.preventDefault();
  }

  // ---------- proposals of the Producer (docs/mindmap-desk.md#proposals) ----------
  const dkey = (s, pid) => s.mid + '|' + pid;
  function dropsOf(s, pid) { const k = dkey(s, pid); let d = st.drops.get(k); if (!d) st.drops.set(k, (d = new Set())); return d; }
  const opsN = (n) => (i18n.many(n) ? i18n.t('ui.mm_p_n_ops', n) : i18n.t('ui.mm_p_1_op', n));
  /* Preview of the proposal s.pv on the current map: adds and renames applied (dashed nodes, old text struck), dels and
     moves NOT applied but marked (struck nodes, ghost link to the new parent), only the ops the accept would apply
     (MindMap.applyProposal with the Director's removals). -> {pid, map, marks: {node id: {key, add, ren, move, del,
     sub}}, ignored (ops impossible on this map), removed} or null. key: what × removes (an add's ref, else the node id) */
  function preview(s) {
    const P = s.map.pending || [];
    if (s.pv && !P.some((q) => q.pid === s.pv)) s.pv = null;
    if (!s.pv) { s.pvc = null; return null; }
    const prop = P.find((q) => q.pid === s.pv), drop = dropsOf(s, s.pv), c = s.pvc;
    if (c && c.base === s.map && c.prop === prop && c.dropv === s.dropv) return c;
    let k = 0;
    const o = { ...opt(), newId: () => 'pv' + k++ }, ops = prop.ops || [];
    const full = MM().applyProposal(s.map, prop, [...drop], o);
    const bad = new Set(full.ignored.map((x) => x.i)), hide = [...bad];
    ops.forEach((p, i) => { if (p && (p.op === 'move' || p.op === 'del')) hide.push(i); });
    k = 0;
    const disp = MM().applyProposal(s.map, prop, [...drop, ...hide], o), N = disp.map.nodes, marks = {};
    for (const r in disp.ids) marks[disp.ids[r]] = { key: r, add: true };
    const real = (x) => (x in disp.ids ? disp.ids[x] : x);
    const mark = (id) => marks[id] || (marks[id] = { key: id });
    ops.forEach((p, i) => {
      if (!p || bad.has(i) || p.op === 'add' || !N[real(p.id)]) return;
      const id = real(p.id), m = mark(id);
      if (p.op === 'rename' && !m.add) m.ren = s.map.nodes[id]?.text ?? '';
      else if (p.op === 'move') m.move = real(p.parent);
      else if (p.op === 'del') {
        m.del = true;
        const sub = (x) => { for (const ch of N[x].children) { mark(ch).sub = true; sub(ch); } };
        sub(id);
      }
    });
    const ignored = full.ignored.filter((x) => x.reason !== 'removed').length;
    return (s.pvc = { pid: s.pv, base: s.map, prop, dropv: s.dropv, map: disp.map, marks, ignored, removed: drop.size });
  }
  // Marks of a previewed node: classes, × (removes it from the proposal), old text of a rename
  function markNode(el, m) {
    const cls = !m ? '' : [m.add && 'p-add', m.ren != null && 'p-ren', m.move && 'p-move', (m.del || m.sub) && 'p-del'].filter(Boolean).join(' ');
    const sig = cls + '|' + (m?.key ?? '') + '|' + (m?.ren ?? ''); // key too: preview ids are renumbered at each preview
    if (el._pc === sig) return;
    el._pc = sig;
    for (const c of ['p-add', 'p-ren', 'p-move', 'p-del']) el.classList.toggle(c, cls.includes(c));
    let x = el.querySelector('.mmap-px');
    const own = m && (m.add || m.ren != null || m.move || m.del);
    if (own) {
      if (!x) { x = document.createElement('button'); x.type = 'button'; x.className = 'mmap-px'; x.tabIndex = -1; x.textContent = '×'; el.appendChild(x); }
      x.dataset.k = m.key; x.title = i18n.t('ui.mm_p_retirer'); x.setAttribute('aria-label', i18n.t('ui.mm_p_retirer'));
    } else x?.remove();
    let w = el.querySelector('.mmap-was');
    if (m?.ren != null) {
      if (!w) { w = document.createElement('s'); w.className = 'mmap-was'; el.appendChild(w); }
      w.textContent = m.ren; w.title = i18n.t('ui.mm_p_ancien');
    } else w?.remove();
  }
  // Panel in #vp (top right): one block per proposal (its sentence, its size, Voir / Tout accepter / Tout refuser);
  // the previewed one shows what cannot apply and what was removed (« Rétablir »). Rebuilt only when it changes
  function panel(s, pv) {
    const P = s.map.pending || [];
    for (const k of [...st.drops.keys()]) if (k.startsWith(s.mid + '|') && !P.some((q) => dkey(s, q.pid) === k)) st.drops.delete(k);
    if (!P.length) { s.panel?.remove(); s.panel = null; return; }
    const sig = JSON.stringify([P.map((q) => q.pid), s.pv, pv?.ignored, pv?.removed, s.accepting]);
    if (s.panel && s.panel._sig === sig) return;
    if (!s.panel) {
      s.panel = document.createElement('div');
      s.panel.className = 'mmap-props'; s.panel.setAttribute('role', 'region'); s.panel.setAttribute('aria-label', i18n.t('ui.mm_p_titre'));
      for (const t of ['pointerdown', 'click', 'dblclick', 'contextmenu', 'wheel', 'auxclick']) s.panel.addEventListener(t, (e) => {
        e.stopPropagation();
        if (t === 'contextmenu') e.preventDefault();
        if (t !== 'click') return;
        const b = e.target.closest('[data-pa]'), lot = e.target.closest('.mmap-lot'), pid = lot?.dataset.pid; if (!pid) return;
        const a = b ? b.dataset.pa : lot.classList.contains('cur') ? '' : 'see';
        if (a === 'see') showProp(s, pid); else if (a === 'hide') showProp(s, null);
        else if (a === 'ok') accept(s, pid); else if (a === 'no') refuse(s, pid);
        else if (a === 'back') { st.drops.delete(dkey(s, pid)); s.dropv++; render(s); }
      }, t === 'wheel' ? { passive: true } : undefined);
      vp.appendChild(s.panel);
    }
    s.panel._sig = sig;
    const btn = (a, label, cls = '') => `<button type="button" class="key win-btn${cls}" data-pa="${a}"${s.accepting ? ' disabled' : ''}>${esc(label)}</button>`;
    s.panel.innerHTML = `<div class="mmap-props-h">${esc(i18n.t('ui.mm_p_titre'))} · ${P.length}</div>` + P.map((q) => {
      const cur = q.pid === s.pv, info = [opsN((q.ops || []).length)];
      if (cur && pv.ignored) info.push(esc((i18n.many(pv.ignored) ? i18n.t('ui.mm_p_imposs_n', pv.ignored) : i18n.t('ui.mm_p_imposs_1', pv.ignored))));
      if (cur && pv.removed) info.push(esc((i18n.many(pv.removed) ? i18n.t('ui.mm_p_retirees_n', pv.removed) : i18n.t('ui.mm_p_retirees_1', pv.removed))) +
        ` <button type="button" class="mmap-lot-back" data-pa="back">${esc(i18n.t('ui.mm_p_retablir'))}</button>`);
      return `<div class="mmap-lot${cur ? ' cur' : ''}" data-pid="${esc(q.pid)}"><p class="mmap-lot-note">${esc(q.note || '')}</p>` +
        `<small class="mmap-lot-n">${info.join(' · ')}</small><div class="mmap-lot-b">` +
        (cur ? btn('hide', i18n.t('ui.mm_p_masquer')) : btn('see', i18n.t('ui.mm_p_voir'))) +
        btn('ok', i18n.t('ui.mm_p_accepter'), ' mmap-ok') + btn('no', i18n.t('ui.mm_p_refuser')) + '</div></div>';
    }).join('');
  }
  // Preview a proposal (pid) on the map, or none (null): editing is held while one is shown
  function showProp(s, pid) {
    if (s.edit) commitEdit(s);
    closeMenu(s);
    s.multi.clear();
    s.pv = pid;
    render(s);
    const first = pid && s.pvc && Object.keys(s.pvc.marks).find((k) => s.lay.pos[k]);
    if (first) reveal(s, first);
    if (!pid) s.layer.focus({ preventScroll: true });
  }
  // × on a proposed node: that change leaves the proposal (an add takes the ops built on it with it, in the model and
  // in the store: `drop`)
  function removeFromProp(s, key) {
    if (!s.pv || !key || s.accepting) return;
    dropsOf(s, s.pv).add(String(key)); s.dropv++;
    render(s);
  }
  /* Accept: the pending save first (flush), then `accept` with the removals; the server's map is adopted and recorded
     as ONE undo step (its node ids are the server's). Ops skipped since (node deleted meanwhile...): toast. Re-reads
     and edits are held meanwhile (s.accepting): a re-read would adopt the map and clear the undo history */
  async function accept(s, pid) {
    if (s.accepting || st.open !== s) return;
    if (s.edit) commitEdit(s);
    closeMenu(s);
    s.accepting = true; render(s);
    let again = false;
    try {
      for (let k = 0; k < 3 && (s.dirty || s.saving); k++) await flush(s);
      if (s.dirty || s.saving) throw new Error(i18n.t('ui.mm_p_pas_enreg'));
      const before = s.map, drop = [...dropsOf(s, pid)];
      const j = await post([{ op: 'accept', id: s.mid, pid, drop }]);
      if (st.open !== s) return;
      const a = j.accepted?.[0], m = j.map;
      st.drops.delete(dkey(s, pid));
      if (m) {
        if (a?.applied) s.hist.record(before, m);
        s.map = m; s.baseMt = m.mt;
        if (!m.nodes[s.sel]) s.sel = m.rootId;
        prune(s);
      }
      s.pv = (s.map.pending || [])[0]?.pid || null; // the next one, if any
      const n = (a?.skipped || []).filter((x) => x.reason !== 'removed').length;
      toast(n ? (i18n.many(n) ? i18n.t('ui.mm_p_ignorees_n', n) : i18n.t('ui.mm_p_ignorees_1', n)) : i18n.t('ui.mm_p_acceptee'));
    } catch (e) {
      toast(e.status === 404 ? i18n.t('ui.mm_p_partie') : i18n.t('ui.mm_err', e.message));
      again = e.status === 404;
    } finally {
      s.accepting = false;
      if (st.open === s) { render(s); s.layer.focus({ preventScroll: true }); if (again) reread(s); }
    }
  }
  // Refuse: the proposal leaves the panel at once (not an undo step: the map does not change)
  async function refuse(s, pid) {
    if (s.accepting || st.open !== s) return;
    const r = MM().rejectProposal(s.map, pid, opt());
    if (!r.err) s.map = r.map;
    st.drops.delete(dkey(s, pid));
    if (s.pv === pid) s.pv = (s.map.pending || [])[0]?.pid || null;
    s.accepting = true; render(s);
    try {
      const j = await post([{ op: 'refuse', id: s.mid, pid }]);
      if (st.open === s && j.map) s.map = { ...s.map, pending: j.map.pending || [], pmt: j.map.pmt };
      toast(i18n.t('ui.mm_p_refusee'));
    } catch (e) { toast(i18n.t('ui.mm_err', e.message)); } finally {
      s.accepting = false;
      if (st.open === s) { render(s); s.layer.focus({ preventScroll: true }); }
    }
  }

  // ---------- wiring (called once by app.js) ----------
  function init() {
    addEventListener('resize', view); // after applyUiScale (layout.js)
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
    view, flush: flushOpen, isOpen: () => !!st.open, showProp: (pid) => st.open && showProp(st.open, pid) };
})();
