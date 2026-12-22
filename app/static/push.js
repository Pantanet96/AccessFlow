/* Push notifications on this device: the profile section, the silent check-in
 * after a sign-in, and turning them off on sign-out.
 *
 * localStorage "accessflow.push" = {user, endpoint} means "this user turned them
 * on here". The server has the last word: a device removed from the profile (even
 * from another one) answers active:false and is switched off here too.
 */
(function () {
  var me = document.currentScript.dataset;
  var KEY = "accessflow.push";
  var supported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

  function saved() {
    try {
      var v = JSON.parse(localStorage.getItem(KEY));
      return v && v.user === me.user ? v : null;
    } catch (e) { return null; }
  }
  function save(endpoint) {
    try {
      if (endpoint) localStorage.setItem(KEY, JSON.stringify({ user: me.user, endpoint: endpoint }));
      else localStorage.removeItem(KEY);
    } catch (e) { /* private mode */ }
  }
  function post(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(data)
    }).then(function (r) {
      if (!r.ok || r.redirected) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }
  function serverKey() {
    return fetch("/push/key", { credentials: "same-origin" }).then(function (r) {
      if (!r.ok || r.redirected) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      var s = atob(d.key.replace(/-/g, "+").replace(/_/g, "/"));
      return Uint8Array.from(s, function (c) { return c.charCodeAt(0); });
    });
  }
  function sameKey(sub, key) {
    var k = sub.options && sub.options.applicationServerKey;
    if (!k) return true; // not exposed by this browser: assume it still fits
    k = new Uint8Array(k);
    return k.length === key.length && k.every(function (b, i) { return b === key[i]; });
  }
  function worker() {
    return navigator.serviceWorker.register("/sw.js").then(function () {
      return navigator.serviceWorker.ready;
    });
  }
  // The current subscription, made anew if missing or tied to an old server key.
  function subscribe(reg, key) {
    return reg.pushManager.getSubscription().then(function (sub) {
      if (sub && sameKey(sub, key)) return sub;
      return (sub ? sub.unsubscribe() : Promise.resolve()).then(function () {
        return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      });
    });
  }
  function register(activate, retried) {
    var before = saved();
    return Promise.all([worker(), serverKey()]).then(function (r) {
      return subscribe(r[0], r[1]);
    }).then(function (sub) {
      var data = sub.toJSON();
      return post("/push/devices", {
        endpoint: data.endpoint, keys: data.keys, activate: activate,
        replaces: before && before.endpoint !== data.endpoint ? before.endpoint : null
      }).then(function (res) {
        if (res.active) { save(data.endpoint); return res; }
        if (res.expired && !retried) {
          // Dropped by the push service: get a fresh one and take its place.
          save(data.endpoint);
          return sub.unsubscribe().then(function () { return register(activate, true); });
        }
        save(null);
        return sub.unsubscribe().then(function () { return res; });
      });
    });
  }
  function turnOff() {
    var was = saved();
    save(null);
    return Promise.all([
      was ? post("/push/forget", { endpoint: was.endpoint }).catch(function () {}) : null,
      navigator.serviceWorker.getRegistration("/").then(function (reg) {
        return reg && reg.pushManager.getSubscription();
      }).then(function (sub) { return sub && sub.unsubscribe(); }).catch(function () {})
    ]);
  }

  // Signing out: this device must stop getting this person's notifications.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form.matches(".logout-form") || !supported || !saved()) return;
    e.preventDefault();
    var go = function () { form.submit(); };
    Promise.race([turnOff(), new Promise(function (ok) { setTimeout(ok, 3000); })]).then(go, go);
  });

  // Once per session of this user (a password change starts a new one).
  var granted = supported && Notification.permission === "granted";
  var checked = null;
  try { checked = sessionStorage.getItem(KEY); } catch (e) { /* private mode */ }
  var box = document.querySelector("[data-push-box]");
  var checkIn = Promise.resolve();
  if (granted && saved() && (box || checked !== me.user + "." + me.gen)) {
    checkIn = register(false).then(function (res) {
      try { sessionStorage.setItem(KEY, me.user + "." + me.gen); } catch (e) { /* idem */ }
      return res;
    }).catch(function () { /* offline or push service down: next page tries again */ });
  }
  if (!box) return;

  // ---- Profile section ----
  function show(state) {
    box.querySelectorAll("[data-push]").forEach(function (el) { el.hidden = el.dataset.push !== state; });
  }
  function note(kind) {
    box.querySelectorAll("[data-push-note]").forEach(function (el) { el.hidden = el.dataset.pushNote !== kind; });
  }
  function isIOS() {
    return /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  }
  function standalone() {
    return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  }
  function render() {
    if (!window.isSecureContext) return show("http");
    if (isIOS() && !standalone()) return show("ios");
    if (!supported) return show("unsupported");
    if (Notification.permission === "denied") return show("denied");
    show(Notification.permission === "granted" && saved() ? "on" : "off");
  }
  checkIn.then(function (res) {
    render();
    var row = res && res.active && box.querySelector('[data-push-device="' + res.id + '"]');
    if (!row) return;
    row.querySelector("[data-push-here]").hidden = false;
    var paused = row.querySelector("[data-push-paused]");
    if (paused) paused.hidden = true; // this check-in just resumed it
  });

  box.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-push-do]");
    if (!btn) return;
    note(null);
    btn.disabled = true;
    var done = function () { btn.disabled = false; };
    if (btn.dataset.pushDo === "on") {
      // First thing in the tap: Safari refuses to ask any later.
      Notification.requestPermission().then(function (p) {
        if (p !== "granted") { render(); return null; }
        note("working"); // the browser's first sign-up with its push service can be slow
        return Promise.race([register(true), new Promise(function (_ok, fail) {
          setTimeout(function () { fail(new Error("timeout")); }, 45000);
        })]).then(function (res) {
          if (!res.active) throw new Error("refused");
          location.reload();
        });
      }).catch(function () { render(); note("failed"); }).then(done);
    } else if (btn.dataset.pushDo === "off") {
      turnOff().then(function () { location.reload(); });
    } else {
      // Check in first: if the browser lost its subscription, the push service
      // may still accept messages for the old one and drop them silently.
      var test = function () {
        return register(false).then(function (res) {
          return res.active ? post("/push/test", { endpoint: saved().endpoint }) : { ok: false, error: "off" };
        });
      };
      test().then(function (res) {
        // Not ok and no error: refused as expired. Renew it, once, after a pause:
        // right after subscribing the push service may not know it yet.
        if (res.ok || res.error) return res;
        return new Promise(function (ok) { setTimeout(ok, 3000); }).then(test);
      }).then(function (res) {
        note(res.ok ? "sent" : "failed");
      }).catch(function () { note("failed"); }).then(done);
    }
  });
})();
