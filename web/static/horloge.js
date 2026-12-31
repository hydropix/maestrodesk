'use strict';
/* "Fil" clock: time, date and thread of upcoming deadlines, in the background at the top of the desk (under #world:
   the cards go over it; no gesture captured). Deadlines: GET /api/agenda (quota resets, dated registry,
   timers), re-read every minute. Nothing on phone. */
(function () {
  const vp = document.getElementById('vp');
  if (!vp) return;
  const MARGE = 24;                 // screen px left on each side of the thread
  let W = 880;                      // thread width in CSS px (× --ui-k like everything outside the map), recomputed
  const SPLIT = 0.62;               // share of the thread given to the first 24 hours
  const GAP = 0.015;                // cut between the two scales
  const H24 = 864e5;
  const POLL = 60e3;
  const OPEN = 90e3;                // a promise whose time window is open is dated "now" by the server: kept until the next reading
  // Day and month names from Intl in the desk's locale (i18n.locale; fr-FR gives « dim. », « dimanche », « janv. »…)
  const names = (n, mk, opt) => Array.from({ length: n }, (_, i) => mk(i).toLocaleDateString(i18n.locale, opt));
  const sunday = (i) => new Date(2026, 10, 1 + i); // 2026-11-01 is a Sunday: index = getDay()
  const JOURS = names(7, sunday, { weekday: 'short' });
  const JOURS_L = names(7, sunday, { weekday: 'long' });
  const MOIS = names(12, (i) => new Date(2026, i, 15), { month: 'long' });
  const MOIS_C = names(12, (i) => new Date(2026, i, 15), { month: 'short' });
  const pad = (n) => String(n).padStart(2, '0');
  const hm = (t) => { const d = new Date(t); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const day0 = (t) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const phone = () => document.documentElement.classList.contains('phone');

  const el = document.createElement('div');
  el.className = 'clk';
  el.id = 'clk';
  el.setAttribute('aria-hidden', 'true');
  el.innerHTML = '<div class="clk-t"></div><div class="clk-d"></div><div class="clk-rail"></div>';
  vp.prepend(el); // first child of #vp: #world, positioned after it, covers it
  const tEl = el.querySelector('.clk-t'), dEl = el.querySelector('.clk-d'), rail = el.querySelector('.clk-rail');
  let events = [], horizon = 15 * 864e5;

  // Moment of the deadline: time of the same day, "midnight", "tomorrow HH:MM", otherwise "Fri. 12 · HH:MM"
  function whenTxt(t, now) {
    const dd = Math.round((day0(t) - day0(now)) / H24), d = new Date(t);
    if (dd === 0) return hm(t);
    if (dd === 1) return d.getHours() === 0 && d.getMinutes() === 0 ? i18n.t('ui.minuit') : i18n.t('ui.demain_0', hm(t));
    return `${JOURS[d.getDay()]} ${d.getDate()} · ${hm(t)}`;
  }
  const shortAcc = (a) => String(a || '').replace(/^(max|pro|team)\s+/i, '').toLowerCase();
  // One mark per instant: resets of the same instant and the same window merged ("↻ 5 h · perso · studio")
  // Conditional deadline merged with another: its "from HH:MM" time in front of its label
  function lines(g, t0, cond) {
    const out = [], wins = {};
    g.forEach((e) => {
      if (e.kind === 'quota') (wins[e.win] = wins[e.win] || []).push(shortAcc(e.account));
      else out.push((e.cond && !cond ? (i18n.t('ui.des', hm(e.t * 1000)) + ` `) : '') + e.label);
    });
    return [...Object.entries(wins).map(([w, a]) => `↻ ${w} · ${a.join(' · ')}`), ...out];
  }

  // Thread over almost the full window width: (width − 2 margins) / --ui-k (zoom measured on the element)
  function size() {
    const k = el.offsetWidth ? el.getBoundingClientRect().width / el.offsetWidth : 1;
    W = Math.max(320, Math.round((vp.clientWidth - 2 * MARGE) / (k || 1)));
    el.style.width = W + 'px';
    el.style.marginLeft = -W / 2 + 'px';
  }

  function render() {
    size();
    const now = Date.now(), d = new Date(now);
    domPatch(tEl, `${pad(d.getHours())}<s>:</s>${pad(d.getMinutes())}`);
    dEl.textContent = `${JOURS_L[d.getDay()]} ${d.getDate()} ${MOIS[d.getMonth()]} ${d.getFullYear()}`;
    const end = now + horizon;
    const x = (t) => (t <= now ? 0 : t - now <= H24 ? ((t - now) / H24) * SPLIT : SPLIT + GAP + ((t - now - H24) / (end - now - H24)) * (1 - SPLIT - 2 * GAP)) * W;
    let h = '<div class="clk-axis"></div><div class="clk-cut"></div><span class="clk-now"></span>';
    for (let t = Math.ceil(now / 36e5) * 36e5; t <= now + H24; t += 36e5) {
      const hh = new Date(t).getHours();
      if (hh % 3) continue;
      const lab = hh % (W * SPLIT >= 900 ? 3 : 6) ? '' : hh === 0 ? `${new Date(t).getDate()} ${MOIS_C[new Date(t).getMonth()]}` : i18n.t('ui.heure_0_h', pad(hh));
      h += `<span class="clk-tick${hh % 6 ? ' minor' : ''}" style="left:${x(t)}px">${lab && x(t) > 24 ? `<b>${lab}</b>` : ''}</span>`;
    }
    for (let t = day0(now) + 2 * H24; t < end; t += H24) {
      const dayPx = (H24 / (end - now - H24)) * (1 - SPLIT - 2 * GAP) * W; // enough room: each day labeled
      if (dayPx >= 64 || new Date(t).getDay() === 1) h += `<span class="clk-tick" style="left:${x(t)}px"><b>${JOURS[new Date(t).getDay()]} ${new Date(t).getDate()}</b></span>`;
    }
    const groups = [];
    events.filter((e) => e.t * 1000 > now - (e.kind === 'producer' ? OPEN : 0) && e.t * 1000 <= end).forEach((e) => {
      const px = x(e.t * 1000), g = groups.find((g) => Math.abs(g.px - px) < 4);
      g ? g.ev.push(e) : groups.push({ px, t: e.t * 1000, ev: [e] });
    });
    groups.forEach((g, i) => {
      const k = g.ev.some((e) => e.kind === 'producer') ? 'producer' : g.ev[0].kind;
      const cond = g.ev.every((e) => e.kind === 'producer' && e.cond); // only "earliest" times
      g.cond = cond;
      h += `<span class="clk-ev ${k}${cond ? ' cond' : ''}" style="left:${g.px}px" data-i="${i}"><i></i><span class="clk-l"><em>${cond ? (i18n.t('ui.des_2') + ' ') : ''}${esc(whenTxt(Math.max(g.t, now), now))}</em>${lines(g.ev, g.t, cond).map(esc).join('<br>')}</span></span>`;
    });
    domPatch(rail, h); // in place (morph.js): marks and labels kept, the placement below sets them again
    // Labels on two rows, measured: with no room on either row, the mark stays alone.
    // Placement by priority: certain deadlines first (resets, timers, fixed times), then "earliest"
    const evEls = [...rail.querySelectorAll('.clk-ev')];
    const order = evEls.map((ev, i) => i).sort((a, b) => (groups[a].cond - groups[b].cond) || a - b);
    const rows = [[], []]; // [left, right] intervals already taken
    const free = (k, a, b) => rows[k].every(([x, y]) => b + 14 <= x || a >= y + 14);
    order.map((i) => evEls[i]).forEach((ev) => {
      const l = ev.querySelector('.clk-l'), px = parseFloat(ev.style.left), w = l.offsetWidth;
      // centered on the mark, otherwise set to its right (then to its left); top row first
      const fit = (x) => Math.min(Math.max(x, 0), W - w);
      let row = -1, left = 0;
      for (let k = 0; k < 2 && row < 0; k++) {
        for (const c of [px - w / 2, px - 8, px - w + 8]) { if (free(k, fit(c), fit(c) + w)) { row = k; left = fit(c); break; } }
      }
      if (row < 0) { l.remove(); return; }
      rows[row].push([left, left + w]);
      l.style.left = `${left - px}px`;
      if (row) ev.classList.add('dn');
    });
    // Bottom row under the tallest label of the top row (a label can have several lines)
    const h0 = Math.max(30, ...[...rail.querySelectorAll('.clk-ev:not(.dn) .clk-l')].map((l) => l.offsetHeight));
    rail.style.setProperty('--dn', `${12 + h0 + 6}px`);
    const h1 = Math.max(0, ...[...rail.querySelectorAll('.clk-ev.dn .clk-l')].map((l) => l.offsetHeight));
    rail.style.height = `${24 + 12 + h0 + (h1 ? 6 + h1 : 0) + 4}px`;
  }

  async function load() {
    if (phone() || document.hidden) return;
    try {
      const r = await fetch('/api/agenda', { cache: 'no-store' });
      if (!r.ok) return;
      const d = await r.json();
      events = Array.isArray(d.events) ? d.events : [];
      if (d.horizon) horizon = d.horizon * 1000;
      render();
    } catch (e) { /* offline: keep the last deadlines */ }
  }

  function tick() {
    if (!phone()) render();
    setTimeout(tick, 60e3 - (Date.now() % 60e3) + 50); // at every exact minute
  }
  let rz = 0;
  addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { if (!phone()) render(); }, 120); });
  addEventListener('uiscale', () => { if (!phone()) render(); }); // set by layout.js, maybe after the first answer
  tick();
  load();
  setInterval(load, POLL);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
})();
