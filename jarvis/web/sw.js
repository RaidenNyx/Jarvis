/* J.A.R.V.I.S. HUD Service Worker — network-first pages + stale-while-revalidate static shell. */
const STATIC_CACHE = "jarvis-static-v154";

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== STATIC_CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (
    url.pathname.startsWith("/api/") ||
    url.pathname === "/ws" ||
    url.pathname.startsWith("/ws/") ||
    url.pathname.startsWith("/download/") ||
    url.pathname.startsWith("/static/downloads/")
  ) {
    return;
  }

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.open(STATIC_CACHE).then((cache) =>
        cache.match(req).then((cached) => {
          const net = fetch(req)
            .then((res) => {
              if (res && res.status === 200) {
                return cache.put(req, res.clone()).then(() => res, () => res);
              }
              return res;
            })
            .catch(
              () =>
                cached ||
                new Response("Offline", {
                  status: 503,
                  headers: { "Content-Type": "text/plain; charset=utf-8" },
                })
            );
          if (cached) {
            event.waitUntil(net);
            return cached;
          }
          return net;
        })
      )
    );
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(
        () =>
          new Response(
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/><meta name='viewport' content='width=device-width,initial-scale=1'/><title>J.A.R.V.I.S. Offline</title><style>body{margin:0;height:100vh;display:grid;place-items:center;background:#04080f;color:#eef7fc;font-family:system-ui,sans-serif;text-align:center;padding:24px}a{display:inline-block;margin-top:16px;padding:10px 20px;border-radius:10px;border:1px solid #38daf8;background:rgba(56,218,248,.14);color:#dcf9ff;text-decoration:none;font-size:14px}</style></head><body><div><h2>J.A.R.V.I.S. is offline</h2><p>Check your internet connection and try again.</p><a href='/'>Retry</a></div></body></html>",
            { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
          )
      )
    );
  }
});

self.addEventListener("push", (event) => {
  let payload = { title: "J.A.R.V.I.S.", body: "You have a new reminder.", tag: "jarvis-alert", url: "/" };
  if (event.data) {
    try {
      const parsed = event.data.json();
      payload = { ...payload, ...parsed };
    } catch {
      payload.body = event.data.text() || payload.body;
    }
  }
  event.waitUntil(
    self.registration.showNotification(String(payload.title || "J.A.R.V.I.S."), {
      body: String(payload.body || ""),
      tag: String(payload.tag || "jarvis-alert"),
      icon: "/static/icons/icon-192.png",
      badge: "/static/icons/icon-192.png",
      data: { url: String(payload.url || "/") },
      renotify: true,
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const targetUrl = String(event.notification?.data?.url || "/");
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windowClients) => {
      for (const client of windowClients) {
        if (client.url.startsWith(self.location.origin) && "focus" in client) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
