/* "Install the app" helpers: the home banner and the profile section.
 *
 * Everything starts hidden; this script reveals the right variant:
 *   [data-pwa="installed"]  already running as an installed app
 *   [data-pwa="prompt"]     the browser can install (Chrome/Edge/Android)
 *   [data-pwa="ios"]        iPhone/iPad: no install API, show the steps
 *   [data-pwa="other"]      anything else: point at the browser menu
 *   [data-pwa-banner]       home banner, only when installable and never
 *                           dismissed on this device (one ✕ = gone for good)
 * Taking over beforeinstallprompt also stops Chrome's own mini-infobar, so
 * the banner is the only nudge the user ever sees.
 */
(function () {
  var KEY = "af-install-banner-dismissed";
  var deferred = null;

  function standalone() {
    return window.matchMedia("(display-mode: standalone)").matches ||
      window.navigator.standalone === true;
  }
  function isIOS() {
    var ua = navigator.userAgent;
    return /iPad|iPhone|iPod/.test(ua) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }
  function dismissed() {
    try { return localStorage.getItem(KEY) === "1"; } catch (e) { return false; }
  }
  function show(sel, on) {
    document.querySelectorAll(sel).forEach(function (el) { el.hidden = !on; });
  }
  function render() {
    var inst = standalone();
    var can = !inst && deferred !== null;
    var ios = !inst && !can && isIOS();
    show('[data-pwa="installed"]', inst);
    show('[data-pwa="prompt"]', can);
    show('[data-pwa="ios"]', ios);
    show('[data-pwa="other"]', !inst && !can && !ios);
    show("[data-pwa-banner]", (can || ios) && !dismissed());
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferred = e;
    render();
  });
  window.addEventListener("appinstalled", function () {
    deferred = null;
    render();
  });
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-pwa-install]") && deferred) {
      var p = deferred;
      deferred = null;
      p.prompt();
      p.userChoice.then(render, render);
    }
    if (e.target.closest("[data-pwa-dismiss]")) {
      try { localStorage.setItem(KEY, "1"); } catch (err) { /* private mode */ }
      render();
    }
  });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", render);
  } else {
    render();
  }
})();
