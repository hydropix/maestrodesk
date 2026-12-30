'use strict';
// Module speak (modules/speak/reply.md): the microphone opens after a question to answer out loud, and closes by itself.
// Recording and transcription are those of the dictation (desk.listen, web/static/dictation.js); here: when it may open, whether
// somebody speaks, the sounds and the sign. What becomes of the words: talk.js. Tests: tests/test_speak_reply.py (node).

// Is somebody speaking? One call per reading: (t in ms, level in dB, periodic sound or not) -> '' | 'heard' (once) | 'drop' (nobody) |
// 'done' (end of the sentence). wait, pause: ms. opened(t): called once, when the microphone really gives something; plays the opening
// sound and returns when it is over (ms): nothing counts before, neither a voice nor the wait. left(t): ms before it closes. Heard = 4 readings loud above the background, periodic (voiced) and of uneven level:
// a fan is steady, a click is not periodic.
function MaestroReplyGate({ wait, pause, opened = (t) => t }) {
  const LATE = 600; // ms: longer wait for a word begun at the very end
  const NEED = 4, SPAN = 700, UNEVEN = 3; // readings, within ms, dB between the loudest and the softest
  const ABOVE = 10, LEAST = -55, FAR = 25; // dB: above the background; never below; under the voice heard = somebody else, further away
  let from = null, quiet = null, before = 0, floor = -50, peak = -100, last = 0, heard = false, hits = [];
  const gate = (t, db, voiced) => {
    from ??= before = t;
    const dt = Math.min(t - before, 200) / 1000; before = t;
    if (quiet === null) { // a muted microphone gives zeros
      if (db < -110 && t - from < 1500) return '';
      quiet = opened(t);
    }
    const loud = db > floor + ABOVE && db > LEAST;
    // Background: follows a fall at once and a rise slowly, more slowly under a voice; what goes on without a pause ends up in it
    floor = db < floor ? Math.max(-75, floor + (db - floor) * 0.5) : Math.min(db, floor + (voiced ? 1 : 6) * dt);
    if (heard) peak = Math.max(peak - dt, voiced ? db : -100);
    if (loud && voiced && t >= quiet && (!heard || db > peak - FAR)) hits.push([t, db]);
    hits = hits.filter((h) => t - h[0] <= SPAN);
    const levels = hits.map((h) => h[1]), uneven = Math.max(...levels) - Math.min(...levels) >= UNEVEN;
    if (heard) {
      if (uneven) last = Math.max(last, hits[hits.length - 1][0]);
      return t - last >= pause ? 'done' : '';
    }
    if (hits.length >= NEED && uneven) { heard = true; last = t; peak = Math.max(...levels); return 'heard'; }
    const over = t - quiet - wait;
    return over >= LATE || over >= 0 && !hits.length ? 'drop' : '';
  };
  gate.left = (t) => (heard ? Math.max(0, Math.min(pause, last + pause - t)) : quiet === null ? wait : Math.max(0, Math.min(wait, quiet + wait - t)));
  return gate;
}

// Sounds of the microphone: [Hz, start, length in s] of each note, and its volume. Open: rising, clear; close: falling, lower, softer.
const MAESTRO_REPLY_SOUNDS = {
  open: { gain: 0.24, notes: [[784, 0, 0.11], [1175, 0.11, 0.21]] },
  close: { gain: 0.17, notes: [[523, 0, 0.1], [349, 0.1, 0.18]] },
};
// Oscillators only. Returns the length in s
function maestroReplySound(ctx, name) {
  const { gain, notes } = MAESTRO_REPLY_SOUNDS[name], t0 = ctx.currentTime + 0.01;
  let end = 0;
  if (ctx.state !== 'running') return 0; // never late
  for (const [hz, at, long] of notes) {
    for (const [k, part] of [[1, 1], [2, 0.3], [3, 0.1]]) { // harmonics: heard on small loudspeakers too
      const o = ctx.createOscillator(), g = ctx.createGain(), t = t0 + at;
      o.frequency.value = hz * k;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(gain * part, t + 0.008);
      g.gain.setValueAtTime(gain * part, t + long * 0.4);
      g.gain.exponentialRampToValueAtTime(0.0001, t + long);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + long);
    }
    end = Math.max(end, at + long);
  }
  return end + 0.01;
}

// Periodic sound between 80 and 400 Hz (vowels): best normalised autocorrelation, on the samples brought down to about 8 kHz
function maestroVoiced(buf, rate) {
  const step = Math.max(1, Math.round(rate / 8000)), n = Math.floor(buf.length / step), hz = rate / step, x = new Float32Array(n);
  let mean = 0;
  for (let i = 0; i < n; i++) { let s = 0; for (let j = 0; j < step; j++) s += buf[i * step + j]; x[i] = s / step; mean += x[i] / n; }
  for (let i = 0; i < n; i++) x[i] -= mean;
  for (let lag = Math.floor(hz / 400); lag <= Math.min(Math.ceil(hz / 80), n >> 1); lag++) {
    let ab = 0, aa = 0, bb = 0;
    for (let i = 0; i + lag < n; i++) { ab += x[i] * x[i + lag]; aa += x[i] * x[i]; bb += x[i + lag] * x[i + lag]; }
    if (ab > 0.6 * Math.sqrt(aa * bb) && aa > 0) return true;
  }
  return false;
}

function MaestroReply(desk) {
  const KEY = 'speak-reply', EVERY = 40, TYPING = 8000, ECHO = 100; // ms. TYPING: since the last character typed or pasted; ECHO: of the room, after the opening sound
  const OURS = '#mic,#mic-cancel,.speak-listen'; // what closes the microphone by its own click
  const MUTE = /^(Shift|Control|Alt|AltGraph|Meta|CapsLock|Audio|Media)/; // keys that say nothing about the user
  let on = true, perm = null, typed = -TYPING, cur = null; // cur: listening {ctx: once the microphone is open, heard, ear, timer, close}
  const read = (v) => { on = v !== '0'; };
  try { read(localStorage.getItem(KEY)); } catch (e) { /* private browsing */ }

  // Asked when the announcement starts: known when it ends. Never a request to the user.
  function prepare() {
    if (!on || perm) return;
    try { navigator.permissions.query({ name: 'microphone' }).then((p) => { perm = p; }, () => {}); } catch (e) { /* not known here: stays closed */ }
  }
  const may = () => on && perm?.state === 'granted' && !document.hidden && Date.now() - typed >= TYPING && !document.body.classList.contains('mmap-on');

  // Sign, wherever the console is on the desk: shown once the microphone is really open
  const sign = Object.assign(document.createElement('div'), { className: 'speak-listen', hidden: true });
  sign.setAttribute('role', 'status');
  sign.innerHTML = `<button type="button" title="${desk.esc(desk.t('ui.speak_ecoute_fermer'))}"><span class="sl-i" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/></svg><i></i><i></i><i></i><i></i><i></i></span>`
    + `<span class="sl-t"><b></b><small>${desk.esc(desk.t('ui.speak_ecoute_echap'))}</small></span><span class="sl-n" aria-hidden="true"></span><span class="sl-bar" aria-hidden="true"></span></button>`;
  document.body.append(sign);
  const said = sign.querySelector('b'), hint = sign.querySelector('small'), count = sign.querySelector('.sl-n');
  sign.addEventListener('click', () => drop());
  let told = ''; // sentence of the desk being said, shown with the same sign
  function tell(text) { told = text; show(); }
  function show() {
    sign.hidden = !cur?.ctx && !told;
    sign.classList.toggle('told', !cur?.ctx && !!told);
    hint.textContent = desk.t(cur?.ctx || !told ? 'ui.speak_ecoute_echap' : 'ui.speak_reponse_annuler');
    sign.classList.toggle('heard', !!cur?.heard);
    said.textContent = !cur?.ctx ? told : desk.t(cur.heard ? 'ui.speak_ecoute_voix' : 'ui.speak_ecoute');
  }
  // Time left (seconds until a voice is heard, bar then too: it empties during a silence), and level of the voice
  function gauge(left, all, db) {
    const s = String(Math.max(1, Math.ceil(left / 1000)));
    if (count.textContent !== s) count.textContent = s;
    sign.style.setProperty('--left', (left / all).toFixed(3));
    sign.style.setProperty('--lv', Math.max(0, Math.min(1, (db + 55) / 40)).toFixed(2));
  }
  function drop() { cur?.close.drop(); }

  // wait, pause: ms; said(d): once, when it is over: {text, fixes}, or null (nobody spoke, closed, dictation out of order).
  // false: it may not open now, `said` is not called
  function ask(wait, pause, said) {
    if (!(wait > 0 && pause > 0) || cur || !may()) return false;
    const a = { heard: false, ear: 0, timer: 0, said,
      open(stream, ctx) { if (cur === a) { guard(); listen(a, stream, ctx, wait, pause); } },
      end() { clearInterval(a.ear); clearTimeout(a.timer); a.unplug?.(); if (cur === a) { cur = null; show(); } if (a.ctx) maestroReplySound(a.ctx, 'close'); } };
    const guard = () => { clearTimeout(a.timer); a.timer = setTimeout(() => { if (!a.heard) a.close.drop(); }, wait + 5000); }; // whatever happens to the opening, then to the readings
    a.close = desk.listen(a);
    if (!a.close) return false;
    cur = a;
    guard();
    return true;
  }
  function listen(a, stream, ctx, wait, pause) {
    const src = ctx.createMediaStreamSource(stream), cut = ctx.createBiquadFilter(), an = ctx.createAnalyser();
    cut.type = 'highpass'; cut.frequency.value = 110; an.fftSize = 2048; // rumble and hum of the mains out
    src.connect(cut); cut.connect(an);
    a.unplug = () => { src.disconnect(); cut.disconnect(); };
    const buf = new Float32Array(an.fftSize);
    const gate = MaestroReplyGate({ wait, pause, opened(t) { // delay of the loudspeaker (Bluetooth): as for the announcement
      a.ctx = ctx; show();
      return t + (maestroReplySound(ctx, 'open') + Math.min(ctx.outputLatency || 0, 0.5)) * 1000 + ECHO;
    } });
    a.ear = setInterval(() => { // not requestAnimationFrame: it stops with the tab hidden
      an.getFloatTimeDomainData(buf);
      let s = 0;
      for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
      const t = performance.now(), db = 10 * Math.log10(s / buf.length + 1e-12), say = gate(t, db, maestroVoiced(buf, ctx.sampleRate));
      if (say === 'heard') { a.heard = true; show(); } else if (say === 'drop') a.close.drop(); else if (say === 'done') a.close.finish();
      if (cur === a && a.ctx) gauge(gate.left(t), a.heard ? pause : wait, db);
    }, EVERY);
  }

  // Text written by hand wins, even once a voice was heard (it may be somebody else's)
  addEventListener('input', () => { typed = Date.now(); drop(); }, { passive: true, capture: true });
  addEventListener('keydown', (e) => {
    if (!cur) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); drop(); } else if (!cur.heard && !MUTE.test(e.key)) drop(); // answers by hand
  }, true);
  addEventListener('pointerdown', (e) => { if (cur && !cur.heard && !e.target.closest?.(OURS)) drop(); }, { passive: true, capture: true });
  document.addEventListener('visibilitychange', () => { if (cur && document.hidden) { if (cur.heard) cur.close.finish(); else drop(); } });
  addEventListener('pagehide', drop);

  // Setting, under the levels of the voice; only with the dictation
  const item = Object.assign(document.createElement('button'), { type: 'button', className: 'speak-reply' });
  item.setAttribute('role', 'menuitemcheckbox');
  item.innerHTML = `<b>${desk.esc(desk.t('ui.speak_reponse'))}</b><small>${desk.esc(desk.t('ui.speak_reponse_aide'))}</small>`;
  const draw = () => item.setAttribute('aria-checked', String(on));
  item.addEventListener('click', () => {
    on = !on; draw();
    try { localStorage.setItem(KEY, on ? '1' : '0'); } catch (e) { /* this page only */ }
  });
  addEventListener('storage', (e) => { if (e.key === KEY) { read(e.newValue); draw(); if (!on) drop(); } });
  draw();
  return { ask, prepare, drop, tell, item: desk.active('voice') ? item : null, get listening() { return !!cur; }, get heard() { return !!cur?.heard; } };
}
