'use strict';
/* MaestroDesk: pieces shared by the windows of the desk: kinds of window (WIN_KINDS), icon tile of the title
   bar (WIN_ICO, winTile), microphone of a dictable field (dictKit, dictField) and kinds of these fields (DICT_KINDS).
   Loaded before the win-*.js files and app.js, whose names it uses at the call only; app.js calls deskUiInit(). */

// Window type icon, in a tile at the start of the title bar; led: state in the corner
const WIN_ICO = {
  meet: '<path d="M14 9V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v5a2 2 0 0 0 2 2h1v3l3.5-3"/><path d="M10 11a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-1v3l-4-3h-2a2 2 0 0 1-2-2z"/>',
  dec: '<path d="M12 21v-7M12 14L6 8V4M12 14l6-6V4"/><path d="M3.5 6.5 6 4l2.5 2.5M15.5 6.5 18 4l2.5 2.5"/>',
  quest: '<path d="M21 12a8.5 8.5 0 0 1-12.4 7.6L3.5 21l1.4-4.6A8.5 8.5 0 1 1 21 12z"/><path d="M9.8 9.6a2.3 2.3 0 1 1 3.2 2.1c-.6.3-1 .8-1 1.5v.3M12 16.5h.01"/>',
  task: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M7 9.5l3 2.5-3 2.5M12.5 15H17"/>',
  report: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 13l2 2 4-4"/>',
  pile: '<rect x="4" y="9" width="16" height="11" rx="2"/><path d="M6 6h12M8 3h8"/>',
  doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h4"/>',
  img: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.6"/><path d="M21 16l-5-5-9 9"/>',
  code: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M10.5 12 8.5 14l2 2M13.5 12l2 2-2 2"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  hist: '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
  mem: '<path d="M12 5.5a3 3 0 0 0-5.4-1.8A3 3 0 0 0 3.8 7.6a3.4 3.4 0 0 0 .4 6A3.4 3.4 0 0 0 7.6 19a2.8 2.8 0 0 0 4.4.9z"/><path d="M12 5.5a3 3 0 0 1 5.4-1.8 3 3 0 0 1 2.8 3.9 3.4 3.4 0 0 1-.4 6 3.4 3.4 0 0 1-3.4 5.4 2.8 2.8 0 0 1-4.4.9"/><path d="M12 5.5v14.4"/>',
  note: '<path d="M5 4h14v10l-6 6H5z"/><path d="M13 20v-6h6"/>',
  mm: '<rect x="9" y="10" width="6" height="4" rx="1"/><rect x="2" y="4" width="5" height="3" rx="1"/><rect x="17" y="4" width="5" height="3" rx="1"/><rect x="17" y="17" width="5" height="3" rx="1"/><path d="M9 11c-2 0-2-5.5-2-5.5M15 11c2 0 2-5.5 2-5.5M15 13c2 0 2 5.5 2 5.5"/>',
  upd: '<circle cx="12" cy="12" r="9"/><path d="M12 16.5v-9M8.5 11 12 7.5l3.5 3.5"/>',
};
const winTile = (k, led) => `<span class="wtile" data-ico="${k}" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${WIN_ICO[k]}</svg>${led ? '<span class="led"></span>' : ''}</span>`;
// ---------- kinds of window of the core (docs/desk-layout.md#kinds-of-window) ----------
// WIN_KINDS[type] = {…}, declared once by the file that holds the window; read by app.js, phone.js and phone-menu.js, which have no list
// of their own. type: value of `type` in the layout, never renamed. A module declares its windows with desk.window (MOD.types).
//   id: window id of a kind with a single window; pfx: start of the ids otherwise (also refused to the modules)
//   restore(id, w): opens the window again from its entry of the layout; close(id): its own cleanup, before the element goes
//   each(), poll(key): keys of the open ones, each drawn again at every poll; wake(id): read again when the window comes back in sight
//   title: short title; name(w): full one (else the name kept in the layout); icon: name in WIN_ICO
//   memo: place and size kept after closing
// Phone: tool: tool of the menu, not a content of "Open documents"; docs: false = not in "Open documents" either; stay: no "Close"
//   in the bar of its panel; open(): opened by the menu; tile {at, show(), sub(), n(), tip()}: its tile, at = place among
//   the others (phMenuHtml); panel(): run when its panel is shown; panelTitle(): title of the bar when it changes
// Only functions here: the names of app.js do not exist yet when this file and the win-*.js are read.
const WIN_KINDS = Object.create(null); // no prototype: the type comes from a file
// Windows "To decide" (AD_ID) and "To do" (AF_ID), gallery keys g:<message> (GAL_PFX): declared early, read by closeWin / boxWin
const AD_ID = 'ad', AF_ID = 'af', GAL_PFX = 'g:';
// Kind of a window: by the type of its entry, else (entry gone or without type) by its id. undefined: file, module, unknown
function winKind(id) {
  const t = wins[id]?.type;
  return t ? WIN_KINDS[t] : Object.values(WIN_KINDS).find((k) => k.id === id || (k.pfx && id.startsWith(k.pfx)));
}
function winForget(id) { delete wins[id]; delete pos[id]; } // entry that opens nothing
const MIC_SVG = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>';
// Dictation in a field (docs/modules.md#shipped-modules): same mic, Cancel and visualizer as the console, in a
// .field[data-dict=<kind>] wrapper; the target is created on first click (dictTarget). dictField: reduced field (dict-s).
const dictKit = (title) => `<canvas class="mic-viz" hidden aria-hidden="true"></canvas><button type="button" class="mic-cancel" hidden title="${i18n.t('html.annuler_la_dictee_rien_nest_envoye')}">${i18n.t('ui.annuler')}</button><button type="button" class="mic" data-state="idle" title="${title}" aria-label="${title}"${modActive('voice') ? '' : ' hidden'}>${MIC_SVG}</button>`; // no microphone without the voice module
const dictField = (kind, input) => `<div class="field dict-s${input.startsWith('<textarea') ? ' dict-ml' : ''}" data-dict="${kind}">${input}${dictKit(DICT_KINDS[kind].micTitle)}</div>${DICT_KINDS[kind].pieces ? fpStrip(input) : ''}`;
// Field kinds: to ("Dictate to the Producer", "Send to the Producer") or micTitle / okTitle; fill: Confirm puts the text in the
// field without sending (form to finish); grow: height follows the text. "[voice]" prefix: applied by the
// field's send handler when the text goes to Maestro, a worker or a session (dictPrefixOf).
const DICT_KINDS = {
  meet: { name: i18n.t('ui.le_lead'), to: i18n.t('ui.au_lead'), grow: true, pieces: true }, // pieces: fpUp, copied to the PC by the desk
  reply: { name: i18n.t('html.producer'), to: i18n.t('ui.au_producer'), grow: true, pieces: true }, // to the Producer: send(text, input)
  follow: { name: i18n.t('ui.le_lead'), to: i18n.t('ui.au_lead'), pieces: true },
  ask: { micTitle: i18n.t('ui.dicter_la_question_haiku_lit_la'), okTitle: i18n.t('ui.poser_la_question_entree') },
  aside: { micTitle: i18n.t('ui.dicter_la_question_de_laparte'), okTitle: i18n.t('ui.demander_entree') },
  subj: { micTitle: i18n.t('ui.dicter_le_sujet'), okTitle: i18n.t('ui.mettre_dans_le_champ_sujet_entree'), fill: true },
  ctx: { micTitle: i18n.t('ui.dicter_le_contexte'), okTitle: i18n.t('ui.mettre_dans_le_champ_contexte_entree'), fill: true, pieces: true },
};

// Load-time code of this file, called by app.js where it was
function deskUiInit() {
  for (const k of Object.values(DICT_KINDS)) k.micTitle ||= (i18n.t('ui.dicter') + ' ') + k.to;
}
