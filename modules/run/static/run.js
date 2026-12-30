'use strict';
// Module run (docs/run.md): "Run on <machine>" under the run:<machine> blocks of the Producer's messages
// (.b-mae[data-item] .cb[data-run], marked by md() in desk-md.js), confirmation, then output and exit code.
// The page sends which block it is and what it showed; the server reads the command from the transcript itself.
Maestro.modules.define('run', (desk) => {
  const TEXTS = {
    fr: {
      run_on: 'Exécuter sur {0}', title: 'Exécuter sur {0} ?',
      warn: 'Cette commande va tourner sur {0} avec les droits du compte SSH (administrateur), sans aucun contrôle de Claude. Lisez-la en entier : elle vient du Producer, qui a pu être trompé par un rapport ou une page web.',
      ops: 'En surligné : les caractères qui enchaînent ou redirigent des commandes.',
      limits: '{0} s au plus · aucune saisie possible · un programme à fenêtre ne s’affiche pas à l’écran (sauf une tâche planifiée lancée par schtasks /run).',
      cancel: 'Annuler', go: 'Exécuter sur {0}', wait: 'Lisez la commande…',
      running: 'En cours sur {0}…', code: 'Code de retour {0}', ok: 'Code de retour 0 (réussi)',
      timeout: 'Arrêtée après {0} s', stop_left: 'processus encore actifs : {0}', stop_err: 'arrêt non vérifié : {0}',
      error: 'Échec du lancement', interrupted: 'Interrompue (bureau redémarré)', ssh: 'code 255 : souvent une erreur SSH (PC injoignable ?)',
      truncated: '(sortie coupée à 64 Ko)', empty: '(aucune sortie)', by: 'par {0}, {1}', again: 'Relancer sur {0}',
    },
    en: {
      run_on: 'Run on {0}', title: 'Run on {0}?',
      warn: 'This command will run on {0} with the rights of the SSH account (administrator), with no check by Claude. Read all of it: it comes from the Producer, who may have been misled by a report or a web page.',
      ops: 'Highlighted: the characters that chain or redirect commands.',
      limits: '{0} s at most · no input possible · a program with a window does not appear on the screen (except a scheduled task started by schtasks /run).',
      cancel: 'Cancel', go: 'Run on {0}', wait: 'Read the command…',
      running: 'Running on {0}…', code: 'Exit code {0}', ok: 'Exit code 0 (success)',
      timeout: 'Stopped after {0} s', stop_left: 'processes still running: {0}', stop_err: 'stop not verified: {0}',
      error: 'Could not start', interrupted: 'Interrupted (desk restarted)', ssh: 'code 255: often an SSH error (PC unreachable?)',
      truncated: '(output cut at 64 kB)', empty: '(no output)', by: 'by {0}, {1}', again: 'Run again on {0}',
    },
  };
  const t = (k, ...a) => ((TEXTS[desk.lang] || TEXTS.en)[k] || TEXTS.en[k]).replace(/\{(\d)\}/g, (_, i) => String(a[+i] ?? ''));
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
