// Imported by the generated service worker (workbox.importScripts). Payload: {title, body, url}.
self.addEventListener("push", (event) => {
  let d = {};
  try {
    d = event.data ? event.data.json() : {};
  } catch {
    /* not JSON */
  }
  event.waitUntil(
    self.registration.showNotification(d.title || "Job App", {
      body: d.body || "",
      icon: "/icon-192.png",
      data: { url: typeof d.url === "string" ? d.url : "/" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  let url = "/";
  try {
    const u = new URL((event.notification.data && event.notification.data.url) || "/", self.location.origin);
    if (u.origin === self.location.origin) url = u.href;
  } catch {
    /* keep "/" */
  }
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
      for (const c of list) {
        if (c.url === url && "focus" in c) return c.focus();
      }
      return self.clients.openWindow(url);
    }),
  );
});
