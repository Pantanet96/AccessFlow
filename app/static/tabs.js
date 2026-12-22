/* .user-tabs: one panel at a time (user page, profile). Without JS every panel
 * is there, one after the other.
 *
 * The first tab shown: data-start on this script (the server has something to
 * say there), else the URL hash ("#accesso", "#panel-accesso" or any id inside a
 * panel), else the last one opened (data-key; it survives a form POST).
 */
(function () {
  const me = document.currentScript.dataset;
  const tabs = Array.from(document.querySelectorAll('.user-tabs [role="tab"]'));
  if (!tabs.length) return;
  const ids = tabs.map(t => t.dataset.tab);
  function show(id, remember) {
    tabs.forEach(t => {
      const on = t.dataset.tab === id;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById('panel-' + t.dataset.tab);
      if (panel) panel.hidden = !on;
    });
    if (remember) {
      try { sessionStorage.setItem(me.key, id); } catch (e) {}
      history.replaceState(null, '', '#' + id);
    }
  }
  tabs.forEach((t, i) => {
    t.addEventListener('click', e => { e.preventDefault(); show(t.dataset.tab, true); });
    t.addEventListener('keydown', e => {
      // Tabs are links (so they work without JS): Space must activate them
      // like a button instead of scrolling the page.
      if (e.key === ' ') { e.preventDefault(); show(t.dataset.tab, true); return; }
      let next = null;
      if (e.key === 'ArrowRight') next = tabs[(i + 1) % tabs.length];
      else if (e.key === 'ArrowLeft') next = tabs[(i - 1 + tabs.length) % tabs.length];
      else if (e.key === 'Home') next = tabs[0];
      else if (e.key === 'End') next = tabs[tabs.length - 1];
      if (!next) return;
      e.preventDefault();
      next.focus(); show(next.dataset.tab, true);
    });
  });
  document.querySelectorAll('[data-tab-link]').forEach(a => a.addEventListener('click', e => {
    if (!ids.includes(a.dataset.tabLink)) return;
    e.preventDefault();
    show(a.dataset.tabLink, true);
    const target = document.querySelector(a.getAttribute('href'));
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }));
  // "#plan" (or any id inside a panel): open its tab and go there.
  function goToHash() {
    const id = location.hash.slice(1).replace(/^panel-/, '');
    if (ids.includes(id)) { show(id, true); return true; }
    const el = document.getElementById(id);
    const panel = el && el.closest('[role="tabpanel"]');
    if (!panel) return false;
    show(panel.id.replace(/^panel-/, ''), true);
    el.scrollIntoView({ block: 'center' });
    return true;
  }
  window.addEventListener('hashchange', goToHash);
  if (ids.includes(me.start)) { show(me.start, false); return; }
  if (goToHash()) return;
  let last = null;
  try { last = sessionStorage.getItem(me.key); } catch (e) {}
  show(ids.includes(last) ? last : ids[0], false);
})();
