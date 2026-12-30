'use strict';
/* Maestro — common base of the desk page: element lookups, interface scale, writes only on change, escaped text,
   time strings. Loaded before the other scripts of the desk; the names of app.js and layout.js are used at the call
   only. */

const $ = (s, r = document) => r.querySelector(s);
const vp = $('#vp'), world = $('#world'), chatEl = $('#chat'), msgEl = $('#msg');
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
// Interface scale outside the map (--ui-k, CSS zoom): an element outside #world measures offsetWidth in unzoomed px
// and places left / top / right in its zoomed frame → on-screen size = offset × k, position = window px / k.
const uiK = () => window.MaestroLayout?.uiK?.() || 1;
// Scale of an out-of-map element opened from el: follows the map zoom if el is inside #world (anchorScale,
// layout.js), otherwise --ui-k. Set as inline zoom on the element; JS positions: divide by this value.
function anchorK(el) {
  const k = uiK(), L = window.MaestroLayout;
  if (!el || !L?.anchorScale || isPhone() || fullId || !world.contains(el)) return k;
  return L.anchorScale(V.z, k, window.devicePixelRatio);
}
function setUiZoom(el, k) { el.style.zoom = String(k); return k; }
// Public https address of the desk (setting `public_url`, sent by /api/state): « (host) » or nothing.
const httpsHost = () => { try { return D?.public_url ? ` (${new URL(D.public_url).host})` : ''; } catch { return ''; } };
// Writes only a value that changed: labels refreshed at every reading of /api/state (same value = no DOM write)
function setText(el, v) { v = String(v ?? ''); if (el && el.textContent !== v) el.textContent = v; }
function setProp(el, k, v) { if (el && el[k] !== v) el[k] = v; }
function setStyle(el, k, v) { if (el && el.dataset['s_' + k] !== v) { el.dataset['s_' + k] = v; el.style[k] = v; } }
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
// Time strings (durations in seconds, "il y a…", reset in…) change at every reading of /api/state while nothing
// else does. Kept out of the render guards: text wrapped in tm() (`<span class="tm">`, escaped text, no tag inside),
// time-dependent title / aria-label carried by an element marked `data-tm`. tmKey = the HTML without them (what
// decides a rewrite); tmPatch = same structure → those texts / attributes updated in place (no node recreated).
const tm = (s) => `<span class="tm">${s}</span>`;
const tmKey = (html) => html.replace(/(<span class="tm">)[^<]*(<\/span>)/g, '$1$2')
  .replace(/<[^>]*\sdata-tm[\s>][^>]*>/g, (tag) => tag.replace(/\s(?:title|aria-label)="[^"]*"/g, ''));
const TM_SEL = '.tm,[data-tm]', TM_ATTRS = ['title', 'aria-label'];
function tmPatch(root, html) {
  const tpl = document.createElement('template'); tpl.innerHTML = html; // inert: no image loaded, no script
  const nu = tpl.content.querySelectorAll(TM_SEL), old = root.querySelectorAll(TM_SEL);
  if (nu.length !== old.length) return false;
  const kind = (e) => e.tagName + (e.classList.contains('tm') ? '.tm' : '') + (e.hasAttribute('data-tm') ? '[tm]' : '');
  for (let i = 0; i < nu.length; i++) if (kind(nu[i]) !== kind(old[i])) return false; // not the same structure: nothing written
  for (let i = 0; i < nu.length; i++) {
    const n = nu[i], o = old[i];
    if (n.classList.contains('tm')) setText(o, n.textContent);
    if (n.hasAttribute('data-tm')) for (const a of TM_ATTRS) { const v = n.getAttribute(a); if (v == null) o.removeAttribute(a); else if (o.getAttribute(a) !== v) o.setAttribute(a, v); }
  }
  return true;
}
const ZMIN = 0.15, ZMAX = 2;
