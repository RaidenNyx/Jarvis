/* J.A.R.V.I.S. HUD Service Worker — network-first with lightweight offline fallback. */
self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/ws") return;

  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(
        () =>
          new Response(
            "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/><meta name='viewport' content='width=device-width,initial-scale=1'/><title>J.A.R.V.I.S. Offline</title><style>body{margin:0;height:100vh;display:grid;place-items:center;background:#04080f;color:#eef7fc;font-family:system-ui,sans-serif;text-align:center;padding:24px}button{margin-top:16px;padding:10px 20px;border-radius:10px;border:1px solid #38daf8;background:rgba(56,218,248,.14);color:#dcf9ff;font-size:14px;cursor:pointer}</style></head><body><div><h2>J.A.R.V.I.S. is offline</h2><p>Check your internet connection and try again.</p><button onclick='location.reload()'>Retry</button></div></body></html>",
            { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
          )
      )
    );
  }
});
