'use strict';
/* MaestroDesk: phone layout (panels and their stack, menu sheet, filing a card, banner of arrivals). Loaded after
   phone-menu.js and the win-*.js, before app.js, whose names it uses at the call only; app.js calls phoneInit() to add the
   listeners and apply the layout. */

// ---------- phone: the conversation alone; Questions, PC, History, Memory, files as panels ----------
// The panel (#ph-sheet) is in #world: the map objects are moved into it for the time of reading
// (handlers delegated to world remain valid), then returned to the map. Panel stack tied to
// the history: the phone's back returns to the previous panel, then to the conversation.
const phSheet = $('#ph-sheet'), phBody = $('#ph-body'), phMenu = $('#ph-menu'), phMenuIn = $('#ph-menu-in'), phNote = $('#ph-note'), phQ = $('#ph-q');
const phStack = []; // 'questions', 'pc', MEM_ID, HIST_ID, or a window id (f:…, u:…, t:…)
const PH_TITLES = { questions: i18n.t('html.a_decider'), pc: 'PC', [AD_ID]: i18n.t('html.a_decider'), [AF_ID]: i18n.t('ui.af_a_faire'),
  ...Object.fromEntries(Object.values(WIN_KINDS).filter((k) => k.tool).map((k) => [k.id, k.title])) }; // + tool windows of modules
let phMenuSig = '';
// Short title for the panel bar (the window already shows its name); long: full name
function phTitle(id, long) {
  if (id === 'decision') return phDecPos();
  const panel = winKind(id)?.panelTitle; if (panel) return panel();
  if (PH_LISTS.has(id)) return id === PH_DOCS ? i18n.t('ui.ph_docs_titre') : i18n.t('ui.boites_2');
  if (PH_TITLES[id]) return PH_TITLES[id];
  if (isMach(id)) return placeOf(id.slice(2)); // one machine, from the list
  const w = wins[id];
  const k = WIN_KINDS[w?.type];
  if (long && k?.name) return k.name(w);
  if (!long) return k?.title || { gal: i18n.t('ui.gal_images'), mindmap: i18n.t('ui.mm_kicker') }[w?.type] || MOD.types[w?.type]?.title || (MD_EXT.has(w?.ext) ? i18n.t('ui.document') : i18n.t('ui.fichier'));
  if (w?.type === 'gal') return i18n.t('ui.gal_images_n', (w.files || []).length);
  if (w?.type === 'mindmap') return MMUI.titleOf(MMUI.sum(w.map));
  return w?.name || '';
}
const phEls = (id) => (PH_LISTS.has(id) ? [phListEl(id)] : id === 'pc' ? [objs.get(PCS_ID)].filter(Boolean) : id === 'questions' || id === 'decision' ? [$('#o-questions')] : objs.has(id) ? [objs.get(id)] : []);
const PH_FIXED = new Set(['pc', 'questions', 'decision', ...PH_LISTS]); // panels that are not windows
function phOpen(id) {
  if (!isPhone()) return;
  phMenuClose(); phNote.hidden = true;
  if (!phStack.length) phVia = phViaNext;
  if (phStack.at(-1) !== id) { phStack.push(id); history.pushState({ ph: phStack.length }, ''); }
  if (wins[id]?.unseen) { delete wins[id].unseen; objs.get(id)?.classList.remove('unseen'); save(); }
  if (wins[id]?.auto) { delete wins[id].auto; save(); } // taken in hand
  if (/^[tr]:/.test(id)) markRead(id.slice(2));
  phRender(true);
}
// Back: via the history when it is in phase with the stack (Android's back button goes through it too)
function phBack() {
  if (!phStack.length) return;
  if ((history.state?.ph || 0) === phStack.length) history.back();
  else { phStack.pop(); phRender(true); phUp(); }
}
// Last panel left: back in the menu it was opened from
function phUp() { if (phVia && !phStack.length) { phVia = false; phMenuOpen(); } }
function phHome() {
  phVia = false;
  if (!phStack.length) return;
  const n = history.state?.ph || 0;
  if (n === phStack.length) history.go(-n);
  else { phStack.length = 0; phRender(true); }
}
// move: (re)mounts the panel at the top of the stack; otherwise only updates titles and badges
function phRender(move) {
  if (isPhone() && peekId && !phStack.includes(peekId)) closeWin(peekId, true); // preview left (back): closed, the card stays filed
  while (phStack.length && !PH_FIXED.has(phStack.at(-1)) && !objs.has(phStack.at(-1))) phStack.pop(); // window closed
  if (move) phReportsLeft();
  const id = phStack.at(-1);
  if (move) {
    for (const el of [...phBody.children]) if (el.dataset.obj) world.appendChild(el); else el.remove();
    phSheet.hidden = !id;
    if (id) {
      const els = phEls(id), isWin = !PH_FIXED.has(id) && objs.get(id).classList.contains('win');
      phBody.append(...els);
      if (!els.length) phBody.innerHTML = ('<div class="none">' + i18n.t('ui.aucun_pc_enregistre') + '</div>');
      phBody.classList.toggle('fill', isWin || id === 'decision'); phBody.classList.toggle('ph-dec', id === 'decision');
      if (id === 'questions' || id === 'decision') { const a = document.activeElement; if (phBody.contains(a)) a.blur(); if (D) renderQuestions(); }
      winKind(id)?.panel?.();
      if (id === 'pc') pcsCommon();
      $('#ph-close').hidden = !isWin || id === AF_ID || MOD.tools.has(id) || !!winKind(id)?.stay;
      $('#ph-file').hidden = !boxStorable(id) || id === peekId;
      $('#ph-pin').hidden = id !== peekId;
      $('#ph-sheet').classList.toggle('peek', id === peekId);
      phBody.scrollTop = 0;
      $('#ph-back').focus({ preventScroll: true });
    }
  } else if (PH_LISTS.has(id)) phListEl(id);
  else if (id === 'pc') for (const el of phEls('pc')) if (el.parentNode !== phBody) phBody.append(el); // PC apparu entre-temps
  if (id) { $('#ph-title').textContent = id.startsWith(MB_PFX) ? phTitle(id, true) : phTitle(id); $('#ph-back-t').textContent = phStack.length > 1 ? phTitle(phStack.at(-2)) : phVia ? i18n.t('html.menu') : i18n.t('html.producer'); }
  if (!D) return;
  // Header: Maestro state, badge of questions and decisions, dot on the menu (window not yet seen)
  const online = D.online, busy = online && D.busy, run = D.tasks.filter((t) => t.state === 'running').length;
  const P = pendCounts();
  const st = $('#ph-status');
  st.firstElementChild.className = 'led ' + (!online ? 'led-r' : busy ? 'on' : 'led-t');
  // Beside "n to decide" there is no room for "see on the host"
  st.lastElementChild.textContent = (!online ? (P.n ? i18n.t('ui.producer_arrete_court') : i18n.t('ui.producer_arrete')) : busy ? i18n.t('ui.reflechit_2') : i18n.t('ui.a_lecoute')) + (run ? (` ` + i18n.t('ui.en_cours_2', run)) : '');
  phQ.hidden = !P.n;
  phQ.querySelector('b').textContent = P.n;
  phQ.setAttribute('aria-label', i18n.t('ui.a_decider_3', P.n));
  $('.ph-dot').hidden = !Object.values(wins).some((w) => w.unseen) && !phUnreads().length;
  if (!phMenu.hidden) { const h = phFiling ? phFileHtml(phFiling) : phMenuHtml(); if (h !== phMenuSig) phMenuIn.innerHTML = phMenuSig = h; }
}

// Menu: bottom sheet, secondary access to everything else
const PH_ICON = {
  questions: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/><path d="M9.8 9.6a2.3 2.3 0 0 1 4.4.9c0 1.6-2.2 1.9-2.2 3.2M12 16.6h.01"/>',
  hist: '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  pc: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  mem: '<path d="M12 5.5a3 3 0 0 0-5.4-1.8A3 3 0 0 0 3.8 7.6a3.4 3.4 0 0 0 .4 6A3.4 3.4 0 0 0 7.6 19a2.8 2.8 0 0 0 4.4.9z"/><path d="M12 5.5a3 3 0 0 1 5.4-1.8 3 3 0 0 1 2.8 3.9 3.4 3.4 0 0 1-.4 6 3.4 3.4 0 0 1-3.4 5.4 2.8 2.8 0 0 1-4.4.9"/><path d="M12 5.5v14.4M7.2 8.4c1.3.1 2.2 1 2.3 2.3M6.3 13.6c1.2.2 2.3-.3 2.9-1.3M16.8 8.4c-1.3.1-2.2 1-2.3 2.3M17.7 13.6c-1.2.2-2.3-.3-2.9-1.3"/>',
  jr: '<rect x="5" y="3" width="15" height="18" rx="2"/><path d="M9 3v18M12.5 8H17M12.5 12H17M12.5 16h3"/>',
  todo: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 13l2 2 4-4"/>',
  upd: WIN_ICO.upd,
  note: WIN_ICO.note,
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v6M14 11v6"/>',
  theme: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 0 0 17z" fill="currentColor"/>',
  docs: '<path d="M8 3h7l4 4v10H8z"/><path d="M15 3v4h4M5 7v14h11"/>',
  box: '<path d="M3 10h18v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M6 10V5h12v5M9 14.5h6"/>',
  note_new: '<path d="M20 11V4H5v16h8"/><path d="M18 15v6M15 18h6"/>',
  push: '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9M10 20a2 2 0 0 0 4 0"/>',
};
const phSvg = (k, s = 22) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PH_ICON[k] ?? WIN_ICO[k]}</svg>`;
const nFiches = (k) => (i18n.many(k) ? i18n.t('ui.0_fiches', k) : i18n.t('ui.0_fiche', k));
// Sticky header of the menu sheets: grip + title + a clearly visible "✕ Close" button (the ☰ that opened it is under the veil)
function phHead(title) {
  return '<div class="ph-mhead"><div class="ph-grab" aria-hidden="true"></div><div class="ph-mbar"><span>' + esc(title) + '</span>' +
    '<button type="button" class="key ph-mclose" data-ph="close" aria-label="' + esc(i18n.t('ui.fermer_le_menu')) + '"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>' + esc(i18n.t('ui.fermer')) + '</button></div></div>';
}
// Boxes: the automatic one (if there is one), then the Director's; `pre`: action prefix (File in…)
function phBoxesHtml(item, pre = '', skip = null) {
  const n = nFiches, ico = ('<span class="box-ico">' + i18n.t('ui.boite_4') + '</span>');
  const auto = wins[BOX_ID]?.items?.length && objs.has(BOX_ID) && skip !== BOX_ID ? item(pre + BOX_ID, ico, boxTitle(wins[BOX_ID].items), i18n.t('ui.automatique_0', n(wins[BOX_ID].items.length))) : '';
  return auto + mbList().filter((b) => MB_PFX + b.id !== skip).map((b) => item(pre + MB_PFX + b.id, ico, b.name, n(b.items.length))).join('');
}
// "File in…" (phone): menu sheet for card `id`; already in a Director box: "Remove"
let phFiling = null;
function phFileHtml(id) {
  const item = (act, ico, label, sub, n, cls = '', extra = '') => `<button type="button" class="ph-it${extra}" data-ph="${esc(act)}">${ico}<span>${esc(label)}${sub ? `<small>${esc(sub)}</small>` : ''}</span></button>`;
  const where = mbWhere(id);
  return phHead(i18n.t('html.ranger')) + `<div class="lbl ph-sep">${i18n.t('ui.ranger_dans', esc(phTitle(id, true) || i18n.t('ui.la_fiche')))}</div>` +
    phBoxesHtml(item, 'file:', where) + item('file-new', BOX_NEW_ICO, i18n.t('ui.nouvelle_boite'), '', 0, '', ' ph-new') +
    (where ? item('file-out', '<span class="box-ico">×</span>', i18n.t('ui.retirer_de', mbBox(mbIdOf(where))?.name || i18n.t('ui.la_boite')), i18n.t('ui.la_fiche_reste_ouverte')) : '');
}
function phFileOpen(id) {
  phFiling = id;
  phMenuIn.innerHTML = phMenuSig = phFileHtml(id);
  phMenu.hidden = false;
}
// File the open card: Director's box (first) or automatic; panel closed
function phFileTo(target) {
  const id = phFiling; phFiling = null; phMenuClose();
  if (!id || !wins[id]) return;
  wins[id].pin = true; // a report too: filed, not closed by leaving its panel
  phBack();
  boxStore(id, target, 0);
  phRender(true); // window closed before the history returned: the panel below rises right away
  toast(i18n.t('ui.rangee_dans', target === BOX_ID ? i18n.t('ui.la_boite_automatique') : mbBox(mbIdOf(target))?.name || i18n.t('ui.la_boite')));
}
function phMenuOpen() {
  phFiling = null;
  phMenuIn.innerHTML = phMenuSig = phMenuHtml();
  phMenu.hidden = false; $('#ph-menu-btn').setAttribute('aria-expanded', 'true');
}
function phMenuClose() {
  phFiling = null;
  if (phMenu.hidden) return;
  phMenu.hidden = true; $('#ph-menu-btn').setAttribute('aria-expanded', 'false');
}
// Window opened by itself (document, task): discreet banner, the conversation stays in place
// or report to read (r:<task>, no window). Several arrivals while the banner is displayed: it counts them, and a touch opens
// their list ("To read", "Open documents", or the menu for a mix)
let phNoteTimer = 0, phNoteIds = [];
const phIsRep = (id) => id.startsWith('r:');
function phNotify(id) {
  if (phNote.hidden) phNoteIds = [];
  phNoteIds = [...phNoteIds.filter((x) => x !== id), id];
  const ids = phNoteIds.filter((x) => wins[x] || phIsRep(x)), n = ids.length, type = wins[id] ? wins[id].type : 'report'; // a file window has no type
  const nb = wins[BOX_ID]?.items?.length || 0;
  const text = n > 1
    ? (ids.every(phIsRep) ? i18n.t('ui.taches_finies', n) : i18n.t('ui.nouveautes', n))
    : type === 'box' ? (i18n.many(nb) ? i18n.t('ui.boite_a_fiches_0_fiches', nb) : i18n.t('ui.boite_a_fiches_0_fiche', nb))
    : `${{ task: i18n.t('ui.tache_2'), report: i18n.t('ui.tache_finie'), meeting: i18n.t('ui.reunion_2'), note: i18n.t('ui.pi_kicker_court') }[type] || i18n.t('ui.nouveau_document')} : ${esc(wins[id] ? phTitle(id, true) : taskTitle(taskById()[id.slice(2)]))}`;
  phNote.innerHTML = `<span>${text}</span><b>${n > 1 ? i18n.t('ui.voir') : i18n.t('ui.ouvrir_2')}</b>`;
  phNote.dataset.id = n === 1 ? id : ids.every(phIsRep) ? 'unread' : ids.some(phIsRep) || ids.includes(BOX_ID) ? '' : PH_DOCS; phNote.hidden = false;
  clearTimeout(phNoteTimer); phNoteTimer = setTimeout(() => { phNote.hidden = true; }, 12000);
  phRender();
}
// Visible part of the screen (keyboard open): the console and panels stay within it, the thread stays at the bottom
function phViewport() {
  const vv = window.visualViewport, root = document.documentElement;
  if (!isPhone() || !vv) { root.style.removeProperty('--vvh'); root.style.removeProperty('--vvt'); root.classList.remove('kb'); return; }
  const atBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 60;
  root.style.setProperty('--vvh', vv.height + 'px');
  root.style.setProperty('--vvt', vv.offsetTop + 'px');
  root.classList.toggle('kb', innerHeight - vv.height > 120);
  if (atBottom) requestAnimationFrame(() => { chatEl.scrollTop = chatEl.scrollHeight; });
}
function phMode() {
  const on = isPhone();
  if (on) winFull(null); // the phone layout moves the windows into its own panel, which fills the screen
  document.documentElement.classList.toggle('phone', on);
  msgEl.rows = on ? 1 : 2;
  if (!on) { phMenuClose(); phNote.hidden = true; phStack.length = 0; phRender(true); applyView(); }
  if (D) renderMachines(); // the list of the machines and their panels are drawn differently
  phViewport();
}

function phoneInit() {
  PH_ICON.talk = WIN_ICO.talk; // set by talkInit(), after this file is read
  addEventListener('popstate', (e) => {
    phMenuClose();
    const n = e.state?.ph || 0;
    if (phStack.length > n) { phStack.length = n; phRender(true); phUp(); }
  });
  $('#ph-back').onclick = phBack;
  $('#ph-close').onclick = () => { const id = phStack.at(-1); if (id && wins[id]) { closeWin(id); phBack(); } };
  phQ.onclick = phPending;
  $('#ph-pin').onclick = () => { const id = phStack.at(-1); if (id === peekId) { wins[id].pin = true; peekKeep(id); } };
  $('#ph-file').onclick = () => { const id = phStack.at(-1); if (id && wins[id]) phFileOpen(id); };
  $('#ph-menu-btn').onclick = () => (phMenu.hidden ? phMenuOpen() : phMenuClose());
  phMenu.addEventListener('click', (e) => {
    if (e.target === phMenu) return phMenuClose(); // voile
    const b = e.target.closest('[data-ph]'); if (!b) return;
    const a = b.dataset.ph;
    if (a === 'close') return phMenuClose();
    if (a.startsWith('file:')) return phFileTo(a.slice(5));
    if (a === 'file-new') { const id = phFiling; phFiling = null; phMenuClose(); if (!id || !wins[id]) return; wins[id].pin = true; phBack(); const nb = mbNew(...worldAt(vp.clientWidth / 2, vp.clientHeight / 2)); boxStore(id, nb, 0); phRender(true); return; }
    if (a === 'file-out') { const id = phFiling, w = mbWhere(id); phMenuClose(); if (w) { mbOp({ op: 'out', id: mbIdOf(w), key: id }); toast(i18n.t('ui.retiree_de_la_boite')); } return; }
    phAct(a);
  });
  phSheet.addEventListener('click', phListClick);
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || !isPhone() || !dpEl.hidden || tipFor) return;
    if (!phMenu.hidden) phMenuClose(); else phBack();
  });
  phNote.onclick = () => { phNote.hidden = true; const id = phNote.dataset.id; if (!id) phMenuOpen(); else if (id === 'unread') phHistOpen(id); else if (phIsRep(id)) openReportWin(id.slice(2)); else if (PH_LISTS.has(id) || objs.has(id)) phOpen(id); };
  window.visualViewport?.addEventListener('resize', phViewport);
  window.visualViewport?.addEventListener('scroll', phViewport);
  phoneMQ.addEventListener('change', phMode);
  phMode();
}
