'use strict';
// Module power (README.md): "Shut down" on the first line of the card of the Windows PCs, confirmation, countdown with
// cancel, then the state followed by the server. The page sends a machine name, never a command.
Maestro.modules.define('power', (desk) => {
  const TEXTS = {
    fr: {
      label: 'Éteindre', tip: 'Éteindre {0}', tip_off: '{0} : déjà éteint ou injoignable', tip_on: 'Extinction de {0} : voir où elle en est',
      title: 'Éteindre {0} ?', head: 'Extinction de {0}',
      full: 'Arrêt complet de Windows. Les applications ne sont pas forcées : un travail non enregistré peut bloquer l’arrêt.',
      onsite: 'Pour le rallumer, il faudra peut-être quelqu’un sur place.',
      busy: 'En cours sur ce PC, et qui sera interrompu :', idle: 'Aucune tâche en cours ni réunion ouverte sur ce PC.',
      task: 'Tâche', meeting: 'Réunion', changed: 'La liste vient de changer : relisez avant de confirmer.',
      cancel: 'Annuler', close: 'Fermer', go: 'Éteindre', go_busy: 'Éteindre quand même', again: 'Réessayer', stop: 'Annuler l’extinction',
      countdown: 'Extinction dans {0} s', count_note: 'Extinction imminente : annuler ?', hide: 'Fermer cette fenêtre n’annule pas l’extinction.',
      sending: 'Extinction en cours…', stopping: 'Extinction en cours…', stopping_more: 'La commande est partie. Le bureau attend que le PC ne réponde plus.',
      off: 'Éteint', off_more: 'Le PC ne répond plus depuis {0}.', off_note: 'Éteint à {0} depuis le bureau',
      still_on: 'Toujours allumé', still_more: 'Le PC répond encore. Une application retient sans doute l’arrêt, avec un travail à enregistrer : rien n’a été forcé. À l’écran du PC, enregistrez et fermez ; l’arrêt peut encore se terminer.',
      apps: 'Ont demandé à Windows d’attendre : {0}.', still_note: 'Toujours allumé : arrêt retenu',
      cancelled: 'Extinction annulée', cancelled_more: 'Rien n’a été envoyé au PC.',
      new_work: 'Extinction annulée', new_work_more: 'Un travail a commencé sur ce PC pendant le délai. Rien n’a été envoyé.',
      refused: 'Toujours allumé', refused_more: 'Windows a refusé l’arrêt (code {0}).',
      why_session: 'Session verrouillée ou autre utilisateur connecté : Windows demande alors de forcer, ce que le bureau ne fait pas.',
      why_scheduled: 'Un autre arrêt est déjà programmé sur ce PC.', why_rights: 'Le compte utilisé n’a pas le droit d’éteindre ce PC.',
      failed: 'Commande non envoyée', failed_more: 'Le PC n’a pas été éteint.',
      interrupted: 'Extinction annulée', interrupted_more: 'Le bureau a redémarré pendant le délai. Rien n’a été envoyé.',
      lost: 'Résultat inconnu', lost_more: 'Le bureau a redémarré après l’envoi de la commande : fiez-vous à l’état du PC sur sa fiche.',
      gone: 'Cette extinction n’est plus suivie.', net: 'Bureau injoignable : l’extinction continue sur le serveur.',
    },
    en: {
      label: 'Shut down', tip: 'Shut down {0}', tip_off: '{0}: already off or unreachable', tip_on: 'Shutdown of {0}: see how it goes',
      title: 'Shut down {0}?', head: 'Shutdown of {0}',
      full: 'Full shutdown of Windows. Applications are not forced: unsaved work can hold it back.',
      onsite: 'Someone may have to be there to turn it on again.',
      busy: 'Under way on this PC, and will be interrupted:', idle: 'No running task nor open meeting on this PC.',
      task: 'Task', meeting: 'Meeting', changed: 'The list has just changed: read again before confirming.',
      cancel: 'Cancel', close: 'Close', go: 'Shut down', go_busy: 'Shut down anyway', again: 'Try again', stop: 'Cancel the shutdown',
      countdown: 'Shutdown in {0} s', count_note: 'About to shut down: cancel?', hide: 'Closing this window does not cancel the shutdown.',
      sending: 'Shutting down…', stopping: 'Shutting down…', stopping_more: 'The command has been sent. The desk waits until the PC no longer answers.',
      off: 'Off', off_more: 'The PC has not answered since {0}.', off_note: 'Shut down at {0} from the desk',
      still_on: 'Still on', still_more: 'The PC still answers. An application probably holds the shutdown back, with work to save: nothing was forced. On the screen of the PC, save and close; the shutdown may still complete.',
      apps: 'Asked Windows to wait: {0}.', still_note: 'Still on: shutdown held back',
      cancelled: 'Shutdown cancelled', cancelled_more: 'Nothing was sent to the PC.',
      new_work: 'Shutdown cancelled', new_work_more: 'Work started on this PC during the delay. Nothing was sent.',
      refused: 'Still on', refused_more: 'Windows refused the shutdown (code {0}).',
      why_session: 'Session locked or another user signed in: Windows then asks to force, which the desk never does.',
      why_scheduled: 'Another shutdown is already scheduled on this PC.', why_rights: 'The account used is not allowed to shut this PC down.',
      failed: 'Command not sent', failed_more: 'The PC has not been shut down.',
      interrupted: 'Shutdown cancelled', interrupted_more: 'The desk restarted during the delay. Nothing was sent.',
      lost: 'Result unknown', lost_more: 'The desk restarted after sending the command: rely on the state of the PC on its card.',
      gone: 'This shutdown is no longer followed.', net: 'Desk unreachable: the shutdown goes on, on the server.',
    },
  };
  const t = (k, ...a) => ((TEXTS[desk.lang] || TEXTS.en)[k] || TEXTS.en[k] || k).replace(/ ([:;?!])/g, '\u00a0$1').replace(/\{(\d)\}/g, (_, i) => String(a[+i] ?? '')); // French: no line break before : ; ? !
  const esc = desk.esc;
  const LIVE = ['countdown', 'sending', 'stopping'], ENDED = ['cancelled', 'new_work', 'refused', 'failed', 'interrupted', 'lost', 'given_up'];
  const ARM_MS = 1500; // the button is not active at once: no tap-through on a phone
  const local = new Map(); // machine -> operation just read from the server, newer than desk.D
  const nameOf = (m) => desk.placeOf(m) || m;
  const at = (s) => new Date(s * 1000).toLocaleTimeString(desk.locale, { hour: '2-digit', minute: '2-digit' });
  const op = (m) => (local.has(m) ? local.get(m) : desk.D?.power?.ops?.[m]);
  const listed = (m) => !!desk.D?.power?.machines?.includes(m);
  const live = (o) => !!o && LIVE.includes(o.state);
  function learn(m, o) { local.set(m, o || undefined); desk.cardsChanged(); }

  function note(m) {
    const o = op(m.name);
    if (!o) return '';
    if (o.state === 'countdown') return t('count_note');
    if (o.state === 'off') return t('off_note', at(o.since));
    if (o.state === 'still_on' || o.state === 'given_up') return t('still_note');
    if (o.state === 'cancelled') return '';
    return t(o.state);
  }

  // ---------- window: confirmation, then follow-up ----------
  let open = null; // {el, machine, timer, stop}
  function close() {
    if (!open) return;
    clearTimeout(open.timer); clearInterval(open.tick); open.el.remove(); open = null;
  }
  function modal(machine) {
    close();
    const el = Object.assign(document.createElement('div'), { className: 'dict-back pw-back' });
    el.innerHTML = '<form class="dict-pop pw-pop" role="alertdialog" aria-modal="true" aria-labelledby="pw-title" tabindex="-1"></form>';
    el.addEventListener('submit', (e) => e.preventDefault());
    el.addEventListener('click', (e) => { if (e.target === el || e.target.closest('[data-pw-close]')) close(); });
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.stopPropagation(); close(); }
      if (e.key === 'Enter' && e.target.closest('.pw-go')) e.preventDefault(); // a click only
    });
    document.body.appendChild(el);
    return (open = { el, box: el.firstChild, machine, timer: 0, tick: 0, shown: '' });
  }
  function fill(w, title, body, buttons, focus) {
    w.box.innerHTML = `<header class="dp-head"><span class="led led-t"></span><h2 class="lbl" id="pw-title">${esc(title)}</h2></header>${body}<div class="dp-btns">${buttons}</div>`;
    w.box.querySelector(focus || '[data-pw-close]')?.focus({ preventScroll: true });
  }
  const key = (attr, text, cls = '') => `<button type="button" class="key ${cls}" ${attr}>${esc(text)}</button>`;

  async function ask(machine, changed) {
    let info = changed;
    if (!info) {
      try { info = await desk.post(desk.api + '/check', { machine }); } catch (e) { desk.toast(e.message); return; }
    }
    const w = modal(machine), busy = info.busy || [];
    const list = busy.map((b) => `<li>${esc(t(b.kind))} · ${esc(b.title || b.id)}${b.project ? `<br><small>${esc(b.project)}</small>` : ''}</li>`).join('');
    fill(w, t('title', nameOf(machine)),
      (changed ? `<p class="pw-warn">${esc(t('changed'))}</p>` : '') +
      (busy.length ? `<p class="pw-warn">${esc(t('busy'))}</p><ul class="pw-busy">${list}</ul>` : `<p>${esc(t('idle'))}</p>`) +
      `<p>${esc(t('full'))}</p><p><b>${esc(t('onsite'))}</b></p>`,
      key('data-pw-close', t('cancel')) + key('disabled', t(busy.length ? 'go_busy' : 'go'), 'hot pw-go'));
    const go = w.box.querySelector('.pw-go');
    w.timer = setTimeout(() => { go.disabled = false; }, ARM_MS);
    go.addEventListener('click', async () => {
      if (go.disabled) return;
      go.disabled = true;
      try {
        const o = await desk.post(desk.api + '/start', { machine, seen: busy.map((b) => b.id) });
        learn(machine, o);
        if (open === w) follow(machine, o);
      } catch (e) {
        if (open !== w) return desk.toast(e.message);
        close();
        if (e.data?.busy) ask(machine, { busy: e.data.busy }); else desk.toast(e.message);
      }
    });
  }

  function follow(machine, first) {
    const w = modal(machine);
    let o = first, end = 0;
    const show = (x) => { o = x; end = performance.now() + (o.left || 0) * 1000; draw(); };
    const left = () => Math.max(0, Math.ceil((end - performance.now()) / 1000));
    function draw() {
      if (open !== w) return;
      const s = o.state, sig = s + '|' + (o.apps || []).join();
      if (sig !== w.shown) { // drawn again only when the state changes: the button keeps its focus
        w.shown = sig;
        const p = (x) => `<p>${esc(x)}</p>`;
        const apps = o.apps?.length ? p(t('apps', o.apps.join(', '))) : '';
        const more = s === 'countdown' ? p(t('hide')) : s === 'sending' || s === 'stopping' ? p(t('stopping_more'))
          : s === 'off' ? p(t('off_more', at(o.since))) + p(t('onsite')) : s === 'still_on' || s === 'given_up' ? p(t('still_more')) + apps
            : s === 'refused' ? p(t('refused_more', o.code)) + (o.why ? p(t('why_' + o.why)) : '') : p(t(s + '_more')) + (s === 'failed' && o.detail ? p(o.detail) : '');
        const retry = ENDED.includes(s) || s === 'still_on';
        fill(w, t('head', nameOf(machine)), `<p class="pw-big" role="status">${esc(t(s === 'given_up' ? 'still_on' : s, left()))}</p>${more}`,
          key('data-pw-close', t('close')) + (s === 'countdown' ? key('data-pw-stop', t('stop'), 'hot') : retry ? key('data-pw-again', t('again')) : ''),
          s === 'countdown' ? '[data-pw-stop]' : '');
      } else if (s === 'countdown') w.box.querySelector('.pw-big').textContent = t('countdown', left());
    }
    w.box.addEventListener('click', async (e) => {
      if (e.target.closest('[data-pw-again]')) { close(); ask(machine); return; }
      const b = e.target.closest('[data-pw-stop]');
      if (!b || b.disabled) return;
      b.disabled = true;
      try { const x = await desk.post(desk.api + '/cancel', { id: o.id }); learn(machine, x); show(x); } catch (err) { b.disabled = false; desk.toast(err.message); }
    });
    async function read() {
      let gone = false;
      try {
        const r = await fetch(`${desk.api}/status?machine=${encodeURIComponent(machine)}`, { cache: 'no-store' });
        if (r.ok) {
          const x = (await r.json()).op;
          if (open !== w) return;
          if (x) { learn(machine, x); show(x); } else gone = true;
        }
      } catch (e) { /* desk unreachable: asked again */ }
      if (open !== w) return;
      if (gone) { learn(machine, null); close(); desk.toast(t('gone')); return; }
      if (live(o) || o.state === 'still_on') w.timer = setTimeout(read, o.state === 'countdown' ? 1000 : 2000);
    }
    show(first);
    w.tick = setInterval(() => { if (o.state === 'countdown') draw(); }, 250);
    w.timer = setTimeout(read, first.state === 'countdown' && first.left === undefined ? 0 : 1000);
  }
  async function resume(machine) { // from the card: exact state first (seconds left)
    try {
      const x = (await (await fetch(`${desk.api}/status?machine=${encodeURIComponent(machine)}`, { cache: 'no-store' })).json()).op;
      if (x) { learn(machine, x); follow(machine, x); } else { learn(machine, null); ask(machine); }
    } catch (e) { desk.toast(e.message); }
  }

  desk.icon('power', '<path d="M12 3v9"/><path d="M6.6 6.6a8 8 0 1 0 10.8 0"/>');
  const followed = (m) => { const o = op(m); return live(o) || o?.state === 'still_on'; };
  desk.cardButton({
    place: 'state', icon: 'power', id: 'off', label: t('label'),
    title: (m, s) => t(s.off ? 'tip_off' : s.on ? 'tip_on' : 'tip', m.place || m.name),
    visible: (m) => listed(m.name), active: (m) => followed(m.name),
    click: (m) => (followed(m.name) ? resume(m.name) : ask(m.name)),
  });
  desk.cardNote({
    id: 'state', text: note,
    tone: (m) => (['still_on', 'given_up', 'refused', 'failed', 'lost'].includes(op(m.name)?.state) ? 'warn' : ''),
    click: (m) => resume(m.name),
  });
  desk.onState(() => { if (local.size) { local.clear(); desk.cardsChanged(); } });
  return { ask, resume, close, note };
});
