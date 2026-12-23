'use strict';
// Module speak (modules/speak/README.md): "Listen" on each reply of the Producer. The first paragraph, then "Read on".
// One sentence is asked at a time, the next one while the last one received waits for its turn. One reading in the page.
Maestro.modules.define('speak', (desk) => {
  const GAP = 0.12; // s between two sentences
  const more = new Map(); // message -> first sentence of what is left to read
  let ctx = null, cur = null; // cur = {item, play, abort, src: [playing or scheduled]}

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
      ctx ??= new (window.AudioContext || window.webkitAudioContext)(); // in the click: browsers allow the sound
      if (ctx.state !== 'running') ctx.resume().catch(() => {});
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
    if (cur && !ids.has(cur.item)) stop();
    for (const id of more.keys()) if (!ids.has(id)) more.delete(id);
  });
  addEventListener('pagehide', stop);
  return { stop, get playing() { return cur?.item || null; }, get ctx() { return ctx; } };
});
