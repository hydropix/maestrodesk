'use strict';
// Module run (docs/run.md): "Run on <machine>" under the run:<machine> blocks of the Producer's messages
// (.b-mae[data-item] .cb[data-run], marked by md() in desk-md.js), confirmation, then output and exit code.
// The page sends which block it is and what it showed; the server reads the command from the transcript itself.
Maestro.modules.define('run', (desk) => {
  const t = (k, ...a) => desk.t('ui.run_' + k, ...a); // i18n/<lang>.json
  const esc = desk.esc;
  const runs = new Map();      // "<item>#<n>" -> last run of that block (from /list, /start, /status)
  const polling = new Set();   // run ids being polled
  let timeout = 60, listed = false;
  const key = (item, n) => item + '#' + n;
  const OPS = /(&&|\|\||[&|;<>^])/;

  async function getJson(path) {
    const r = await fetch(desk.api + path, { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }
  async function list() {
    try {
      const d = await getJson('/list');
      timeout = d.timeout || timeout;
      for (const r of d.runs || []) {
        runs.set(key(r.item, r.n), r);
        if (r.state === 'running') watch(r.id);
        else fill(r.id); // output of the runs kept by the server (not in /list)
      }
      listed = true; decorate();
    } catch (e) { /* desk without the module, or restarting: next state */ }
  }
  async function fill(id) {
    try { const r = await getJson('/status?id=' + encodeURIComponent(id)); runs.set(key(r.item, r.n), r); decorate(); } catch (e) { /* run forgotten */ }
  }
  async function watch(id) {
    if (polling.has(id)) return;
    polling.add(id);
    try {
      for (;;) {
        let r;
        try { r = await getJson('/status?id=' + encodeURIComponent(id)); } catch (e) { break; }
        runs.set(key(r.item, r.n), r); decorate();
        if (r.state !== 'running') break;
        await new Promise((ok) => setTimeout(ok, 1000));
      }
    } finally { polling.delete(id); }
  }

  function stateLine(r) {
    if (r.state === 'running') return ['run', t('running', r.machine)];
    if (r.state === 'timeout') {
      const s = r.stop || {};
      const more = s.error ? t('stop_err', s.error) : s.left ? t('stop_left', (s.left_names || []).join(', ')) : '';
      return ['bad', t('timeout', timeout) + (more ? ' — ' + more : '')];
    }
    if (r.state === 'error') return ['bad', t('error')];
    if (r.state === 'interrupted') return ['bad', t('interrupted')];
    if (r.code === 0) return ['ok', t('ok')];
    return ['bad', t('code', r.code) + (r.code === 255 ? ' — ' + t('ssh') : '')];
  }
  function panel(cb) {
    const item = cb.closest('.b-mae')?.dataset.item, n = +cb.dataset.n, machine = cb.dataset.run;
    let bar = cb.querySelector(':scope > .run-bar');
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'run-bar';
      bar.innerHTML = '<div class="run-row"><button type="button" class="key run-btn"></button><span class="run-st"></span></div><pre class="run-out" hidden></pre>';
      bar.querySelector('.run-btn').addEventListener('click', (e) => {
        e.preventDefault(); e.stopPropagation();
        const pre = cb.querySelector(':scope > pre');
        ask(item, n, machine, pre ? pre.textContent : '');
      });
      cb.appendChild(bar);
    }
    const r = runs.get(key(item, n));
    const btn = bar.querySelector('.run-btn'), st = bar.querySelector('.run-st'), out = bar.querySelector('.run-out');
    btn.textContent = '▶ ' + t(r && r.state !== 'running' ? 'again' : 'run_on', machine);
    btn.disabled = !!(r && r.state === 'running');
    if (!r) { st.textContent = ''; st.className = 'run-st'; out.hidden = true; return; }
    const [cls, text] = stateLine(r);
    st.className = 'run-st run-' + cls;
    st.textContent = text + (r.who ? ' · ' + t('by', r.who.replace(/^\w+:/, ''), (r.start || '').slice(11, 16)) : '');
    const body = (r.out || '') + (r.truncated ? '\n' + t('truncated') : '');
    out.hidden = r.state === 'running' && !body;
    if (out.textContent !== (body || t('empty'))) out.textContent = body || t('empty');
  }
  function decorate() {
    for (const cb of document.querySelectorAll('.b-mae[data-item] .cb[data-run]')) panel(cb);
  }

  // Confirmation: machine and exact command; operators highlighted; the Run button is not focused, Enter does
  // not press it, and it waits 1.5 s (no tap-through on phones). Escape or a click outside cancels.
  let open = null;
  function ask(item, n, machine, command) {
    open?.remove();
    const place = desk.placeOf(machine);
    const where = '<b>' + esc(machine) + '</b>' + (place && place !== machine ? ' (' + esc(place) + ')' : '');
    const cmd = command.split(OPS).map((p, i) => (i % 2 ? '<mark class="run-op">' + esc(p) + '</mark>' : esc(p))).join('');
    const el = open = Object.assign(document.createElement('div'), { className: 'dict-back run-back' });
    el.innerHTML = `<form class="dict-pop run-pop" role="alertdialog" aria-modal="true" aria-labelledby="run-title" aria-describedby="run-warn">
      <header class="dp-head"><span class="led led-t"></span><h2 class="lbl" id="run-title">${t('title', esc(machine))}</h2></header>
      <p class="run-warn" id="run-warn">${t('warn', where)}</p>
      <pre class="run-cmd">${cmd}</pre>
      ${OPS.test(command) ? `<p class="run-note">${t('ops')}</p>` : ''}
      <p class="run-note">${t('limits', timeout)}</p>
      <div class="dp-btns"><button type="button" class="key" data-run-cancel>${t('cancel')}</button><button type="button" class="key hot run-go" disabled>${t('wait')}</button></div></form>`;
    document.body.appendChild(el);
    const close = () => { el.remove(); if (open === el) open = null; };
    const go = el.querySelector('.run-go');
    el.querySelector('form').addEventListener('submit', (e) => e.preventDefault());
    el.addEventListener('click', (e) => { if (e.target === el || e.target.closest('[data-run-cancel]')) close(); });
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.stopPropagation(); close(); }
      if (e.key === 'Enter' && !e.target.closest('[data-run-cancel]')) e.preventDefault();
    });
    el.querySelector('[data-run-cancel]').focus();
    setTimeout(() => { go.disabled = false; go.textContent = t('go', machine); }, 1500);
    go.addEventListener('click', async () => {
      if (go.disabled) return;
      go.disabled = true;
      try {
        const r = await desk.post(desk.api + '/start', { item, n, machine, command });
        runs.set(key(item, n), r); close(); decorate(); watch(r.id);
      } catch (e) { close(); desk.toast(e.message); }
    });
  }

  desk.onState(() => { if (!listed) list(); decorate(); });
  return { runs, decorate };
});
