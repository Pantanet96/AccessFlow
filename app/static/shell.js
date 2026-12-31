/* Desktop shell: the collapsible sidebar, the tooltips of its rail, the
 * account menu and the page title in the topbar. The starting state is set
 * by the inline script in base.html's <head>, before the first paint. */
(function () {
  var KEY = "accessflow.sidebar";
  var root = document.documentElement;
  var sidebar = document.getElementById("sidebar");
  var toggle = document.getElementById("sidebarToggle");
  if (!sidebar || !toggle) return;
  var wide = window.matchMedia("(min-width: 1280px)");
  var desktop = window.matchMedia("(min-width: 768px)");
  var timer = 0;

  function collapsed() { return root.dataset.sidebar === "collapsed"; }
  function saved() {
    try { return localStorage.getItem(KEY); } catch (e) { return null; }
  }
  function sync() {
    var text = collapsed() ? toggle.dataset.expand : toggle.dataset.collapse;
    toggle.setAttribute("aria-expanded", String(!collapsed()));
    toggle.setAttribute("aria-label", text);
    toggle.dataset.tip = text + (/Mac/.test(navigator.platform) ? " (⌘B)" : " (Ctrl+B)");
  }
  function set(state) {
    hideTip();
    root.classList.add("sidebar-moving");
    root.dataset.sidebar = state;
    sync();
    clearTimeout(timer);
    timer = setTimeout(function () { root.classList.remove("sidebar-moving"); }, 250);
  }
  function flip() {
    set(collapsed() ? "open" : "collapsed");
    try { localStorage.setItem(KEY, root.dataset.sidebar); } catch (e) { /* private mode */ }
  }
  toggle.addEventListener("click", flip);
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && !e.repeat &&
        e.key.toLowerCase() === "b" && desktop.matches && !document.querySelector("dialog[open]")) {
      e.preventDefault();
      flip();
    }
  });
  // Until a choice is made on this device, follow the window's width.
  wide.addEventListener("change", function () {
    if (!saved()) set(wide.matches ? "open" : "collapsed");
  });

  // Rail tooltips.
  var tip = document.createElement("div");
  tip.className = "sidebar-tip";
  tip.setAttribute("aria-hidden", "true");  // the link's own text is its name
  tip.hidden = true;
  document.body.appendChild(tip);
  function hideTip() { tip.hidden = true; }
  function showTip(e) {
    var el = e.target.closest("[data-tip]");
    if (!el || (!collapsed() && el !== toggle)) return hideTip();
    var r = el.getBoundingClientRect();
    tip.textContent = el.dataset.tip;
    tip.style.left = r.right + 14 + "px";
    tip.style.top = r.top + r.height / 2 + "px";
    tip.hidden = false;
  }
  sidebar.addEventListener("mouseover", showTip);
  sidebar.addEventListener("mouseleave", hideTip);
  sidebar.addEventListener("focusin", function (e) {
    if (e.target.matches(":focus-visible")) showTip(e);
  });
  sidebar.addEventListener("focusout", hideTip);
  sidebar.addEventListener("scroll", hideTip);

  // Account menu: a click outside or Esc closes it.
  var menu = document.getElementById("accountMenu");
  document.addEventListener("click", function (e) {
    if (menu.open && !menu.contains(e.target)) menu.open = false;
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    hideTip();
    if (menu.open) { menu.open = false; menu.querySelector("summary").focus(); }
  });

  // Topbar title: shown while the page's own heading is out of sight.
  var title = document.getElementById("topbarTitle");
  var heading = document.querySelector("main h1, main h2");
  if (title && heading && "IntersectionObserver" in window) {
    new IntersectionObserver(function (entries) {
      var e = entries[entries.length - 1];
      title.classList.toggle("is-shown", !e.isIntersecting && e.boundingClientRect.top < 100);
    }, { rootMargin: "-56px 0px 0px 0px" }).observe(heading);
  }

  sync();
})();

/* "?" explanations (_help.html): hovering and the keyboard are CSS; here the
 * tap, closing with a tap elsewhere or Esc, and opening upwards when there is
 * no room below. */
(function () {
  function place(e) {
    var help = e.target.closest && e.target.closest(".help");
    if (!help || help.contains(e.relatedTarget)) return;
    var host = help.closest(".help-host").getBoundingClientRect();
    var height = help.querySelector(".help__box").offsetHeight;
    var nav = document.getElementById("bottomnav");
    var top = document.querySelector("header");
    var below = window.innerHeight - (nav ? nav.offsetHeight : 0) - host.bottom;
    var above = host.top - (top ? top.offsetHeight : 0);
    if (height) help.classList.toggle("is-up", height > below && above > below);
  }
  document.addEventListener("mouseover", place);
  document.addEventListener("focusin", place);
  document.addEventListener("click", function (e) {
    var help = e.target.closest(".help");
    var button = e.target.closest(".help__btn");
    document.querySelectorAll(".help.is-open").forEach(function (el) {
      if (el !== help) el.classList.remove("is-open");
    });
    if (button) { help.classList.toggle("is-open"); place({ target: button }); }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    document.querySelectorAll(".help.is-open").forEach(function (el) { el.classList.remove("is-open"); });
    if (document.activeElement && document.activeElement.matches(".help__btn")) document.activeElement.blur();
  });
})();
