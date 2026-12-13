'use strict';
/* Light / dark theme. Loaded synchronously in the <head> (the CSP forbids inline script)
   to set data-theme before the first render: no flash. Without a stored choice, follow the
   system setting (prefers-color-scheme), even if it changes while the page is open. */
(function () {
  var KEY = 'maestro-theme';
  var mq = window.matchMedia('(prefers-color-scheme: light)');
  var root = document.documentElement;
  function stored() { try { var v = localStorage.getItem(KEY); return v === 'light' || v === 'dark' ? v : null; } catch (e) { return null; } }
  function apply(t) {
    root.setAttribute('data-theme', t);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'light' ? '#efe9df' : '#1c1d20');
    var b = document.getElementById('theme-btn');
    if (b) { var l = t === 'light' ? i18n.t('ui.passer_au_theme_sombre') : i18n.t('ui.passer_au_theme_clair'); b.setAttribute('aria-label', l); b.title = l; }
  }
  apply(stored() || (mq.matches ? 'light' : 'dark'));
  var follow = function () { if (!stored()) apply(mq.matches ? 'light' : 'dark'); };
  if (mq.addEventListener) mq.addEventListener('change', follow); else if (mq.addListener) mq.addListener(follow);
  document.addEventListener('DOMContentLoaded', function () { apply(root.getAttribute('data-theme')); });
  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('#theme-btn')) return;
    var t = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    try { localStorage.setItem(KEY, t); } catch (err) { /* private browsing: the choice holds for the page */ }
    apply(t);
  });
})();
