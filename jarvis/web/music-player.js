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
    ytPendingId: null,
    ytRetryTimer: null,
    ytFailedId: null,

    // Spotify Web Playback SDK
    spSdkLoading: false,
    spPlayer: null,
    spDeviceId: null,
    spUsingEmbed: false,
  };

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
    } else if (playerState.activeSource === "spotify" && !playerState.spUsingEmbed && playerState.spPlayer?.seek) {
      try {
        playerState.spPlayer.seek(Math.floor(targetSec * 1000));
        playerState.spLastUpdateMs = Date.now();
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
    // Reparenting a live embed iframe reloads it and interrupts playback
    if (
      ((playerState.activeSource === "spotify" && playerState.spUsingEmbed) ||
        (playerState.activeSource === "youtube" && playerState.isPlaying)) &&
      player.parentElement
    ) {
      return;
    }
    const isNarrow = window.matchMedia("(max-width: 960px)").matches;
    const target = isNarrow ? mobileSlot : leftRail;
    if (player.parentElement !== target) {
      target.appendChild(player);
    }
  }

  function updateMediaSession(track) {
    if (!("mediaSession" in navigator) || !track) return;
    try {
      const thumbUrl = safeHttps(track.thumbnail);
      navigator.mediaSession.metadata = new MediaMetadata({
        title: track.title || "Untitled track",
        artist: track.channel || (track.source === "spotify" ? "Spotify" : "YouTube"),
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

  function renderTrackMeta(track) {
    const sec = $("music-player");
    if (!sec) return;
    sec.hidden = false;
    updateMediaSession(track);
    const badge = $("music-source-badge");
    const title = $("music-title");
    const artist = $("music-artist");
    const thumb = $("music-thumb");
    const ext = $("link-music-external");
    const vidBtn = $("btn-music-video");

    const src = (track?.source || playerState.activeSource || "youtube").toUpperCase();
    if (badge) {
      badge.textContent = src;
      badge.className = `music-badge ${src === "SPOTIFY" ? "is-spotify" : "is-youtube"}`;
    }
    if (title) title.textContent = track?.title || "Untitled track";
    if (artist) {
      const dur = track?.duration ? ` · ${track.duration}` : "";
      artist.textContent = `${track?.channel || src}${dur}`;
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
    const extUrl = safeHttps(track?.url);
    if (ext) {
      if (extUrl) {
        ext.href = extUrl;
        ext.hidden = false;
      } else {
        ext.hidden = true;
      }
    }
    if (vidBtn) {
      vidBtn.hidden = src !== "YOUTUBE";
      vidBtn.classList.toggle("is-on", playerState.videoVisible);
    }
  }

  function syncEmbedVisibility() {
    const wrap = $("music-embed-wrap");
    const ytHost = $("yt-player-host");
    const spFrame = $("spotify-embed-frame");
    if (!wrap || !ytHost || !spFrame) return;

    if (playerState.activeSource === "spotify" && playerState.spUsingEmbed) {
      wrap.hidden = false;
      wrap.classList.add("is-spotify");
      wrap.classList.remove("is-audio-only");
      ytHost.style.display = "none";
      spFrame.hidden = false;
    } else if (playerState.activeSource === "youtube") {
      wrap.hidden = false;
      wrap.classList.remove("is-spotify");
      wrap.classList.toggle("is-audio-only", !playerState.videoVisible);
      ytHost.style.display = "block";
      spFrame.hidden = true;
    } else {
      wrap.hidden = true;
      spFrame.hidden = true;
    }
  }

  // ------------------------------------------------------------------
  // YouTube IFrame Player API
  // ------------------------------------------------------------------
  const ytReadyCallbacks = [];
  function ensureYouTubeApi(onReady) {
    if (window.YT && window.YT.Player) {
      playerState.ytReady = true;
      onReady();
      return;
    }
    ytReadyCallbacks.push(onReady);
    if (!playerState.ytLoading) {
      playerState.ytLoading = true;
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (typeof prev === "function") prev();
        playerState.ytReady = true;
        while (ytReadyCallbacks.length) {
          const cb = ytReadyCallbacks.shift();
          try {
            cb();
          } catch {
            // ignore
          }
        }
      };
      const tag = document.createElement("script");
      tag.src = "https://www.youtube.com/iframe_api";
      tag.async = true;
      document.head.appendChild(tag);
    }
  }

  function clearYtRetry() {
    if (playerState.ytRetryTimer) {
      clearTimeout(playerState.ytRetryTimer);
      playerState.ytRetryTimer = null;
    }
  }

  function playYouTubeTrack(track) {
    if (!track || !track.id) return;
    clearYtRetry();
    playerState.ytFailedId = null;
    playerState.isPlaying = false;
    stopSpotifyPlayback();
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
      const target = playerState.queue[playerState.index] || track;
      if (playerState.activeSource !== "youtube" || !target?.id) return;
      if (!playerState.ytPlayer) {
        playerState.ytPlayer = new window.YT.Player("yt-player-host", {
          height: "180",
          width: "100%",
          videoId: target.id,
          playerVars: {
            autoplay: 1,
            playsinline: 1,
            rel: 0,
            modestbranding: 1,
            origin: window.location.origin,
          },
          events: {
            onReady: (e) => {
              e.target.setVolume?.(playerState.volume);
              if (playerState.isMuted || playerState.volume === 0) e.target.mute?.();
              else e.target.unMute?.();
              e.target.playVideo();
            },
            onStateChange: (e) => {
              const YT = window.YT.PlayerState;
              const cur = playerState.queue[playerState.index];
              if (e.data === YT.PLAYING) {
                clearYtRetry();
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
                playerState.ytRetryTimer = setTimeout(() => {
                  playerState.ytRetryTimer = null;
                  playNext();
                }, 1200);
              }
            },
          },
        });
      } else if (typeof playerState.ytPlayer.loadVideoById === "function") {
        playerState.ytPlayer.loadVideoById(track.id);
        playerState.ytPlayer.setVolume?.(playerState.volume);
        if (playerState.isMuted || playerState.volume === 0) playerState.ytPlayer.mute?.();
        else playerState.ytPlayer.unMute?.();
        playerState.ytPlayer.playVideo();
      }
    };

    ensureYouTubeApi(load);
  }

  function stopYouTubePlayback() {
    clearYtRetry();
    stopProgressTimer();
    playerState.ytFailedId = null;
    if (playerState.ytPlayer && typeof playerState.ytPlayer.stopVideo === "function") {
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
      notify(`Spotify authorization declined (${err}).`, "warn");
      return;
    }
    const verifier = localStorage.getItem(STORAGE.spVerifier);
    const cid = getSpotifyClientId();
    if (!verifier || !cid) return;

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
      const data = await res.json();
      if (!res.ok || !data.access_token) {
        notify(`Spotify token exchange failed: ${data.error_description || data.error || res.status}`, "warn");
        return;
      }
      localStorage.setItem(STORAGE.spAccess, data.access_token);
      if (data.refresh_token) localStorage.setItem(STORAGE.spRefresh, data.refresh_token);
      localStorage.setItem(STORAGE.spScopes, String(data.scope || SPOTIFY_SCOPES));
      localStorage.setItem(STORAGE.spExpires, String(Date.now() + Number(data.expires_in || 3600) * 1000 - 30000));
      localStorage.removeItem(STORAGE.spVerifier);
      localStorage.removeItem(STORAGE.spState);
      await fetchSpotifyProfile();
      updateSpotifySettingsUI();
      notify("Spotify account connected.");
    } catch (e) {
      notify(`Spotify connection failed: ${e?.message || e}`, "warn");
    }
  }

  async function getValidSpotifyToken() {
    const token = localStorage.getItem(STORAGE.spAccess);
    const exp = Number(localStorage.getItem(STORAGE.spExpires) || 0);
    if (token && Date.now() < exp) return token;

    const refresh = localStorage.getItem(STORAGE.spRefresh);
    const cid = getSpotifyClientId();
    if (!refresh || !cid) return null;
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
      const data = await res.json();
      if (!res.ok || !data.access_token) return null;
      localStorage.setItem(STORAGE.spAccess, data.access_token);
      if (data.refresh_token) localStorage.setItem(STORAGE.spRefresh, data.refresh_token);
      localStorage.setItem(STORAGE.spExpires, String(Date.now() + Number(data.expires_in || 3600) * 1000 - 30000));
      return data.access_token;
    } catch {
      return null;
    }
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
    const sec = $("music-player");
    if (sec) sec.hidden = false;
    playerState.activeSource = "spotify";
    playerState.spUsingEmbed = false;
    syncEmbedVisibility();
    renderTrackMeta({
      source: "spotify",
      title: "Reconnect Spotify",
      channel: "Updated permission needed for Liked Songs & playlists.",
    });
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
  function ensureSpotifySdk() {
    return new Promise((resolve) => {
      if (playerState.spDeviceId && playerState.spPlayer) {
        resolve(playerState.spDeviceId);
        return;
      }
      const setup = () => {
        if (playerState.spPlayer) {
          try {
            playerState.spPlayer.disconnect();
          } catch {
            // ignore
          }
          playerState.spPlayer = null;
          playerState.spDeviceId = null;
        }
        const player = new window.Spotify.Player({
          name: "J.A.R.V.I.S. HUD",
          getOAuthToken: async (cb) => {
            const t = await getValidSpotifyToken();
            if (t) cb(t);
          },
          volume: playerState.isMuted ? 0 : playerState.volume / 100,
        });
        let settled = false;
        const finish = (id) => {
          if (!settled) {
            settled = true;
            if (!id) {
              try {
                player.disconnect();
              } catch {
                // ignore
              }
              if (playerState.spPlayer === player) {
                playerState.spPlayer = null;
                playerState.spDeviceId = null;
              }
            }
            resolve(id);
          }
        };
        player.addListener("ready", ({ device_id }) => {
          playerState.spDeviceId = device_id;
          finish(device_id);
        });
        player.addListener("not_ready", () => {
          playerState.spDeviceId = null;
        });
        player.addListener("player_state_changed", (st) => {
          if (!st) return;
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
        player.connect();
        setTimeout(() => finish(null), 5000);
      };

      if (window.Spotify && window.Spotify.Player) {
        setup();
        return;
      }
      spSdkWaiters.push(setup);
      if (!playerState.spSdkLoading) {
        playerState.spSdkLoading = true;
        const prev = window.onSpotifyWebPlaybackSDKReady;
        window.onSpotifyWebPlaybackSDKReady = () => {
          if (typeof prev === "function") prev();
          while (spSdkWaiters.length) {
            const fn = spSdkWaiters.shift();
            try {
              fn();
            } catch {
              // ignore
            }
          }
        };
        const tag = document.createElement("script");
        tag.src = "https://sdk.scdn.co/spotify-player.js";
        tag.async = true;
        document.head.appendChild(tag);
      }
    });
  }

  async function playSpotifyTrack(track, { playlistId = "" } = {}) {
    stopYouTubePlayback();
    playerState.activeSource = "spotify";
    renderTrackMeta(track);
    setStatus("CONNECTING…");

    const token = await getValidSpotifyToken();
    const deviceId = token ? await ensureSpotifySdk() : null;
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
        if (res.status === 204 || res.ok) {
          playerState.spUsingEmbed = false;
          playerState.isPlaying = true;
          setNotice("");
          setStatus("PLAYING");
          syncEmbedVisibility();
          syncPlayIcons();
          return;
        }
      } catch {
        // Fall through to official Spotify Embed
      }
    }

    // Fallback to official Spotify Embed (works for Spotify Free / mobile browsers without Premium SDK)
    playerState.spUsingEmbed = true;
    const spFrame = $("spotify-embed-frame");
    if (spFrame) {
      spFrame.src = playlistId
        ? `https://open.spotify.com/embed/playlist/${encodeURIComponent(playlistId)}?utm_source=generator&theme=0`
        : `https://open.spotify.com/embed/track/${encodeURIComponent(track.id)}?utm_source=generator&theme=0`;
    }
    setNotice("Spotify preview/player ready — tap play inside Spotify if needed.");
    setStatus("SPOTIFY EMBED");
    syncEmbedVisibility();
    syncPlayIcons();
  }

  function stopSpotifyPlayback() {
    if (playerState.spPlayer && typeof playerState.spPlayer.pause === "function") {
      try {
        playerState.spPlayer.pause();
      } catch {
        // ignore
      }
    }
    const spFrame = $("spotify-embed-frame");
    if (spFrame) {
      spFrame.src = "about:blank";
    }
  }

  // ------------------------------------------------------------------
  // Queue & Control Actions
  // ------------------------------------------------------------------
  async function executePlayRequest(payload) {
    if (!payload) return;
    const query = String(payload.query || "").trim();
    const requestedSource = payload.requested_source || payload.source || "auto";
    const collection =
      payload.collection ||
      (isLikedSongsQuery(query) ? "liked_songs" : extractPlaylistName(query) ? "playlist" : "track");
    const playlistName = payload.playlist_name || (collection === "playlist" ? extractPlaylistName(query) : "");
    const shouldShuffle = Boolean(payload.shuffle) || /\bshuffle(?:d)?\b/i.test(query);
    const wantsSpotify =
      requestedSource === "spotify" ||
      collection === "liked_songs" ||
      (requestedSource === "auto" && playerState.defaultSource === "spotify");
    const ytTracks = Array.isArray(payload.tracks) ? payload.tracks : [];

    if (wantsSpotify) {
      if (!isSpotifyConnected()) {
        if (requestedSource === "auto" && collection === "track" && ytTracks.length) {
          playerState.queue = ytTracks;
          playerState.index = 0;
          playYouTubeTrack(ytTracks[0]);
          setNotice(
            "Spotify not connected — playing on YouTube.",
            "CONNECT",
            () => {
              const btn = $("btn-settings");
              if (btn) btn.click();
            },
          );
          return;
        }
        stopYouTubePlayback();
        playerState.activeSource = "spotify";
        playerState.spUsingEmbed = false;
        syncEmbedVisibility();
        const sec = $("music-player");
        if (sec) sec.hidden = false;
        renderTrackMeta({
          source: "spotify",
          title: collection === "liked_songs" ? "Liked Songs" : (query || "Spotify not connected"),
          channel: "Grant Spotify permission in Settings to play songs.",
        });
        setStatus("AUTH NEEDED");
        setNotice(
          "Connect your Spotify account in Settings to play Spotify tracks.",
          "CONNECT SPOTIFY",
          () => {
            const btn = $("btn-settings");
            if (btn) btn.click();
          },
        );
        return;
      }

      let spRes;
      if (collection === "liked_songs") {
        spRes = await fetchSpotifyLikedSongs(50);
      } else if (collection === "playlist" && playlistName) {
        spRes = await fetchSpotifyPlaylistTracks(playlistName);
      } else {
        spRes = await searchSpotifyTracks(query);
      }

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
      if (spRes?.error === "not_found") {
        stopYouTubePlayback();
        playerState.activeSource = "spotify";
        playerState.spUsingEmbed = false;
        syncEmbedVisibility();
        const sec = $("music-player");
        if (sec) sec.hidden = false;
        setStatus("NOT FOUND");
        setNotice(`Couldn't find a playlist named "${playlistName}" in your Spotify library.`);
        return;
      }

      let spTracks = spRes?.tracks || [];
      if (shouldShuffle && spTracks.length > 1) {
        spTracks = shuffleTracks(spTracks);
      }
      if (spTracks.length) {
        playerState.queue = spTracks;
        playerState.index = 0;
        await playSpotifyTrack(spTracks[0], { playlistId: spRes?.playlistId || "" });
        return;
      }
      if (collection === "liked_songs") {
        stopYouTubePlayback();
        playerState.activeSource = "spotify";
        playerState.spUsingEmbed = false;
        syncEmbedVisibility();
        const sec = $("music-player");
        if (sec) sec.hidden = false;
        setStatus("EMPTY");
        setNotice("Your Spotify Liked Songs library appears empty.");
        return;
      }
      if (requestedSource === "auto" && ytTracks.length) {
        playerState.queue = ytTracks;
        playerState.index = 0;
        playYouTubeTrack(ytTracks[0]);
        setNotice(`No Spotify match for "${query}" — playing from YouTube.`);
        return;
      }
      notify(`No Spotify results for "${query}".`, "warn");
      return;
    }

    if (requestedSource === "youtube" && (collection === "liked_songs" || (collection === "playlist" && playlistName))) {
      const ytToken = window.JarvisCloud?.getYouTubeAccessToken?.() || "";
      if (ytToken) {
        const ytLib = await fetchYouTubeCollection(ytToken, collection, playlistName);
        if (ytLib.length) {
          playerState.queue = shouldShuffle && ytLib.length > 1 ? shuffleTracks(ytLib) : ytLib;
          playerState.index = 0;
          playYouTubeTrack(playerState.queue[0]);
          return;
        }
        stopYouTubePlayback();
        stopSpotifyPlayback();
        playerState.activeSource = "youtube";
        playerState.spUsingEmbed = false;
        syncEmbedVisibility();
        const sec = $("music-player");
        if (sec) sec.hidden = false;
        setStatus("NOT FOUND");
        setNotice(
          collection === "liked_songs"
            ? "No liked YouTube videos were found on your linked account."
            : `Couldn't find a YouTube playlist named "${playlistName}".`,
        );
        return;
      }
      stopYouTubePlayback();
      stopSpotifyPlayback();
      playerState.activeSource = "youtube";
      playerState.spUsingEmbed = false;
      syncEmbedVisibility();
      const sec = $("music-player");
      if (sec) sec.hidden = false;
      renderTrackMeta({
        source: "youtube",
        title: collection === "liked_songs" ? "YouTube Liked Videos" : `${playlistName} playlist`,
        channel: "Link YouTube in Settings to access your private library.",
      });
      setStatus("AUTH NEEDED");
      setNotice(
        "Link YouTube in Settings to play your private playlists or liked videos.",
        "LINK YOUTUBE",
        () => {
          const btn = $("btn-settings");
          if (btn) btn.click();
        },
      );
      return;
    }

    if (ytTracks.length) {
      playerState.queue = shouldShuffle && ytTracks.length > 1 ? shuffleTracks(ytTracks) : ytTracks;
      playerState.index = 0;
      playYouTubeTrack(playerState.queue[0]);
      return;
    }
    stopYouTubePlayback();
    stopSpotifyPlayback();
    playerState.activeSource = null;
    playerState.spUsingEmbed = false;
    syncEmbedVisibility();
    const sec = $("music-player");
    if (sec) sec.hidden = false;
    setStatus("NOT FOUND");
    setNotice(`No playable YouTube track found for "${query}".`);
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
    try {
      if (collection === "liked_songs") {
        const res = await fetch("https://www.googleapis.com/youtube/v3/videos?part=snippet&myRating=like&maxResults=25", { headers });
        if (!res.ok) return [];
        const data = await res.json();
        return (data.items || []).map((it) => toTrack(it, it.id)).filter(Boolean);
      }
      const plRes = await fetch("https://www.googleapis.com/youtube/v3/playlists?part=snippet&mine=true&maxResults=50", { headers });
      if (!plRes.ok) return [];
      const plData = await plRes.json();
      const target = String(playlistName || "").toLowerCase().trim();
      const found = (plData.items || []).find((p) => String(p?.snippet?.title || "").toLowerCase().includes(target));
      if (!found?.id) return [];
      const itRes = await fetch(`https://www.googleapis.com/youtube/v3/playlistItems?part=snippet&playlistId=${encodeURIComponent(found.id)}&maxResults=25`, { headers });
      if (!itRes.ok) return [];
      const itData = await itRes.json();
      return (itData.items || []).map((it) => toTrack(it)).filter(Boolean);
    } catch {
      return [];
    }
  }

  function playNext() {
    if (!playerState.queue.length) return false;
    if (playerState.index + 1 >= playerState.queue.length) return false;
    playerState.index += 1;
    const t = playerState.queue[playerState.index];
    if (t.source === "spotify") playSpotifyTrack(t);
    else playYouTubeTrack(t);
    return true;
  }

  function playPrev() {
    if (!playerState.queue.length) return;
    if (playerState.index <= 0) playerState.index = 0;
    else playerState.index -= 1;
    const t = playerState.queue[playerState.index];
    if (t.source === "spotify") playSpotifyTrack(t);
    else playYouTubeTrack(t);
  }

  function control(command, value) {
    const cmd = String(command || "").toLowerCase();
    if (cmd === "stop" || cmd === "close") {
      stopYouTubePlayback();
      stopSpotifyPlayback();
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
        setStatus("SPOTIFY EMBED");
        return;
      }
      if (playerState.activeSource === "youtube" && playerState.ytPlayer?.pauseVideo) {
        playerState.ytPlayer.pauseVideo();
      } else if (playerState.activeSource === "spotify" && playerState.spPlayer?.pause) {
        playerState.spPlayer.pause();
      }
      playerState.isPlaying = false;
      stopProgressTimer();
      setStatus("PAUSED");
      syncPlayIcons();
      return;
    }
    if (cmd === "resume" || cmd === "play") {
      if (playerState.activeSource === "spotify" && playerState.spUsingEmbed) {
        setStatus("SPOTIFY EMBED");
        return;
      }
      if (playerState.activeSource === "youtube" && playerState.ytPlayer?.playVideo) {
        playerState.ytPlayer.playVideo();
      } else if (playerState.activeSource === "spotify" && playerState.spPlayer?.resume) {
        playerState.spPlayer.resume();
      }
      return;
    }
    if (cmd === "mute") {
      playerState.isMuted = true;
      if (playerState.ytPlayer) playerState.ytPlayer.mute?.();
      if (playerState.spPlayer) playerState.spPlayer.setVolume?.(0);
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
    const spBtn = $("btn-spotify-connect");
    const spCopy = $("btn-copy-spotify-uri");
    const srcSel = $("cfg-music-source");
    const spInput = $("cfg-spotify-client-id");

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
    }
    if (vidBtn) {
      vidBtn.addEventListener("click", () => {
        playerState.videoVisible = !playerState.videoVisible;
        vidBtn.classList.toggle("is-on", playerState.videoVisible);
        syncEmbedVisibility();
      });
    }
    if (closeBtn) closeBtn.addEventListener("click", () => control("stop"));
    if (spBtn) {
      spBtn.addEventListener("click", () => {
        if (isSpotifyConnected()) disconnectSpotify();
        else connectSpotify();
      });
    }
    if (spCopy) {
      spCopy.addEventListener("click", () => {
        navigator.clipboard?.writeText(redirectUri()).then(() => notify("Redirect URI copied.")).catch(() => {});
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
