'use strict';
/* Texts of the desk (docs/i18n.md#desk). Served by web/app.py (render_page), which puts in place of
   the slot below the ui.* / html.* / lang.* texts of the `lang` setting (en, then fr, fill the gaps), the language, the Intl
   locale, the forms of a recommendation (dispatch/decision_card.py) and the strict flag (MAESTRO_I18N_STRICT, set by tests/run.sh). Loaded first, synchronously, before theme.js.
   i18n.t with a key and arguments: `{0}`, `{1}`... replaced by args (one pass, like dispatch/i18n.py); an unknown key renders
   as the key itself and warns once (console.error in strict mode, so that browser tests catch it).
   The name is i18n, not t: app.js has many local variables called t. Modules get it as desk.t (Maestro.modules). */
var i18n = (function () {
  const DATA = /*I18N_DATA*/null || { lang: 'en', locale: 'en-GB', strict: false, texts: {}, markers: {}, rec: {} };
  const warned = new Set();
  function report(msg) {
    if (warned.has(msg)) return;
    warned.add(msg);
    (DATA.strict ? console.error : console.warn)('i18n: ' + msg);
  }
  function t(key, ...args) {
    const s = DATA.texts[key];
    if (s == null) { report('unknown key ' + key); return key; }
    return s.replace(/\{(\d+)\}/g, (m, i) => {
      if (+i < args.length) return String(args[+i]);
      report('key ' + key + ' needs argument ' + i);
      return m;
    });
  }
  const has = (key) => DATA.texts[key] != null;
  // Protocol markers (dispatch/i18n.py MARKERS, docs/i18n.md#protocol-markers): marker(name, arg) = form to write in
  // the current language ("[attachment: " + arg + "]"...); markerRe(name) = regex source matching every form (readers
  // accept both languages, whatever lang).
  const MK = DATA.markers || {};
  function marker(name, arg) {
    const m = MK[name];
    if (!m) { report('unknown marker ' + name); return ''; }
    return arg == null ? m.w : m.w + arg + m.end;
  }
  const markerRe = (name, word) => (MK[name] ? (word ? MK[name].rw : MK[name].re) : '(?!)'); // word: "FILE" without its colon
  // Plural form for a count: fr 0 and 1 singular (same as the old `n > 1` tests), en only 1 singular.
  // Use: i18n.many(n) ? (key of the plural text) : (key of the singular text), both called with n
  let rules;
  try { rules = new Intl.PluralRules(DATA.locale); } catch (e) { rules = new Intl.PluralRules('en-GB'); }
  const many = (n) => rules.select(Number(n) || 0) !== 'one';
  // Regex of a recommendation written in a text, by name (decision-parse.js): the ones the server reads with
  function rec(name) {
    try { return new RegExp(DATA.rec?.[name] || '(?!)'); } catch (e) { report('recommendation ' + name + ': ' + e.message); return /(?!)/; }
  }
  return Object.freeze({ t, has, many, marker, markerRe, rec, lang: DATA.lang, locale: DATA.locale });
})();
