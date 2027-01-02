/* J.A.R.V.I.S. — Embedded KOKORO 心 Anime & Radio Hub */
(() => {
  "use strict";

  const KOKORO_ORIGIN = "https://raidennyx.github.io";
  const KOKORO_BASE_PATH = "/kokoro";
  const KOKORO_HOME_URL = KOKORO_ORIGIN + KOKORO_BASE_PATH + "/";
  const SECTION_PATHS = {
    home: "/",
    discover: "/discover",
    anime: "/anime",
    music: "/music",
    radio: "/music",
    library: "/library",
    watchlist: "/library",
    dashboard: "/library?view=dashboard&tab=watching",
    community: "/community",
    reviews: "/community?tab=reviews",
    discussions: "/community",
    schedule: "/discover",
    search: "/search",
    account: "/login",
    login: "/login",
    settings: "/settings",
  };

  const $ = (id) => document.getElementById(id);
  let loadedUrl = "";

  function sanitizeKokoroUrl(rawUrl) {
    try {
      const parsed = new URL(rawUrl, KOKORO_HOME_URL);
      if (
        parsed.origin === KOKORO_ORIGIN &&
        parsed.protocol === "https:" &&
        parsed.pathname.startsWith(KOKORO_BASE_PATH)
      ) {
        return parsed.toString();
      }
    } catch {
      // fall through
    }
    return KOKORO_HOME_URL;
  }

  function setActivePill(section) {
    document.querySelectorAll(".kokoro-pill[data-kokoro-section]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.getAttribute("data-kokoro-section") === section);
    });
  }

  function open(urlOrSection = "home") {
    const modal = $("kokoro-modal");
    const frame = $("kokoro-iframe");
    const extLink = $("btn-kokoro-ext");
    if (!modal || !frame) return;

    let targetUrl = KOKORO_HOME_URL;
    let activeSection = "home";
    const raw = String(urlOrSection || "home").trim();
    if (raw.startsWith("https://")) {
      targetUrl = sanitizeKokoroUrl(raw);
      const rawPath = new URL(targetUrl).pathname;
      const path = rawPath.startsWith(KOKORO_BASE_PATH)
        ? rawPath.slice(KOKORO_BASE_PATH.length) || "/"
        : rawPath;
      if (path.startsWith("/discover")) activeSection = "discover";
      else if (path.startsWith("/anime")) activeSection = "anime";
      else if (path.startsWith("/music")) activeSection = "music";
      else if (path.startsWith("/library")) activeSection = targetUrl.includes("dashboard") ? "dashboard" : "library";
      else if (path.startsWith("/community")) activeSection = "community";
      else if (path.startsWith("/search")) activeSection = "search";
      else if (path.startsWith("/login") || path.startsWith("/settings")) activeSection = "account";
    } else {
      const key = raw.toLowerCase();
      activeSection =
        key === "radio" ? "music"
        : key === "watchlist" ? "library"
        : (key === "login" || key === "settings") ? "account"
        : (key === "reviews" || key === "discussions") ? "community"
        : key === "schedule" ? "discover"
        : key;
      targetUrl = KOKORO_ORIGIN + KOKORO_BASE_PATH + (SECTION_PATHS[key] || "/");
    }

    if (loadedUrl !== targetUrl) {
      loadedUrl = targetUrl;
      frame.src = targetUrl;
    }
    if (extLink) extLink.href = targetUrl;
    setActivePill(activeSection);
    modal.hidden = false;
    document.body.classList.add("kokoro-open");
    const trigger = $("btn-kokoro-hub");
    if (trigger) trigger.setAttribute("aria-expanded", "true");
  }

  function close() {
    const modal = $("kokoro-modal");
    if (!modal) return;
    modal.hidden = true;
    document.body.classList.remove("kokoro-open");
    const trigger = $("btn-kokoro-hub");
    if (trigger) trigger.setAttribute("aria-expanded", "false");
  }

  function reload() {
    const frame = $("kokoro-iframe");
    if (!frame || !loadedUrl) return;
    frame.src = loadedUrl;
  }

  function init() {
    const btnOpen = $("btn-kokoro-hub");
    const btnClose = $("btn-kokoro-close");
    const btnReload = $("btn-kokoro-reload");
    const modal = $("kokoro-modal");

    btnOpen?.addEventListener("click", () => {
      if (modal && !modal.hidden) close();
      else open(loadedUrl || "home");
    });
    btnClose?.addEventListener("click", close);
    btnReload?.addEventListener("click", reload);
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) close();
    });

    document.querySelectorAll(".kokoro-pill[data-kokoro-section]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sec = btn.getAttribute("data-kokoro-section") || "home";
        open(sec);
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal && !modal.hidden) close();
    });
  }

  window.JarvisKokoro = { open, close, reload };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
