/* J.A.R.V.I.S. — Minimal Floating YouTube Video Player (Normal / Minimized / Maximized) */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const playerState = {
    open: false,
    mode: "normal", // normal | minimized | maximized
    queue: [],
    index: 0,
    isPaused: false,
    isMuted: false,
    pendingPlay: null,
  };

  let elBackdrop;
  let elShell;
  let elTitle;
  let elSub;
  let elIframe;
  let elBtnPrev;
  let elBtnNext;
  let elBtnPlay;
  let elBtnMute;
  let elBtnMin;
  let elBtnMax;
  let elBtnExt;
  let elBtnClose;
  let elFooter;
  let elQueueCount;
  let elMinBar;
  let elMinTitle;
  let elMinPlay;
  let elMinRestore;
  let elMinClose;

  const YT_ORIGINS = new Set([
    "https://www.youtube.com",
    "https://www.youtube-nocookie.com",
  ]);

  function isValidVideoId(id) {
    return typeof id === "string" && /^[A-Za-z0-9_-]{11}$/.test(id);
  }

  function currentVideo() {
    return playerState.queue[playerState.index] || null;
  }

  function pauseOtherMusic() {
    try {
      window.JarvisMusic?.control?.("pause");
    } catch {
      // ignore
    }
  }

  function sendYouTubeCmd(func, args = []) {
    if (!elIframe?.contentWindow) return;
    try {
      elIframe.contentWindow.postMessage(
        JSON.stringify({ event: "command", func, args }),
        "https://www.youtube.com",
      );
    } catch {
      // ignore cross-origin postMessage restrictions
    }
  }

  function sendYouTubeHandshake() {
    if (!elIframe?.contentWindow || !elIframe.src || elIframe.src === "about:blank") return;
    try {
      elIframe.contentWindow.postMessage(
        JSON.stringify({ event: "listening", id: "jarvis-video" }),
        "https://www.youtube.com",
      );
    } catch {
      // ignore cross-origin postMessage restrictions
    }
  }

  function syncYouTubePlayerState(st, { pauseMusicOnPlay = false } = {}) {
    if (st === 1 || st === 3) {
      if (pauseMusicOnPlay && st === 1) pauseOtherMusic();
      if (playerState.isPaused) {
        playerState.isPaused = false;
        return true;
      }
    } else if (st === 2 || st === 0 || st === 5) {
      if (!playerState.isPaused) {
        playerState.isPaused = true;
        return true;
      }
    }
    return false;
  }

  function handleYouTubeMessage(event) {
    if (!playerState.open || !elIframe?.contentWindow) return;
    if (!YT_ORIGINS.has(event.origin)) return;
    if (event.source !== elIframe.contentWindow) return;

    let msg = event.data;
    if (typeof msg === "string") {
      try {
        msg = JSON.parse(msg);
      } catch {
        return;
      }
    }
    if (!msg || typeof msg !== "object") return;

    let changed = false;
    if (msg.event === "onStateChange" && typeof msg.info === "number") {
      changed = syncYouTubePlayerState(msg.info, { pauseMusicOnPlay: true });
    } else if (
      (msg.event === "infoDelivery" || msg.event === "initialDelivery") &&
      msg.info &&
      typeof msg.info === "object"
    ) {
      if (typeof msg.info.playerState === "number") {
        changed = syncYouTubePlayerState(msg.info.playerState, {
          pauseMusicOnPlay: msg.event === "infoDelivery",
        });
      }
      if (typeof msg.info.muted === "boolean" && playerState.isMuted !== msg.info.muted) {
        playerState.isMuted = msg.info.muted;
        changed = true;
      }
    }
    if (changed) syncModeUI();
  }

  function syncModeUI() {
    if (!elShell) return;
    const hideShell = !playerState.open || playerState.mode === "minimized";
    elShell.dataset.mode = playerState.mode;
    elShell.hidden = !playerState.open;
    elShell.setAttribute("aria-hidden", String(hideShell));
    elShell.inert = hideShell;
    if (hideShell) elShell.setAttribute("inert", "");
    else elShell.removeAttribute("inert");
    if (elBackdrop) {
      elBackdrop.hidden = !(playerState.open && playerState.mode === "maximized");
    }
    if (elMinBar) {
      elMinBar.hidden = !(playerState.open && playerState.mode === "minimized");
    }
    if (elBtnMax) {
      const isMax = playerState.mode === "maximized";
      elBtnMax.title = isMax ? "Restore player" : "Maximize video";
      elBtnMax.setAttribute("aria-label", isMax ? "Restore video player" : "Maximize video player");
      elBtnMax.dataset.maximized = String(isMax);
    }
    const vid = currentVideo();
    if (elMinTitle) elMinTitle.textContent = vid?.title || "YouTube Video";
    const playLabel = playerState.isPaused ? "Play" : "Pause";
    if (elBtnPlay) {
      elBtnPlay.title = playLabel;
      elBtnPlay.setAttribute("aria-label", playLabel);
      elBtnPlay.dataset.paused = String(playerState.isPaused);
    }
    if (elMinPlay) {
      elMinPlay.title = playLabel;
      elMinPlay.setAttribute("aria-label", playLabel);
      elMinPlay.dataset.paused = String(playerState.isPaused);
    }
    if (elBtnMute) {
      elBtnMute.title = playerState.isMuted ? "Unmute" : "Mute";
      elBtnMute.setAttribute("aria-label", playerState.isMuted ? "Unmute video" : "Mute video");
      elBtnMute.dataset.muted = String(playerState.isMuted);
    }
  }

  function loadCurrentVideo(autoplay = true) {
    const vid = currentVideo();
    if (!vid || !isValidVideoId(vid.id)) return;

    // Pause music playback so audio streams never overlap
    pauseOtherMusic();

    playerState.open = true;
    playerState.isPaused = !autoplay;
    if (elTitle) elTitle.textContent = vid.title || "YouTube Video";
    if (elSub) {
      const bits = [vid.channel, vid.duration].filter(Boolean);
      elSub.textContent = bits.join(" · ") || "YouTube";
    }
    if (elBtnExt) {
      elBtnExt.href = `https://www.youtube.com/watch?v=${vid.id}`;
    }

    const params = new URLSearchParams({
      autoplay: autoplay ? "1" : "0",
      rel: "0",
      enablejsapi: "1",
      playsinline: "1",
    });
    if (playerState.isMuted) {
      params.set("mute", "1");
    }
    if (window.location.origin && window.location.origin.startsWith("http")) {
      params.set("origin", window.location.origin);
    }
    const nextSrc = `https://www.youtube.com/embed/${vid.id}?${params.toString()}`;
    if (elIframe) {
      if (elIframe.src !== nextSrc) {
        elIframe.src = nextSrc;
      } else if (autoplay) {
        sendYouTubeCmd("playVideo");
      }
    }

    const hasQueue = playerState.queue.length > 1;
    if (elFooter) elFooter.hidden = !hasQueue;
    if (elBtnPrev) elBtnPrev.disabled = !hasQueue || playerState.index <= 0;
    if (elBtnNext) elBtnNext.disabled = !hasQueue || playerState.index >= playerState.queue.length - 1;
    if (elQueueCount) {
      elQueueCount.textContent = hasQueue ? `${playerState.index + 1} / ${playerState.queue.length}` : "";
    }

    syncModeUI();
  }

  function playNow(payload) {
    playerState.pendingPlay = null;
    const list = Array.isArray(payload?.videos)
      ? payload.videos.filter((v) => isValidVideoId(v?.id))
      : [];
    if (!list.length) return false;
    playerState.queue = list;
    playerState.index = 0;
    if (playerState.mode === "minimized") playerState.mode = "normal";
    loadCurrentVideo(true);
    return true;
  }

  function closePlayer() {
    playerState.pendingPlay = null;
    playerState.open = false;
    playerState.mode = "normal";
    playerState.queue = [];
    playerState.index = 0;
    playerState.isPaused = false;
    playerState.isMuted = false;
    if (elIframe) elIframe.src = "about:blank";
    syncModeUI();
  }

  function setMode(nextMode) {
    if (!playerState.open) return;
    if (nextMode === "minimized" || nextMode === "maximized" || nextMode === "normal") {
      playerState.mode = nextMode;
      syncModeUI();
    }
  }

  function control(command) {
    const cmd = String(command || "").trim().toLowerCase();
    if (cmd === "close" || cmd === "stop") {
      closePlayer();
      return;
    }
    if (cmd === "minimize") {
      setMode("minimized");
      return;
    }
    if (cmd === "maximize") {
      setMode("maximized");
      return;
    }
    if (cmd === "restore") {
      setMode("normal");
      return;
    }
    if (!playerState.open) return;
    if (cmd === "pause") {
      sendYouTubeCmd("pauseVideo");
      playerState.isPaused = true;
      syncModeUI();
      return;
    }
    if (cmd === "resume") {
      pauseOtherMusic();
      sendYouTubeCmd("playVideo");
      playerState.isPaused = false;
      syncModeUI();
      return;
    }
    if (cmd === "mute") {
      sendYouTubeCmd("mute");
      playerState.isMuted = true;
      syncModeUI();
      return;
    }
    if (cmd === "unmute") {
      sendYouTubeCmd("unMute");
      playerState.isMuted = false;
      syncModeUI();
      return;
    }
    if (cmd === "next" && playerState.index < playerState.queue.length - 1) {
      playerState.index += 1;
      loadCurrentVideo(true);
      return;
    }
    if (cmd === "prev" && playerState.index > 0) {
      playerState.index -= 1;
      loadCurrentVideo(true);
    }
  }

  function wireUI() {
    elBackdrop = $("video-backdrop");
    elShell = $("video-player");
    if (!elShell) return;
    elTitle = $("video-title");
    elSub = $("video-sub");
    elIframe = $("video-iframe");
    elBtnPrev = $("btn-video-prev");
    elBtnNext = $("btn-video-next");
    elBtnPlay = $("btn-video-play");
    elBtnMute = $("btn-video-mute");
    elBtnMin = $("btn-video-min");
    elBtnMax = $("btn-video-max");
    elBtnExt = $("btn-video-ext");
    elBtnClose = $("btn-video-close");
    elFooter = $("video-footer");
    elQueueCount = $("video-queue-count");
    elMinBar = $("video-min-pill");
    elMinTitle = $("video-min-title");
    elMinPlay = $("btn-video-min-play");
    elMinRestore = $("btn-video-min-restore");
    elMinClose = $("btn-video-min-close");

    elIframe?.addEventListener("load", sendYouTubeHandshake);
    elBtnPlay?.addEventListener("click", () => control(playerState.isPaused ? "resume" : "pause"));
    elMinPlay?.addEventListener("click", () => control(playerState.isPaused ? "resume" : "pause"));
    elBtnMute?.addEventListener("click", () => control(playerState.isMuted ? "unmute" : "mute"));
    elBtnPrev?.addEventListener("click", () => control("prev"));
    elBtnNext?.addEventListener("click", () => control("next"));
    elBtnMin?.addEventListener("click", () => setMode("minimized"));
    elBtnMax?.addEventListener("click", () => setMode(playerState.mode === "maximized" ? "normal" : "maximized"));
    elBtnClose?.addEventListener("click", closePlayer);
    elMinRestore?.addEventListener("click", () => setMode("normal"));
    elMinClose?.addEventListener("click", closePlayer);
    elBackdrop?.addEventListener("click", () => setMode("normal"));

    window.addEventListener("message", handleYouTubeMessage);
    window.addEventListener(
      "keydown",
      (e) => {
        if (e.key === "Escape" && playerState.open && playerState.mode === "maximized") {
          e.preventDefault();
          e.stopPropagation();
          setMode("normal");
        }
      },
      true,
    );

    syncModeUI();
  }

  window.JarvisVideo = {
    queuePlay: (payload) => {
      playerState.pendingPlay = payload;
    },
    clearPending: () => {
      playerState.pendingPlay = null;
    },
    flushPending: () => {
      if (playerState.pendingPlay) {
        const p = playerState.pendingPlay;
        playerState.pendingPlay = null;
        return playNow(p);
      }
      return false;
    },
    playNow,
    control,
    setMode,
    isOpen: () => playerState.open,
    isMaximized: () => playerState.open && playerState.mode === "maximized",
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wireUI, { once: true });
  } else {
    wireUI();
  }
})();
