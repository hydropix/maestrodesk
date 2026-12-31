'use strict';
/* MaestroDesk: free discussions of the desk (list, one window per discussion). Loaded after desk-ui.js and before app.js, whose
   names it uses at the call only; app.js calls talkInit() to set its icon and its kind of field, add the listeners and
   start the reread. */

// ---------- Free discussions: the Director's disposable conversations with Claude on the homelab ----------
// Unrelated to projects and the Producer: each discussion is a separate session (web/chats.py, Opus; Sonnet
// when the Producer's quota is in caution). "Discussions" list (tool window `talks`, #dl-btn button under
// "homelab", phone menu); one window per discussion `dl:<id>` (wins type talk, reopened on reload),
// never placed on its own. GRAY send: nothing goes to the Producer, except via "Send to the Producer".
const TALKS_ID = 'talks', TALK_PFX = 'dl:';
const TALK_LIVE = 1000, TALK_IDLE = 10000; // window reread: reply in progress / idle
const TALK_UNDO = 5000; // deletion: "Cancel" for 5 s, /api/talk/delete only afterwards
const TALK_QUOTE = 3000; // "Send to the Producer": last reply quoted, truncated beyond that
const TALK_ICO = {
  arch: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>',
  out: '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M12 18v-6M9.5 14.5 12 12l2.5 2.5"/>',
  del: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/>',
  clip: '<path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9"/>',
};
const talkIco = (k, s = 16) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${TALK_ICO[k]}</svg>`;
const TALK_BUB = '<svg class="mt-snd-ico" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + WIN_ICO.talk + '</svg>';
const talkWins = new Map(); // id -> {el, data, sig, busy, at, sending, pendingText, pendingFiles, pieces, lost}
WIN_KINDS.talk = {
  pfx: TALK_PFX, title: i18n.t('ui.discussion'), icon: 'talk',
  restore: (id, w) => { if (w.talk) openTalkWin(w.talk, true); else winForget(id); },
  close: (id) => { const t = talkWins.get(id.slice(TALK_PFX.length)); t?.pieces.forEach((p) => p.url && URL.revokeObjectURL(p.url)); talkWins.delete(id.slice(TALK_PFX.length)); },
  each: () => talkWins.keys(), poll: (talk) => refreshTalkWin(talk), wake: (id) => refreshTalkWin(id.slice(TALK_PFX.length), true),
};
const talkList = { el: null, sig: '', gone: new Map(), ask: null }; // gone: id -> {title, timer, done} (pending deletion); ask: id whose deletion is being confirmed
WIN_KINDS.talks = {
  id: TALKS_ID, title: i18n.t('ui.discussions'), icon: 'talk', tool: true, stay: true, memo: true,
  open: () => openTalksWin(), restore: () => openTalksWin(true),
  close: () => { talkList.el = null; talkList.sig = ''; },
  tile: { at: 40, show: () => Array.isArray(D?.talks), sub: () => { const n = D.talks.filter((t) => t.busy).length; return n ? i18n.t('ui.en_cours_4', n) : ''; } },
};
const talkById = (id) => (D?.talks || []).find((t) => t.id === id);
const talkTs = (s) => Date.parse(String(s || '').replace(' ', 'T')) / 1000;
const talkNow = () => (typeof D?.now === 'number' ? D.now : Date.now() / 1000);
const talkFileUrl = (id, name) => '/api/talk/file?' + new URLSearchParams({ id, name });
const talkCap = (m) => { const s = String(m || 'opus').replace(/^claude-/, '').split(/[-\s]/)[0]; return s.charAt(0).toUpperCase() + s.slice(1); };
// Model chip: that of the last reply; next message in Sonnet (Producer's quota in caution or worse): says so
function talkModel(d) {
  const q = d.quota || {}, next = q.model || '', prudent = /sonnet/i.test(next);
  if (prudent) {
    const why = { prudence: i18n.t('ui.en_prudence'), tendu: i18n.t('ui.tendu'), plafond: i18n.t('ui.au_plafond') }[q.level] || i18n.t('ui.en_prudence');
    return [i18n.t('ui.sonnet_quota_0', why), i18n.t('ui.prochaine_reponse_en_sonnet_quota_du', why) + (d.model ? (` ` + i18n.t('ui.derniere_reponse', talkCap(d.model))) : ''), true];
  }
  return [talkCap(d.model || next || 'opus'), d.model ? i18n.t('ui.modele_de_la_derniere_reponse') : i18n.t('ui.modele_des_reponses'), false];
}

// "Discussions" list: tool window (like the Journal), reopened on reload
function openTalksWin(restore) {
  if (objs.has(TALKS_ID)) { if (isPhone()) return phOpen(TALKS_ID); winMin(TALKS_ID, false); toFront(TALKS_ID); if (!isVisible(TALKS_ID)) centerOn(TALKS_ID); return; }
  const old = wins[TALKS_ID], w = memoSize(TALKS_ID, 'w', 520), h = memoSize(TALKS_ID, 'h', 640);
  wins[TALKS_ID] = { type: 'talks', w, h, arch: old?.arch || undefined, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win wtool dlist';
  el.setAttribute('aria-label', i18n.t('html.discussions_libres'));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar">${winTile(WIN_KINDS.talks.icon)}
    <div class="win-t"><div class="win-name">${i18n.t('ui.discussions')}</div><div class="lbl dl-sub">${i18n.t('ui.claude_sur_le_homelab_sans_les')}</div></div>
    <button type="button" class="key win-btn dl-new" title="${i18n.t('ui.nouvelle_discussion_libre_avec_claude_op')}">${i18n.t('ui.nouvelle')}</button>${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer')}">×</button></div>
    <div class="win-body dl-list" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(TALKS_ID, el, () => (restore ? null : memoPlace(TALKS_ID, w, h)) || winPlace(w, h));
  winEnter(TALKS_ID, restore, false); // opened by the Director
  talkList.el = el; talkList.sig = '';
  if (!restore) phOpen(TALKS_ID);
  queueMicrotask(renderTalkList); // on reload, after the whole script has been read (D)
}
function talkRowHtml(r) {
  const g = talkList.gone.get(r.id);
  if (g) return g.done ? '' : `<div class="dl-row dl-gone" data-talk-row="${esc(r.id)}" role="status"><span class="dl-gone-t">${i18n.t('ui.supprimee', esc(r.title))}</span>` +
    `<button type="button" class="key win-btn dl-undo" data-dl-undo="${esc(r.id)}" title="${i18n.t('ui.garder_la_discussion_rien_na_encore')}">${i18n.t('ui.annuler')}</button></div>`;
  if (talkList.ask === r.id) return `<div class="dl-row dl-gone dl-ask" data-talk-row="${esc(r.id)}" role="alertdialog" aria-label="${i18n.t('ui.supprimer', esc(r.title))}">` +
    `<span class="dl-gone-t"><b>${i18n.t('ui.dl_suppr_q', esc(r.title))}</b><small>${i18n.t('ui.dl_suppr_d')}</small></span>` +
    `<button type="button" class="key win-btn dl-undo" data-dl-no="${esc(r.id)}">${i18n.t('ui.non')}</button>` +
    `<button type="button" class="key win-btn dl-undo dl-yes" data-dl-yes="${esc(r.id)}">${i18n.t('ui.supprimer_3')}</button></div>`;
  const n = r.turns || 0, age = talkNow() - talkTs(r.updated);
  const sub = [isNaN(age) ? '' : ago(Math.max(0, age)), n ? (i18n.many(n) ? i18n.t('ui.n_messages', n) : i18n.t('ui.n_message', n)) : i18n.t('ui.vide'),
    r.busy ? i18n.t('ui.repond') : r.state === 'failed' || r.state === 'interrupted' ? i18n.t('ui.reponse_coupee') : ''].filter(Boolean).join(' · ');
  return `<div class="dl-row${r.busy ? ' busy' : ''}" data-talk-row="${esc(r.id)}">` +
    `<div class="dl-open" role="button" tabindex="0" data-open-talk="${esc(r.id)}" title="${i18n.t('ui.ouvrir_la_discussion', esc(r.id))}">` +
    `<span class="dl-ic"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WIN_ICO.talk}</svg>${r.busy ? ('<span class="led mt-busy" title="' + i18n.t('ui.claude_repond') + '"></span>') : ''}</span>` +
    `<span class="dl-tx"><b class="dl-t" title="${i18n.t('ui.double_clic_renommer')}">${esc(r.title)}</b><small>${tm(esc(sub))}</small></span></div>` +
    `<button type="button" class="dl-act" data-dl-arch="${esc(r.id)}" data-on="${r.archived ? '0' : '1'}" title="${r.archived ? i18n.t('ui.sortir_des_archives') : i18n.t('ui.archiver_gardee_rangee_dans_archives')}" aria-label="${r.archived ? i18n.t('ui.sortir_des_archives_0', esc(r.title)) : i18n.t('ui.archiver_0', esc(r.title))}">${talkIco(r.archived ? 'out' : 'arch')}</button>` +
    `<button type="button" class="dl-act dl-del" data-dl-del="${esc(r.id)}" title="${i18n.t('ui.supprimer_fil_fichiers_et_session_efface')}" aria-label="${i18n.t('ui.supprimer', esc(r.title))}">${talkIco('del')}</button></div>`;
}
function renderTalkList() {
  const el = talkList.el; if (!el || !D) return;
  const rows = D.talks || [], ready = D.talk || { ok: true, why: '' };
  for (const [id, g] of talkList.gone) if (g.done && !rows.some((r) => r.id === id)) talkList.gone.delete(id); // erased: forgotten
  if (el.querySelector('.dl-ren')) return; // renaming in progress: do not rewrite
  const live = rows.filter((r) => !r.archived), arch = rows.filter((r) => r.archived);
  // Compared with the last HTML written (row times are minute-level): no rewrite every minute when nothing changed
  const html = (ready.ok ? '' : `<div class="dl-band" role="status"><b>${i18n.t('ui.discussions_indisponibles')}</b><span>${esc(ready.why || i18n.t('ui.raison_inconnue'))}</span></div>`) +
    (live.length ? `<div class="dl-rows">${live.map(talkRowHtml).join('')}</div>` : `<div class="win-msg dl-empty">${i18n.t('ui.aucune_discussion_en_cours', ready.ok ? (' ' + i18n.t('ui.nouvelle_discussion_en_ouvre_une_claude')) : '')}</div>`) +
    (arch.length ? `<details class="mem-grp dl-arch"${wins[TALKS_ID]?.arch ? ' open' : ''}><summary>${i18n.t('ui.archives')} <span class="mem-n">${arch.length}</span></summary><div class="dl-rows">${arch.map(talkRowHtml).join('')}</div></details>` : '');
  const sig = tmKey(html), body = el.querySelector('.dl-list');
  if (sig === talkList.sig && tmPatch(body, html)) return;
  talkList.sig = sig;
  const nb = el.querySelector('.dl-new'); // written with the list only (talkNew disables it during its request)
  nb.disabled = !ready.ok;
  nb.title = ready.ok ? i18n.t('ui.nouvelle_discussion_libre_avec_claude_op') : i18n.t('ui.indisponible_0', ready.why || i18n.t('ui.raison_inconnue'));
  const top = body.scrollTop;
  domPatch(body, html);
  body.scrollTop = top;
}
async function talkNew(btn) {
  if (btn?.disabled) return;
  if (btn) btn.disabled = true;
  try {
    const r = await post('/api/talk/open', { text: '', attachments: [] });
    await poll(); openTalkWin(r.talk.id);
    objs.get(TALK_PFX + r.talk.id)?.querySelector('.dl-in')?.focus({ preventScroll: true });
  } catch (e) { toast(i18n.t('ui.discussion_non_ouverte_0', e.message)); }
  if (btn) btn.disabled = !(D?.talk?.ok ?? true);
}
// Delete: the row becomes "deleted · Cancel"; /api/talk/delete goes out only after TALK_UNDO
function talkDelete(id) {
  if (talkList.gone.has(id)) return;
  const g = { title: talkById(id)?.title || i18n.t('ui.discussion'), done: false, timer: 0 };
  g.timer = setTimeout(async () => {
    g.done = true; talkList.sig = ''; renderTalkList();
    try {
      await post('/api/talk/delete', { id });
      if (objs.has(TALK_PFX + id)) { closeWin(TALK_PFX + id); if (isPhone()) phRender(true); }
      poll();
    } catch (e) { talkList.gone.delete(id); talkList.sig = ''; renderTalkList(); toast(i18n.t('ui.discussion_non_supprimee_0', e.message)); }
  }, TALK_UNDO);
  talkList.gone.set(id, g); talkList.sig = ''; renderTalkList();
}
function talkUndo(id) {
  const g = talkList.gone.get(id); if (!g || g.done) return;
  clearTimeout(g.timer); talkList.gone.delete(id); talkList.sig = ''; renderTalkList();
}
async function talkArchive(id, archived) {
  try {
    await post('/api/talk/archive', { id, archived });
    if (archived && objs.has(TALK_PFX + id)) { closeWin(TALK_PFX + id); if (isPhone()) phRender(true); } // filed: its window closes
    else await refreshTalkWin(id, true);
    await poll();
  } catch (e) { toast(i18n.t('ui.discussion_2_0', e.message)); }
}
// Rename in place (list or window header): Enter saves, Esc gives up; leaving the field saves
function talkRename(node, id) {
  if (!node || node.querySelector('.dl-ren') || node.classList.contains('dl-ren')) return;
  const old = node.textContent;
  const inp = Object.assign(document.createElement('input'), { className: 'dl-ren', value: old, maxLength: 80, type: 'text' });
  inp.setAttribute('aria-label', i18n.t('ui.nom_de_la_discussion'));
  node.replaceWith(inp); inp.focus(); inp.select();
  let done = false;
  const end = async (ok) => {
    if (done) return; done = true;
    const v = inp.value.replace(/\s+/g, ' ').trim();
    inp.replaceWith(node);
    if (!ok || !v || v === old) return;
    node.textContent = v;
    try {
      await post('/api/talk/rename', { id, title: v });
      if (wins[TALK_PFX + id]) { wins[TALK_PFX + id].name = v; save(); }
      talkList.sig = ''; await poll(); refreshTalkWin(id, true);
    } catch (e) { node.textContent = old; toast(i18n.t('ui.discussion_non_renommee_0', e.message)); }
  };
  inp.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); end(true); } else if (e.key === 'Escape') { e.preventDefault(); end(false); }
  });
  inp.addEventListener('blur', () => end(true));
  for (const ev of ['click', 'dblclick']) inp.addEventListener(ev, (e) => e.stopPropagation());
}
let talkOpenTimer = 0;
// Discussion window
function openTalkWin(id, restore) {
  const wid = TALK_PFX + id;
  if (objs.has(wid)) { if (isPhone()) { phOpen(wid); return; } refocus(wid); return; }
  const old = wins[wid], w = old?.w || 660, h = old?.h || 820;
  // Restoration on load: D is not declared yet (let further down), do not read it
  wins[wid] = { type: 'talk', talk: id, name: (restore ? old?.name : talkById(id)?.title) || i18n.t('ui.discussion'), w, h, min: old?.min || undefined };
  const el = document.createElement('section');
  el.className = 'dev obj win twin dlwin';
  el.setAttribute('aria-label', i18n.t('ui.discussion_libre_0', id));
  el.style.width = w + 'px'; el.style.height = h + 'px';
  el.innerHTML = `<div class="win-bar dl-bar">${winTile(WIN_KINDS.talk.icon)}
    <div class="win-t"><span class="eng dl-kind">${i18n.t('ui.discussion_libre')}</span><h2 class="win-name" title="${i18n.t('ui.double_clic_renommer')}">${esc(wins[wid].name)}</h2>
      <div class="dl-id"><span class="dl-model" hidden></span><span class="lbl twin-sub"></span></div></div>
    <span class="mt-st dl-st"><span class="led"></span><span class="twin-st"></span></span>
    ${MIN_BTN}<button type="button" class="key win-btn win-x" aria-label="${i18n.t('ui.fermer')}" title="${i18n.t('ui.fermer_la_fenetre_la_discussion_reste')}">×</button></div>
    <div class="dl-band" hidden role="status"></div>
    <details class="dl-files" hidden><summary><span>${i18n.t('ui.fichiers')}</span> <span class="mem-n"></span></summary><div class="dl-flist" data-scroll></div></details>
    <div class="win-body twin-body dl-body" data-scroll><div class="win-msg">${i18n.t('ui.chargement')}</div></div>
    <div class="dl-foot">
      <div class="mt-acts"><span class="mt-note lbl dl-note"></span>
        <button type="button" class="key win-btn" data-dl="stop" hidden title="${i18n.t('ui.arreter_la_reponse_en_cours_la_2')}">${i18n.t('ui.arreter')}</button>
        <button type="button" class="key win-btn" data-dl="archive" title="${i18n.t('ui.ranger_la_discussion_dans_archives_de')}">${i18n.t('ui.archiver')}</button>
        <button type="button" class="key win-btn" data-dl="unarchive" hidden title="${i18n.t('ui.remettre_la_discussion_dans_la_liste')}">${i18n.t('ui.sortir_des_archives')}</button>
        <button type="button" class="key win-btn" data-dl="producer" title="${i18n.t('ui.envoyer_au_producer_la_derniere_reponse')}">${i18n.t('html.envoyer_au_producer')}</button></div>
      <div class="pj dl-pj" hidden aria-label="${i18n.t('html.pieces_jointes_du_message')}"></div>
      <form class="composer mt-comp dl-comp"><div class="field-col"><div class="field" data-dict="talk">
        <textarea class="mt-in dl-in" rows="2" maxlength="20000" placeholder="${i18n.t('ui.ecrire_a_la_discussion')}" title="${i18n.t('ui.entree_envoyer_maj_entree_aller_a_2')}" aria-label="${i18n.t('ui.message_a_la_discussion')}"></textarea>
        ${dictKit(DICT_KINDS.talk.micTitle)}
      </div><div class="dl-under"><button type="button" class="clip dl-clip" title="${i18n.t('ui.joindre_une_image_ou_un_fichier')}" aria-label="${i18n.t('html.joindre_un_fichier')}">${talkIco('clip', 15)}<span>${i18n.t('html.joindre')}</span></button><input type="file" class="dl-file" multiple hidden></div></div>
        <button type="submit" class="key send" title="${i18n.t('ui.envoyer_a_la_discussion_entree_claude')}" aria-label="${i18n.t('ui.envoyer_a_la_discussion')}">${TALK_BUB}<span class="mt-snd-l">${i18n.t('ui.envoyer')}</span><svg class="mt-snd-arr" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form>
    </div>
    <div class="win-rs" title="${i18n.t('ui.redimensionner')}" aria-hidden="true"></div>`;
  world.appendChild(el);
  register(wid, el, () => winPlace(w, h));
  winEnter(wid, restore, false); // always opened by the Director (never placed on its own)
  arrived(wid, false, restore);
  if (!restore) phOpen(wid);
  const tw = { el, data: null, sig: '', busy: false, at: 0, sending: false, pendingText: '', pendingFiles: [], pieces: [], lost: '',
    get target() { return dictTarget(el.querySelector('[data-dict]')); } };
  talkWins.set(id, tw);
  const ta = el.querySelector('.dl-in'), file = el.querySelector('.dl-file');
  ta.addEventListener('input', () => autosize(ta));
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !(isPhone() && touchKb.matches)) { e.preventDefault(); el.querySelector('.dl-comp').requestSubmit(); } });
  el.querySelector('.dl-comp').addEventListener('submit', (e) => { e.preventDefault(); talkSay(id); });
  // Attachments: Ctrl+V (image or files, text keeps priority), drag-and-drop onto the window, paperclip
  const add = (fl) => { piecesAdd(tw.pieces, fl); renderTalkPieces(id); };
  ta.addEventListener('paste', (e) => { const fl = clipFiles(e); if (fl) { e.preventDefault(); add(fl); } });
  el.querySelector('.dl-clip').addEventListener('click', () => file.click());
  file.addEventListener('change', () => { add(file.files); file.value = ''; ta.focus({ preventScroll: true }); });
  for (const t of ['dragenter', 'dragover']) el.addEventListener(t, (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; el.classList.add('drop'); });
  el.addEventListener('dragleave', (e) => { if (!el.contains(e.relatedTarget)) el.classList.remove('drop'); });
  el.addEventListener('drop', (e) => { if (!hasFiles(e)) return; e.preventDefault(); e.stopPropagation(); el.classList.remove('drop'); add(e.dataTransfer.files); ta.focus({ preventScroll: true }); });
  el.querySelector('.dl-pj').addEventListener('click', (e) => {
    const x = e.target.closest('[data-dl-pj]'); if (!x || tw.sending) return;
    const p = tw.pieces.find((q) => q.id === +x.dataset.dlPj);
    if (p) { talkDropPiece(tw, p); renderTalkPieces(id); ta.focus({ preventScroll: true }); }
  });
  el.querySelector('.mt-acts').addEventListener('click', (e) => { const b = e.target.closest('[data-dl]'); if (b && !b.disabled) talkAction(id, b.dataset.dl, b); });
  queueMicrotask(() => refreshTalkWin(id, true));
}
function talkDropPiece(tw, p) {
  const i = tw.pieces.indexOf(p); if (i < 0) return;
  tw.pieces.splice(i, 1);
  if (p.url) URL.revokeObjectURL(p.url);
}
function renderTalkPieces(id) {
  const tw = talkWins.get(id); if (!tw) return;
  const box = tw.el.querySelector('.dl-pj');
  box.hidden = !tw.pieces.length;
  box.innerHTML = pjHtml(tw.pieces, 'data-dl-pj', tw.sending);
}
// Send: attachments first (/api/upload, kept if the message fails), then /api/talk/say; failure → toast, text given back to the field
async function talkSay(id) {
  const tw = talkWins.get(id); if (!tw || tw.sending) return;
  const ta = tw.el.querySelector('.dl-in'), t = tw.target;
  const raw = ta.value, was = t.prefix, list = tw.pieces.slice();
  const text = raw.trim() ? (was ? was + raw.trim() : raw.trim()) : '';
  if (!text && !list.length) return;
  tw.sending = true; tw.pendingText = text; tw.pendingFiles = list.map((p) => p.name);
  ta.value = ''; autosize(ta);
  renderTalkPieces(id); renderTalkWin(id, true);
  try {
    for (const p of list) if (!p.up) await uploadPiece(p, () => renderTalkPieces(id));
    await post('/api/talk/say', { id, text, attachments: list.map((p) => p.up.rel) });
    list.forEach((p) => talkDropPiece(tw, p));
    t.prefix = ''; t.fixes = [];
    tw.pendingText = ''; tw.pendingFiles = [];
    tw.sending = false; renderTalkPieces(id);
    poll(); await refreshTalkWin(id, true);
  } catch (e) {
    tw.pendingText = ''; tw.pendingFiles = [];
    if (raw.trim()) { t.give(raw); t.prefix = was; }
    toast(i18n.t('ui.message_non_envoye_a_la_discussion_0', e.message));
  } finally { tw.sending = false; renderTalkPieces(id); renderTalkWin(id, true); }
}
async function talkAction(id, act, btn) {
  const tw = talkWins.get(id), d = tw?.data;
  if (act === 'producer') return talkToProducer(id, btn);
  if (act === 'archive' || act === 'unarchive') { btn.disabled = true; await talkArchive(id, act === 'archive'); btn.disabled = false; return; }
  if (act === 'stop') {
    btn.disabled = true;
    try { await post('/api/talk/stop', { id }); await refreshTalkWin(id, true); poll(); } catch (e) { toast(i18n.t('ui.discussion_2_0', e.message)); }
    btn.disabled = false;
  }
  return d;
}
const talkLastAnswer = (d) => [...(d?.messages || [])].reverse().find((m) => m.k === 'session' && (m.text || '').trim());
// Like the aside: normal send(); failure → text given back to the Producer's input area (giveBack)
async function talkToProducer(id, btn) {
  const d = talkWins.get(id)?.data, last = talkLastAnswer(d);
  if (!last) return toast(i18n.t('ui.aucune_reponse_a_envoyer'));
  let q = last.text.trim();
  if (q.length > TALK_QUOTE) q = q.slice(0, TALK_QUOTE).trimEnd() + ' […]';
  const quote = q.split('\n').map((l) => '> ' + l).join('\n'), text = i18n.t('ui.a_propos_de_la_discussion', d.title) + '\n' + quote;
  btn.disabled = true;
  if (await send(text, false, null, [quote])) toast(i18n.t('ui.envoye_au_producer'));
  else giveBack(text, [quote]);
  setTimeout(() => { btn.disabled = false; }, 3000);
}
async function refreshTalkWin(id, force) {
  const tw = talkWins.get(id);
  if (!tw || tw.busy) return;
  if (!force) {
    const d = tw.data, s = talkById(id);
    const moved = s && d && (s.updated !== d.updated || s.busy !== d.busy || s.turns !== d.turns || s.archived !== d.archived || s.title !== d.title);
    if (!moved && Date.now() - tw.at < (d?.busy ? TALK_LIVE : TALK_IDLE)) return;
    if (!mayRead(TALK_PFX + id)) return; // out of sight: reread when it comes back (wake)
  }
  tw.busy = true;
  try {
    const r = await fetch('/api/talk/' + encodeURIComponent(id), { cache: 'no-store' });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(r.status === 404 && (!data.error || ['introuvable', 'not found'].includes(data.error)) ? i18n.t('ui.discussions_pas_encore_servies_bureau_a') : data.error || i18n.t('ui.erreur_0', r.status)); e.status = r.status; throw e; }
    tw.data = data; tw.lost = '';
    const w = wins[TALK_PFX + id];
    if (w && w.name !== data.title) { w.name = data.title; save(); }
    renderTalkWin(id);
  } catch (e) {
    tw.lost = e.message;
    if (!tw.data || /inconnue|unknown/.test(e.message)) { tw.data = null; tw.sig = ''; tw.el.querySelector('.dl-body').innerHTML = `<div class="win-msg">${esc(i18n.t('ui.discussion_illisible_0', e.message))}</div>`; }
  } finally { tw.busy = false; tw.at = Date.now(); }
}
function talkAttHtml(id, names) {
  if (!names?.length) return '';
  return `<span class="dl-att">${names.map((n) => {
    const url = talkFileUrl(id, 'pj/' + n), ext = (/\.([^.]+)$/.exec(n) || [])[1]?.toLowerCase() || '';
    return IMG_EXT_TALK.has(ext) ? `<a class="dl-att-img" href="${esc(url)}" title="${esc(n)}"><img alt="${esc(n)}" src="${esc(url)}" loading="lazy"></a>`
      : `<a class="dl-att-f" href="${esc(url)}" title="${esc(n)}"><span class="att-ico">${esc(ext.slice(0, 4).toUpperCase() || '?')}</span><span class="att-name">${esc(n)}</span></a>`;
  }).join('')}</span>`;
}
const IMG_EXT_TALK = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp']);
function talkReplyHtml(r) {
  const meta = () => {
    const bits = [talkCap(r.model), hhmm(String(r.at).replace(' ', 'T')), r.cost != null ? asideCostTxt(r.cost) : ''].filter(Boolean).join(' · ');
    return `<div class="dl-meta" title="${i18n.t('ui.modele_heure_du_message_cout_en')}">${esc(bits)}</div>`;
  };
  if (r.text) return `<div class="dl-ans"><div class="b-mae twin-md mt-say">${md(r.text)}</div>` +
    (r.state === 'interrupted' || r.state === 'cancelled' ? `<div class="mt-warn">${i18n.t('ui.reponse', r.state === 'cancelled' ? i18n.t('ui.arretee') : i18n.t('ui.coupee'), r.cause ? ' : ' + esc(r.cause) : '')}</div>` : '') + meta() + '</div>';
  const v = r.live || { texts: [], partial: '', tools: [] };
  const said = [...(v.texts || []), v.partial].filter((x) => x && x.trim()).join('\n\n');
  let html = '<div class="dl-ans">';
  if (r.state === 'running') {
    const last = (v.tools || []).at(-1);
    html += `<div class="mt-think"><span class="led mt-busy"></span>${i18n.t('ui.reflechit')}${last ? ` · <span class="act-name">${esc(last.name)}</span> <code>${esc(last.text || '')}</code>` : '…'}</div>`;
  }
  if (said) html += `<div class="b-mae twin-md mt-say${r.state === 'running' ? ' mt-live' : ''}">${md(said)}</div>`;
  if (r.state === 'failed') html += `<div class="mt-warn">${i18n.t('ui.pas_de_reponse_2', r.error ? ' :' : '.')}</div>` + (r.error ? `<pre class="twin-err">${esc(r.error)}</pre>` : '');
  else if (r.state === 'cancelled') html += `<div class="mt-warn">${i18n.t('ui.reponse_arretee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>`;
  else if (r.state === 'interrupted') html += `<div class="mt-warn">${i18n.t('ui.reponse_coupee_2', r.cause ? ' : ' + esc(r.cause) : '')}</div>`;
  else if (r.state === 'done') html += ('<div class="mt-warn dl-empty-a">' + i18n.t('ui.reponse_vide') + '</div>');
  if (r.state !== 'running') html += meta();
  return html + '</div>';
}
const TALK_ST = { running: [i18n.t('ui.reponse_en_cours'), 'var(--txt-h)'], archived: [i18n.t('ui.archivee'), 'var(--lbl)'], cut: [i18n.t('ui.reponse_coupee_3'), 'var(--r3)'], open: [i18n.t('ui.ouverte'), 'var(--txt-h)'] };
function renderTalkWin(id, quick) {
  const tw = talkWins.get(id), d = tw?.data;
  if (!d) return;
  const el = tw.el, bar = el.querySelector('.dl-bar'), q = d.quota || {}, ready = d.ready || { ok: true };
  setPh(el.querySelector('.dl-in'), i18n.t('ui.ecrire_a_la_discussion')); // after the script has been read (phRO)
  const running = !!d.busy;
  const nameEl = bar.querySelector('.win-name');
  if (nameEl) { setText(nameEl, d.title); setProp(nameEl, 'title', i18n.t('ui.double_clic_renommer_0', d.title)); }
  const [ml, mt, prudent] = talkModel(d), chip = bar.querySelector('.dl-model');
  setProp(chip, 'hidden', false); setText(chip, ml); setProp(chip, 'title', mt); chip.classList.toggle('prudent', prudent);
  const ct = talkTs(d.created);
  setText(bar.querySelector('.twin-sub'), isNaN(ct) ? '' : i18n.t('ui.ouverte_0', histStart({ age: talkNow() - ct })));
  setProp(bar.querySelector('.twin-sub'), 'title', (i18n.t('ui.discussion') + ' ') + d.id);
  const [label, color] = running ? TALK_ST.running : d.archived ? TALK_ST.archived : d.state === 'failed' || d.state === 'interrupted' ? TALK_ST.cut : TALK_ST.open;
  setText(bar.querySelector('.dl-st .twin-st'), label);
  setStyle(bar.querySelector('.dl-st'), 'color', color);
  setProp(bar.querySelector('.dl-st .led'), 'className', 'led' + (running ? ' mt-busy' : ''));
  // Banner: discussions unavailable (token…) or Producer's quota hard limit
  const band = el.querySelector('.dl-band');
  const resets = q.resets ? hhmm(new Date(q.resets * 1000).toISOString()) : '';
  const bandTxt = !ready.ok ? [i18n.t('ui.discussions_indisponibles'), ready.why || ''] : q.blocked ? [i18n.t('ui.limite_de_quota_du_producer'), resets ? i18n.t('ui.reprise_apres_0', resets) : i18n.t('ui.reprise_au_reset_de_la_fenetre')] : null;
  setProp(band, 'hidden', !bandTxt);
  if (bandTxt) { const bh = `<b>${esc(bandTxt[0])}</b><span>${esc(bandTxt[1])}</span>`; if (band.dataset.h !== bh) { band.dataset.h = bh; domPatch(band, bh); } setProp(band, 'title', q.why || ''); }
  const blocked = !ready.ok || !!q.blocked;
  el.querySelector('[data-dl=stop]').hidden = !running;
  el.querySelector('[data-dl=archive]').hidden = !!d.archived;
  el.querySelector('[data-dl=unarchive]').hidden = !d.archived;
  el.querySelector('[data-dl=producer]').disabled = !talkLastAnswer(d);
  setProp(el.querySelector('.dl-comp .send'), 'disabled', running || tw.sending || blocked);
  setText(el.querySelector('.dl-note'), tw.sending ? i18n.t('ui.envoi_2') : running ? i18n.t('ui.claude_repond_2') : blocked ? i18n.t('ui.rien_ne_part_pour_le_moment') : i18n.t('ui.a_part_le_producer_nentend_pas'));
  // Session files (written by Claude, attachments in pj/)
  const files = d.files || [], fd = el.querySelector('.dl-files');
  fd.hidden = !files.length;
  fd.querySelector('.mem-n').textContent = files.length;
  const fsig = JSON.stringify(files);
  if (fd.dataset.sig !== fsig) {
    fd.dataset.sig = fsig;
    domPatch(fd.querySelector('.dl-flist'), files.map((f) => `<a class="dl-f" href="${esc(talkFileUrl(d.id, f.name))}" title="${esc(f.name)}">` +
      `<span class="att-ico">${esc(((/\.([^.]+)$/.exec(f.name) || [])[1] || '?').slice(0, 4).toUpperCase())}</span><span class="dl-fn">${esc(f.name)}</span>` +
      `<span class="dl-fs">${f.pj ? i18n.t('ui.piece_jointe_0', sizeTxt(f.size)) : sizeTxt(f.size)}</span></a>`).join(''));
  }
  const sig = JSON.stringify([d.messages, tw.pendingText, tw.pendingFiles]);
  if (sig === tw.sig) return;
  tw.sig = sig;
  const body = el.querySelector('.dl-body');
  const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
  let html = '<div class="mt-chat dl-chat">';
  for (const m of d.messages || []) {
    if (m.k === 'user') html += `<div class="b-user mt-user dl-user">${esc(m.text || '')}${talkAttHtml(d.id, m.files)}</div>`;
    else html += talkReplyHtml(m);
  }
  if (tw.pendingText || tw.pendingFiles.length) html += `<div class="b-user mt-user dl-user pending">${esc(tw.pendingText)}${tw.pendingFiles.length ? `<span class="dl-att"><span class="dl-att-f">${esc(tw.pendingFiles.join(', '))}</span></span>` : ''}</div>`;
  if (!(d.messages || []).length && !tw.pendingText && !tw.pendingFiles.length) html += ('<div class="dl-hello"><b>' + i18n.t('ui.discussion_libre') + '</b><span>' + i18n.t('ui.claude_opus_sur_le_homelab_a') + '</span></div>');
  html += '</div>';
  domPatch(body, html); // in place: only the new lines are created
  if (atBottom || quick) body.scrollTop = body.scrollHeight;
}

// Load-time code of this file, run by app.js (same order as before)
function talkInit() {
  WIN_ICO.talk = '<path d="M20 11.5a7.5 7.5 0 0 1-11 6.6L4 19.5l1.4-4.4A7.5 7.5 0 1 1 20 11.5z"/><path d="M8.6 11.5h.01M12.5 11.5h.01M16.4 11.5h.01"/>';
  DICT_KINDS.talk = { name: i18n.t('ui.la_discussion'), to: i18n.t('ui.a_la_discussion'), micTitle: i18n.t('ui.dicter_a_la_discussion'), grow: true };
  document.addEventListener('click', (e) => {
    const t = e.target;
    if (t.closest?.('#dl-btn')) { openTalksWin(); return; }
    const inList = talkList.el && talkList.el.contains(t);
    if (!inList) return;
    if (t.closest('.dl-new')) { talkNew(t.closest('.dl-new')); return; }
    const u = t.closest('[data-dl-undo]'); if (u) { talkUndo(u.dataset.dlUndo); return; }
    const a = t.closest('[data-dl-arch]'); if (a) { a.disabled = true; talkArchive(a.dataset.dlArch, a.dataset.on === '1'); return; }
    const d = t.closest('[data-dl-del]'); if (d) { talkList.ask = d.dataset.dlDel; talkList.sig = ''; renderTalkList(); talkList.el.querySelector('[data-dl-no]')?.focus({ preventScroll: true }); return; } // asked first (definitive after 5 s)
    const ny = t.closest('[data-dl-no],[data-dl-yes]');
    if (ny) { const yes = ny.dataset.dlYes; talkList.ask = null; talkList.sig = ''; if (yes) talkDelete(yes); else renderTalkList(); return; }
    const o = t.closest('[data-open-talk]'); if (!o || t.closest('.dl-ren')) return;
    clearTimeout(talkOpenTimer);
    // Click on the title: opening slightly delayed (a double-click renames instead)
    if (t.closest('.dl-t')) { if (e.detail < 2) talkOpenTimer = setTimeout(() => openTalkWin(o.dataset.openTalk), 260); return; }
    openTalkWin(o.dataset.openTalk);
  });
  document.addEventListener('keydown', (e) => {
    const o = e.target.closest?.('.dl-open[data-open-talk]');
    if (o && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openTalkWin(o.dataset.openTalk); }
  });
  document.addEventListener('dblclick', (e) => {
    const t = e.target.closest?.('.dl-t,.dlwin .dl-bar .win-name'); if (!t) return;
    e.preventDefault(); clearTimeout(talkOpenTimer);
    const id = t.closest('[data-talk-row]')?.dataset.talkRow || t.closest('[data-obj]')?.dataset.obj?.slice(TALK_PFX.length);
    if (id) talkRename(t, id);
  });
  world.addEventListener('toggle', (e) => {
    if (!e.target.classList?.contains('dl-arch') || !wins[TALKS_ID]) return;
    if (!!wins[TALKS_ID].arch === e.target.open) return;
    if (e.target.open) wins[TALKS_ID].arch = true; else delete wins[TALKS_ID].arch;
    save();
  }, true);

  setInterval(() => { for (const id of talkWins.keys()) refreshTalkWin(id); }, TALK_LIVE);
}
