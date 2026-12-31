'use strict';
/* Maestro — attachments of the desk, shared sound player, video thumbnails and full-screen viewer. Loaded before
   app.js, whose names it uses at the call only; app.js calls mediaInit() to add the listeners. */

// ---------- attachments: files produced by a task, copied from the PC on demand ----------
const fileUrl = (task, n) => `/api/file?task=${encodeURIComponent(task)}&n=${n}`;
// Director attachment (input area): saved on the homelab, served by "date/name" (rel)
const upUrl = (rel) => `/api/upload?f=${encodeURIComponent(rel)}`;
// rel "h:…": document written by Maestro under ~/.dispatch/files on the homelab (same route, read-only)
const relLbl = (f) => (String(f.rel || '').startsWith('h:') ? i18n.t('html.hote') : i18n.t('ui.piece_jointe_du_director'));
function attHtml(task, files, machine, cls = '') {
  return `<div class="atts${cls}">` + files.map((f) => {
    const ft = f.task || task, src = f.rel ? upUrl(f.rel) : fileUrl(ft, f.n);
    const data = `data-att-task="${esc(ft)}" data-att-n="${f.n}" data-inline="${f.inline ? 1 : 0}" data-att-name="${esc(f.name)}" ` +
      `data-att-ext="${esc(f.ext)}" data-att-kind="${esc(f.kind)}" data-att-machine="${esc(f.machine || machine || '')}" data-att-rel="${esc(f.rel || '')}" data-att-doc="${esc(f.doc || '')}" title="${esc(f.path)}"`;
    const badge = `<span class="att-ico">${esc((f.ext || '?').slice(0, 4).toUpperCase())}</span><span class="att-name">${esc(f.name)}</span>`;
    if (AUDIO_EXT.has(f.ext)) return audChip(src, f, data, badge); // ▶ / ❚❚, time, bar; the name opens the window
    if (VIDEO_EXT.has(f.ext)) { // thumbnail (middle frame) + ▶; click = full-screen viewer
      const th = vthumbs.get(src);
      return `<div class="att-vid"><button type="button" class="att att-vthumb${th === 'none' ? ' vt-none' : ''}" ${data} aria-label="${i18n.t('ui.lire_en_grand', esc(f.name))}">` +
        `<span class="vt-pic">${th === 'none' ? '' : `<img class="vt-img" alt="" loading="lazy" draggable="false" data-vsrc="${src}" src="${typeof th === 'string' ? th : src + '&thumb=1'}">`}` +
        `<span class="vt-play" aria-hidden="true"><svg width="22" height="22" viewBox="0 0 24 24"><path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/></svg></span></span>` +
        `<span class="att-vid-bar">${badge}</span></button>` +
        `<div class="att-vmsg"${vtWhy.has(src) ? '' : ' hidden'}>${esc(vtWhy.get(src) || '')}</div></div>`;
    }
    if (f.dvFrame !== undefined && HTML_EXT.has(f.ext)) return dvHtmlTile(f, src, data, badge); // "To decide" strip: board preview
    return f.kind === 'image'
      ? `<button type="button" class="att att-img" ${data}><img loading="lazy" alt="${esc(f.name)}" src="${src}">${badge}</button>`
      : `<button type="button" class="att" ${data}>${badge}</button>`;
  }).join('') + '</div>';
}
// A click opens the file in a window placed on the map (movable, resizable object)
const MD_EXT = new Set(['md', 'markdown']);
const TEXT_EXT = new Set(['txt', 'log', 'json', 'jsonl', 'csv', 'tsv', 'xml', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'py', 'js', 'ts',
  'rs', 'cs', 'cpp', 'c', 'h', 'hpp', 'sh', 'ps1', 'bat', 'sql', 'diff', 'patch', 'shader', 'hlsl', 'glsl', 'wgsl']);
const HTML_EXT = new Set(['html', 'htm']); // web/files.py HTML_VIEW
const htmlView = (f) => HTML_EXT.has(f.ext) && !!f.task && !f.rel && !f.url; // task file: the server renders it in a CSP sandbox (&view=1)
// HTML page: own sandbox of the frame (no script) + the server's
function htmlFrame(f, url, cls) {
  const fr = Object.assign(document.createElement('iframe'), { className: cls, title: f.name, src: url + '&view=1', referrerPolicy: 'no-referrer' });
  fr.setAttribute('sandbox', '');
  return fr;
}
const TEXT_MAX = 2 * 1024 * 1024;
const VIDEO_EXT = new Set(['mp4', 'webm', 'mov']); // web/files.py VIDEOS
const AUDIO_EXT = new Set(['wav', 'mp3', 'ogg', 'oga', 'opus', 'flac', 'm4a']); // web/files.py AUDIOS
const viewOf = (f) => (f.kind === 'image' ? 'image' : htmlView(f) ? 'html' : VIDEO_EXT.has(f.ext) ? 'video' : AUDIO_EXT.has(f.ext) ? 'audio' : f.ext === 'pdf' ? 'pdf' : MD_EXT.has(f.ext) ? 'md' : TEXT_EXT.has(f.ext) ? 'text' : 'other');
// Identity of a document card: canonical key given by the server (f.doc = f:<task>:<n>
// of its first delivery); the same document delivered again (same path, or same name in a task's follow-up)
// = the same card, in several versions. Without doc (older server): the delivery itself.
const winId = (f) => (f.rel ? `u:${f.rel}` : f.doc || `f:${f.task}:${f.n}`);
// Versions of a document [{task, n, at, path}] (oldest first), from the survey's files; failing that, those
// kept in the window. Index rebuilt at each survey.
let docIdx = null, docIdxOf = null;
function docVers(id) {
  let st = null;
  try { st = D; } catch (e) { /* layout restoration: survey not yet declared */ }
  if (!st) return wins[id]?.vers || null;
  if (docIdxOf !== st) {
    docIdx = new Map(); docIdxOf = st;
    const add = (fl) => { for (const f of fl || []) if (f.doc && f.vers && (docIdx.get(f.doc)?.length || 0) < f.vers.length) docIdx.set(f.doc, f.vers); };
    for (const t of [...(st.tasks || []), ...(st.older || [])]) add(t.files);
    for (const it of st.chat || []) add(it.files);
  }
  return docIdx.get(id) || wins[id]?.vers || null;
}
// Version shown by window id: pinned (wins[id].v = "task:n") otherwise the most recent; → {task, n}
function docShown(id) {
  const w = wins[id], vs = docVers(id);
  if (!vs || vs.length < 2) return { task: w.task, n: w.n };
  const pin = w.v && vs.find((x) => `${x.task}:${x.n}` === w.v);
  return pin || vs[vs.length - 1];
}
// ---------- sounds: one shared player (aud.el, never in the page) so that a re-render of the thread or of a task
// window (innerHTML) never stops playback; the chips only show its state (audPaint). Started inside the tap (iOS).
const aud = { el: new Audio(), src: '', dur: new Map(), why: new Map(), q: [], tried: new Set(), probing: false, soon: 0, retry: 0 };
const mmss = (s) => (Number.isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '–:––');
const AUD_PLAY = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5v15L19.5 12z" fill="currentColor"/></svg>';
const AUD_PAUSE = '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4.5h4v15H6zM14 4.5h4v15h-4z" fill="currentColor"/></svg>';
function audState(src) {
  const a = aud.el, on = aud.src === src, d = on && Number.isFinite(a.duration) ? a.duration : aud.dur.get(src);
  return { playing: on && !a.paused && !a.ended, t: on ? a.currentTime : 0, d, pc: d ? Math.min(100, (100 * (on ? a.currentTime : 0)) / d) : 0 };
}
const audTime = (s) => (s.t ? `${mmss(s.t)} / ${mmss(s.d)}` : mmss(s.d));
const audLbl = (s, name) => (s.playing ? i18n.t('ui.pause_0', name) : i18n.t('ui.ecouter_0', name));
function audChip(src, f, data, badge) {
  const s = audState(src), why = aud.why.get(src) || '';
  audSoon();
  return `<div class="att-aud${s.playing ? ' playing' : ''}" data-asrc="${esc(src)}">` +
    `<button type="button" class="aud-play" data-aud="${esc(src)}" data-p="${s.playing}" aria-label="${esc(audLbl(s, f.name))}">${s.playing ? AUD_PAUSE : AUD_PLAY}</button>` +
    `<button type="button" class="att att-aname" ${data}>${badge}</button><span class="aud-time">${audTime(s)}</span>` +
    `<span class="aud-bar" data-aud-seek="${esc(src)}" aria-hidden="true"><i style="width:${s.pc}%"></i></span>` +
    `<div class="aud-msg"${why ? '' : ' hidden'}>${esc(why)}</div></div>`;
}
function audPaint() {
  for (const c of document.querySelectorAll('.att-aud')) {
    const src = c.dataset.asrc, s = audState(src), why = aud.why.get(src) || '', b = c.querySelector('.aud-play'), m = c.querySelector('.aud-msg');
    c.classList.toggle('playing', s.playing);
    if (b.dataset.p !== String(s.playing)) {
      b.dataset.p = s.playing; b.innerHTML = s.playing ? AUD_PAUSE : AUD_PLAY;
      b.setAttribute('aria-label', audLbl(s, c.querySelector('.att-aname')?.dataset.attName || ''));
    }
    c.querySelector('.aud-time').textContent = audTime(s);
    c.querySelector('.aud-bar i').style.width = s.pc + '%';
    m.textContent = why; m.hidden = !why;
  }
}
function audToggle(src) {
  const a = aud.el;
  if (aud.src === src && a.getAttribute('src') && !aud.why.get(src)) { if (a.paused || a.ended) a.play().catch(() => {}); else a.pause(); return; }
  clearTimeout(aud.retry); aud.why.delete(src);
  aud.src = src; a.src = src; a.play().catch(() => {}); // in the tap itself: iOS refuses a play() after an await
  audPaint();
}
// Duration of the chips not played yet: metadata read one file at a time (copies it from the PC, like a video thumbnail)
function audSoon() { if (!aud.soon) aud.soon = setTimeout(audProbe, 60); }
function audProbe() {
  aud.soon = 0;
  for (const c of document.querySelectorAll('.att-aud')) { const s = c.dataset.asrc; if (!aud.tried.has(s)) { aud.tried.add(s); aud.q.push(s); } }
  if (aud.probing) return;
  const s = aud.q.shift(); if (!s) return;
  if (aud.dur.has(s)) { audProbe(); return; }
  aud.probing = true;
  const p = new Audio();
  const done = (d) => {
    clearTimeout(to); p.onloadedmetadata = p.onerror = null; p.removeAttribute('src'); p.load(); aud.probing = false;
    if (Number.isFinite(d) && !aud.dur.has(s)) aud.dur.set(s, d);
    audPaint(); audSoon();
  };
  const to = setTimeout(() => done(NaN), 60000); // iOS ignores preload: never stuck on one file
  p.onloadedmetadata = () => done(p.duration); p.onerror = () => done(NaN);
  p.preload = 'metadata'; p.src = s;
}
// Native player of a window or of the viewer, with the reason in place of it (copy in progress: retried every 3 s)
function audBox(f, url, msg, autoplay) {
  const box = Object.assign(document.createElement('div'), { className: 'win-aud' });
  const a = Object.assign(document.createElement('audio'), { className: 'win-audio', controls: true, preload: 'metadata', src: url });
  a.onerror = async () => {
    if (!a.getAttribute('src') || !a.isConnected) return;
    const me = vidErr(a);
    let why = i18n.t('ui.son_illisible_0', me ? ' (' + me + ')' : '');
    try {
      const r = await fetch(url + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (r.status === 202) {
        msg(i18n.t('ui.copie_depuis_le_pc_en_cours_1'));
        setTimeout(() => { if (a.getAttribute('src') === url) a.src = url; }, 3000);
        return;
      }
      if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
      else if (!box.querySelector('.win-dl')) box.append(Object.assign(document.createElement('a'), { className: 'key hot win-dl', href: url, download: f.name, textContent: i18n.t('ui.telecharger_0', f.name) }));
    } catch (e) { why = e.message; }
    msg(why);
  };
  box.append(Object.assign(document.createElement('div'), { className: 'win-aud-name', textContent: f.name }), a);
  if (autoplay) a.play().catch(() => {});
  return box;
}
const attOf = (b) => {
  const s = b.dataset;
  return { task: s.attTask, n: +s.attN, name: s.attName, ext: s.attExt, kind: s.attKind, inline: s.inline === '1', machine: s.attMachine, path: b.title, rel: s.attRel || undefined, doc: s.attDoc || undefined };
};
// ---------- visuals of a decision ("To decide" description, docs/registry-desk.md#visuals-of-a-decision) ----------
// Files cited by the linked task (FICHIER: / OUVRIR: lines of its report) and by the task ids quoted in the question:
// one compact row (pictures, videos, HTML boards, then other files), click = viewer / window, nothing copied until shown
// (pictures lazy, boards in a lazy sandboxed frame served with &view=1, web/files.py HTML_VIEW_CSP).
const DV_MAX = 8, DV_TASKS = 3, DV_FRAMES = 2; // tiles shown (then "+n"), tasks read per decision, live board previews
const DV_ID = /\b\d{4}-\d{6}-[0-9a-f]{4}\b/g; // dispatch new_task_id
const dvFetched = new Map(); // task outside the survey → {files, machine} from /api/task/<id>; null = asked (once per page)
function dvTask(id) {
  const t = taskById()[id] || (D?.older || []).find((x) => x.id === id);
  if (t) return { files: t.files || [], machine: t.machine };
  if (dvFetched.has(id)) return dvFetched.get(id);
  dvFetched.set(id, null);
  fetch('/api/task/' + encodeURIComponent(id), { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d?.files?.length) return;
    dvFetched.set(id, { files: d.files, machine: d.machine });
    qRender();
  }).catch(() => {});
  return null;
}
const dvRank = (f) => (f.kind === 'image' ? 0 : VIDEO_EXT.has(f.ext) ? 1 : HTML_EXT.has(f.ext) ? 2 : 3);
function dvList(task, text) {
  const ids = [...new Set([task, ...(String(text || '').match(DV_ID) || [])].filter(Boolean))].slice(0, DV_TASKS), out = [];
  for (const id of ids) for (const f of dvTask(id)?.files || []) out.push({ ...f, task: id, machine: dvTask(id).machine });
  return out.map((f, i) => [f, i]).sort((a, b) => dvRank(a[0]) - dvRank(b[0]) || a[1] - b[1]).map((x) => x[0]);
}
// skip: "task:n" of the files already shown on the card (decision-view.js)
function dvHtml(task, text, skip) {
  const all = dvList(task, text).filter((f) => !skip?.has(`${f.task}:${f.n}`));
  if (!all.length) return '';
  let frames = 0;
  const shown = all.slice(0, DV_MAX).map((f) => (HTML_EXT.has(f.ext) ? { ...f, dvFrame: frames++ < DV_FRAMES } : f)), more = all.length - shown.length;
  return `<div class="dv" role="group" aria-label="${i18n.t('ui.dv_visuels')}">${attHtml('', shown, '', ' dv-strip')}` +
    (more ? `<button type="button" class="q-more dv-more" data-open-task="${esc(task || shown[0].task)}" title="${i18n.t('ui.dv_tout_voir')}">+${more}</button>` : '') + '</div>';
}
function dvHtmlTile(f, src, data, badge) {
  const fr = f.dvFrame && !f.rel ? `<iframe class="dv-frame" sandbox="" loading="lazy" tabindex="-1" aria-hidden="true" referrerpolicy="no-referrer" src="${src}&view=1"></iframe>` : '';
  return `<div class="dv-html${fr ? '' : ' dv-nof'}">${fr}<button type="button" class="att dv-cover" ${data} aria-label="${i18n.t('ui.dv_ouvrir_planche', esc(f.name))}">${badge}</button></div>`;
}
// ---------- video thumbnails ----------
// <img> → /api/file…&thumb=1 (server cache, ffmpeg); 404 (no ffmpeg) → image grabbed here: hidden <video>, middle of
// the duration, canvas → JPEG, shown right away and sent to the server (POST /api/file/thumb) for later renders and PCs.
// vthumbs: video src → blob URL of the grabbed image, 'none' (failure: dark tile + reason), Promise (in progress).
const vthumbs = new Map(), vtWhy = new Map();
const VT_W = 480;
function vthumbGrab(src) {
  return new Promise((ok, ko) => {
    const v = Object.assign(document.createElement('video'), { muted: true, preload: 'auto', playsInline: true });
    let done = false, sought = false, painted = false;
    const end = (fn, x) => { if (done) return; done = true; clearTimeout(t); v.removeAttribute('src'); v.load(); fn(x); };
    const t = setTimeout(() => end(ko, new Error(i18n.t('ui.delai_depasse'))), 45000);
    v.onerror = () => end(ko, new Error(i18n.t('ui.video_illisible')));
    // `seeked` may come before the frame is painted: the canvas would get the frame shown before, or nothing (black)
    const frame = () => v.requestVideoFrameCallback?.((_, m) => { if (done) return; if (Math.abs(m.mediaTime - v.duration / 2) > Math.min(1, v.duration / 4)) { frame(); return; } painted = true; draw(); });
    const middle = () => { frame(); v.currentTime = v.duration / 2; };
    v.onloadedmetadata = () => {
      if (Number.isFinite(v.duration) && v.duration > 0) { middle(); return; }
      v.currentTime = 1e9; // WebM without duration (MediaRecorder): seeking to the end makes it known
      v.ondurationchange = () => { if (Number.isFinite(v.duration)) { v.ondurationchange = null; middle(); } };
    };
    v.onseeked = () => {
      if (!Number.isFinite(v.duration) || Math.abs(v.currentTime - v.duration / 2) > 0.5 + v.duration * 0.05) return;
      sought = true;
      setTimeout(() => { painted = true; draw(); }, v.requestVideoFrameCallback ? 2000 : 0); // no painting reported (tab hidden): what there is
      draw();
    };
    const draw = () => {
      if (done || !sought || !painted) return;
      const w = Math.min(VT_W, v.videoWidth || VT_W), h = Math.round(w * (v.videoHeight || 9) / (v.videoWidth || 16));
      const c = Object.assign(document.createElement('canvas'), { width: w, height: h });
      c.getContext('2d').drawImage(v, 0, 0, w, h);
      c.toBlob((bl) => (bl ? end(ok, bl) : end(ko, new Error(i18n.t('ui.image_vide')))), 'image/jpeg', 0.8);
    };
    v.src = src;
  });
}
// Status of the file: 202 = first copy from the PC still running, the video is not unreadable, only not there yet
async function vthumbStatus(src) {
  try { return (await fetch(src + '&check=1', { cache: 'no-store' })).status; } catch { return 0; }
}
async function vthumbMake(src) {
  try {
    let bl, last = false; // last: the copy may have ended between the failure and the question, one more reading
    for (const end = Date.now() + 15 * 60e3; !bl;) {
      try { bl = await vthumbGrab(src); } catch (e) {
        const s = Date.now() > end || last ? 0 : await vthumbStatus(src);
        if (s !== 200 && s !== 202) throw e;
        last = s === 200;
        if (!last) await new Promise((r) => setTimeout(r, 3000));
      }
    }
    const url = URL.createObjectURL(bl);
    vthumbs.set(src, url);
    const q = src.split('?')[1] || '';
    fetch('/api/file/thumb?' + q, { method: 'POST', headers: { 'X-Maestro': '1', 'Content-Type': 'image/jpeg' }, body: bl }).catch(() => {});
    return url;
  } catch (e) {
    vthumbs.set(src, 'none');
    return 'none';
  }
}
async function vthumbFail(img) {
  const src = img.dataset.vsrc;
  if (!vthumbs.has(src)) vthumbs.set(src, vthumbMake(src));
  const url = await vthumbs.get(src);
  if (url === 'none' && img.classList.contains('bv-m')) BV.noThumb(src); // decision card: reason and « Retry »
  // the thread may have been rewritten meanwhile: all the thumbnails of this video
  for (const im of document.querySelectorAll('img.vt-img')) {
    if (im.dataset.vsrc !== src) continue;
    if (url !== 'none') { if (im.src !== url) im.src = url; continue; }
    const btn = im.closest('.att-vthumb'), box = im.closest('.att-vid');
    btn?.classList.add('vt-none'); im.remove();
    vthumbWhy(box, src);
  }
}
async function vthumbWhy(box, src) { // reason under the tile: file not retrieved (PC off, too large…) or unreadable
  const m = box?.querySelector('.att-vmsg'); if (!m || !m.hidden) return;
  let why = i18n.t('ui.apercu_impossible_video_illisible_dans_c');
  try { const r = await fetch(src + '&check=1', { cache: 'no-store' }); const d = await r.json().catch(() => ({})); if (!r.ok) why = i18n.t('ui.fichier_non_recupere_0', d.error || i18n.t('ui.erreur_0', r.status)); } catch (err) { why = err.message; }
  vtWhy.set(src, why); m.textContent = why; m.hidden = false;
}
// ---------- image viewer (#lb): full screen, outside the map ----------
// Size: fitted to the screen (margin), never enlarged beyond actual size; click on the image =
// actual size (scrolling) / back. ‹ › and ← →: previous / next image; finger swipe;
// Esc, × or click outside: close. Non-image files do not enter the list.
const lb = { el: $('#lb'), img: $('#lb-img'), vid: $('#lb-vid'), stage: $('#lb-stage'), msg: $('#lb-msg'), doc: $('#lb-doc'), list: [], i: 0, back: null };
const lbUrl = (f) => f.url || (f.rel ? upUrl(f.rel) : fileUrl(f.task, f.n)); // url: media outside tasks (module)
function lbOpen(list, i) {
  if (!list.length) return;
  lb.list = list;
  if (lb.el.hidden) lb.back = document.activeElement;
  lb.el.hidden = false;
  lb.el.classList.toggle('lb-multi', list.length > 1);
  lbShow(i);
  if (!lb.el.contains(document.activeElement)) lb.el.focus({ preventScroll: true }); // video: focus already on the player
}
function lbClose() {
  if (lb.el.hidden) return;
  lb.el.hidden = true; lb.img.removeAttribute('src'); lb.list = []; lb.doc.replaceChildren(); lb.el.classList.remove('lb-file');
  lbVidStop();
  lb.back?.focus?.({ preventScroll: true }); lb.back = null;
}
function lbShow(i) {
  const n = lb.list.length;
  lb.i = (i + n) % n;
  const f = lb.list[lb.i], url = lbUrl(f);
  $('#lb-count').textContent = n > 1 ? `${lb.i + 1} / ${n}` : '';
  $('#lb-name').textContent = f.name; $('#lb-name').title = f.path || f.name;
  $('#lb-sub').textContent = f.sub || (f.rel ? relLbl(f) : f.machine || '');
  $('#lb-plan').hidden = !!f.url; // media outside tasks (module): no window on the map
  lb.el.classList.remove('lb-real', 'lb-ready');
  lb.msg.hidden = false; lb.msg.textContent = f.rel || f.url ? i18n.t('ui.chargement') : i18n.t('ui.copie_depuis', f.via || f.machine || i18n.t('ui.la_machine'));
  lb.img.alt = f.name;
  const isVid = VIDEO_EXT.has(f.ext), isFile = !isVid && (f.kind === 'pdf' || f.kind === 'other'); // opt-in: module media (no kind) stay images
  lb.el.classList.toggle('lb-video', isVid);
  lb.el.classList.toggle('lb-file', isFile);
  lb.doc.replaceChildren();
  if (isFile) { lbDoc(f, url); return; }
  $('#lb-plan').title = isVid ? i18n.t('ui.poser_la_video_sur_le_plan') : i18n.t('html.poser_limage_sur_le_plan_dans');
  if (isVid) { lbVideo(f, url); return; }
  lbVidStop();
  lb.img.onload = () => {
    if (lb.list[lb.i] !== f) return;
    lb.msg.hidden = true; lb.el.classList.add('lb-ready');
    // actual size only useful if the image was downscaled
    lb.el.classList.toggle('lb-zoomable', lb.img.naturalWidth > lb.img.clientWidth + 1 || lb.img.naturalHeight > lb.img.clientHeight + 1);
    for (const d of [1, -1]) if (n > 1) new Image().src = lbUrl(lb.list[(lb.i + d + n) % n]); // neighbors ahead of time
  };
  lb.img.onerror = async () => {
    if (lb.list[lb.i] !== f) return;
    let why = i18n.t('ui.image_illisible'), here = false; // here: the file is there, only not readable → download
    try {
      const r = await fetch(url + '&check=1', { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (r.status === 202) { // large picture: copy from the PC in progress, read again once it is there
        const on = () => lb.list[lb.i] === f && lb.img.getAttribute('src') === url;
        if (await fileReady(url, f, (t) => { lb.msg.textContent = t; }, on)) lb.img.src = url;
        return;
      }
      here = r.ok; if (!r.ok) why = d.error || i18n.t('ui.erreur_0', r.status);
    } catch (e) { why = e.message; }
    if (lb.list[lb.i] === f) lb.msg.replaceChildren(here ? fileCard(f, url, why) : i18n.t('ui.fichier_non_recupere_1', why));
  };
  lb.img.src = url;
}
// Video in the viewer (feed thumbnail clicked): native player, started right away (the Director's click counts as a gesture)
function lbVideo(f, url) {
  const v = lb.vid;
  lb.img.removeAttribute('src');
  v.onloadeddata = () => { if (lb.list[lb.i] !== f) return; lb.msg.hidden = true; lb.el.classList.add('lb-ready'); };
  v.onerror = async () => {
    if (lb.list[lb.i] !== f || !v.getAttribute('src')) return;
    const me = vidErr(v);
    let why = i18n.t('ui.video_illisible_dans_ce_navigateur') + (me ? ' (' + me + ')' : ''), here = false;
    try {
      const r = await fetch(url + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (r.status === 202) { // large file: copy from the PC in progress, the player is restarted until it is done
        lb.msg.hidden = false; lb.msg.textContent = i18n.t('ui.copie_depuis_le_pc_en_cours_0');
        setTimeout(() => { if (lb.list[lb.i] === f && v.getAttribute('src') === url) { v.src = url; v.play().catch(() => {}); } }, 3000);
        return;
      }
      here = r.ok;
      if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
    } catch (e) { why = e.message; }
    if (lb.list[lb.i] === f) { lb.msg.hidden = false; lb.msg.replaceChildren(here ? fileCard(f, url, why) : why); }
  };
  v.dataset.vkey = url;
  v.src = url;
  v.play().catch(() => {}); // playback refused (sound without a gesture): the controls stay in place
  v.focus({ preventScroll: true }); // Espace = lecture / pause
}
// PDF or other file in the viewer: PDF frame (computer), card handing the file to the system (touch screen: no PDF
// in a frame, see pdfFrameOk), text / Markdown read in place, download card for the rest
const pdfFrameOk = () => !touchUi();
function fileCard(f, url, text, label) {
  const box = Object.assign(document.createElement('div'), { className: 'win-msg' });
  box.append(text, Object.assign(document.createElement('a'), { className: 'key hot win-dl', href: url, download: f.name, textContent: label || i18n.t('ui.telecharger_0', f.name) }));
  return box;
}
// File of a task, copied from its PC on request: asked again until the copy is on the host. The file itself is neither read
// nor offered as a download before (docs/architecture.md#flow). -> {size}; null = nobody waits any more (`alive`); throws the reason
const COPY_POLL_MS = 1000, COPY_LOST = 5; // pause between two questions; unanswered ones in a row before giving up
async function fileReady(url, f, tell, alive) {
  for (let copying = false, lost = 0; alive();) {
    let r = null, d = {};
    try { r = await fetch(url + '&check=1&poll=1', { cache: 'no-store' }); d = await r.json().catch(() => ({})); lost = 0; } catch (e) {
      if (!copying || e.expired || ++lost > COPY_LOST) throw e; // the copy goes on without the network of this page
    }
    if (!alive()) return null;
    if (r && r.status !== 202) {
      if (!r.ok) throw new Error(d.error || i18n.t('ui.erreur_0', r.status));
      return d;
    }
    if (r) { copying = true; tell(copyProgress(f, d)); }
    await new Promise((ok) => setTimeout(ok, COPY_POLL_MS));
  }
  return null;
}
function copyProgress(f, d) {
  const from = f.machine || i18n.t('ui.la_machine');
  return d.total ? i18n.t('ui.copie_depuis_pct', from, Math.min(99, Math.floor(100 * d.done / d.total))) : i18n.t('ui.copie_depuis', from);
}
let lbTurn = 0; // the same file shown again: the wait of the first time is over
async function lbDoc(f, url) {
  lbVidStop(); lb.img.removeAttribute('src');
  const turn = ++lbTurn, here = () => turn === lbTurn && lb.list[lb.i] === f && !lb.el.hidden;
  if (url.startsWith('/api/file?') && !AUDIO_EXT.has(f.ext)) { // a sound: its player waits by itself, started by the click
    try { if (!await fileReady(url, f, (t) => { lb.msg.textContent = t; }, here)) return; } catch (e) {
      if (here()) lb.msg.textContent = i18n.t('ui.fichier_non_recupere_1', e.message);
      return;
    }
  }
  const done = (node) => { if (!here()) return; lb.doc.replaceChildren(node); lb.msg.hidden = true; lb.el.classList.add('lb-ready'); };
  if (f.ext === 'pdf' && !pdfFrameOk()) { done(fileCard(f, url, i18n.t('ui.pdf_telephone'), i18n.t('ui.ouvrir_dans_le_lecteur'))); return; }
  if (f.ext === 'pdf') {
    const fr = Object.assign(document.createElement('iframe'), { className: 'lb-frame', title: f.name, src: url });
    lb.doc.replaceChildren(fr);
    fr.onload = () => { if (here()) { lb.msg.hidden = true; lb.el.classList.add('lb-ready'); } };
    return;
  }
  if (AUDIO_EXT.has(f.ext)) { // link to a sound in a message: player in the viewer, started by the click
    done(audBox(f, url, (text) => { if (here()) { lb.msg.hidden = false; lb.msg.textContent = text; } }, true));
    return;
  }
  if (htmlView(f)) {
    const fr = htmlFrame(f, url, 'lb-frame lb-html');
    lb.doc.replaceChildren(fr);
    fr.onload = () => { if (here()) { lb.msg.hidden = true; lb.el.classList.add('lb-ready'); } };
    return;
  }
  if (MD_EXT.has(f.ext) || TEXT_EXT.has(f.ext)) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(i18n.t('ui.erreur_0', r.status));
      if (+(r.headers.get('Content-Length') || 0) > TEXT_MAX) throw Object.assign(new Error(), { big: true });
      const text = await r.text();
      let node;
      if (MD_EXT.has(f.ext)) { node = document.createElement('article'); node.className = 'win-md'; node.innerHTML = mdDoc(text); } // mdDoc() escapes all HTML
      else { node = document.createElement('pre'); node.className = 'win-pre'; node.textContent = text; }
      done(node);
    } catch (e) {
      done(e.big ? fileCard(f, url, i18n.t('ui.trop_long_pour_etre_affiche_ici')) : fileCard(f, url, i18n.t('ui.fichier_non_recupere_1', e.message)));
    }
    return;
  }
  done(fileCard(f, url, i18n.t('ui.apercu_impossible_pour_ce_type_de')));
}
// Player error (MediaError) in plain text: shown to the Director and passed to the server in the check (&err=…,
// visible in the maestro-web journal) to find out why a browser refused a video
const VID_ERR = { 1: i18n.t('ui.arretee'), 2: i18n.t('ui.reseau'), 3: i18n.t('ui.decodage'), 4: i18n.t('ui.format_non_pris_en_charge') };
const vidErr = (v) => { const e = v.error; return e ? [VID_ERR[e.code] || 'code ' + e.code, (e.message || '').slice(0, 160)].filter(Boolean).join(' : ') : ''; };
const vidErrQ = (me) => (me ? '&err=' + encodeURIComponent(me) : '');
function lbVidStop() {
  const v = lb.vid; if (!v.getAttribute('src')) return;
  v.pause(); v.removeAttribute('src'); v.load();
}
function lbStep(d) { if (lb.list.length > 1) lbShow(lb.i + d); }

// Listeners of this file, added by app.js (their order among its own listeners matters: Escape)
function mediaInit() {
  for (const ev of ['play', 'pause', 'ended', 'timeupdate', 'durationchange', 'emptied']) {
    aud.el.addEventListener(ev, () => { if (aud.src && Number.isFinite(aud.el.duration)) aud.dur.set(aud.src, aud.el.duration); audPaint(); });
  }
  // Error: same reasons as a video; a copy from the PC longer than COPY_WAIT (202) → retried every 3 s
  aud.el.addEventListener('error', async () => {
    const src = aud.src, a = aud.el;
    if (!src || a.getAttribute('src') !== src) return;
    const me = vidErr(a);
    let why = i18n.t('ui.son_illisible_0', me ? ' (' + me + ')' : '');
    try {
      const r = await fetch(src + '&check=1' + vidErrQ(me), { cache: 'no-store' }); const d = await r.json().catch(() => ({}));
      if (aud.src !== src) return;
      if (r.status === 202) {
        aud.why.set(src, i18n.t('ui.copie_depuis_le_pc_en_cours_1')); audPaint();
        aud.retry = setTimeout(() => { if (aud.src === src) { aud.why.delete(src); a.src = src; a.play().catch(() => {}); audPaint(); } }, 3000);
        return;
      }
      if (!r.ok) why = i18n.t('ui.fichier_non_recupere_1', d.error || i18n.t('ui.erreur_0', r.status));
    } catch (e) { why = e.message; }
    if (aud.src === src) { aud.why.set(src, why); audPaint(); }
  });
  document.addEventListener('click', (e) => {
    const p = e.target.closest('[data-aud]');
    if (p) { audToggle(p.dataset.aud); return; }
    const bar = e.target.closest('[data-aud-seek]'), a = aud.el;
    if (bar && bar.dataset.audSeek === aud.src && Number.isFinite(a.duration)) {
      const r = bar.getBoundingClientRect();
      a.currentTime = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * a.duration;
    }
  });
  // One sound at a time: a window's player pauses the shared one, and the other way round
  document.addEventListener('play', (e) => {
    if (e.target === aud.el) { for (const m of document.querySelectorAll('audio.win-audio')) m.pause(); } else if (e.target.matches?.('audio.win-audio')) aud.el.pause();
  }, true);
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-att-task]'); if (!b) return;
    e.stopPropagation();
    if (b.dataset.attKind === 'image') { // full-screen viewer, with the other images of the same message / the same task
      const imgs = [...(b.closest('.atts') || b.parentNode).querySelectorAll('[data-att-kind="image"]')];
      lbOpen(imgs.map(attOf), Math.max(0, imgs.indexOf(b)));
      return;
    }
    if (VIDEO_EXT.has(b.dataset.attExt)) { lbOpen([attOf(b)], 0); return; } // video thumbnail: large playback
    if (HTML_EXT.has(b.dataset.attExt) && b.closest('.dv') && !b.dataset.attRel) { lbOpen([attOf(b)], 0); return; } // board: sandboxed, full screen
    openWin(attOf(b), false, false, true);
  }, true);
  document.addEventListener('error', (e) => { if (e.target.classList?.contains('vt-img') && !e.target.src.startsWith('blob:')) vthumbFail(e.target); }, true);
  $('#lb-prev').onclick = () => lbStep(-1);
  $('#lb-next').onclick = () => lbStep(1);
  $('#lb-x').onclick = lbClose;
  $('#lb-plan').onclick = () => { const f = lb.list[lb.i]; lbClose(); if (f) openWin(f, false, false, true); };
  lb.stage.addEventListener('click', (e) => {
    if (lb.swiped) { lb.swiped = false; return; }
    if (e.target === lb.vid || e.target.closest('.win-dl')) return; // video controls, download
    if (lb.doc.contains(e.target) && e.target !== lb.doc) return; // PDF, text, card
    if (e.target !== lb.img) { lbClose(); return; } // click beside the image
    if (!lb.el.classList.contains('lb-real') && !lb.el.classList.contains('lb-zoomable')) return;
    const r = lb.img.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
    const real = lb.el.classList.toggle('lb-real');
    if (real) { // keep the clicked point under the pointer
      lb.stage.scrollLeft = fx * lb.img.offsetWidth - (e.clientX - lb.stage.getBoundingClientRect().left);
      lb.stage.scrollTop = fy * lb.img.offsetHeight - (e.clientY - lb.stage.getBoundingClientRect().top);
    }
  });
  // Finger swipe (screen-fitted image only: at actual size, the finger scrolls)
  lb.stage.addEventListener('touchstart', (e) => {
    lb.t0 = e.touches.length === 1 && !lb.el.classList.contains('lb-real') ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
  }, { passive: true });
  lb.stage.addEventListener('touchend', (e) => {
    const t = lb.t0, c = e.changedTouches[0]; lb.t0 = null;
    if (!t || !c) return;
    const dx = c.clientX - t.x, dy = c.clientY - t.y;
    if (Math.abs(dx) > 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) { lb.swiped = true; setTimeout(() => { lb.swiped = false; }, 400); lbStep(dx < 0 ? 1 : -1); }
  }, { passive: true });
  document.addEventListener('keydown', (e) => {
    if (lb.el.hidden || e.isComposing) return;
    if (e.key === 'Escape') lbClose();
    else if (lb.list.length < 2 && (lb.el.classList.contains('lb-video') || lb.el.classList.contains('lb-file'))) return; // ← → = skip forward / back in the video, scroll in a text
    else if (e.key === 'ArrowLeft') lbStep(-1);
    else if (e.key === 'ArrowRight') lbStep(1);
    else return;
    e.preventDefault(); e.stopPropagation();
  }, true);
}
