/* Service worker: shows push notifications and opens the right page on tap.
 * Deliberately no "fetch" handler: logged-in pages must never be cached. */
self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) { e.waitUntil(self.clients.claim()); });

self.addEventListener("push", function (e) {
  var d = {};
  try { d = e.data.json(); } catch (err) { /* still show something: browsers require it */ }
  e.waitUntil(self.registration.showNotification(d.title || "AccessFlow", {
    body: d.body || "",
    icon: d.icon || "/static/icons/icon-192.png",
    badge: "/static/icons/badge-96.png",
    data: { url: d.url || "/" }
  }));
});

self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  var url = new URL((e.notification.data || {}).url || "/", self.location.origin);
  if (url.origin !== self.location.origin) url = new URL("/", self.location.origin);
  e.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (list) {
      if (!list.length) return self.clients.openWindow(url.href);
      return list[0].focus().then(function (c) { return c.navigate(url.href); })
        .catch(function () { return self.clients.openWindow(url.href); });
    })
  );
});
