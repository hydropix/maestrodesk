'use strict';
/* Maestro — reading of the questions: options, recommendation and sub-questions written in a text, answers chosen.
   Loaded after desk-md.js and before app.js, whose names it uses at the call only. */

// Option written on its own line (after splitOptions): "A : …", "A) …", "1) …", "- B : …",
// short label before "—", detail after; "(recommended)" marks the suggested option.
const OPT_LINE = /^\s*(?:[-*•]\s+)?\**([A-H]|[1-9])\**\s?[):]\**\s+(\S.*)$/;
const REC_MARK = /\s*[([]\s*(?:option\s+)?(?:[Rr]ecommand[ée]e?|[Mm]a recommandation|[Mm]y recommendation|[Rr]ecommended|[Cc]onseill[ée]e?)\s*[)\]]|\s+[—–-]\s+(?:[Rr]ecommand[ée]e?|[Rr]ecommended|[Mm]a recommandation|[Mm]y recommendation)\s*$/;
// In English "A" is also a word, and a number counts things ("Recommendation: A new layout", "I recommend 2 passes"): not an option
const REC_NOT = String.raw`(?!\(?\**(?:A|[1-9])\s+(?!(?:because|since|as|for|if|unless|then|and|or|but|is|now|first|with)\b)[a-z])`;
const REC_EN = String.raw`(?:[Rr]ecommendation\**\s*(?:is\b|:)|I(?:[’']d| would)? recommend\b:?|[Rr]ecommended(?: option)?\**\s*(?:is\b|:))\**\s*(?:option\s+)?` + REC_NOT;
const REC_REF = new RegExp(String.raw`(?:(?:[Rr]ecommandation|[Rr]ecommand[ée]e?|[Mm]a recommandation|[Jj]e recommande|[Jj]e conseille)\s*(?:est\s*)?:?\s*(?:l[’']option\s*)?|${REC_EN})\(?\**([A-H1-9])\b`);
const REC_TAIL = new RegExp(String.raw`[.;,]?\s+((?:(?:[Rr]ecommandation|[Rr]ecommand[ée]e?|[Mm]a recommandation|[Jj]e recommande|[Jj]e conseille)\s*:?\s*|(?:[Mm]y )?${REC_EN})\(?\**[A-H1-9]\b.*)$`);
// Recommendation sentence in a question's text: line "Recommandation : …" or end of sentence
// "… ? Recommandation : A, parce que …" → taken out of the text, shown on its own line (.l-reco).
const REC_LINE = new RegExp(String.raw`^\s*[-*•>]?\s*\**(?:(?:[Mm]a )?[Rr]ecommandation\**\s*:\s*\**\s*|(?:[Mm]y )?[Rr]ecommendation\**\s*:\s*\**\s*${REC_NOT})(\S.*)$`);
const REC_SENT = new RegExp(String.raw`([.!?])\s+(?:(?:[Mm]a )?[Rr]ecommandation\s*:\s*|(?:[Mm]y )?[Rr]ecommendation\s*:\s*${REC_NOT})(\S.*)$`);
const optSplit = (s) => s.match(/^(.+?)\s+[—–]\s+(.+)$/) || s.match(/^(.+?)\s+-\s+(.+)$/);
// The button already shows the letter: "A — Red", "A · Red", "A : Red" under button A → "Red". Only the button's own letter,
// followed by one of these signs and a space ("A new look", "A/B test", "C:\\dir", "B — …" under A: untouched)
function noKey(key, s) {
  const m = String(s).match(/^\s*\**([A-H])\**\s*[—–·:]\**\s+(\S.*)$/s);
  return m && m[1] === key ? m[2] : s;
}
// Options as the server read them (`card`, dispatch/decision_card.py): letter written in the label given to the button,
// label cleaned, one recommendation. Another number of options (older server, texts read otherwise): the page's own
function cardOpts(card, opts) {
  if (!opts.length || card?.options?.length !== opts.length) return opts;
  return opts.map((o, i) => {
    const c = card.options[i];
    return { ...o, key: c.key, label: c.label, desc: c.description, mark: c.mark || '', rec: c.key === card.recommended };
  });
}
function optOf(key, s) {
  const rec = REC_MARK.test(s);
  s = noKey(key, s.replace(REC_MARK, '').trim()); // before the split: "A — Red — warmer" is not the label "A"
  const m = optSplit(s);
  return { key, label: m ? m[1].trim() : s, desc: m ? m[2].trim() : '', rec };
}
// Letters of the option lines that follow one another from line i (blank and recommendation lines skipped), in the order written
// ("B : …" then "A : …"), when they are exactly A, B, C… or 1, 2, 3…; otherwise null: options read in order only
function optRun(lines, i) {
  const keys = [];
  for (; i < lines.length; i++) {
    const m = lines[i].match(OPT_LINE);
    if (m) keys.push(m[1]); else if (lines[i].trim() && !REC_LINE.test(lines[i])) break;
  }
  const base = /\d/.test(keys[0]) ? 49 : 65;
  return keys.length > 1 && [...keys].sort().every((k, j) => k.charCodeAt(0) === base + j) ? keys : null;
}
// Text → { text (without the option lines), opts[], subs[] }; a sequence "1) … ? 2) … ?" is a
// list of sub-questions (each Yes / No), not options. Fewer than 2 options: none.
function parseQuestion(src) {
  const lines = String(src || '').trim().split('\n').map(splitOptions).join('\n').split('\n');
  const opts = [], rest = [];
  let first = null, closed = false, reco = '', run = null;
  for (const [i, l] of lines.entries()) {
    const m = !closed && l.match(OPT_LINE);
    if (m && !first) run = optRun(lines, i);
    const want = run ? run[opts.length] : first && String.fromCharCode(first.charCodeAt(0) + opts.length);
    if (m && (first || run ? m[1] === want : m[1] === 'A' || m[1] === '1')) {
      // "B) Postgres. Ma recommandation : B": the recommendation sentence goes back to the text
      const tail = m[2].match(REC_TAIL);
      first = first || m[1]; opts.push(optOf(m[1], tail ? m[2].slice(0, tail.index) : m[2]));
      if (tail) { const r = tail[1].match(REC_LINE); if (r) reco = r[1]; else rest.push(tail[1]); }
      continue;
    }
    const r = l.match(REC_LINE), sent = !r && l.match(REC_SENT);
    if (r) { reco = r[1]; continue; }
    if (sent) { reco = sent[2]; rest.push(l.slice(0, sent.index + 1)); continue; }
    if (first && l.trim()) closed = true;
    rest.push(l);
  }
  if (opts.length < 2) { // not an option list: whole text, except the recommendation sentence
    const text = lines.filter((l) => !REC_LINE.test(l)).map((l) => { const m = l.match(REC_SENT); return m ? l.slice(0, m.index + 1) : l; });
    return { text: text.join('\n').trim(), opts: [], subs: [], reco };
  }
  const text = rest.join('\n').trim();
  if (/\d/.test(first) && opts.every((o) => /\?\s*$/.test([o.label, o.desc].filter(Boolean).join(' — ')))) {
    return { text, opts: [], subs: opts.map((o) => ({ key: o.key, text: [o.label, o.desc].filter(Boolean).join(' — ') })), reco };
  }
  const ref = text.match(REC_REF)?.[1] || recKey(reco);
  if (ref && !opts.some((o) => o.rec)) opts.forEach((o) => { o.rec = o.key === ref; });
  return { text, opts, subs: [], reco };
}
// Registry: field `options` [{label, description}] (otherwise extracted from the text); `recommended` =
// index (0 = first), letter or label; failing that, the recommendation starting with the letter.
function loopOptions(l) {
  if (!Array.isArray(l.options) || l.options.length < 1) {
    const p = parseQuestion(l.question);
    if (!p.opts.length) return { text: p.subs.length ? String(l.question || '') : p.text, opts: [], reco: p.reco }; // sub-questions: whole text
    if (p.opts.length && l.recommendation && !p.opts.some((o) => o.rec)) {
      const k = recKey(l.recommendation);
      p.opts.forEach((o) => { o.rec = o.key === k; });
    }
    return { text: p.text, opts: p.opts, reco: p.reco };
  }
  const opts = l.options.slice(0, 8).map((o, i) => {
    const key = String.fromCharCode(65 + i);
    return { ...(typeof o === 'string' ? optOf(key, o) : { key, label: noKey(key, String(o?.label || '')), desc: String(o?.description || ''), rec: false }), i, img: !!o?.has_image };
  }).filter((o) => o.label); // i: index of the option on the server (GET /api/loop/image), img: it has a picture
  const r = l.recommended;
  const hit = typeof r === 'number' ? opts[r]
    : typeof r === 'string' && r.trim() ? opts.find((o) => o.key === r.trim().toUpperCase() || [o.label, String(l.options[o.i]?.label ?? l.options[o.i])].some((x) => x.trim().toLowerCase() === r.trim().toLowerCase()))
      : opts.find((o) => o.key === recKey(l.recommendation));
  if (hit) hit.rec = true;
  return { text: String(l.question || ''), opts };
}
const recKey = (s) => (String(s || '').match(/^\s*\**\(?([A-H])\b(?![’'])/) || String(s || '').match(REC_REF) || [])[1];

const qAnswered = new Map(); // section id → {a: answer sent from this device, sig: question answered}
// Answer sent to THIS question: an item re-posted under the same id (text, options or recommendation
// changed — e.g. `audit-reprise` of 2026-12-08) is not answered; closed decision → forgotten (autoDecs)
// Same fingerprint as the server's mark (`dsig` of the card), so that a card it gives back (reasked) is never greyed:
// a description or the recommended option alone may change. Without dsig (old server): the text shown.
const qSig = (s) => s.dsig || JSON.stringify([s.text, s.opts.map((o) => o.label), s.reco || '']);
const qDone = (s) => { const e = qAnswered.get(s.id); return e && e.sig === qSig(s) ? e.a : ''; };
const qPicks = new Map();    // section id → checked choice (multi-question card)
const qCards = {};           // card key → model (for clicks)
const ansOf = (o) => `${o.key} — ${o.label}`;
// Answers that are the label of an option (written by a task or the Producer), not typed by the user: `external` of send()
const extAns = (secs, ids) => ids.filter(([id, a]) => secs.find((s) => s.id === id)?.opts.some((o) => ansOf(o) === a)).map(([, a]) => a);
