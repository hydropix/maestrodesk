'use strict';
// Module speak (modules/speak/README.md): "Listen" on each reply of the Producer. The first paragraph, then "Read on".
// One sentence is asked at a time, the next one while the last one received waits for its turn. One reading in the page.
// Announcements: a short sentence chosen by the Producer, or what the desk sees by itself (blocks, failures, questions, long
// tasks…), said without a click on the one screen the server names (/api/state `speak`). Muted by default; the level is
// chosen per browser (mute, important, everything); never on a phone. What they are about is shown by said.js; the microphone
// that opens after a question is in reply.js, what becomes of the answer in talk.js.
Maestro.modules.define('speak', (desk) => {
  const GAP = 0.12; // s between two sentences
  const more = new Map(); // message -> first sentence of what is left to read
  let ctx = null, cur = null; // cur = {item (null: announcement), play, abort, src: [playing or scheduled]}

  desk.icon('speak', '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.6 7.6 0 0 1 0 11"/>');
  desk.icon('speak-stop', '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>');
  desk.icon('speak-more', '<path d="M5 6l7 6-7 6zM13 6l7 6-7 6z"/>');

  const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('');
  async function ask(path, body, r) {
    const a = await fetch(desk.api + path, { method: 'POST', cache: 'no-store', signal: r.abort.signal, headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify(body) });
    if (a.ok) return a;
    const e = new Error((await a.json().catch(() => ({}))).error || desk.t('ui.speak_echec'));
    e.said = true;
    throw e;
  }

  // Silent as soon as it returns: called before the microphone opens (desk.onMic)
  function stop() {
    const r = cur;
    if (!r) return;
    cur = null;
    for (const s of r.src) { try { s.stop(); } catch (e) { /* not started */ } s.disconnect(); }
    r.abort.abort();
    // The abort may stay unseen behind a proxy: the service is told to stop computing
    fetch(desk.api + '/stop', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ play: r.play }) }).catch(() => {});
    more.delete(r.item);
    desk.messagesChanged();
  }

  async function start(item) {
    stop();
    if (desk.micOpen()) return desk.toast(desk.t('ui.speak_micro'));
    const r = cur = { item, play: newId(), abort: new AbortController(), src: [] };
    const from = more.get(item) || 0;
    try {
      wake(); // in the click: browsers allow the sound
      desk.messagesChanged();
      const plan = await (await ask('/plan', { item }, r)).json();
      if (cur !== r) return;
      const end = from ? plan.n : plan.first;
      let at = 0, before = null;
      for (let n = from; n < end; n++) {
        const wav = await (await ask('/say', { item, n, play: r.play }, r)).arrayBuffer();
        const buffer = await ctx.decodeAudioData(wav);
        if (cur !== r) return;
        const s = ctx.createBufferSource();
        s.buffer = buffer; s.connect(ctx.destination);
        const ended = new Promise((ok) => { s.onended = ok; });
        at = Math.max(at, ctx.currentTime + 0.03);
        s.start(at); at += buffer.duration + GAP;
        r.src = [...r.src.slice(-1), s];
        await before; before = ended;
        if (cur !== r) return;
      }
      await before;
      if (cur !== r) return;
      cur = null;
      if (end < plan.n) more.set(item, end); else more.delete(item);
      if (!plan.n) desk.toast(desk.t('ui.speak_rien'));
      else if (end === plan.n && plan.cut) desk.toast(desk.t('ui.speak_coupe'));
      desk.messagesChanged();
    } catch (e) {
      if (cur !== r) return; // stopped meanwhile
      stop();
      desk.toast(e.said ? e.message : desk.t('ui.speak_echec'));
    }
  }

  // ---------- announcements ----------
  const VOICE = 'speak-voice', screen = newId(); // VOICE: button, icon and localStorage key
  const can = () => !desk.isPhone() && !MaestroLayout.readonly;
  let level = '0', on = false, told = false, asked = null, late = 0; // told: the server knows this screen; late: timer of the hint
  const LEVELS = ['0', '1', 'all']; // values of localStorage: mute, important, everything
  const nameOf = (v) => desk.t('ui.speak_niveau_' + v);
  function pick(v) { level = LEVELS.includes(v) ? v : '0'; on = level !== '0'; }
  try { pick(localStorage.getItem(VOICE)); } catch (e) { /* private browsing */ }
  function wake() {
    if (!ctx) { ctx = new (window.AudioContext || window.webkitAudioContext)(); ctx.onstatechange = draw; }
    if (ctx.state !== 'running') ctx.resume().catch(() => {});
  }
  const blocked = () => on && can() && ctx?.state !== 'running';
  const meeting = () => !document.hidden && (desk.D?.meetings || []).some((m) => {
    const id = 'mt:' + m.id;
    return (m.state === 'open' || m.state === 'concluding') && desk.objs.has(id) && !desk.wins[id]?.min && desk.isVisible(id);
  });
  const media = () => [...document.querySelectorAll('video, audio')].some((m) => !m.paused && !m.muted);
  const busy = () => desk.micOpen() || !!cur || talk.active || meeting() || media();

  if (typeof MaestroSaid === 'function') MaestroSaid(desk, () => !MaestroLayout.readonly && (desk.isPhone() || on)); // a phone never speaks: it shows
  const reply = MaestroReply(desk); // microphone after a question
  const talk = MaestroTalk(desk, reply, async (path, body) => (await voice(path, body)).whole, () => { if (cur && cur.item === null) stop(); }); // what becomes of the answer
  desk.icon(VOICE, '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path class="sv-on" d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.6 7.6 0 0 1 0 11"/><path class="sv-off" d="M16 9.5l5 5M21 9.5l-5 5"/>');
  desk.button({ id: VOICE, icon: VOICE, label: desk.t('ui.speak_voix'), short: desk.t('ui.speak_voix_court'), end: true, visible: can, click: () => menu(box.hidden) });
  const btn = document.getElementById(VOICE);
  const hint = Object.assign(document.createElement('button'), { type: 'button', className: 'speak-hint', hidden: true, textContent: desk.t('ui.speak_voix_bloquee') });
  hint.addEventListener('click', wake);
  btn.after(hint);
  // Choice of the level, under the button
  const box = Object.assign(document.createElement('div'), { className: 'speak-menu', hidden: true });
  box.setAttribute('role', 'menu');
  box.setAttribute('aria-label', desk.t('ui.speak_voix_menu'));
  box.innerHTML = LEVELS.map((v) => `<button type="button" role="menuitemradio" data-v="${v}"><b>${desk.esc(nameOf(v))}</b><small>${desk.esc(desk.t('ui.speak_niveau_' + v + '_aide'))}</small></button>`).join('');
  if (reply.item) box.append(reply.item);
  hint.after(box);
  btn.setAttribute('aria-haspopup', 'menu');
  function menu(open, back) {
    if (open && cur && cur.item === null) stop(); // the click is first of all "be quiet"
    box.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (open) box.querySelector(`[data-v="${level}"]`).focus({ preventScroll: true });
    else if (back) btn.focus({ preventScroll: true });
  }
  box.addEventListener('click', (e) => { const b = e.target.closest('[data-v]'); if (b) { set(b.dataset.v, true); menu(false, true); } });
  box.addEventListener('keydown', (e) => {
    const all = [...box.children], i = all.indexOf(document.activeElement);
    const to = { ArrowDown: all[(i + 1) % all.length], ArrowUp: all[(i + all.length - 1) % all.length], Home: all[0], End: all[all.length - 1] }[e.key];
    if (to) to.focus({ preventScroll: true });
    else if (e.key === 'Escape') menu(false, true);
    else if (e.key === 'Tab') return menu(false);
    else return;
    e.preventDefault(); e.stopPropagation();
  });
  document.addEventListener('pointerdown', (e) => { if (!box.hidden && !box.contains(e.target) && !btn.contains(e.target)) menu(false); }, { passive: true, capture: true });
  function draw() {
    btn.classList.toggle('on', on);
    btn.dataset.level = level;
    btn.title = on ? desk.t('ui.speak_voix_couper', nameOf(level).toLowerCase()) : desk.t('ui.speak_voix_activer');
    btn.setAttribute('aria-label', btn.title);
    for (const b of box.querySelectorAll('[data-v]')) b.setAttribute('aria-checked', String(b.dataset.v === level));
    clearTimeout(late);
    if (!blocked()) hint.hidden = true;
    else late = setTimeout(() => { hint.hidden = !blocked(); }, 600); // the sound may take a moment to start
  }
  function set(v, click) {
    pick(v);
    if (on) wake(); else if (cur && cur.item === null) stop();
    if (click) {
      try { localStorage.setItem(VOICE, level); } catch (e) { /* this page only */ }
      desk.toast(on ? desk.t('ui.speak_voix_on', nameOf(level).toLowerCase()) : desk.t('ui.speak_voix_off'));
    }
    draw();
  }
  // One sentence computed by the server, said now: {status, spec: header of a question, whole: up to its end, neither cut nor failed}
  async function voice(path, body, answered = () => {}) {
    const r = cur = { item: null, play: newId(), abort: new AbortController(), src: [] }, out = { status: 0, spec: null, whole: false };
    try {
      const a = await fetch(desk.api + path, { method: 'POST', cache: 'no-store', signal: r.abort.signal, headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ ...body, play: r.play }) });
      out.status = a.status;
      answered(a.status);
      if (!a.ok) {
        if (a.status !== 410) console.warn('speak: announcement', a.status);
        return out;
      }
      out.spec = a.headers.get('X-Maestro-Reply');
      const buffer = await ctx.decodeAudioData(await a.arrayBuffer());
      if (cur !== r) return out;
      const s = ctx.createBufferSource();
      s.buffer = buffer; s.connect(ctx.destination);
      r.src = [s];
      await new Promise((ok) => { s.onended = ok; s.start(); });
      if (cur !== r) return out;
      const lag = Math.min(ctx.outputLatency || 0, 0.5); // still in the loudspeaker (Bluetooth)
      if (lag && (out.spec || path === '/talk')) await new Promise((ok) => { setTimeout(ok, lag * 1000); });
      out.whole = cur === r;
    } catch (e) {
      if (cur === r) console.warn('speak: announcement', e);
    } finally {
      if (cur === r) cur = null;
    }
    return out;
  }
  async function announce(id) {
    reply.prepare();
    const a = await voice('/announce', { id, screen }, (status) => { if (status !== 410) desk.poll(); }); // the banner comes with the voice, also when the voice fails
    if (a.status === 410 && asked === id) asked = null; // said elsewhere or put off meanwhile: may be offered again
    if (a.whole && a.spec) talk.start(a.spec); // the microphone opens after a question to answer out loud, never after anything else
  }
  // Each poll tells the server that this screen may speak, since when it is unused, and whether it must wait
  desk.onPoll(({ idle }) => {
    const ok = on && can() && !blocked();
    if (!ok && !told) return {};
    told = ok;
    return { 'X-Maestro-Speak': `${screen};${Math.max(0, idle).toFixed(1)};${ok ? (busy() ? 1 : 0) : '-'}${ok && level === 'all' ? ';all' : ''}` };
  });
  desk.onState((D) => {
    const a = D.speak;
    if (!a || a.screen !== screen || a.id === asked || !on || !can() || blocked() || busy()) return;
    asked = a.id;
    announce(a.id);
  });
  for (const ev of ['pointerdown', 'keydown']) document.addEventListener(ev, () => { if (blocked()) wake(); }, { passive: true, capture: true });
  addEventListener('storage', (e) => { if (e.key === VOICE) set(e.newValue); }); // same choice in the other tabs of this browser
  if (on && can()) wake();
  draw();

  const st = (it) => (cur?.item === it.id ? 'on' : more.has(it.id) ? 'more' : '');
  desk.messageButton({
    id: 'listen',
    icon: (it) => ({ on: 'speak-stop', more: 'speak-more' }[st(it)] || 'speak'),
    label: (it) => ({ on: desk.t('ui.speak_arreter'), more: desk.t('ui.speak_suite') }[st(it)] || desk.t('ui.speak_ecouter')),
    active: (it) => st(it) === 'on',
    click: (it) => (cur?.item === it.id ? stop() : start(it.id)),
  });
  desk.onMic(stop);
  desk.onState((D) => { // message gone from the thread: no button left to stop it
    const ids = new Set((D.chat || []).map((x) => x.id));
    if (cur && cur.item !== null && !ids.has(cur.item)) stop();
    for (const id of more.keys()) if (!ids.has(id)) more.delete(id);
  });
  addEventListener('pagehide', () => {
    talk.cancel(); stop();
    if (told) fetch(desk.api + '/leave', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Maestro': '1' }, body: JSON.stringify({ screen }) }).catch(() => {});
    told = false;
  });
  return { stop, screen, reply, talk, get announcing() { return !!cur && cur.item === null; }, get playing() { return cur?.item || null; }, get ctx() { return ctx; } };
});
