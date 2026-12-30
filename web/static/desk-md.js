'use strict';
/* Maestro — Markdown shown on the desk: messages, code blocks, questions, documents. All text is escaped.
   Loaded before app.js, whose names it uses at the call only. */

function inline(s) {
  const codes = [];
  return esc(s)
    .replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*(?![\s*])([^*\n]*?[^\s*])\*(?![*\w])/g, '$1<em>$2</em>') // *italic* (not "2 * 3", nor "*.py")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}
// Code block (```…```): wrapper with a "copy" button (click handled by copyClick, further down)
const CP_ICON = '<svg class="cp-i" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2.5"/><path d="M5 15V6.5A2.5 2.5 0 0 1 7.5 4H15"/></svg>' +
  '<svg class="cp-ok" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
// A fence whose whole info string is `run:<machine>` is marked data-run / data-n (n = index among the run blocks of
// the text): the `run` module adds its button there (docs/run.md). Same rule as modules/run/web.py (blocks).
const RUN_MARK = /^run:([\w.-]{1,40})$/;
const codeBlock = (pre, run) => `<div class="cb"${run ? ` data-run="${esc(run[0])}" data-n="${run[1]}"` : ''}>${pre}<button type="button" class="cb-copy" title="${i18n.t('ui.copier')}" aria-label="${i18n.t('ui.copier_le_bloc')}">${CP_ICON}</button></div>`;
function md(src) {
  let html = '', info = '', runs = 0;
  // Split with the info string captured: text, info, code, info (closing fence), text, info, code…
  String(src).split(/```([^\n]*)\n?/).forEach((part, i) => {
    if (i % 2) { info = part; return; }
    if (i % 4 === 2) {
      const m = RUN_MARK.exec(info.trim());
      html += codeBlock(`<pre>${esc(part.replace(/\n$/, ''))}</pre>`, m && [m[1], runs++]);
      return;
    }
    for (const para of part.split(/\n{2,}/)) {
      if (!para.trim()) continue;
      const lines = para.split('\n');
      if (lines.every((l) => l.trim().startsWith('|'))) { html += `<pre>${esc(para)}</pre>`; continue; }
      if (lines.length === 1 && /^#{1,4} /.test(lines[0])) { html += `<h3>${inline(lines[0].replace(/^#+ /, ''))}</h3>`; continue; }
      html += '<p>' + lines.map((l) => inline(l.replace(/^(\s*)[-*] /, '$1• ').replace(/^#{1,4} /, ''))).join('\n') + '</p>';
    }
  });
  return html;
}
// Questions and decisions: same rendering as Maestro's messages. Options written on a
// single line ("A: … / B: …", "A) … B) …", "1) … 2) …") each go on its own line.
function splitOptions(line) {
  if (/(^|\s)A ?: \S/.test(line) && /(^|\s)B ?: \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[A-F] ?: \S)/g, '\n');
  if (/(^|\s)A\) \S/.test(line) && /(^|\s)B\) \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[A-H]\) \S)/g, '\n');
  if (/(^|\s)1\) \S/.test(line) && /(^|\s)2\) \S/.test(line)) line = line.replace(/\s*[/·;,|]?\s+(?=[1-9]\) \S)/g, '\n');
  return line;
}
const qMd = (s) => md(String(s).trim().split('\n').map(splitOptions).join('\n'));
// Full Markdown for the "document" window: all the file's HTML is escaped, only our
// own tags are produced; links active only for http(s).
function mdInline(s) {
  const codes = [];
  const a = (href, txt) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${txt}</a>`;
  return esc(s)
    .replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`)
    .replace(/!?\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, h) => a(h, t))
    .replace(/!?\[([^\]]+)\]\(([^)\s]+)\)/g, '<span class="md-ref" title="$2">$1</span>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?])/g, (_, p, h) => p + a(h, h))
    .replace(/\*\*(.+?)\*\*|__(.+?)__/g, (_, x, y) => `<strong>${x ?? y}</strong>`)
    .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?![*\w])/g, '$1<em>$2</em>')
    .replace(/(^|\s)_(?!\s)(.+?)_(?=\s|$|[.,;:!?)])/g, '$1<em>$2</em>')
    .replace(/~~(.+?)~~/g, '<del>$1</del>')
    .replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}
const MD = {
  fence: /^\s{0,3}(`{3,}|~{3,})/, head: /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/, hr: /^\s{0,3}([-*_])(\s*\1){2,}\s*$/,
  item: /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/, quote: /^\s{0,3}>\s?/, sep: /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/,
};
const mdCells = (l) => l.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, '|'));
function mdDoc(src) {
  const L = String(src).replace(/\r\n?/g, '\n').split('\n');
  let html = '', i = 0;
  const isTable = (j) => L[j]?.includes('|') && MD.sep.test(L[j + 1] || '') && L[j + 1].includes('-');
  const starts = (j) => MD.fence.test(L[j]) || MD.head.test(L[j]) || MD.hr.test(L[j]) || MD.item.test(L[j]) || MD.quote.test(L[j]) || isTable(j);
  while (i < L.length) {
    const l = L[i];
    let m;
    if (!l.trim()) { i++; continue; }
    if ((m = MD.fence.exec(l))) {
      const code = [];
      for (i++; i < L.length && !L[i].trimStart().startsWith(m[1]); i++) code.push(L[i]);
      i++;
      html += codeBlock(`<pre><code>${esc(code.join('\n'))}</code></pre>`);
    } else if ((m = MD.head.exec(l))) {
      html += `<h${m[1].length}>${mdInline(m[2])}</h${m[1].length}>`; i++;
    } else if (MD.hr.test(l)) {
      html += '<hr>'; i++;
    } else if (isTable(i)) {
      const al = mdCells(L[i + 1]).map((c) => (c.endsWith(':') ? (c.startsWith(':') ? 'center' : 'right') : ''));
      const row = (cells, tag) => '<tr>' + cells.map((c, k) => `<${tag}${al[k] ? ` style="text-align:${al[k]}"` : ''}>${mdInline(c)}</${tag}>`).join('') + '</tr>';
      html += '<div class="md-table"><table><thead>' + row(mdCells(l), 'th') + '</thead><tbody>';
      for (i += 2; i < L.length && L[i].includes('|') && L[i].trim(); i++) html += row(mdCells(L[i]), 'td');
      html += '</tbody></table></div>';
    } else if (MD.quote.test(l)) {
      const q = [];
      for (; i < L.length && L[i].trim() && (MD.quote.test(L[i]) || !starts(i)); i++) q.push(L[i].replace(MD.quote, ''));
      html += `<blockquote>${mdDoc(q.join('\n'))}</blockquote>`;
    } else if (MD.item.test(l)) {
      // Nested lists from indentation; continuation lines attached to the current item
      const st = [];
      for (; i < L.length; i++) {
        const t = L[i];
        if (!t.trim()) { if (MD.item.test(L[i + 1] || '') || /^\s{2,}\S/.test(L[i + 1] || '')) continue; break; }
        const it = MD.item.exec(t);
        if (!it) {
          if (/^\s/.test(t) || !starts(i)) { html += ' ' + mdInline(t.trim()); continue; }
          break;
        }
        let ind = it[1].replace(/\t/g, '    ').length;
        const top = st[st.length - 1];
        if (top && ind > top.ind && ind < top.ind + 2) ind = top.ind;
        const ol = /\d/.test(it[2]), n = parseInt(it[2], 10), tag = ol ? 'ol' : 'ul';
        // Deeper level, or same level but another list type: we close
        const deeper = () => st[st.length - 1].ind > ind || (st[st.length - 1].ind === ind && st[st.length - 1].tag !== tag);
        while (st.length && deeper()) html += '</li></' + st.pop().tag + '>';
        if (st.length && st[st.length - 1].ind >= ind) html += '</li>';
        else {
          html += ol ? `<ol${n !== 1 ? ` start="${n}"` : ''}>` : '<ul>';
          st.push({ ind, tag });
        }
        const task = /^\[([ xX])\]\s+(.*)$/.exec(it[3]);
        html += task ? `<li class="md-task"><span class="md-box" aria-hidden="true">${task[1] === ' ' ? '☐' : '☑'}</span> ${mdInline(task[2])}` : `<li>${mdInline(it[3])}`;
      }
      while (st.length) html += '</li></' + st.pop().tag + '>';
    } else {
      const p = [];
      for (; i < L.length && L[i].trim() && (!p.length || !starts(i)); i++) p.push(L[i].trim());
      html += '<p>' + p.map(mdInline).join(' ') + '</p>';
    }
  }
  return html;
}
