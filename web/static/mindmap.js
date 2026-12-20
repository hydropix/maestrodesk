'use strict';
/* Maestro — mind map model of the page (docs/mindmap.md, "Page model"). No DOM: pure functions on a map
   {id, rootId, nodes, by, mby, at, mt, gone?, pending}. Every operation returns {map, ...} with a NEW map (the
   input is never changed) or {map: <the same map>, err: "<code>"} when refused. Time, ids and who acts come from
   the options {now, newId, by}; text measuring is injected into layoutTree ({measure}).
   Tested by tests/test_mindmap.py. */
const MindMap = (() => {
  const LIMITS = { nodes: 2000, text: 500, undo: 100, color: 32 };
  // Layout in px: nodes wrap at maxW; gapX between depths, gapY between sibling blocks
  const LAYOUT = { maxW: 240, minW: 40, padX: 12, padY: 8, gapX: 48, gapY: 12,
    font: { charW: 7.5, line: 20 }, rootFont: { charW: 9.5, line: 26 } };
  const PALETTE = ['c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7']; // tokens the page maps to its theme colours
  const UNTITLED = 'Untitled'; // fallback only: the page passes {untitled: i18n.t(...)}

  const hex = (n) => {
    const b = new Uint8Array(Math.ceil(n / 2));
    if (globalThis.crypto && crypto.getRandomValues) crypto.getRandomValues(b);
    else for (let i = 0; i < b.length; i++) b[i] = Math.floor(Math.random() * 256);
    return Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('').slice(0, n);
  };
  const ctx = (o = {}) => ({ now: o.now || Date.now, newId: o.newId || (() => 'k' + hex(8)), by: o.by,
    untitled: o.untitled || UNTITLED });
  const clip = (t) => String(t ?? '').slice(0, LIMITS.text);
  const fail = (map, err) => ({ map, err });

  function clone(map) {
    const nodes = {};
    for (const k in map.nodes) nodes[k] = { ...map.nodes[k], children: map.nodes[k].children.slice() };
    return { ...map, nodes, pending: (map.pending || []).slice() };
  }
  function stamp(obj, c) { const t = c.now(); obj.mt = Math.max(t, (obj.mt || 0) + 1); }
  function touch(m, c) { stamp(m, c); if (c.by) m.mby = c.by; }
  function freshId(m, c) { let id; do id = c.newId(); while (m.nodes[id]); return id; }
  // a is an ancestor of b (or a === b)
  function covers(m, a, b) { for (let n = m.nodes[b]; n; n = m.nodes[n.parentId]) if (n.id === a) return true; return false; }
  function subtree(m, id, out = []) { out.push(id); for (const k of m.nodes[id].children) subtree(m, k, out); return out; }
  // Lighter side of the root (left if it has fewer main branches, otherwise right): alternation right, left, right...
  function lighterSide(m, except) {
    let l = 0, r = 0;
    for (const k of m.nodes[m.rootId].children) if (k !== except) m.nodes[k].side === 'left' ? l++ : r++;
    return l < r ? 'left' : 'right';
  }
  // Least used palette token among the main branches (ties: palette order)
  function freeColor(m, except) {
    const use = Object.fromEntries(PALETTE.map((p) => [p, 0]));
    for (const k of m.nodes[m.rootId].children) if (k !== except && m.nodes[k].color in use) use[m.nodes[k].color]++;
    return PALETTE.reduce((a, p) => (use[p] < use[a] ? p : a), PALETTE[0]);
  }
  // Puts node id (already detached) into parent's children at index; a main branch gets a side (fixed from then on)
  // and a colour; a node that stops being a main branch loses both (it inherits those of its new branch).
  function attach(m, id, parentId, index, side) {
    const n = m.nodes[id], p = m.nodes[parentId], wasMain = n.parentId === m.rootId;
    const i = index == null ? p.children.length : Math.max(0, Math.min(p.children.length, index | 0));
    p.children.splice(i, 0, id);
    n.parentId = parentId;
    if (parentId === m.rootId) {
      n.side = side === 'left' || side === 'right' ? side : wasMain && n.side ? n.side : lighterSide(m, id);
      if (!n.color) n.color = freeColor(m, id);
    } else {
      delete n.side;
      if (wasMain) delete n.color;
    }
    if (p.collapsed) delete p.collapsed; // what is added or moved there stays visible
  }
  function detach(m, id) {
    const p = m.nodes[m.nodes[id].parentId];
    p.children.splice(p.children.indexOf(id), 1);
  }
  // Siblings that keyboard order uses: same side for the main branches
  function peers(m, id) {
    const n = m.nodes[id], p = m.nodes[n.parentId];
    return n.parentId === m.rootId ? p.children.filter((k) => m.nodes[k].side === n.side) : p.children;
  }

  // ---- internal operations: change m in place, return {} / {id} / {err} ----
  function _add(m, c, parentId, text, index, side) {
    if (!m.nodes[parentId]) return { err: 'gone' };
    if (Object.keys(m.nodes).length >= LIMITS.nodes) return { err: 'limit' };
    const t = c.now(), id = freshId(m, c);
    m.nodes[id] = { id, parentId: null, children: [], text: clip(text), at: t, mt: t };
    if (c.by) m.nodes[id].by = c.by;
    attach(m, id, parentId, index, side);
    return { id };
  }
  function _rename(m, c, id, text) {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    const t = clip(text);
    if (t === n.text) return { same: true };
    n.text = t; stamp(n, c);
    return {};
  }
  function _remove(m, id) {
    if (!m.nodes[id]) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    const gone = subtree(m, id);
    detach(m, id);
    for (const k of gone) delete m.nodes[k];
    return { removed: gone };
  }
  function _move(m, c, id, parentId, index, side) {
    if (!m.nodes[id] || !m.nodes[parentId]) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    if (covers(m, id, parentId)) return { err: 'cycle' };
    detach(m, id);
    attach(m, id, parentId, index, side);
    stamp(m.nodes[id], c);
    return {};
  }

  // Public wrapper of an operation taking n arguments after the map, then the options: clone, run, stamp the map;
  // refused -> the same map and err
  const op = (n, fn) => (map, ...args) => {
    const c = ctx(args[n] || {}), m = clone(map), r = fn(m, c, ...args.slice(0, n)) || {};
    if (r.err) return fail(map, r.err);
    if (r.same) return { map };
    touch(m, c);
    return { map: m, ...r };
  };

  function newMap(o = {}) {
    const c = ctx(o), t = c.now(), rootId = c.newId();
    const map = { id: o.id || 'm' + hex(8), rootId, nodes: {}, at: t, mt: t, pending: [] };
    if (c.by) { map.by = c.by; map.mby = c.by; }
    map.nodes[rootId] = { id: rootId, parentId: null, children: [], text: clip(o.text || c.untitled), at: t, mt: t };
    if (c.by) map.nodes[rootId].by = c.by;
    return map;
  }

  const addChild = op(3, (m, c, parentId, text = '', index) => _add(m, c, parentId, text, index));
  // After id, among its siblings; a sibling of a main branch is a main branch on the same side
  const addSibling = op(2, (m, c, id, text = '') => {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    return _add(m, c, n.parentId, text, m.nodes[n.parentId].children.indexOf(id) + 1, n.side);
  });
  const rename = op(2, (m, c, id, text) => _rename(m, c, id, text));
  // End of an edit: blanks folded and trimmed (as the store); an empty leaf is deleted, an empty root or node with
  // children becomes "untitled"
  const finishEdit = op(1, (m, c, id) => {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    const t = n.text.replace(/\s+/g, ' ').trim();
    if (t) return _rename(m, c, id, t);
    if (id === m.rootId || n.children.length) return _rename(m, c, id, c.untitled); // its children are kept
    return _remove(m, id);
  });
  const remove = op(1, (m, c, id) => _remove(m, id));
  // index: position among the new parent's children once the node is taken out; side: for a main branch
  const move = op(4, (m, c, id, parentId, index, side) => _move(m, c, id, parentId, index, side));
  // Becomes the last child of its previous sibling (same side for a main branch)
  const indent = op(1, (m, c, id) => {
    if (!m.nodes[id]) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    const ps = peers(m, id), i = ps.indexOf(id);
    if (i < 1) return { err: 'first' };
    return _move(m, c, id, ps[i - 1]);
  });
  // Becomes the sibling just after its parent (a main branch keeps the side of its old parent)
  const outdent = op(1, (m, c, id) => {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    if (id === m.rootId || n.parentId === m.rootId) return { err: 'root' };
    const p = m.nodes[n.parentId], g = m.nodes[p.parentId];
    return _move(m, c, id, g.id, g.children.indexOf(p.id) + 1, p.side);
  });
  // Moves among its siblings by delta (-1 up, +1 down); a main branch moves among those of its side
  const reorder = op(2, (m, c, id, delta) => {
    if (!m.nodes[id]) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    const ps = peers(m, id), i = ps.indexOf(id), j = Math.max(0, Math.min(ps.length - 1, i + (delta | 0)));
    if (j === i) return { err: 'edge' };
    const arr = m.nodes[m.nodes[id].parentId].children, to = ps[j]; // ps may be arr itself: read before the splice
    arr.splice(arr.indexOf(id), 1);
    const k = arr.indexOf(to);
    arr.splice(j > i ? k + 1 : k, 0, id);
    stamp(m.nodes[id], c);
    return {};
  });
  // value: true / false, or omitted to toggle; only a node with children folds; the root does not
  const toggleCollapse = op(2, (m, c, id, value) => {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    if (id === m.rootId) return { err: 'root' };
    const v = value == null ? !n.collapsed : !!value;
    if (v && !n.children.length) return { err: 'leaf' };
    if (!!n.collapsed === v) return { same: true };
    if (v) n.collapsed = true; else delete n.collapsed;
    stamp(n, c);
    return {};
  });
  // color: token ("c0".."c7": palette, any [a-z][a-z0-9-]{0,19}) or "#rrggbb"; null or "" removes it
  const setColor = op(2, (m, c, id, color) => {
    const n = m.nodes[id];
    if (!n) return { err: 'gone' };
    if (color && !/^(#[0-9a-fA-F]{6}|[a-z][a-z0-9-]{0,19})$/.test(color)) return { err: 'color' }; // as the store
    if ((n.color || null) === (color || null)) return { same: true };
    if (color) n.color = color; else delete n.color;
    stamp(n, c);
    return {};
  });

  // Selection reduced to its top nodes (a node whose ancestor is selected goes with it), in tree order (preorder)
  function topLevel(map, ids) {
    const want = new Set(ids.filter((k) => map.nodes[k])), out = [];
    const walk = (id) => { if (want.has(id)) { out.push(id); return; } for (const k of map.nodes[id].children) walk(k); };
    walk(map.rootId);
    return out;
  }
  // Moves several nodes (top nodes of ids, tree order) under parentId from index on, as one operation: index counts
  // among the parent's children once ALL of them are taken out (undefined: at the end); side for main branches.
  // Nothing changes (same place, same side) -> the same map
  const moveNodes = op(4, (m, c, ids, parentId, index, side) => {
    const top = topLevel(m, ids);
    if (!top.length || !m.nodes[parentId]) return { err: 'gone' };
    if (top.includes(m.rootId)) return { err: 'root' };
    if (top.some((id) => covers(m, id, parentId))) return { err: 'cycle' };
    const was = top.map((id) => [m.nodes[id].parentId, m.nodes[id].side]), kids0 = m.nodes[parentId].children.join();
    for (const id of top) detach(m, id);
    top.forEach((id, k) => attach(m, id, parentId, index == null ? null : index + k, side));
    if (m.nodes[parentId].children.join() === kids0 && top.every((id, k) => was[k][0] === parentId && was[k][1] === m.nodes[id].side)) return { same: true };
    for (const id of top) stamp(m.nodes[id], c);
    return {};
  });
  /* Where a dragged selection would land with the pointer at (x, y) (layout coordinates, pos of layoutTree): the
     node under the pointer, its top quarter = before it, bottom quarter = after it, the middle = its last child; the
     root: child, on the side of the pointer. -> {mode: 'child' | 'before' | 'after', target, parentId, index, side}
     for moveNodes, or {err: 'none'} (no node there) / {err: 'self'} (on a dragged node) / {err: 'cycle', target} (under
     a dragged node) */
  function dropTarget(map, pos, ids, x, y) {
    const top = topLevel(map, ids);
    let target = null;
    for (const k in pos) { const p = pos[k]; if (x >= p.x && x <= p.x + p.w && y >= p.y && y <= p.y + p.h) { target = k; break; } }
    if (!target) return { err: 'none' };
    if (top.includes(target)) return { err: 'self' }; // back over itself: no mark, nothing to do
    if (top.some((id) => covers(map, id, target))) return { err: 'cycle', target };
    const p = pos[target], N = map.nodes;
    if (target === map.rootId) return { mode: 'child', target, parentId: target, index: undefined, side: x < p.x + p.w / 2 ? 'left' : 'right' };
    const r = (y - p.y) / (p.h || 1);
    if (r > 0.25 && r < 0.75) return { mode: 'child', target, parentId: target, index: undefined, side: undefined };
    const after = r >= 0.75, par = N[target].parentId, moved = new Set(top);
    const kids = N[par].children.filter((k) => !moved.has(k));
    return { mode: after ? 'after' : 'before', target, parentId: par, index: kids.indexOf(target) + (after ? 1 : 0),
      side: par === map.rootId ? N[target].side || pos[target].side : undefined };
  }

  // Colour of a node: its own, else the nearest ancestor's (main branch colour)
  function colorOf(map, id) {
    for (let n = map.nodes[id]; n; n = map.nodes[n.parentId]) if (n.color) return n.color;
    return null;
  }

  // ---- layout ----
  // Size estimate without DOM (the page injects a real measure): greedy word wrap at maxW
  function estimate(text, isRoot) {
    const f = isRoot ? LAYOUT.rootFont : LAYOUT.font, per = Math.max(1, Math.floor((LAYOUT.maxW - 2 * LAYOUT.padX) / f.charW));
    let lines = 0, widest = 0;
    for (const para of String(text || '').split('\n')) {
      let cur = 0;
      for (const w of para.split(/\s+/).filter(Boolean)) {
        let len = w.length;
        if (cur && cur + 1 + len > per) { lines++; widest = Math.max(widest, cur); cur = 0; }
        while (len > per) { lines++; widest = per; len -= per; } // a word longer than a line is cut
        cur = cur ? cur + 1 + len : len;
      }
      lines++; widest = Math.max(widest, cur);
    }
    return { w: Math.max(LAYOUT.minW, Math.min(LAYOUT.maxW, Math.ceil(widest * f.charW) + 2 * LAYOUT.padX)),
      h: lines * f.line + 2 * LAYOUT.padY };
  }
  /* Positions {id: {x, y, w, h, depth, side, color, root?, folded?}} (x, y: top-left corner) and bounds.
     The root is centred on (0, 0). Each side is a column of main branches in the order of root.children, centred
     vertically on the root (balanced above and below): a change on one side never moves the root nor the other side;
     the nodes of its side shift together, their order never changes. A parent is centred on its children's block.
     Folded nodes: descendants not placed, folded = their count. */
  function layoutTree(map, o = {}) {
    const measure = o.measure || estimate, gx = o.gapX ?? LAYOUT.gapX, gy = o.gapY ?? LAYOUT.gapY;
    const N = map.nodes, root = N[map.rootId], pos = {}, size = {}, block = {};
    const kids = (n) => (n.collapsed ? [] : n.children);
    // measure(text, isRoot, depth): depth lets the page measure the main branches (depth 1) in their bold font
    const sizeOf = (id, depth) => {
      const n = N[id], s = (size[id] = measure(n.text, id === map.rootId, depth));
      const ks = kids(n);
      let sum = 0;
      for (const k of ks) sum += sizeOf(k, depth + 1);
      if (ks.length) sum += gy * (ks.length - 1);
      return (block[id] = Math.max(s.h, sum));
    };
    for (const k of root.children) sizeOf(k, 1);
    size[root.id] = measure(root.text, true, 0);
    const place = (id, x, top, depth, side, color) => {
      const n = N[id], s = size[id], b = block[id], col = n.color || color;
      const nx = side === 'left' ? x - s.w : x;
      pos[id] = { x: nx, y: top + (b - s.h) / 2, w: s.w, h: s.h, depth, side, color: col };
      if (n.collapsed && n.children.length) pos[id].folded = subtree(map, id).length - 1;
      const ks = kids(n);
      let sum = gy * Math.max(0, ks.length - 1);
      for (const k of ks) sum += block[k];
      let t = top + (b - sum) / 2;
      const cx = side === 'left' ? nx - gx : nx + s.w + gx;
      for (const k of ks) { place(k, cx, t, depth + 1, side, col); t += block[k] + gy; }
    };
    const rs = size[root.id];
    pos[root.id] = { x: -rs.w / 2, y: -rs.h / 2, w: rs.w, h: rs.h, depth: 0, side: null, color: root.color || null, root: true };
    const count = { left: 0, right: 0 }, col = { left: [], right: [] };
    for (const k of root.children) if (N[k].side === 'left' || N[k].side === 'right') count[N[k].side]++;
    for (const k of root.children) {
      // no side yet (added by an accepted proposal): the lighter side, in order, until the page saves one
      let side = N[k].side;
      if (side !== 'left' && side !== 'right') count[(side = count.left < count.right ? 'left' : 'right')]++;
      col[side].push(k);
    }
    for (const side of ['left', 'right']) {
      // each side's column is centred on the root: half its height above, half below, in the order of root.children
      const ks = col[side];
      let t = -(ks.reduce((a, k) => a + block[k], 0) + gy * Math.max(0, ks.length - 1)) / 2;
      for (const k of ks) { place(k, side === 'left' ? -rs.w / 2 - gx : rs.w / 2 + gx, t, 1, side, null); t += block[k] + gy; }
    }
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const k in pos) {
      const p = pos[k];
      x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + p.w); y1 = Math.max(y1, p.y + p.h);
    }
    return { pos, bounds: { x0, y0, x1, y1 } };
  }

  // ---- indented list ----
  // Text -> forest [{text, children}]: indentation by tabs or spaces (any consistent width, tab = 4), bullets
  // "-", "*", "+" or "1." / "1)" removed, blank lines ignored, newlines inside a node impossible by construction.
  function parseOutline(text) {
    const forest = [], stack = [{ w: -1, children: forest }];
    for (const raw of String(text || '').split(/\r?\n/)) {
      const lead = /^[ \t]*/.exec(raw)[0];
      let body = raw.slice(lead.length);
      const bullet = /^(?:[-*+]|\d+[.)])(?:\s+|$)/.exec(body);
      if (bullet) body = body.slice(bullet[0].length);
      body = body.trim();
      if (!body) continue;
      let w = 0;
      for (const ch of lead) w += ch === '\t' ? 4 : 1;
      while (stack[stack.length - 1].w >= w) stack.pop();
      const node = { text: clip(body), children: [] };
      stack[stack.length - 1].children.push(node);
      stack.push({ w, children: node.children });
    }
    return forest;
  }
  function _insertForest(m, c, parentId, forest, ids) {
    for (const t of forest) {
      const r = _add(m, c, parentId, t.text);
      if (r.err) return r.err;
      ids.push(r.id);
      const e = _insertForest(m, c, r.id, t.children, ids);
      if (e) return e;
    }
    return null;
  }
  // New map from a list: a single top-level line is the root, several get an untitled root above them.
  // -> {map, truncated} (truncated: the list went past the node limit)
  function fromOutline(text, o = {}) {
    const c = ctx(o), forest = parseOutline(text);
    const single = forest.length === 1;
    const map = newMap({ ...o, text: single ? forest[0].text : c.untitled });
    const err = _insertForest(map, c, map.rootId, single ? forest[0].children : forest, []);
    return { map, truncated: err === 'limit' };
  }
  // Pasting a list under parentId: -> {map, ids, err?} (err "limit": the nodes added up to the limit are kept)
  function insertOutline(map, parentId, text, o = {}) {
    if (!map.nodes[parentId]) return fail(map, 'gone');
    const c = ctx(o), m = clone(map), ids = [];
    const err = _insertForest(m, c, parentId, parseOutline(text), ids);
    if (!ids.length) return err ? fail(map, err) : { map, ids };
    touch(m, c);
    return err ? { map: m, ids, err } : { map: m, ids };
  }
  // Markdown list ("- text", two spaces per level), folded branches included; from the root or from o.from
  function exportOutline(map, o = {}) {
    const out = [];
    const walk = (id, d) => {
      out.push('  '.repeat(d) + '- ' + map.nodes[id].text.replace(/\s+/g, ' ').trim());
      for (const k of map.nodes[id].children) walk(k, d + 1);
    };
    walk(o.from && map.nodes[o.from] ? o.from : map.rootId, 0);
    return out.join('\n');
  }

  // ---- Producer proposals ----
  /* Applies the ops of prop in order on a single new map (one undo step), as the store does at "accept"
     (docs/mindmap.md): a preview, or the result before the store's answer. removed: what the Director unticked,
     op indexes (numbers) or strings = refs of adds / node ids (every op whose ref or id it is). An add's ref names
     its node for the following ops. Ignored, with a reason: "removed" (unticked, or built on an unticked add),
     "dep" (built on an add ignored for another reason), "gone" (node or parent missing), "root" (deletes or moves
     the root), "cycle" (under itself), "limit" (2 000 nodes), "empty" (no text), "op" (unknown op).
     The proposal leaves map.pending; pmt moves, mt / mby only when something was applied.
     -> {map, applied, ignored: [{i, op, reason}], ids: {ref: node id}} */
  function applyProposal(map, prop, removed = [], o = {}) {
    const c = ctx({ ...o, by: 'producer' }), m = clone(map), drop = new Set(removed); // nodes: by the Producer
    const ids = {}, dead = {}, ignored = [];
    let applied = 0;
    const real = (x) => (x in ids ? ids[x] : x);
    (prop.ops || []).forEach((p, i) => {
      const skip = (reason) => {
        ignored.push({ i, op: p, reason });
        if (p && p.op === 'add' && p.ref != null) dead[p.ref] = reason === 'removed' ? 'removed' : 'dep';
      };
      if (!p || typeof p !== 'object') return skip(drop.has(i) ? 'removed' : 'op');
      if (drop.has(i) || (p.op === 'add' ? drop.has(p.ref) : drop.has(p.id))) return skip('removed');
      const refs = p.op === 'add' ? [p.parent] : p.op === 'move' ? [p.id, p.parent] : [p.id];
      const lost = refs.find((x) => x in dead && !(x in ids));
      if (lost !== undefined) return skip(dead[lost]);
      const txt = String(p.text ?? '').trim();
      let r;
      if (p.op === 'add') r = txt ? _add(m, c, real(p.parent), txt, p.index) : { err: 'empty' };
      else if (p.op === 'rename') r = txt ? _rename(m, c, real(p.id), txt) : { err: 'empty' };
      else if (p.op === 'move') r = _move(m, c, real(p.id), real(p.parent), p.index);
      else if (p.op === 'del') r = _remove(m, real(p.id));
      else r = { err: 'op' };
      if (r.err) return skip(r.err);
      if (!r.same) applied++;
      if (p.op === 'add' && p.ref != null) ids[p.ref] = r.id;
    });
    m.pending = m.pending.filter((q) => q.pid !== prop.pid);
    m.pmt = Math.max(c.now(), (m.pmt || 0) + 1);
    if (applied) touch(m, { ...c, by: o.by || 'director' }); // the map: by whoever accepted
    return { map: m, applied, ignored, ids };
  }
  // Refusing a whole proposal: it leaves map.pending (pmt moves, not mt)
  function rejectProposal(map, pid, o = {}) {
    if (!(map.pending || []).some((q) => q.pid === pid)) return fail(map, 'gone');
    const c = ctx(o), m = clone(map);
    m.pending = m.pending.filter((q) => q.pid !== pid);
    m.pmt = Math.max(c.now(), (m.pmt || 0) + 1);
    return { map: m };
  }

  // ---- undo / redo: snapshots of the map (maps are never changed in place) ----
  function history(limit = LIMITS.undo) {
    const past = [], future = [];
    return {
      // record(before, after): after an operation that changed the map (same object = nothing to record)
      record(before, after) {
        if (!before || before === after) return;
        past.push(before);
        if (past.length > limit) past.shift();
        future.length = 0;
      },
      undo(current) { if (!past.length) return null; future.push(current); return past.pop(); },
      redo(current) { if (!future.length) return null; past.push(current); return future.pop(); },
      canUndo: () => past.length > 0,
      canRedo: () => future.length > 0,
      clear() { past.length = 0; future.length = 0; },
      size: () => ({ undo: past.length, redo: future.length }),
    };
  }

  return { LIMITS, LAYOUT, PALETTE, newMap, addChild, addSibling, rename, finishEdit, remove, move, indent, outdent,
    reorder, toggleCollapse, setColor, colorOf, topLevel, moveNodes, dropTarget, layoutTree, estimate, parseOutline, fromOutline, insertOutline,
    exportOutline, applyProposal, rejectProposal, history };
})();
