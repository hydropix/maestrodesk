'use strict';
/* Maestro — in-place update of a desk element (docs/pitfalls.md: flicker). domPatch(el, html) makes the children of
   el those of html while keeping every node that stays: same position and same tag → attributes and texts patched,
   children compared in turn. Only the nodes that really differ are created or removed, so a window rewritten by a
   periodic render keeps its elements, its images (no reload, no blank frame on a GPU browser), its scroll and its
   focus. Used instead of `el.innerHTML = html` by every periodic render of the desk (app.js, horloge.js).
   Loaded before horloge.js and app.js. One global: domPatch. */
const domPatch = (() => {
  const tpl = document.createElement('template'); // inert: nothing loaded or run while parsing
  const same = (a, b) => a.nodeType === b.nodeType && (a.nodeType !== 1 || a.tagName === b.tagName);
  function attrs(a, b) {
    let ch = false;
    for (let i = a.attributes.length - 1; i >= 0; i--) {
      const n = a.attributes[i].name;
      if (n === 'open' && b.hasAttribute('data-keep')) continue; // <details data-keep>: opened by the user, stays open
      if (!b.hasAttribute(n)) { a.removeAttribute(n); ch = true; }
    }
    for (const at of b.attributes) if (a.getAttribute(at.name) !== at.value) { a.setAttribute(at.name, at.value); ch = true; }
    return ch;
  }
  function node(a, b) {
    if (a.nodeType !== 1) { if (a.nodeValue !== b.nodeValue) { a.nodeValue = b.nodeValue; return true; } return false; }
    const ch = attrs(a, b);
    return kids(a, b) || ch;
  }
  function kids(a, b) {
    let ch = false, x = a.firstChild, y = b.firstChild;
    while (y) {
      const ny = y.nextSibling;
      if (!x) { a.appendChild(y); ch = true; } // new at the end
      else if (same(x, y)) { if (node(x, y)) ch = true; x = x.nextSibling; }
      else { const nx = x.nextSibling; a.replaceChild(y, x); ch = true; x = nx; } // other kind of node: replaced
      y = ny;
    }
    while (x) { const nx = x.nextSibling; a.removeChild(x); ch = true; x = nx; } // gone at the end
    return ch;
  }
  // true when something was written
  return function domPatch(el, html) {
    if (!el) return false;
    tpl.innerHTML = html;
    const ch = kids(el, tpl.content);
    tpl.innerHTML = '';
    return ch;
  };
})();
