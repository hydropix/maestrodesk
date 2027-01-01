// Toolbar of the console (docs/desk-header.md): every name in full, or, as soon as one does not fit, every tool as its icon
// alone. Measured with the names in place, whatever is shown now: the answer depends on the room only, so no flicker at the limit.
(() => {
  const bar = document.querySelector('.con-tools');
  // Icon alone: the tooltip and the accessible name say the name of the tool, whatever its owner wrote in them
  const named = (el) => {
    const name = el.querySelector('.tool-l')?.textContent.trim();
    if (!name) return;
    for (const a of ['title', 'aria-label']) {
      const v = el.getAttribute(a);
      if (v == null ? a === 'title' : !v.toLowerCase().includes(name.toLowerCase())) el.setAttribute(a, v ? name + ' · ' + v : name);
    }
  };
  const names = () => { if (bar.classList.contains('icons')) bar.querySelectorAll('.tool').forEach(named); };
  function fit() {
    if (!bar.clientWidth) return; // not displayed (phone): decided when it is
    bar.classList.remove('icons');
    bar.classList.toggle('icons', bar.scrollWidth > bar.clientWidth);
    names();
  }
  // The bar, then what is in the tools (names, counters): their size does not depend on the choice, so no loop. A tool that
  // appears or goes, another font or size: its name changes size, even under the icons (still laid out, only clipped)
  const size = new ResizeObserver(fit);
  const watch = () => bar.querySelectorAll('.tool>*').forEach((e) => size.observe(e)); // already observed: no effect
  size.observe(bar); watch();
  new MutationObserver((ms) => { if (ms.some((m) => m.type === 'childList')) { watch(); fit(); } else names(); })
    .observe(bar, { subtree: true, childList: true, attributes: true, attributeFilter: ['title', 'aria-label'] });
})();
