'use strict';
// Module speak (modules/speak/reply.md): answer to a spoken question. The microphone (reply.js) gives the words, the server says what
// they mean and what to say next (converse.py), the voice says it, and so on. Nothing leaves before the acknowledgement was heard to
// its end: Esc or a click until then sends nothing.
// voice(path, body): says one sentence of the server, true when it was heard to its end; hush(): cuts it.
function MaestroTalk(desk, reply, voice, hush) {
  let cur = null; // {id, wait, pause, sending: the answer is leaving, too late to cancel}
  function over(t, text) {
    if (cur !== t) return;
    cur = null; reply.tell(''); reply.drop(); hush();
    if (text) desk.toast(desk.t(text));
  }
  const cancel = () => { if (cur && !cur.sending) over(cur, 'ui.speak_reponse_non_envoyee'); };

  // spec: "<wait>;<pause>;<dialogue>", seconds, given by the server with the sound of the question
  function start(spec) {
    const [wait, pause, id] = String(spec).split(';');
    if (cur || !id || !(wait > 0 && pause > 0)) return false;
    const t = cur = { id, wait: wait * 1000, pause: pause * 1000, sending: false };
    return listen(t);
  }
  function listen(t, text) {
    reply.tell('');
    if (reply.ask(t.wait, t.pause, (d) => heard(t, d))) return true;
    over(t, text);
    return false;
  }
  async function heard(t, d) {
    if (cur !== t) return;
    if (!d) return over(t); // nobody spoke, or closed by hand
    if (document.hidden || desk.isPhone()) return over(t, 'ui.speak_reponse_non_envoyee'); // left meanwhile: it could not be cancelled any more
    try { await tell(t, await desk.post(desk.api + '/hear', { talk: t.id, text: d.text, fixes: d.fixes || [] })); } catch (e) { over(t, 'ui.speak_reponse_non_envoyee'); }
  }
  // s: {step, act, lines, text}
  async function tell(t, s) {
    if (cur !== t) return;
    reply.tell(s.text);
    for (let n = 0; n < s.lines; n++) {
      const whole = await voice('/talk', { talk: t.id, step: s.step, n });
      if (cur !== t) return;
      if (!whole) return over(t, 'ui.speak_reponse_non_envoyee');
    }
    if (s.act === 'ask') return listen(t, 'ui.speak_reponse_non_envoyee');
    if (s.act !== 'send') return over(t);
    if (desk.isPhone()) return over(t, 'ui.speak_reponse_non_envoyee');
    t.sending = true;
    let r;
    try { r = await desk.post(desk.api + '/answer', { talk: t.id, step: s.step }); } catch (e) { return over(t, 'ui.speak_reponse_verifier'); }
    desk.poll();
    if (r.sent) return over(t, 'ui.speak_reponse_envoyee');
    return tell(t, r); // refused: the voice says why
  }

  // While the microphone is open, reply.js decides: a click may end the answer
  addEventListener('keydown', (e) => { if (cur && !reply.listening && !cur.sending && e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); cancel(); } }, true);
  addEventListener('pointerdown', () => { if (!reply.listening) cancel(); }, { passive: true, capture: true });
  document.addEventListener('visibilitychange', () => { if (document.hidden && !reply.listening) cancel(); });
  return { start, cancel, get active() { return !!cur; } };
}
