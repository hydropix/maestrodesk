'use strict';
// Module speak, what the announcements are about (modules/speak/screen.md): a banner with the sentences said and not looked at yet
// (/api/state `speak_said`), and an outline on the window and the item concerned, else on what leads there. Everything is found
// again at each reading (desk.find): a question filed as a thing to do then leads to "To do", an answered one is no longer
// shown. Nothing is opened, moved nor focused without a click. Called by speak.js.
const MaestroSaid = (desk, allowed) => {
  const PULSE = 5000; // ms of soft pulse; what is under the pointer meanwhile does not count as looked at
  const since = new Map(); // announcement -> first time shown here
  const done = new Set();  // "announcement|item" looked at on this screen
  const met = new Set();   // same, found at least once: answered or closed since, its sentence does not fall back on the message
  const gone = new Set();  // announcements closed here, before the server knows
  let rows = [], sig = '', open = false, raf = 0, timer = 0;
  const sheet = document.head.appendChild(document.createElement('style')); // rules, not classes: the desk rewrites its elements
  const el = Object.assign(document.createElement('section'), { className: 'said', hidden: true });
  el.setAttribute('aria-label', desk.t('ui.speak_dit'));
  document.body.append(el);

  // [{id, text, at, spots: [{...desk.find, tag}]}], newest first. A sentence of the Producer leads to its message when the
  // ids it gives lead nowhere (or when it gives none)
  function read() {
    if (!allowed()) return [];
    const out = [];
    for (const a of (desk.D?.speak_said || []).slice().reverse()) {
      if (gone.has(a.id)) continue;
      const named = new Map();
      for (const r of a.refs) {
        const key = a.id + '|' + r.id;
        if (r.kind === 'message' && a.refs.some((x) => x !== r && met.has(a.id + '|' + x.id))) continue;
        const s = done.has(key) ? null : desk.find(r);
        if (s) met.add(key);
        if (s && !named.has(s.key)) named.set(s.key, { ...s, ids: [r.id] }); else if (s) named.get(s.key).ids.push(r.id);
      }
      if (!named.size) continue; // all looked at, answered or closed
      if (!since.has(a.id)) since.set(a.id, Date.now());
      out.push({ id: a.id, text: a.text, spots: [...named.values()] });
    }
    return out;
  }
  const post = (id) => desk.post(desk.api + '/seen', { id }).catch(() => {});
  function close(id) { gone.add(id); post(id); }
  function looked(row, spot) {
    for (const id of spot.ids) done.add(row.id + '|' + id);
    if (row.spots.every((s) => s === spot || s.ids.every((id) => done.has(row.id + '|' + id)))) close(row.id);
  }

  function html() {
    const b = (attr, inner, cls = '') => `<button type="button" class="${cls}" ${attr}>${inner}</button>`;
    const tag = (s) => `<i>${desk.esc(desk.t('ui.speak_k_' + s.kind))}</i>`;
    const line = (r, i) => {
      const one = r.spots.length === 1;
      return `<li>${b(`data-said="${i}"`, `${one ? tag(r.spots[0]) : ''}<span>${desk.esc(r.text)}</span>`, 'said-t')}` +
        (one || !open ? '' : `<div class="said-l">${r.spots.map((s, j) => b(`data-said="${i}" data-spot="${j}"`, `${tag(s)}<span>${desk.esc(s.title || desk.t('ui.speak_dit_ouvrir'))}</span>`)).join('')}</div>`) + '</li>';
    };
    const n = rows.length - 1, more = n > 0 || rows[0].spots.length > 1;
    const label = open ? desk.t('ui.speak_dit_replier') : n > 1 ? desk.t('ui.speak_dit_autres', n) : n ? desk.t('ui.speak_dit_autre') : desk.t('ui.speak_dit_ouvrir');
    return `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.6 7.6 0 0 1 0 11"/></svg>` +
      `<ul>${(open ? rows : rows.slice(0, 1)).map(line).join('')}</ul>` +
      (more ? b(`data-more aria-expanded="${open}" title="${desk.esc(label)}" aria-label="${desk.esc(label)}"`, open ? '−' : n ? '+' + n : '…', 'said-b') : '') +
      b(`data-close title="${desk.esc(desk.t('ui.speak_dit_fermer'))}" aria-label="${desk.esc(desk.t('ui.speak_dit_fermer'))}"`, '×', 'said-b');
  }

  // Never over the field in use: bottom of the screen, else top
  function place() {
    if (el.hidden || desk.isPhone()) return;
    el.classList.remove('top');
    const a = document.activeElement; if (!a?.matches('input,textarea,[contenteditable="true"]')) return;
    const f = a.getBoundingClientRect(), r = el.getBoundingClientRect();
    if (f.left < r.right && f.right > r.left && f.top < r.bottom + 8 && f.bottom > r.top - 8) el.classList.add('top');
  }

  function draw() {
    raf = 0;
    rows = read();
    if (!rows.length || (rows.length === 1 && rows[0].spots.length === 1)) open = false;
    const h = rows.length ? html() : '';
    if (h !== sig) {
      const f = el.contains(document.activeElement) ? document.activeElement.className : null;
      sig = h; el.innerHTML = h;
      if (f !== null) (el.querySelector(f ? '.' + f.split(' ')[0] : 'button') || el.querySelector('button'))?.focus({ preventScroll: true });
    }
    el.hidden = !rows.length;
    // Outline: same width on the screen at any zoom of the desk; items inside a window (scroll boxes cut) and buttons of the header
    // (close to their neighbours and, on a phone, to the banner) are drawn inside their edge. A message of the Producer: a still line in
    // the margin of the conversation instead, which neither touches nor moves its text (margin: 28 px, 14 px on a phone)
    const now = Date.now(), k = desk.isPhone() ? 1 : Math.min(4, 1 / Math.max(desk.zoom, 0.1)), win = { on: [], new: [] }, item = { on: [], new: [] }, msg = [];
    let next = 0;
    for (const r of rows) {
      const left = since.get(r.id) + PULSE - now;
      if (left > 0) next = next ? Math.min(next, left) : left;
      for (const s of r.spots) s.marks.forEach((m) => (m.startsWith('#chat ') ? msg : (/^\[data-(ad-sel|af-sel|blk|ph)=|^#(c-pend|c-todo|ph-q|ph-menu-btn)$/.test(m) ? item : win)[left > 0 ? 'new' : 'on']).push(m));
    }
    const rule = (sel, css) => (sel.length ? `${sel.join(',')}{${css}}` : '');
    const line = (off) => `outline-style:solid!important;outline-width:${(3 * k).toFixed(1)}px!important;outline-offset:${off}px!important;outline-color:var(--sig-t);`; // colour not important: the pulse animates it
    const bar = `content:"";position:absolute;top:3px;bottom:3px;right:calc(100% + ${desk.isPhone() ? 6 : 11}px);width:${(3 * k).toFixed(1)}px;border-radius:${(1.5 * k).toFixed(1)}px;background:var(--sig);pointer-events:none`;
    const css = rule(msg, 'position:relative') + rule(msg.map((m) => m + '::before'), bar) + rule([...win.on, ...win.new], line(3)) + rule([...item.on, ...item.new], line((-3 * k).toFixed(1))) +
      `@media (prefers-reduced-motion:no-preference){${rule([...win.new, ...item.new], 'animation:said-pulse 1.6s ease-in-out infinite')}}`;
    if (sheet.textContent !== css) sheet.textContent = css;
    clearTimeout(timer); if (next) timer = setTimeout(draw, next + 30);
    place();
  }
  const soon = () => { raf ||= requestAnimationFrame(draw); }; // after the other renders of this reading

  // Looked at: pointer, wheel or key in the window that shows it, once the pulse is over (a click counts at once)
  function use(e) {
    if (!rows.length || el.contains(e.target) || !e.target.closest) return;
    const click = e.type === 'pointerdown';
    let hit = false;
    for (const r of rows) {
      if (!click && Date.now() - since.get(r.id) < PULSE) continue;
      for (const s of r.spots) {
        const inside = s.shown && (s.win === 'console' ? e.target.closest(s.marks[0]) : desk.isPhone() ? !e.target.closest('.con-head,.ph-bar') : e.target.closest(`[data-obj="${CSS.escape(s.win)}"]`));
        if (inside) { looked(r, s); hit = true; }
        // Click on what leads there: looked at, unless its window is now open, even if the view is still on its way (the outline goes to it) or the way goes on (phone menu)
        else if (click && !s.shown && s.marks.some((m) => m !== '#ph-menu-btn' && e.target.closest(m))) setTimeout(() => { if (!read().some((x) => x.id === r.id && x.spots.some((y) => y.key === s.key && y.up))) looked(r, s); soon(); }, 400);
      }
    }
    if (hit || click) setTimeout(soon, 50); // a click may have opened what the marked button leads to: the outline follows
  }
  for (const ev of ['pointermove', 'pointerdown', 'wheel', 'keydown']) document.addEventListener(ev, use, { passive: true, capture: true });
  document.addEventListener('focusin', place);
  document.addEventListener('focusout', () => setTimeout(place));

  el.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.matches('[data-close]')) { for (const r of rows) close(r.id); return draw(); }
    const r = rows[b.dataset.said];
    if (b.matches('[data-more]') || (r.spots.length > 1 && b.dataset.spot == null)) { open = !open; return draw(); }
    const s = r.spots[b.dataset.spot || 0];
    looked(r, s); draw();
    s.open();
  });
  desk.onState(soon);
};
