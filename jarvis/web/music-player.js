/* J.A.R.V.I.S. — Inbuilt Music Player (YouTube IFrame API + Spotify OAuth PKCE & Web Playback SDK / Embed) */
(() => {
  "use strict";

  const STORAGE = {
    source: "jarvis_music_source",
    volume: "jarvis_music_volume",
    spClientId: "jarvis_spotify_client_id",
    spAccess: "jarvis_spotify_access_token",
    spRefresh: "jarvis_spotify_refresh_token",
    spExpires: "jarvis_spotify_expires_at",
    spUser: "jarvis_spotify_user",
    spScopes: "jarvis_spotify_scopes",
    spVerifier: "jarvis_spotify_pkce_verifier",
    spState: "jarvis_spotify_pkce_state",
  };

  const SPOTIFY_SCOPES = [
    "streaming",
    "user-read-email",
    "user-read-private",
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-library-read",
    "playlist-read-private",
    "playlist-read-collaborative",
  ].join(" ");

  const $ = (id) => document.getElementById(id);
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));

  const savedVolStr = localStorage.getItem(STORAGE.volume);
  const savedVolRaw = savedVolStr === null || savedVolStr.trim() === "" ? NaN : Number(savedVolStr);
  const initialVolume = Number.isFinite(savedVolRaw) ? clamp(Math.round(savedVolRaw), 0, 100) : 80;

  const playerState = {
    defaultSource: localStorage.getItem(STORAGE.source) || "youtube",
    activeSource: null, // youtube | spotify
    queue: [],
    index: -1,
    isPlaying: false,
    isMuted: initialVolume === 0,
    volume: initialVolume,
    lastNonZeroVolume: initialVolume > 0 ? initialVolume : 80,
    videoVisible: false,
    pendingPlay: null,
    progressTimer: null,
    currentSec: 0,
    durationSec: 0,
    spLastUpdateMs: 0,

    // YouTube IFrame API
    ytReady: false,
    ytLoading: false,
    ytPlayer: null,
    ytPlayerReady: false,
    ytPendingId: null,
    ytRetryTimer: null,
    ytFailedId: null,

    // Spotify Web Playback SDK & Embed IFrame Controller API
    spSdkLoading: false,
    spPlayer: null,
    spDeviceId: null,
    spUsingEmbed: false,
    spEmbedApi: null,
    spEmbedApiPromise: null,
    spEmbedController: null,
    spEmbedLastPosMs: 0,

    // Lyria Generated Audio (<audio>)
    genAudio: null,
    genCurrentTrack: null,
    genLyricsOpen: false,
  };

  const FLOW_MUSIC_URL = "https://flowmusic.google/";
  let playRequestSeq = 0;

  function pauseOtherVideo() {
    try {
      window.JarvisVideo?.control?.("pause");
    } catch {
      // ignore
    }
  }

  function safeHttps(url) {
    try {
      const u = new URL(String(url || ""));
      return u.protocol === "https:" ? u.toString() : "";
    } catch {
      return "";
    }
  }

  function redirectUri() {
    return `${window.location.origin}/`;
  }

  function fmtTime(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${String(r).padStart(2, "0")}`;
  }

  function setIconSpan(el, visible) {
    if (!el) return;
    el.hidden = !visible;
    el.style.display = visible ? "inline-flex" : "none";
  }

  function notify(msg, kind = "info") {
    const stack = $("toast-stack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast ${kind === "warn" ? "warn" : ""}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 5200);
  }

  function setStatus(text) {
    const el = $("music-status");
    if (el) el.textContent = text;
  }

  function setNotice(text, actionLabel = "", actionFn = null) {
    const box = $("music-notice");
    const msg = $("music-notice-text");
    const btn = $("btn-music-notice-action");
    if (!box || !msg || !btn) return;
    if (!text) {
      box.hidden = true;
      btn.hidden = true;
      btn.onclick = null;
      return;
    }
    msg.textContent = text;
    if (actionLabel && typeof actionFn === "function") {
      btn.textContent = actionLabel;
      btn.hidden = false;
      btn.onclick = actionFn;
    } else {
      btn.hidden = true;
      btn.onclick = null;
    }
    box.hidden = false;
  }

  function syncPlayIcons() {
    setIconSpan($("icon-music-play"), !playerState.isPlaying);
    setIconSpan($("icon-music-pause"), playerState.isPlaying);
    const eq = $("music-eq");
    if (eq) eq.classList.toggle("is-playing", playerState.isPlaying);
    const card = $("music-player");
    if (card) card.classList.toggle("is-playing", playerState.isPlaying);
    if ("mediaSession" in navigator) {
      try {
        navigator.mediaSession.playbackState = playerState.isPlaying ? "playing" : "paused";
      } catch {
        // ignore
      }
    }
  }

  function syncVolumeUI() {
    const effective = playerState.isMuted ? 0 : playerState.volume;
    const slider = $("music-volume");
    const label = $("music-volume-val");
    if (slider) {
      slider.value = String(effective);
      slider.style.setProperty("--pct", `${effective}%`);
    }
    if (label) label.textContent = `${effective}%`;
    setIconSpan($("icon-vol-high"), effective > 0);
    setIconSpan($("icon-vol-muted"), effective === 0);
  }

  const GENERATED_AUDIO_URL_RE = /^\/api\/music\/generated\/[A-Za-z0-9_-]+(?:\?download=1)?$/;

  function isTrustedBlobUrl(url) {
    const raw = String(url || "").trim();
    if (!raw.startsWith("blob:")) return false;
    try {
      const origin = window.location?.origin;
      return Boolean(origin && raw.startsWith(`blob:${origin}/`));
    } catch {
      return false;
    }
  }

  function safeAudioUrl(url) {
    const raw = String(url || "").trim();
    if (GENERATED_AUDIO_URL_RE.test(raw) || isTrustedBlobUrl(raw)) return raw;
    return "";
  }

  function safeTrackFilename(title, ext) {
    const slug = String(title || "jarvis-track")
      .trim()
      .replace(/[^A-Za-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64)
      .toLowerCase() || "jarvis-track";
    const safeExt = String(ext || "mp3").toLowerCase() === "wav" ? "wav" : "mp3";
    return `${slug}.${safeExt}`;
  }

  function applyVolume(nextVol, { persist = true } = {}) {
    const v = clamp(Math.round(Number(nextVol) || 0), 0, 100);
    playerState.volume = v;
    if (v > 0) {
      playerState.lastNonZeroVolume = v;
      playerState.isMuted = false;
    } else {
      playerState.isMuted = true;
    }
    if (persist) localStorage.setItem(STORAGE.volume, String(v));
    if (playerState.ytPlayer) {
      try {
        playerState.ytPlayer.setVolume?.(v);
        if (v === 0) playerState.ytPlayer.mute?.();
        else playerState.ytPlayer.unMute?.();
      } catch {
        // ignore
      }
    }
    if (playerState.spPlayer) {
      try {
        playerState.spPlayer.setVolume?.(v / 100);
      } catch {
        // ignore
      }
    }
    if (playerState.genAudio) {
      try {
        playerState.genAudio.volume = v / 100;
        playerState.genAudio.muted = v === 0;
      } catch {
        // ignore
      }
    }
    syncVolumeUI();
  }

  function renderProgress(curSec, durSec) {
    playerState.currentSec = Math.max(0, Number(curSec) || 0);
    playerState.durationSec = Math.max(0, Number(durSec) || 0);
    const pct = playerState.durationSec > 0 ? clamp((playerState.currentSec / playerState.durationSec) * 100, 0, 100) : 0;
    const fill = $("music-progress-fill");
    const wrap = $("music-progress-wrap");
    const curEl = $("music-time-cur");
    const durEl = $("music-time-dur");
    if (fill) fill.style.width = `${pct.toFixed(1)}%`;
    if (wrap) wrap.setAttribute("aria-valuenow", String(Math.round(pct)));
    if (curEl) curEl.textContent = fmtTime(playerState.currentSec);
    if (durEl) durEl.textContent = fmtTime(playerState.durationSec);
  }

  function stopProgressTimer() {
    if (playerState.progressTimer) {
      clearInterval(playerState.progressTimer);
      playerState.progressTimer = null;
    }
  }

  function startProgressTimer() {
    stopProgressTimer();
    playerState.progressTimer = setInterval(() => {
      if (!playerState.isPlaying) return;
      if (playerState.activeSource === "youtube" && playerState.ytPlayer?.getCurrentTime) {
        try {
          const cur = playerState.ytPlayer.getCurrentTime();
          const dur = playerState.ytPlayer.getDuration();
          renderProgress(cur, dur);
        } catch {
          // ignore
        }
      } else if (playerState.activeSource === "spotify" && !playerState.spUsingEmbed && playerState.durationSec > 0) {
        const now = Date.now();
        const delta = Math.max(0, (now - (playerState.spLastUpdateMs || now)) / 1000);
        playerState.spLastUpdateMs = now;
        renderProgress(Math.min(playerState.durationSec, playerState.currentSec + delta), playerState.durationSec);
      } else if (playerState.activeSource === "generated" && playerState.genAudio) {
        const cur = Number(playerState.genAudio.currentTime) || 0;
        const dur = Number.isFinite(playerState.genAudio.duration) ? playerState.genAudio.duration : 0;
        renderProgress(cur, dur);
      }
    }, 500);
  }

  function seekToPercent(pct) {
    if (playerState.durationSec <= 0) return;
    const targetSec = clamp(pct, 0, 1) * playerState.durationSec;
    if (playerState.activeSource === "youtube" && playerState.ytPlayer?.seekTo) {
      try {
        playerState.ytPlayer.seekTo(targetSec, true);
        renderProgress(targetSec, playerState.durationSec);
      } catch {
        // ignore
      }
    } else if (playerState.activeSource === "spotify" && playerState.spUsingEmbed && playerState.spEmbedController?.seek) {
      try {
        playerState.spEmbedController.seek(Math.floor(targetSec));
        playerState.spEmbedLastPosMs = Math.floor(targetSec * 1000);
        renderProgress(targetSec, playerState.durationSec);
      } catch {
        // ignore
      }
    } else if (playerState.activeSource === "spotify" && !playerState.spUsingEmbed && playerState.spPlayer?.seek) {
      try {
        playerState.spPlayer.seek(Math.floor(targetSec * 1000));
        playerState.spLastUpdateMs = Date.now();
        renderProgress(targetSec, playerState.durationSec);
      } catch {
        // ignore
      }
    } else if (playerState.activeSource === "generated" && playerState.genAudio) {
      try {
        playerState.genAudio.currentTime = targetSec;
        renderProgress(targetSec, playerState.durationSec);
      } catch {
        // ignore
      }
    }
  }

  function syncPlayerMount() {
    const player = $("music-player");
    const leftRail = $("left-rail");
    const mobileSlot = $("mobile-player-slot");
    if (!player || !leftRail || !mobileSlot) return;
    const isNarrow = window.matchMedia("(max-width: 960px)").matches;
    const target = isNarrow ? mobileSlot : leftRail;
    if (player.parentElement === target) return;

    const wasYtActive = playerState.activeSource === "youtube" && playerState.ytPlayer;
    const curTrack = wasYtActive ? playerState.queue[playerState.index] : null;
    const resumeSec = wasYtActive && playerState.ytPlayerReady ? (Number(playerState.ytPlayer.getCurrentTime?.()) || 0) : 0;
    const wasPlaying = Boolean(wasYtActive && playerState.isPlaying);
    const wasSpEmbed = playerState.activeSource === "spotify" && playerState.spUsingEmbed;

    if (playerState.ytPlayer) {
      try {
        playerState.ytPlayer.destroy?.();
      } catch {
        // ignore
      }
      playerState.ytPlayer = null;
      playerState.ytPlayerReady = false;
      const ytHost = $("yt-player-host");
      if (ytHost) ytHost.innerHTML = "";
    }
    if (playerState.spEmbedController) {
      try {
        playerState.spEmbedController.destroy?.();
      } catch {
        // ignore
      }
      playerState.spEmbedController = null;
      const spHost = $("spotify-embed-host");
      if (spHost) spHost.innerHTML = "";
    }
    target.appendChild(player);

    if (wasYtActive && curTrack?.id) {
      playYouTubeTrack(curTrack, undefined, {
        resumeSec: resumeSec > 1 ? resumeSec : 0,
        autoPlay: wasPlaying,
      });
    } else if (wasSpEmbed) {
      setStatus("PAUSED");
      setNotice("Player moved — tap play inside Spotify to resume.");
    }
  }

  function clearMediaSession() {
    if (!("mediaSession" in navigator)) return;
    try {
      navigator.mediaSession.metadata = null;
      navigator.mediaSession.playbackState = "none";
      for (const action of ["play", "pause", "previoustrack", "nexttrack", "seekto"]) {
        try {
          navigator.mediaSession.setActionHandler(action, null);
        } catch {
          // ignore
        }
      }
    } catch {
      // ignore
    }
  }

  function updateMediaSession(track) {
    if (!("mediaSession" in navigator) || !track) return;
    try {
      const thumbUrl = safeHttps(track.thumbnail);
      const fallbackArtist =
        track.source === "spotify"
          ? "Spotify"
          : track.source === "generated"
            ? (track.model ? `${String(track.model).toUpperCase()} Studio` : "Lyria Studio")
            : "YouTube";
      navigator.mediaSession.metadata = new MediaMetadata({
        title: track.title || "Untitled track",
        artist: track.channel || fallbackArtist,
        album: "J.A.R.V.I.S. HUD",
        artwork: thumbUrl ? [{ src: thumbUrl, sizes: "512x512", type: "image/jpeg" }] : [],
      });
      navigator.mediaSession.setActionHandler("play", () => control("resume"));
      navigator.mediaSession.setActionHandler("pause", () => control("pause"));
      navigator.mediaSession.setActionHandler("previoustrack", () => control("previous"));
      navigator.mediaSession.setActionHandler("nexttrack", () => control("next"));
      navigator.mediaSession.setActionHandler("seekto", (details) => {
        if (typeof details.seekTime === "number" && playerState.durationSec > 0) {
          seekToPercent(details.seekTime / playerState.durationSec);
        }
      });
    } catch {
      // ignore unsupported MediaSession actions
    }
  }

  function renderTrackMeta(track, { skipMediaSession = false } = {}) {
    const sec = $("music-player");
    if (!sec) return;
    sec.hidden = false;
    if (!skipMediaSession) updateMediaSession(track);
    const badge = $("music-source-badge");
    const title = $("music-title");
    const artist = $("music-artist");
    const thumb = $("music-thumb");
    const ext = $("link-music-external");
    const vidBtn = $("btn-music-video");

    const rawSrc = String(track?.source || playerState.activeSource || "youtube").toLowerCase();
    const isGen = rawSrc === "generated";
    const srcLabel = isGen ? "LYRIA" : rawSrc.toUpperCase();
    if (badge) {
      badge.textContent = srcLabel;
      badge.className = `music-badge ${rawSrc === "spotify" ? "is-spotify" : isGen ? "is-lyria" : "is-youtube"}`;
    }
    if (title) title.textContent = track?.title || "Untitled track";
    if (artist) {
      if (isGen) {
        const modelText = String(track?.model || "lyria-4").toUpperCase();
        const fmtText = String(track?.ext || "mp3").toUpperCase();
        artist.textContent = `${modelText} · ${fmtText}`;
      } else {
        const dur = track?.duration ? ` · ${track.duration}` : "";
        artist.textContent = `${track?.channel || srcLabel}${dur}`;
      }
    }
    const thumbUrl = safeHttps(track?.thumbnail);
    if (thumb) {
      if (thumbUrl) {
        thumb.src = thumbUrl;
        thumb.alt = track?.title || "";
        thumb.hidden = false;
      } else {
        thumb.hidden = true;
      }
    }
    const extUrl = isGen ? "" : safeHttps(track?.url);
    if (ext) {
      if (extUrl) {
        ext.href = extUrl;
        ext.hidden = false;
      } else {
        ext.hidden = true;
      }
    }
    if (vidBtn) {
      vidBtn.hidden = rawSrc !== "youtube";
      vidBtn.classList.toggle("is-on", playerState.videoVisible);
    }
  }

  function syncEmbedVisibility() {
    const wrap = $("music-embed-wrap");
    const ytHost = $("yt-player-host");
    const spFrame = $("spotify-embed-frame");
    const spHost = $("spotify-embed-host");
    if (!wrap || !ytHost || !spFrame) return;

    if (playerState.activeSource === "spotify" && playerState.spUsingEmbed) {
      wrap.hidden = false;
      wrap.classList.add("is-spotify");
      wrap.classList.remove("is-audio-only");
      ytHost.style.display = "none";
      const usingCtrl = Boolean(spHost && playerState.spEmbedController);
      if (spHost) spHost.hidden = !usingCtrl;
      spFrame.hidden = usingCtrl;
    } else if (playerState.activeSource === "youtube") {
      wrap.hidden = false;
      wrap.classList.remove("is-spotify");
      wrap.classList.toggle("is-audio-only", !playerState.videoVisible);
      ytHost.style.display = "block";
      if (spHost) spHost.hidden = true;
      spFrame.hidden = true;
    } else {
      wrap.hidden = true;
      if (spHost) spHost.hidden = true;
      spFrame.hidden = true;
    }
  }

  function syncGeneratedActionsUI(track) {
    const row = $("music-gen-actions");
    const dl = $("btn-music-download");
    const lyrBtn = $("btn-music-lyrics");
    const remixBtn = $("btn-music-remix");
    const lyrBox = $("music-lyrics-box");
    const isGen = playerState.activeSource === "generated" && Boolean(track);
    if (row) row.hidden = !isGen;
    if (!isGen) {
      if (lyrBox) {
        lyrBox.hidden = true;
        lyrBox.textContent = "";
      }
      if (lyrBtn) {
        lyrBtn.hidden = true;
        lyrBtn.classList.remove("is-on");
      }
      if (remixBtn) remixBtn.hidden = true;
      return;
    }
    if (dl) {
      const dlUrl = safeAudioUrl(track.download_url || (track.stream_url ? `${track.stream_url}?download=1` : ""));
      dl.href = dlUrl || "#";
      dl.setAttribute("download", safeTrackFilename(track.title, track.ext));
    }
    const lyricsText = String(track.lyrics || "").trim();
    if (lyrBtn) {
      lyrBtn.hidden = !lyricsText;
      lyrBtn.classList.toggle("is-on", Boolean(lyricsText && playerState.genLyricsOpen));
    }
    if (lyrBox) {
      lyrBox.textContent = lyricsText;
      lyrBox.hidden = !lyricsText || !playerState.genLyricsOpen;
    }
    if (remixBtn) {
      remixBtn.hidden = !track.can_edit;
    }
  }

  function ensureGenAudio() {
    if (playerState.genAudio) return playerState.genAudio;
    const audio = new Audio();
    audio.preload = "auto";
    audio.addEventListener("playing", () => {
      if (playerState.activeSource !== "generated") return;
      playerState.isPlaying = true;
      setNotice("");
      setStatus("PLAYING");
      syncPlayIcons();
      startProgressTimer();
    });
    audio.addEventListener("pause", () => {
      if (playerState.activeSource !== "generated") return;
      if (audio.ended) return;
      playerState.isPlaying = false;
      stopProgressTimer();
      setStatus("PAUSED");
      syncPlayIcons();
    });
    audio.addEventListener("loadedmetadata", () => {
      if (playerState.activeSource !== "generated") return;
      renderProgress(audio.currentTime || 0, Number.isFinite(audio.duration) ? audio.duration : 0);
    });
    audio.addEventListener("timeupdate", () => {
      if (playerState.activeSource !== "generated") return;
      renderProgress(audio.currentTime || 0, Number.isFinite(audio.duration) ? audio.duration : 0);
    });
    audio.addEventListener("ended", () => {
      if (playerState.activeSource !== "generated") return;
      if (!playNext()) {
        playerState.isPlaying = false;
        stopProgressTimer();
        setStatus("FINISHED");
        syncPlayIcons();
      }
    });
    audio.addEventListener("error", () => {
      if (playerState.activeSource !== "generated") return;
      const curSrc = audio.getAttribute("src") || "";
      if (!curSrc) return;
      const tr = playerState.genCurrentTrack;
      if (
        tr &&
        tr.id &&
        !isTrustedBlobUrl(curSrc) &&
        !tr._triedBlobFallback &&
        typeof window.JarvisStudioBlobFallback === "function"
      ) {
        tr._triedBlobFallback = true;
        const reqTrackId = tr.id;
        window.JarvisStudioBlobFallback(reqTrackId).then((blobUrl) => {
          if (
            !blobUrl ||
            !isTrustedBlobUrl(blobUrl) ||
            playerState.activeSource !== "generated" ||
            playerState.genCurrentTrack?.id !== reqTrackId
          ) {
            playerState.isPlaying = false;
            stopProgressTimer();
            setStatus("EXPIRED");
            setNotice("Track unavailable or expired — regenerate to play again.");
            syncPlayIcons();
            return;
          }
          playerState.genCurrentTrack.playback_url = blobUrl;
          playerState.genCurrentTrack.download_url = blobUrl;
          syncGeneratedActionsUI(playerState.genCurrentTrack);
          setStatus("LOADING");
          setNotice("Playing cached copy from this device.");
          audio.src = blobUrl;
          audio.load();
          audio.play().catch(() => {
            if (playerState.activeSource !== "generated") return;
            playerState.isPlaying = false;
            setStatus("PAUSED");
            setNotice("Tap play to listen to your cached song.");
            syncPlayIcons();
          });
        }).catch(() => {
          playerState.isPlaying = false;
          stopProgressTimer();
          setStatus("EXPIRED");
          setNotice("Track unavailable or expired — regenerate to play again.");
          syncPlayIcons();
        });
        return;
      }
      playerState.isPlaying = false;
      stopProgressTimer();
      setStatus("EXPIRED");
      setNotice("Track unavailable or expired — regenerate to play again.");
      syncPlayIcons();
    });
    playerState.genAudio = audio;
    return audio;
  }

  function stopGeneratedPlayback() {
    const audio = playerState.genAudio;
    if (audio) {
      try {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
      } catch {
        // ignore
      }
    }
    playerState.genCurrentTrack = null;
    playerState.genLyricsOpen = false;
    syncGeneratedActionsUI(null);
  }

  function copyTextSyncFirst(text) {
    const clean = String(text || "").trim();
    if (!clean) return false;
    let copied = false;
    try {
      const ta = document.createElement("textarea");
      ta.value = clean;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      ta.setSelectionRange(0, clean.length);
      copied = Boolean(document.execCommand("copy"));
      ta.remove();
    } catch {
      copied = false;
    }
    if (!copied && navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(clean).then(() => {
        notify("Prompt copied — paste it inside Google Flow Music.");
      }).catch(() => {});
    }
    return copied;
  }

  function openFlowMusic(promptText = "") {
    const clean = String(promptText || "").trim();
    if (clean) {
      const ok = copyTextSyncFirst(clean);
      if (ok) {
        notify("Prompt copied — paste it inside Google Flow Music.");
      }
    }
    const win = window.open(FLOW_MUSIC_URL, "_blank", "noopener,noreferrer");
    if (!win) {
      notify("Popup blocked — allow popups or open flowmusic.google manually.", "warn");
    }
  }

  function playGeneratedTrack(track, reqSeq = ++playRequestSeq) {
    if (!track) return;
    const playUrl = safeAudioUrl(track.playback_url || track.stream_url);
    const streamUrl = safeAudioUrl(track.stream_url) || playUrl;
    if (!playUrl) {
      notify("Generated track URL is missing or invalid.", "warn");
      return;
    }
    const dlUrl = safeAudioUrl(track.download_url) || (isTrustedBlobUrl(playUrl) ? playUrl : `${streamUrl}?download=1`);
    const normalized = {
      ...track,
      source: "generated",
      stream_url: streamUrl,
      playback_url: playUrl,
      download_url: dlUrl,
      _triedBlobFallback: false,
    };
    stopYouTubePlayback();
    stopSpotifyPlayback();
    stopProgressTimer();
    pauseOtherVideo();

    if (reqSeq !== playRequestSeq) return;
    playerState.activeSource = "generated";
    playerState.spUsingEmbed = false;
    playerState.isPlaying = false;
    playerState.genCurrentTrack = normalized;
    playerState.genLyricsOpen = false;

    const existingIdx = playerState.queue.findIndex((t) => t.source === "generated" && t.id && t.id === normalized.id);
    if (existingIdx >= 0) {
      playerState.queue[existingIdx] = normalized;
      playerState.index = existingIdx;
    } else {
      const genOnly = playerState.queue.filter((t) => t.source === "generated");
      genOnly.push(normalized);
      playerState.queue = genOnly;
      playerState.index = genOnly.length - 1;
    }

    syncEmbedVisibility();
    syncPlayerMount();
    renderTrackMeta(normalized);
    syncGeneratedActionsUI(normalized);
    syncPlayIcons();
    renderProgress(0, 0);
    setNotice(isTrustedBlobUrl(playUrl) && track.local_only ? "Playing cached copy from this device." : "");
    setStatus("LOADING");

    const audio = ensureGenAudio();
    audio.volume = (playerState.isMuted ? 0 : playerState.volume) / 100;
    audio.muted = playerState.isMuted || playerState.volume === 0;
    audio.src = playUrl;
    audio.load();
    const playPromise = audio.play();
    if (playPromise && typeof playPromise.catch === "function") {
      playPromise.catch(() => {
        if (reqSeq !== playRequestSeq || playerState.activeSource !== "generated") return;
        if (audio.error || $("music-status")?.textContent === "EXPIRED") return;
        playerState.isPlaying = false;
        setStatus("PAUSED");
        setNotice("Tap play to listen to your generated song.");
        syncPlayIcons();
      });
    }
  }

  // ------------------------------------------------------------------
  // YouTube IFrame Player API
  // ------------------------------------------------------------------
  const ytReadyCallbacks = [];
  let prevYtApiReady = null;
  function handleYtApiReady() {
    if (typeof prevYtApiReady === "function" && prevYtApiReady !== handleYtApiReady) {
      try {
        prevYtApiReady();
      } catch {
        // ignore
      }
    }
    playerState.ytReady = true;
    playerState.ytLoading = false;
    while (ytReadyCallbacks.length) {
      const entry = ytReadyCallbacks.shift();
      try {
        entry.onReady?.();
      } catch {
        // ignore
      }
    }
  }

  function flushYtError() {
    while (ytReadyCallbacks.length) {
      const entry = ytReadyCallbacks.shift();
      try {
        entry.onError?.();
      } catch {
        // ignore
      }
    }
  }

  function ensureYouTubeApi(onReady, onError) {
    if (window.YT && window.YT.Player) {
      playerState.ytReady = true;
      playerState.ytLoading = false;
      onReady();
      return;
    }
    ytReadyCallbacks.push({ onReady, onError });
    if (!playerState.ytLoading) {
      playerState.ytLoading = true;
      if (window.onYouTubeIframeAPIReady !== handleYtApiReady) {
        prevYtApiReady = window.onYouTubeIframeAPIReady;
        window.onYouTubeIframeAPIReady = handleYtApiReady;
      }
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.async = true;
      tag.onerror = () => {
        playerState.ytLoading = false;
        tag.remove();
        flushYtError();
      };
      document.head.appendChild(tag);
    }
  }

  function clearYtRetry() {
    if (playerState.ytRetryTimer) {
      clearTimeout(playerState.ytRetryTimer);
      playerState.ytRetryTimer = null;
    }
  }

  function playYouTubeTrack(track, reqSeq = ++playRequestSeq, { resumeSec = 0, autoPlay = true } = {}) {
    if (!track || !track.id) return;
    clearYtRetry();
    playerState.ytFailedId = null;
    playerState.ytPendingId = track.id;
    playerState.ytPendingResumeSec = resumeSec > 1 ? resumeSec : 0;
    playerState.ytPendingAutoPlay = autoPlay !== false;
    playerState.isPlaying = false;
    stopSpotifyPlayback();
    stopGeneratedPlayback();
    pauseOtherVideo();
    playerState.activeSource = "youtube";
    playerState.spUsingEmbed = false;
    setNotice("");
    renderTrackMeta(track);
    renderProgress(0, 0);
    syncEmbedVisibility();
    syncPlayIcons();
    syncVolumeUI();
    setStatus("LOADING…");

    const load = () => {
      if (reqSeq !== playRequestSeq || playerState.activeSource !== "youtube") return;
      const target = playerState.queue[playerState.index] || track;
      if (!target?.id) return;
      if (!playerState.ytPlayer) {
        playerState.ytPlayerReady = false;
        const initialVideoId = target.id;
        playerState.ytPendingId = target.id;
        playerState.ytPlayer = new window.YT.Player("yt-player-host", {
          height: "180",
          width: "100%",
          videoId: target.id,
          playerVars: {
            autoplay: playerState.ytPendingAutoPlay ? 1 : 0,
            start: playerState.ytPendingResumeSec > 1 ? Math.floor(playerState.ytPendingResumeSec) : undefined,
            playsinline: 1,
            rel: 0,
            modestbranding: 1,
            origin: window.location.origin,
          },
          events: {
            onReady: (e) => {
              playerState.ytPlayerReady = true;
              e.target.setVolume?.(playerState.volume);
              if (playerState.isMuted || playerState.volume === 0) e.target.mute?.();
              else e.target.unMute?.();
              const pendingId = playerState.ytPendingId;
              const pendingResume = Number(playerState.ytPendingResumeSec) || 0;
              const shouldAutoPlay = playerState.ytPendingAutoPlay !== false;
              playerState.ytPendingId = null;
              playerState.ytPendingResumeSec = 0;
              playerState.ytPendingAutoPlay = true;
              if (playerState.activeSource !== "youtube" || !pendingId) {
                try {
                  e.target.stopVideo?.();
                } catch {
                  // ignore
                }
                return;
              }
              pauseOtherVideo();
              if (pendingId !== initialVideoId && typeof e.target.loadVideoById === "function") {
                e.target.loadVideoById({ videoId: pendingId, startSeconds: pendingResume > 1 ? pendingResume : 0 });
              } else if (pendingResume > 1 && typeof e.target.seekTo === "function") {
                try {
                  e.target.seekTo(pendingResume, true);
                } catch {
                  // ignore
                }
              }
              if (shouldAutoPlay) e.target.playVideo?.();
              else e.target.pauseVideo?.();
            },
            onStateChange: (e) => {
              if (playerState.activeSource !== "youtube") return;
              const YT = window.YT.PlayerState;
              const cur = playerState.queue[playerState.index];
              if (e.data === YT.PLAYING) {
                clearYtRetry();
                pauseOtherVideo();
                playerState.ytFailedId = null;
                playerState.isPlaying = true;
                setStatus("PLAYING");
                setNotice("");
                startProgressTimer();
                try {
                  renderProgress(e.target.getCurrentTime(), e.target.getDuration());
                } catch {
                  // ignore
                }
              } else if (e.data === YT.PAUSED) {
                playerState.isPlaying = false;
                stopProgressTimer();
                setStatus("PAUSED");
              } else if (e.data === YT.ENDED) {
                playerState.isPlaying = false;
                stopProgressTimer();
                if (!playNext()) {
                  setStatus("ENDED");
                }
              } else if (e.data === YT.BUFFERING) {
                setStatus("BUFFERING…");
              } else if (e.data === YT.UNSTARTED || e.data === YT.CUED) {
                if (!cur || playerState.ytFailedId !== cur.id) {
                  setStatus("TAP PLAY");
                }
              }
              syncPlayIcons();
            },
            onError: (e) => {
              if (playerState.activeSource !== "youtube") return;
              clearYtRetry();
              stopProgressTimer();
              const cur = playerState.queue[playerState.index] || track;
              const code = Number(e?.data || 0);
              playerState.ytFailedId = cur?.id || track.id;
              playerState.isPlaying = false;
              syncPlayIcons();

              const openUrl = safeHttps(cur?.url);
              const openFn = openUrl
                ? () => window.open(openUrl, "_blank", "noopener,noreferrer")
                : null;
              const hasNext = playerState.index + 1 < playerState.queue.length;
              if (code === 5) {
                setStatus("TAP PLAY");
                setNotice(
                  "Browser player couldn't stream this video — tap Open to play on YouTube.",
                  openFn ? "OPEN" : "",
                  openFn,
                );
                return;
              }
              setStatus("BLOCKED");
              const reason = code === 100 ? "Video unavailable" : "Embed restricted by uploader";
              setNotice(
                hasNext
                  ? `${reason} — trying next track…`
                  : `${reason} — open in YouTube to play.`,
                openFn ? "OPEN" : "",
                openFn,
              );
              if (hasNext) {
                const retrySeq = playRequestSeq;
                playerState.ytRetryTimer = setTimeout(() => {
                  playerState.ytRetryTimer = null;
                  if (playerState.activeSource === "youtube" && playRequestSeq === retrySeq) {
                    playNext();
                  }
                }, 1200);
              }
            },
          },
        });
      } else if (!playerState.ytPlayerReady) {
        playerState.ytPendingId = target.id;
      } else if (typeof playerState.ytPlayer.loadVideoById === "function") {
        playerState.ytPendingId = null;
        pauseOtherVideo();
        playerState.ytPlayer.loadVideoById(target.id);
        playerState.ytPlayer.setVolume?.(playerState.volume);
        if (playerState.isMuted || playerState.volume === 0) playerState.ytPlayer.mute?.();
        else playerState.ytPlayer.unMute?.();
        playerState.ytPlayer.playVideo();
      }
    };

    const onScriptError = () => {
      if (reqSeq !== playRequestSeq || playerState.activeSource !== "youtube") return;
      clearYtRetry();
      stopProgressTimer();
      playerState.ytPendingId = null;
      playerState.isPlaying = false;
      syncPlayIcons();
      setStatus("ERROR");
      const openUrl = safeHttps(track.url);
      const openFn = openUrl ? () => window.open(openUrl, "_blank", "noopener,noreferrer") : null;
      setNotice(
        "Couldn't load the YouTube player script — check your connection or ad blocker and try again.",
        openFn ? "OPEN" : "",
        openFn,
      );
    };

    ensureYouTubeApi(load, onScriptError);
  }

  function stopYouTubePlayback() {
    clearYtRetry();
    stopProgressTimer();
    playerState.ytFailedId = null;
    playerState.ytPendingId = null;
    if (
      playerState.ytPlayer &&
      playerState.ytPlayerReady &&
      typeof playerState.ytPlayer.stopVideo === "function"
    ) {
      try {
        playerState.ytPlayer.stopVideo();
      } catch {
        // ignore
      }
    }
  }

  // ------------------------------------------------------------------
  // Spotify OAuth 2.0 PKCE + Web Playback SDK + Embed Fallback
  // ------------------------------------------------------------------
  function getSpotifyClientId() {
    return (localStorage.getItem(STORAGE.spClientId) || "").trim();
  }

  function isSpotifyConnected() {
    return Boolean(localStorage.getItem(STORAGE.spAccess) || localStorage.getItem(STORAGE.spRefresh));
  }

  function b64url(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  async function sha256(plain) {
    const data = new TextEncoder().encode(plain);
    const hash = await crypto.subtle.digest("SHA-256", data);
    return new Uint8Array(hash);
  }

  async function connectSpotify() {
    const input = $("cfg-spotify-client-id");
    const cid = ((input && input.value) || getSpotifyClientId()).trim();
    if (!cid) {
      notify("Enter your Spotify App Client ID first in Settings.", "warn");
      return;
    }
    localStorage.setItem(STORAGE.spClientId, cid);
    if (!window.crypto?.subtle) {
      notify("HTTPS is required for Spotify OAuth PKCE.", "warn");
      return;
    }
    const rnd = new Uint8Array(48);
    crypto.getRandomValues(rnd);
    const verifier = b64url(rnd);
    const challenge = b64url(await sha256(verifier));
    const stBytes = new Uint8Array(12);
    crypto.getRandomValues(stBytes);
    const oauthState = b64url(stBytes);
    localStorage.setItem(STORAGE.spVerifier, verifier);
    localStorage.setItem(STORAGE.spState, oauthState);

    const params = new URLSearchParams({
      response_type: "code",
      client_id: cid,
      scope: SPOTIFY_SCOPES,
      redirect_uri: redirectUri(),
      state: oauthState,
      code_challenge_method: "S256",
      code_challenge: challenge,
    });
    window.location.href = `https://accounts.spotify.com/authorize?${params.toString()}`;
  }

  function disconnectSpotify() {
    if (playerState.activeSource === "spotify") {
      playRequestSeq += 1;
      playerState.activeSource = null;
      playerState.isPlaying = false;
      playerState.spUsingEmbed = false;
      stopProgressTimer();
      syncEmbedVisibility();
      syncPlayIcons();
    }
    stopSpotifyPlayback();
    for (const k of [STORAGE.spAccess, STORAGE.spRefresh, STORAGE.spExpires, STORAGE.spUser, STORAGE.spScopes, STORAGE.spVerifier, STORAGE.spState]) {
      localStorage.removeItem(k);
    }
    if (playerState.spPlayer) {
      try {
        playerState.spPlayer.disconnect();
      } catch {
        // ignore
      }
      playerState.spPlayer = null;
      playerState.spDeviceId = null;
    }
    updateSpotifySettingsUI();
    notify("Spotify disconnected.");
  }

  function clearSpotifyPkce() {
    localStorage.removeItem(STORAGE.spVerifier);
    localStorage.removeItem(STORAGE.spState);
  }

  function clearSpotifyAuth() {
    for (const k of [STORAGE.spAccess, STORAGE.spRefresh, STORAGE.spExpires, STORAGE.spUser, STORAGE.spScopes]) {
      localStorage.removeItem(k);
    }
    if (playerState.spPlayer) {
      try {
        playerState.spPlayer.disconnect();
      } catch {
        // ignore
      }
      playerState.spPlayer = null;
      playerState.spDeviceId = null;
    }
    updateSpotifySettingsUI();
  }

  async function handleSpotifyCallback() {
    const url = new URL(window.location.href);
    const code = url.searchParams.get("code");
    const returnedState = url.searchParams.get("state");
    const err = url.searchParams.get("error");
    if (!code && !err) return;

    const savedState = localStorage.getItem(STORAGE.spState);
    if (!savedState || returnedState !== savedState) return;

    url.searchParams.delete("code");
    url.searchParams.delete("state");
    url.searchParams.delete("error");
    window.history.replaceState({}, document.title, url.pathname + url.search + url.hash);

    if (err) {
      clearSpotifyPkce();
      notify(`Spotify authorization declined (${err}).`, "warn");
      return;
    }
    const verifier = localStorage.getItem(STORAGE.spVerifier);
    const cid = getSpotifyClientId();
    if (!verifier || !cid) {
      clearSpotifyPkce();
      return;
    }

    try {
      const res = await fetch("https://accounts.spotify.com/api/token", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          grant_type: "authorization_code",
          code,
          redirect_uri: redirectUri(),
          client_id: cid,
          code_verifier: verifier,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.access_token) {
        clearSpotifyPkce();
        notify(`Spotify token exchange failed: ${data.error_description || data.error || res.status}`, "warn");
        return;
      }
      localStorage.setItem(STORAGE.spAccess, data.access_token);
      if (data.refresh_token) localStorage.setItem(STORAGE.spRefresh, data.refresh_token);
      localStorage.setItem(STORAGE.spScopes, String(data.scope || ""));
      localStorage.setItem(STORAGE.spExpires, String(Date.now() + Number(data.expires_in || 3600) * 1000 - 30000));
      clearSpotifyPkce();
      await fetchSpotifyProfile();
      updateSpotifySettingsUI();
      if (data.scope && !hasSpotifyLibraryScopes()) {
        notify("Spotify connected, but Liked Songs/playlist permissions are missing — reconnect to grant them.", "warn");
      } else {
        notify("Spotify account connected.");
      }
    } catch (e) {
      clearSpotifyPkce();
      notify(`Spotify connection failed: ${e?.message || e}`, "warn");
    }
  }

  let spRefreshPromise = null;

  async function getValidSpotifyToken() {
    const token = localStorage.getItem(STORAGE.spAccess);
    const exp = Number(localStorage.getItem(STORAGE.spExpires) || 0);
    if (token && Date.now() < exp) return token;

    if (spRefreshPromise) return spRefreshPromise;

    const refresh = localStorage.getItem(STORAGE.spRefresh);
    const cid = getSpotifyClientId();
    if (!refresh || !cid) return null;

    spRefreshPromise = (async () => {
      try {
        const res = await fetch("https://accounts.spotify.com/api/token", {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({
            grant_type: "refresh_token",
            refresh_token: refresh,
            client_id: cid,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.access_token) {
          if (res.status === 400 || data?.error === "invalid_grant") {
            clearSpotifyAuth();
          }
          return null;
        }
        localStorage.setItem(STORAGE.spAccess, data.access_token);
        if (data.refresh_token) localStorage.setItem(STORAGE.spRefresh, data.refresh_token);
        if (typeof data.scope === "string" && data.scope.trim()) {
          localStorage.setItem(STORAGE.spScopes, data.scope);
        }
        localStorage.setItem(STORAGE.spExpires, String(Date.now() + Number(data.expires_in || 3600) * 1000 - 30000));
        return data.access_token;
      } catch {
        return null;
      } finally {
        spRefreshPromise = null;
      }
    })();
    return spRefreshPromise;
  }

  async function fetchSpotifyProfile() {
    const token = await getValidSpotifyToken();
    if (!token) return;
    try {
      const res = await fetch("https://api.spotify.com/v1/me", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const me = await res.json();
        const label = `${me.display_name || me.email || "Connected"}${me.product ? ` · ${me.product}` : ""}`;
        localStorage.setItem(STORAGE.spUser, label);
      }
    } catch {
      // ignore
    }
  }

  function hasSpotifyLibraryScopes() {
    const raw = (localStorage.getItem(STORAGE.spScopes) || "").trim();
    if (!raw) return false;
    const set = new Set(raw.split(/\s+/));
    return set.has("user-library-read") && set.has("playlist-read-private");
  }

  function updateSpotifySettingsUI() {
    const uriEl = $("spotify-redirect-uri");
    if (uriEl) uriEl.textContent = redirectUri();
    const input = $("cfg-spotify-client-id");
    if (input && !input.value) input.value = getSpotifyClientId();
    const srcSel = $("cfg-music-source");
    if (srcSel) srcSel.value = playerState.defaultSource;
    const btn = $("btn-spotify-connect");
    const status = $("cfg-spotify-status");
    const connected = isSpotifyConnected();
    if (btn) btn.textContent = connected ? "DISCONNECT" : "CONNECT";
    if (status) {
      if (!connected) {
        status.textContent = "Not connected. Add the Redirect URI below in Spotify Developer Dashboard.";
      } else if (!hasSpotifyLibraryScopes()) {
        status.textContent = `Connected: ${localStorage.getItem(STORAGE.spUser) || "Spotify account"} — disconnect & reconnect once to enable Liked Songs and playlists.`;
      } else {
        status.textContent = `Connected: ${localStorage.getItem(STORAGE.spUser) || "Spotify account"} (library & playlists ready).`;
      }
    }
  }

  function mapSpotifyTrack(t) {
    if (!t || !t.id || t.is_local || (t.type && t.type !== "track")) return null;
    const ms = Number(t.duration_ms || 0);
    const mins = Math.floor(ms / 60000);
    const secs = String(Math.floor((ms % 60000) / 1000)).padStart(2, "0");
    return {
      id: t.id,
      uri: t.uri || `spotify:track:${t.id}`,
      title: t.name || "Untitled track",
      channel: (t.artists || []).map((a) => a.name).join(", ") || "Spotify",
      duration: ms ? `${mins}:${secs}` : "",
      thumbnail: t.album?.images?.[1]?.url || t.album?.images?.[0]?.url || "",
      url: t.external_urls?.spotify || `https://open.spotify.com/track/${t.id}`,
      source: "spotify",
    };
  }

  function isLikedSongsQuery(query) {
    let low = String(query || "").trim().toLowerCase().replace(/[\s?.!]+$/g, "");
    low = low.replace(/\s+(?:on|from|in|via)\s+spotify\b/g, "").trim();
    low = low.replace(/\bshuffle(?:d)?\b/g, "").trim();
    low = low.replace(/^(?:songs?|music|tracks?)\s+(?:from|in)\s+/g, "").trim();
    low = low.replace(/^(?:my|the)\s+/g, "").trim();
    const noPl = low.replace(/\s+playlist$/g, "").trim();
    return /^(?:liked(?:\s+songs|\s+tracks|\s+music)?|saved(?:\s+songs|\s+tracks|\s+music)?|my\s+library|library|favou?rite(?:\s+songs|\s+tracks)?)$/.test(noPl);
  }

  function extractPlaylistName(query) {
    let low = String(query || "").trim().toLowerCase().replace(/[\s?.!]+$/g, "");
    low = low.replace(/\s+(?:on|from|in|via)\s+spotify\b/g, "").trim();
    low = low.replace(/\bshuffle(?:d)?\b/g, "").trim();
    low = low.replace(/^(?:songs?|music|tracks?)\s+(?:from|in)\s+/g, "").trim();
    const m = low.match(/^(?:playlist\s+(.+)|(.+?)\s+playlist)$/);
    if (!m) return "";
    return (m[1] || m[2] || "").replace(/^(?:my|the|called|named)\s+/g, "").trim();
  }

  function shuffleTracks(list) {
    const out = [...list];
    for (let i = out.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [out[i], out[j]] = [out[j], out[i]];
    }
    return out;
  }

  function showSpotifyReconnectNotice(reason) {
    stopYouTubePlayback();
    stopSpotifyPlayback();
    stopGeneratedPlayback();
    const sec = $("music-player");
    if (sec) sec.hidden = false;
    playerState.activeSource = "spotify";
    playerState.spUsingEmbed = false;
    playerState.isPlaying = false;
    stopProgressTimer();
    renderProgress(0, 0);
    syncEmbedVisibility();
    renderTrackMeta({
      source: "spotify",
      title: "Reconnect Spotify",
      channel: "Updated permission needed for Liked Songs & playlists.",
    }, { skipMediaSession: true });
    syncPlayIcons();
    setStatus("RECONNECT");
    setNotice(reason, "RECONNECT", () => connectSpotify());
  }

  async function searchSpotifyTracks(query) {
    const token = await getValidSpotifyToken();
    if (!token) return { error: "auth", tracks: [] };
    const res = await fetch(
      `https://api.spotify.com/v1/search?type=track&limit=5&q=${encodeURIComponent(query)}`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (res.status === 401) return { error: "auth", tracks: [] };
    if (res.status === 403) return { error: "scope", tracks: [] };
    if (!res.ok) return { error: "http", status: res.status, tracks: [] };
    const data = await res.json();
    const tracks = (data.tracks?.items || []).map(mapSpotifyTrack).filter(Boolean);
    return { tracks };
  }

  async function fetchSpotifyLikedSongs(limit = 50) {
    const token = await getValidSpotifyToken();
    if (!token) return { error: "auth", tracks: [] };
    const res = await fetch(
      `https://api.spotify.com/v1/me/tracks?limit=${Math.min(50, Math.max(1, limit))}`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (res.status === 401) return { error: "auth", tracks: [] };
    if (res.status === 403) return { error: "scope", tracks: [] };
    if (!res.ok) return { error: "http", status: res.status, tracks: [] };
    const data = await res.json();
    const tracks = (data.items || []).map((entry) => mapSpotifyTrack(entry?.track || entry?.item)).filter(Boolean);
    return { tracks, label: "Liked Songs" };
  }

  async function fetchSpotifyPlaylistTracks(name) {
    const token = await getValidSpotifyToken();
    if (!token) return { error: "auth", tracks: [] };
    const listRes = await fetch("https://api.spotify.com/v1/me/playlists?limit=50", {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (listRes.status === 401) return { error: "auth", tracks: [] };
    if (listRes.status === 403) return { error: "scope", tracks: [] };
    if (!listRes.ok) return { error: "http", status: listRes.status, tracks: [] };
    const listData = await listRes.json();
    const playlists = listData.items || [];
    const targetLow = String(name || "").trim().toLowerCase();
    const match =
      playlists.find((p) => String(p?.name || "").trim().toLowerCase() === targetLow) ||
      playlists.find((p) => String(p?.name || "").trim().toLowerCase().includes(targetLow));
    if (!match || !match.id) {
      return { error: "not_found", tracks: [], label: name };
    }

    // Spotify Feb 2026 Web API replaced /playlists/{id}/tracks with /playlists/{id}/items (returning `item` or `track`)
    let itemsRes = await fetch(
      `https://api.spotify.com/v1/playlists/${encodeURIComponent(match.id)}/items?limit=50`,
      { headers: { Authorization: `Bearer ${token}` } },
    );
    if (itemsRes.status === 404) {
      itemsRes = await fetch(
        `https://api.spotify.com/v1/playlists/${encodeURIComponent(match.id)}/tracks?limit=50`,
        { headers: { Authorization: `Bearer ${token}` } },
      );
    }
    if (itemsRes.status === 401) return { error: "auth", tracks: [] };
    if (itemsRes.status === 403) return { error: "scope", tracks: [] };
    if (!itemsRes.ok) return { error: "http", status: itemsRes.status, tracks: [] };
    const itemsData = await itemsRes.json();
    const tracks = (itemsData.items || [])
      .map((entry) => mapSpotifyTrack(entry?.item || entry?.track))
      .filter(Boolean);
    return { tracks, playlistId: match.id, label: match.name || name };
  }

  const spSdkWaiters = [];
  let spSdkPromise = null;
  let prevSpSdkReady = null;

  function flushSpSdkWaiters(ok) {
    while (spSdkWaiters.length) {
      const fn = spSdkWaiters.shift();
      try {
        fn(ok);
      } catch {
        // ignore
      }
    }
  }

  function handleSpSdkReady() {
    if (typeof prevSpSdkReady === "function" && prevSpSdkReady !== handleSpSdkReady) {
      try {
        prevSpSdkReady();
      } catch {
        // ignore
      }
    }
    playerState.spSdkLoading = false;
    flushSpSdkWaiters(true);
  }

  function ensureSpotifySdk() {
    if (playerState.spDeviceId && playerState.spPlayer) {
      return Promise.resolve(playerState.spDeviceId);
    }
    if (spSdkPromise) {
      return spSdkPromise;
    }
    let settled = false;
    let promise;
    promise = new Promise((resolve) => {
      let createdPlayer = null;
      let waiterFn = null;

      const finish = (id) => {
        if (settled) return;
        settled = true;
        clearTimeout(timeoutId);
        if (waiterFn) {
          const idx = spSdkWaiters.indexOf(waiterFn);
          if (idx >= 0) spSdkWaiters.splice(idx, 1);
          waiterFn = null;
        }
        if (!id && createdPlayer) {
          try {
            createdPlayer.disconnect();
          } catch {
            // ignore
          }
          if (playerState.spPlayer === createdPlayer) {
            playerState.spPlayer = null;
            playerState.spDeviceId = null;
          }
        }
        if (spSdkPromise === promise) spSdkPromise = null;
        resolve(id || null);
      };

      // Start timeout immediately so hung/blocked SDK script loads fall back cleanly
      const timeoutId = setTimeout(() => finish(null), 5000);

      const setup = () => {
        if (settled || !isSpotifyConnected() || !window.Spotify?.Player) {
          finish(null);
          return;
        }
        if (playerState.spPlayer) {
          try {
            playerState.spPlayer.disconnect();
          } catch {
            // ignore
          }
          playerState.spPlayer = null;
          playerState.spDeviceId = null;
        }
        let player;
        try {
          player = new window.Spotify.Player({
            name: "J.A.R.V.I.S. HUD",
            getOAuthToken: async (cb) => {
              const t = await getValidSpotifyToken();
              if (t) cb(t);
            },
            volume: playerState.isMuted ? 0 : playerState.volume / 100,
          });
        } catch {
          finish(null);
          return;
        }
        createdPlayer = player;
        player.addListener("ready", ({ device_id }) => {
          if (playerState.spPlayer === player) {
            playerState.spDeviceId = device_id;
            finish(device_id);
          } else {
            finish(null);
          }
        });
        player.addListener("not_ready", () => {
          if (playerState.spPlayer === player) {
            playerState.spDeviceId = null;
          }
        });
        player.addListener("player_state_changed", (st) => {
          if (!st || playerState.activeSource !== "spotify" || playerState.spUsingEmbed) return;
          if (!st.paused) pauseOtherVideo();
          const sdkTrack = st.track_window?.current_track;
          if (sdkTrack?.id) {
            const idx = playerState.queue.findIndex((t) => t.id === sdkTrack.id);
            if (idx >= 0) {
              playerState.index = idx;
              renderTrackMeta(playerState.queue[idx]);
            } else {
              renderTrackMeta({
                id: sdkTrack.id,
                uri: sdkTrack.uri,
                title: sdkTrack.name || "Spotify Track",
                channel: (sdkTrack.artists || []).map((a) => a.name).join(", ") || "Spotify",
                thumbnail: sdkTrack.album?.images?.[0]?.url || "",
                url: `https://open.spotify.com/track/${sdkTrack.id}`,
                source: "spotify",
              });
            }
          }
          playerState.isPlaying = !st.paused;
          playerState.spLastUpdateMs = Date.now();
          renderProgress((st.position || 0) / 1000, (st.duration || 0) / 1000);
          if (playerState.isPlaying) startProgressTimer();
          else stopProgressTimer();
          setStatus(st.paused ? "PAUSED" : "PLAYING");
          syncPlayIcons();
        });
        for (const ev of ["initialization_error", "authentication_error", "account_error", "playback_error"]) {
          player.addListener(ev, () => finish(null));
        }
        playerState.spPlayer = player;
        try {
          Promise.resolve(player.connect())
            .then((ok) => {
              if (ok === false) finish(null);
            })
            .catch(() => finish(null));
        } catch {
          finish(null);
        }
      };

      if (window.Spotify && window.Spotify.Player) {
        setup();
        return;
      }
      waiterFn = (ok) => {
        if (!ok) finish(null);
        else setup();
      };
      spSdkWaiters.push(waiterFn);
      if (!playerState.spSdkLoading) {
        playerState.spSdkLoading = true;
        if (window.onSpotifyWebPlaybackSDKReady !== handleSpSdkReady) {
          prevSpSdkReady = window.onSpotifyWebPlaybackSDKReady;
          window.onSpotifyWebPlaybackSDKReady = handleSpSdkReady;
        }
        const tag = document.createElement("script");
        tag.src = "https://sdk.scdn.co/spotify-player.js";
        tag.async = true;
        tag.onerror = () => {
          playerState.spSdkLoading = false;
          tag.remove();
          flushSpSdkWaiters(false);
        };
        document.head.appendChild(tag);
      }
    });
    if (!settled) spSdkPromise = promise;
    return promise;
  }

  async function playSpotifyTrack(track, { playlistId = "", reqSeq = ++playRequestSeq } = {}) {
    if (!track || reqSeq !== playRequestSeq) return;
    stopYouTubePlayback();
    stopGeneratedPlayback();
    pauseOtherVideo();
    playerState.activeSource = "spotify";
    playerState.spUsingEmbed = false;
    playerState.isPlaying = false;
    stopProgressTimer();
    renderProgress(0, 0);
    renderTrackMeta(track);
    syncEmbedVisibility();
    syncPlayIcons();
    setStatus("CONNECTING…");

    const token = await getValidSpotifyToken();
    if (reqSeq !== playRequestSeq) return;
    const deviceId = token ? await ensureSpotifySdk() : null;
    if (reqSeq !== playRequestSeq) return;
    if (token && deviceId && track.uri) {
      const slice = playerState.queue
        .slice(Math.max(0, playerState.index), Math.max(0, playerState.index) + 50)
        .filter((t) => t?.source === "spotify" && t.uri)
        .map((t) => t.uri);
      const uris = slice.length ? slice : [track.uri];
      try {
        const res = await fetch(`https://api.spotify.com/v1/me/player/play?device_id=${encodeURIComponent(deviceId)}`, {
          method: "PUT",
          headers: {
            Authorization: `Bearer ${token}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ uris }),
        });
        if (reqSeq !== playRequestSeq) {
          if (res.status === 204 || res.ok) {
            try {
              playerState.spPlayer?.pause?.();
            } catch {
              // ignore
            }
          }
          return;
        }
        if (res.status === 204 || res.ok) {
          pauseOtherVideo();
          playerState.spUsingEmbed = false;
          playerState.isPlaying = true;
          setNotice("");
          setStatus("PLAYING");
          syncEmbedVisibility();
          syncPlayIcons();
          return;
        }
      } catch {
        if (reqSeq !== playRequestSeq) return;
        // Fall through to official Spotify Embed
      }
    }

    if (reqSeq !== playRequestSeq) return;
    // Upgrade to official Spotify Embed IFrame Controller API for real play/pause, seek, progress, and track-end events
    pauseOtherVideo();
    playerState.spUsingEmbed = true;
    playerState.isPlaying = false;
    stopProgressTimer();
    renderProgress(0, 0);
    const targetUri = playlistId ? `spotify:playlist:${playlistId}` : `spotify:track:${track.id}`;
    const spFrame = $("spotify-embed-frame");
    const spHost = $("spotify-embed-host");

    const usePlainIframe = () => {
      if (reqSeq !== playRequestSeq) return;
      if (spHost) spHost.hidden = true;
      if (spFrame) {
        spFrame.hidden = false;
        spFrame.src = playlistId
          ? `https://open.spotify.com/embed/playlist/${encodeURIComponent(playlistId)}?utm_source=generator&theme=0`
          : `https://open.spotify.com/embed/track/${encodeURIComponent(track.id)}?utm_source=generator&theme=0`;
      }
      setNotice("Spotify preview/player ready — tap play inside Spotify if needed.");
      setStatus("SPOTIFY EMBED");
      syncEmbedVisibility();
      syncPlayIcons();
    };

    const bindController = (controller) => {
      playerState.spEmbedController = controller;
      playerState.spEmbedLastPosMs = 0;
      controller.addListener("playback_update", (e) => {
        if (playerState.activeSource !== "spotify" || !playerState.spUsingEmbed) return;
        const data = e?.data || {};
        const posMs = Number(data.position) || 0;
        const durMs = Number(data.duration) || 0;
        const paused = Boolean(data.isPaused);
        playerState.isPlaying = !paused;
        if (durMs > 0) renderProgress(posMs / 1000, durMs / 1000);
        setStatus(paused ? "PAUSED" : "PLAYING");
        syncPlayIcons();
        // Detect natural end: was near end and transitioned to paused at 0 or >= duration - 800ms
        if (
          !playlistId &&
          paused &&
          durMs > 3000 &&
          playerState.spEmbedLastPosMs >= durMs - 1500 &&
          (posMs === 0 || posMs >= durMs - 800) &&
          playerState.queue.length > 1
        ) {
          playerState.spEmbedLastPosMs = 0;
          playNext();
          return;
        }
        playerState.spEmbedLastPosMs = posMs;
      });
    };

    if (spHost && playerState.spEmbedController?.loadUri) {
      if (spFrame) {
        spFrame.src = "about:blank";
        spFrame.hidden = true;
      }
      spHost.hidden = false;
      playerState.spEmbedLastPosMs = 0;
      try {
        playerState.spEmbedController.loadUri(targetUri);
        playerState.spEmbedController.play?.();
        setNotice("Spotify Embed Controller active — real play/pause & seek enabled.");
        setStatus("LOADING");
        syncEmbedVisibility();
        syncPlayIcons();
        return;
      } catch {
        // Fall through to recreating controller / plain iframe
      }
    }

    if (spHost) {
      try {
        const api = await loadSpotifyEmbedApi();
        if (reqSeq !== playRequestSeq) return;
        if (api?.createController) {
          if (spFrame) {
            spFrame.src = "about:blank";
            spFrame.hidden = true;
          }
          spHost.hidden = false;
          spHost.innerHTML = "";
          const mount = document.createElement("div");
          spHost.appendChild(mount);
          api.createController(
            mount,
            { uri: targetUri, width: "100%", height: 152 },
            (controller) => {
              if (reqSeq !== playRequestSeq) {
                try { controller.destroy?.(); } catch {}
                return;
              }
              bindController(controller);
              try { controller.play?.(); } catch {}
              setNotice("Spotify Embed Controller active — real play/pause & seek enabled.");
              setStatus("SPOTIFY EMBED");
              syncEmbedVisibility();
              syncPlayIcons();
            },
          );
          return;
        }
      } catch {
        // Fallback to plain iframe below
      }
    }
    usePlainIframe();
  }

  function loadSpotifyEmbedApi() {
    if (playerState.spEmbedApi) return Promise.resolve(playerState.spEmbedApi);
    if (playerState.spEmbedApiPromise) return playerState.spEmbedApiPromise;
    playerState.spEmbedApiPromise = new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        playerState.spEmbedApiPromise = null;
        reject(new Error("Spotify IFrame API timeout"));
      }, 4500);
      const prevReady = window.onSpotifyIframeApiReady;
      window.onSpotifyIframeApiReady = (IFrameAPI) => {
        clearTimeout(timer);
        playerState.spEmbedApi = IFrameAPI;
        if (typeof prevReady === "function") prevReady(IFrameAPI);
        resolve(IFrameAPI);
      };
      if (!document.querySelector('script[src*="open.spotify.com/embed/iframe-api"]')) {
        const tag = document.createElement("script");
        tag.src = "https://open.spotify.com/embed/iframe-api/v1";
        tag.async = true;
        tag.onerror = () => {
          clearTimeout(timer);
          playerState.spEmbedApiPromise = null;
          reject(new Error("Spotify IFrame API failed to load"));
        };
        document.head.appendChild(tag);
      }
    });
    return playerState.spEmbedApiPromise;
  }

  function stopSpotifyPlayback() {
    stopProgressTimer();
    if (playerState.spPlayer && typeof playerState.spPlayer.pause === "function") {
      try {
        playerState.spPlayer.pause();
      } catch {
        // ignore
      }
    }
    if (playerState.spEmbedController?.pause) {
      try {
        playerState.spEmbedController.pause();
      } catch {
        // ignore
      }
    }
    const spFrame = $("spotify-embed-frame");
    if (spFrame) {
      spFrame.src = "about:blank";
    }
  }

  function showPlayerNoticeState({ source, title, channel, status, notice, actionLabel = "", actionFn = null }) {
    stopYouTubePlayback();
    stopSpotifyPlayback();
    stopGeneratedPlayback();
    playerState.activeSource = source;
    playerState.spUsingEmbed = false;
    playerState.isPlaying = false;
    stopProgressTimer();
    renderProgress(0, 0);
    syncEmbedVisibility();
    const sec = $("music-player");
    if (sec) sec.hidden = false;
    renderTrackMeta({ source: source || "youtube", title, channel });
    setStatus(status);
    setNotice(notice, actionLabel, actionFn);
    syncPlayIcons();
  }

  // ------------------------------------------------------------------
  // Queue & Control Actions
  // ------------------------------------------------------------------
  async function executePlayRequest(payload) {
    if (!payload) return;
    playerState.pendingPlay = null;
    const reqSeq = ++playRequestSeq;
    if (payload.action === "play_generated_music" && payload.track) {
      playGeneratedTrack(payload.track, reqSeq);
      return;
    }
    const query = String(payload.query || "").trim();
    const requestedSource = payload.requested_source || payload.source || "auto";
    const collection =
      payload.collection ||
      (isLikedSongsQuery(query) ? "liked_songs" : extractPlaylistName(query) ? "playlist" : "track");
    const playlistName = payload.playlist_name || (collection === "playlist" ? extractPlaylistName(query) : "");
    const shouldShuffle = Boolean(payload.shuffle) || /\bshuffle(?:d)?\b/i.test(query);
    const hasYouTubeToken = Boolean(window.JarvisCloud?.getYouTubeAccessToken?.());
    const wantsSpotify =
      requestedSource === "spotify" ||
      (requestedSource !== "youtube" && collection === "liked_songs" && (isSpotifyConnected() || !hasYouTubeToken)) ||
      (requestedSource === "auto" && playerState.defaultSource === "spotify");
    const ytTracks = Array.isArray(payload.tracks) ? payload.tracks : [];
    const openSettings = () => {
      const btn = $("btn-settings");
      if (btn) btn.click();
    };

    if (wantsSpotify) {
      if (!isSpotifyConnected()) {
        if (requestedSource === "auto" && collection === "track" && ytTracks.length) {
          playerState.queue = ytTracks;
          playerState.index = 0;
          playYouTubeTrack(ytTracks[0], reqSeq);
          setNotice("Spotify not connected — playing on YouTube.", "CONNECT", openSettings);
          return;
        }
        showPlayerNoticeState({
          source: "spotify",
          title: collection === "liked_songs" ? "Liked Songs" : (query || "Spotify not connected"),
          channel: "Grant Spotify permission in Settings to play songs.",
          status: "AUTH NEEDED",
          notice: "Connect your Spotify account in Settings to play Spotify tracks.",
          actionLabel: "CONNECT SPOTIFY",
          actionFn: openSettings,
        });
        return;
      }

      let spRes;
      try {
        if (collection === "liked_songs") {
          spRes = await fetchSpotifyLikedSongs(50);
        } else if (collection === "playlist" && playlistName) {
          spRes = await fetchSpotifyPlaylistTracks(playlistName);
        } else {
          spRes = await searchSpotifyTracks(query);
        }
      } catch (err) {
        if (reqSeq !== playRequestSeq) return;
        showPlayerNoticeState({
          source: "spotify",
          title: collection === "liked_songs" ? "Liked Songs" : (playlistName || query || "Spotify"),
          channel: "Could not reach Spotify.",
          status: "ERROR",
          notice: `Spotify request failed: ${err?.message || "network error"}. Please try again.`,
        });
        return;
      }
      if (reqSeq !== playRequestSeq) return;

      if (spRes?.error === "scope") {
        showSpotifyReconnectNotice(
          "Spotify needs permission to read your Liked Songs & playlists — tap Reconnect.",
        );
        return;
      }
      if (spRes?.error === "auth") {
        showSpotifyReconnectNotice("Your Spotify session expired — tap Reconnect.");
        return;
      }
      if (spRes?.error === "http") {
        showPlayerNoticeState({
          source: "spotify",
          title: collection === "liked_songs" ? "Liked Songs" : (playlistName || query || "Spotify"),
          channel: "Spotify returned an error.",
          status: "ERROR",
          notice: `Spotify request failed (HTTP ${spRes.status}). Please try again.`,
        });
        return;
      }
      if (spRes?.error === "not_found") {
        showPlayerNoticeState({
          source: "spotify",
          title: playlistName || "Playlist not found",
          channel: "Spotify library",
          status: "NOT FOUND",
          notice: `Couldn't find a playlist named "${playlistName}" in your Spotify library.`,
        });
        return;
      }

      let spTracks = spRes?.tracks || [];
      if (shouldShuffle && spTracks.length > 1) {
        spTracks = shuffleTracks(spTracks);
      }
      if (spTracks.length) {
        playerState.queue = spTracks;
        playerState.index = 0;
        await playSpotifyTrack(spTracks[0], { playlistId: spRes?.playlistId || "", reqSeq });
        return;
      }
      if (collection === "liked_songs") {
        showPlayerNoticeState({
          source: "spotify",
          title: "Liked Songs",
          channel: "Your Spotify Liked Songs library appears empty.",
          status: "EMPTY",
          notice: "Your Spotify Liked Songs library appears empty.",
        });
        return;
      }
      if (requestedSource === "auto" && ytTracks.length) {
        playerState.queue = ytTracks;
        playerState.index = 0;
        playYouTubeTrack(ytTracks[0], reqSeq);
        setNotice(`No Spotify match for "${query}" — playing from YouTube.`);
        return;
      }
      showPlayerNoticeState({
        source: "spotify",
        title: query || "No results",
        channel: "No matching tracks found on Spotify.",
        status: "NOT FOUND",
        notice: `No Spotify results for "${query}".`,
      });
      notify(`No Spotify results for "${query}".`, "warn");
      return;
    }

    const wantsYouTubeLibrary =
      (requestedSource === "youtube" && (collection === "liked_songs" || (collection === "playlist" && playlistName))) ||
      (collection === "liked_songs" && hasYouTubeToken) ||
      (collection === "playlist" && playlistName && hasYouTubeToken);

    if (wantsYouTubeLibrary) {
      const ytToken = window.JarvisCloud?.getYouTubeAccessToken?.() || "";
      if (ytToken) {
        const ytLib = await fetchYouTubeCollection(ytToken, collection, playlistName);
        if (reqSeq !== playRequestSeq) return;
        if (ytLib.error === "auth") {
          showPlayerNoticeState({
            source: "youtube",
            title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
            channel: "Your YouTube link expired.",
            status: "RECONNECT",
            notice: "Your YouTube link expired — link YouTube again in Settings.",
            actionLabel: "LINK YOUTUBE",
            actionFn: openSettings,
          });
          return;
        }
        if (ytLib.error === "scope") {
          showPlayerNoticeState({
            source: "youtube",
            title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
            channel: "Missing YouTube read permission.",
            status: "RECONNECT",
            notice: "YouTube permission denied — re-link YouTube in Settings to access your library.",
            actionLabel: "LINK YOUTUBE",
            actionFn: openSettings,
          });
          return;
        }
        if (ytLib.error === "http" || ytLib.error === "network") {
          showPlayerNoticeState({
            source: "youtube",
            title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
            channel: "Could not load YouTube library.",
            status: "ERROR",
            notice:
              ytLib.error === "http"
                ? `YouTube request failed (HTTP ${ytLib.status}). Please try again.`
                : "Couldn't reach YouTube — check your connection and try again.",
          });
          return;
        }
        if (ytLib.tracks.length) {
          playerState.queue = shouldShuffle && ytLib.tracks.length > 1 ? shuffleTracks(ytLib.tracks) : ytLib.tracks;
          playerState.index = 0;
          playYouTubeTrack(playerState.queue[0], reqSeq);
          return;
        }
        if (requestedSource === "auto" && collection === "playlist" && ytTracks.length) {
          playerState.queue = shouldShuffle && ytTracks.length > 1 ? shuffleTracks(ytTracks) : ytTracks;
          playerState.index = 0;
          playYouTubeTrack(playerState.queue[0], reqSeq);
          return;
        }
        showPlayerNoticeState({
          source: "youtube",
          title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
          channel: collection === "liked_songs" ? "No liked videos found." : "Playlist not found.",
          status: collection === "liked_songs" ? "EMPTY" : "NOT FOUND",
          notice:
            collection === "liked_songs"
              ? "No liked YouTube videos were found on your linked account."
              : `Couldn't find a YouTube playlist named "${playlistName}".`,
        });
        return;
      }
      showPlayerNoticeState({
        source: "youtube",
        title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
        channel: "Link YouTube in Settings to access your private library.",
        status: "AUTH NEEDED",
        notice: "Link YouTube in Settings to play your private playlists or liked videos.",
        actionLabel: "LINK YOUTUBE",
        actionFn: openSettings,
      });
      return;
    }

    if (ytTracks.length) {
      playerState.queue = shouldShuffle && ytTracks.length > 1 ? shuffleTracks(ytTracks) : ytTracks;
      playerState.index = 0;
      playYouTubeTrack(playerState.queue[0], reqSeq);
      return;
    }
    showPlayerNoticeState({
      source: null,
      title: query || "No results",
      channel: "No playable YouTube track found.",
      status: "NOT FOUND",
      notice: `No playable YouTube track found for "${query}".`,
    });
  }

  async function fetchYouTubeCollection(accessToken, collection, playlistName) {
    const headers = { Authorization: `Bearer ${accessToken}` };
    const toTrack = (item, fallbackId = "") => {
      const sn = item?.snippet || {};
      const vid = fallbackId || sn?.resourceId?.videoId || item?.id || "";
      if (!vid || typeof vid !== "string") return null;
      return {
        id: vid,
        source: "youtube",
        title: sn.title || "YouTube Video",
        channel: sn.videoOwnerChannelTitle || sn.channelTitle || "YouTube",
        thumbnail: sn.thumbnails?.medium?.url || sn.thumbnails?.default?.url || "",
        url: `https://www.youtube.com/watch?v=${encodeURIComponent(vid)}`,
      };
    };
    const errorFromStatus = (status) => {
      if (status === 401) {
        try {
          window.JarvisCloud?.clearYouTubeToken?.();
        } catch {
          // ignore
        }
        return { error: "auth", status, tracks: [] };
      }
      if (status === 403) return { error: "scope", status, tracks: [] };
      return { error: "http", status, tracks: [] };
    };
    try {
      if (collection === "liked_songs") {
        const res = await fetch("https://www.googleapis.com/youtube/v3/videos?part=snippet&myRating=like&maxResults=25", { headers });
        if (!res.ok) return errorFromStatus(res.status);
        const data = await res.json();
        return { tracks: (data.items || []).map((it) => toTrack(it, it.id)).filter(Boolean) };
      }
      const plRes = await fetch("https://www.googleapis.com/youtube/v3/playlists?part=snippet&mine=true&maxResults=50", { headers });
      if (!plRes.ok) return errorFromStatus(plRes.status);
      const plData = await plRes.json();
      const target = String(playlistName || "").toLowerCase().trim();
      const found = (plData.items || []).find((p) => String(p?.snippet?.title || "").toLowerCase().includes(target));
      if (!found?.id) return { error: "not_found", tracks: [] };
      const itRes = await fetch(`https://www.googleapis.com/youtube/v3/playlistItems?part=snippet&playlistId=${encodeURIComponent(found.id)}&maxResults=25`, { headers });
      if (!itRes.ok) return errorFromStatus(itRes.status);
      const itData = await itRes.json();
      return { tracks: (itData.items || []).map((it) => toTrack(it)).filter(Boolean) };
    } catch (err) {
      return { error: "network", message: err?.message || String(err), tracks: [] };
    }
  }

  function playNext() {
    if (!playerState.queue.length) return false;
    if (playerState.index + 1 >= playerState.queue.length) return false;
    playerState.pendingPlay = null;
    playerState.index += 1;
    const t = playerState.queue[playerState.index];
    if (t.source === "spotify") playSpotifyTrack(t);
    else if (t.source === "generated") playGeneratedTrack(t);
    else playYouTubeTrack(t);
    return true;
  }

  function playPrev() {
    if (!playerState.queue.length) return;
    playerState.pendingPlay = null;
    if (playerState.index <= 0) playerState.index = 0;
    else playerState.index -= 1;
    const t = playerState.queue[playerState.index];
    if (t.source === "spotify") playSpotifyTrack(t);
    else if (t.source === "generated") playGeneratedTrack(t);
    else playYouTubeTrack(t);
  }

  function control(command, value) {
    const cmd = String(command || "").toLowerCase();
    if (cmd === "stop" || cmd === "close") {
      playRequestSeq += 1;
      playerState.pendingPlay = null;
      stopYouTubePlayback();
      stopSpotifyPlayback();
      stopGeneratedPlayback();
      playerState.activeSource = null;
      playerState.spUsingEmbed = false;
      playerState.isPlaying = false;
      playerState.queue = [];
      playerState.index = -1;
      syncEmbedVisibility();
      renderProgress(0, 0);
      setNotice("");
      const sec = $("music-player");
      if (sec) sec.hidden = true;
      setStatus("IDLE");
      syncPlayIcons();
      clearMediaSession();
      return;
    }
    if (cmd === "next" || cmd === "skip") {
      playNext();
      return;
    }
    if (cmd === "prev" || cmd === "previous") {
      playPrev();
      return;
    }
    if (cmd === "pause") {
      if (playerState.activeSource === "spotify" && playerState.spUsingEmbed) {
        if (playerState.spEmbedController?.pause) {
          try {
            playerState.spEmbedController.pause();
          } catch {
            // ignore
          }
          playerState.isPlaying = false;
          stopProgressTimer();
          setStatus("PAUSED");
          syncPlayIcons();
          return;
        }
        const spFrame = $("spotify-embed-frame");
        if (spFrame) spFrame.src = "about:blank";
        playerState.spUsingEmbed = false;
        playerState.isPlaying = false;
        stopProgressTimer();
        setStatus("PAUSED");
        setNotice("Spotify embed paused — tap play to reload.");
        syncEmbedVisibility();
        syncPlayIcons();
        return;
      }
      if (playerState.activeSource === "youtube") {
        playerState.ytPendingId = null;
        if (playerState.ytPlayerReady && playerState.ytPlayer?.pauseVideo) {
          playerState.ytPlayer.pauseVideo();
        }
      } else if (playerState.activeSource === "spotify" && playerState.spPlayer?.pause) {
        playerState.spPlayer.pause();
      } else if (playerState.activeSource === "generated" && playerState.genAudio) {
        playerState.genAudio.pause();
      }
      playerState.isPlaying = false;
      stopProgressTimer();
      setStatus("PAUSED");
      syncPlayIcons();
      return;
    }
    if (cmd === "resume" || cmd === "play") {
      if (playerState.activeSource === "spotify" && playerState.spUsingEmbed) {
        if (playerState.spEmbedController?.resume) {
          pauseOtherVideo();
          try {
            playerState.spEmbedController.resume();
          } catch {
            playerState.spEmbedController.togglePlay?.();
          }
          playerState.isPlaying = true;
          setStatus("PLAYING");
          syncPlayIcons();
          return;
        }
        setStatus("SPOTIFY EMBED");
        return;
      }
      if (playerState.activeSource === "spotify" && !playerState.spUsingEmbed && !playerState.spPlayer?.resume) {
        const curSp = playerState.queue[playerState.index];
        if (curSp?.source === "spotify") {
          playSpotifyTrack(curSp);
        }
        return;
      }
      if (playerState.activeSource === "youtube") {
        pauseOtherVideo();
        if (playerState.ytPlayerReady && playerState.ytPlayer?.playVideo) {
          playerState.ytPlayer.playVideo();
        } else if (playerState.queue[playerState.index]?.id) {
          playerState.ytPendingId = playerState.queue[playerState.index].id;
        }
      } else if (playerState.activeSource === "spotify" && playerState.spPlayer?.resume) {
        pauseOtherVideo();
        playerState.spPlayer.resume();
      } else if (playerState.activeSource === "generated" && playerState.genAudio) {
        if (playerState.genAudio.error || $("music-status")?.textContent === "EXPIRED") {
          setNotice("Track unavailable or expired — regenerate to play again.");
          return;
        }
        pauseOtherVideo();
        playerState.genAudio.play().catch(() => {
          if (playerState.genAudio?.error || $("music-status")?.textContent === "EXPIRED") return;
          setNotice("Tap play to listen to your generated song.");
        });
      }
      return;
    }
    if (cmd === "mute") {
      playerState.isMuted = true;
      if (playerState.ytPlayer) playerState.ytPlayer.mute?.();
      if (playerState.spPlayer) playerState.spPlayer.setVolume?.(0);
      if (playerState.genAudio) playerState.genAudio.muted = true;
      syncVolumeUI();
      return;
    }
    if (cmd === "unmute") {
      playerState.isMuted = false;
      const targetVol = playerState.volume > 0 ? playerState.volume : playerState.lastNonZeroVolume || 80;
      applyVolume(targetVol);
      return;
    }
    if (cmd === "volume_up") {
      applyVolume((playerState.isMuted ? 0 : playerState.volume) + 10);
      return;
    }
    if (cmd === "volume_down") {
      applyVolume((playerState.isMuted ? 0 : playerState.volume) - 10);
      return;
    }
    if (cmd === "volume" && value !== undefined) {
      applyVolume(value);
    }
  }

  function togglePlayPause() {
    if (playerState.isPlaying) control("pause");
    else control("resume");
  }

  function wireUI() {
    const playBtn = $("btn-music-play");
    const prevBtn = $("btn-music-prev");
    const nextBtn = $("btn-music-next");
    const muteBtn = $("btn-music-mute");
    const volSlider = $("music-volume");
    const progWrap = $("music-progress-wrap");
    const vidBtn = $("btn-music-video");
    const closeBtn = $("btn-music-close");
    const lyrBtn = $("btn-music-lyrics");
    const remixBtn = $("btn-music-remix");
    const dlBtn = $("btn-music-download");
    const spBtn = $("btn-spotify-connect");
    const spCopy = $("btn-copy-spotify-uri");
    const srcSel = $("cfg-music-source");
    const spInput = $("cfg-spotify-client-id");

    if (dlBtn) {
      dlBtn.addEventListener("click", (e) => {
        if (
          playerState.activeSource === "generated" &&
          playerState.genCurrentTrack &&
          typeof window.JarvisStudioDownloadFallback === "function"
        ) {
          e.preventDefault();
          window.JarvisStudioDownloadFallback(playerState.genCurrentTrack);
        }
      });
    }
    if (playBtn) playBtn.addEventListener("click", togglePlayPause);
    if (prevBtn) prevBtn.addEventListener("click", playPrev);
    if (nextBtn) nextBtn.addEventListener("click", playNext);
    if (muteBtn) muteBtn.addEventListener("click", () => control(playerState.isMuted ? "unmute" : "mute"));
    if (volSlider) {
      volSlider.addEventListener("input", (e) => {
        applyVolume(e.target.value);
      });
    }
    if (progWrap) {
      progWrap.addEventListener("click", (e) => {
        const rect = progWrap.getBoundingClientRect();
        if (rect.width > 0) {
          seekToPercent((e.clientX - rect.left) / rect.width);
        }
      });
      progWrap.addEventListener("keydown", (e) => {
        if (playerState.durationSec <= 0) return;
        const curPct = playerState.currentSec / playerState.durationSec;
        if (e.key === "ArrowRight") {
          e.preventDefault();
          seekToPercent(curPct + 0.05);
        } else if (e.key === "ArrowLeft") {
          e.preventDefault();
          seekToPercent(curPct - 0.05);
        }
      });
    }
    if (vidBtn) {
      vidBtn.addEventListener("click", () => {
        playerState.videoVisible = !playerState.videoVisible;
        vidBtn.classList.toggle("is-on", playerState.videoVisible);
        syncEmbedVisibility();
      });
    }
    if (closeBtn) closeBtn.addEventListener("click", () => control("stop"));
    if (lyrBtn) {
      lyrBtn.addEventListener("click", () => {
        playerState.genLyricsOpen = !playerState.genLyricsOpen;
        syncGeneratedActionsUI(playerState.genCurrentTrack);
      });
    }
    if (remixBtn) {
      remixBtn.addEventListener("click", () => {
        if (!playerState.genCurrentTrack) return;
        window.dispatchEvent(new CustomEvent("jarvis-remix-track", { detail: { track: playerState.genCurrentTrack } }));
      });
    }
    if (spBtn) {
      spBtn.addEventListener("click", () => {
        if (isSpotifyConnected()) disconnectSpotify();
        else connectSpotify();
      });
    }
    if (spCopy) {
      spCopy.addEventListener("click", () => {
        const ok = copyTextSyncFirst(redirectUri());
        if (ok) notify("Redirect URI copied.");
        else notify("Select the Redirect URI above and copy manually.", "warn");
      });
    }
    if (srcSel) {
      srcSel.value = playerState.defaultSource;
      srcSel.addEventListener("change", () => {
        playerState.defaultSource = srcSel.value === "spotify" ? "spotify" : "youtube";
        localStorage.setItem(STORAGE.source, playerState.defaultSource);
      });
    }
    if (spInput) {
      spInput.value = getSpotifyClientId();
      spInput.addEventListener("change", () => {
        localStorage.setItem(STORAGE.spClientId, spInput.value.trim());
      });
    }

    const mq = window.matchMedia("(max-width: 960px)");
    syncPlayerMount();
    if (typeof mq.addEventListener === "function") mq.addEventListener("change", syncPlayerMount);
    else if (typeof mq.addListener === "function") mq.addListener(syncPlayerMount);
  }

  window.JarvisMusic = {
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
        executePlayRequest(p);
        return true;
      }
      return false;
    },
    playNow: (payload) => executePlayRequest(payload),
    playGenerated: (track) => playGeneratedTrack(track),
    openFlowMusic,
    control,
    isSpotifyConnected,
    updateSettingsUI: updateSpotifySettingsUI,
  };

  wireUI();
  syncPlayIcons();
  syncVolumeUI();
  renderProgress(0, 0);
  updateSpotifySettingsUI();
  handleSpotifyCallback();
})();
