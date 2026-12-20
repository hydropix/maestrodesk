"""Mind map model of the page (web/static/mindmap.js, docs/mindmap.md "Page model").
- Static (always run): mindmap.js served by the desk, loaded before layout.js (which loads app.js), no DOM in it.
- Behaviour: the JS cases below run in Node when it is on the PATH, otherwise in headless Chromium (skipped
  without either, and Chromium is skipped in rapide mode): every operation and its refusals, layout (sides by
  alternation, each side centred on the root, a change moves neither the root nor the other side and keeps the
  order, width cap), undo / redo, indented list round trip,
  applyProposal (one step, removed ops and the ops that depend on them ignored, reasons).
Run: python3 -m unittest tests.test_mindmap
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
MM_JS = STATIC / "mindmap.js"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM  # noqa: E402  (common source, rapide mode)

NODE = shutil.which("node")

# Each case: name -> JS body that throws (via eq / ok) on failure. Deterministic ids and clock.
CASES_JS = r"""
const M = MindMap;
function eq(a, b, what) { const x = JSON.stringify(a), y = JSON.stringify(b); if (x !== y) throw new Error((what || '') + ' got ' + x + ' want ' + y); }
function ok(v, what) { if (!v) throw new Error('not ok: ' + (what || '')); }
function opts() { let i = 0, t = 1000; return { newId: () => 'k' + (++i), now: () => t++, by: 'director', untitled: 'Sans titre' }; }
function base() {  // root k1, main branches k2 (right), k3 (left), k4 (right); k5, k6 under k2
  const o = opts(); let m = M.newMap({ ...o, id: 'm00000001', text: 'Root' });
  for (const t of ['A', 'B', 'C']) m = M.addChild(m, m.rootId, t, undefined, o).map;
  m = M.addChild(m, 'k2', 'A1', undefined, o).map;
  m = M.addChild(m, 'k2', 'A2', undefined, o).map;
  return { m, o };
}
const kids = (m, id) => m.nodes[id].children.map((k) => m.nodes[k].text);
const T = {};

T.newMap = () => { const { m } = base(); eq(m.id, 'm00000001'); eq(m.rootId, 'k1'); eq(m.nodes.k1.parentId, null);
  eq(m.by, 'director'); eq(m.pending, []); ok(/^m[0-9a-f]{8}$/.test(M.newMap().id), 'random id'); };
T.addChild = () => { const { m, o } = base(); eq(kids(m, 'k1'), ['A', 'B', 'C']); eq(kids(m, 'k2'), ['A1', 'A2']);
  eq(m.nodes.k5.parentId, 'k2'); eq(m.nodes.k5.by, 'director'); ok(!('side' in m.nodes.k5), 'no side below a main branch');
  const r = M.addChild(m, 'k2', 'A0', 0, o); eq(kids(r.map, 'k2'), ['A0', 'A1', 'A2']); eq(r.id, 'k7');
  eq(kids(m, 'k2'), ['A1', 'A2'], 'input unchanged'); ok(r.map.mt > m.mt, 'map mt');
  eq(M.addChild(m, 'zz', 'x', undefined, o).err, 'gone'); ok(M.addChild(m, 'zz', 'x', undefined, o).map === m, 'same map');
  const c = M.addChild(m, 'k2', 'x'.repeat(600), undefined, o); eq(c.map.nodes[c.id].text.length, 500, 'text clipped'); };
T.sidesAlternate = () => { const { m } = base(); eq(['k2', 'k3', 'k4'].map((k) => m.nodes[k].side), ['right', 'left', 'right']);
  eq(['k2', 'k3', 'k4'].map((k) => m.nodes[k].color), ['c0', 'c1', 'c2'], 'colours by main branch'); };
T.addChildCollapsedOpens = () => { const { m, o } = base(); const f = M.toggleCollapse(m, 'k2', true, o).map;
  ok(M.addChild(f, 'k2', 'x', undefined, o).map.nodes.k2.collapsed === undefined, 'opened'); };
T.addSibling = () => { const { m, o } = base(); let r = M.addSibling(m, 'k5', 'A1b', o); eq(kids(r.map, 'k2'), ['A1', 'A1b', 'A2']);
  r = M.addSibling(m, 'k3', 'B2', o); eq(r.map.nodes[r.id].side, 'left', 'sibling of a main branch: same side');
  eq(kids(r.map, 'k1'), ['A', 'B', 'B2', 'C']); eq(M.addSibling(m, 'k1', 'x', o).err, 'root'); };
T.rename = () => { const { m, o } = base(); const r = M.rename(m, 'k5', 'New', o); eq(r.map.nodes.k5.text, 'New');
  ok(r.map.nodes.k5.mt > m.nodes.k5.mt, 'node mt'); ok(M.rename(m, 'k5', 'A1', o).map === m, 'same text: same map');
  eq(M.rename(m, 'nope', 'x', o).err, 'gone'); };
T.finishEdit = () => { const { m, o } = base(); let x = M.rename(m, 'k5', '   ', o).map;
  x = M.finishEdit(x, 'k5', o).map; ok(!x.nodes.k5, 'empty node deleted');
  x = M.finishEdit(M.rename(m, 'k1', '', o).map, 'k1', o).map; eq(x.nodes.k1.text, 'Sans titre');
  eq(M.finishEdit(M.rename(m, 'k6', '  B2 \n  x ', o).map, 'k6', o).map.nodes.k6.text, 'B2 x', 'folded and trimmed');
  x = M.finishEdit(M.rename(m, 'k2', ' ', o).map, 'k2', o).map; eq(x.nodes.k2.text, 'Sans titre'); eq(kids(x, 'k2'), ['A1', 'A2'], 'children kept'); };
T.remove = () => { const { m, o } = base(); const r = M.remove(m, 'k2', o); ok(!r.map.nodes.k2 && !r.map.nodes.k5 && !r.map.nodes.k6, 'subtree');
  eq(r.removed.sort(), ['k2', 'k5', 'k6']); eq(kids(r.map, 'k1'), ['B', 'C']); eq(M.remove(m, 'k1', o).err, 'root'); };
T.move = () => { const { m, o } = base(); let r = M.move(m, 'k5', 'k3', undefined, undefined, o); eq(kids(r.map, 'k3'), ['A1']);
  eq(r.map.nodes.k5.parentId, 'k3'); eq(kids(r.map, 'k2'), ['A2']);
  eq(M.move(m, 'k2', 'k5', undefined, undefined, o).err, 'cycle'); eq(M.move(m, 'k2', 'k2', undefined, undefined, o).err, 'cycle');
  eq(M.move(m, 'k1', 'k2', undefined, undefined, o).err, 'root');
  r = M.move(m, 'k5', 'k1', 0, undefined, o); eq(r.map.nodes.k5.side, 'left', 'to the root: lighter side'); ok(r.map.nodes.k5.color, 'colour given');
  r = M.move(m, 'k4', 'k3', undefined, undefined, o); ok(!('side' in r.map.nodes.k4) && !('color' in r.map.nodes.k4), 'no longer a main branch');
  r = M.move(m, 'k6', 'k2', 0, undefined, o); eq(kids(r.map, 'k2'), ['A2', 'A1'], 'index after taking out'); };
T.indentOutdent = () => { const { m, o } = base(); let r = M.indent(m, 'k6', o); eq(kids(r.map, 'k5'), ['A2']);
  eq(M.indent(m, 'k5', o).err, 'first'); r = M.indent(m, 'k4', o); eq(r.map.nodes.k4.parentId, 'k2', 'previous on the same side');
  eq(M.indent(m, 'k3', o).err, 'first', 'no previous on the left');
  r = M.outdent(m, 'k5', o); eq(kids(r.map, 'k1'), ['A', 'A1', 'B', 'C']); eq(r.map.nodes.k5.side, 'right', 'side of its old parent');
  eq(M.outdent(m, 'k2', o).err, 'root'); eq(M.outdent(m, 'k1', o).err, 'root'); };
T.reorder = () => { const { m, o } = base(); eq(kids(M.reorder(m, 'k6', -1, o).map, 'k2'), ['A2', 'A1']);
  eq(M.reorder(m, 'k5', -1, o).err, 'edge'); eq(kids(M.reorder(m, 'k2', 1, o).map, 'k1'), ['B', 'C', 'A'], 'among the right side');
  eq(M.reorder(m, 'k3', 1, o).err, 'edge', 'alone on the left');
  let x = M.addChild(m, 'k2', 'A3', undefined, o).map; // three plain siblings: down by ONE step (was two: same array)
  eq(kids(M.reorder(x, 'k5', 1, o).map, 'k2'), ['A2', 'A1', 'A3'], 'down one step'); eq(kids(M.reorder(x, 'k6', 1, o).map, 'k2'), ['A1', 'A3', 'A2']);
  eq(kids(M.reorder(M.reorder(x, 'k5', 1, o).map, 'k5', -1, o).map, 'k2'), ['A1', 'A2', 'A3'], 'down then up'); };
T.toggleCollapse = () => { const { m, o } = base(); let x = M.toggleCollapse(m, 'k2', undefined, o).map; eq(x.nodes.k2.collapsed, true);
  x = M.toggleCollapse(x, 'k2', undefined, o).map; ok(!('collapsed' in x.nodes.k2), 'open again');
  eq(M.toggleCollapse(m, 'k5', undefined, o).err, 'leaf'); eq(M.toggleCollapse(m, 'k1', undefined, o).err, 'root'); };
T.setColor = () => { const { m, o } = base(); let x = M.setColor(m, 'k2', '#a0b1c2', o).map; eq(x.nodes.k2.color, '#a0b1c2');
  eq(M.colorOf(x, 'k6'), '#a0b1c2', 'inherited'); eq(M.colorOf(m, 'k6'), 'c0');
  x = M.setColor(x, 'k5', 'c4', o).map; eq(M.colorOf(x, 'k5'), 'c4'); x = M.setColor(x, 'k5', null, o).map; ok(!('color' in x.nodes.k5), 'removed');
  eq(M.setColor(m, 'k2', 'red;x', o).err, 'color'); eq(M.setColor(m, 'k2', '#abc', o).err, 'color', '6 hex digits only (store)');
  eq(M.setColor(m, 'k2', 'accent-2', o).map.nodes.k2.color, 'accent-2', 'any token'); };
T.limit = () => { const o = opts(); let m = M.newMap(o); const list = Array.from({ length: 2100 }, (_, i) => '- n' + i).join('\n');
  const r = M.insertOutline(m, m.rootId, list, o); eq(Object.keys(r.map.nodes).length, 2000); eq(r.err, 'limit');
  eq(M.addChild(r.map, r.map.rootId, 'x', undefined, o).err, 'limit'); ok(M.fromOutline('R\n' + list.replace(/^/gm, '\t'), o).truncated, 'truncated'); };

// ---- layout ----
const W = (m, id) => M.layoutTree(m).pos[id];
T.layoutSides = () => { const { m } = base(); const L = M.layoutTree(m), r = L.pos.k1;
  eq(L.pos.k1.root, true); eq(r.x + r.w / 2, 0, 'root centred'); eq(r.y + r.h / 2, 0);
  ok(L.pos.k2.x > r.x + r.w && L.pos.k4.x > r.x + r.w, 'right'); ok(L.pos.k3.x + L.pos.k3.w < r.x, 'left');
  ok(L.pos.k5.x > L.pos.k2.x + L.pos.k2.w, 'deeper further right'); eq(L.pos.k5.color, 'c0', 'colour inherited');
  ok(L.pos.k4.y >= L.pos.k6.y + L.pos.k6.h, 'no overlap with the branch above'); eq(L.pos.k5.depth, 2); };
// Main branches of a side, top to bottom (sorted by y), and the column's extent around the root's centre
const column = (m, P, side) => m.nodes[m.rootId].children.filter((k) => P[k] && P[k].side === side).sort((a, b) => P[a].y - P[b].y);
function balanced(m, what) { const L = M.layoutTree(m), P = L.pos;
  for (const side of ['left', 'right']) {
    const ks = column(m, P, side); if (!ks.length) continue;
    let y0 = Infinity, y1 = -Infinity;
    for (const id in P) if (P[id].side === side) { y0 = Math.min(y0, P[id].y); y1 = Math.max(y1, P[id].y + P[id].h); }
    eq(ks, m.nodes[m.rootId].children.filter((k) => P[k].side === side), what + ': ' + side + ' top to bottom = children order');
    ok(Math.abs(y0 + y1) <= 1, what + ': ' + side + ' centred on the root (' + y0 + ', ' + y1 + ')');
    ok(y0 < 0 && y1 > 0 || ks.length === 1, what + ': ' + side + ' above and below');
  }
  return L; }
// Same dy for every node of one side; the root and the other side unmoved
function shifted(a, b, side, what) { let dy = null;
  for (const k of Object.keys(a)) {
    if (!b[k]) continue;
    if (a[k].side !== side) { eq(b[k], a[k], what + ': node ' + k + ' unmoved'); continue; }
    eq([b[k].x, b[k].w, b[k].h], [a[k].x, a[k].w, a[k].h], what + ': node ' + k + ' same column and size');
    if (dy === null) dy = b[k].y - a[k].y;
  }
  return dy; }
T.layoutBalanced = () => { const { m, o } = base(); balanced(m, 'base');
  let x = m; for (const t of ['D', 'E', 'F', 'G', 'H', 'I', 'J']) { x = M.addChild(x, x.rootId, t, undefined, o).map; balanced(x, 'after ' + t); }
  const P = M.layoutTree(x).pos, r = P[x.rootId];
  ok(column(x, P, 'right').some((k) => P[k].y + P[k].h < r.y) && column(x, P, 'right').some((k) => P[k].y > r.y + r.h), 'branches above and below the root');
  balanced(M.toggleCollapse(x, 'k2', true, o).map, 'folded');
  balanced(M.toggleCollapse(M.toggleCollapse(x, 'k2', true, o).map, 'k2', false, o).map, 'unfolded');
  balanced(M.moveNodes(x, ['k5', 'k6'], 'k3', undefined, undefined, o).map, 'dragged under the other side');
  balanced(M.moveNodes(x, ['k4'], x.rootId, 0, 'left', o).map, 'dragged to the other side, first');
  balanced(M.moveNodes(x, ['k3'], 'k2', 0, undefined, o).map, 'main branch dropped into another'); };
T.layoutStableNewBranch = () => { const { m, o } = base(); let a = M.layoutTree(m).pos, x = m;
  for (const t of ['D', 'E', 'F', 'G']) {
    x = M.addChild(x, x.rootId, t, undefined, o).map; const b = M.layoutTree(x).pos, id = x.nodes[x.rootId].children.at(-1), side = x.nodes[id].side;
    const dy = shifted(a, b, side, 'adding ' + t), top = column(x, b, side);
    eq(top.at(-1), id, t + ' at the bottom of its side');
    if (dy !== null) ok(Math.abs(-dy * 2 - (b[id].h + 12)) <= 1e-9, t + ': its side rises by half its height + gap (' + dy + ')');
    a = b; } };
T.layoutStableInsideBranch = () => { const { m, o } = base(); const a = M.layoutTree(m).pos;
  const x = M.addChild(M.addChild(m, 'k4', 'C1', undefined, o).map, 'k4', 'C2', undefined, o).map, b = M.layoutTree(x).pos;
  eq(b.k3, a.k3, 'other side'); eq(b.k1, a.k1, 'root');
  ok(b.k2.y < a.k2.y, 'branch above rises'); ok(b.k2.y + b.k2.h <= b.k4.y, 'no overlap');
  eq(column(x, b, 'right'), ['k2', 'k4'], 'order kept');
  const y = M.addChild(m, 'k5', 'deep', undefined, o).map, c = M.layoutTree(y).pos;
  eq(c.k3, a.k3, 'other side'); eq(c.k1, a.k1, 'root'); eq(column(y, c, 'right'), ['k2', 'k4'], 'order kept (deep)'); };
T.layoutSideFixed = () => { const { m, o } = base(); let x = M.remove(m, 'k3', o).map; x = M.addChild(x, x.rootId, 'D', undefined, o).map;
  eq(x.nodes.k2.side, 'right'); eq(x.nodes.k4.side, 'right', 'kept after a removal'); eq(x.nodes.k7.side, 'left', 'new: lighter side'); };
T.layoutNoSide = () => { const { m } = base(); const x = JSON.parse(JSON.stringify(m)); for (const k of ['k2', 'k3', 'k4']) delete x.nodes[k].side;
  eq(M.layoutTree(x).pos, M.layoutTree(m).pos, 'sides by alternation when absent'); };
T.layoutWrap = () => { const s = M.estimate('word '.repeat(80)); ok(s.w > 200 && s.w <= 240, 'width ' + s.w); ok(s.h > M.estimate('word').h * 3, 'grows in height');
  ok(M.estimate('x'.repeat(200)).w <= 240, 'long word cut'); ok(M.estimate('hi').w < 240, 'short');
  const { m, o } = base(); const L = M.layoutTree(m, { measure: (t, root) => ({ w: root ? 100 : 50, h: 10 * t.length }) });
  eq(L.pos.k1.w, 100); eq(L.pos.k2.h, 10, 'measure injected');
  const seen = {}; M.layoutTree(m, { measure: (t, root, d) => { seen[t] = [root, d]; return { w: 50, h: 10 }; } });
  eq(seen, { A: [false, 1], A1: [false, 2], A2: [false, 2], B: [false, 1], C: [false, 1], Root: [true, 0] }, 'depth given to measure'); };
T.topLevel = () => { const { m } = base(); eq(M.topLevel(m, ['k5', 'k4', 'k2', 'nope', 'k3']), ['k2', 'k3', 'k4'], 'top nodes, tree order'); };
T.moveNodes = () => { const { m, o } = base();
  let r = M.moveNodes(m, ['k5'], 'k3', undefined, undefined, o); eq(kids(r.map, 'k3'), ['A1']); eq(kids(r.map, 'k2'), ['A2']);
  r = M.moveNodes(m, ['k6'], 'k2', 0, undefined, o); eq(kids(r.map, 'k2'), ['A2', 'A1'], 'reorder');
  ok(M.moveNodes(m, ['k5'], 'k2', 0, undefined, o).map === m, 'same place: same map');
  ok(M.moveNodes(m, ['k6'], 'k2', 1, undefined, o).map === m, 'same place (last): same map');
  eq(M.moveNodes(m, ['k2'], 'k5', undefined, undefined, o).err, 'cycle'); eq(M.moveNodes(m, ['k1'], 'k3', undefined, undefined, o).err, 'root');
  r = M.moveNodes(m, ['k4', 'k6'], 'k3', undefined, undefined, o); eq(kids(r.map, 'k3'), ['A2', 'C'], 'several, tree order');
  ok(!('side' in r.map.nodes.k4) && !('color' in r.map.nodes.k4), 'no longer a main branch: side and colour dropped');
  r = M.moveNodes(m, ['k4'], 'k1', undefined, 'left', o); eq(r.map.nodes.k4.side, 'left', 'other side');
  r = M.moveNodes(m, ['k5'], 'k1', 0, 'left', o); eq(r.map.nodes.k5.side, 'left'); ok(r.map.nodes.k5.color, 'main branch: colour');
  eq(kids(r.map, 'k1'), ['A1', 'A', 'B', 'C']); };
T.dropTarget = () => { const { m, o } = base(); const P = M.layoutTree(m).pos, mid = (k) => [P[k].x + P[k].w / 2, P[k].y + P[k].h / 2];
  let d = M.dropTarget(m, P, ['k5'], ...mid('k3')); eq([d.mode, d.parentId, d.index], ['child', 'k3', undefined]);
  d = M.dropTarget(m, P, ['k5'], mid('k3')[0], P.k3.y + 1); eq([d.mode, d.parentId, d.index, d.side], ['before', 'k1', 1, 'left']);
  d = M.dropTarget(m, P, ['k5'], mid('k6')[0], P.k6.y + P.k6.h - 1); eq([d.mode, d.parentId, d.index], ['after', 'k2', 1]);
  d = M.dropTarget(m, P, ['k6'], mid('k5')[0], P.k5.y + P.k5.h - 1); eq([d.mode, d.index], ['after', 1], 'index once the dragged node is out');
  ok(M.moveNodes(m, ['k6'], d.parentId, d.index, d.side, o).map === m, 'dropped where it was: nothing');
  eq(M.dropTarget(m, P, ['k2'], ...mid('k5')), { err: 'cycle', target: 'k5' }, 'under itself');
  eq(M.dropTarget(m, P, ['k2'], ...mid('k2')), { err: 'self' }, 'on itself: silent');
  eq(M.dropTarget(m, P, ['k5'], 99999, 99999), { err: 'none' });
  d = M.dropTarget(m, P, ['k5'], P.k1.x + 2, mid('k1')[1]); eq([d.mode, d.parentId, d.side], ['child', 'k1', 'left'], 'root: side of the pointer');
  const r = M.moveNodes(m, ['k5'], d.parentId, d.index, d.side, o); eq(r.map.nodes.k5.side, 'left'); };
T.layoutCollapsed = () => { const { m, o } = base(); const L = M.layoutTree(M.toggleCollapse(m, 'k2', true, o).map);
  ok(!L.pos.k5 && !L.pos.k6, 'descendants hidden'); eq(L.pos.k2.folded, 2); ok(L.bounds.x0 < 0 && L.bounds.x1 > 0, 'bounds'); };

// ---- undo / redo ----
T.history = () => { const { m, o } = base(); const h = M.history(); let cur = m; ok(!h.canUndo(), 'empty');
  for (const t of ['x', 'y']) { const r = M.addChild(cur, 'k3', t, undefined, o); h.record(cur, r.map); cur = r.map; }
  h.record(cur, cur); eq(h.size(), { undo: 2, redo: 0 }, 'no-op not recorded');
  cur = h.undo(cur); eq(kids(cur, 'k3'), ['x']); cur = h.undo(cur); ok(cur === m, 'back to start'); eq(h.undo(cur), null);
  cur = h.redo(cur); eq(kids(cur, 'k3'), ['x']); const r = M.rename(cur, 'k3', 'Bz', o); h.record(cur, r.map); cur = r.map;
  ok(!h.canRedo(), 'new action clears redo');
  const g = M.history(); let z = m; for (let i = 0; i < 130; i++) { const q = M.rename(z, 'k2', 'v' + i, o); g.record(z, q.map); z = q.map; }
  eq(g.size().undo, 100, 'about 100 steps'); };

// ---- indented list ----
T.outlineParse = () => { const f = M.parseOutline('Root\n\tA\n\t\tA1\n\n\tB\n  \n');
  eq(f, [{ text: 'Root', children: [{ text: 'A', children: [{ text: 'A1', children: [] }] }, { text: 'B', children: [] }] }]);
  eq(M.parseOutline('- R\n  - A\n    * A1\n  + B\n  1. C\n  2) D'), M.parseOutline('R\n A\n  A1\n B\n C\n D'), 'bullets and spaces');
  eq(M.parseOutline('-x\n- -y')[0].text, '-x', 'dash without space kept'); eq(M.parseOutline('-x\n- -y')[1].text, '-y'); };
T.outlineRoundTrip = () => { const o = opts(); const canon = '- Root\n  - A\n    - A1\n    - A2\n  - B\n  - C\n    - C1';
  const tabs = 'Root\n\tA\n\t\tA1\n\t\tA2\n\tB\n\tC\n\t\tC1', mixed = '* Root\n    - A\n        A1\n        + A2\n\t- B\n    C\n      - C1';
  for (const src of [canon, tabs, mixed]) eq(M.exportOutline(M.fromOutline(src, opts()).map), canon, src);
  const { m } = base(); const e = M.exportOutline(m); eq(M.exportOutline(M.fromOutline(e, o).map), e, 'tree -> text -> tree -> text');
  eq(M.exportOutline(m, { from: 'k2' }), '- A\n  - A1\n  - A2', 'subtree');
  const multi = M.fromOutline('A\nB', o).map; eq(multi.nodes[multi.rootId].text, 'Sans titre'); eq(kids(multi, multi.rootId), ['A', 'B']);
  const nl = M.rename(m, 'k5', 'two\nlines', o).map; eq(M.exportOutline(nl, { from: 'k5' }), '- two lines', 'newline flattened'); };
T.insertOutline = () => { const { m, o } = base(); const r = M.insertOutline(m, 'k3', 'B1\n\tB11\nB2', o);
  eq(kids(r.map, 'k3'), ['B1', 'B2']); eq(r.ids.length, 3); eq(M.insertOutline(m, 'zz', 'x', o).err, 'gone');
  ok(M.insertOutline(m, 'k3', '\n\n', o).map === m, 'nothing to add'); };

// ---- proposals ----
function prop(ops) { return { pid: 'p1', by: 'producer', at: 1, note: 'n', ops }; }
T.proposalAll = () => { const { m, o } = base(); const p = prop([{ op: 'add', ref: 'r1', parent: 'k1', text: 'D' },
  { op: 'add', ref: 'r2', parent: 'r1', text: 'D1' }, { op: 'rename', id: 'k3', text: 'B!' }, { op: 'move', id: 'k6', parent: 'r1', index: 0 },
  { op: 'del', id: 'k4' }]);
  const m2 = { ...m, pending: [p, { ...p, pid: 'p2' }] }, h = M.history();
  const r = M.applyProposal(m2, p, [], o); h.record(m2, r.map);
  eq(r.ignored, []); const d = r.ids.r1; eq(r.map.nodes[d].text, 'D'); eq(kids(r.map, d), ['A2', 'D1']); eq(r.map.nodes[d].by, 'producer');
  eq(r.map.nodes.k3.text, 'B!'); ok(!r.map.nodes.k4, 'deleted'); eq(r.map.pending.map((q) => q.pid), ['p2']); eq(r.map.mby, 'director'); eq(r.applied, 5);
  ok(h.undo(r.map) === m2, 'one undo step'); };
T.proposalRemovedCascade = () => { const { m, o } = base(); const p = prop([{ op: 'add', ref: 'r1', parent: 'k1', text: 'D' },
  { op: 'add', ref: 'r2', parent: 'r1', text: 'D1' }, { op: 'add', ref: 'r3', parent: 'r2', text: 'D11' },
  { op: 'rename', id: 'r2', text: 'x' }, { op: 'move', id: 'k5', parent: 'r1' }, { op: 'move', id: 'r3', parent: 'k1' },
  { op: 'add', parent: 'k3', text: 'B1' }]);
  const r = M.applyProposal(m, p, [0], o);
  eq(r.ignored.map((x) => [x.i, x.reason]), [[0, 'removed'], [1, 'removed'], [2, 'removed'], [3, 'removed'], [4, 'removed'], [5, 'removed']]);
  eq(kids(r.map, 'k3'), ['B1'], 'independent op applied'); eq(kids(r.map, 'k2'), ['A1', 'A2']); eq(Object.keys(r.ids), []);
  const s = M.applyProposal(m, p, [1], o); eq(s.ignored.map((x) => x.i), [1, 2, 3, 5], 'removing a child add only');
  eq(kids(s.map, s.ids.r1), ['A1']);
  const u = M.applyProposal(m, p, ['r2', 'k5'], o); eq(u.ignored.map((x) => x.i), [1, 2, 3, 4, 5], 'drop by ref / node id (store)'); };
T.proposalInvalid = () => { const { m, o } = base(); const p = prop([{ op: 'del', id: 'k1' }, { op: 'move', id: 'k2', parent: 'k5' },
  { op: 'rename', id: 'gone', text: 'x' }, { op: 'add', ref: 'r1', parent: 'k2', text: '  ' }, { op: 'add', parent: 'r1', text: 'y' },
  { op: 'frob', id: 'k2' }, { op: 'move', id: 'k1', parent: 'k2' }, { op: 'del', id: 'k5' }, { op: 'rename', id: 'k5', text: 'z' }]);
  const r = M.applyProposal(m, p, [], o);
  eq(r.ignored.map((x) => [x.i, x.reason]), [[0, 'root'], [1, 'cycle'], [2, 'gone'], [3, 'empty'], [4, 'dep'], [5, 'op'], [6, 'root'], [8, 'gone']]);
  const n = M.applyProposal(m, prop([{ op: 'del', id: 'zz' }]), [], o); eq(n.applied, 0); eq(n.map.mt, m.mt, 'nothing applied: mt kept');
  ok(n.map.pmt > 0, 'pmt moves');
  ok(!r.map.nodes.k5, 'valid op applied'); eq(m.nodes.k5.text, 'A1', 'input unchanged'); };
T.rejectProposal = () => { const { m, o } = base(); const m2 = { ...m, pending: [prop([])] };
  const r = M.rejectProposal(m2, 'p1', o); eq(r.map.pending, []); eq(r.map.mt, m2.mt, 'mt kept (store: no 409 after a refusal)'); eq(M.rejectProposal(m2, 'zz', o).err, 'gone'); };

const out = {};
for (const k in T) { try { T[k](); out[k] = 'ok'; } catch (e) { out[k] = String(e && e.message || e); } }
"""


def run_cases():
    """-> {case: "ok" | error}, or None when neither Node nor Chromium can run them."""
    src = MM_JS.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        if NODE:
            f = Path(tmp) / "t.js"
            f.write_text(src + "\n" + CASES_JS + "\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
            r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
            if r.returncode:
                raise AssertionError("node: " + r.stderr[-2000:])
            return json.loads(r.stdout.strip().splitlines()[-1])
        if not CHROMIUM:
            return None
        html = Path(tmp) / "t.html"
        html.write_text(f"""<!doctype html><meta charset="utf-8"><script>{src}</script>
<script>{CASES_JS}
document.write('<pre id="r">' + JSON.stringify(out).replace(/</g, '\\\\u003c') + '</pre>');</script>""", encoding="utf-8")
        r = subprocess.run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={tmp}/p",
                            "--dump-dom", html.as_uri()], capture_output=True, text=True, timeout=60)
        dom = r.stdout  # the last <pre id="r">: the first is in the script text
        return json.loads(dom[dom.rindex('<pre id="r">') + 12:dom.rindex("</pre>")].replace("&amp;", "&"))


class TestMindmapStatique(unittest.TestCase):
    def test_charge_et_servi(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/mindmap.js"></script>', html)
        self.assertLess(html.index("/mindmap.js"), html.index("/layout.js"), "mindmap.js avant layout.js (qui charge app.js)")
        self.assertRegex((ROOT / "web" / "app.py").read_text(encoding="utf-8"), r'"/mindmap\.js": \("mindmap\.js"')

    def test_sans_dom(self):
        src = MM_JS.read_text(encoding="utf-8")
        for word in ("document.", "window.", "localStorage", "fetch("):
            self.assertNotIn(word, src)


@unittest.skipUnless(NODE or CHROMIUM, "ni Node ni Chromium")
class TestMindmapModele(unittest.TestCase):
    def test_cas(self):
        got = run_cases()
        self.assertEqual(len(got), CASES_JS.count("\nT."), "un résultat par cas")
        for case, res in got.items():
            with self.subTest(case=case):
                self.assertEqual(res, "ok")


if __name__ == "__main__":
    unittest.main()
