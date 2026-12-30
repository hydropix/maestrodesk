'use strict';
/* MaestroDesk: dictation (microphone, recording, transcription, review pop-up, visualizer, dictation opened by a module).
   Loaded after desk-dom.js and before app.js, whose names it uses at the call only; app.js calls dictationInit() to add the
   listeners. */

// ---------- dictation ----------
// Mic: the browser records, Parakeet (homelab) transcribes, the text arrives in a pop-up:
// Validate (sent as is, prefixed "[voice]": Maestro corrects listening errors), Edit
// (in the input field) or Reject. Without a dictation service: the conversation opens on
// claude.ai / the Claude app.
const sendBtn = $('#send'), mic = $('#mic'), micCancel = $('#mic-cancel'), field = $('#field'), viz = $('#mic-viz');
const DICTATE_MAX_MS = 180000;
let rec = null; // recording in progress
let dictDirect = false; // transcription in progress of a dictation stopped by Send (send without pop-up)
let dictPrefix = ''; // "[voice]" as long as the field contains dictated text (cleared on send or if the field is emptied)
let hearing = null; // dictation opened by a module (listen): {heard: a voice was heard, off: closed, …}
let dictFixes = []; // replacements of the field's dictations ([{de, vers}], /api/dictate), cleared with dictPrefix
// Dictation target: the console (Maestro) or a [data-dict] field (meeting, TO DECIDE, task, aside, meeting
// form: docs/modules.md#shipped-modules). Same mic, same pop-up, same corrections; only sending changes (target's send:
// send(text, fixes, prefix, direct)). One dictation at a time.
const consoleTarget = {
  name: i18n.t('html.producer'), to: i18n.t('ui.au_producer'), msg: msgEl, mic, micCancel, field, viz, sendBtn,
  get prefix() { return dictPrefix; }, set prefix(v) { dictPrefix = v; },
  get fixes() { return dictFixes; }, set fixes(v) { dictFixes = v; },
  send: (text, fixes, prefix) => send(prefix + text, true, fixes),
  give: (text) => (isPhone() ? queueMicrotask(() => { dpOpen(); dpFill(text, dictPrefix || '[voice] ', dictFixes); dictPrefix = ''; dictFixes = []; }) : giveBack(text)),
  edited: () => keepComposerVisible(),
};
let CX = consoleTarget;
// Target of a [data-dict] field: text put back in the field then sent by the form (requestSubmit: its handler
// reads the field and adds dictPrefixOf); fill without direct send: text left in the field (form to finish).
const dictTargets = new WeakMap();
function dictTarget(f) {
  let t = dictTargets.get(f);
  if (t) return t;
  const k = DICT_KINDS[f.dataset.dict] || {}, msg = f.querySelector('input,textarea'), form = f.closest('form');
  t = {
    name: k.name || '', to: k.to || '', micTitle: k.micTitle, okTitle: k.okTitle, fill: !!k.fill, msg, field: f, mic: f.querySelector('.mic'), micCancel: f.querySelector('.mic-cancel'),
    viz: f.querySelector('.mic-viz'), sendBtn: form?.querySelector('button:not([type=button])') || null, prefix: '', fixes: [],
    send: async (text, fixes, prefix, direct) => {
      if (!msg.isConnected) { toast(i18n.t('ui.dictee_perdue_le_champ_a_ete')); return true; }
      msg.value = text; t.prefix = prefix; t.fixes = fixes; if (k.grow) autosize(msg);
      if (k.fill && !direct) { msg.focus({ preventScroll: true }); msg.setSelectionRange(text.length, text.length); return true; }
      form.requestSubmit(); return true;
    },
    give: (text) => { const cur = msg.value.trim(); msg.value = cur && cur !== text.trim() ? text.trim() + (msg.tagName === 'TEXTAREA' ? '\n' : ' ') + cur : text; if (k.grow) autosize(msg); },
    edited: () => {},
  };
  dictTargets.set(f, t);
  return t;
}
// Prefix to put before the text of field el ("[voice]" if the field contains dictated text) and its corrections;
// dictClear: after a successful send
const dictPrefixOf = (el) => dictTargets.get(el?.closest('[data-dict]')) || { prefix: '', fixes: [] };
function dictClear(el) { const t = dictTargets.get(el?.closest('[data-dict]')); if (t) { t.prefix = ''; t.fixes = []; } }
// Window or form closed (el removed) during a dictation of one of its fields: recording cancelled
function dictLeave(el) {
  if (!dictReady || !el || CX === consoleTarget || !el.contains(CX.field)) return;
  if (rec && CX === rec.target) { rec.cancelled = true; rec.recorder.stop(); }
  if (dpEl.hidden && !dictDirect) CX = consoleTarget;
}
// A dictation in this container (listening, transcription or pop-up open): do not rewrite it (innerHTML)
const dictBusyIn = (el) => dictReady && CX !== consoleTarget && !!el && el.contains(CX.field) && (!!rec || dictDirect || !dpEl.hidden);
// Send (button or Enter) while a field is listening: stops the mic and sends without pop-up (dictateDirect).
// Click and Enter taken before form validation (a still-empty "required" field would block submit).
function dictDirectStop(e, form) {
  const t = CX;
  if (t === consoleTarget || !(rec || dictDirect) || !form?.contains(t.field)) return;
  e.preventDefault(); e.stopImmediatePropagation();
  if (rec) { audioCtx(); rec.direct = true; rec.recorder.stop(); }
}
var dictReady = true; // CX, rec, dpEl readable (dictLeave / dictBusyIn may be called at restoration)
function micState(st, title) {
  setTimeout(renderSugg); // no suggestion during a dictation
  const c = CX, b = c.sendBtn;
  c.mic.dataset.state = st; c.micCancel.hidden = c.viz.hidden = st !== 'rec';
  if (st === 'rec') c.field.dataset.rec = '1'; else delete c.field.dataset.rec;
  c.mic.title = title || (st === 'rec' ? i18n.t('ui.terminer_le_texte_saffiche_pour_validati') : c.micTitle || i18n.t('ui.dicter_ze', c.to));
  const l = c.mic.querySelector('.mic-l'); // phone (audio only): label of the big button
  if (l) l.textContent = { idle: i18n.t('ui.parler_ze', c.to), opening: i18n.t('ui.ouverture_du_micro'), rec: i18n.t('ui.terminer'), busy: i18n.t('ui.transcription') }[st] || i18n.t('ui.parler_ze', c.to);
  if (c === consoleTarget) micHint(st === 'rec');
  if (!b) return;
  // While listening, the send button sends without rereading: red ring and bubble; original title restored afterwards
  if (st === 'rec' && !hearing) { b.dataset.rec = '1'; if (b.dataset.t0 == null) b.dataset.t0 = b.title; b.title = i18n.t('ui.envoyer_sans_relire_la_dictee_part'); }
  else { delete b.dataset.rec; if (b.dataset.t0 != null) { b.title = b.dataset.t0; delete b.dataset.t0; } }
}
// Phone, open mic: "Listening" + duration between Cancel and Finish (CSS under html.phone only);
// the text fades while a voice is heard (micVoice), "No sound picked up" if the level stays flat
const mhEl = $('#mic-hint');
let mhTimer = 0, mhT0 = 0;
function micHint(on) {
  clearInterval(mhTimer); mhEl.hidden = !on; mhEl.classList.remove('voice');
  if (!on) return;
  mhT0 = Date.now();
  const tick = () => { const s = Math.floor((Date.now() - mhT0) / 1000); mhEl.lastElementChild.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
  tick(); mhTimer = setInterval(tick, 500);
  mhEl.style.setProperty('--mh-r', mic.offsetWidth ? mic.offsetWidth + 14 + 'px' : '');
}
function micVoice(lvl, flat) {
  if (mhEl.hidden) return;
  const v = mhEl.classList.contains('voice');
  if (!v && lvl > 0.6 && !flat) mhEl.classList.add('voice'); else if (v && (lvl < 0.45 || flat)) mhEl.classList.remove('voice');
  const t = flat ? i18n.t('ui.aucun_son_capte') : i18n.t('ui.je_tecoute');
  if (mhEl.firstElementChild.textContent !== t) mhEl.firstElementChild.textContent = t;
}
// Recording (webm/opus, mp4/aac...) → 16-bit mono 16 kHz PCM, what Parakeet expects
async function toPcm16k(blob) {
  const ctx = new AudioContext();
  let audio;
  try { audio = await ctx.decodeAudioData(await blob.arrayBuffer()); } finally { ctx.close(); }
  const off = new OfflineAudioContext(1, Math.ceil(audio.duration * 16000), 16000);
  const src = off.createBufferSource(); src.buffer = audio; src.connect(off.destination); src.start();
  const x = (await off.startRendering()).getChannelData(0);
  const pcm = new Int16Array(x.length);
  for (let i = 0; i < x.length; i++) pcm[i] = Math.max(-1, Math.min(1, x[i])) * 32767;
  return pcm.buffer;
}
async function dictate(blob) {
  micState('busy', i18n.t('ui.transcription'));
  const job = dpOpen(); // pop-up right away ("Transcription…"), Validate active when the text arrives
  try {
    const r = await fetch('/api/m/voice/dictate', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1' }, body: await toPcm16k(blob) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.error || i18n.t('ui.erreur_ze', r.status)), { status: r.status });
    if (job !== dp.job) return; // rejected during transcription
    // {said}: the text as received, carried with the fixes up to /api/send, where the Director's retouches are learnt (voice module, dictee.learn)
    dpFill(d.text, d.message.slice(0, d.message.length - d.text.length) || '[voice] ', (d.fixes || []).concat(d.text ? [{ said: d.text }] : []));
    beep('send');
  } catch (e) {
    if (job !== dp.job) return;
    dpClose(); beep('cancel');
    // Phone: service down (unreachable or 5xx) → message in the bar, touched = retry
    if (isPhone() && CX === consoleTarget && (!e.status || e.status >= 500)) { voiceErr = i18n.t('ui.dictee_en_panne_touche_ici_pour', e.message); renderVoice(); }
    else toast(i18n.t('ui.dictee_msg_ze', e.message));
  } finally { micState('idle'); }
}
// Dictation opened by a module (listen): the text goes to it, neither to the review nor to the field
async function dictateFor(a, blob) {
  micState('busy', i18n.t('ui.transcription'));
  let d = null; // null: the service failed
  try {
    const r = await fetch('/api/m/voice/dictate', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1' }, body: await toPcm16k(blob) });
    d = await r.json().catch(() => ({}));
    if (r.status === 422) d = { text: '' }; // no word heard
    else if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_ze', r.status));
  } catch (e) { d = null; toast(i18n.t('ui.dictee_msg_ze', e.message)); }
  finally { micState('idle'); }
  a.said(d);
}
// Stop by Send: no pop-up; text already typed + transcription, prefixed "[voice]", sent
// as is (like Validate). Empty transcription or service failure: nothing is sent, toast.
async function dictateDirect(blob) {
  micState('busy', i18n.t('ui.transcription_envoi_direct'));
  dictDirect = true;
  try {
    const r = await fetch('/api/m/voice/dictate', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Maestro': '1' }, body: await toPcm16k(blob) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_ze', r.status));
    const said = (d.text || '').trim();
    if (!said) throw new Error(i18n.t('ui.rien_na_ete_compris_rien_nest'));
    const prefix = d.message.slice(0, d.message.length - d.text.length) || '[voice] ';
    const c = CX, typed = c.msg.value.trim(), text = [typed, said].filter(Boolean).join(' ');
    // {said}: kept with the sent text in the voice module's private journal, even without retouch (dictee.learn)
    const fixes = (c.prefix ? c.fixes : []).concat(d.fixes || [], [{ said: d.text }]);
    beep('send');
    c.msg.value = ''; c.prefix = ''; c.fixes = []; autosize(c.msg);
    dictDirect = false;
    if (!(await c.send(text, fixes, prefix, true))) { c.give(text); c.prefix = prefix; c.fixes = fixes; } // real failure: nothing was sent
  } catch (e) { beep('cancel'); toast(i18n.t('ui.dictee_non_envoyee_ze', e.message)); }
  finally { dictDirect = false; micState('idle'); }
}

// Review pop-up: centred modal, dictated text editable in place (#dp-in), Send (#dp-ok), "To the input box"
// (#dp-edit, PC and fields: text put in the field without sending), Reject. PC: Enter = Send, Shift+Enter = new
// line; phone (touch keyboard): Enter = new line, only the button sends. Esc = Reject (edited text: a 2nd Esc within
// 3 s). Size adjustable on PC (grip, Enlarge button), kept in DP_SIZE_LS.
const dpEl = $('#dict-pop'), dpBox = $('#dp-box'), dpIn = $('#dp-in'), dpTyped = $('#dp-typed'), dpWait = $('#dp-wait');
const dpOk = $('#dp-ok'), dpLed = $('#dp-led'), dpKeys = $('#dp-keys'), dpBig = $('#dp-big'), dpGrip = $('#dp-grip');
const dp = { job: 0, text: '', prefix: '', fixes: [], esc: 0 };
const dpEditBtn = $('#dp-edit');
const DP_KEYS = dpKeys.textContent, DP_SIZE_LS = 'maestro-dict-pop-size', DP_MIN = [380, 240], DP_TA_MAX = 360;
const dpSaid = () => (dpIn.hidden ? '' : dpIn.value).trim(); // dictated text as edited in the pop-up
const dpDirty = () => !dpIn.hidden && dpIn.value.trim() !== dp.text.trim();
const dpTouchKb = () => isPhone() && touchKb.matches;
function dpSync() { // Send greyed out when there is nothing to send; text area height follows the text (normal size)
  if (!dpIn.hidden) dpOk.disabled = !dpSaid() && !dpTyped.textContent.trim();
  if (!dpBox.classList.contains('sized')) {
    dpIn.style.height = 'auto';
    const max = Math.max(96, Math.min(innerHeight / uiK() * 0.46, DP_TA_MAX));
    dpIn.style.height = Math.min(dpIn.scrollHeight + 2, max) + 'px';
  } else dpIn.style.height = '';
  if (dp.esc) { dp.esc = 0; dpKeys.textContent = DP_KEYS; dpKeys.classList.remove('warn'); }
}
// Size: null = normal; {w, h} in unzoomed px (--ui-k), bounded by the browser window
function dpSizeGet() { try { const v = JSON.parse(localStorage.getItem(DP_SIZE_LS) || 'null'); return v && v.w > 0 && v.h > 0 ? v : null; } catch (e) { return null; } }
function dpClamp(w, h) {
  const k = uiK(), W = innerWidth / k - 32, H = innerHeight / k - 40;
  return { w: Math.round(Math.max(Math.min(DP_MIN[0], W), Math.min(w, W))), h: Math.round(Math.max(Math.min(DP_MIN[1], H), Math.min(h, H))) };
}
function dpSizeApply(sz = dpSizeGet()) {
  const on = !!sz && !isPhone(), big = on && sz.big;
  dpBox.classList.toggle('sized', on);
  if (on) { const c = dpClamp(sz.w, sz.h); dpBox.style.width = c.w + 'px'; dpBox.style.height = c.h + 'px'; }
  else { dpBox.style.width = ''; dpBox.style.height = ''; }
  dpBig.setAttribute('aria-pressed', String(!!big));
  dpBig.title = big ? i18n.t('ui.taille_normale') : i18n.t('ui.agrandir_la_fenetre'); dpBig.setAttribute('aria-label', dpBig.title);
  dpSync();
}
function dpSizeSet(sz) { try { if (sz) localStorage.setItem(DP_SIZE_LS, JSON.stringify(sz)); else localStorage.removeItem(DP_SIZE_LS); } catch (e) { /* full */ } dpSizeApply(sz); }
function dpOpen() {
  dp.job++; dp.text = ''; dp.esc = 0; dpEditBtn.disabled = false;
  dpOk.disabled = true; dpLed.className = 'led on';
  dpTyped.hidden = true; dpTyped.textContent = ''; dpIn.hidden = true; dpIn.value = ''; dpWait.textContent = i18n.t('ui.transcription'); dpWait.hidden = false;
  dpEditBtn.hidden = isPhone() && CX === consoleTarget; // phone: no input box, the text is edited here
  dpOk.textContent = CX.fill ? i18n.t('ui.valider') : i18n.t('ui.envoyer');
  dpKeys.textContent = DP_KEYS; dpKeys.classList.remove('warn');
  dpEl.hidden = false; dpSizeApply(); setTimeout(renderSugg);
  return dp.job;
}
function dpFill(text, prefix, fixes) {
  dp.text = text; dp.prefix = prefix; dp.fixes = Array.isArray(fixes) ? fixes : [];
  const typed = CX.msg.value.trim();
  dpOk.title = CX.okTitle || i18n.t('ui.envoyer_ok_ze', CX.to);
  dpTyped.textContent = typed; dpTyped.hidden = !typed;
  dpWait.hidden = true; dpIn.hidden = false; dpIn.value = text;
  dpLed.className = 'led led-t';
  dpSync();
  if (dpTouchKb()) dpOk.focus({ preventScroll: true }); // phone: no keyboard over the pop-up; touch the text to edit it
  else { dpIn.focus({ preventScroll: true }); dpIn.setSelectionRange(dpIn.value.length, dpIn.value.length); dpIn.scrollTop = dpIn.scrollHeight; }
}
function dpClose() { dp.job++; dp.esc = 0; dpEditBtn.disabled = false; dpEl.hidden = true; dpIn.blur(); setTimeout(renderSugg); }
async function dpValidate() {
  if (dpOk.disabled || dpEl.hidden || dpIn.hidden) return;
  const said = dpSaid(), c = CX, typed = c.msg.value.trim(), text = [typed, said].filter(Boolean).join(' '), prefix = dp.prefix;
  if (!text) return;
  const fixes = (c.prefix ? c.fixes : []).concat(dp.fixes);
  dpClose(); c.msg.value = ''; c.prefix = ''; c.fixes = []; autosize(c.msg);
  if (!(await c.send(text, fixes, prefix)) && text) { c.give(text); c.prefix = prefix; c.fixes = fixes; } // real failure only: nothing was sent
}
function dpEdit() { // "To the input box": text (edited or not) appended to the field, cursor at the end, nothing is sent
  if (dpEl.hidden || dpIn.hidden || dpEditBtn.hidden) return;
  const said = dpSaid();
  dpClose();
  const c = CX, el = c.msg, cur = el.value;
  if (!said) return;
  el.value = cur.trim() ? cur.replace(/\s*$/, ' ') + said : said;
  c.fixes = (c.prefix ? c.fixes : []).concat(dp.fixes);
  c.prefix = dp.prefix;
  autosize(el); el.focus({ preventScroll: true });
  el.setSelectionRange(el.value.length, el.value.length); el.scrollTop = el.scrollHeight;
  c.edited();
}
function dpReject() { if (dpEl.hidden) return; dpClose(); audioCtx(); beep('cancel'); }

// Audio feedback and visualizer: a single AudioContext, created / resumed in the click (iOS only allows
// sound following a gesture). Synthesized sounds, moderate volume.
let actx = null;
function audioCtx() {
  if (!actx) { try { actx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return null; } }
  if (actx.state !== 'running') actx.resume().catch(() => {});
  return actx;
}
// start: two rising notes (mic ready); send: three higher notes (text ready); cancel: low note
const BEEPS = { start: [[660, 0], [990, 0.09]], send: [[880, 0], [1320, 0.08], [1760, 0.16]], cancel: [[392, 0], [294, 0.1]] };
function beep(kind) {
  const c = actx;
  if (!c) return;
  const t0 = c.currentTime + 0.01;
  for (const [f, dt] of BEEPS[kind]) {
    const o = c.createOscillator(), g = c.createGain();
    o.type = 'sine'; o.frequency.value = f;
    g.gain.setValueAtTime(0.0001, t0 + dt);
    g.gain.exponentialRampToValueAtTime(0.07, t0 + dt + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dt + 0.11);
    o.connect(g).connect(c.destination); o.start(t0 + dt); o.stop(t0 + dt + 0.12);
  }
}

// "Graphite" visualizer (Canvas 2D) (mockup B, 2026-12-09): translucent Gaussian bells (gradient fill +
// thin outline) in the theme slate (--viz-*), which add up ("lighter") in dark theme. The 26 log bands
// of the analyser (unchanged) are grouped into VIZ_NB background bells (low ones near the centre, alternating left / right);
// the live bell = the voice (bands 0..VIZ_VOICE−1 ≈ 90–900 Hz), the lightest; triangles on the 3 highest peaks.
// Per frame: (NB + 1) × (1 fill + 1 outline), 1 halo, ≤ 4 triangles; no blur or filter; gradients redone on
// resize / every 30 frames (theme), colours re-read at the same pace.
const VIZ_N = 26; // bandes de l'analyseur
const VIZ_VOICE = 14; // bandes 0..13 ≈ 90–900 Hz
const VIZ_FADE = 0.25; // faded bottom: share of the drawing height (base − top) where the drawing goes from opaque to transparent
const VIZ_NB = 8, VIZ_NBS = 6; // background bells: PC console / reduced field and phone
function vizBell(ctx, x, sig, amp, base, H) {
  ctx.beginPath(); ctx.moveTo(x - 3 * sig, base);
  for (let k = -11; k <= 11; k++) { const dx = k / 11 * 3 * sig; ctx.lineTo(x + dx, base - amp * H * Math.exp(-(dx * dx) / (2 * sig * sig))); }
}
function vizDraw(ctx, bands, lvl, flat, t) {
  const viz = CX.viz;
  const dpr = Math.min(2, devicePixelRatio || 1), w = viz.clientWidth, h = viz.clientHeight;
  if (!w || !h) return;
  let K = viz._k;
  if (!K || K.w !== w || K.h !== h || ++K.n >= 30) {
    if (viz.width !== Math.round(w * dpr) || viz.height !== Math.round(h * dpr)) { viz.width = Math.round(w * dpr); viz.height = Math.round(h * dpr); }
    const cs = getComputedStyle(viz), rgb = (v) => cs.getPropertyValue(v).trim().split(/\s+/).map(Number);
    const add = cs.getPropertyValue('--viz-add').trim() === '1', cancel = CX.micCancel, mic = CX.mic;
    // Free zone: between Cancel (left) and the mic (right)
    let left = cancel && !cancel.hidden ? cancel.offsetLeft + cancel.offsetWidth + 8 : 0, right = mic ? mic.offsetLeft - 8 : w;
    if (right - left < 80) { left = 0; right = w; }
    const small = h < 56, phone = isPhone(), top = small ? 7 : phone ? 8 : 16, base = h - (small ? 3 : 4);
    const B = rgb('--viz-b'), BL = rgb('--viz-bl'), H = rgb('--viz-h'), HL = rgb('--viz-hl');
    const c = (v, a) => `rgba(${v[0]},${v[1]},${v[2]},${a})`, fa = add ? 0.27 : 0.16, la = 0.75, hfa = add ? 0.42 : 0.38;
    const gB = ctx.createLinearGradient(0, top, 0, base), gH = ctx.createLinearGradient(0, top, 0, base);
    gB.addColorStop(0, c(B, fa)); gB.addColorStop(1, c(B, 0.02)); gH.addColorStop(0, c(H, hfa)); gH.addColorStop(1, c(H, 0.03));
    const fz = VIZ_FADE * (base - top), gF = ctx.createLinearGradient(0, base - fz, 0, base); // faded bottom: opaque at the top of the band, erased at the base
    gF.addColorStop(0, 'rgba(0,0,0,0)'); gF.addColorStop(1, 'rgba(0,0,0,1)');
    K = viz._k = { w, h, n: 0, add, left, right, span: right - left, nb: small || phone ? VIZ_NBS : VIZ_NB, top, base, gB, gH, B, BL, H, HL, c, la, gF, fz };
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
  const { nb, top, base, span, c } = K, Hh = base - top, cx = K.left + span / 2, nSide = Math.ceil(nb / 2), sig0 = span / 14;
  ctx.globalAlpha = flat ? 0.5 : 1; ctx.lineJoin = 'round';
  ctx.globalCompositeOperation = K.add ? 'lighter' : 'source-over';
  const amps = [], pos = [];
  for (let i = 0; i < nb; i++) {
    let m = 0; for (let b = Math.floor(i * VIZ_N / nb); b < Math.floor((i + 1) * VIZ_N / nb); b++) m = Math.max(m, bands[b]);
    amps.push(m);
    pos.push(cx + (i % 2 ? 1 : -1) * ((Math.floor(i / 2) + 1) / (nSide + 0.35)) * span / 2 * (1 + (i % 3 - 1) * 0.05));
  }
  // background bells, from weakest to strongest
  const order = amps.map((_, i) => i).sort((a, b) => amps[a] - amps[b]), peaks = [];
  for (const i of order) {
    const breath = 0.5 + 0.5 * Math.sin(t / 420 - i * 0.9), a = Math.max(amps[i], 0.035 + 0.035 * breath);
    const x = pos[i] + Math.sin(t / 900 + i) * 3;
    vizBell(ctx, x, sig0 * (0.75 + 0.45 * a), a, base, Hh);
    ctx.fillStyle = K.gB; ctx.fill();
    ctx.strokeStyle = c(K.BL, K.la * (0.45 + 0.55 * Math.min(1, a * 2))); ctx.lineWidth = 1.1; ctx.stroke();
    peaks.push([x, a]);
  }
  // voice bell (the lightest) + halo (same path, wide stroke, low alpha)
  let va = 0; for (let b = 0; b < VIZ_VOICE; b++) va = Math.max(va, bands[b]);
  va = Math.max(va, 0.05);
  const vs = sig0 * (0.9 + 0.5 * va), hot = !flat, quiet = va < 0.08;
  if (hot && !quiet) { vizBell(ctx, cx, vs, va, base, Hh); ctx.strokeStyle = c(K.HL, 0.1 + 0.12 * lvl); ctx.lineWidth = 7; ctx.stroke(); }
  vizBell(ctx, cx, vs, va, base, Hh);
  ctx.fillStyle = hot ? K.gH : K.gB; ctx.fill();
  ctx.strokeStyle = c(hot ? K.HL : K.BL, quiet ? 0.55 : 1); ctx.lineWidth = 1.5; ctx.stroke();
  ctx.globalCompositeOperation = 'source-over';
  // faded bottom: erases strokes and fills increasingly toward the base (triangles, drawn afterwards, stay intact)
  ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = K.gF; ctx.fillRect(0, base - K.fz, w, h - base + K.fz);
  ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = flat ? 0.5 : 1;
  // marker triangles above the voice and the 3 highest peaks (> 0.25)
  if (!flat && !quiet) {
    const small = h < 56, ts = small ? 2.6 : 3.6, gap = small ? 3 : 5;
    const tri = (x, a, col) => { const y = base - Math.min(1, a + 0.12) * Hh - gap; ctx.beginPath(); ctx.moveTo(x - ts, y - ts * 1.1); ctx.lineTo(x + ts, y - ts * 1.1); ctx.lineTo(x, y); ctx.closePath(); ctx.fillStyle = col; ctx.fill(); };
    tri(cx, va, c(K.HL, 0.95));
    peaks.sort((a, b) => b[1] - a[1]).slice(0, 3).filter((p) => p[1] > 0.25).forEach((p) => tri(p[0], p[1], c(K.BL, 0.85)));
  }
  ctx.globalAlpha = 1;
}

// Level: smoothed RMS (fast attack, slow release) → visualizer; start beep at the first
// non-zero sample (stream really open); "no sound" if flat for more than 3 s.
const FLAT_RMS = 0.003, FLAT_MS = 3000, READY_MS = 1500;
function vuMeter(r, stream) {
  const c = actx;
  if (!c) { micState('rec'); return; }
  const src = c.createMediaStreamSource(stream), an = c.createAnalyser();
  an.fftSize = 1024; an.smoothingTimeConstant = 0.6; src.connect(an);
  const buf = new Float32Array(an.fftSize), freq = new Float32Array(an.frequencyBinCount), t0 = performance.now();
  const mic = CX.mic, viz = CX.viz;
  const hz = c.sampleRate / an.fftSize, bands = new Float32Array(VIZ_N), ctx = viz.getContext('2d');
  // Log-scale bands from 90 Hz to 6 kHz (the voice)
  const edges = Array.from({ length: VIZ_N + 1 }, (_, i) => Math.max(1, Math.round(90 * (6000 / 90) ** (i / VIZ_N) / hz)));
  let lvl = 0, ready = false, flatSince = t0, warned = false;
  viz._k = null; // geometry and colors re-read at the first draw
  r.stopMeter = () => { cancelAnimationFrame(r.raf); src.disconnect(); delete mic.dataset.flat; };
  const tick = () => {
    if (!mic.isConnected) { r.cancelled = true; r.recorder.stop(); return; } // field closed while listening
    an.getFloatTimeDomainData(buf);
    let s = 0, any = false;
    for (let i = 0; i < buf.length; i++) { s += buf[i] * buf[i]; if (buf[i]) any = true; }
    const rms = Math.sqrt(s / buf.length), now = performance.now();
    if (!ready && (any || now - t0 > READY_MS)) { ready = true; flatSince = now; if (!r.auto) beep('start'); micState('rec'); }
    const target = Math.max(0, Math.min(1, (20 * Math.log10(rms + 1e-9) + 60) / 50));
    lvl += (target - lvl) * (target > lvl ? 0.5 : 0.12);
    an.getFloatFrequencyData(freq);
    for (let b = 0; b < VIZ_N; b++) {
      let m = -140;
      for (let k = edges[b]; k <= Math.max(edges[b], edges[b + 1] - 1); k++) m = Math.max(m, freq[k]);
      // −95…−35 dB → 0..1, weighted by the overall volume so the whole follows the intensity
      const v = Math.max(0, Math.min(1, (m + 95) / 60)) ** 1.4 * (0.35 + 0.65 * lvl);
      bands[b] += (v - bands[b]) * (v > bands[b] ? 0.55 : 0.14);
    }
    if (rms > FLAT_RMS) { flatSince = now; if (mic.dataset.flat) { delete mic.dataset.flat; mic.title = i18n.t('ui.terminer_le_texte_saffiche_pour_validati'); } }
    else if (ready && !r.auto && now - flatSince > FLAT_MS && !mic.dataset.flat) {
      mic.dataset.flat = '1'; mic.title = i18n.t('ui.aucun_son_capte_verifier_le_micro');
      if (!warned) { warned = true; toast(i18n.t('ui.dictee_aucun_son_capte_depuis_3')); }
    }
    if (!viz.hidden) vizDraw(ctx, bands, lvl, !!mic.dataset.flat, now);
    if (CX === consoleTarget) micVoice(lvl, !!mic.dataset.flat);
    r.raf = requestAnimationFrame(tick);
  };
  r.raf = requestAnimationFrame(tick);
}

// Microphone opening or recording
const micOpen = () => !!rec || CX?.mic?.dataset.state === 'opening';
async function startRec(auto = null) { // auto: listen()
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast(i18n.t('ui.micro_indisponible_ici_ouvrir_le_bureau', httpsHost()));
  micState('opening', i18n.t('ui.ouverture_du_micro'));
  for (const fn of MOD.mic) { try { fn(); } catch (e) { console.error('modules', e); } } // sounds of the modules cut first
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (e) {
    if (auto) return listenDrop(auto);
    micState('idle');
    if (isPhone() && CX === consoleTarget) { voiceErr = e.name === 'NotAllowedError' ? i18n.t('ui.micro_refuse_par_le_navigateur_autorise') : i18n.t('ui.micro_inutilisable_touche_ici_pour_reess', e.message); return renderVoice(); }
    return toast(i18n.t('ui.micro_refuse_ze', e.message));
  }
  if (auto) { // closed while the microphone was opening, or no way to hear a voice
    await Promise.race([actx.resume(), new Promise((ok) => setTimeout(ok, 300))]).catch(() => {});
    if (auto.off || actx.state !== 'running') { stream.getTracks().forEach((t) => t.stop()); return listenDrop(auto); }
  }
  voiceErr = '';
  const r = rec = { recorder: new MediaRecorder(stream), chunks: [], cancelled: false, stopMeter: () => {}, target: CX, auto };
  r.close = () => { r.closed = true; clearTimeout(r.timer); r.stopMeter(); stream.getTracks().forEach((t) => t.stop()); rec = null; if (auto) listenEnd(auto); };
  r.recorder.ondataavailable = (e) => { if (e.data.size) r.chunks.push(e.data); };
  r.recorder.onstop = () => {
    if (r.closed) return; // listenDrop
    r.close();
    if (r.cancelled || !r.chunks.length || (auto && !auto.heard)) { micState('idle'); auto?.said(null); return; }
    const blob = new Blob(r.chunks, { type: r.recorder.mimeType });
    if (auto) dictateFor(auto, blob); else (r.direct ? dictateDirect : dictate)(blob);
  };
  r.timer = setTimeout(() => r.recorder.stop(), DICTATE_MAX_MS);
  r.recorder.start();
  vuMeter(r, stream); // switches to "rec" (and beeps, unless opened by listen) when sound actually arrives
  auto?.open(stream, actx);
}
// Dictation of the console opened by a module without a click (desk.listen; module speak, after a spoken question): same recording,
// no review, no sound: the module has its own. a: {open(stream, ctx): microphone open, end(): closed, heard: set by the module once somebody speaks; before that
// nothing is transcribed; said(d): once, after end: {text, fixes}, text '' when no word was understood, null: closed or failed}. Returns {drop(), finish()}, or null: not now (dictation, transcription or review in progress…). Never a message.
function listen(a) {
  if (hearing || isPhone() || !modActive('voice') || !D?.voice || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return null;
  if (micOpen() || CX.mic.dataset.state === 'busy' || mic.dataset.state !== 'idle' || !dpEl.hidden || dictDirect || document.hidden || !audioCtx()) return null;
  hearing = a; CX = consoleTarget;
  startRec(a);
  return { drop: () => listenDrop(a), finish: () => { if (rec?.auto === a) rec.recorder.stop(); } };
}
function listenEnd(a) { a.off = true; if (hearing === a) { hearing = null; a.end(); } }
// Closed at once, before the recorder says so: nothing transcribed nor written, and Send just after sends the text typed
function listenDrop(a) {
  if (a.off) return;
  if (rec?.auto === a) { rec.cancelled = true; rec.recorder.stop(); rec.close(); } else listenEnd(a);
  micState('idle');
  a.said(null);
}
// Click on a mic (console or meeting): starts a dictation for that target, or ends the one in progress
function micClick(target) {
  if (hearing && !hearing.heard && target === consoleTarget) return listenDrop(hearing);
  if (!modActive('voice') || !D?.voice) { if (target === consoleTarget && D?.rc_url) window.open(D.rc_url, '_blank', 'noopener'); else if (target !== consoleTarget) toast(i18n.t('ui.dictee_indisponible_service_de_dictee_ar')); return; }
  audioCtx(); // inside the gesture: unlocks audio (iOS)
  if (rec) { if (CX === target && target.mic.dataset.state === 'rec') rec.recorder.stop(); else if (CX !== target) toast(i18n.t('ui.une_dictee_est_deja_en_cours')); }
  else if (target.mic.dataset.state === 'idle' && dpEl.hidden && !dictDirect) { CX = target; startRec(); }
}
// Phone, audio only: if dictation cannot work, a clear message in the bar in place of the button
const voiceMsg = $('#voice-msg');
let voiceErr = ''; // mic denied or dictation down on this phone (message; tap = retry)
function renderVoice() {
  const phone = isPhone();
  let msg = '', link = '';
  if (phone && D && modActive('voice')) { // without the voice module the phone opens on the keyboard (modSetList)
    if (!D.voice) { msg = i18n.t('ui.dictee_indisponible_le_service_de_dictee'); if (D.rc_url) link = `<a href="${esc(D.rc_url)}" target="_blank" rel="noopener">${i18n.t('ui.ouvrir_lapp_claude')}</a>`; }
    else if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) msg = i18n.t('ui.micro_indisponible_ici_ouvre_le_bureau', httpsHost());
    else if (voiceErr) msg = voiceErr;
  }
  const html = msg ? `<span>${esc(msg)}</span>${link}` : '';
  if (voiceMsg.dataset.h !== html) { voiceMsg.dataset.h = html; voiceMsg.innerHTML = html; }
  voiceMsg.hidden = !msg;
  voiceMsg.classList.toggle('retry', !!msg && !!voiceErr && msg === voiceErr);
  mic.hidden = phone ? (!D || !!msg || !modActive('voice')) : (!D || ((!modActive('voice') || !D.voice) && !D.rc_url));
}
function micCancelClick(target) { if (rec && CX === target) { audioCtx(); if (!rec.auto) beep('cancel'); rec.cancelled = true; rec.recorder.stop(); } }

function writeAbout(project) {
  const v = msgEl.value.replace(/^Sur (?:ce PC \([^)]*\)|[\w.-]+), /, '');
  msgEl.value = i18n.t('ui.sur', project, v);
  phHome();
  if (!isVisible('console')) centerOn('console');
  msgEl.focus({ preventScroll: true });
  msgEl.setSelectionRange(msgEl.value.length, msgEl.value.length);
  autosize();
}

function dictationInit() {
  document.addEventListener('click', (e) => {
    const b = e.target.closest?.('[data-dict] .mic,[data-dict] .mic-cancel'); if (!b) return;
    e.preventDefault(); e.stopPropagation();
    const t = dictTarget(b.closest('[data-dict]'));
    if (b.classList.contains('mic')) micClick(t); else micCancelClick(t);
  }, true);
  document.addEventListener('input', (e) => { if (!e.target.value?.trim?.()) dictClear(e.target); }, true);
  document.addEventListener('submit', (e) => dictDirectStop(e, e.target), true);
  document.addEventListener('click', (e) => { const b = e.target.closest?.('button:not([type=button])'); if (b) dictDirectStop(e, b.form); }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.target.closest?.('[data-dict]')) dictDirectStop(e, e.target.form); }, true);
  dpBig.onclick = () => {
    const k = uiK();
    dpSizeSet(dpSizeGet()?.big ? null : { ...dpClamp(Math.min(1000, innerWidth / k * 0.8), innerHeight / k * 0.8), big: true });
    dpIn.focus({ preventScroll: true });
  };
  // Grip (bottom right corner): the window is centred, it grows on both sides → 2 × the move, divided by --ui-k
  dpGrip.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || isPhone()) return;
    e.preventDefault();
    const k = uiK(), w0 = dpBox.offsetWidth, h0 = dpBox.offsetHeight, x0 = e.clientX, y0 = e.clientY; // offset*: no transform, no zoom
    dpGrip.setPointerCapture(e.pointerId); dpBox.classList.add('resizing');
    let sz = null;
    const move = (ev) => { sz = dpClamp(w0 + 2 * (ev.clientX - x0) / k, h0 + 2 * (ev.clientY - y0) / k); dpSizeApply(sz); };
    const up = () => {
      dpGrip.removeEventListener('pointermove', move); dpGrip.removeEventListener('pointerup', up); dpGrip.removeEventListener('pointercancel', up);
      dpBox.classList.remove('resizing');
      if (sz) dpSizeSet(sz);
    };
    dpGrip.addEventListener('pointermove', move); dpGrip.addEventListener('pointerup', up); dpGrip.addEventListener('pointercancel', up);
  });
  dpGrip.addEventListener('dblclick', () => dpSizeSet(null));
  addEventListener('resize', () => { if (!dpEl.hidden) dpSizeApply(); });
  dpIn.addEventListener('input', dpSync);
  dpOk.onclick = dpValidate;
  dpEditBtn.onclick = dpEdit;
  $('#dp-reject').onclick = dpReject;
  document.addEventListener('keydown', (e) => {
    if (dpEl.hidden || e.isComposing) return;
    if (e.key === 'Enter' && !e.shiftKey) {
      if (e.target === dpIn && dpTouchKb()) return; // phone: new line, like the input box
      if (e.target !== dpIn && e.target.closest?.('#dict-pop button')) return; // focused button: its own click
      dpValidate();
    } else if (e.key === 'Escape') {
      if (dpDirty() && !(dp.esc && Date.now() - dp.esc < 3000)) { // edited text: not lost on a single key
        dp.esc = Date.now(); dpKeys.textContent = i18n.t('ui.echap_encore_jeter'); dpKeys.classList.add('warn');
      } else dpReject();
    } else return;
    e.preventDefault(); e.stopPropagation();
  }, true);
  phoneMQ.addEventListener?.('change', () => { // phone layout: not offered there (listen); what was said goes to the review
    if (hearing && isPhone()) { if (hearing.heard) rec?.recorder.stop(); else listenDrop(hearing); }
  });
  mic.onclick = () => micClick(consoleTarget);
  voiceMsg.onclick = (e) => { if (!voiceErr || e.target.closest('a')) return; voiceErr = ''; renderVoice(); micClick(consoleTarget); };
  phoneMQ.addEventListener?.('change', () => { if (D) renderVoice(); });
  micCancel.onclick = () => micCancelClick(consoleTarget);
}
