/* J.A.R.V.I.S. — Voice-Enabled Holographic HUD Frontend */
(() => {
  "use strict";

  const CIRCUMFERENCE = 2 * Math.PI * 32; // r=32 SVG gauge
  const initialUiMode = localStorage.getItem("jarvis_ui_mode") === "anime" ? "anime" : "jarvis";
  document.documentElement.dataset.theme = initialUiMode;

  function loadClampedFloat(key, fallback, min, max) {
    try {
      const raw = localStorage.getItem(key);
      if (raw === null || raw.trim() === "") return fallback;
      const num = Number(raw);
      if (!Number.isFinite(num)) return fallback;
      return Math.max(min, Math.min(max, num));
    } catch {
      return fallback;
    }
  }

  const state = {
    ws: null,
    wsConnected: false,
    reconnectTimer: null,
    hudState: "idle", // idle | listening | thinking | acting | speaking | confirm | error
    statusNote: "Click orb or press Space to speak",
    config: {},
    timers: [],
    memories: [],
    notes: [],
    reminders: [],
    tasks: [],
    activityCount: 0,
    pendingConfirm: null,

    // Voice & UI theme controls
    uiMode: initialUiMode,
    ttsEnabled: true,
    sfxEnabled: false,
    wakeWordEnabled: false,
    autoListenAfterSpeak: false,
    micActive: false,
    speechRate: loadClampedFloat("jarvis_speech_rate", initialUiMode === "anime" ? 1.08 : 0.96, 0.75, 1.35),
    speechPitch: loadClampedFloat("jarvis_speech_pitch", initialUiMode === "anime" ? 1.28 : 0.86, 0.65, 1.45),
    selectedVoiceName: localStorage.getItem("jarvis_voice_name") || "",
    voiceLanguage: localStorage.getItem("jarvis_voice_language") || "auto",
    voicePreset: localStorage.getItem("jarvis_voice_preset") || (initialUiMode === "anime" ? "anime_bright" : "jarvis"),
    cloudTtsVoice: localStorage.getItem("jarvis_cloud_tts_voice") || "",
    ttsBackendOverride: "",
    cloudAudioQueue: [],
    cloudAudioPlaying: false,
    cloudFirstChunkSent: false,
    ttsQuotaCooldownUntil: {},
    replyForcedBrowserTts: -1,
    rememberKeys: localStorage.getItem("jarvis_remember_keys") !== "false",
    configReqSeq: 0,
    pendingConfigReqs: new Map(),
    silentKeySyncInFlight: false,
    lastKeySyncAt: 0,
    failedSilentSyncLlmMap: {},
    failedSilentSyncTavily: "",
    hasSyncedSavedTts: false,
    hasSyncedLocalVoicePrefs: false,
    wakeWord: "jarvis",
    wakeArmed: false,
    wakeArmTimer: null,
    interimWakeTimer: null,
    recActiveLang: "",
    recRunning: false,
    recRestartingForLang: false,
    lastWakeTriggerText: "",
    lastWakeTriggerAt: 0,

    // Recognition / Audio
    recognition: null,
    micStream: null,
    audioCtx: null,
    analyser: null,
    fftData: null,
    currentAudio: null,
    currentAudioUrl: null,
    isSpeaking: false,
    replySpeechMuted: false,
    activeSpokenText: "",
    speakingToken: 0,
    speechTimer: null,
    alertSpeechQueue: [],
    waveRaf: null,
    deferredInstallPrompt: null,
    lastFocusedBeforeDrawer: null,

    // Active reply streaming state
    activeReplyId: null,
    activeAssistantNode: null,
    activeTextEl: null,
    activeTextBuffer: "",
    activeSources: [],
    activeGenTrack: null,
    activeFlowCard: null,
    lastFlowPrompt: (() => {
      try { return localStorage.getItem("jarvis_last_flow_prompt") || ""; } catch { return ""; }
    })(),
    spokenLen: 0,
    speechQueue: [],
    speechQueueActive: false,
    activeTools: new Map(), // tool_call_id -> { details, summary, body, name, input, output }
    turnInitiatedHere: false,
    awaitingQueueReply: false,
    syncedToolIds: new Set(),
    pendingClearCloudMemories: false,

    // Draft file/image attachments
    pendingAttachments: [],
    uploadingAttachments: 0,
    sentAttachmentPreviews: new Map(), // attachment_id -> object url for current tab thumbnails
  };

  const $ = (id) => document.getElementById(id);

  // DOM refs
  const elClock = $("hud-clock");
  const elDate = $("hud-date");
  const elConnDot = $("conn-dot");
  const elModeLabel = $("mode-label");
  const elPermSelect = $("select-permission-mode");
  const elOrbCanvas = $("jarvis-orb");
  const elOrbTrigger = $("orb-trigger");
  const elOrbState = $("orb-state-label");
  const elOrbSub = $("orb-substatus");
  const elInterim = $("interim-transcript");
  const elVoiceWave = $("voice-wave");
  const elBtnPwaInstall = $("btn-pwa-install");
  const elBtnMic = $("btn-mic");
  const elLabelMic = $("label-mic");
  const elBtnWake = $("btn-wake");
  const elLabelWake = $("label-wake");
  const elBtnTts = $("btn-tts");
  const elBtnInterrupt = $("btn-interrupt");
  const elConfirmBar = $("confirm-bar");
  const elConfirmTitle = $("confirm-title");
  const elConfirmDetails = $("confirm-details");
  const elTranscript = $("transcript-feed");
  const elWelcome = $("welcome-panel");
  const elInputCmd = $("input-command");
  const elTimersList = $("timers-list");
  const elRemindersList = $("reminders-list");
  const elTasksList = $("tasks-list");
  const elMemoryList = $("memory-list");
  const elNotesList = $("notes-list");
  const elActivityList = $("activity-list");
  const elDrawerBackdrop = $("drawer-backdrop");
  const elSystemsDrawer = $("drawer-systems");
  const elConsoleDrawer = $("drawer-console");
  const elSettingsDrawer = $("settings-drawer");
  const elLiveMedia = $("live-media");
  const elLiveStudioCard = $("live-studio-card");
  const elAttachmentStrip = $("attachment-strip");
  const elBtnAttach = $("btn-attach");
  const elInputFileAttach = $("input-file-attach");
  const elDropOverlay = $("drop-overlay");
  const elFloatingTimer = $("floating-timer");
  const elCfgFeedback = $("cfg-feedback");
  const elToastStack = $("toast-stack");

  // ------------------------------------------------------------------
  // Utilities
  // ------------------------------------------------------------------
  function timeLabel() {
    return new Date().toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.floor(sec));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function formatUptime(sec) {
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    if (d > 0) return `${d}d ${h}h`;
    if (h > 0) return `${h}h ${m}m`;
    return `${m}m`;
  }

  function toast(message, kind = "info", { dedupeKey = "", durationMs = 3800 } = {}) {
    if (!elToastStack) return;
    if (dedupeKey) {
      const existing = elToastStack.querySelector(`[data-dedupe="${dedupeKey}"]`);
      if (existing) existing.remove();
    }
    const maxVisible = window.innerWidth <= 680 ? 2 : 3;
    while (elToastStack.children.length >= maxVisible) {
      elToastStack.firstElementChild?.remove();
    }
    const el = document.createElement("div");
    el.className = `toast ${kind === "warn" ? "warn" : ""}`;
    if (dedupeKey) el.dataset.dedupe = dedupeKey;
    el.textContent = message;
    el.title = "Tap to dismiss";
    const dismiss = () => {
      if (el.dataset.dismissing === "1") return;
      el.dataset.dismissing = "1";
      el.classList.add("is-leaving");
      setTimeout(() => el.remove(), 220);
    };
    el.addEventListener("click", dismiss);
    elToastStack.appendChild(el);
    setTimeout(dismiss, durationMs);
  }

  function restFallback(url, options, actionLabel) {
    fetch(url, options)
      .then(async (res) => {
        if (res.ok) return;
        let msg = `HTTP ${res.status}`;
        try {
          const data = await res.json();
          if (data?.error) msg = data.error;
        } catch {
          // ignore
        }
        toast(`Failed to ${actionLabel}: ${msg}`, "warn");
        addActivity(`REST fallback failed (${actionLabel}): ${msg}`, "evt-warn");
      })
      .catch((err) => {
        toast(`Failed to ${actionLabel}: ${err?.message || "server unreachable"}`, "warn");
        addActivity(`REST fallback failed (${actionLabel}): ${err?.message || err}`, "evt-warn");
      });
  }

  function setHudState(nextState, note = "") {
    state.hudState = nextState;
    if (note) state.statusNote = note;

    const labels = {
      idle: "STANDBY",
      listening: "LISTENING",
      thinking: "PROCESSING",
      acting: "EXECUTING",
      speaking: "SPEAKING",
      confirm: "AWAITING APPROVAL",
      error: "ALERT",
    };
    elOrbState.textContent = labels[nextState] || nextState.toUpperCase();
    elOrbState.className = `orb-state ${nextState}`;
    elOrbSub.textContent = state.statusNote;

    const busy = nextState === "thinking" || nextState === "acting" || nextState === "speaking" || state.isSpeaking;
    elBtnInterrupt.disabled = !busy;
    elBtnInterrupt.hidden = !busy;
  }

  function addActivity(text, cls = "") {
    if (state.activityCount === 0) elActivityList.innerHTML = "";
    state.activityCount += 1;
    $("count-activity").textContent = String(state.activityCount);
    const row = document.createElement("div");
    row.className = `log-line ${cls}`;
    row.textContent = `[${timeLabel()}] ${text}`;
    elActivityList.prepend(row);
    while (elActivityList.children.length > 80) {
      elActivityList.lastElementChild.remove();
    }
  }

  // Subtle Web Audio UI Chimes
  function ensureAudioCtx() {
    if (!state.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) state.audioCtx = new AC();
    }
    if (state.audioCtx && state.audioCtx.state === "suspended") {
      state.audioCtx.resume().catch(() => {});
    }
    return state.audioCtx;
  }

  function playChime(kind = "wake") {
    if (!state.sfxEnabled) return;
    const ctx = ensureAudioCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    const tones = {
      wake: [[587.33, 0, 0.08], [880, 0.07, 0.14]],
      confirm: [[523.25, 0, 0.09], [659.25, 0.09, 0.12]],
      alert: [[740, 0, 0.12], [987.77, 0.12, 0.16], [1174.66, 0.26, 0.22]],
      stop: [[320, 0, 0.09]],
    }[kind] || [[660, 0, 0.08]];

    for (const [freq, offset, dur] of tones) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + offset);
      gain.gain.setValueAtTime(0.0001, now + offset);
      gain.gain.exponentialRampToValueAtTime(0.045, now + offset + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + offset + dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + offset);
      osc.stop(now + offset + dur + 0.02);
    }
  }

  // ------------------------------------------------------------------
  // Live Clock & Local Timer Tick
  // ------------------------------------------------------------------
  function updateClock() {
    const now = new Date();
    elClock.textContent = now.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
    elDate.textContent = now.toLocaleDateString([], { weekday: "short", month: "short", day: "2-digit" }).toUpperCase();
  }
  updateClock();
  setInterval(updateClock, 1000);
  setInterval(renderTimers, 250);

  // ------------------------------------------------------------------
  // Articulated Holographic J.A.R.V.I.S. Optical Core Canvas (60fps)
  // ------------------------------------------------------------------
  const orbCtx = elOrbCanvas.getContext("2d");
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const ORB_SIZE = 420;
  elOrbCanvas.width = ORB_SIZE * dpr;
  elOrbCanvas.height = ORB_SIZE * dpr;
  orbCtx.scale(dpr, dpr);

  let orbPhase = 0;
  let orbLevel = 0;
  let orbAnimeBlend = state.uiMode === "anime" ? 1 : 0;

  function statePalette(s) {
    let jarvis;
    let anime;
    switch (s) {
      case "listening":
        jarvis = [46, 226, 168];
        anime = [14, 159, 110];
        break;
      case "thinking":
      case "acting":
        jarvis = [132, 236, 255];
        anime = [45, 127, 249];
        break;
      case "confirm":
        jarvis = [238, 176, 78];
        anime = [217, 119, 6];
        break;
      case "error":
        jarvis = [242, 107, 107];
        anime = [220, 38, 38];
        break;
      default:
        jarvis = [56, 218, 248];
        anime = [230, 72, 122];
        break;
    }
    const t = orbAnimeBlend;
    return [
      Math.round(jarvis[0] + (anime[0] - jarvis[0]) * t),
      Math.round(jarvis[1] + (anime[1] - jarvis[1]) * t),
      Math.round(jarvis[2] + (anime[2] - jarvis[2]) * t),
    ];
  }

  function sampleAudioLevel() {
    const targetBlend = state.uiMode === "anime" ? 1 : 0;
    if (Math.abs(targetBlend - orbAnimeBlend) > 0.002) {
      orbAnimeBlend += (targetBlend - orbAnimeBlend) * 0.08;
    } else {
      orbAnimeBlend = targetBlend;
    }
    if (state.analyser && state.fftData && (state.micActive || state.wakeWordEnabled)) {
      state.analyser.getByteFrequencyData(state.fftData);
      let sum = 0;
      const n = Math.min(state.fftData.length, 48);
      for (let i = 0; i < n; i++) sum += state.fftData[i];
      return Math.min(1, sum / (n * 180));
    }
    if (state.isSpeaking || state.hudState === "speaking") {
      return 0.36 + 0.3 * Math.abs(Math.sin(orbPhase * 4.5)) * Math.abs(Math.cos(orbPhase * 2.0));
    }
    if (state.hudState === "thinking" || state.hudState === "acting") {
      return 0.24 + 0.14 * Math.sin(orbPhase * 3.6);
    }
    if (state.hudState === "confirm") {
      return 0.26 + 0.16 * Math.sin(orbPhase * 4.0);
    }
    return 0.05 + 0.035 * Math.sin(orbPhase * 1.25);
  }

  function drawStar(ctx, x, y, r, points = 4) {
    ctx.beginPath();
    for (let i = 0; i < points * 2; i++) {
      const rad = i % 2 === 0 ? r : r * 0.28;
      const a = (i / (points * 2)) * Math.PI * 2 - Math.PI / 2;
      const px = x + Math.cos(a) * rad;
      const py = y + Math.sin(a) * rad;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
  }

  function drawOrb() {
    const cx = ORB_SIZE / 2;
    const cy = ORB_SIZE / 2;
    const speed =
      state.hudState === "thinking" || state.hudState === "acting" ? 0.028 :
      state.hudState === "speaking" ? 0.022 :
      state.hudState === "listening" ? 0.018 : 0.0085;
    orbPhase += speed;

    const targetLevel = sampleAudioLevel();
    orbLevel += (targetLevel - orbLevel) * 0.16;

    const [r, g, b] = statePalette(state.hudState);
    const jarvisAlpha = Math.max(0, 1 - orbAnimeBlend);
    const animeAlpha = Math.max(0, orbAnimeBlend);

    orbCtx.clearRect(0, 0, ORB_SIZE, ORB_SIZE);

    // =================================================================
    // CLASSIC J.A.R.V.I.S. VOLUMETRIC OPTICAL HOLOGRAM
    // =================================================================
    if (jarvisAlpha > 0.015) {
      orbCtx.save();
      orbCtx.globalAlpha = jarvisAlpha;
      const col = (a) => `rgba(${r}, ${g}, ${b}, ${a})`;
      const amber = (a) => `rgba(238, 176, 78, ${a})`;
      const sapphire = (a) => `rgba(74, 152, 255, ${a})`;

      // 1. Multi-layer volumetric studio glow
      const haloGrad = orbCtx.createRadialGradient(cx, cy, 16, cx, cy, 206 + orbLevel * 12);
      haloGrad.addColorStop(0, col(0.26 + orbLevel * 0.24));
      haloGrad.addColorStop(0.32, sapphire(0.11 + orbLevel * 0.06));
      haloGrad.addColorStop(0.62, amber(0.028));
      haloGrad.addColorStop(1, "rgba(0,0,0,0)");
      orbCtx.fillStyle = haloGrad;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, 212, 0, Math.PI * 2);
      orbCtx.fill();

      // 2. Outer calibrated ring + precision cardinal crosshairs + 120-tick dial
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.strokeStyle = col(0.16);
      orbCtx.lineWidth = 1;
      orbCtx.beginPath();
      orbCtx.arc(0, 0, 190, 0, Math.PI * 2);
      orbCtx.stroke();

      orbCtx.strokeStyle = col(0.07);
      orbCtx.beginPath();
      orbCtx.arc(0, 0, 199, 0, Math.PI * 2);
      orbCtx.stroke();

      for (let k = 0; k < 4; k++) {
        const ang = (k * Math.PI) / 2;
        orbCtx.strokeStyle = k % 2 === 0 ? col(0.34) : amber(0.28);
        orbCtx.lineWidth = 1.25;
        orbCtx.beginPath();
        orbCtx.moveTo(Math.cos(ang) * 176, Math.sin(ang) * 176);
        orbCtx.lineTo(Math.cos(ang) * 203, Math.sin(ang) * 203);
        orbCtx.stroke();
      }

      orbCtx.rotate(orbPhase * 0.14);
      for (let i = 0; i < 120; i++) {
        const ang = (i / 120) * Math.PI * 2;
        const major = i % 10 === 0;
        const mid = i % 5 === 0;
        const r0 = major ? 168 : mid ? 172 : 175;
        const r1 = major ? 182 : 179;
        orbCtx.strokeStyle = major ? col(0.5) : col(mid ? 0.24 : 0.11);
        orbCtx.lineWidth = major ? 1.4 : 0.85;
        orbCtx.beginPath();
        orbCtx.moveTo(Math.cos(ang) * r0, Math.sin(ang) * r0);
        orbCtx.lineTo(Math.cos(ang) * r1, Math.sin(ang) * r1);
        orbCtx.stroke();
      }
      orbCtx.restore();

      // 3. Active telemetry sweep arcs
      if (state.hudState === "thinking" || state.hudState === "acting" || state.hudState === "confirm") {
        orbCtx.save();
        orbCtx.translate(cx, cy);
        orbCtx.rotate(orbPhase * 2.25);
        orbCtx.strokeStyle = state.hudState === "confirm" ? amber(0.7) : col(0.68);
        orbCtx.lineWidth = 2.1;
        orbCtx.beginPath();
        orbCtx.arc(0, 0, 160, -0.58, 0.58);
        orbCtx.stroke();
        orbCtx.beginPath();
        orbCtx.arc(0, 0, 160, Math.PI - 0.42, Math.PI + 0.42);
        orbCtx.stroke();
        orbCtx.restore();
      }

      // 4. 72-bar fluid acoustic waveform halo
      const barCount = 72;
      const baseR = 124;
      for (let i = 0; i < barCount; i++) {
        const ang = (i / barCount) * Math.PI * 2 - Math.PI / 2;
        let amp = 0;
        if (state.analyser && state.fftData && state.micActive) {
          const bin = Math.floor((i / barCount) * 44);
          amp = (state.fftData[bin] || 0) / 255;
        } else if (state.hudState === "speaking") {
          amp = 0.25 + 0.75 * Math.abs(Math.sin(i * 0.48 + orbPhase * 5.4) * Math.cos(i * 0.21 - orbPhase * 3.1));
        } else if (state.hudState === "listening") {
          amp = 0.16 + 0.42 * Math.abs(Math.sin(i * 0.32 + orbPhase * 3.8));
        } else if (state.hudState === "thinking" || state.hudState === "acting") {
          amp = 0.14 + 0.34 * Math.pow(0.5 + 0.5 * Math.sin(i * 0.28 - orbPhase * 4.2), 2);
        } else if (state.hudState === "confirm") {
          amp = 0.12 + 0.18 * Math.abs(Math.sin(orbPhase * 3 + i * 0.18));
        } else {
          amp = 0.04 + 0.05 * Math.sin(i * 0.35 + orbPhase * 1.4);
        }
        const len = 3 + amp * (23 + orbLevel * 20);
        orbCtx.strokeStyle = col(0.26 + amp * 0.62);
        orbCtx.lineWidth = 2;
        orbCtx.lineCap = "round";
        orbCtx.beginPath();
        orbCtx.moveTo(cx + Math.cos(ang) * baseR, cy + Math.sin(ang) * baseR);
        orbCtx.lineTo(cx + Math.cos(ang) * (baseR + len), cy + Math.sin(ang) * (baseR + len));
        orbCtx.stroke();
      }

      // 5. Dual beveled gimbal arcs + glowing tip beacons
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(-orbPhase * 0.54);
      orbCtx.strokeStyle = col(0.68);
      orbCtx.lineWidth = 2.8;
      for (let k = 0; k < 3; k++) {
        const start = k * ((Math.PI * 2) / 3) + 0.22;
        const end = start + 1.24;
        orbCtx.beginPath();
        orbCtx.arc(0, 0, 110, start, end);
        orbCtx.stroke();
        orbCtx.fillStyle = "rgba(220, 250, 255, 0.9)";
        orbCtx.beginPath();
        orbCtx.arc(Math.cos(start) * 110, Math.sin(start) * 110, 2.2, 0, Math.PI * 2);
        orbCtx.fill();
      }
      orbCtx.restore();

      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(orbPhase * 0.78);
      orbCtx.strokeStyle = state.hudState === "confirm" ? amber(0.75) : amber(0.36);
      orbCtx.lineWidth = 1.2;
      for (let k = 0; k < 4; k++) {
        const start = k * (Math.PI / 2) + 0.15;
        orbCtx.beginPath();
        orbCtx.arc(0, 0, 96, start, start + 0.74);
        orbCtx.stroke();
      }
      orbCtx.restore();

      // 6. Recessed iris + caustic crescent specular sheen
      const irisR = 78 + orbLevel * 10;
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(-orbPhase * 0.92);
      orbCtx.strokeStyle = col(0.42);
      orbCtx.lineWidth = 1.4;
      orbCtx.setLineDash([12, 7, 3, 7]);
      orbCtx.beginPath();
      orbCtx.arc(0, 0, irisR, 0, Math.PI * 2);
      orbCtx.stroke();
      orbCtx.setLineDash([]);
      orbCtx.restore();

      // Optical lens sphere depth + crescent highlight
      const sphereGrad = orbCtx.createRadialGradient(cx - 18, cy - 18, 6, cx, cy, 68 + orbLevel * 8);
      sphereGrad.addColorStop(0, "rgba(220, 252, 255, 0.24)");
      sphereGrad.addColorStop(0.5, col(0.14));
      sphereGrad.addColorStop(1, "rgba(4, 12, 22, 0.45)");
      orbCtx.fillStyle = sphereGrad;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, 64 + orbLevel * 7, 0, Math.PI * 2);
      orbCtx.fill();

      // 7. Stark luminous singularity core
      const coreR = 40 + orbLevel * 14;
      const coreGrad = orbCtx.createRadialGradient(cx, cy, 3, cx, cy, coreR + 14);
      coreGrad.addColorStop(0, "rgba(246, 254, 255, 0.98)");
      coreGrad.addColorStop(0.28, col(0.82));
      coreGrad.addColorStop(0.64, col(0.22));
      coreGrad.addColorStop(1, col(0.01));
      orbCtx.fillStyle = coreGrad;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, coreR + 14, 0, Math.PI * 2);
      orbCtx.fill();

      orbCtx.strokeStyle = col(0.88);
      orbCtx.lineWidth = 1.45;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, coreR - 4, 0, Math.PI * 2);
      orbCtx.stroke();

      orbCtx.fillStyle = "rgba(255, 255, 255, 0.96)";
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, 4.2 + orbLevel * 2.5, 0, Math.PI * 2);
      orbCtx.fill();
      orbCtx.restore();
    }

    // =================================================================
    // ANIME MODE: LUMINOUS SAKURA MANDALA & CELESTIAL STAR CREST
    // =================================================================
    if (animeAlpha > 0.015) {
      orbCtx.save();
      orbCtx.globalAlpha = animeAlpha;
      const rose = (a) => `rgba(${r}, ${g}, ${b}, ${a})`;
      const sky = (a) => `rgba(45, 127, 249, ${a})`;
      const gold = (a) => `rgba(217, 152, 42, ${a})`;

      // 1. Soft sunlit cherry-sky porcelain aura
      const auraGrad = orbCtx.createRadialGradient(cx, cy, 20, cx, cy, 210 + orbLevel * 12);
      auraGrad.addColorStop(0, rose(0.28 + orbLevel * 0.16));
      auraGrad.addColorStop(0.45, sky(0.14 + orbLevel * 0.06));
      auraGrad.addColorStop(0.75, "rgba(255, 224, 238, 0.12)");
      auraGrad.addColorStop(1, "rgba(255, 255, 255, 0)");
      orbCtx.fillStyle = auraGrad;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, 214, 0, Math.PI * 2);
      orbCtx.fill();

      // 2. Celestial outer astral ring + orbiting starlight sparks
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.strokeStyle = rose(0.22);
      orbCtx.lineWidth = 1.1;
      orbCtx.beginPath();
      orbCtx.arc(0, 0, 186, 0, Math.PI * 2);
      orbCtx.stroke();

      orbCtx.rotate(orbPhase * 0.22);
      for (let i = 0; i < 12; i++) {
        const ang = (i / 12) * Math.PI * 2;
        const dist = i % 2 === 0 ? 186 : 172;
        orbCtx.fillStyle = i % 2 === 0 ? rose(0.72) : sky(0.65);
        drawStar(orbCtx, Math.cos(ang) * dist, Math.sin(ang) * dist, i % 2 === 0 ? 5.2 : 3.5, 4);
        orbCtx.fill();
      }
      orbCtx.restore();

      // 3. Sculpted 5-petal translucent sakura blossom crest
      const petalSpan = 148 + orbLevel * 14;
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(orbPhase * 0.28);
      for (let p = 0; p < 5; p++) {
        orbCtx.save();
        orbCtx.rotate((p / 5) * Math.PI * 2);
        const pGrad = orbCtx.createLinearGradient(0, -14, 0, -petalSpan);
        pGrad.addColorStop(0, "rgba(255, 255, 255, 0.92)");
        pGrad.addColorStop(0.52, "rgba(255, 198, 222, 0.62)");
        pGrad.addColorStop(1, rose(0.32));
        orbCtx.fillStyle = pGrad;
        orbCtx.strokeStyle = rose(0.52);
        orbCtx.lineWidth = 1.3;
        orbCtx.beginPath();
        orbCtx.moveTo(0, -18);
        orbCtx.bezierCurveTo(-48, -42, -52, -petalSpan * 0.85, -14, -petalSpan);
        orbCtx.lineTo(0, -petalSpan * 0.90);
        orbCtx.lineTo(14, -petalSpan);
        orbCtx.bezierCurveTo(52, -petalSpan * 0.85, 48, -42, 0, -18);
        orbCtx.closePath();
        orbCtx.fill();
        orbCtx.stroke();
        orbCtx.restore();
      }
      orbCtx.restore();

      // 4. Harmonic 60-ray sakura -> cerulean audio crown
      const rayCount = 60;
      const rayBase = 116;
      for (let i = 0; i < rayCount; i++) {
        const ang = (i / rayCount) * Math.PI * 2 - Math.PI / 2;
        let amp = 0;
        if (state.analyser && state.fftData && state.micActive) {
          const bin = Math.floor((i / rayCount) * 44);
          amp = (state.fftData[bin] || 0) / 255;
        } else if (state.hudState === "speaking") {
          amp = 0.25 + 0.72 * Math.abs(Math.sin(i * 0.45 + orbPhase * 5.2) * Math.cos(i * 0.24 - orbPhase * 3.0));
        } else if (state.hudState === "listening") {
          amp = 0.18 + 0.4 * Math.abs(Math.sin(i * 0.34 + orbPhase * 3.6));
        } else if (state.hudState === "thinking" || state.hudState === "acting") {
          amp = 0.16 + 0.32 * Math.pow(0.5 + 0.5 * Math.sin(i * 0.3 - orbPhase * 4.0), 2);
        } else {
          amp = 0.05 + 0.06 * Math.sin(i * 0.32 + orbPhase * 1.4);
        }
        const blend = 0.5 + 0.5 * Math.sin(ang + orbPhase);
        const cr = Math.round(r * (1 - blend) + 45 * blend);
        const cg = Math.round(g * (1 - blend) + 127 * blend);
        const cb = Math.round(b * (1 - blend) + 249 * blend);
        const len = 3 + amp * (22 + orbLevel * 18);
        orbCtx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${0.32 + amp * 0.56})`;
        orbCtx.lineWidth = 2.1;
        orbCtx.lineCap = "round";
        orbCtx.beginPath();
        orbCtx.moveTo(cx + Math.cos(ang) * rayBase, cy + Math.sin(ang) * rayBase);
        orbCtx.lineTo(cx + Math.cos(ang) * (rayBase + len), cy + Math.sin(ang) * (rayBase + len));
        orbCtx.stroke();
      }

      // 5. Rotating 8-point celestial starlight compass ring
      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(-orbPhase * 0.48);
      orbCtx.strokeStyle = sky(0.45);
      orbCtx.lineWidth = 1.4;
      orbCtx.beginPath();
      orbCtx.arc(0, 0, 92, 0, Math.PI * 2);
      orbCtx.stroke();

      orbCtx.strokeStyle = gold(0.45);
      orbCtx.lineWidth = 1.1;
      for (let s = 0; s < 2; s++) {
        orbCtx.save();
        orbCtx.rotate(s * (Math.PI / 4));
        orbCtx.strokeRect(-62, -62, 124, 124);
        orbCtx.restore();
      }
      orbCtx.restore();

      // 6. Luminous porcelain jewel core + faceted 4-point star sparkle
      const gemR = 46 + orbLevel * 13;
      const gemGrad = orbCtx.createRadialGradient(cx - 10, cy - 10, 4, cx, cy, gemR + 10);
      gemGrad.addColorStop(0, "rgba(255, 255, 255, 0.99)");
      gemGrad.addColorStop(0.42, "rgba(255, 214, 232, 0.92)");
      gemGrad.addColorStop(0.78, rose(0.55));
      gemGrad.addColorStop(1, rose(0.02));
      orbCtx.fillStyle = gemGrad;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, gemR + 10, 0, Math.PI * 2);
      orbCtx.fill();

      orbCtx.strokeStyle = rose(0.78);
      orbCtx.lineWidth = 1.6;
      orbCtx.beginPath();
      orbCtx.arc(cx, cy, gemR - 2, 0, Math.PI * 2);
      orbCtx.stroke();

      orbCtx.save();
      orbCtx.translate(cx, cy);
      orbCtx.rotate(orbPhase * 0.4);
      orbCtx.fillStyle = "rgba(255, 255, 255, 0.96)";
      drawStar(orbCtx, 0, 0, 14 + orbLevel * 5, 4);
      orbCtx.fill();
      orbCtx.restore();

      orbCtx.restore();
    }

    requestAnimationFrame(drawOrb);
  }
  requestAnimationFrame(drawOrb);

  // ------------------------------------------------------------------
  // Web Speech STT + Wake Word + Mic Analyser (desktop & mobile safe)
  // ------------------------------------------------------------------
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  const isMobile = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");
  let speechUnlocked = false;
  state.lastInterim = "";
  state.gotFinalInTurn = false;

  let sharedAudioUnlocked = false;
  let sharedAudioUnlockPending = false;
  const SILENT_WAV = "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA";
  function unlockSpeechSynthesis() {
    if ("speechSynthesis" in window) {
      try {
        if (window.speechSynthesis.paused) window.speechSynthesis.resume();
        if (!speechUnlocked) {
          speechUnlocked = true;
          const prime = new SpeechSynthesisUtterance("");
          prime.volume = 0;
          window.speechSynthesis.speak(prime);
        }
      } catch {
        // ignore
      }
    }
    if (sharedAudioUnlocked || sharedAudioUnlockPending || state.currentAudio) return;
    try {
      const audio = state.sharedAudio || new Audio();
      state.sharedAudio = audio;
      audio.muted = false;
      audio.src = SILENT_WAV;
      audio.volume = 0.01;
      sharedAudioUnlockPending = true;
      const p = audio.play();
      if (p && typeof p.then === "function") {
        p.then(() => {
          sharedAudioUnlockPending = false;
          sharedAudioUnlocked = true;
          // Never pause if a real TTS clip already took over state.sharedAudio
          if (!state.currentAudio && audio.src === SILENT_WAV) {
            audio.pause();
            audio.volume = 1;
          }
        }).catch(() => {
          sharedAudioUnlockPending = false;
          if (!state.currentAudio) audio.volume = 1;
        });
      } else {
        sharedAudioUnlockPending = false;
        sharedAudioUnlocked = true;
        audio.volume = 1;
      }
    } catch {
      sharedAudioUnlockPending = false;
    }
  }

  function scoreBritishVoice(v) {
    const name = (v.name || "").toLowerCase();
    const uri = (v.voiceURI || "").toLowerCase();
    const id = `${name} ${uri}`;
    const lang = (v.lang || "").toLowerCase();
    if (!lang.startsWith("en")) return -1000;

    // Known female voices across Chrome, Android Google TTS, Samsung, Edge, and iOS/macOS
    const femalePattern = /(female|samantha|serena|kate|libby|sonia|hazel|susan|martha|karen|moira|tessa|fiona|victoria|zira|jenny|aria|ava|emma|neerja|heera|veena|lekha|natasha|siri|en-gb-x-gba|en-gb-x-gbc|en-gb-x-fis|#female|en-in-x-ahp|en-in-x-cxx|en-in-x-ena|en-in-x-enc|en-us-x-sfg|en-us-x-tpf|en-us-x-tpc|en-us-x-iob|en-us-x-iod|en-au-x-aua|en-au-x-auc|en-au-x-afh)/;
    const maleIds = [
      // UK male (highest priority)
      "ryan online",
      "thomas online",
      "microsoft ryan",
      "microsoft thomas",
      "microsoft george",
      "google uk english male",
      "arthur",
      "oliver",
      "malcolm",
      "daniel (enhanced)",
      "daniel (premium)",
      "daniel",
      "en-gb-x-gbd", // Android UK Male D
      "en-gb-x-rjs", // Android UK Male B
      "en-gb-x-gbb", // Android UK Male
      // AU / IE / IN / US male fallbacks (always preferred over any female voice)
      "en-au-x-aub",
      "en-au-x-aud",
      "en-in-x-end",
      "en-in-x-ene",
      "rishi",
      "prabhat",
      "neeraj",
      "en-us-x-iom",
      "en-us-x-iol",
      "en-us-x-tpd",
      "en-us-x-iog",
      "google us english male",
      "microsoft david",
      "microsoft mark",
      "microsoft guy",
      "microsoft christopher",
      "microsoft eric",
      "microsoft andrew",
      "microsoft brian",
      "gordon",
      "russell",
      "alex",
      "aaron",
      "fred",
    ];

    let score = 0;
    let isKnownMale = false;
    const isExplicitFemale = id.includes("#female");
    if (!isExplicitFemale) {
      for (let i = 0; i < maleIds.length; i++) {
        if (id.includes(maleIds[i])) {
          isKnownMale = true;
          score += 180 - Math.min(i * 2, 40);
          break;
        }
      }
      if (!isKnownMale && /(\bmale\b|#male|\b(george|alfie|harry|james|marcus|guy|william|lee|evan|nathan|bruce)\b)/.test(id)) {
        isKnownMale = true;
        score += 120;
      }
    }

    // Explicitly avoid female voices — even a non-UK male voice beats a UK female voice.
    if (isExplicitFemale || (!isKnownMale && femalePattern.test(id))) {
      score -= 250;
    } else if (!isKnownMale && name.trim() === "google us english") {
      // Desktop Chrome's plain "Google US English" is female.
      score -= 120;
    }

    if (lang.startsWith("en-gb")) score += 45;
    else if (lang.startsWith("en-au") || lang.startsWith("en-ie") || lang.startsWith("en-nz")) score += 22;
    else if (lang.startsWith("en-in")) score += 16;
    else score += 8;

    if (id.includes("natural") || id.includes("neural") || id.includes("enhanced") || id.includes("premium") || id.includes("network")) {
      score += 14;
    }
    return score;
  }

  const VOICE_PRESET_DEFAULTS = {
    jarvis: { rate: 0.96, pitch: 0.86, preferFemale: false },
    anime_bright: { rate: 1.08, pitch: 1.28, preferFemale: true },
    anime_soft: { rate: 0.99, pitch: 1.22, preferFemale: true },
    anime_tsundere: { rate: 1.06, pitch: 1.16, preferFemale: true },
    anime_senpai: { rate: 0.98, pitch: 1.08, preferFemale: true },
    anime_shonen: { rate: 1.08, pitch: 1.06, preferFemale: false },
    anime_cool: { rate: 0.98, pitch: 0.90, preferFemale: false },
    warm: { rate: 1.0, pitch: 1.0, preferFemale: false },
  };

  const VOICE_TEST_PHRASES = {
    "ja-JP": "こんにちは！全システム、オンラインです。いつでもどうぞ。",
    "hi-IN": "नमस्ते! सभी सिस्टम ऑनलाइन हैं। मैं आपकी मदद के लिए तैयार हूँ।",
    "es-ES": "¡Hola! Todos los sistemas están en línea y listos para ayudarte.",
    "fr-FR": "Bonjour ! Tous les systèmes sont en ligne et prêts à vous aider.",
    "de-DE": "Hallo! Alle Systeme sind online und bereit für Ihren Befehl.",
    "ko-KR": "안녕하세요! 모든 시스템이 온라인이며 준비되었습니다.",
    "zh-CN": "你好！所有系统已上线，随时为您服务。",
    "pt-BR": "Olá! Todos os sistemas estão online e prontos para ajudar.",
    "it-IT": "Ciao! Tutti i sistemi sono online e pronti per i tuoi comandi.",
    "ar-SA": "مرحباً! جميع الأنظمة متصلة وجاهزة لمساعدتك.",
    "ru-RU": "Здравствуйте! Все системы в сети и готовы к работе.",
    "ta-IN": "வணக்கம்! அனைத்து அமைப்புகளும் தயாராக உள்ளன.",
    "bn-IN": "নমস্কার! সমস্ত সিস্টেম অনলাইন এবং প্রস্তুত।",
    "id-ID": "Halo! Semua sistem sudah aktif dan siap membantu.",
  };

  function scoreVoiceForPrefs(voice) {
    const targetLang = (state.voiceLanguage || "auto").toLowerCase();
    const preset = VOICE_PRESET_DEFAULTS[state.voicePreset] || VOICE_PRESET_DEFAULTS.jarvis;
    const lang = (voice.lang || "").toLowerCase();
    const name = (voice.name || "").toLowerCase();
    const id = `${name} ${(voice.voiceURI || "").toLowerCase()}`;

    // Exact Jarvis British Male scoring when English UK/auto + Jarvis preset
    if (state.voicePreset === "jarvis" && (targetLang === "auto" || targetLang.startsWith("en"))) {
      return scoreBritishVoice(voice);
    }

    let score = 0;
    if (targetLang !== "auto") {
      const base = targetLang.split("-")[0];
      if (lang === targetLang) score += 200;
      else if (lang.startsWith(base + "-") || lang === base) score += 140;
      else score -= 180;
    } else if (lang.startsWith("en")) {
      score += 30;
    }

    const maleHint = /\b(male|man|boy|keita|ichiro|otoya|hattori|daniel|ryan|george|oliver|arthur|david|mark|guy|christopher|eric|andrew|brian|rishi|prabhat|neeraj|hemant|puck|fenrir|liam|callum|yves|henri|thomas|paul|christoph|conrad|stefan|diego|alvaro|jorge|injoon|yunxi|yunjian|google uk english male|google us english male)\b|#male|-(gbb|gbd|iom|iol|tpd|iog)\b/.test(id);
    const isPlainGoogleUS = name.trim() === "google us english";
    const femaleHint = isPlainGoogleUS || /\b(female|woman|girl|nanami|haruka|ayumi|kyoko|o-ren|sayaka|samantha|aria|jenny|sonia|libby|zira|hazel|susan|kate|serena|martha|ava|allison|nicky|victoria|karen|moira|tessa|fiona|veena|lekha|sangeeta|aditi|raveena|heera|kalpana|monica|paulina|helena|sabina|amelie|audrey|katrin|petra|yvette|denise|julie|tanja|katja|hedda|isabella|elsa|elvira|carmen|laura|sunhi|xiaoxiao|xiaoyi|yuna|ting|meijia|sinji|google uk english female|google 日本語|google हिन्दी)\b|#female|-(gba|gbc|sfg|tpf|ena|enc|inb)\b/.test(id);

    if (preset.preferFemale) {
      if (femaleHint && !maleHint) score += 80;
      else if (maleHint) score -= 75;
    } else {
      if (maleHint && !femaleHint) score += 80;
      else if (femaleHint) score -= 60;
    }
    if (/natural|neural|enhanced|premium|network/.test(id)) score += 18;
    return score;
  }

  function pickBestBritishVoice(voices) {
    if (!voices || !voices.length) return null;
    if (state.selectedVoiceName) {
      const exact = voices.find((v) => v.name === state.selectedVoiceName);
      if (exact) return exact;
    }
    let best = null;
    let bestScore = -9999;
    for (const v of voices) {
      const s = scoreVoiceForPrefs(v);
      if (s > bestScore) {
        bestScore = s;
        best = v;
      }
    }
    return best;
  }

  function loadVoices() {
    if (!("speechSynthesis" in window)) return;
    const voices = window.speechSynthesis.getVoices();
    const sel = $("cfg-browser-voice");
    const hint = $("cfg-voice-hint");
    if (!sel) return;
    const prev = state.selectedVoiceName || sel.value;
    const recommended = pickBestBritishVoice(voices);
    const autoLabel = recommended
      ? `Auto · ${recommended.name} (${recommended.lang})`
      : "Auto · Match language & style";
    sel.innerHTML = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "";
    autoOpt.textContent = autoLabel;
    sel.appendChild(autoOpt);

    const targetLang = (state.voiceLanguage || "auto").toLowerCase();
    const targetBase = targetLang.split("-")[0];
    const sorted = [...voices].sort((a, b) => scoreVoiceForPrefs(b) - scoreVoiceForPrefs(a));
    const filtered = targetLang === "auto"
      ? sorted.slice(0, 60)
      : sorted.filter((v) => (v.lang || "").toLowerCase().startsWith(targetBase)).concat(
          sorted.filter((v) => !(v.lang || "").toLowerCase().startsWith(targetBase)).slice(0, 12),
        );
    for (const v of filtered) {
      const opt = document.createElement("option");
      opt.value = v.name;
      opt.textContent = `${v.name} (${v.lang})`;
      sel.appendChild(opt);
    }
    sel.value = prev && [...sel.options].some((o) => o.value === prev) ? prev : "";

    if (hint) {
      const activeCloud = effectiveTtsBackend();
      if (activeCloud !== "browser") {
        hint.textContent = `Cloud TTS active (${activeCloud.toUpperCase()}). Browser voice acts as instant fallback.`;
      } else if (targetLang !== "auto" && !voices.some((v) => (v.lang || "").toLowerCase().startsWith(targetBase))) {
        hint.textContent = `No local browser voice found for ${state.voiceLanguage} — Edge Neural (free, no key), Gemini, or OpenAI TTS works in the cloud, or install this language pack on your device.`;
      } else if (state.voicePreset === "jarvis" && voices.length && recommended && scoreBritishVoice(recommended) < 0 && (targetLang === "auto" || targetLang.startsWith("en"))) {
        hint.textContent = "Your browser only exposes female/default voices right now — use Edge Neural (free, no key) or Gemini TTS, or install an English (UK) male voice.";
      } else if (recommended) {
        hint.textContent = `Active Auto browser voice: ${recommended.name} (${recommended.lang}).`;
      } else {
        hint.textContent = "";
      }
    }
  }
  if ("speechSynthesis" in window) {
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
  }

  async function initMicAnalyser() {
    // On mobile browsers (Android Chrome / iOS Safari), holding a getUserMedia stream
    // simultaneously with SpeechRecognition locks exclusive mic hardware and breaks STT.
    if (isMobile || state.micStream || !navigator.mediaDevices?.getUserMedia) return;
    try {
      const ctx = ensureAudioCtx();
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.micStream = stream;
      if (ctx) {
        const src = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 128;
        analyser.smoothingTimeConstant = 0.72;
        src.connect(analyser);
        state.analyser = analyser;
        state.fftData = new Uint8Array(analyser.frequencyBinCount);
      }
    } catch {
      // SpeechRecognition can still function without analyser; fail gracefully
    }
  }

  function preferredRecLang() {
    if (state.voiceLanguage && state.voiceLanguage !== "auto") {
      return state.voiceLanguage;
    }
    if (isJapaneseActive()) {
      return "ja-JP";
    }
    const lang = (navigator.language || "").trim();
    if (lang) return lang;
    return "en-US";
  }

  function clearInterimWakeTimer() {
    if (state.interimWakeTimer) {
      clearTimeout(state.interimWakeTimer);
      state.interimWakeTimer = null;
    }
  }

  function syncRecognitionLanguage() {
    const nextLang = preferredRecLang();
    if (!state.recognition) {
      state.recActiveLang = nextLang;
      return;
    }
    const prevLang = state.recActiveLang || state.recognition.lang || "";
    state.recognition.lang = nextLang;
    state.recActiveLang = nextLang;
    if (prevLang && prevLang.toLowerCase() !== nextLang.toLowerCase() && state.recRunning && (state.micActive || state.wakeWordEnabled)) {
      // Chrome/Android ignore rec.lang changes while a recognition session is running; restart cleanly.
      clearInterimWakeTimer();
      state.recRestartingForLang = true;
      state.lastInterim = "";
      state.gotFinalInTurn = false;
      try {
        state.recognition.stop();
      } catch {
        state.recRestartingForLang = false;
      }
    }
  }

  function isEchoOfActiveSpeech(candidate) {
    const active = String(state.activeSpokenText || "").toLowerCase().replace(/[^\p{L}\p{N}\s]+/gu, " ").replace(/\s+/g, " ").trim();
    const heard = String(candidate || "").toLowerCase().replace(/[^\p{L}\p{N}\s]+/gu, " ").replace(/\s+/g, " ").trim();
    if (!active || heard.length < 3) return false;
    if (active.includes(heard)) return true;
    const activeCompact = active.replace(/\s+/g, "");
    const heardCompact = heard.replace(/\s+/g, "");
    if (heardCompact.length >= 3 && activeCompact.includes(heardCompact)) return true;
    const words = heard.split(" ").filter((w) => w.length >= 2);
    if (words.length >= 2) {
      const hits = words.filter((w) => active.includes(w)).length;
      if (hits / words.length >= 0.75) return true;
    }
    // Character 2-gram overlap catches unspaced Japanese/CJK speaker bleed
    if (heardCompact.length >= 4 && /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/.test(heardCompact)) {
      const total = heardCompact.length - 1;
      let hits = 0;
      for (let i = 0; i < total; i++) {
        if (activeCompact.includes(heardCompact.slice(i, i + 2))) hits += 1;
      }
      if (hits / total >= 0.7) return true;
    }
    return false;
  }

  function ensureRecognition() {
    if (!SpeechRec) {
      const msg = isMobile
        ? "Voice input isn't supported in this mobile browser/webview. Open https://jarvis-hud.cloud.run in Chrome (Android) or Safari (iOS), or type below."
        : "Browser SpeechRecognition unavailable — use Chrome/Edge or text input.";
      toast(msg, "warn");
      setHudState("error", "Voice input unavailable in this browser");
      return null;
    }
    if (state.recognition) return state.recognition;

    const rec = new SpeechRec();
    rec.continuous = !isMobile;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    const initLang = preferredRecLang();
    rec.lang = initLang;
    state.recActiveLang = initLang;

    let recNetworkErrors = 0;
    let recOtherErrors = 0;
    let recRestartTimer = null;
    const MAX_REC_NETWORK_ERRORS = 3;
    const MAX_REC_OTHER_ERRORS = 5;

    function clearRecRestartTimer() {
      if (recRestartTimer) {
        clearTimeout(recRestartTimer);
        recRestartTimer = null;
      }
    }

    function scheduleRecRestart(customDelayMs = null) {
      if (!(state.micActive || state.wakeWordEnabled)) return;
      if (recNetworkErrors >= MAX_REC_NETWORK_ERRORS || recOtherErrors >= MAX_REC_OTHER_ERRORS) return;
      clearRecRestartTimer();
      const baseDelay = isMobile ? 400 : 250;
      const errCount = Math.max(recNetworkErrors, recOtherErrors);
      const delay = customDelayMs !== null
        ? customDelayMs
        : errCount > 0
          ? Math.min(8000, baseDelay * Math.pow(2, errCount + 1))
          : baseDelay;
      recRestartTimer = setTimeout(() => {
        recRestartTimer = null;
        if (!(state.micActive || state.wakeWordEnabled)) return;
        if (recNetworkErrors >= MAX_REC_NETWORK_ERRORS || recOtherErrors >= MAX_REC_OTHER_ERRORS) return;
        const targetLang = preferredRecLang();
        rec.lang = targetLang;
        state.recActiveLang = targetLang;
        try {
          rec.start();
        } catch {
          // already started
        }
      }, delay);
    }

    rec.onstart = () => {
      state.recRunning = true;
      state.gotFinalInTurn = false;
      state.lastInterim = "";
      state.recRestartingForLang = false;
      clearInterimWakeTimer();
      addActivity(`Mic active (${rec.lang})`, "evt-ok");
    };

    rec.onresult = (event) => {
      recNetworkErrors = 0;
      recOtherErrors = 0;
      let interim = "";
      let finalChunk = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        const t = res[0]?.transcript || "";
        if (res.isFinal) finalChunk += t;
        else interim += t;
      }

      const trimmedInterim = interim.trim();
      if (trimmedInterim) {
        if (state.isSpeaking && isEchoOfActiveSpeech(trimmedInterim)) {
          return;
        }
        state.lastInterim = trimmedInterim;
        // Echo-safe barge-in: ignore speaker bleed matching Jarvis's active utterance
        if (state.isSpeaking && state.lastInterim.length > 2) {
          stopSpeaking();
        }
        if (state.micActive || state.wakeArmed) {
          elInterim.classList.remove("is-wake-preview");
          elInterim.textContent = `“${state.lastInterim}”`;
        } else if (state.wakeWordEnabled && !state.isSpeaking && !state.pendingConfirm) {
          elInterim.classList.add("is-wake-preview");
          elInterim.textContent = `${rec.lang}: “${state.lastInterim}”`;
          // On ja-JP Chrome/Android, standalone wake words sometimes linger in interim without isFinal.
          clearInterimWakeTimer();
          const wmInterim = matchWakePhrase(state.lastInterim, state.wakeWord);
          if (wmInterim && wmInterim.remainder === "") {
            const snap = state.lastInterim;
            state.interimWakeTimer = setTimeout(() => {
              state.interimWakeTimer = null;
              if (!state.wakeWordEnabled || state.micActive || state.wakeArmed || state.gotFinalInTurn || state.isSpeaking || state.pendingConfirm) return;
              if (state.lastInterim !== snap) return;
              state.gotFinalInTurn = true;
              state.lastInterim = "";
              handleRecognizedPhrase(snap);
            }, 850);
          }
        }
      }

      const trimmedFinal = finalChunk.trim();
      if (trimmedFinal) {
        clearInterimWakeTimer();
        elInterim.classList.remove("is-wake-preview");
        if (state.isSpeaking && isEchoOfActiveSpeech(trimmedFinal)) {
          state.lastInterim = "";
          return;
        }
        state.gotFinalInTurn = true;
        state.lastInterim = "";
        handleRecognizedPhrase(trimmedFinal);
      }
    };

    rec.onerror = (event) => {
      if (event.error === "aborted") return;
      if (event.error === "no-speech") {
        if (isMobile && state.micActive && !state.wakeWordEnabled) {
          state.micActive = false;
          syncVoiceButtons();
          setHudState("idle", "No speech detected — tap the orb to try again");
        }
        return;
      }
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        clearRecRestartTimer();
        clearInterimWakeTimer();
        toast("Microphone permission blocked. Allow mic access for this site in browser settings.", "warn");
        state.micActive = false;
        state.wakeWordEnabled = false;
        syncVoiceButtons();
        setHudState("error", "Microphone blocked — allow mic permission or type");
        return;
      }
      if (event.error === "audio-capture") {
        clearRecRestartTimer();
        clearInterimWakeTimer();
        toast("No microphone detected or another app is using it.", "warn");
        state.micActive = false;
        state.wakeWordEnabled = false;
        syncVoiceButtons();
        setHudState("error", "Microphone unavailable");
        return;
      }
      if (event.error === "network") {
        recNetworkErrors += 1;
        state.micActive = false;
        clearInterimWakeTimer();
        if (recNetworkErrors >= MAX_REC_NETWORK_ERRORS) {
          clearRecRestartTimer();
          state.wakeWordEnabled = false;
          toast("Voice recognition disabled after repeated network errors. Check connection and re-enable when ready.", "warn");
          setHudState("error", "Speech service unreachable — wake word paused");
        } else if (recNetworkErrors === 1 || !state.wakeWordEnabled) {
          toast("Voice recognition network error. Check connection or type your command.", "warn");
          setHudState("error", "Speech service unreachable");
        }
        syncVoiceButtons();
        return;
      }
      recOtherErrors += 1;
      addActivity(`Voice recognition error: ${event.error}`, "evt-warn");
      if (recOtherErrors >= MAX_REC_OTHER_ERRORS) {
        clearRecRestartTimer();
        clearInterimWakeTimer();
        state.micActive = false;
        state.wakeWordEnabled = false;
        syncVoiceButtons();
        toast(`Voice recognition paused after repeated errors (${event.error}).`, "warn");
        setHudState("error", "Voice recognition paused");
      } else if (recOtherErrors === 1 || !state.wakeWordEnabled) {
        toast(`Voice error: ${event.error}`, "warn");
      }
    };

    rec.onend = () => {
      state.recRunning = false;
      clearInterimWakeTimer();
      elInterim.classList.remove("is-wake-preview");
      if (state.recRestartingForLang) {
        state.recRestartingForLang = false;
        state.lastInterim = "";
        state.gotFinalInTurn = false;
        if (state.micActive || state.wakeWordEnabled) {
          scheduleRecRestart(120);
        }
        return;
      }
      // Mobile (and sometimes desktop ja-JP) browsers end recognition before emitting isFinal.
      if (
        (state.micActive || state.wakeWordEnabled || state.wakeArmed) &&
        !state.gotFinalInTurn &&
        state.lastInterim &&
        !state.isSpeaking &&
        !isEchoOfActiveSpeech(state.lastInterim)
      ) {
        const captured = state.lastInterim;
        state.lastInterim = "";
        state.gotFinalInTurn = true;
        handleRecognizedPhrase(captured);
        if (state.wakeWordEnabled || state.micActive) {
          scheduleRecRestart();
        }
        return;
      }
      state.lastInterim = "";
      if (state.micActive && isMobile && !state.wakeWordEnabled) {
        state.micActive = false;
        elInterim.textContent = "";
        syncVoiceButtons();
        if (state.hudState === "listening") {
          setHudState("idle", "Tap orb to speak");
        }
        return;
      }
      if (state.micActive || state.wakeWordEnabled) {
        scheduleRecRestart();
      }
    };

    state.resetRecErrors = () => {
      recNetworkErrors = 0;
      recOtherErrors = 0;
    };
    state.clearRecRestartTimer = clearRecRestartTimer;
    state.recognition = rec;
    return rec;
  }

  function isJapaneseActive() {
    const lang = (state.voiceLanguage || "").toLowerCase();
    return lang.startsWith("ja") || (lang === "auto" && state.uiMode === "anime");
  }

  function idleWakeHint() {
    const wake = state.wakeWord || "jarvis";
    const recLang = preferredRecLang();
    if (isJapaneseActive() && wake.toLowerCase() === "jarvis") {
      return `Monitoring for “Hey ${wake}” / 「ジャービス」 (${recLang})`;
    }
    return `Monitoring for “Hey ${wake}” (${recLang})`;
  }

  function matchWakePhrase(phrase, customWakeWord) {
    const raw = String(phrase || "").normalize("NFKC").trim();
    if (!raw) return null;
    const wake = String(customWakeWord || "jarvis").normalize("NFKC").trim().toLowerCase();
    const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

    // 1. Japanese katakana/hiragana aliases when default Jarvis wake word is active.
    // Collapse internal spaces/nakaguro dots between kana so "ジャー ビス" / "ジャー・ビス" match cleanly.
    const jpCompact = raw.replace(/([\u3040-\u30ff])[\s・･]+(?=[\u3040-\u30ff])/g, "$1");
    const jpAliases = wake === "jarvis"
      ? [
          "ジャービス", "ジャーヴィス", "ジャビス", "ジャヴィス",
          "じゃーびす", "じゃーゔぃす", "じゃびす", "じゃゔぃす",
          "チャービス", "チャーヴィス", "チャビス", "ちゃーびす",
          "ジェービス", "じぇーびす", "ジャーブス", "ジャーヴス",
          "ジャブス", "じゃーぶす", "ジャーピス", "チャーピス",
          "シャービス", "しゃーびす",
        ]
      : [];
    const customHasNonAscii = /[^\x00-\x7F]/.test(wake);
    const nonAsciiTargets = [...jpAliases, ...(customHasNonAscii ? [wake] : [])];
    if (nonAsciiTargets.length) {
      const jpPattern = new RegExp(
        `^(?:(?:ヘイ|へい|ねえねえ|ねぇねぇ|ねえ|ねぇ|おーい|おい|あの|ちょっと|もしもし|すみません|すいません|ハロー|はろー|オーケー|オッケー|はい|よし|hey|ok|okay|hi)[\\s、,，!！。]*)?(?:${nonAsciiTargets.map(esc).join("|")})(?:さん|くん|ちゃん|君|様)?[\\s、,，。!！?？:：]*(.*)$`,
        "i",
      );
      const jm = jpCompact.match(jpPattern);
      if (jm) {
        return { matched: jm[0], remainder: (jm[1] || "").trim() };
      }
    }

    // 2. Standard ASCII wake word (English & romaji; punctuation-safe boundaries)
    const asciiRegex = new RegExp(
      `^(?:(?:hey|ok|okay|hi)[\\s,、，!！]+)?${esc(wake)}(?=$|[\\s,、，。!！?？:：])[\\s,、，。!！?？:：]*(.*)$`,
      "i",
    );
    const am = raw.match(asciiRegex);
    if (am) {
      return { matched: am[0], remainder: (am[1] || "").trim() };
    }
    return null;
  }

  function handleRecognizedPhrase(phrase) {
    const low = phrase.toLowerCase().trim();
    elInterim.classList.remove("is-wake-preview");
    elInterim.textContent = "";

    // Hands-free voice confirmation when an approval dialog is open (English + Japanese).
    // Require active mic, armed wake state, or explicit wake phrase so ambient speech cannot approve/deny.
    if (state.pendingConfirm) {
      let confirmText = phrase;
      let confirmLow = low;
      let canConfirmByVoice = Boolean(state.micActive || state.wakeArmed);
      if (!canConfirmByVoice && state.wakeWordEnabled) {
        const wm = matchWakePhrase(phrase, state.wakeWord);
        if (wm) {
          canConfirmByVoice = true;
          confirmText = wm.remainder || "";
          confirmLow = confirmText.toLowerCase().trim();
        }
      }
      if (canConfirmByVoice && confirmText) {
        // Check negation/deny BEFORE approve so phrases like "don't approve" or "承認しないで" never approve.
        const isDeny =
          /\b(deny|disallow|disapprove|cancel|no|nope|reject|stop|never|don'?t|do\s+not|won'?t|can'?t|cannot)\b|\bnot\s+(?:now|approve|allow|confirm|proceed|ok|okay)\b/.test(confirmLow) ||
          /(いいえ|キャンセル|中止|拒否|やめて|止めて|取り消し|取消|だめ|ダメ|駄目|しないで|しない|しません|できません|できない|じゃない|ではない|無理|不可|不要|結構|進めない|いらない)/.test(confirmText);
        const isApprove =
          /\b(approve|confirm|yes|allow|go ahead|proceed)\b/.test(confirmLow) ||
          /(はい|承認|許可|オッケー|進めて|お願いします)/.test(confirmText);
        if (isDeny || isApprove) {
          if (state.micActive) {
            state.micActive = false;
            if (!state.wakeWordEnabled) stopRecognition();
            syncVoiceButtons();
          }
          if (state.wakeArmed) {
            state.wakeArmed = false;
            clearTimeout(state.wakeArmTimer);
          }
          if (isDeny) {
            submitConfirmation(false, false);
          } else {
            const allowAlways = /\balways\b/.test(confirmLow) || /(常に|毎回)/.test(confirmText);
            submitConfirmation(true, allowAlways);
          }
          return;
        }
      }
    }

    // Direct push-to-talk / active mic mode
    if (state.micActive) {
      state.micActive = false;
      if (!state.wakeWordEnabled) stopRecognition();
      syncVoiceButtons();
      sendUserMessage(phrase, "voice");
      return;
    }

    // Wake word mode (supports English + Japanese katakana/hiragana forms of Jarvis)
    if (state.wakeWordEnabled) {
      const m = matchWakePhrase(phrase, state.wakeWord);
      if (m) {
        const wakeNorm = `${low}|${m.remainder.toLowerCase()}`;
        if (state.lastWakeTriggerText === wakeNorm && (Date.now() - state.lastWakeTriggerAt) < 2500) {
          return;
        }
        state.lastWakeTriggerText = wakeNorm;
        state.lastWakeTriggerAt = Date.now();
        if (!isMobile) playChime("wake");
        const remainder = m.remainder;
        if (remainder.length > 0) {
          state.wakeArmed = false;
          clearTimeout(state.wakeArmTimer);
          sendUserMessage(remainder, "voice");
        } else {
          state.wakeArmed = true;
          setHudState("listening", isJapaneseActive() ? "起動ワードを検出 — どうぞ…" : "Wake word detected — go ahead…");
          clearTimeout(state.wakeArmTimer);
          state.wakeArmTimer = setTimeout(() => {
            state.wakeArmed = false;
            if (state.hudState === "listening" && !state.micActive) {
              setHudState("idle", idleWakeHint());
            }
          }, 7000);
        }
        return;
      }
      if (state.wakeArmed) {
        state.wakeArmed = false;
        clearTimeout(state.wakeArmTimer);
        sendUserMessage(phrase, "voice");
      }
    }
  }

  function startRecognition() {
    const rec = ensureRecognition();
    if (!rec) return false;
    state.resetRecErrors?.();
    rec.continuous = !isMobile;
    const nextLang = preferredRecLang();
    rec.lang = nextLang;
    state.recActiveLang = nextLang;
    if (!isMobile) initMicAnalyser();
    try {
      rec.start();
      return true;
    } catch (err) {
      const name = err?.name || "";
      if (name === "InvalidStateError") {
        // Already running; treat as active
        return true;
      }
      toast(`Could not start microphone (${err?.message || name}).`, "warn");
      addActivity(`Mic start failed: ${err?.message || name}`, "evt-err");
      setHudState("error", "Mic failed to start — tap to retry");
      return false;
    }
  }

  function stopRecognition() {
    state.clearRecRestartTimer?.();
    clearInterimWakeTimer();
    elInterim.classList.remove("is-wake-preview");
    state.recRestartingForLang = false;
    if (state.recognition) {
      try {
        state.recognition.stop();
      } catch {
        // ignore
      }
    }
  }

  function toggleMic() {
    unlockSpeechSynthesis();
    if (!isMobile) ensureAudioCtx();
    if (state.isSpeaking) {
      stopSpeaking();
    }
    if (state.micActive) {
      const captured = state.lastInterim;
      state.micActive = false;
      state.lastInterim = "";
      elInterim.textContent = "";
      if (!state.wakeWordEnabled) stopRecognition();
      syncVoiceButtons();
      if (captured) {
        sendUserMessage(captured, "voice");
      } else {
        setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : (isMobile ? "Tap orb to speak" : "Click orb or press Space to speak"));
      }
      return;
    }
    state.gotFinalInTurn = false;
    state.lastInterim = "";
    if (!startRecognition()) return;
    if (!isMobile) playChime("wake");
    state.micActive = true;
    syncVoiceButtons();
    setHudState("listening", isMobile ? "Listening — speak now, then pause or tap again" : "Listening — speak your command");
  }

  function toggleWakeWord() {
    unlockSpeechSynthesis();
    if (!isMobile) ensureAudioCtx();
    state.wakeWordEnabled = !state.wakeWordEnabled;
    if (state.wakeWordEnabled) {
      if (isMobile) {
        toast("Mobile browsers pause continuous wake-word listening; tap the orb for most reliable voice input.", "warn");
      }
      if (!startRecognition()) {
        state.wakeWordEnabled = false;
        syncVoiceButtons();
        return;
      }
      if (!isMobile) playChime("wake");
      setHudState("idle", idleWakeHint());
      addActivity(`Wake-word listening armed (${state.wakeWord})`, "evt-ok");
    } else {
      state.wakeArmed = false;
      if (!state.micActive) stopRecognition();
      setHudState("idle", isMobile ? "Tap orb to speak" : "Click orb or press Space to speak");
    }
    syncVoiceButtons();
  }

  function syncVoiceButtons() {
    elBtnMic.classList.toggle("is-listening", state.micActive);
    elBtnMic.setAttribute("aria-pressed", String(state.micActive));
    elLabelMic.textContent = state.micActive ? "LISTENING" : "LISTEN";

    elBtnWake.classList.toggle("is-active", state.wakeWordEnabled);
    elBtnWake.setAttribute("aria-pressed", String(state.wakeWordEnabled));
    elLabelWake.textContent = state.wakeWordEnabled ? "WAKE ON" : "WAKE";

    elBtnTts.classList.toggle("is-active", state.ttsEnabled);
    elBtnTts.setAttribute("aria-pressed", String(state.ttsEnabled));
  }

  // ------------------------------------------------------------------
  // Speech Output (Cloud TTS via API -> Browser SpeechSynthesis fallback)
  // ------------------------------------------------------------------
  function convertLatexBody(expr) {
    let s = String(expr || "");
    s = s.replace(/\\(?:begin|end)\{[^{}]+\}/g, " ");
    // Unwrap formatting macros (\text{...}, \mathrm{...}, \boxed{...}, \overline{...}, etc.)
    for (let i = 0; i < 4; i++) {
      s = s.replace(/\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|textit|boxed|overline)\{([^{}]*)\}/g, "$1");
      s = s.replace(/\\sqrt\{([^{}]+)\}/g, "√($1)");
      s = s.replace(/\\sqrt\s*(\d+(?:\.\d+)?|[a-zA-Z])/g, "√($1)");
      s = s.replace(/\\d?frac\{([^{}]+)\}\{([^{}]+)\}/g, "$1 / $2");
    }
    s = s.replace(/\\d?frac\s*([0-9a-zA-Z])\s*([0-9a-zA-Z])/g, "$1 / $2");
    s = s.replace(/\^\\circ|\\degree/g, "°");
    s = s.replace(/\\(?:left|right)(?![a-zA-Z])/g, "");
    const symbolMap = [
      [/\\times(?![a-zA-Z])/g, " × "],
      [/\\div(?![a-zA-Z])/g, " ÷ "],
      [/\\cdot(?![a-zA-Z])/g, " · "],
      [/\\pm(?![a-zA-Z])/g, " ± "],
      [/\\approx(?![a-zA-Z])/g, " ≈ "],
      [/\\(?:neq|ne)(?![a-zA-Z])/g, " ≠ "],
      [/\\(?:leq|le)(?![a-zA-Z])/g, " ≤ "],
      [/\\(?:geq|ge)(?![a-zA-Z])/g, " ≥ "],
      [/\\pi(?![a-zA-Z])/g, "π"],
      [/\\infty(?![a-zA-Z])/g, "∞"],
      [/\\%/g, "%"],
      [/\\([,;!: ])/g, " "],
    ];
    for (const [re, rep] of symbolMap) {
      s = s.replace(re, rep);
    }
    return s.replace(/[ \t]{2,}/g, " ").trim();
  }

  function stripLatexMath(text) {
    let out = String(text || "");
    if (!out) return "";
    // Protect fenced code blocks (including in-progress unclosed fences while streaming) and inline code spans
    const codeBlocks = [];
    let marker = "\uE000JCODE";
    while (out.includes(marker)) marker += "X";
    const stash = (m) => {
      const idx = codeBlocks.length;
      codeBlocks.push(m);
      return `${marker}${idx}\uE001`;
    };
    out = out.replace(/(`{3,})[\s\S]*?(?:\1|$)/g, stash);
    out = out.replace(/(`+)([^`\n]+?)\1/g, stash);
    // Block math: $$...$$ and \[...\]
    out = out.replace(/\$\$([\s\S]+?)\$\$/g, (_, inner) => convertLatexBody(inner));
    out = out.replace(/\\\[([\s\S]+?)\\\]/g, (_, inner) => convertLatexBody(inner));
    // Inline math: \(...\)
    out = out.replace(/\\\(([\s\S]+?)\\\)/g, (_, inner) => convertLatexBody(inner));
    // Balanced inline $...$ math — closing $(?!\w) avoids eating pairs like "$5+$10" or "$a+$b"
    out = out.replace(/(?<!\\)\$(?!\s)([^$\n]{1,120}?)(?<!\s)\$(?!\w)/g, (full, inner) => {
      const trimmed = inner.trim();
      const hasLatexOrOp = /\\[a-zA-Z%]|[=+*^_×÷≤≥≠≈±√π∞°(){}]/.test(trimmed);
      const isSingleMathToken = !/\s/.test(trimmed) && /[0-9a-zA-Z]/.test(trimmed);
      if ((hasLatexOrOp || isSingleMathToken) && !/[+\-*/]\s*$/.test(trimmed)) {
        return convertLatexBody(trimmed);
      }
      return full;
    });
    // Strip any stray unmatched $$ delimiter
    out = out.replace(/\$\$/g, "");
    // Handle stray LaTeX operators even if delimiters were omitted
    if (/\\(?:times|div|cdot|frac|dfrac|sqrt|approx|neq|leq|geq|pm|pi|text|mathrm|boxed|overline|begin|end)\b|\^\\circ/.test(out)) {
      out = convertLatexBody(out);
    }
    // Unescape explicit dollar prices like \$100 -> $100
    out = out.replace(/\\\$(?=\d)/g, "$");
    // Restore protected code verbatim (function replacer prevents $&/$$/$1 interpretation)
    if (codeBlocks.length) {
      const restoreRe = new RegExp(`${marker}(\\d+)\uE001`, "g");
      out = out.replace(restoreRe, (_, idx) => codeBlocks[Number(idx)]);
    }
    return out;
  }

  function detectScriptLang(text) {
    const s = String(text || "");
    if (/[\u3040-\u30ff]/.test(s)) return "ja-JP";
    if (/[\u4e00-\u9fff]/.test(s)) return "zh-CN";
    if (/[\uac00-\ud7af]/.test(s)) return "ko-KR";
    if (/[\u0900-\u097f]/.test(s)) return "hi-IN";
    if (/[\u0b80-\u0bff]/.test(s)) return "ta-IN";
    if (/[\u0980-\u09ff]/.test(s)) return "bn-IN";
    if (/[\u0600-\u06ff]/.test(s)) return "ar-SA";
    if (/[\u0400-\u04ff]/.test(s)) return "ru-RU";
    return "";
  }

  function cleanForSpeech(text) {
    const stripped = stripLatexMath(text || "")
      .replace(/```[\s\S]*?```/g, "code block omitted.")
      .replace(/!\[[^\]]*\]\([^)]+\)/g, "")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
      .replace(/https?:\/\/\S+/g, "");
    const speakJp = isJapaneseActive() || /[\u3040-\u30ff]/.test(stripped);
    let out = stripped;
    if (speakJp) {
      out = out
        .replace(/([a-zA-Z0-9)])\s*\^\s*([0-9]+|[a-zA-Z])/g, "$1の$2乗")
        .replace(/×/g, " かける ")
        .replace(/÷/g, " わる ")
        .replace(/≈/g, " およそ ")
        .replace(/±/g, " プラスマイナス ")
        .replace(/≤/g, " 以下 ")
        .replace(/≥/g, " 以上 ")
        .replace(/≠/g, " イコールではない ")
        .replace(/√\(/g, " ルート(")
        .replace(/√/g, " ルート ")
        .replace(/π/g, " パイ ");
    } else {
      out = out
        .replace(/([a-zA-Z0-9)])\s*\^\s*2\b/g, "$1 squared")
        .replace(/([a-zA-Z0-9)])\s*\^\s*3\b/g, "$1 cubed")
        .replace(/([a-zA-Z0-9)])\s*\^\s*([0-9]+|[a-zA-Z])/g, "$1 to the power of $2")
        .replace(/×/g, " times ")
        .replace(/÷/g, " divided by ")
        .replace(/≈/g, " approximately ")
        .replace(/±/g, " plus or minus ")
        .replace(/≤/g, " less than or equal to ")
        .replace(/≥/g, " greater than or equal to ")
        .replace(/≠/g, " not equal to ")
        .replace(/√\(/g, " square root of (")
        .replace(/√/g, " square root of ")
        .replace(/π/g, " pi ");
    }
    return out.replace(/[#*_`>]/g, "").replace(/\s+/g, " ").trim();
  }

  function stopSpeaking({ muteActiveReply = true } = {}) {
    if (muteActiveReply && state.activeReplyId !== null) {
      state.replySpeechMuted = true;
    }
    state.speakingToken += 1;
    if (state.speechTimer) {
      clearTimeout(state.speechTimer);
      state.speechTimer = null;
    }
    if (state.currentAudio) {
      const old = state.currentAudio;
      old.onplaying = null;
      old.onended = null;
      old.onerror = null;
      old.pause();
      state.currentAudio = null;
    }
    if (state.currentAudioUrl) {
      URL.revokeObjectURL(state.currentAudioUrl);
      state.currentAudioUrl = null;
    }
    state.speechQueue = [];
    state.speechQueueActive = false;
    state.cloudAudioQueue = [];
    state.cloudAudioPlaying = false;
    state.cloudFirstChunkSent = false;
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    state.isSpeaking = false;
    state.activeSpokenText = "";
    if (state.hudState === "speaking") {
      setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Click orb or press Space to speak");
    }
  }

  function makeBrowserUtterance(text) {
    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = state.speechRate;
    utter.pitch = state.speechPitch;
    const voices = window.speechSynthesis.getVoices();
    const chosen = pickBestBritishVoice(voices);
    if (chosen) {
      utter.voice = chosen;
      utter.lang = chosen.lang;
    } else if (state.voiceLanguage && state.voiceLanguage !== "auto") {
      utter.lang = state.voiceLanguage;
    } else {
      utter.lang = detectScriptLang(text) || (isJapaneseActive() ? "ja-JP" : "en-GB");
    }
    return utter;
  }

  function pumpSpeechQueue(delayMs = 0) {
    if (!("speechSynthesis" in window) || state.speechQueueActive) return;
    const next = state.speechQueue.shift();
    if (!next) {
      state.isSpeaking = false;
      state.activeSpokenText = "";
      if (state.activeReplyId === null) onFinishSpeaking();
      return;
    }
    state.speechQueueActive = true;
    const myToken = state.speakingToken;
    const utter = makeBrowserUtterance(next);
    utter.onstart = () => {
      if (myToken !== state.speakingToken) return;
      state.isSpeaking = true;
      state.activeSpokenText = next;
      setHudState("speaking", "Speaking reply… (Esc or speak to interrupt)");
    };
    const done = () => {
      state.speechQueueActive = false;
      if (myToken !== state.speakingToken) return;
      state.activeSpokenText = "";
      pumpSpeechQueue(0);
    };
    utter.onend = done;
    utter.onerror = done;
    if (delayMs > 0) {
      if (state.speechTimer) clearTimeout(state.speechTimer);
      state.speechTimer = setTimeout(() => {
        state.speechTimer = null;
        if (myToken !== state.speakingToken) return;
        try {
          if (window.speechSynthesis.paused) window.speechSynthesis.resume();
          window.speechSynthesis.speak(utter);
        } catch {
          done();
        }
      }, delayMs);
    } else {
      try {
        if (window.speechSynthesis.paused) window.speechSynthesis.resume();
        window.speechSynthesis.speak(utter);
      } catch {
        done();
      }
    }
  }

  function enqueueBrowserSpeech(chunk, { preserveToken = false } = {}) {
    if (!state.ttsEnabled) return;
    if (!("speechSynthesis" in window)) {
      if (!state.cloudAudioPlaying && !state.cloudAudioQueue.length && !state.speechQueueActive && !state.speechQueue.length) {
        state.isSpeaking = false;
        state.activeSpokenText = "";
        if (state.hudState === "speaking") {
          setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Click orb or press Space to speak");
        }
      }
      return;
    }
    const clean = cleanForSpeech(chunk);
    if (!clean) return;
    const needReset = !state.speechQueueActive && !state.speechQueue.length;
    if (needReset) {
      if (state.speechTimer) {
        clearTimeout(state.speechTimer);
        state.speechTimer = null;
      }
      if (!preserveToken) {
        state.speakingToken += 1;
      }
      try {
        if (window.speechSynthesis.speaking || window.speechSynthesis.pending) {
          window.speechSynthesis.cancel();
        }
        if (window.speechSynthesis.paused) window.speechSynthesis.resume();
      } catch {
        // ignore
      }
    }
    state.speechQueue.push(clean);
    pumpSpeechQueue(needReset ? 80 : 0);
  }

  const ABBREV_END_RE = /(?:^|[\s(])(?:dr|mr|mrs|ms|prof|sr|jr|st|vs|etc|e\.g|i\.e)\.$|(?:^|[\s(])(?:[a-z]\.){2,}$|(?:^|[\s(])[a-z]\.$/i;

  function findSentenceEnd(rest) {
    // Supports Japanese punctuation (。！？) with no trailing space and English ([.!?]+ )
    const re = /([。！？]+|[.!?]+\s+)/g;
    let match;
    while ((match = re.exec(rest)) !== null) {
      const end = match.index + match[0].length;
      const candidate = rest.slice(0, end).trim();
      const isJp = /[。！？]$/.test(candidate);
      const minLen = isJp ? 4 : 16;
      if (candidate.length < minLen) continue;
      if (!isJp && ABBREV_END_RE.test(candidate)) continue;
      return end;
    }
    return -1;
  }

  function formatTtsBackendName(backend) {
    const k = String(backend || "cloud").toLowerCase();
    if (k === "edge") return "Edge Neural";
    if (k === "openai") return "OpenAI";
    if (k === "gemini") return "Gemini";
    if (k === "dashscope") return "DashScope";
    return k.charAt(0).toUpperCase() + k.slice(1);
  }

  function isTtsOnCooldown(backend) {
    const k = String(backend || "").toLowerCase();
    const until = state.ttsQuotaCooldownUntil?.[k] || 0;
    return until > Date.now();
  }

  function formatCooldownWait(seconds) {
    const secs = Math.max(60, Math.round(seconds || 300));
    if (secs >= 3600) {
      const hrs = Math.round((secs / 3600) * 10) / 10;
      return `~${hrs}h`;
    }
    if (secs >= 120) {
      return `~${Math.round(secs / 60)} min`;
    }
    return `${secs}s`;
  }

  function handleCloudTtsFailure(backend, warnMsg, code = "", retryAfterSeconds = 0) {
    const key = String(backend || "cloud").toLowerCase();
    const label = formatTtsBackendName(key);
    const msg = String(warnMsg || "");
    const isQuota = code === "quota_exceeded" || /429|resource_exhausted|quota|rate limit/i.test(msg);
    if (isQuota) {
      const alreadyCooling = isTtsOnCooldown(key);
      const waitSecs = retryAfterSeconds > 0
        ? Math.max(60, Math.min(86400, Math.round(retryAfterSeconds)))
        : 300;
      const waitLabel = formatCooldownWait(waitSecs);
      state.ttsQuotaCooldownUntil[key] = Date.now() + waitSecs * 1000;
      if (!alreadyCooling) {
        const altHint = key === "gemini" ? " (try Edge Neural TTS — free, no quota — in Settings)" : "";
        addActivity(`${label} TTS quota reached — using browser voice for ${waitLabel}.`, "evt-warn");
        toast(`${label} TTS quota reached — using browser voice for ${waitLabel}${altHint}.`, "warn");
      }
      return true;
    }
    if (msg) {
      const cleanMsg = msg.split("{", 1)[0].trim().slice(0, 120) || "unavailable";
      addActivity(`Cloud TTS fallback (${key}): ${cleanMsg}`, "evt-warn");
      const nowTs = Date.now();
      if (!state.lastTtsWarnAt || (nowTs - state.lastTtsWarnAt) > 10000) {
        state.lastTtsWarnAt = nowTs;
        toast(`${label} TTS unavailable: ${cleanMsg} — using browser voice.`, "warn");
      }
    }
    return false;
  }

  function fetchCloudAudio(cleanText, backend, voiceId = "") {
    return fetch("/api/voice/tts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: cleanText,
        language: state.voiceLanguage || "auto",
        preset: state.voicePreset || "jarvis",
        backend,
        voice_id: voiceId || "",
      }),
    }).then(async (res) => {
      const ct = res.headers.get("content-type") || "";
      const actualBackend = res.headers.get("x-jarvis-tts-backend") || backend;
      if (ct.includes("audio/")) {
        const blob = await res.blob();
        return { ok: true, blob, actualBackend, text: cleanText };
      }
      let warnMsg = "";
      let code = "";
      let retryAfterSeconds = 0;
      try {
        const data = await res.json();
        warnMsg = String(data?.warning || "");
        code = String(data?.code || "");
        retryAfterSeconds = Number(data?.retry_after_seconds || 0);
      } catch {
        // ignore
      }
      return { ok: false, warnMsg, code, retryAfterSeconds, actualBackend, text: cleanText };
    });
  }

  function pumpCloudSpeechQueue(myToken) {
    if (myToken !== state.speakingToken || state.cloudAudioPlaying) return;
    const item = state.cloudAudioQueue.shift();
    if (!item) {
      state.isSpeaking = false;
      state.activeSpokenText = "";
      if (state.activeReplyId === null) onFinishSpeaking();
      return;
    }
    if (state.replyForcedBrowserTts === myToken) {
      enqueueBrowserSpeech(item.text, { preserveToken: true });
      if (state.cloudAudioQueue.length) {
        pumpCloudSpeechQueue(myToken);
      }
      return;
    }
    const effectiveItemBackend = isTtsOnCooldown(item.backend)
      ? (item.backend !== "edge" && !isTtsOnCooldown("edge") ? "edge" : "browser")
      : item.backend;
    if (effectiveItemBackend === "browser") {
      enqueueBrowserSpeech(item.text, { preserveToken: true });
      if (state.cloudAudioQueue.length) {
        pumpCloudSpeechQueue(myToken);
      }
      return;
    }
    state.cloudAudioPlaying = true;
    state.isSpeaking = true;
    setHudState("speaking", `Synthesizing voice (${effectiveItemBackend})…`);
    const reqPromise = (effectiveItemBackend === item.backend && item.promise)
      ? item.promise
      : fetchCloudAudio(item.text, effectiveItemBackend, effectiveItemBackend === item.backend ? (item.voiceId || "") : "");
    reqPromise
      .then(async (res) => {
        if (myToken !== state.speakingToken) return;
        if (res && res.ok && res.blob && state.replyForcedBrowserTts !== myToken) {
          const url = URL.createObjectURL(res.blob);
          const audio = state.sharedAudio || new Audio();
          state.sharedAudio = audio;
          audio.pause();
          audio.muted = false;
          audio.src = url;
          audio.volume = 1;
          state.currentAudio = audio;
          state.currentAudioUrl = url;
          audio.onplaying = () => {
            if (myToken !== state.speakingToken) return;
            state.isSpeaking = true;
            state.activeSpokenText = res.text || item.text || "";
            setHudState("speaking", `Speaking (${res.actualBackend})… (Esc or tap to interrupt)`);
            // Prefetch next chunk only after this chunk succeeded and started playing
            const next = state.cloudAudioQueue[0];
            if (next && !next.promise && state.replyForcedBrowserTts !== myToken && !isTtsOnCooldown(next.backend)) {
              next.promise = fetchCloudAudio(next.text, next.backend, next.voiceId || "").catch(() => null);
            }
          };
          let audioHandled = false;
          audio.onended = () => {
            if (audioHandled) return;
            audioHandled = true;
            URL.revokeObjectURL(url);
            if (state.currentAudioUrl === url) state.currentAudioUrl = null;
            if (myToken !== state.speakingToken) return;
            state.currentAudio = null;
            state.cloudAudioPlaying = false;
            state.activeSpokenText = "";
            pumpCloudSpeechQueue(myToken);
          };
          audio.onerror = () => {
            if (audioHandled) return;
            audioHandled = true;
            URL.revokeObjectURL(url);
            if (state.currentAudioUrl === url) state.currentAudioUrl = null;
            if (myToken !== state.speakingToken) return;
            state.currentAudio = null;
            state.cloudAudioPlaying = false;
            state.activeSpokenText = "";
            state.replyForcedBrowserTts = myToken;
            enqueueBrowserSpeech(res.text || item.text, { preserveToken: true });
            if (state.cloudAudioQueue.length) pumpCloudSpeechQueue(myToken);
          };
          try {
            await audio.play();
          } catch (playErr) {
            if (audioHandled) return;
            audioHandled = true;
            URL.revokeObjectURL(url);
            if (state.currentAudioUrl === url) state.currentAudioUrl = null;
            throw playErr;
          }
          return;
        }
        if (res && (res.warnMsg || res.code)) {
          handleCloudTtsFailure(res.actualBackend || effectiveItemBackend, res.warnMsg, res.code, res.retryAfterSeconds);
        }
        state.cloudAudioPlaying = false;
        if (effectiveItemBackend !== "edge" && !isTtsOnCooldown("edge")) {
          // Retry automatically with free zero-quota Edge Neural TTS before dropping to browser voice
          state.cloudAudioQueue.unshift({ promise: null, backend: "edge", voiceId: "", text: item.text });
          pumpCloudSpeechQueue(myToken);
          return;
        }
        state.replyForcedBrowserTts = myToken;
        enqueueBrowserSpeech((res && res.text) || item.text, { preserveToken: true });
        if (state.cloudAudioQueue.length) pumpCloudSpeechQueue(myToken);
      })
      .catch((err) => {
        if (myToken !== state.speakingToken) return;
        if (state.currentAudioUrl) {
          URL.revokeObjectURL(state.currentAudioUrl);
          state.currentAudioUrl = null;
        }
        state.cloudAudioPlaying = false;
        state.currentAudio = null;
        if (err?.name === "NotAllowedError") {
          toast("Browser blocked auto-play — tap orb once or click TEST VOICE to unlock audio.", "warn");
          state.replyForcedBrowserTts = myToken;
          enqueueBrowserSpeech(item.text, { preserveToken: true });
          if (state.cloudAudioQueue.length) pumpCloudSpeechQueue(myToken);
          return;
        }
        if (effectiveItemBackend !== "edge" && !isTtsOnCooldown("edge")) {
          state.cloudAudioQueue.unshift({ promise: null, backend: "edge", voiceId: "", text: item.text });
          pumpCloudSpeechQueue(myToken);
          return;
        }
        state.replyForcedBrowserTts = myToken;
        enqueueBrowserSpeech(item.text, { preserveToken: true });
        if (state.cloudAudioQueue.length) pumpCloudSpeechQueue(myToken);
      });
  }

  function enqueueCloudSpeech(chunk, backend) {
    if (!state.ttsEnabled) return false;
    const clean = cleanForSpeech(chunk);
    if (!clean) return false;
    const myToken = state.speakingToken;
    if (state.replyForcedBrowserTts === myToken) {
      enqueueBrowserSpeech(clean, { preserveToken: true });
      return true;
    }
    const targetBackend = isTtsOnCooldown(backend)
      ? (backend !== "edge" && !isTtsOnCooldown("edge") ? "edge" : "browser")
      : backend;
    if (targetBackend === "browser") {
      enqueueBrowserSpeech(clean, { preserveToken: true });
      return true;
    }
    state.cloudAudioQueue.push({
      promise: null,
      backend: targetBackend,
      voiceId: targetBackend === backend ? (state.cloudTtsVoice || "") : "",
      text: clean,
    });
    if (!state.cloudAudioPlaying) {
      pumpCloudSpeechQueue(myToken);
    }
    return true;
  }

  function flushSpeechChunks(final = false) {
    if (!state.ttsEnabled || state.pendingConfirm) return false;
    const rawBackend = effectiveTtsBackend(state.config);
    const myToken = state.speakingToken;
    let backend = rawBackend;
    if (state.replyForcedBrowserTts === myToken) {
      backend = "browser";
    } else if (rawBackend !== "browser" && isTtsOnCooldown(rawBackend)) {
      backend = rawBackend !== "edge" && !isTtsOnCooldown("edge") ? "edge" : "browser";
    }
    const buf = state.activeTextBuffer;
    let queuedAny = false;

    if (backend !== "browser") {
      // Pipeline first completed sentence immediately so Edge/Gemini/OpenAI starts speaking while LLM streams the rest
      if (!final && !state.cloudFirstChunkSent && state.spokenLen < buf.length) {
        const rest = buf.slice(state.spokenLen);
        const end = findSentenceEnd(rest);
        if (end > 0) {
          const first = rest.slice(0, end).trim();
          state.spokenLen += end;
          state.cloudFirstChunkSent = true;
          queuedAny = enqueueCloudSpeech(first, backend);
        }
      } else if (final && state.spokenLen < buf.length) {
        const tail = buf.slice(state.spokenLen).trim();
        state.spokenLen = buf.length;
        if (tail) queuedAny = enqueueCloudSpeech(tail, backend);
      }
      return queuedAny;
    }

    while (state.spokenLen < buf.length) {
      const rest = buf.slice(state.spokenLen);
      const end = findSentenceEnd(rest);
      if (end > 0) {
        const candidate = rest.slice(0, end).trim();
        state.spokenLen += end;
        enqueueBrowserSpeech(candidate, { preserveToken: true });
        queuedAny = true;
        continue;
      }
      break;
    }
    if (final && state.spokenLen < buf.length) {
      const tail = buf.slice(state.spokenLen).trim();
      state.spokenLen = buf.length;
      if (tail) {
        enqueueBrowserSpeech(tail, { preserveToken: true });
        queuedAny = true;
      }
    }
    return queuedAny;
  }

  function isReplyOrSpeechBusy() {
    return Boolean(
      state.activeReplyId !== null ||
      state.isSpeaking ||
      state.cloudAudioPlaying ||
      state.cloudAudioQueue.length ||
      state.speechQueueActive ||
      state.speechQueue.length
    );
  }

  function queueAlertSpeech(text) {
    const clean = String(text || "").trim();
    if (!clean || !state.ttsEnabled) return;
    if (isReplyOrSpeechBusy() || state.pendingConfirm) {
      state.alertSpeechQueue.push(clean);
      return;
    }
    speakText(clean, { suppressFinishSideEffects: true });
  }

  function speakWithBrowser(text, { suppressFinish = false, onComplete = null } = {}) {
    if (!("speechSynthesis" in window)) {
      if (typeof onComplete === "function") onComplete();
      else if (!suppressFinish) onFinishSpeaking();
      return;
    }
    stopSpeaking({ muteActiveReply: false });
    if (state.speechTimer) {
      clearTimeout(state.speechTimer);
      state.speechTimer = null;
    }
    const finish = () => {
      if (typeof onComplete === "function") {
        onComplete();
        return;
      }
      if (suppressFinish) {
        if (state.pendingConfirm) {
          setHudState("confirm", "Awaiting approval — say “approve” or “deny”");
        } else if (state.activeReplyId === null && state.hudState === "speaking") {
          setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Click orb or press Space to speak");
        }
        return;
      }
      onFinishSpeaking();
    };
    const myToken = ++state.speakingToken;
    const utter = makeBrowserUtterance(text);
    utter.onstart = () => {
      if (myToken !== state.speakingToken) return;
      state.isSpeaking = true;
      state.activeSpokenText = text;
      setHudState("speaking", "Speaking reply… (Esc or speak to interrupt)");
    };
    utter.onend = () => {
      if (myToken !== state.speakingToken) return;
      state.isSpeaking = false;
      state.activeSpokenText = "";
      finish();
    };
    utter.onerror = () => {
      if (myToken !== state.speakingToken) return;
      state.isSpeaking = false;
      state.activeSpokenText = "";
      finish();
    };
    state.speechTimer = setTimeout(() => {
      state.speechTimer = null;
      if (myToken !== state.speakingToken) return;
      try {
        if (window.speechSynthesis.paused) window.speechSynthesis.resume();
        window.speechSynthesis.speak(utter);
      } catch {
        state.isSpeaking = false;
        state.activeSpokenText = "";
        finish();
      }
    }, 80);
  }

  function onFinishSpeaking() {
    if (state.pendingConfirm) {
      setHudState("confirm", "Awaiting approval — say “approve” or “deny”");
      return;
    }
    if (!state.ttsEnabled && state.alertSpeechQueue.length) {
      state.alertSpeechQueue = [];
    }
    if (state.alertSpeechQueue.length && state.activeReplyId === null) {
      const alerts = state.alertSpeechQueue.splice(0);
      speakText(alerts.join(" "), {
        suppressFinishSideEffects: true,
        onComplete: () => {
          if (!state.pendingConfirm && state.activeReplyId === null) {
            onFinishSpeaking();
          }
        },
      });
      return;
    }
    const startedVideo = Boolean(window.JarvisVideo?.flushPending?.());
    if (startedVideo) {
      window.JarvisMusic?.clearPending?.();
    }
    const startedMusic = !startedVideo && Boolean(window.JarvisMusic?.flushPending?.());
    if (!startedVideo && !startedMusic && state.autoListenAfterSpeak && SpeechRec) {
      if (startRecognition()) {
        state.micActive = true;
        syncVoiceButtons();
        setHudState("listening", "Listening for follow-up…");
        return;
      }
      state.micActive = false;
      syncVoiceButtons();
      return;
    }
    setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Click orb or press Space to speak");
  }

  async function speakText(text, { suppressFinishSideEffects = false, onComplete = null } = {}) {
    const previewOpts = state.pendingVoicePreview || {};
    state.pendingVoicePreview = null;
    const isManualPreview = Boolean(previewOpts.backend || previewOpts.bypassTtsMute);
    const suppressFinish = Boolean(suppressFinishSideEffects || isManualPreview);
    const finishSpeech = () => {
      if (typeof onComplete === "function") {
        onComplete();
        return;
      }
      if (suppressFinish) {
        if (state.pendingConfirm) {
          setHudState("confirm", "Awaiting approval — say “approve” or “deny”");
        } else if (state.activeReplyId === null && state.hudState === "speaking") {
          setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Click orb or press Space to speak");
        }
        return;
      }
      onFinishSpeaking();
    };
    if (!state.ttsEnabled && !previewOpts.bypassTtsMute) {
      finishSpeech();
      return;
    }
    const clean = cleanForSpeech(text);
    if (!clean) {
      finishSpeech();
      return;
    }

    stopSpeaking();
    const myToken = ++state.speakingToken;

    const reqBackend = (previewOpts.backend || state.ttsBackendOverride || "").toLowerCase();
    const chosenBackend = reqBackend === "browser"
      ? "browser"
      : (reqBackend && reqBackend !== "auto")
        ? effectiveTtsBackend({ ...state.config, tts_provider: reqBackend })
        : effectiveTtsBackend(state.config);
    let backend = chosenBackend;
    if (!isManualPreview && backend !== "browser" && isTtsOnCooldown(backend)) {
      backend = backend !== "edge" && !isTtsOnCooldown("edge") ? "edge" : "browser";
    }
    if (backend === "browser") {
      speakWithBrowser(clean, { suppressFinish, onComplete });
      return;
    }

    const reqVoiceId = backend === chosenBackend
      ? (previewOpts.voiceId !== undefined ? previewOpts.voiceId : state.cloudTtsVoice)
      : "";
    async function tryPlayCloud(targetBackend, targetVoiceId) {
      state.isSpeaking = true;
      setHudState("speaking", `Synthesizing voice (${targetBackend})…`);
      const res = await fetch("/api/voice/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: clean,
          language: state.voiceLanguage || "auto",
          preset: state.voicePreset || "jarvis",
          backend: targetBackend,
          voice_id: targetVoiceId || "",
        }),
      });
      if (myToken !== state.speakingToken) return "cancelled";
      const ct = res.headers.get("content-type") || "";
      const actualBackend = res.headers.get("x-jarvis-tts-backend") || targetBackend;
      if (ct.includes("audio/")) {
        const blob = await res.blob();
        if (myToken !== state.speakingToken) return "cancelled";
        const url = URL.createObjectURL(blob);
        const audio = state.sharedAudio || new Audio();
        state.sharedAudio = audio;
        audio.pause();
        audio.muted = false;
        audio.src = url;
        audio.volume = 1;
        state.currentAudio = audio;
        state.currentAudioUrl = url;
        audio.onplaying = () => {
          if (myToken !== state.speakingToken) return;
          state.isSpeaking = true;
          state.activeSpokenText = clean;
          setHudState("speaking", `Speaking (${actualBackend})… (Esc or tap to interrupt)`);
        };
        audio.onended = () => {
          URL.revokeObjectURL(url);
          if (state.currentAudioUrl === url) state.currentAudioUrl = null;
          if (myToken !== state.speakingToken) return;
          state.currentAudio = null;
          state.isSpeaking = false;
          state.activeSpokenText = "";
          finishSpeech();
        };
        audio.onerror = () => {
          URL.revokeObjectURL(url);
          if (state.currentAudioUrl === url) state.currentAudioUrl = null;
          if (myToken !== state.speakingToken) return;
          state.currentAudio = null;
          state.isSpeaking = false;
          state.activeSpokenText = "";
          toast(`Audio decode failed (${actualBackend}) — using browser voice fallback.`, "warn");
          speakWithBrowser(clean, { suppressFinish, onComplete });
        };
        try {
          await audio.play();
        } catch (playErr) {
          URL.revokeObjectURL(url);
          if (state.currentAudioUrl === url) state.currentAudioUrl = null;
          throw playErr;
        }
        return "played";
      }
      let warnMsg = "";
      let code = "";
      let retryAfterSeconds = 0;
      try {
        const data = await res.json();
        warnMsg = String(data?.warning || "");
        code = String(data?.code || "");
        retryAfterSeconds = Number(data?.retry_after_seconds || 0);
      } catch {
        // ignore
      }
      if (myToken !== state.speakingToken) return "cancelled";
      if (warnMsg || code) {
        handleCloudTtsFailure(actualBackend || targetBackend, warnMsg, code, retryAfterSeconds);
      }
      return "failed";
    }

    try {
      const outcome = await tryPlayCloud(backend, reqVoiceId);
      if (outcome === "played" || outcome === "cancelled") return;
      if (backend !== "edge" && !isTtsOnCooldown("edge")) {
        const edgeOutcome = await tryPlayCloud("edge", "");
        if (edgeOutcome === "played" || edgeOutcome === "cancelled") return;
      }
      speakWithBrowser(clean, { suppressFinish, onComplete });
    } catch (err) {
      if (myToken !== state.speakingToken) return;
      if (state.currentAudioUrl) {
        URL.revokeObjectURL(state.currentAudioUrl);
        state.currentAudioUrl = null;
      }
      state.currentAudio = null;
      const errMsg = (err?.message || String(err)).split("{", 1)[0].trim();
      addActivity(`Cloud TTS unavailable (${backend}): ${errMsg}`, "evt-warn");
      if (err?.name === "NotAllowedError") {
        toast("Browser blocked auto-play after reply — tap orb once or click TEST VOICE to unlock audio.", "warn");
      } else if (backend !== "edge" && !isTtsOnCooldown("edge")) {
        try {
          const edgeOutcome = await tryPlayCloud("edge", "");
          if (edgeOutcome === "played" || edgeOutcome === "cancelled") return;
        } catch {
          // fall through to browser
        }
      } else {
        const nowTs = Date.now();
        if (!state.lastTtsWarnAt || (nowTs - state.lastTtsWarnAt) > 10000) {
          state.lastTtsWarnAt = nowTs;
          toast(`${formatTtsBackendName(backend)} TTS failed: ${errMsg.slice(0, 120)}`, "warn");
        }
      }
      speakWithBrowser(clean, { suppressFinish, onComplete });
    }
  }

  // ------------------------------------------------------------------
  // WebSocket Connection & AgentScope Event Handling
  // ------------------------------------------------------------------
  function connectWS() {
    clearTimeout(state.reconnectTimer);
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/ws`);
    state.ws = ws;

    ws.onopen = () => {
      state.wsConnected = true;
      elConnDot.className = "status-led online";
      addActivity("WebSocket link established", "evt-ok");
      syncCloudMemoriesToServer();
      flushPendingShortcut();
      flushOfflineQueue();
    };

    ws.onmessage = (e) => {
      let msg;
      try {
        msg = JSON.parse(e.data);
      } catch {
        return;
      }
      handleServerMessage(msg);
    };

    ws.onclose = () => {
      state.wsConnected = false;
      state.silentKeySyncInFlight = false;
      state.lastKeySyncAt = 0;
      state.awaitingQueueReply = false;
      state.pendingConfigReqs.clear();
      elConnDot.className = "status-led offline";
      elModeLabel.textContent = "RECONNECTING";
      state.reconnectTimer = setTimeout(connectWS, 2000);
    };

    ws.onerror = () => {
      elConnDot.className = "status-led offline";
    };
  }

  function wsSend(payload, { silentOffline = false } = {}) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(payload));
      return true;
    }
    if (!silentOffline) toast("Not connected to Jarvis server yet.", "warn");
    return false;
  }

  function handleServerMessage(msg) {
    switch (msg.type) {
      case "state_snapshot":
        applyConfigUI(msg.config);
        applyTelemetry(msg.telemetry);
        if (!window.JarvisCloud?.isSignedIn?.()) {
          state.memories = msg.memories || [];
          state.notes = msg.notes || [];
          state.reminders = msg.reminders || [];
        }
        state.tasks = msg.status?.tasks || [];
        renderAllLists();
        if (msg.status?.pending_confirm) {
          showConfirmation(msg.status.pending_confirm);
        } else {
          hideConfirmation();
        }
        break;

      case "telemetry":
        applyTelemetry(msg);
        break;

      case "data_sync":
        if (!window.JarvisCloud?.isSignedIn?.()) {
          if (Array.isArray(msg.memories)) state.memories = msg.memories;
          if (Array.isArray(msg.notes)) state.notes = msg.notes;
          if (Array.isArray(msg.reminders)) state.reminders = msg.reminders;
        }
        if (Array.isArray(msg.tasks)) state.tasks = msg.tasks;
        renderAllLists();
        break;

      case "config_updated":
        applyConfigUI(msg.config);
        addActivity(`Config updated · mode=${msg.config?.mode}`, "evt-ok");
        break;

      case "user_message":
        appendUserMessage(msg.text, msg.source || "text", { attachments: Array.isArray(msg.attachments) ? msg.attachments : [] });
        break;

      case "agent_event":
        handleAgentEvent(msg.event || {});
        break;

      case "timer_done":
        playChime("alert");
        toast(`Timer complete: ${msg.timer?.label || "Timer"}`, "warn");
        addActivity(`Timer completed: ${msg.timer?.label || "Timer"}`, "evt-warn");
        queueAlertSpeech(`Timer complete: ${msg.timer?.label || "Timer"}.`);
        break;

      case "reminder_due":
        if (window.JarvisCloud?.isSignedIn?.()) {
          // Firestore owns reminder lifecycle & due alerts when signed in
          break;
        }
        playChime("alert");
        toast(`Reminder due: ${msg.reminder?.text || ""}`, "warn");
        addActivity(`Reminder due: ${msg.reminder?.text || ""}`, "evt-warn");
        queueAlertSpeech(`Reminder: ${msg.reminder?.text || ""}.`);
        fetch("/api/reminders")
          .then((r) => (r.ok ? r.json() : null))
          .then((d) => {
            if (d && !window.JarvisCloud?.isSignedIn?.()) {
              state.reminders = d.items || [];
              renderReminders();
            }
          })
          .catch(() => {});
        break;

      case "error_toast":
        toast(msg.message || "Operation failed.", "warn");
        addActivity(msg.message || "Operation failed.", "evt-err");
        break;

      case "config_ack": {
        const reqId = msg.req_id ? String(msg.req_id) : "";
        const meta = reqId ? state.pendingConfigReqs.get(reqId) : null;
        if (reqId) state.pendingConfigReqs.delete(reqId);
        const kind = meta?.kind || (state.silentKeySyncInFlight ? "silent_sync" : "manual");
        const pendingKeys = meta?.pendingKeys || null;

        if (kind === "silent_sync") {
          state.silentKeySyncInFlight = false;
          if (msg.ok) {
            state.ttsQuotaCooldownUntil = {};
            if (meta?.syncLlmProv && state.failedSilentSyncLlmMap) {
              delete state.failedSilentSyncLlmMap[meta.syncLlmProv];
            }
            if (meta?.syncTavilySig) state.failedSilentSyncTavily = "";
            state.lastKeySyncAt = 0;
            addActivity(`Restored saved ${meta?.syncLlmProv ? `${meta.syncLlmProv} ` : ""}API key on server.`, "evt-ok");
            applyConfigUI(msg.config);
            syncSavedDeviceKeysIfMissing(msg.config);
          } else {
            if (meta?.syncLlmProv && meta?.syncLlmSig) {
              state.failedSilentSyncLlmMap = state.failedSilentSyncLlmMap || {};
              state.failedSilentSyncLlmMap[meta.syncLlmProv] = meta.syncLlmSig;
            }
            if (meta?.syncTavilySig) state.failedSilentSyncTavily = meta.syncTavilySig;
            addActivity(`Saved API key restore skipped: ${msg.error || "invalid config"}`, "evt-warn");
            updateKeyStatusHints(state.config);
            // Retry immediately if a different non-failed saved key (e.g. Gemini) still needs restoring.
            state.lastKeySyncAt = 0;
            syncSavedDeviceKeysIfMissing(state.config);
          }
          break;
        }

        if (kind === "prefs") {
          if (msg.ok) {
            if (Array.isArray(meta?.clearDirty)) {
              for (const id of meta.clearDirty) dirtyConfigFields.delete(id);
            }
            applyConfigUI(msg.config);
            if (meta?.successToast) toast(meta.successToast);
          } else {
            toast(`Failed to apply setting: ${msg.error || "invalid configuration."}`, "warn");
            addActivity(`Preference update rejected: ${msg.error || "invalid config"}`, "evt-warn");
          }
          break;
        }

        if (msg.ok) {
          if (pendingKeys) {
            saveAcceptedDeviceKeys(pendingKeys, msg.config);
            if (pendingKeys.api_key) {
              state.ttsQuotaCooldownUntil = {};
              state.failedSilentSyncLlmMap = {};
            }
            if (pendingKeys.tavily_api_key) {
              state.failedSilentSyncTavily = "";
            }
          }
          dirtyConfigFields.clear();
          applyConfigUI(msg.config);
          $("cfg-api-key").value = "";
          if ($("cfg-tavily-key")) $("cfg-tavily-key").value = "";
          elCfgFeedback.className = "cfg-feedback";
          elCfgFeedback.textContent = `Applied (${msg.config.mode === "llm" ? `${msg.config.active_provider} · ${msg.config.active_model}` : "Local Command Mode"} · TTS: ${msg.config.active_tts_backend}).`;
        } else {
          elCfgFeedback.className = "cfg-feedback err";
          elCfgFeedback.textContent = msg.error || "Failed to update configuration.";
        }
        break;
      }
    }
  }

  function isSafeHttpsUrl(raw) {
    try {
      const u = new URL(String(raw || ""));
      return u.protocol === "https:";
    } catch {
      return false;
    }
  }

  const SAFE_APP_SCHEMES = new Set([
    "https:",
    "spotify:",
    "vnd.youtube:",
    "whatsapp:",
    "vscode:",
    "tg:",
    "discord:",
    "slack:",
    "notion:",
    "instagram:",
    "zoommtg:",
    "steam:",
    "mailto:",
    "tel:",
    "sms:",
  ]);

  function isSafeLaunchUrl(raw) {
    try {
      const u = new URL(String(raw || ""));
      return SAFE_APP_SCHEMES.has(u.protocol);
    } catch {
      return false;
    }
  }

  function showLaunchToast(message, actions = []) {
    const el = document.createElement("div");
    el.className = "toast toast-launch";
    const textEl = document.createElement("span");
    textEl.textContent = message;
    el.appendChild(textEl);

    const valid = actions.filter((a) => a && a.url && isSafeLaunchUrl(a.url));
    if (valid.length) {
      const row = document.createElement("div");
      row.className = "toast-actions";
      for (const act of valid) {
        const link = document.createElement("a");
        link.className = `toast-action-link${act.secondary ? " secondary" : ""}`;
        link.href = act.url;
        if (/^https:/i.test(act.url)) {
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        }
        link.textContent = act.label;
        row.appendChild(link);
      }
      el.appendChild(row);
    }
    elToastStack.appendChild(el);
    setTimeout(() => el.remove(), 11000);
  }

  function handleOpenWebsite(payload) {
    const url = String(payload?.url || "");
    if (!isSafeHttpsUrl(url)) return;
    const label = String(payload?.label || "Website");
    let opened = false;
    try {
      opened = Boolean(window.open(url, "_blank", "noopener,noreferrer"));
    } catch {
      opened = false;
    }
    showLaunchToast(
      opened ? `Opened ${label} in a new tab.` : `Popup blocked — tap below to open ${label}.`,
      [{ label: `OPEN ${label.toUpperCase()} ↗`, url }],
    );
  }

  function handleOpenApp(payload) {
    const appLabel = String(payload?.app || "App");
    if (payload?.local_launched) {
      toast(`Launched ${appLabel} on your computer.`);
      return;
    }
    const actions = [];
    if (payload?.scheme_url && isSafeLaunchUrl(payload.scheme_url)) {
      actions.push({ label: `OPEN ${appLabel.toUpperCase()} APP`, url: payload.scheme_url });
    }
    if (payload?.web_url && isSafeHttpsUrl(payload.web_url)) {
      actions.push({
        label: actions.length ? "OPEN WEB ↗" : `OPEN ${appLabel.toUpperCase()} ↗`,
        url: payload.web_url,
        secondary: actions.length > 0,
      });
    }
    showLaunchToast(
      payload?.note || (actions.length ? `Tap to open ${appLabel}.` : `Cannot launch ${appLabel} remotely.`),
      actions,
    );
  }

  function extractMarkdownImages(text) {
    const found = [];
    const seen = new Set();
    const re = /!\[([^\]]*)\]\((https:\/\/[^)\s]+)\)/g;
    let m;
    while ((m = re.exec(String(text || ""))) !== null) {
      const url = m[2];
      if (!isSafeHttpsUrl(url) || seen.has(url)) continue;
      seen.add(url);
      found.push({ title: (m[1] || "Image").slice(0, 90), url, source_url: url });
      if (found.length >= 6) break;
    }
    return found;
  }

  function stripMarkdownImages(text) {
    return String(text || "").replace(/!\[[^\]]*\]\(https:\/\/[^)\s]+\)/g, "").trim();
  }

  function clearLiveMedia() {
    if (!elLiveMedia) return;
    elLiveMedia.innerHTML = "";
    elLiveMedia.hidden = true;
  }

  function appendMediaCards(container, images) {
    if (!container || !Array.isArray(images) || !images.length) return false;
    const seen = new Set([...container.querySelectorAll("img")].map((img) => img.src));
    let added = 0;
    for (const img of images.slice(0, 6)) {
      const url = String(img?.url || "");
      if (!isSafeHttpsUrl(url) || seen.has(url)) continue;
      seen.add(url);
      const link = document.createElement("a");
      link.className = "media-card";
      const target = img?.source_url && isSafeHttpsUrl(img.source_url) ? img.source_url : url;
      link.href = target;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const elImg = document.createElement("img");
      elImg.src = url;
      elImg.alt = String(img?.title || "Image");
      elImg.loading = "lazy";
      elImg.referrerPolicy = "no-referrer";
      elImg.onerror = () => link.remove();
      const cap = document.createElement("span");
      cap.className = "media-caption";
      cap.textContent = String(img?.title || "Image");
      link.append(elImg, cap);
      container.appendChild(link);
      added += 1;
    }
    return added > 0;
  }

  function showReplyMedia(images) {
    if (!Array.isArray(images) || !images.length) return;
    if (elLiveMedia && appendMediaCards(elLiveMedia, images)) {
      elLiveMedia.hidden = false;
    }
    if (state.activeAssistantNode) {
      let gallery = state.activeAssistantNode.querySelector(".msg-media");
      if (!gallery) {
        gallery = document.createElement("div");
        gallery.className = "msg-media";
        state.activeAssistantNode.appendChild(gallery);
      }
      appendMediaCards(gallery, images);
      scrollTranscript();
    }
  }

  function handleAgentEvent(evt) {
    switch (evt.type) {
      case "REPLY_START":
        state.activeReplyId = evt.reply_id;
        state.activeTextBuffer = "";
        state.activeSources = [];
        state.activeGenTrack = null;
        state.activeFlowCard = null;
        state.spokenLen = 0;
        state.speechQueue = [];
        state.speechQueueActive = false;
        state.cloudAudioQueue = [];
        state.cloudAudioPlaying = false;
        state.cloudFirstChunkSent = false;
        state.replySpeechMuted = false;
        state.replyForcedBrowserTts = -1;
        state.speakingToken += 1;
        if (state.speechTimer) {
          clearTimeout(state.speechTimer);
          state.speechTimer = null;
        }
        if (state.currentAudio) {
          const old = state.currentAudio;
          old.onplaying = null;
          old.onended = null;
          old.onerror = null;
          old.pause();
          state.currentAudio = null;
        }
        if (state.currentAudioUrl) {
          URL.revokeObjectURL(state.currentAudioUrl);
          state.currentAudioUrl = null;
        }
        if ("speechSynthesis" in window) {
          try {
            window.speechSynthesis.cancel();
          } catch {
            // ignore
          }
        }
        state.isSpeaking = false;
        state.activeSpokenText = "";
        state.activeTools.clear();
        clearLiveMedia();
        state.activeAssistantNode = createAssistantNode();
        state.activeTextEl = state.activeAssistantNode.querySelector(".msg-text");
        setHudState("thinking", "Analyzing request…");
        break;

      case "MODEL_CALL_START":
        addActivity(`Model call: ${evt.model_name || "agent"}`);
        break;

      case "MODEL_CALL_END":
        addActivity(`Model finished (${evt.input_tokens || 0} in / ${evt.output_tokens || 0} out)`, "evt-ok");
        break;

      case "TEXT_BLOCK_DELTA": {
        if (!state.activeTextEl) {
          state.activeAssistantNode = createAssistantNode();
          state.activeTextEl = state.activeAssistantNode.querySelector(".msg-text");
        }
        state.activeTextBuffer += evt.delta || "";
        const displayBuf = stripLatexMath(stripMarkdownImages(state.activeTextBuffer));
        state.activeTextEl.textContent = displayBuf;
        const mdImgs = extractMarkdownImages(state.activeTextBuffer);
        if (mdImgs.length) showReplyMedia(mdImgs);
        scrollTranscript();
        flushSpeechChunks(false);
        break;
      }

      case "TOOL_CALL_START": {
        setHudState("acting", `Running ${evt.tool_call_name}…`);
        addActivity(`Tool call → ${evt.tool_call_name}`, "evt-tool");
        if (!state.activeAssistantNode) {
          state.activeAssistantNode = createAssistantNode();
          state.activeTextEl = state.activeAssistantNode.querySelector(".msg-text");
        }
        const details = document.createElement("details");
        details.className = "msg-tool-details";
        const summary = document.createElement("summary");
        summary.innerHTML = `<span>${escapeHtml(evt.tool_call_name)}</span><span class="tool-run">RUNNING</span>`;
        const body = document.createElement("pre");
        body.className = "msg-tool-body";
        details.append(summary, body);
        state.activeAssistantNode.insertBefore(details, state.activeTextEl);
        state.activeTools.set(evt.tool_call_id, { details, summary, body, name: evt.tool_call_name, input: "", output: "" });
        scrollTranscript();
        break;
      }

      case "TOOL_CALL_DELTA": {
        const tc = state.activeTools.get(evt.tool_call_id);
        if (tc) {
          tc.input += evt.delta || "";
          tc.body.textContent = `ARGS:\n${tc.input}`;
        }
        break;
      }

      case "TOOL_RESULT_TEXT_DELTA": {
        const tc = state.activeTools.get(evt.tool_call_id);
        if (tc) {
          tc.output += evt.delta || "";
          const prefix = tc.input ? `ARGS:\n${tc.input}\n\nRESULT:\n` : "";
          tc.body.textContent = `${prefix}${tc.output}`;
        }
        break;
      }

      case "TOOL_RESULT_END": {
        const tc = state.activeTools.get(evt.tool_call_id);
        if (tc) {
          const ok = evt.state === "success";
          tc.summary.innerHTML = `<span>${escapeHtml(tc.name)}</span><span class="${ok ? "tool-ok" : "tool-err"}">${escapeHtml(String(evt.state || "done").toUpperCase())}</span>`;
          if (ok && tc.name === "search_images" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (Array.isArray(parsed?.images) && parsed.images.length) {
                showReplyMedia(parsed.images);
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "play_music" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "play" && window.JarvisMusic) {
                if (state.ttsEnabled && !state.pendingConfirm) {
                  window.JarvisMusic.queuePlay(parsed);
                } else {
                  window.JarvisMusic.playNow(parsed);
                }
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "control_music" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "control" && parsed?.command) {
                window.JarvisMusic?.control(parsed.command);
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && (tc.name === "generate_music" || tc.name === "edit_music" || tc.name === "open_flow_music") && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "play_generated_music" && parsed?.track) {
                state.activeGenTrack = parsed.track;
                const trackPrompt = String(parsed.track.prompt || "").trim().slice(0, 800);
                if (trackPrompt) {
                  state.lastFlowPrompt = trackPrompt;
                  try { localStorage.setItem("jarvis_last_flow_prompt", trackPrompt); } catch {}
                }
                if (window.JarvisMusic) {
                  if (state.ttsEnabled && !state.pendingConfirm) {
                    window.JarvisMusic.queuePlay(parsed);
                  } else {
                    window.JarvisMusic.playNow(parsed);
                  }
                }
                cacheGeneratedTrackFromServer(parsed.track).finally(() => refreshStudioLibrary());
              } else if (parsed?.action === "lyria_error") {
                const errText = String(parsed.error || "Lyria 4 generation failed.").trim();
                toast(errText.slice(0, 140), "warn", { dedupeKey: "lyria_error" });
              } else if (parsed?.action === "open_flow_music") {
                const flowCard = {
                  url: String(parsed.url || "https://flowmusic.google/").trim(),
                  label: String(parsed.label || "Google Flow Music").trim(),
                  prompt: String(parsed.prompt || "").trim().slice(0, 800),
                  error: String(parsed.error || "").trim().slice(0, 400),
                };
                state.activeFlowCard = flowCard;
                if (flowCard.prompt) {
                  state.lastFlowPrompt = flowCard.prompt;
                  try { localStorage.setItem("jarvis_last_flow_prompt", flowCard.prompt); } catch {}
                }
                if (state.turnInitiatedHere) {
                  showLiveStudioCard(flowCard);
                }
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "play_video" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "play_video" && window.JarvisVideo) {
                if (state.ttsEnabled && !state.pendingConfirm) {
                  window.JarvisVideo.queuePlay(parsed);
                } else {
                  window.JarvisVideo.playNow(parsed);
                }
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "control_video" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "control_video" && parsed?.command) {
                window.JarvisVideo?.control(parsed.command);
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "set_ui_mode" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "set_ui_mode" && parsed?.mode) {
                setUiMode(parsed.mode, {
                  presetOverride: parsed.voice_preset || "",
                  languageOverride: parsed.voice_language || "",
                  persistToServer: true,
                  speakSample: false,
                  announce: false,
                });
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "open_kokoro" && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              if (parsed?.action === "open_kokoro" && parsed?.url && window.JarvisKokoro) {
                window.JarvisKokoro.open(parsed.url);
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && (tc.name === "open_website" || tc.name === "open_app") && tc.output && state.turnInitiatedHere) {
            try {
              const parsed = JSON.parse(tc.output);
              if (tc.name === "open_website" && parsed?.url) {
                handleOpenWebsite(parsed);
              } else if (tc.name === "open_app" && parsed?.action === "open_app") {
                handleOpenApp(parsed);
              }
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && (tc.name === "web_search" || tc.name === "get_news") && tc.output) {
            try {
              const parsed = JSON.parse(tc.output);
              const items = tc.name === "web_search" ? (parsed?.results || []) : (parsed?.headlines || []);
              const collected = [];
              for (const it of items.slice(0, 6)) {
                const rawUrl = String(it?.url || "").trim();
                if (/^https?:\/\//i.test(rawUrl)) {
                  collected.push({
                    title: String(it?.title || it?.source || rawUrl).trim().slice(0, 90),
                    url: rawUrl,
                    source: String(it?.source || "").trim().slice(0, 40),
                  });
                }
              }
              if (collected.length) state.activeSources = collected;
            } catch {
              // ignore non-JSON tool output
            }
          } else if (ok && tc.name === "calendar_check" && state.turnInitiatedHere) {
            handleCalendarCheck();
          } else if (ok && tc.name === "email_check" && state.turnInitiatedHere) {
            handleEmailCheck();
          } else if (
            ok &&
            (tc.name === "add_note" || tc.name === "add_reminder" || tc.name === "remember_fact") &&
            tc.output &&
            state.turnInitiatedHere &&
            window.JarvisCloud?.isSignedIn?.() &&
            !state.syncedToolIds.has(evt.tool_call_id)
          ) {
            state.syncedToolIds.add(evt.tool_call_id);
            try {
              const parsed = JSON.parse(tc.output);
              if (tc.name === "add_note" && parsed?.content) {
                window.JarvisCloud.addNote(parsed.title || "Quick Note", parsed.content)
                  .then(() => addActivity(`Saved note to cloud: ${parsed.title || "Quick Note"}`, "evt-ok"))
                  .catch((err) => toast(`Could not save note to cloud: ${err.message || err}`, "warn"));
              } else if (tc.name === "add_reminder" && parsed?.text) {
                window.JarvisCloud.addReminder(parsed.text, parsed.due_at || "")
                  .then(() => addActivity(`Saved reminder to cloud: ${parsed.text}`, "evt-ok"))
                  .catch((err) => toast(`Could not save reminder to cloud: ${err.message || err}`, "warn"));
              } else if (tc.name === "remember_fact" && parsed?.fact) {
                window.JarvisCloud.addMemory(parsed.fact, parsed.category || "fact")
                  .then(() => addActivity("Saved memory to cloud", "evt-ok"))
                  .catch((err) => toast(`Could not save memory to cloud: ${err.message || err}`, "warn"));
              }
            } catch {
              // ignore non-JSON tool output
            }
          }
        }
        setHudState("thinking", "Synthesizing answer…");
        break;
      }

      case "REQUIRE_USER_CONFIRM":
        playChime("confirm");
        showConfirmation({ reply_id: evt.reply_id, tool_calls: evt.tool_calls || [] });
        addActivity("Tool confirmation required", "evt-warn");
        speakText(
          `Permission required to execute ${(evt.tool_calls || []).map((t) => t.name).join(", ")}. Say approve or deny.`,
          { suppressFinishSideEffects: true },
        );
        break;

      case "REPLY_END": {
        const finalSpeech = state.activeTextBuffer.trim();
        const turnSources = Array.isArray(state.activeSources) ? state.activeSources.slice(0, 6) : [];
        const turnGenTrack = state.activeGenTrack ? compactGeneratedTrack(state.activeGenTrack) : null;
        const turnFlowCard = state.activeFlowCard ? { ...state.activeFlowCard } : null;
        if (state.activeAssistantNode && turnSources.length) {
          appendSourceChips(state.activeAssistantNode, turnSources);
        }
        if (state.activeAssistantNode && turnGenTrack) {
          appendGeneratedTrackCard(state.activeAssistantNode, turnGenTrack);
        }
        if (state.activeAssistantNode && turnFlowCard) {
          appendFlowLauncherCard(state.activeAssistantNode, turnFlowCard);
        }
        if (finalSpeech || turnGenTrack || turnFlowCard) {
          saveChatTurn("assistant", stripLatexMath(stripMarkdownImages(finalSpeech)), "text", {
            sources: turnSources,
            gen_track: turnGenTrack,
            flow_card: turnFlowCard,
          });
        }
        const finalImgs = extractMarkdownImages(finalSpeech);
        if (finalImgs.length) showReplyMedia(finalImgs);
        const alreadyStarted = state.spokenLen > 0;
        if (!state.pendingConfirm && state.ttsEnabled && !state.replySpeechMuted && finalSpeech) {
          flushSpeechChunks(true);
        }
        state.activeReplyId = null;
        state.activeAssistantNode = null;
        state.activeTextEl = null;
        state.activeTextBuffer = "";
        state.activeSources = [];
        state.activeGenTrack = null;
        state.activeFlowCard = null;
        state.spokenLen = 0;
        state.cloudFirstChunkSent = false;
        state.turnInitiatedHere = false;
        if (!state.pendingConfirm) {
          const anySpeechActive = Boolean(
            state.cloudAudioPlaying ||
            state.cloudAudioQueue.length ||
            state.speechQueueActive ||
            state.speechQueue.length
          );
          if (!state.ttsEnabled || state.replySpeechMuted || (!finalSpeech && !alreadyStarted) || !anySpeechActive) {
            onFinishSpeaking();
          }
        }
        if (state.awaitingQueueReply) {
          state.awaitingQueueReply = false;
          flushNextOfflineQueued();
        }
        break;
      }

      case "INTERRUPTED":
        state.turnInitiatedHere = false;
        clearPendingMedia();
        stopSpeaking();
        hideConfirmation();
        playChime("stop");
        addActivity("Reply interrupted by user", "evt-warn");
        setHudState("idle", "Interrupted — ready");
        if (state.awaitingQueueReply) {
          state.awaitingQueueReply = false;
          flushNextOfflineQueued();
        }
        break;

      case "ERROR": {
        state.turnInitiatedHere = false;
        const startedVideo = Boolean(window.JarvisVideo?.flushPending?.());
        if (startedVideo) {
          window.JarvisMusic?.clearPending?.();
        } else {
          window.JarvisMusic?.flushPending?.();
        }
        addActivity(`Error: ${evt.message || "Unknown error"}`, "evt-err");
        appendSystemNote(`Error: ${evt.message || "Unknown error"}`);
        setHudState("error", "An error occurred — check telemetry log");
        if (state.awaitingQueueReply) {
          state.awaitingQueueReply = false;
          flushNextOfflineQueued();
        }
        break;
      }
    }
  }

  function escapeHtml(str) {
    return String(str).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  // ------------------------------------------------------------------
  // Confirmation Bar
  // ------------------------------------------------------------------
  function showConfirmation(payload) {
    state.pendingConfirm = payload;
    const tcs = payload.tool_calls || [];
    elConfirmTitle.textContent = `Jarvis requests permission to run ${tcs.map((t) => t.name).join(", ")}`;
    elConfirmDetails.textContent = tcs.map((t) => `${t.name}(${t.input || "{}"})`).join("\n");
    elConfirmBar.hidden = false;
    setHudState("confirm", "Awaiting approval — say “approve” or “deny”");
  }

  function hideConfirmation() {
    state.pendingConfirm = null;
    elConfirmBar.hidden = true;
  }

  function submitConfirmation(confirmed, allowAlways = false) {
    if (!state.pendingConfirm) return;
    const pending = state.pendingConfirm;
    hideConfirmation();
    wsSend({
      type: "confirm",
      reply_id: pending.reply_id,
      decisions: (pending.tool_calls || []).map((tc) => ({
        tool_call_id: tc.id,
        confirmed,
        allow_always: allowAlways,
      })),
    });
    setHudState(confirmed ? "acting" : "idle", confirmed ? "Permission granted — continuing" : "Action denied");
    addActivity(confirmed ? "Tool execution approved" : "Tool execution denied", confirmed ? "evt-ok" : "evt-warn");
  }

  // ------------------------------------------------------------------
  // Transcript Rendering
  // ------------------------------------------------------------------
  function scrollTranscript() {
    elTranscript.scrollTop = elTranscript.scrollHeight;
  }

  function removeWelcome() {
    if (elWelcome) elWelcome.hidden = true;
    const hint = elTranscript.querySelector(".empty-hint");
    if (hint) hint.remove();
  }

  function formatFileSize(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${n} B`;
  }

  function appendSourceChips(container, sources) {
    if (!container || !Array.isArray(sources) || !sources.length) return;
    const old = container.querySelector(".msg-sources");
    if (old) old.remove();
    const row = document.createElement("div");
    row.className = "msg-sources";
    for (const s of sources.slice(0, 6)) {
      const href = String(s?.url || "").trim();
      if (!/^https?:\/\//i.test(href)) continue;
      const a = document.createElement("a");
      a.className = "msg-source-chip";
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      const label = s.source ? `${s.source} · ${s.title}` : s.title;
      a.textContent = label.slice(0, 64);
      a.title = s.title || href;
      row.appendChild(a);
    }
    if (row.children.length) container.appendChild(row);
  }

  const GENERATED_AUDIO_URL_RE = /^\/api\/music\/generated\/[A-Za-z0-9_-]+(?:\?download=1)?$/;
  function compactGeneratedTrack(track) {
    if (!track || typeof track !== "object") return null;
    const streamUrl = String(track.stream_url || "").trim();
    if (!GENERATED_AUDIO_URL_RE.test(streamUrl) || streamUrl.includes("?")) return null;
    const rawDl = String(track.download_url || "").trim();
    const downloadUrl = GENERATED_AUDIO_URL_RE.test(rawDl) ? rawDl : `${streamUrl}?download=1`;
    const ext = String(track.ext || "mp3").toLowerCase() === "wav" ? "wav" : "mp3";
    const mimeType = String(track.mime_type || (ext === "wav" ? "audio/wav" : "audio/mpeg")).trim();
    const interId = String(track.interaction_id || "").trim();
    const model = String(track.model || "lyria-4");
    return {
      id: String(track.id || ""),
      title: String(track.title || "Untitled Lyria Track").slice(0, 90),
      prompt: String(track.prompt || "").slice(0, 800),
      model,
      ext,
      mime_type: mimeType,
      size: Number(track.size) || 0,
      lyrics: String(track.lyrics || "").slice(0, 2000),
      interaction_id: interId,
      parent_track_id: String(track.parent_track_id || "").trim(),
      created_at: Number(track.created_at) || Math.floor(Date.now() / 1000),
      can_edit: Boolean(track.can_edit || (model === "lyria-4" && interId)),
      stream_url: streamUrl,
      download_url: downloadUrl,
      flow_music_url: /^https:\/\//i.test(String(track.flow_music_url || "")) ? String(track.flow_music_url) : "https://flowmusic.google/",
    };
  }

  function appendGeneratedTrackCard(container, track) {
    if (!container || !track) return;
    const safeTrack = compactGeneratedTrack(track);
    if (!safeTrack) return;
    const old = container.querySelector(".gen-track-card");
    if (old) old.remove();

    const card = document.createElement("div");
    card.className = "gen-track-card";

    const head = document.createElement("div");
    head.className = "gen-track-head";
    const titleEl = document.createElement("div");
    titleEl.className = "gen-track-title";
    titleEl.textContent = safeTrack.title;
    const badge = document.createElement("span");
    badge.className = "gen-track-badge";
    badge.textContent = `${safeTrack.model} · ${safeTrack.ext.toUpperCase()}`;
    head.append(titleEl, badge);
    card.appendChild(head);

    if (safeTrack.prompt) {
      const p = document.createElement("p");
      p.className = "gen-track-prompt";
      p.textContent = safeTrack.prompt;
      card.appendChild(p);
    }

    const actions = document.createElement("div");
    actions.className = "gen-track-actions";

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "gen-card-btn is-primary";
    playBtn.textContent = "▶ Play";
    playBtn.addEventListener("click", () => {
      playStudioTrack(safeTrack);
    });
    actions.appendChild(playBtn);

    const dlBtn = document.createElement("button");
    dlBtn.type = "button";
    dlBtn.className = "gen-card-btn";
    dlBtn.textContent = `↓ ${safeTrack.ext.toUpperCase()}`;
    dlBtn.addEventListener("click", () => {
      downloadStudioTrack(safeTrack);
    });
    actions.appendChild(dlBtn);

    if (safeTrack.can_edit) {
      const remixBtn = document.createElement("button");
      remixBtn.type = "button";
      remixBtn.className = "gen-card-btn";
      remixBtn.textContent = "Remix";
      remixBtn.addEventListener("click", () => {
        window.dispatchEvent(new CustomEvent("jarvis-remix-track", { detail: { track: safeTrack } }));
      });
      actions.appendChild(remixBtn);
    }

    card.appendChild(actions);

    if (safeTrack.lyrics) {
      const details = document.createElement("details");
      details.className = "gen-track-lyrics";
      const summary = document.createElement("summary");
      summary.textContent = "View lyrics";
      const pre = document.createElement("pre");
      pre.textContent = safeTrack.lyrics;
      details.append(summary, pre);
      card.appendChild(details);
    }

    container.appendChild(card);
  }

  function copyTextReliable(text, { onAsyncDone = null } = {}) {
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
    if (copied) return true;
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(clean).then(
        () => {
          if (typeof onAsyncDone === "function") onAsyncDone(true);
        },
        () => {
          if (typeof onAsyncDone === "function") onAsyncDone(false);
        }
      );
      return null;
    }
    return false;
  }

  function clearLiveStudioCard() {
    if (!elLiveStudioCard) return;
    elLiveStudioCard.innerHTML = "";
    elLiveStudioCard.hidden = true;
  }

  function showLiveStudioCard(cardData) {
    if (!elLiveStudioCard || !cardData) return;
    elLiveStudioCard.innerHTML = "";
    appendFlowLauncherCard(elLiveStudioCard, cardData, { dismissible: true });
    elLiveStudioCard.hidden = false;
  }

  function appendFlowLauncherCard(container, cardData, { dismissible = false } = {}) {
    if (!container || !cardData) return;
    const url = /^https:\/\//i.test(String(cardData.url || "")) ? String(cardData.url) : "https://flowmusic.google/";
    const promptText = String(cardData.prompt || "").trim();
    const errorText = String(cardData.error || "").trim();
    const old = container.querySelector(".flow-launcher-card");
    if (old) old.remove();

    const card = document.createElement("div");
    card.className = "flow-launcher-card";

    const head = document.createElement("div");
    head.className = "flow-launcher-head";
    const titleEl = document.createElement("div");
    titleEl.className = "flow-launcher-title";
    titleEl.textContent = String(cardData.label || "Google Flow Music");
    const headRight = document.createElement("div");
    headRight.className = "flow-card-head-right";
    const badge = document.createElement("span");
    badge.className = "gen-track-badge";
    badge.textContent = "Free Daily Credits";
    headRight.appendChild(badge);
    if (dismissible) {
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "flow-card-close";
      closeBtn.setAttribute("aria-label", "Dismiss Flow Music card");
      closeBtn.title = "Dismiss";
      closeBtn.textContent = "×";
      closeBtn.addEventListener("click", clearLiveStudioCard);
      headRight.appendChild(closeBtn);
    }
    head.append(titleEl, headRight);
    card.appendChild(head);

    const note = document.createElement("p");
    note.className = "flow-launcher-note";
    note.textContent = errorText
      ? `${errorText} (Flow Music can't auto-fill prompts — copy below and paste inside.)`
      : promptText
        ? "Flow Music can't auto-fill prompts externally — tap Copy & Open Flow, then paste inside Flow Music."
        : "Tap below to open Google Flow Music.";
    card.appendChild(note);

    if (promptText) {
      const pre = document.createElement("div");
      pre.className = "flow-launcher-prompt";
      pre.textContent = promptText;
      card.appendChild(pre);
    }

    const actions = document.createElement("div");
    actions.className = "flow-launcher-actions";

    if (promptText) {
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "gen-card-btn";
      copyBtn.textContent = "Copy Prompt";
      const markCopied = () => {
        copyBtn.textContent = "Copied ✓";
        setTimeout(() => { copyBtn.textContent = "Copy Prompt"; }, 2200);
        toast("Prompt copied — paste it inside Google Flow Music.");
      };
      copyBtn.addEventListener("click", () => {
        const ok = copyTextReliable(promptText, {
          onAsyncDone: (asyncOk) => {
            if (asyncOk) markCopied();
            else toast("Tap and hold the prompt above to copy manually.", "warn");
          },
        });
        if (ok === true) {
          markCopied();
        } else if (ok === false) {
          toast("Tap and hold the prompt above to copy manually.", "warn");
        }
      });
      actions.appendChild(copyBtn);
    }

    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "gen-card-btn is-primary";
    openBtn.textContent = promptText ? "Copy & Open Flow ↗" : "Open Flow Music ↗";
    openBtn.addEventListener("click", () => {
      if (promptText) {
        const ok = copyTextReliable(promptText, {
          onAsyncDone: (asyncOk) => {
            if (asyncOk) toast("Prompt copied — paste it inside Google Flow Music!");
            else toast("Opening Flow Music — copy the prompt above if paste is empty.", "warn");
          },
        });
        if (ok === true) {
          toast("Prompt copied — paste it inside Google Flow Music!");
        } else if (ok === false) {
          toast("Opening Flow Music — copy the prompt above if paste is empty.", "warn");
        }
      }
      const win = window.open(url, "_blank", "noopener,noreferrer");
      if (!win) {
        toast("Popup blocked — allow popups or visit flowmusic.google manually.", "warn");
      }
    });
    actions.appendChild(openBtn);

    card.appendChild(actions);
    container.appendChild(card);
  }

  function appendAttachmentPills(container, attachments) {
    if (!container || !Array.isArray(attachments) || !attachments.length) return;
    const row = document.createElement("div");
    row.className = "msg-attachments";
    for (const att of attachments.slice(0, 5)) {
      if (!att || !att.name) continue;
      const pill = document.createElement("div");
      pill.className = "msg-att-pill";
      const thumbUrl = att.previewUrl || (att.id ? state.sentAttachmentPreviews.get(att.id) : "") || "";
      if (att.kind === "image" && thumbUrl) {
        const img = document.createElement("img");
        img.src = thumbUrl;
        img.alt = att.name;
        pill.appendChild(img);
      }
      const span = document.createElement("span");
      span.textContent = att.size ? `${att.name} (${formatFileSize(att.size)})` : att.name;
      pill.appendChild(span);
      pill.title = att.summary || att.name;
      row.appendChild(pill);
    }
    if (row.children.length) container.appendChild(row);
  }

  function renderAttachmentStrip() {
    if (!elAttachmentStrip) return;
    elAttachmentStrip.innerHTML = "";
    const items = state.pendingAttachments;
    if (!items.length && !state.uploadingAttachments) {
      elAttachmentStrip.hidden = true;
      return;
    }
    elAttachmentStrip.hidden = false;
    for (const att of items) {
      const chip = document.createElement("div");
      chip.className = `att-chip${att.uploading ? " is-uploading" : ""}`;
      if (att.kind === "image" && att.previewUrl) {
        const img = document.createElement("img");
        img.className = "att-chip-thumb";
        img.src = att.previewUrl;
        img.alt = att.name;
        chip.appendChild(img);
      } else {
        const badge = document.createElement("span");
        badge.className = "att-chip-badge";
        const ext = (att.name.split(".").pop() || att.kind || "FILE").slice(0, 4).toUpperCase();
        badge.textContent = ext;
        chip.appendChild(badge);
      }
      const meta = document.createElement("div");
      meta.className = "att-chip-meta";
      const nm = document.createElement("span");
      nm.className = "att-chip-name";
      nm.textContent = att.name;
      const sz = document.createElement("span");
      sz.className = "att-chip-size";
      sz.textContent = att.uploading ? "Uploading…" : formatFileSize(att.size);
      meta.appendChild(nm);
      meta.appendChild(sz);
      chip.appendChild(meta);

      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "att-chip-remove";
      rm.title = "Remove attachment";
      rm.setAttribute("aria-label", `Remove ${att.name}`);
      rm.textContent = "×";
      rm.addEventListener("click", () => removePendingAttachment(att.localId));
      chip.appendChild(rm);
      elAttachmentStrip.appendChild(chip);
    }
  }

  function removePendingAttachment(localId) {
    const idx = state.pendingAttachments.findIndex((a) => a.localId === localId);
    if (idx === -1) return;
    const [removed] = state.pendingAttachments.splice(idx, 1);
    if (removed?.id) {
      fetch(`/api/attachments/${encodeURIComponent(removed.id)}`, { method: "DELETE" }).catch(() => {});
    }
    if (removed?.previewUrl && (!removed.id || !state.sentAttachmentPreviews.has(removed.id))) {
      URL.revokeObjectURL(removed.previewUrl);
    }
    renderAttachmentStrip();
  }

  function clearPendingAttachments({ deleteRemote = true } = {}) {
    const old = state.pendingAttachments;
    state.pendingAttachments = [];
    for (const att of old) {
      if (deleteRemote && att?.id) {
        fetch(`/api/attachments/${encodeURIComponent(att.id)}`, { method: "DELETE" }).catch(() => {});
      }
      if (att?.previewUrl && deleteRemote) {
        URL.revokeObjectURL(att.previewUrl);
      }
    }
    renderAttachmentStrip();
  }

  async function uploadDraftFiles(fileList) {
    const files = Array.from(fileList || []).filter(Boolean);
    if (!files.length) return;
    if (state.pendingAttachments.length + files.length > 5) {
      toast("You can attach up to 5 files per message.", "warn");
      return;
    }
    const maxBytes = 8 * 1024 * 1024;
    for (const f of files) {
      if (f.size > maxBytes) {
        toast(`'${f.name}' exceeds the 8 MB per-file limit.`, "warn");
        return;
      }
      if (f.size <= 0) {
        toast(`'${f.name}' is empty.`, "warn");
        return;
      }
    }
    const placeholders = [];
    const form = new FormData();
    for (const f of files) {
      form.append("files", f, f.name);
      const isImg = (f.type || "").startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(f.name || "");
      const localId = `tmp-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const ph = {
        localId,
        id: "",
        name: f.name || "pasted-file",
        kind: isImg ? "image" : "text",
        media_type: f.type || "application/octet-stream",
        size: f.size,
        previewUrl: isImg ? URL.createObjectURL(f) : "",
        uploading: true,
      };
      placeholders.push(ph);
      state.pendingAttachments.push(ph);
    }
    state.uploadingAttachments += 1;
    if (elBtnAttach) elBtnAttach.disabled = true;
    renderAttachmentStrip();
    try {
      const res = await fetch("/api/attachments", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data?.ok || !Array.isArray(data.attachments)) {
        throw new Error(data?.error || `Upload failed (HTTP ${res.status}).`);
      }
      data.attachments.forEach((meta, i) => {
        const ph = placeholders[i];
        if (!ph) return;
        const idx = state.pendingAttachments.findIndex((a) => a.localId === ph.localId);
        if (idx === -1) {
          fetch(`/api/attachments/${encodeURIComponent(meta.id)}`, { method: "DELETE" }).catch(() => {});
          return;
        }
        state.pendingAttachments[idx] = {
          ...ph,
          ...meta,
          uploading: false,
        };
      });
    } catch (err) {
      for (const ph of placeholders) {
        const idx = state.pendingAttachments.findIndex((a) => a.localId === ph.localId);
        if (idx !== -1) state.pendingAttachments.splice(idx, 1);
        if (ph.previewUrl) URL.revokeObjectURL(ph.previewUrl);
      }
      toast(err?.message || "Could not upload attachment.", "warn");
      addActivity(`Attachment upload failed: ${err?.message || err}`, "evt-warn");
    } finally {
      state.uploadingAttachments = Math.max(0, state.uploadingAttachments - 1);
      if (elBtnAttach && !state.uploadingAttachments) elBtnAttach.disabled = false;
      renderAttachmentStrip();
    }
  }

  function appendUserMessage(text, source = "text", { persist = true, attachments = [] } = {}) {
    removeWelcome();
    const wrap = document.createElement("div");
    wrap.className = "msg-entry";
    const tag = source === "voice" ? "YOU · VOICE" : "YOU";
    wrap.innerHTML = `<div class="msg-header"><span class="msg-role-user">${tag}</span><span class="msg-time">${timeLabel()}</span></div><div class="msg-text"></div>`;
    wrap.querySelector(".msg-text").textContent = text;
    if (Array.isArray(attachments) && attachments.length) {
      appendAttachmentPills(wrap, attachments);
    }
    elTranscript.appendChild(wrap);
    scrollTranscript();
    if (persist) {
      const compactAtts = (Array.isArray(attachments) ? attachments : []).map((a) => ({
        name: String(a.name || "file"),
        kind: String(a.kind || "text"),
        media_type: String(a.media_type || ""),
        size: Number(a.size) || 0,
        summary: String(a.summary || ""),
      }));
      saveChatTurn("user", text, source, { attachments: compactAtts });
    }
  }

  function createAssistantNode() {
    removeWelcome();
    const wrap = document.createElement("div");
    wrap.className = "msg-entry";
    wrap.innerHTML = `<div class="msg-header"><span class="msg-role-assistant">JARVIS</span><span class="msg-time">${timeLabel()}</span></div><div class="msg-text"></div>`;
    elTranscript.appendChild(wrap);
    scrollTranscript();
    return wrap;
  }

  function appendSystemNote(text, { preserveWelcome = false } = {}) {
    if (!preserveWelcome) removeWelcome();
    const wrap = document.createElement("div");
    wrap.className = "msg-entry";
    wrap.innerHTML = `<div class="msg-header"><span class="msg-role-system">SYSTEM</span><span class="msg-time">${timeLabel()}</span></div><div class="msg-text"></div>`;
    wrap.querySelector(".msg-text").textContent = text;
    elTranscript.appendChild(wrap);
    scrollTranscript();
  }

  function clearPendingMedia() {
    window.JarvisMusic?.clearPending?.();
    window.JarvisVideo?.clearPending?.();
  }

  function resetSessionLocalState(noteText) {
    state.syncedToolIds.clear();
    state.activeReplyId = null;
    state.activeAssistantNode = null;
    state.activeTextEl = null;
    state.activeTextBuffer = "";
    state.activeSources = [];
    state.activeGenTrack = null;
    state.activeFlowCard = null;
    state.spokenLen = 0;
    state.cloudFirstChunkSent = false;
    state.turnInitiatedHere = false;
    state.awaitingQueueReply = false;
    state.replySpeechMuted = false;
    state.activeTools.clear();
    clearPendingAttachments({ deleteRemote: true });
    for (const url of state.sentAttachmentPreviews.values()) {
      if (typeof url === "string" && url.startsWith("blob:")) {
        URL.revokeObjectURL(url);
      }
    }
    state.sentAttachmentPreviews.clear();
    state.lastFlowPrompt = "";
    try { localStorage.removeItem("jarvis_last_flow_prompt"); } catch {}
    hideConfirmation();
    clearPendingMedia();
    stopSpeaking();
    wsSend({ type: "new_session" });
    elTranscript.innerHTML = "";
    clearChatHistory();
    clearLiveMedia();
    clearLiveStudioCard();
    if (elWelcome) elWelcome.hidden = false;
    appendSystemNote(noteText, { preserveWelcome: true });
  }

  function sendUserMessage(rawText, source = "text") {
    const raw = (rawText || "").trim();
    if (state.uploadingAttachments > 0) {
      toast("Waiting for file upload to finish…", "warn");
      return;
    }
    const readyAtts = state.pendingAttachments.filter((a) => a.id && !a.uploading);
    if (!raw && !readyAtts.length) return;
    const text = raw || "Please analyze the attached file(s).";

    // Handy slash commands (only when no attachments)
    if (!readyAtts.length) {
      if (text === "/clear") {
        resetSessionLocalState("Started a fresh session.");
        return;
      }
      if (text === "/help") {
        appendSystemNote(
          "Voice: click orb or press Space. Wake word: toggle WAKE. Files: click paperclip, drag & drop, or paste images. Interrupt: Esc. Slash commands: /clear, /help, /settings.",
        );
        return;
      }
      if (text === "/settings") {
        openSettings();
        return;
      }
    }

    stopSpeaking();
    unlockSpeechSynthesis();
    if (!state.wsConnected || !state.ws || state.ws.readyState !== WebSocket.OPEN) {
      if (readyAtts.length) {
        toast("Offline — please wait to reconnect before sending attached files.", "warn");
        return;
      }
      enqueueOfflinePrompt(text, source);
      appendSystemNote(`Queued while offline: ${text}`);
      toast("Offline — message queued and will send when reconnected.", "warn");
      addActivity("Queued message while offline", "evt-warn");
      return;
    }
    for (const a of readyAtts) {
      if (a.kind === "image" && a.previewUrl && a.id) {
        const oldUrl = state.sentAttachmentPreviews.get(a.id);
        if (oldUrl && oldUrl !== a.previewUrl && oldUrl.startsWith("blob:")) {
          URL.revokeObjectURL(oldUrl);
        }
        state.sentAttachmentPreviews.set(a.id, a.previewUrl);
      }
    }
    const attachmentIds = readyAtts.map((a) => a.id);
    const payload = attachmentIds.length
      ? { type: "message", text, source, attachment_ids: attachmentIds }
      : { type: "message", text, source };
    const sent = Boolean(wsSend(payload));
    state.turnInitiatedHere = sent;
    if (sent && readyAtts.length) {
      clearPendingAttachments({ deleteRemote: false });
    }
  }

  // ------------------------------------------------------------------
  // Telemetry & Side Panels
  // ------------------------------------------------------------------
  function setGauge(arcId, valId, pct) {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const arc = $(arcId);
    const val = $(valId);
    arc.style.strokeDashoffset = String(CIRCUMFERENCE * (1 - clamped / 100));
    arc.classList.toggle("warn", clamped >= 75 && clamped < 90);
    arc.classList.toggle("crit", clamped >= 90);
    val.textContent = String(Math.round(clamped));
  }

  function applyTelemetry(payload) {
    if (!payload) return;
    const sys = payload.system;
    if (sys) {
      $("host-badge").textContent = (sys.hostname || "HOST").toUpperCase();
      setGauge("gauge-cpu", "val-cpu", sys.cpu_percent);
      setGauge("gauge-mem", "val-mem", sys.memory_percent);
      setGauge("gauge-disk", "val-disk", sys.disk_percent);
      $("mini-cpu").textContent = `${Math.round(sys.cpu_percent || 0)}%`;
      $("mini-mem").textContent = `${Math.round(sys.memory_percent || 0)}%`;
      $("mini-disk").textContent = `${Math.round(sys.disk_percent || 0)}%`;
      const setBar = (id, pct) => {
        const el = $(id);
        if (!el) return;
        const c = Math.max(0, Math.min(100, Number(pct) || 0));
        el.style.width = `${c.toFixed(1)}%`;
        el.classList.toggle("warn", c >= 75 && c < 90);
        el.classList.toggle("crit", c >= 90);
      };
      setBar("bar-cpu", sys.cpu_percent);
      setBar("bar-mem", sys.memory_percent);
      setBar("bar-disk", sys.disk_percent);
      $("spec-os").textContent = (sys.os || "--").replace(/^Linux\s+/, "Linux ");
      $("spec-uptime").textContent = formatUptime(sys.uptime_seconds || 0);
      $("spec-ram").textContent = `${sys.memory_used_gb}/${sys.memory_total_gb}G`;
      $("spec-procs").textContent = String(sys.process_count ?? "--");
      $("spec-load").textContent = Array.isArray(sys.load_avg) && sys.load_avg.length ? String(sys.load_avg[0]) : "--";
    }
    if (Array.isArray(payload.timers)) {
      state.timers = payload.timers;
      renderTimers();
    }
    if (Array.isArray(payload.tasks)) {
      state.tasks = payload.tasks;
      renderTasks();
    }
  }

  function updateDrawerBadges() {
    const sysCount = state.timers.length + state.reminders.filter((r) => !r.completed).length;
    const sysBadge = $("badge-systems");
    if (sysBadge) {
      sysBadge.textContent = String(sysCount);
      sysBadge.hidden = sysCount === 0;
    }
    const arcCount = state.tasks.length + state.memories.length + state.notes.length;
    const arcBadge = $("badge-console");
    if (arcBadge) {
      arcBadge.textContent = String(arcCount);
      arcBadge.hidden = arcCount === 0;
    }
  }

  let lastTimerIdsKey = "";
  let lastTimerBadgeCount = 0;
  const timerRowRefs = new Map();

  function renderTimers() {
    const timers = state.timers;
    if (!timers.length) {
      if (lastTimerIdsKey !== "") {
        lastTimerIdsKey = "";
        timerRowRefs.clear();
        elTimersList.innerHTML = '<p class="empty-hint">No active timers</p>';
        elFloatingTimer.hidden = true;
      }
      if (lastTimerBadgeCount !== 0) {
        lastTimerBadgeCount = 0;
        updateDrawerBadges();
      }
      return;
    }
    const nowMs = Date.now();
    const soonest = timers[0];
    if (soonest) {
      const floatText = `⏱ ${soonest.label} · ${formatDuration(Math.max(0, (soonest.ends_at_ms - nowMs) / 1000))}`;
      if (elFloatingTimer.hidden) elFloatingTimer.hidden = false;
      if (elFloatingTimer.textContent !== floatText) elFloatingTimer.textContent = floatText;
    }
    if (timers.length !== lastTimerBadgeCount) {
      lastTimerBadgeCount = timers.length;
      updateDrawerBadges();
    }
    const idsKey = timers.map((t) => `${t.id}:${t.label}:${t.duration_seconds}:${t.ends_at_ms}`).join("|");
    if (idsKey !== lastTimerIdsKey) {
      lastTimerIdsKey = idsKey;
      timerRowRefs.clear();
      elTimersList.innerHTML = "";
      for (const t of timers) {
        const rem = Math.max(0, (t.ends_at_ms - nowMs) / 1000);
        const pct = t.duration_seconds > 0 ? Math.max(0, Math.min(100, (rem / t.duration_seconds) * 100)) : 0;
        const row = document.createElement("div");
        row.className = "data-row";
        row.innerHTML = `
          <div class="data-row-top">
            <span class="data-row-text">${escapeHtml(t.label)}</span>
            <span class="timer-remaining">${formatDuration(rem)}</span>
            <button class="row-btn danger" type="button" title="Cancel timer">×</button>
          </div>
          <div class="timer-bar"><div class="timer-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
        `;
        row.querySelector("button").addEventListener("click", () => {
          if (!wsSend({ type: "delete_timer", id: t.id })) {
            restFallback(`/api/timers/${encodeURIComponent(t.id)}`, { method: "DELETE" }, "cancel timer");
          }
        });
        timerRowRefs.set(t.id, {
          remEl: row.querySelector(".timer-remaining"),
          fillEl: row.querySelector(".timer-bar-fill"),
        });
        elTimersList.appendChild(row);
      }
      return;
    }
    for (const t of timers) {
      const refs = timerRowRefs.get(t.id);
      if (!refs) continue;
      const rem = Math.max(0, (t.ends_at_ms - nowMs) / 1000);
      const nextText = formatDuration(rem);
      if (refs.remEl && refs.remEl.textContent !== nextText) refs.remEl.textContent = nextText;
      if (refs.fillEl) {
        const pct = t.duration_seconds > 0 ? Math.max(0, Math.min(100, (rem / t.duration_seconds) * 100)) : 0;
        refs.fillEl.style.width = `${pct.toFixed(1)}%`;
      }
    }
  }

  function renderReminders() {
    const active = state.reminders.filter((r) => !r.completed);
    $("count-reminders").textContent = String(active.length);
    if (!state.reminders.length) {
      elRemindersList.innerHTML = '<p class="empty-hint">All clear — no pending reminders</p>';
      return;
    }
    elRemindersList.innerHTML = "";
    for (const r of state.reminders) {
      const row = document.createElement("div");
      row.className = `data-row ${r.completed ? "completed" : ""}`;
      const dueMs = r.due_at ? Date.parse(r.due_at) : NaN;
      const dueStr = !r.due_at
        ? "No due time"
        : Number.isNaN(dueMs)
          ? String(r.due_at)
          : new Date(dueMs).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      row.innerHTML = `
        <div class="data-row-top">
          <span class="data-row-text">${escapeHtml(r.text)}</span>
          <div class="row-actions">
            ${r.completed ? "" : '<button class="row-btn ok" type="button" title="Complete">✓</button>'}
            <button class="row-btn danger" type="button" title="Delete">×</button>
          </div>
        </div>
        <div class="data-row-meta"><span>${escapeHtml(dueStr)}</span></div>
      `;
      const okBtn = row.querySelector(".ok");
      if (okBtn) {
        okBtn.addEventListener("click", () => {
          if (window.JarvisCloud?.isSignedIn?.()) {
            window.JarvisCloud.completeReminder(r.id).catch((err) => toast(err.message, "warn"));
            return;
          }
          if (!wsSend({ type: "complete_reminder", id: r.id })) {
            restFallback(`/api/reminders/${encodeURIComponent(r.id)}/complete`, { method: "POST" }, "complete reminder");
          }
        });
      }
      row.querySelector(".danger").addEventListener("click", () => {
        if (window.JarvisCloud?.isSignedIn?.()) {
          window.JarvisCloud.deleteReminder(r.id).catch((err) => toast(err.message, "warn"));
          return;
        }
        if (!wsSend({ type: "delete_reminder", id: r.id })) {
          restFallback(`/api/reminders/${encodeURIComponent(r.id)}`, { method: "DELETE" }, "delete reminder");
        }
      });
      elRemindersList.appendChild(row);
    }
  }

  function renderTasks() {
    $("count-tasks").textContent = String(state.tasks.length);
    if (!state.tasks.length) {
      elTasksList.innerHTML = '<p class="empty-hint">AgentScope tasks appear here during multi-step work.</p>';
      return;
    }
    elTasksList.innerHTML = "";
    for (const task of state.tasks) {
      const row = document.createElement("div");
      row.className = `data-row ${task.state === "completed" ? "completed" : ""}`;
      row.innerHTML = `
        <div class="data-row-top">
          <span class="data-row-text">${escapeHtml(task.subject)}</span>
          <span class="task-state ${escapeHtml(task.state)}">${escapeHtml(String(task.state).replace("_", " "))}</span>
        </div>
        ${task.description ? `<div class="data-row-meta"><span>${escapeHtml(task.description.slice(0, 120))}</span></div>` : ""}
      `;
      elTasksList.appendChild(row);
    }
  }

  function renderMemories() {
    $("count-memory").textContent = String(state.memories.length);
    if (!state.memories.length) {
      elMemoryList.innerHTML = '<p class="empty-hint">Nothing stored yet. Tell Jarvis “Remember…”</p>';
      return;
    }
    elMemoryList.innerHTML = "";
    for (const m of state.memories) {
      const row = document.createElement("div");
      row.className = "data-row";
      row.innerHTML = `
        <div class="data-row-top">
          <span class="data-row-text">${escapeHtml(m.fact)}</span>
          <button class="row-btn danger" type="button" title="Forget">×</button>
        </div>
        <div class="data-row-meta"><span>${escapeHtml((m.category || "general").toUpperCase())}</span></div>
      `;
      row.querySelector("button").addEventListener("click", () => {
        if (window.JarvisCloud?.isSignedIn?.()) {
          window.JarvisCloud.deleteMemory(m.id).catch((err) => toast(err.message, "warn"));
          return;
        }
        if (!wsSend({ type: "delete_memory", id: m.id })) {
          restFallback(`/api/memory/${encodeURIComponent(m.id)}`, { method: "DELETE" }, "delete memory");
        }
      });
      elMemoryList.appendChild(row);
    }
  }

  function renderNotes() {
    $("count-notes").textContent = String(state.notes.length);
    if (!state.notes.length) {
      elNotesList.innerHTML = '<p class="empty-hint">No notes saved yet.</p>';
      return;
    }
    elNotesList.innerHTML = "";
    for (const n of state.notes) {
      const row = document.createElement("div");
      row.className = "data-row";
      row.innerHTML = `
        <div class="data-row-top">
          <span class="data-row-text">${escapeHtml(n.content)}</span>
          <button class="row-btn danger" type="button" title="Delete">×</button>
        </div>
        <div class="data-row-meta"><span>${escapeHtml(n.title || "Note")}</span></div>
      `;
      row.querySelector("button").addEventListener("click", () => {
        if (window.JarvisCloud?.isSignedIn?.()) {
          window.JarvisCloud.deleteNote(n.id).catch((err) => toast(err.message, "warn"));
          return;
        }
        if (!wsSend({ type: "delete_note", id: n.id })) {
          restFallback(`/api/notes/${encodeURIComponent(n.id)}`, { method: "DELETE" }, "delete note");
        }
      });
      elNotesList.appendChild(row);
    }
  }

  function renderAllLists() {
    renderTimers();
    renderReminders();
    renderTasks();
    renderMemories();
    renderNotes();
    updateDrawerBadges();
  }

  const GUARDED_CONFIG_FIELDS = new Set([
    "cfg-provider",
    "cfg-model",
    "cfg-openai-base",
    "cfg-ollama-host",
    "cfg-wake-word",
    "cfg-user-name",
    "cfg-user-city",
  ]);
  const dirtyConfigFields = new Set();
  for (const id of GUARDED_CONFIG_FIELDS) {
    const el = $(id);
    if (!el) continue;
    const markDirty = () => dirtyConfigFields.add(id);
    el.addEventListener("input", markDirty);
    el.addEventListener("change", markDirty);
  }
  function setConfigFieldIfClean(id, value) {
    const el = $(id);
    if (!el) return;
    if (document.activeElement === el || dirtyConfigFields.has(id)) return;
    el.value = value;
  }

  function applyConfigUI(cfg) {
    if (!cfg) return;
    state.config = cfg;
    if (cfg.mode === "llm" && cfg.active_provider) {
      elModeLabel.textContent = `${cfg.active_provider.toUpperCase()}`;
    } else {
      elModeLabel.textContent = "LOCAL";
    }
    elPermSelect.value = cfg.permission_mode || "default";
    state.wakeWord = (cfg.wake_word || "jarvis").toLowerCase();
    $("spec-voice").textContent = (cfg.active_tts_backend || "browser").toUpperCase();
    syncVoiceButtons();

    // Sync settings fields without clobbering focused or unsaved edits
    setConfigFieldIfClean("cfg-provider", cfg.provider || "auto");
    setConfigFieldIfClean("cfg-model", cfg.model || "");
    setConfigFieldIfClean("cfg-openai-base", cfg.openai_base_url || "");
    const ollamaHost = cfg.ollama_host || "";
    setConfigFieldIfClean("cfg-ollama-host", ollamaHost.replace(/\/$/, "") === "http://127.0.0.1:11434" ? "" : ollamaHost);
    state.ttsBackendOverride = "";
    $("cfg-tts").value = cfg.tts_provider === "elevenlabs" ? "auto" : (cfg.tts_provider || "auto");
    if ($("cfg-lyria-model")) {
      const savedLyria = localStorage.getItem("jarvis_lyria_model");
      const validLyria = ["lyria-4", "lyria-3.5", "lyria-3-clip-preview"];
      const picked = (!state.configLoadedOnce && cfg.lyria_model === "lyria-4" && savedLyria && validLyria.includes(savedLyria))
        ? savedLyria
        : (validLyria.includes(cfg.lyria_model) ? cfg.lyria_model : "lyria-4");
      $("cfg-lyria-model").value = picked;
    }
    if ($("cfg-remember-keys")) {
      $("cfg-remember-keys").checked = state.rememberKeys;
    }
    if (state.configLoadedOnce || !localStorage.getItem("jarvis_ui_mode")) {
      if (cfg.ui_mode === "anime" || cfg.ui_mode === "jarvis") {
        state.uiMode = cfg.ui_mode;
        localStorage.setItem("jarvis_ui_mode", cfg.ui_mode);
      }
    }
    if (state.configLoadedOnce || !localStorage.getItem("jarvis_voice_language")) {
      if (cfg.voice_language) {
        state.voiceLanguage = cfg.voice_language;
        localStorage.setItem("jarvis_voice_language", cfg.voice_language);
      }
    }
    if (state.configLoadedOnce || !localStorage.getItem("jarvis_voice_preset")) {
      if (cfg.voice_preset) {
        state.voicePreset = cfg.voice_preset;
        localStorage.setItem("jarvis_voice_preset", cfg.voice_preset);
      }
    }
    if (state.configLoadedOnce || localStorage.getItem("jarvis_cloud_tts_voice") === null) {
      state.cloudTtsVoice = cfg.cloud_tts_voice || "";
      localStorage.setItem("jarvis_cloud_tts_voice", state.cloudTtsVoice);
    }
    if ($("cfg-voice-language")) $("cfg-voice-language").value = state.voiceLanguage || "auto";
    if ($("cfg-voice-preset")) $("cfg-voice-preset").value = state.voicePreset || "jarvis";
    state.configLoadedOnce = true;
    updateThemeToggleButton();
    populateCloudVoices();
    loadVoices();
    const localPrefUpdates = pushLocalPrefsIfFreshServer(cfg);
    syncSavedDeviceKeysIfMissing(cfg, localPrefUpdates);
    const elVoiceLang = $("cfg-voice-language");
    const elVoicePreset = $("cfg-voice-preset");
    if (elVoiceLang) elVoiceLang.value = state.voiceLanguage || "auto";
    if (elVoicePreset) elVoicePreset.value = state.voicePreset || "jarvis";
    syncRecognitionLanguage();
    loadVoices();
    setConfigFieldIfClean("cfg-wake-word", cfg.wake_word || "jarvis");
    setConfigFieldIfClean("cfg-user-name", cfg.user_name || "Sir");
    const activeCity = cfg.user_city || "Bengaluru";
    setConfigFieldIfClean("cfg-user-city", activeCity);
    document.querySelectorAll(".prompt-chip").forEach((chip) => {
      if (/^Weather\b/i.test(chip.dataset.prompt || "")) {
        chip.dataset.prompt = `Weather in ${activeCity}`;
      }
    });
    updateKeyStatusHints(cfg);
    syncModelPlaceholder();
  }

  function syncModelPlaceholder() {
    const provider = $("cfg-provider").value;
    const defaults = state.config.default_models || {
      openai: "gpt-4o-mini",
      anthropic: "claude-sonnet-4-5",
      gemini: "gemini-3.5-flash-lite",
      dashscope: "qwen-plus",
      deepseek: "deepseek-chat",
      ollama: "qwen2.5:7b",
    };
    const modelInput = $("cfg-model");
    if (defaults[provider]) {
      modelInput.placeholder = `Default: ${defaults[provider]}`;
    } else {
      modelInput.placeholder = "Leave blank for provider default";
    }
  }

  // ------------------------------------------------------------------
  // Slide-over Drawer Manager
  // ------------------------------------------------------------------
  function closeAllDrawers() {
    const wasOpen = !elDrawerBackdrop.hidden;
    elSystemsDrawer.hidden = true;
    elConsoleDrawer.hidden = true;
    elSettingsDrawer.hidden = true;
    elDrawerBackdrop.hidden = true;
    $("btn-drawer-systems").setAttribute("aria-expanded", "false");
    $("btn-drawer-console").setAttribute("aria-expanded", "false");
    $("btn-settings").setAttribute("aria-expanded", "false");
    if (wasOpen && state.lastFocusedBeforeDrawer && typeof state.lastFocusedBeforeDrawer.focus === "function") {
      try {
        state.lastFocusedBeforeDrawer.focus();
      } catch {
        // ignore detached element
      }
    }
    state.lastFocusedBeforeDrawer = null;
  }

  function openDrawer(kind) {
    const prevFocus = elDrawerBackdrop.hidden ? document.activeElement : state.lastFocusedBeforeDrawer;
    elSystemsDrawer.hidden = true;
    elConsoleDrawer.hidden = true;
    elSettingsDrawer.hidden = true;
    $("btn-drawer-systems").setAttribute("aria-expanded", "false");
    $("btn-drawer-console").setAttribute("aria-expanded", "false");
    $("btn-settings").setAttribute("aria-expanded", "false");
    state.lastFocusedBeforeDrawer = prevFocus;
    elDrawerBackdrop.hidden = false;
    if (kind === "systems") {
      elSystemsDrawer.hidden = false;
      $("btn-drawer-systems").setAttribute("aria-expanded", "true");
      $("btn-close-systems")?.focus();
    } else if (kind === "console") {
      elConsoleDrawer.hidden = false;
      $("btn-drawer-console").setAttribute("aria-expanded", "true");
      $("btn-close-console")?.focus();
    } else if (kind === "settings") {
      elSettingsDrawer.hidden = false;
      $("btn-settings").setAttribute("aria-expanded", "true");
      elCfgFeedback.textContent = "";
      $("cfg-api-key").value = "";
      if ($("cfg-tavily-key")) $("cfg-tavily-key").value = "";
      syncLinkedButtons();
      window.JarvisMusic?.updateSettingsUI?.();
      $("btn-close-settings")?.focus();
    }
  }

  function openSettings() {
    openDrawer("settings");
  }

  function closeSettings() {
    closeAllDrawers();
  }

  // ------------------------------------------------------------------
  // Wire Event Listeners
  // ------------------------------------------------------------------
  elOrbTrigger.addEventListener("click", toggleMic);
  elBtnMic.addEventListener("click", toggleMic);
  elBtnWake.addEventListener("click", toggleWakeWord);

  $("btn-drawer-systems").addEventListener("click", () => openDrawer("systems"));
  $("btn-close-systems").addEventListener("click", closeAllDrawers);
  $("btn-drawer-console").addEventListener("click", () => openDrawer("console"));
  $("btn-close-console").addEventListener("click", closeAllDrawers);
  elFloatingTimer.addEventListener("click", () => openDrawer("systems"));
  elDrawerBackdrop.addEventListener("click", closeAllDrawers);

  elBtnTts.addEventListener("click", () => {
    state.ttsEnabled = !state.ttsEnabled;
    if (!state.ttsEnabled) stopSpeaking();
    syncVoiceButtons();
  });

  elBtnInterrupt.addEventListener("click", () => {
    clearPendingMedia();
    stopSpeaking();
    wsSend({ type: "interrupt" });
  });

  elPermSelect.addEventListener("change", () => {
    wsSend({ type: "set_permission_mode", mode: elPermSelect.value });
  });

  $("btn-new-session").addEventListener("click", () => {
    resetSessionLocalState("New session initialized.");
  });

  $("btn-settings").addEventListener("click", openSettings);
  $("btn-close-settings").addEventListener("click", closeSettings);

  $("btn-confirm-approve").addEventListener("click", () => submitConfirmation(true, false));
  $("btn-confirm-always").addEventListener("click", () => submitConfirmation(true, true));
  $("btn-confirm-deny").addEventListener("click", () => submitConfirmation(false, false));

  $("form-chat").addEventListener("submit", (e) => {
    e.preventDefault();
    unlockSpeechSynthesis();
    const val = elInputCmd.value.trim();
    if (!val && !state.pendingAttachments.length) return;
    if (state.uploadingAttachments > 0) {
      toast("Waiting for file upload to finish…", "warn");
      return;
    }
    elInputCmd.value = "";
    sendUserMessage(val, "text");
  });

  if (elBtnAttach && elInputFileAttach) {
    elBtnAttach.addEventListener("click", () => {
      elInputFileAttach.value = "";
      elInputFileAttach.click();
    });
    elInputFileAttach.addEventListener("change", () => {
      if (elInputFileAttach.files?.length) {
        uploadDraftFiles(elInputFileAttach.files);
      }
      elInputFileAttach.value = "";
    });
  }

  document.addEventListener("paste", (e) => {
    const target = e.target;
    const isOtherInput = target && target !== elInputCmd && (
      target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable
    );
    if (isOtherInput && !elDrawerBackdrop?.hidden) return;
    const files = Array.from(e.clipboardData?.items || [])
      .filter((item) => item.kind === "file")
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (files.length) {
      const hasPlainText = Boolean(e.clipboardData?.getData?.("text/plain"));
      if (!hasPlainText) e.preventDefault();
      uploadDraftFiles(files);
    }
  });

  let dragDepth = 0;
  const resetDropOverlay = () => {
    dragDepth = 0;
    if (elDropOverlay) elDropOverlay.hidden = true;
  };
  const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes("Files");
  document.addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth += 1;
    if (elDropOverlay) elDropOverlay.hidden = false;
  });
  document.addEventListener("dragover", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
  });
  document.addEventListener("dragleave", (e) => {
    if (!hasFiles(e)) return;
    if (!e.relatedTarget) {
      resetDropOverlay();
      return;
    }
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0 && elDropOverlay) elDropOverlay.hidden = true;
  });
  document.addEventListener("dragend", resetDropOverlay);
  window.addEventListener("blur", resetDropOverlay);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && dragDepth > 0) resetDropOverlay();
  });
  document.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    resetDropOverlay();
    if (e.dataTransfer?.files?.length) {
      uploadDraftFiles(e.dataTransfer.files);
    }
  });

  document.addEventListener("click", (e) => {
    const chip = e.target.closest(".prompt-chip");
    if (chip && chip.dataset.prompt) {
      unlockSpeechSynthesis();
      sendUserMessage(chip.dataset.prompt, "text");
    }
  });

  // Quick timers
  $("btn-timer-1m").addEventListener("click", () => {
    playChime("wake");
    if (!wsSend({ type: "create_timer", seconds: 60, label: "1m Timer" })) {
      restFallback("/api/timers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seconds: 60, label: "1m Timer" }),
      }, "start timer");
    }
  });
  $("btn-timer-5m").addEventListener("click", () => {
    playChime("wake");
    if (!wsSend({ type: "create_timer", seconds: 300, label: "5m Timer" })) {
      restFallback("/api/timers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seconds: 300, label: "5m Timer" }),
      }, "start timer");
    }
  });

  // Forms for reminders, memory, notes
  $("form-reminder").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("input-reminder-text").value.trim();
    const due = $("input-reminder-due").value.trim();
    if (!text) return;
    $("input-reminder-text").value = "";
    $("input-reminder-due").value = "";
    if (window.JarvisCloud?.isSignedIn?.()) {
      try {
        await window.JarvisCloud.addReminder(text, due);
      } catch (err) {
        toast(err.message, "warn");
      }
      return;
    }
    if (!wsSend({ type: "create_reminder", text, due })) {
      restFallback("/api/reminders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, due }),
      }, "add reminder");
    }
  });

  $("form-memory").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fact = $("input-memory-fact").value.trim();
    if (!fact) return;
    $("input-memory-fact").value = "";
    if (window.JarvisCloud?.isSignedIn?.()) {
      try {
        await window.JarvisCloud.addMemory(fact, "fact");
      } catch (err) {
        toast(err.message, "warn");
      }
      return;
    }
    if (!wsSend({ type: "create_memory", fact, category: "fact" })) {
      restFallback("/api/memory", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fact, category: "fact" }),
      }, "save memory");
    }
  });

  $("form-note").addEventListener("submit", async (e) => {
    e.preventDefault();
    const content = $("input-note-content").value.trim();
    if (!content) return;
    $("input-note-content").value = "";
    const title = content.slice(0, 32);
    if (window.JarvisCloud?.isSignedIn?.()) {
      try {
        await window.JarvisCloud.addNote(title, content);
      } catch (err) {
        toast(err.message, "warn");
      }
      return;
    }
    if (!wsSend({ type: "create_note", title, content })) {
      restFallback("/api/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, content }),
      }, "save note");
    }
  });

  // Right-rail tabs
  const tabs = document.querySelectorAll(".tab-btn");
  tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      tabs.forEach((t) => {
        t.classList.remove("is-active");
        t.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-pane").forEach((p) => {
        p.classList.remove("is-active");
        p.hidden = true;
      });
      btn.classList.add("is-active");
      btn.setAttribute("aria-selected", "true");
      const target = $(btn.getAttribute("aria-controls"));
      if (target) {
        target.classList.add("is-active");
        target.hidden = false;
      }
    });
  });

  // Settings form
  const syncRangePct = (el) => {
    if (!el) return;
    const min = Number(el.min || 0);
    const max = Number(el.max || 100);
    const pct = max > min ? ((Number(el.value) - min) / (max - min)) * 100 : 0;
    el.style.setProperty("--pct", `${Math.max(0, Math.min(100, pct)).toFixed(1)}%`);
  };
  const elSpeechRate = $("cfg-speech-rate");
  const elSpeechPitch = $("cfg-speech-pitch");
  elSpeechRate.value = String(state.speechRate);
  syncRangePct(elSpeechRate);
  $("val-speech-rate").textContent = `${state.speechRate.toFixed(2)}x`;
  elSpeechPitch.value = String(state.speechPitch);
  syncRangePct(elSpeechPitch);
  $("val-speech-pitch").textContent = state.speechPitch.toFixed(2);

  elSpeechRate.addEventListener("input", (e) => {
    state.speechRate = Number(e.target.value);
    syncRangePct(e.target);
    $("val-speech-rate").textContent = `${state.speechRate.toFixed(2)}x`;
    localStorage.setItem("jarvis_speech_rate", String(state.speechRate));
  });
  elSpeechPitch.addEventListener("input", (e) => {
    state.speechPitch = Number(e.target.value);
    syncRangePct(e.target);
    $("val-speech-pitch").textContent = state.speechPitch.toFixed(2);
    localStorage.setItem("jarvis_speech_pitch", String(state.speechPitch));
  });
  $("cfg-browser-voice").addEventListener("change", (e) => {
    state.selectedVoiceName = e.target.value;
    localStorage.setItem("jarvis_voice_name", state.selectedVoiceName);
  });
  function syncVoicePrefToServer(updates) {
    if (!sendConfigUpdate(updates, { kind: "prefs" }, { silentOffline: true })) {
      restFallback("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updates),
      }, "save voice setting");
    }
  }
  $("cfg-voice-language")?.addEventListener("change", (e) => {
    state.voiceLanguage = e.target.value || "auto";
    state.selectedVoiceName = "";
    localStorage.setItem("jarvis_voice_language", state.voiceLanguage);
    localStorage.setItem("jarvis_voice_name", "");
    const lowLang = state.voiceLanguage.toLowerCase();
    if (state.uiMode === "anime" && lowLang.startsWith("ja")) {
      localStorage.setItem("jarvis_anime_lang", state.voiceLanguage);
    } else if (state.uiMode !== "anime" && lowLang !== "auto" && !lowLang.startsWith("ja")) {
      localStorage.setItem("jarvis_jarvis_lang", state.voiceLanguage);
    }
    syncRecognitionLanguage();
    if (state.hudState === "idle" && state.wakeWordEnabled) {
      setHudState("idle", idleWakeHint());
    }
    populateCloudVoices();
    loadVoices();
    syncVoicePrefToServer({ voice_language: state.voiceLanguage });
  });
  $("cfg-voice-preset")?.addEventListener("change", (e) => {
    state.voicePreset = e.target.value || "jarvis";
    state.selectedVoiceName = "";
    state.cloudTtsVoice = "";
    localStorage.setItem("jarvis_voice_preset", state.voicePreset);
    localStorage.setItem("jarvis_voice_name", "");
    localStorage.setItem("jarvis_cloud_tts_voice", "");
    if (state.voicePreset.startsWith("anime_")) {
      localStorage.setItem("jarvis_anime_preset", state.voicePreset);
    } else {
      localStorage.setItem("jarvis_jarvis_preset", state.voicePreset);
    }
    const preset = VOICE_PRESET_DEFAULTS[state.voicePreset];
    if (preset) {
      state.speechRate = preset.rate;
      state.speechPitch = preset.pitch;
      elSpeechRate.value = String(preset.rate);
      elSpeechPitch.value = String(preset.pitch);
      syncRangePct(elSpeechRate);
      syncRangePct(elSpeechPitch);
      $("val-speech-rate").textContent = `${preset.rate.toFixed(2)}x`;
      $("val-speech-pitch").textContent = preset.pitch.toFixed(2);
      localStorage.setItem("jarvis_speech_rate", String(preset.rate));
      localStorage.setItem("jarvis_speech_pitch", String(preset.pitch));
    }
    populateCloudVoices();
    loadVoices();
    syncVoicePrefToServer({ voice_preset: state.voicePreset, cloud_tts_voice: "" });
  });
  $("cfg-tts")?.addEventListener("change", (e) => {
    state.ttsBackendOverride = e.target.value || "auto";
    state.cloudTtsVoice = "";
    localStorage.setItem("jarvis_cloud_tts_voice", "");
    populateCloudVoices();
    loadVoices();
    syncVoicePrefToServer({ tts_provider: state.ttsBackendOverride, cloud_tts_voice: "" });
  });
  $("cfg-cloud-voice")?.addEventListener("change", (e) => {
    state.cloudTtsVoice = (e.target.value || "").trim();
    localStorage.setItem("jarvis_cloud_tts_voice", state.cloudTtsVoice);
    syncVoicePrefToServer({ cloud_tts_voice: state.cloudTtsVoice });
  });
  $("cfg-lyria-model")?.addEventListener("change", (e) => {
    const val = (e.target.value || "lyria-4").trim();
    localStorage.setItem("jarvis_lyria_model", val);
    syncVoicePrefToServer({ lyria_model: val });
  });
  $("btn-open-flow-music")?.addEventListener("click", (e) => {
    const savedPrompt = String(state.lastFlowPrompt || "").trim();
    if (!savedPrompt) return;
    e.preventDefault();
    const ok = copyTextReliable(savedPrompt, {
      onAsyncDone: (asyncOk) => {
        if (asyncOk) toast("Last prompt copied — paste it inside Google Flow Music!");
        else toast("Opening Flow Music — copy your prompt from the card if paste is empty.", "warn");
      },
    });
    if (ok === true) {
      toast("Last prompt copied — paste it inside Google Flow Music!");
    } else if (ok === false) {
      toast("Opening Flow Music — copy your prompt from the card if paste is empty.", "warn");
    }
    const win = window.open("https://flowmusic.google/", "_blank", "noopener,noreferrer");
    if (!win) {
      toast("Popup blocked — allow popups or tap 'Open in Flow Music' on the card.", "warn");
    }
  });
  window.addEventListener("jarvis-remix-track", (e) => {
    const tr = e?.detail?.track;
    if (tr && typeof tr === "object" && tr.id && tr.can_edit && !tr.local_only && typeof enterStudioEditMode === "function") {
      openDrawer("systems");
      enterStudioEditMode(tr);
      toast(`Editing "${String(tr.title || "track").slice(0, 40)}" in Studio Library.`);
      return;
    }
    const title = String(tr?.title || "my last song").trim();
    if (!elInputCmd) return;
    closeAllDrawers();
    elInputCmd.value = `Edit "${title}": `;
    elInputCmd.focus();
    elInputCmd.setSelectionRange(elInputCmd.value.length, elInputCmd.value.length);
    toast("Describe your remix or edit (e.g., 'switch lead synth to electric guitar').");
  });
  $("btn-test-voice").addEventListener("click", () => {
    unlockSpeechSynthesis();
    const phrase = VOICE_TEST_PHRASES[state.voiceLanguage]
      || (state.voicePreset.startsWith("anime_")
        ? `Hey ${state.config.user_name || "there"}! All systems are glowing and ready to go!`
        : `Good day, ${state.config.user_name || "Sir"}. All core systems are online and awaiting your command.`);
    const selectedBackend = $("cfg-tts")?.value || state.ttsBackendOverride || state.config.tts_provider || "auto";
    const selectedVoice = ($("cfg-cloud-voice")?.value || state.cloudTtsVoice || "").trim();
    state.pendingVoicePreview = {
      backend: selectedBackend,
      voiceId: selectedVoice,
      bypassTtsMute: true,
    };
    speakText(phrase, { suppressFinishSideEffects: true });
  });
  $("cfg-provider").addEventListener("change", () => {
    $("cfg-model").value = "";
    dirtyConfigFields.add("cfg-model");
    syncModelPlaceholder();
  });
  $("cfg-auto-listen").addEventListener("change", (e) => {
    state.autoListenAfterSpeak = e.target.checked;
  });
  $("cfg-remember-keys")?.addEventListener("change", (e) => {
    state.rememberKeys = Boolean(e.target.checked);
    try {
      localStorage.setItem("jarvis_remember_keys", state.rememberKeys ? "true" : "false");
    } catch {
      // ignore storage errors
    }
    if (!state.rememberKeys) {
      clearSavedDeviceKeys();
      toast("Cleared saved device keys — keys will no longer be stored on this device.");
    } else {
      toast("Device key memory enabled — newly applied keys will be remembered on this device.");
    }
    updateKeyStatusHints(state.config);
  });
  $("btn-clear-saved-keys")?.addEventListener("click", () => {
    clearSavedDeviceKeys();
    updateKeyStatusHints(state.config);
    toast("Saved API keys removed from this device.");
  });

  const elBtnYtLink = $("btn-youtube-link");
  const elYtStatus = $("cfg-youtube-status");
  if (elBtnYtLink) {
    elBtnYtLink.addEventListener("click", async () => {
      if (!window.JarvisCloud?.linkYouTube) {
        if (elYtStatus) elYtStatus.textContent = "Google auth client is still loading — try again in a moment.";
        return;
      }
      elBtnYtLink.disabled = true;
      try {
        const res = await window.JarvisCloud.linkYouTube();
        if (res?.ok && res.hasToken) {
          if (elYtStatus) {
            elYtStatus.textContent = `YouTube linked: ${res.user} (playlist read scope granted).`;
          }
          elBtnYtLink.textContent = "LINKED";
          toast("YouTube account linked.");
        } else if (res?.ok) {
          if (elYtStatus) {
            elYtStatus.textContent = `Signed in as ${res.user}, but YouTube access token was not granted — please try again.`;
          }
          elBtnYtLink.textContent = "LINK YOUTUBE";
          toast("YouTube access token was not granted — please re-link.", "warn");
        } else {
          if (elYtStatus) elYtStatus.textContent = res?.error || "Could not link YouTube account.";
          toast(res?.error || "Could not link YouTube account.", "warn");
        }
      } finally {
        elBtnYtLink.disabled = false;
      }
    });
  }

  const elBtnWorkspaceLink = $("btn-workspace-link");
  const elWorkspaceStatus = $("cfg-workspace-status");
  if (elBtnWorkspaceLink) {
    elBtnWorkspaceLink.addEventListener("click", async () => {
      if (!window.JarvisCloud?.linkCalendarGmail) {
        if (elWorkspaceStatus) elWorkspaceStatus.textContent = "Google auth client is still loading — try again in a moment.";
        return;
      }
      elBtnWorkspaceLink.disabled = true;
      try {
        const res = await window.JarvisCloud.linkCalendarGmail();
        if (res?.ok && res.hasToken) {
          if (elWorkspaceStatus) {
            elWorkspaceStatus.textContent = `Workspace linked: ${res.user} (Calendar & Gmail read-only active for this session).`;
          }
          elBtnWorkspaceLink.textContent = "LINKED";
          toast("Google Calendar & Gmail linked.");
        } else if (res?.ok) {
          if (elWorkspaceStatus) {
            elWorkspaceStatus.textContent = `Signed in as ${res.user}, but Calendar/Gmail access token was not granted — please try again.`;
          }
          elBtnWorkspaceLink.textContent = "LINK WORKSPACE";
          toast("Calendar/Gmail access token was not granted — please re-link.", "warn");
        } else {
          if (elWorkspaceStatus) elWorkspaceStatus.textContent = res?.error || "Could not link Calendar & Gmail.";
          toast(res?.error || "Could not link Calendar & Gmail.", "warn");
        }
      } finally {
        elBtnWorkspaceLink.disabled = false;
      }
    });
  }

  $("form-settings").addEventListener("submit", async (e) => {
    e.preventDefault();
    elCfgFeedback.textContent = "Applying…";
    elCfgFeedback.className = "cfg-feedback";

    const chosenCloudVoice = ($("cfg-cloud-voice")?.value || "").trim();
    const payload = {
      provider: $("cfg-provider").value,
      model: $("cfg-model").value.trim(),
      api_key: $("cfg-api-key").value.trim(),
      api_key_provider: $("cfg-provider").value,
      tavily_api_key: $("cfg-tavily-key")?.value.trim() || "",
      openai_base_url: $("cfg-openai-base").value.trim(),
      ollama_host: $("cfg-ollama-host").value.trim(),
      ui_mode: $("cfg-ui-mode")?.value || state.uiMode || "jarvis",
      tts_provider: $("cfg-tts").value,
      cloud_tts_voice: chosenCloudVoice,
      lyria_model: $("cfg-lyria-model")?.value || "lyria-4",
      voice_language: $("cfg-voice-language")?.value || "auto",
      voice_preset: $("cfg-voice-preset")?.value || "jarvis",
      wake_word: $("cfg-wake-word").value.trim() || "jarvis",
      user_name: $("cfg-user-name").value.trim() || "Sir",
      user_city: $("cfg-user-city")?.value.trim() || "Bengaluru",
      persist: $("cfg-persist-env").checked,
    };
    const pendingKeys = {
      api_key: payload.api_key,
      api_key_provider: payload.api_key_provider,
      tavily_api_key: payload.tavily_api_key,
      provider: payload.provider,
      model: payload.model,
      openai_base_url: payload.openai_base_url,
      ollama_host: payload.ollama_host,
      tts_provider: payload.tts_provider,
      cloud_tts_voice: payload.cloud_tts_voice,
      user_city: payload.user_city,
    };

    if (sendConfigUpdate(payload, { kind: "manual", pendingKeys })) {
      return;
    }

    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        elCfgFeedback.textContent = data.error || "Failed to update configuration.";
        elCfgFeedback.className = "cfg-feedback err";
        return;
      }
      saveAcceptedDeviceKeys(pendingKeys, data);
      if (pendingKeys.api_key) {
        state.ttsQuotaCooldownUntil = {};
        state.failedSilentSyncLlmMap = {};
      }
      if (pendingKeys.tavily_api_key) {
        state.failedSilentSyncTavily = "";
      }
      dirtyConfigFields.clear();
      applyConfigUI(data);
      $("cfg-api-key").value = "";
      if ($("cfg-tavily-key")) $("cfg-tavily-key").value = "";
      elCfgFeedback.textContent = `Applied (${data.mode === "llm" ? `${data.active_provider} · ${data.active_model}` : "Local Command Mode"} · TTS: ${data.active_tts_backend}).`;
    } catch (err) {
      elCfgFeedback.textContent = `Request failed: ${err.message}`;
      elCfgFeedback.className = "cfg-feedback err";
    }
  });

  // Global keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) || "";
    const inInteractive = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON" || tag === "A" || Boolean(e.target?.isContentEditable);
    if (e.key === "Escape") {
      if (e.defaultPrevented || window.JarvisVideo?.isMaximized?.()) {
        return;
      }
      if (elAccountPop && !elAccountPop.hidden) {
        closeAccountMenu();
        return;
      }
      if (!elDrawerBackdrop.hidden) {
        closeAllDrawers();
        return;
      }
      clearPendingMedia();
      stopSpeaking();
      wsSend({ type: "interrupt" });
    } else if (e.key === " " && !inInteractive && elDrawerBackdrop.hidden) {
      e.preventDefault();
      toggleMic();
    } else if ((e.ctrlKey || e.metaKey) && e.key === "/") {
      e.preventDefault();
      elInputCmd.focus();
    }
  });

  // Wire Firebase Auth & Firestore listeners (loaded as ES module)
  const elAuthWrap = $("auth-wrap");
  const elBtnAuth = $("btn-auth");
  const elBtnAccount = $("btn-account");
  const elAccountImg = $("account-avatar-img");
  const elAccountInit = $("account-avatar-initial");
  const elAccountName = $("account-name");
  const elAccountPop = $("account-popover");
  const elAccountPopName = $("account-pop-name");
  const elAccountPopEmail = $("account-pop-email");
  const elBtnSwitchAccount = $("btn-switch-account");
  const elBtnSignOut = $("btn-sign-out");

  function closeAccountMenu() {
    if (elAccountPop) elAccountPop.hidden = true;
    if (elBtnAccount) elBtnAccount.setAttribute("aria-expanded", "false");
  }

  function syncLinkedButtons() {
    const hasYt = Boolean(window.JarvisCloud?.getYouTubeAccessToken?.());
    if (elBtnYtLink) {
      elBtnYtLink.textContent = hasYt ? "LINKED" : "LINK YOUTUBE";
      if (elYtStatus) {
        elYtStatus.textContent = hasYt
          ? "YouTube linked for this session (playlist read scope active)."
          : "Embedded YouTube player works immediately; link Google/YouTube to grant playlist scope.";
      }
    }
    const hasWs = Boolean(window.JarvisCloud?.getGoogleWorkspaceToken?.());
    if (elBtnWorkspaceLink) {
      elBtnWorkspaceLink.textContent = hasWs ? "LINKED" : "LINK WORKSPACE";
      if (elWorkspaceStatus) {
        elWorkspaceStatus.textContent = hasWs
          ? "Workspace linked for this session (Calendar & Gmail read-only active)."
          : "Optional: ask \"what's on my schedule?\" or \"check my email\" after linking.";
      }
    }
  }

  let cloudBound = false;
  let wasCloudSignedIn = false;
  function bindCloud() {
    if (cloudBound || !window.JarvisCloud) return;
    cloudBound = true;
    window.removeEventListener("jarvis-cloud-ready", bindCloud);
    window.removeEventListener("load", bindCloud);
    window.JarvisCloud.on("auth", ({ enabled, user }) => {
      if (elAuthWrap) elAuthWrap.hidden = !enabled;
      if (!enabled) return;
      closeAccountMenu();
      syncLinkedButtons();
      if (user) {
        wasCloudSignedIn = true;
        state.pendingClearCloudMemories = false;
        const displayFull = (user.displayName || user.email || "Account").trim();
        const first = displayFull.split(/\s+|@/)[0] || "Account";
        const initial = (first[0] || "A").toUpperCase();
        if (elBtnAuth) elBtnAuth.hidden = true;
        if (elBtnAccount) elBtnAccount.hidden = false;
        if (elAccountName) elAccountName.textContent = first;
        if (elAccountPopName) elAccountPopName.textContent = displayFull;
        if (elAccountPopEmail) elAccountPopEmail.textContent = user.email || "";
        if (elAccountInit) elAccountInit.textContent = initial;
        const photo = user.photoURL && isSafeHttpsUrl(user.photoURL) ? user.photoURL : "";
        if (elAccountImg && photo) {
          elAccountImg.onerror = () => {
            elAccountImg.hidden = true;
            if (elAccountInit) elAccountInit.hidden = false;
          };
          elAccountImg.src = photo;
          elAccountImg.hidden = false;
          if (elAccountInit) elAccountInit.hidden = true;
        } else {
          if (elAccountImg) elAccountImg.hidden = true;
          if (elAccountInit) elAccountInit.hidden = false;
        }
        addActivity(`Signed in as ${user.email || user.uid}`, "evt-ok");
      } else {
        if (elBtnAuth) elBtnAuth.hidden = false;
        if (elBtnAccount) elBtnAccount.hidden = true;
        if (wasCloudSignedIn) {
          wasCloudSignedIn = false;
          syncCloudMemoriesToServer({ forceEmpty: true });
          refreshLocalServerLists();
        }
      }
    });
    window.JarvisCloud.on("memories", (items) => {
      state.memories = items || [];
      renderMemories();
      updateDrawerBadges();
      if (window.JarvisCloud?.isSignedIn?.()) {
        syncCloudMemoriesToServer();
      } else {
        syncCloudMemoriesToServer({ forceEmpty: true });
      }
    });
    window.JarvisCloud.on("notes", (items) => {
      state.notes = items || [];
      renderNotes();
      updateDrawerBadges();
    });
    window.JarvisCloud.on("reminders", (items) => {
      state.reminders = items || [];
      renderReminders();
      updateDrawerBadges();
      checkCloudDueReminders();
    });
    window.JarvisCloud.on("error", (err) => {
      const el = document.createElement("div");
      el.className = "toast warn";
      el.textContent = err.error || "Cloud sync error.";
      if (err.needsBrowserLink && err.standaloneUrl) {
        const a = document.createElement("a");
        a.href = err.standaloneUrl;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = "Open in Browser to Sign In";
        el.appendChild(a);
      }
      elToastStack.appendChild(el);
      setTimeout(() => el.remove(), 8000);
    });
    elBtnAuth?.addEventListener("click", () => {
      window.JarvisCloud.signIn().catch(() => {});
    });
    elBtnAccount?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (!elAccountPop) return;
      const nextHidden = !elAccountPop.hidden;
      elAccountPop.hidden = nextHidden;
      elBtnAccount.setAttribute("aria-expanded", String(!nextHidden));
    });
    elBtnSwitchAccount?.addEventListener("click", () => {
      closeAccountMenu();
      const fn = window.JarvisCloud.switchAccount || window.JarvisCloud.signIn;
      fn().catch(() => {});
    });
    elBtnSignOut?.addEventListener("click", () => {
      closeAccountMenu();
      window.JarvisCloud.signOut().catch(() => {});
    });
    document.addEventListener("click", (e) => {
      if (
        elAccountPop &&
        !elAccountPop.hidden &&
        !elAuthWrap?.contains(e.target) &&
        !elAccountPop.contains(e.target)
      ) {
        closeAccountMenu();
      }
    });
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeAccountMenu();
    });
  }
  if (window.JarvisCloud) {
    bindCloud();
  } else {
    window.addEventListener("jarvis-cloud-ready", bindCloud, { once: true });
    window.addEventListener("load", bindCloud, { once: true });
  }

  // ------------------------------------------------------------------
  // Anime Mode Theme Controller, Cloud Voices & Sakura Starlight Layer
  // ------------------------------------------------------------------
  const elBtnThemeMode = $("btn-theme-mode");
  const elPetalsCanvas = $("anime-petals");

  function effectiveTtsBackend(cfg = state.config) {
    const rawChosen = (state.ttsBackendOverride || $("cfg-tts")?.value || cfg.tts_provider || "auto").toLowerCase();
    const chosen = rawChosen === "elevenlabs" ? "auto" : rawChosen;
    const keyed = cfg.configured_tts_providers || {};
    if (chosen === "browser") return "browser";
    if (chosen === "edge") return "edge";
    if (chosen === "auto") {
      if (keyed.openai) return "openai";
      if (keyed.gemini) return "gemini";
      if (keyed.dashscope) return "dashscope";
      return cfg.active_tts_backend || "browser";
    }
    if (keyed[chosen] || chosen === cfg.active_tts_backend) return chosen;
    return cfg.active_tts_backend || "browser";
  }

  function populateCloudVoices() {
    const sel = $("cfg-cloud-voice");
    if (!sel) return;
    const rawChosen = (state.ttsBackendOverride || $("cfg-tts")?.value || state.config.tts_provider || "auto").toLowerCase();
    const chosen = rawChosen === "elevenlabs" ? "auto" : rawChosen;
    const keyed = state.config?.configured_tts_providers || {};
    const backend = (chosen === "gemini" || chosen === "openai")
      ? chosen
      : effectiveTtsBackend();
    const catalog = (state.config && state.config.cloud_voices) || {};
    let options = [];
    if (backend === "gemini") {
      options = Array.isArray(catalog.gemini) ? catalog.gemini : [];
    } else if (backend === "openai") {
      options = Array.isArray(catalog.openai) ? catalog.openai : [];
    }
    const prev = state.cloudTtsVoice || "";
    sel.innerHTML = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "";
    if (backend === "browser") {
      autoOpt.textContent = "Auto · Using Browser TTS";
    } else if ((chosen === "gemini" || chosen === "openai") && !keyed[chosen] && chosen !== state.config?.active_tts_backend) {
      autoOpt.textContent = `Auto · Match Voice Style (${backend} — add key above)`;
    } else {
      autoOpt.textContent = `Auto · Match Voice Style (${backend})`;
    }
    sel.appendChild(autoOpt);
    for (const item of options) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.name || item.id;
      sel.appendChild(opt);
    }
    if (prev && ![...sel.options].some((o) => o.value === prev)) {
      const customOpt = document.createElement("option");
      customOpt.value = prev;
      customOpt.textContent = `Custom ID · ${prev}`;
      sel.appendChild(customOpt);
    }
    sel.value = prev;
  }

  function updateThemeToggleButton() {
    const isAnime = state.uiMode === "anime";
    document.documentElement.dataset.theme = state.uiMode;
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) metaTheme.setAttribute("content", isAnime ? "#f6f5fc" : "#070b12");
    if (elBtnThemeMode) {
      elBtnThemeMode.setAttribute("aria-pressed", String(isAnime));
      elBtnThemeMode.setAttribute(
        "aria-label",
        isAnime ? "Switch to Classic Mode" : "Switch to Anime Mode"
      );
      const ico = elBtnThemeMode.querySelector(".theme-pill-icon");
      if (ico) ico.textContent = isAnime ? "🌸" : "✦";
      const lbl = elBtnThemeMode.querySelector(".theme-pill-label");
      if (lbl) lbl.textContent = isAnime ? "Classic" : "Anime";
      elBtnThemeMode.title = isAnime
        ? "Switch back to Classic J.A.R.V.I.S. HUD & English voice"
        : "Switch to Anime Mode (Sakura OS + Japanese anime voice)";
    }
    if ($("brand-sub")) $("brand-sub").textContent = isAnime ? "SAKURA // JP" : "MARK VII";
    if ($("vitals-kicker")) $("vitals-kicker").textContent = isAnime ? "SYSTEM MONITOR" : "TELEMETRY";
    if (elInputCmd) {
      elInputCmd.placeholder = isAnime
        ? "話しかけるか入力…"
        : "Ask J.A.R.V.I.S. anything";
    }
    if ($("cfg-ui-mode")) $("cfg-ui-mode").value = state.uiMode;
    if (!state.micActive && !state.isSpeaking && state.hudState === "idle") {
      setHudState(
        "idle",
        isAnime ? "タップして話す · 日本語ボイス" : "Tap orb to speak or type below"
      );
    }
  }

  function setUiMode(
    mode,
    { presetOverride = "", languageOverride = "", persistToServer = true, speakSample = false, announce = true } = {}
  ) {
    const nextMode = mode === "anime" ? "anime" : "jarvis";
    const prevMode = state.uiMode;
    if (!speakSample) stopSpeaking();
    if (prevMode !== nextMode) {
      if (prevMode === "anime" && state.voicePreset.startsWith("anime_")) {
        localStorage.setItem("jarvis_anime_preset", state.voicePreset);
      } else if (prevMode === "jarvis" && !state.voicePreset.startsWith("anime_")) {
        localStorage.setItem("jarvis_jarvis_preset", state.voicePreset);
      }
      const prevLang = (state.voiceLanguage || "").trim();
      const prevLow = prevLang.toLowerCase();
      if (prevMode === "anime" && prevLow.startsWith("ja")) {
        localStorage.setItem("jarvis_anime_lang", prevLang);
      } else if (prevMode === "jarvis" && prevLang && prevLow !== "auto" && !prevLow.startsWith("ja")) {
        localStorage.setItem("jarvis_jarvis_lang", prevLang);
      }
    }
    state.uiMode = nextMode;
    localStorage.setItem("jarvis_ui_mode", nextMode);

    let nextPreset = (presetOverride || "").trim().toLowerCase();
    if (!nextPreset) {
      if (nextMode === "anime") {
        nextPreset = state.voicePreset.startsWith("anime_")
          ? state.voicePreset
          : (localStorage.getItem("jarvis_anime_preset") || "anime_bright");
      } else {
        nextPreset = !state.voicePreset.startsWith("anime_")
          ? state.voicePreset
          : (localStorage.getItem("jarvis_jarvis_preset") || "jarvis");
      }
    }
    state.voicePreset = nextPreset;
    localStorage.setItem("jarvis_voice_preset", nextPreset);
    if (nextMode === "anime" && nextPreset.startsWith("anime_")) {
      localStorage.setItem("jarvis_anime_preset", nextPreset);
    } else if (nextMode === "jarvis" && !nextPreset.startsWith("anime_")) {
      localStorage.setItem("jarvis_jarvis_preset", nextPreset);
    }

    const modeLangKey = nextMode === "anime" ? "jarvis_anime_lang" : "jarvis_jarvis_lang";
    let savedModeLang = (localStorage.getItem(modeLangKey) || "").trim();
    if (nextMode === "jarvis" && savedModeLang && (savedModeLang.toLowerCase().startsWith("ja") || savedModeLang.toLowerCase() === "auto")) {
      localStorage.removeItem("jarvis_jarvis_lang");
      savedModeLang = "";
    } else if (nextMode === "anime" && savedModeLang && !savedModeLang.toLowerCase().startsWith("ja")) {
      localStorage.removeItem("jarvis_anime_lang");
      savedModeLang = "";
    }
    const nextLanguage = (languageOverride || "").trim() || savedModeLang || (nextMode === "anime" ? "ja-JP" : "en-GB");
    state.voiceLanguage = nextLanguage;
    localStorage.setItem("jarvis_voice_language", nextLanguage);
    const nextLow = nextLanguage.toLowerCase();
    if (nextMode === "anime" && nextLow.startsWith("ja")) {
      localStorage.setItem("jarvis_anime_lang", nextLanguage);
    } else if (nextMode === "jarvis" && nextLow !== "auto" && !nextLow.startsWith("ja")) {
      localStorage.setItem("jarvis_jarvis_lang", nextLanguage);
    }
    if ($("cfg-voice-language")) $("cfg-voice-language").value = nextLanguage;
    syncRecognitionLanguage();

    const def = VOICE_PRESET_DEFAULTS[nextPreset] || VOICE_PRESET_DEFAULTS.jarvis;
    state.speechRate = def.rate;
    state.speechPitch = def.pitch;
    state.selectedVoiceName = "";
    state.cloudTtsVoice = "";
    localStorage.setItem("jarvis_speech_rate", String(def.rate));
    localStorage.setItem("jarvis_speech_pitch", String(def.pitch));
    localStorage.setItem("jarvis_voice_name", "");
    localStorage.setItem("jarvis_cloud_tts_voice", "");

    if ($("cfg-voice-preset")) $("cfg-voice-preset").value = nextPreset;
    if ($("cfg-speech-rate")) {
      $("cfg-speech-rate").value = String(def.rate);
      syncRangePct($("cfg-speech-rate"));
    }
    if ($("val-speech-rate")) $("val-speech-rate").textContent = `${def.rate.toFixed(2)}x`;
    if ($("cfg-speech-pitch")) {
      $("cfg-speech-pitch").value = String(def.pitch);
      syncRangePct($("cfg-speech-pitch"));
    }
    if ($("val-speech-pitch")) $("val-speech-pitch").textContent = def.pitch.toFixed(2);

    updateThemeToggleButton();
    populateCloudVoices();
    loadVoices();

    if (persistToServer) {
      const updates = {
        ui_mode: nextMode,
        voice_preset: nextPreset,
        voice_language: nextLanguage,
        cloud_tts_voice: "",
      };
      if (!sendConfigUpdate(updates, { kind: "prefs" }, { silentOffline: true })) {
        restFallback("/api/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updates),
        }, "save UI mode");
      }
    }

    if (announce) {
      toast(
        nextMode === "anime"
          ? "Anime Mode · Japanese voice"
          : "Classic Mode · English voice",
        "info",
        { dedupeKey: "ui-mode", durationMs: 2600 }
      );
    }
    if (speakSample && state.ttsEnabled) {
      unlockSpeechSynthesis();
      const phrase =
        nextMode === "anime"
          ? "こんにちは！アニメモードを起動しました。日本語でお話しできますよ。"
          : `Welcome back, ${state.config.user_name || "Sir"}. Classic J.A.R.V.I.S. HUD and English voice restored.`;
      speakText(phrase, { suppressFinishSideEffects: true });
    }
  }

  const DEVICE_KEYS_STORAGE_KEY = "jarvis_saved_device_keys";

  function sendConfigUpdate(payload, meta = { kind: "prefs" }, { silentOffline = false } = {}) {
    const reqId = `cfg-${++state.configReqSeq}`;
    state.pendingConfigReqs.set(reqId, meta || { kind: "prefs" });
    if (wsSend({ type: "update_config", req_id: reqId, payload }, { silentOffline })) {
      return true;
    }
    state.pendingConfigReqs.delete(reqId);
    return false;
  }

  function llmKeySig(provider, key) {
    return provider && typeof key === "string" && key ? `${provider}:${key.slice(-6)}` : "";
  }

  function tavilyKeySig(key) {
    return typeof key === "string" && key ? `tavily:${key.slice(-6)}` : "";
  }

  function sanitizeDeviceKeys(raw) {
    if (!raw || typeof raw !== "object") return { provider_keys: {} };
    const providerKeys = {};
    if (raw.provider_keys && typeof raw.provider_keys === "object") {
      for (const [k, v] of Object.entries(raw.provider_keys)) {
        if (typeof v === "string" && v.trim()) {
          providerKeys[k] = v;
        }
      }
    }
    const out = { ...raw, provider_keys: providerKeys };
    if (typeof out.tavily_api_key !== "string" || !out.tavily_api_key.trim()) {
      delete out.tavily_api_key;
    }
    delete out.elevenlabs_api_key;
    delete out.elevenlabs_tts_model;
    if (out.tts_provider === "elevenlabs") out.tts_provider = "auto";
    return out;
  }

  function loadSavedDeviceKeys() {
    try {
      const raw = localStorage.getItem(DEVICE_KEYS_STORAGE_KEY);
      if (!raw) return { provider_keys: {} };
      return sanitizeDeviceKeys(JSON.parse(raw));
    } catch {
      return { provider_keys: {} };
    }
  }

  function saveAcceptedDeviceKeys(submitted, serverCfg) {
    if (!state.rememberKeys || !submitted) return;
    const saved = loadSavedDeviceKeys();
    const providerKeys = { ...(saved.provider_keys || {}) };

    if (submitted.api_key) {
      const rawProv = String(submitted.api_key_provider || "").toLowerCase();
      const resolvedProv = (rawProv && rawProv !== "auto")
        ? rawProv
        : String(serverCfg?.active_provider || "").toLowerCase();
      if (resolvedProv && resolvedProv !== "local" && resolvedProv !== "ollama") {
        providerKeys[resolvedProv] = submitted.api_key;
        saved.last_provider = resolvedProv;
      }
    }
    if (submitted.tavily_api_key) {
      saved.tavily_api_key = submitted.tavily_api_key;
    }

    saved.provider_keys = providerKeys;
    const requestedProv = String(submitted.provider || "").toLowerCase();
    // Only persist an explicit provider if we actually have a key for it (or it's auto/ollama)
    if (requestedProv === "auto" || requestedProv === "ollama" || (requestedProv && providerKeys[requestedProv])) {
      saved.provider = requestedProv;
    } else if (saved.last_provider && providerKeys[saved.last_provider]) {
      saved.provider = saved.last_provider;
    }
    saved.model = submitted.model ?? saved.model ?? "";
    saved.openai_base_url = submitted.openai_base_url ?? saved.openai_base_url ?? "";
    saved.ollama_host = submitted.ollama_host ?? saved.ollama_host ?? "";
    const reqTts = String(submitted.tts_provider || saved.tts_provider || "auto").toLowerCase();
    saved.tts_provider = reqTts === "elevenlabs" ? "auto" : reqTts;
    saved.cloud_tts_voice = submitted.cloud_tts_voice ?? saved.cloud_tts_voice ?? "";
    if (submitted.user_city) saved.user_city = submitted.user_city;

    const hasAnyKey = Object.values(providerKeys).some(Boolean) || Boolean(saved.tavily_api_key);
    if (!hasAnyKey) return;
    try {
      localStorage.setItem(DEVICE_KEYS_STORAGE_KEY, JSON.stringify(saved));
    } catch {
      // ignore storage errors
    }
  }

  function clearSavedDeviceKeys() {
    state.failedSilentSyncLlmMap = {};
    state.failedSilentSyncTavily = "";
    try {
      localStorage.removeItem(DEVICE_KEYS_STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
  }

  function updateKeyStatusHints(cfg = state.config) {
    const saved = loadSavedDeviceKeys();
    const providerKeys = saved.provider_keys || {};
    const configured = Object.entries(cfg?.configured_providers || {})
      .filter(([, ok]) => ok)
      .map(([k]) => k);
    const savedProvList = Object.entries(providerKeys)
      .filter(([, v]) => Boolean(v))
      .map(([k]) => k);
    const preferredProv = saved.last_provider && providerKeys[saved.last_provider]
      ? saved.last_provider
      : savedProvList[0];
    const llmFailed = Boolean(
      preferredProv &&
      state.failedSilentSyncLlmMap?.[preferredProv] &&
      state.failedSilentSyncLlmMap[preferredProv] === llmKeySig(preferredProv, providerKeys[preferredProv])
    );

    const elKeyStatus = $("cfg-key-status");
    if (elKeyStatus) {
      if (configured.length) {
        const rememberedNote = state.rememberKeys && configured.some((p) => Boolean(providerKeys[p]))
          ? " (remembered on this device)"
          : "";
        elKeyStatus.textContent = `Configured: ${configured.join(", ")}${rememberedNote}`;
      } else if (state.rememberKeys && savedProvList.length) {
        elKeyStatus.textContent = llmFailed
          ? `Saved key (${savedProvList.join(", ")}) could not be restored — re-enter it in Settings.`
          : `Saved on this device (${savedProvList.join(", ")}) — restoring…`;
      } else {
        elKeyStatus.textContent = "No API keys configured yet (running Local Command Mode).";
      }
    }
    const tavilyReady = Boolean(cfg?.configured_search_providers?.tavily);
    const tavilyFailed = Boolean(
      saved.tavily_api_key &&
      state.failedSilentSyncTavily &&
      state.failedSilentSyncTavily === tavilyKeySig(saved.tavily_api_key)
    );
    const elTavilyStatus = $("cfg-tavily-status");
    if (elTavilyStatus) {
      if (tavilyReady) {
        elTavilyStatus.textContent = state.rememberKeys && saved.tavily_api_key
          ? "Tavily search key configured (remembered on this device)."
          : "Tavily search key active on server.";
      } else if (state.rememberKeys && saved.tavily_api_key) {
        elTavilyStatus.textContent = tavilyFailed
          ? "Saved Tavily key could not be restored — re-enter it in Settings."
          : "Saved Tavily key on this device — restoring…";
      } else {
        elTavilyStatus.textContent = "Optional: uses DuckDuckGo & Wikipedia automatically when blank.";
      }
    }
  }

  function pushLocalPrefsIfFreshServer(cfg) {
    if (state.hasSyncedLocalVoicePrefs) return {};
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return {};
    state.hasSyncedLocalVoicePrefs = true;
    const savedMode = localStorage.getItem("jarvis_ui_mode");
    const savedLang = localStorage.getItem("jarvis_voice_language");
    const savedPreset = localStorage.getItem("jarvis_voice_preset");
    const savedCloudVoice = localStorage.getItem("jarvis_cloud_tts_voice");
    const updates = {};
    if (savedMode && (savedMode === "anime" || savedMode === "jarvis") && cfg.ui_mode === "jarvis" && savedMode !== cfg.ui_mode) {
      updates.ui_mode = savedMode;
    }
    const staleClassicJa = savedMode === "jarvis" && savedLang && savedLang.toLowerCase().startsWith("ja");
    if (savedLang && cfg.voice_language === "auto" && savedLang !== "auto" && !staleClassicJa) {
      updates.voice_language = savedLang;
    }
    if (savedPreset && cfg.voice_preset === "jarvis" && savedPreset !== "jarvis") {
      updates.voice_preset = savedPreset;
    }
    if (savedCloudVoice && !cfg.cloud_tts_voice) {
      updates.cloud_tts_voice = savedCloudVoice;
    }
    const savedLyria = localStorage.getItem("jarvis_lyria_model");
    if (savedLyria && ["lyria-4", "lyria-3.5", "lyria-3-clip-preview"].includes(savedLyria) && cfg.lyria_model === "lyria-4" && savedLyria !== "lyria-4") {
      updates.lyria_model = savedLyria;
    }
    return updates;
  }

  function syncSavedDeviceKeysIfMissing(cfg, extraUpdates = {}) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    if (extraUpdates && Object.keys(extraUpdates).length) {
      sendConfigUpdate({ ...extraUpdates }, { kind: "prefs" }, { silentOffline: true });
    }
    if (!state.rememberKeys || state.silentKeySyncInFlight) return;
    if ((Date.now() - state.lastKeySyncAt) <= 15000) return;

    const saved = loadSavedDeviceKeys();
    const providerKeys = saved.provider_keys || {};
    const failedMap = state.failedSilentSyncLlmMap || (state.failedSilentSyncLlmMap = {});
    const candidateProvs = [];
    if (saved.last_provider && typeof providerKeys[saved.last_provider] === "string" && providerKeys[saved.last_provider]) {
      candidateProvs.push(saved.last_provider);
    }
    for (const [p, k] of Object.entries(providerKeys)) {
      if (typeof k === "string" && k && !candidateProvs.includes(p)) {
        candidateProvs.push(p);
      }
    }
    const targetProv = candidateProvs.find((p) => {
      const sig = llmKeySig(p, providerKeys[p]);
      return Boolean(sig) && !cfg?.configured_providers?.[p] && failedMap[p] !== sig;
    }) || "";
    const rawLlmSig = targetProv ? llmKeySig(targetProv, providerKeys[targetProv]) : "";
    const rawTavilySig = tavilyKeySig(saved.tavily_api_key);

    const needTavilyKey = Boolean(
      typeof saved.tavily_api_key === "string" &&
      saved.tavily_api_key &&
      !cfg?.configured_search_providers?.tavily &&
      rawTavilySig &&
      state.failedSilentSyncTavily !== rawTavilySig
    );

    const updates = {};
    let syncingKeys = false;
    let syncLlmProv = "";
    let syncLlmSig = "";
    let syncTavilySig = "";

    if (targetProv) {
      updates.api_key = providerKeys[targetProv];
      updates.api_key_provider = targetProv;
      syncLlmProv = targetProv;
      syncLlmSig = rawLlmSig;
      if (cfg?.mode === "local") {
        const safeProv = (saved.provider === "auto" || saved.provider === targetProv) ? saved.provider : targetProv;
        updates.provider = safeProv;
        if (saved.model) updates.model = saved.model;
        if (saved.openai_base_url) updates.openai_base_url = saved.openai_base_url;
        if (saved.ollama_host) updates.ollama_host = saved.ollama_host;
      }
      syncingKeys = true;
    }
    if (
      !state.hasSyncedSavedTts &&
      cfg?.tts_provider === "auto" &&
      saved.tts_provider &&
      saved.tts_provider !== "auto" &&
      saved.tts_provider !== "elevenlabs"
    ) {
      const ttsReady = saved.tts_provider === "edge" || saved.tts_provider === "browser" ||
        Boolean(cfg?.configured_tts_providers?.[saved.tts_provider]) ||
        targetProv === saved.tts_provider;
      if (ttsReady) {
        state.hasSyncedSavedTts = true;
        updates.tts_provider = saved.tts_provider;
      }
    }
    if (needTavilyKey) {
      updates.tavily_api_key = saved.tavily_api_key;
      syncTavilySig = rawTavilySig;
      syncingKeys = true;
    }
    if (saved.user_city && cfg?.user_city === "Bengaluru" && saved.user_city !== "Bengaluru") {
      updates.user_city = saved.user_city;
    }

    if (!Object.keys(updates).length) return;
    if (syncingKeys) {
      state.silentKeySyncInFlight = true;
      state.lastKeySyncAt = Date.now();
    }
    const ok = sendConfigUpdate(
      updates,
      syncingKeys
        ? { kind: "silent_sync", syncLlmProv, syncLlmSig, syncTavilySig }
        : { kind: "prefs" },
      { silentOffline: true }
    );
    if (!ok && syncingKeys) {
      state.silentKeySyncInFlight = false;
    }
  }

  // Subtle ambient sakura petal & starlight canvas (active only when uiMode === "anime")
  (function initSakuraCanvas() {
    if (!elPetalsCanvas) return;
    const ctx = elPetalsCanvas.getContext("2d");
    if (!ctx) return;
    let w = 0;
    let h = 0;
    const count = isMobile ? 16 : 26;
    const petals = Array.from({ length: count }, (_, i) => ({
      x: Math.random() * 1400,
      y: Math.random() * 900,
      size: 4.5 + (i % 5) * 1.4,
      vy: 0.44 + (i % 4) * 0.16,
      vx: -0.22 + (i % 3) * 0.22,
      rot: Math.random() * Math.PI * 2,
      vr: (Math.random() - 0.5) * 0.028,
      sway: Math.random() * Math.PI * 2,
      sparkle: i % 5 === 0,
    }));

    function resize() {
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      w = window.innerWidth;
      h = window.innerHeight;
      elPetalsCanvas.width = Math.floor(w * ratio);
      elPetalsCanvas.height = Math.floor(h * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    }
    resize();
    window.addEventListener("resize", resize);

    function stepPetals() {
      ctx.clearRect(0, 0, w, h);
      if (state.uiMode === "anime" || orbAnimeBlend > 0.03) {
        ctx.save();
        ctx.globalAlpha = Math.max(0, Math.min(1, orbAnimeBlend)) * 0.8;
        for (const p of petals) {
          p.y += p.vy;
          p.sway += 0.018;
          p.x += p.vx + Math.sin(p.sway) * 0.42;
          p.rot += p.vr;
          if (p.y > h + 20) {
            p.y = -18;
            p.x = Math.random() * w;
          }
          if (p.x < -20) p.x = w + 15;
          if (p.x > w + 20) p.x = -15;

          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(p.rot);
          if (p.sparkle) {
            ctx.fillStyle = "rgba(217, 152, 42, 0.72)";
            ctx.beginPath();
            ctx.moveTo(0, -p.size * 0.85);
            ctx.lineTo(p.size * 0.22, -p.size * 0.22);
            ctx.lineTo(p.size * 0.85, 0);
            ctx.lineTo(p.size * 0.22, p.size * 0.22);
            ctx.lineTo(0, p.size * 0.85);
            ctx.lineTo(-p.size * 0.22, p.size * 0.22);
            ctx.lineTo(-p.size * 0.85, 0);
            ctx.lineTo(-p.size * 0.22, -p.size * 0.22);
            ctx.closePath();
            ctx.fill();
          } else {
            const grad = ctx.createLinearGradient(-p.size, -p.size, p.size, p.size);
            grad.addColorStop(0, "rgba(255, 198, 222, 0.86)");
            grad.addColorStop(1, "rgba(230, 72, 122, 0.48)");
            ctx.fillStyle = grad;
            ctx.beginPath();
            ctx.moveTo(0, -p.size * 0.8);
            ctx.bezierCurveTo(p.size * 0.9, -p.size * 0.35, p.size * 0.75, p.size * 0.75, 0, p.size);
            ctx.bezierCurveTo(-p.size * 0.75, p.size * 0.75, -p.size * 0.9, -p.size * 0.35, 0, -p.size * 0.8);
            ctx.fill();
          }
          ctx.restore();
        }
        ctx.restore();
      }
      requestAnimationFrame(stepPetals);
    }
    requestAnimationFrame(stepPetals);
  })();

  elBtnThemeMode?.addEventListener("click", () => {
    setUiMode(state.uiMode === "anime" ? "jarvis" : "anime", {
      speakSample: true,
      persistToServer: true,
    });
  });

  $("cfg-ui-mode")?.addEventListener("change", (e) => {
    setUiMode(e.target.value, { speakSample: false, persistToServer: true, announce: false });
  });

  function syncCloudMemoriesToServer({ forceEmpty = false } = {}) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
      if (forceEmpty) state.pendingClearCloudMemories = true;
      return;
    }
    if (!window.JarvisCloud?.isSignedIn?.()) {
      if (forceEmpty || state.pendingClearCloudMemories) {
        try {
          state.ws.send(JSON.stringify({ type: "sync_cloud_memories", memories: [] }));
          state.pendingClearCloudMemories = false;
        } catch {
          state.pendingClearCloudMemories = true;
        }
      }
      return;
    }
    state.pendingClearCloudMemories = false;
    const compact = (state.memories || []).slice(0, 25).map((m) => ({
      category: String(m.category || "general"),
      fact: String(m.fact || "").slice(0, 300),
    })).filter((m) => m.fact);
    try {
      state.ws.send(JSON.stringify({ type: "sync_cloud_memories", memories: compact }));
    } catch {
      // ignore
    }
  }

  function refreshLocalServerLists() {
    if (window.JarvisCloud?.isSignedIn?.()) return;
    const loadList = (url, apply) => {
      fetch(url)
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((d) => {
          if (window.JarvisCloud?.isSignedIn?.()) return;
          apply(Array.isArray(d?.items) ? d.items : []);
        })
        .catch((err) => {
          addActivity(`Could not refresh ${url}: ${err?.message || err}`, "evt-warn");
        });
    };
    loadList("/api/memory", (items) => {
      state.memories = items;
      renderMemories();
      updateDrawerBadges();
    });
    loadList("/api/notes", (items) => {
      state.notes = items;
      renderNotes();
      updateDrawerBadges();
    });
    loadList("/api/reminders", (items) => {
      state.reminders = items;
      renderReminders();
      updateDrawerBadges();
    });
  }

  const NOTIFIED_CLOUD_REMINDERS_KEY = "jarvis_notified_cloud_reminders";
  function loadNotifiedReminderIds() {
    try {
      const parsed = JSON.parse(localStorage.getItem(NOTIFIED_CLOUD_REMINDERS_KEY) || "[]");
      return new Set(Array.isArray(parsed) ? parsed : []);
    } catch {
      return new Set();
    }
  }
  function saveNotifiedReminderIds(set) {
    try {
      localStorage.setItem(NOTIFIED_CLOUD_REMINDERS_KEY, JSON.stringify([...set].slice(-500)));
    } catch {
      // ignore
    }
  }
  function checkCloudDueReminders() {
    if (!window.JarvisCloud?.isSignedIn?.()) return;
    const now = Date.now();
    const notified = loadNotifiedReminderIds();
    const dueReminders = [];
    let changed = false;
    for (const r of state.reminders || []) {
      if (!r || !r.id || r.completed || r.notified || !r.due_at || notified.has(r.id)) continue;
      const dueMs = Date.parse(r.due_at);
      if (Number.isNaN(dueMs) || dueMs > now) continue;
      notified.add(r.id);
      changed = true;
      dueReminders.push(r);
      addActivity(`Cloud reminder due: ${r.text}`, "evt-warn");
      if (dueReminders.length <= 4) {
        toast(`Reminder due: ${r.text}`, "warn");
      }
      if ("Notification" in window && Notification.permission === "granted") {
        try {
          new Notification("J.A.R.V.I.S. Reminder", { body: r.text, icon: "/static/icons/icon-192.png" });
        } catch {
          // ignore
        }
      }
    }
    if (!dueReminders.length) return;
    if (changed) saveNotifiedReminderIds(notified);
    if (dueReminders.length > 4) {
      toast(`${dueReminders.length - 4} more overdue reminder(s) — check Systems drawer.`, "warn");
    }
    playChime("alert");
    const texts = dueReminders.map((r) => String(r.text || "").trim()).filter(Boolean);
    if (texts.length === 1) {
      queueAlertSpeech(`Reminder: ${texts[0]}.`);
    } else if (texts.length === 2) {
      queueAlertSpeech(`You have 2 reminders due: ${texts[0]}, and ${texts[1]}.`);
    } else if (texts.length > 2) {
      const spokenList = texts.slice(0, 5);
      const moreCount = texts.length - spokenList.length;
      const lead = spokenList.slice(0, -1).join(", ");
      const last = spokenList[spokenList.length - 1];
      const tail = moreCount > 0 ? `, plus ${moreCount} more.` : ".";
      queueAlertSpeech(`You have ${texts.length} reminders due: ${lead}, and ${last}${tail}`);
    }
  }
  setInterval(checkCloudDueReminders, 15000);

  let shortcutConsumed = false;
  function flushPendingShortcut() {
    if (shortcutConsumed) return;
    const params = new URLSearchParams(window.location.search);
    const cmd = (params.get("cmd") || "").trim();
    const listen = params.get("listen") === "1";
    if (!cmd && !listen) return;
    shortcutConsumed = true;
    params.delete("cmd");
    params.delete("listen");
    const qs = params.toString();
    window.history.replaceState({}, document.title, window.location.pathname + (qs ? `?${qs}` : "") + window.location.hash);
    if (cmd) {
      if (elInputCmd) {
        elInputCmd.value = cmd.slice(0, 1000);
        elInputCmd.focus();
        elInputCmd.setSelectionRange(elInputCmd.value.length, elInputCmd.value.length);
      }
      toast("Command loaded from link — press Enter to run.");
    } else if (listen) {
      setHudState("idle", "Tap the orb to start speaking");
      toast("Ready — tap the orb to speak.");
    }
  }

  // ------------------------------------------------------------------
  // Persistent Chat History (device-local, last 30 turns)
  // ------------------------------------------------------------------
  const CHAT_HISTORY_KEY = "jarvis_chat_history";
  const OFFLINE_QUEUE_KEY = "jarvis_offline_queue";

  function loadChatHistory() {
    try {
      const parsed = JSON.parse(localStorage.getItem(CHAT_HISTORY_KEY) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveChatTurn(role, text, source = "text", meta = {}) {
    const clean = String(text || "").trim();
    const atts = Array.isArray(meta?.attachments) ? meta.attachments.slice(0, 5) : [];
    const sources = Array.isArray(meta?.sources) ? meta.sources.slice(0, 6) : [];
    const genTrack = meta?.gen_track ? compactGeneratedTrack(meta.gen_track) : null;
    const flowCard = meta?.flow_card && typeof meta.flow_card === "object"
      ? {
          url: /^https:\/\//i.test(String(meta.flow_card.url || "")) ? String(meta.flow_card.url) : "https://flowmusic.google/",
          label: String(meta.flow_card.label || "Google Flow Music").slice(0, 60),
          prompt: String(meta.flow_card.prompt || "").slice(0, 800),
          error: String(meta.flow_card.error || "").slice(0, 400),
        }
      : null;
    if (!clean && !atts.length && !genTrack && !flowCard) return;
    const hist = loadChatHistory();
    const entry = {
      role: role === "assistant" ? "assistant" : "user",
      text: clean.slice(0, 4000),
      source: String(source || "text"),
      ts: timeLabel(),
    };
    if (atts.length) entry.attachments = atts;
    if (sources.length) entry.sources = sources;
    if (genTrack) entry.gen_track = genTrack;
    if (flowCard) entry.flow_card = flowCard;
    hist.push(entry);
    try {
      localStorage.setItem(CHAT_HISTORY_KEY, JSON.stringify(hist.slice(-30)));
    } catch {
      // ignore storage quota
    }
  }

  function clearChatHistory() {
    try {
      localStorage.removeItem(CHAT_HISTORY_KEY);
    } catch {
      // ignore
    }
  }

  function restoreChatHistory() {
    const hist = loadChatHistory();
    if (!hist.length || !elTranscript) return;
    removeWelcome();
    for (const item of hist) {
      if (
        !item ||
        (!item.text &&
          !(Array.isArray(item.attachments) && item.attachments.length) &&
          !item.gen_track &&
          !item.flow_card)
      ) {
        continue;
      }
      if (item.role === "user") {
        appendUserMessage(item.text || "", item.source || "text", {
          persist: false,
          attachments: Array.isArray(item.attachments) ? item.attachments : [],
        });
      } else {
        const node = createAssistantNode();
        const textEl = node.querySelector(".msg-text");
        if (textEl) textEl.textContent = stripLatexMath(stripMarkdownImages(item.text || ""));
        if (Array.isArray(item.sources) && item.sources.length) {
          appendSourceChips(node, item.sources);
        }
        if (item.gen_track) {
          appendGeneratedTrackCard(node, item.gen_track);
        }
        if (item.flow_card) {
          appendFlowLauncherCard(node, item.flow_card);
        }
        const timeEl = node.querySelector(".msg-time");
        if (timeEl && item.ts) timeEl.textContent = item.ts;
      }
    }
  }

  // ------------------------------------------------------------------
  // Offline Prompt Queue (auto-flushes sequentially on WS reconnect)
  // ------------------------------------------------------------------
  function loadOfflineQueue() {
    try {
      const parsed = JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY) || "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveOfflineQueue(items) {
    try {
      localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(items.slice(-20)));
    } catch {
      // ignore
    }
  }

  function enqueueOfflinePrompt(text, source = "text") {
    const q = loadOfflineQueue();
    q.push({ text: String(text || "").trim(), source: String(source || "text"), at: Date.now() });
    saveOfflineQueue(q);
  }

  function flushNextOfflineQueued() {
    if (!state.wsConnected || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    if (state.activeReplyId !== null || state.awaitingQueueReply) return;
    const current = loadOfflineQueue();
    if (!current.length) return;
    const item = current.shift();
    saveOfflineQueue(current);
    if (!item?.text) {
      flushNextOfflineQueued();
      return;
    }
    state.awaitingQueueReply = true;
    if (wsSend({ type: "message", text: item.text, source: item.source || "text" })) {
      state.turnInitiatedHere = true;
    } else {
      state.awaitingQueueReply = false;
      const retry = loadOfflineQueue();
      retry.unshift(item);
      saveOfflineQueue(retry);
    }
  }

  function flushOfflineQueue() {
    const q = loadOfflineQueue();
    if (!q.length || !state.wsConnected || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    toast(`Reconnected — sending ${q.length} queued message(s).`);
    flushNextOfflineQueued();
  }

  // ------------------------------------------------------------------
  // Read-only Google Calendar & Gmail Helpers (via Workspace OAuth token)
  // ------------------------------------------------------------------
  async function speakAfterReply(text) {
    const start = Date.now();
    while (isReplyOrSpeechBusy() && (Date.now() - start) < 4000) {
      await new Promise((resolve) => setTimeout(resolve, 180));
    }
    if (isReplyOrSpeechBusy()) {
      queueAlertSpeech(text);
      return;
    }
    speakText(text, { suppressFinishSideEffects: true });
  }

  async function extractGoogleApiError(res, fallback) {
    try {
      const errData = await res.json();
      const msg = String(errData?.error?.message || "").trim();
      if (msg) return msg;
    } catch {
      // ignore
    }
    return fallback;
  }

  async function handleCalendarCheck() {
    const token = window.JarvisCloud?.getGoogleWorkspaceToken?.() || "";
    if (!token) {
      const msg = "Link Google Calendar & Gmail in Settings (click LINK WORKSPACE) to read your upcoming events.";
      appendSystemNote(msg);
      toast(msg, "warn");
      speakAfterReply("Please open Settings and click Link Workspace to grant read-only Google Calendar access.");
      return;
    }
    try {
      const nowIso = new Date().toISOString();
      const res = await fetch(
        `https://www.googleapis.com/calendar/v3/calendars/primary/events?maxResults=5&singleEvents=true&orderBy=startTime&timeMin=${encodeURIComponent(nowIso)}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!res.ok) {
        const detail = await extractGoogleApiError(res, `Calendar API returned HTTP ${res.status}.`);
        if (res.status === 401) {
          window.JarvisCloud?.clearWorkspaceToken?.();
          syncLinkedButtons();
          throw new Error("Calendar token expired — click LINK WORKSPACE in Settings again.");
        }
        if (res.status === 403) {
          throw new Error(`Calendar access denied: ${detail}`);
        }
        throw new Error(detail);
      }
      const data = await res.json();
      const events = data.items || [];
      if (!events.length) {
        const msg = "No upcoming events found on your primary Google Calendar.";
        appendSystemNote(msg);
        speakAfterReply(msg);
        return;
      }
      const lines = events.map((ev) => {
        let whenLabel = "";
        if (ev.start?.dateTime) {
          whenLabel = new Date(ev.start.dateTime).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
        } else if (ev.start?.date) {
          const parts = String(ev.start.date).split("-").map(Number);
          whenLabel = parts.length === 3
            ? `${new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString([], { month: "short", day: "numeric" })} · All day`
            : `${ev.start.date} · All day`;
        }
        return `• ${ev.summary || "Untitled event"}${whenLabel ? ` (${whenLabel})` : ""}`;
      });
      const summary = `Upcoming Calendar events:\n${lines.join("\n")}`;
      appendSystemNote(summary);
      const topSpoken = events.slice(0, 3).map((ev) => ev.summary || "Untitled event").join("; ");
      speakAfterReply(`You have ${events.length} upcoming events. Next up: ${topSpoken}.`);
    } catch (err) {
      const msg = err?.message || "Could not fetch Calendar events.";
      appendSystemNote(msg);
      toast(msg, "warn");
      speakAfterReply(msg);
    }
  }

  async function handleEmailCheck() {
    const token = window.JarvisCloud?.getGoogleWorkspaceToken?.() || "";
    if (!token) {
      const msg = "Link Google Calendar & Gmail in Settings (click LINK WORKSPACE) to check your latest emails.";
      appendSystemNote(msg);
      toast(msg, "warn");
      speakAfterReply("Please open Settings and click Link Workspace to grant read-only Gmail access.");
      return;
    }
    try {
      const listRes = await fetch(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages?maxResults=5&q=in:inbox",
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (!listRes.ok) {
        const detail = await extractGoogleApiError(listRes, `Gmail API returned HTTP ${listRes.status}.`);
        if (listRes.status === 401) {
          window.JarvisCloud?.clearWorkspaceToken?.();
          syncLinkedButtons();
          throw new Error("Gmail token expired — click LINK WORKSPACE in Settings again.");
        }
        if (listRes.status === 403) {
          throw new Error(`Gmail access denied: ${detail}`);
        }
        throw new Error(detail);
      }
      const listData = await listRes.json();
      const refs = listData.messages || [];
      if (!refs.length) {
        const msg = "Your inbox appears empty.";
        appendSystemNote(msg);
        speakAfterReply(msg);
        return;
      }
      let sawAuthExpired = false;
      const details = await Promise.all(
        refs.slice(0, 5).map(async (m) => {
          const r = await fetch(
            `https://gmail.googleapis.com/gmail/v1/users/me/messages/${encodeURIComponent(m.id)}?format=metadata&metadataHeaders=Subject&metadataHeaders=From`,
            { headers: { Authorization: `Bearer ${token}` } }
          );
          if (r.status === 401) {
            sawAuthExpired = true;
            window.JarvisCloud?.clearWorkspaceToken?.();
            syncLinkedButtons();
            return null;
          }
          if (!r.ok) return null;
          const d = await r.json();
          const hdrs = d.payload?.headers || [];
          const subj = hdrs.find((h) => h.name === "Subject")?.value || "(No subject)";
          const from = (hdrs.find((h) => h.name === "From")?.value || "").replace(/<[^>]+>/g, "").trim();
          return { subj, from, line: `• ${subj}${from ? ` — ${from}` : ""}` };
        })
      );
      const valid = details.filter(Boolean);
      if (!valid.length && sawAuthExpired) {
        throw new Error("Gmail token expired — click LINK WORKSPACE in Settings again.");
      }
      const summary = valid.length ? `Latest inbox messages:\n${valid.map((x) => x.line).join("\n")}` : "Could not load email details.";
      appendSystemNote(summary);
      if (valid.length) {
        const spokenTop = valid
          .slice(0, 3)
          .map((x, idx) => `${idx + 1}: ${x.subj}${x.from ? ` from ${x.from}` : ""}`)
          .join(". ");
        speakAfterReply(`Here are your latest ${valid.length} emails. ${spokenTop}.`);
      }
    } catch (err) {
      const msg = err?.message || "Could not fetch Gmail inbox.";
      appendSystemNote(msg);
      toast(msg, "warn");
      speakAfterReply(msg);
    }
  }

  // ------------------------------------------------------------------
  // Live Acoustic Waveform Meter (FFT on desktop mic, smooth cadence on mobile/TTS)
  // ------------------------------------------------------------------
  function startVoiceWaveLoop() {
    if (!elVoiceWave) return;
    const bars = [...elVoiceWave.querySelectorAll("span")];
    if (!bars.length) return;
    let phase = 0;
    const tick = () => {
      const activeMode = state.isSpeaking
        ? "speaking"
        : (state.hudState === "listening" || state.micActive ? "listening" : "");
      if (!activeMode) {
        if (!elVoiceWave.hidden) elVoiceWave.hidden = true;
      } else {
        if (elVoiceWave.hidden) elVoiceWave.hidden = false;
        if (elVoiceWave.dataset.mode !== activeMode) elVoiceWave.dataset.mode = activeMode;
        phase += activeMode === "speaking" ? 0.22 : 0.14;
        const hasFft = activeMode === "listening" && state.analyser && state.fftData && !isMobile;
        if (hasFft) {
          state.analyser.getByteFrequencyData(state.fftData);
          const step = Math.max(1, Math.floor(state.fftData.length / bars.length));
          bars.forEach((bar, i) => {
            const raw = state.fftData[Math.min(state.fftData.length - 1, i * step)] || 0;
            const h = Math.max(4, Math.min(18, Math.round(4 + (raw / 255) * 14)));
            bar.style.height = `${h}px`;
          });
        } else {
          bars.forEach((bar, i) => {
            const center = (bars.length - 1) / 2;
            const env = 1 - Math.abs(i - center) / (center + 1.5);
            const osc = 0.5 + 0.5 * Math.sin(phase + i * 0.75) * Math.cos(phase * 0.45 - i * 0.35);
            const amp = activeMode === "speaking" ? 13 : 9;
            const h = Math.max(4, Math.min(18, Math.round(4 + env * osc * amp)));
            bar.style.height = `${h}px`;
          });
        }
      }
      state.waveRaf = requestAnimationFrame(tick);
    };
    state.waveRaf = requestAnimationFrame(tick);
  }

  // ------------------------------------------------------------------
  // PWA Install Prompt
  // ------------------------------------------------------------------
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
    if (elBtnPwaInstall) elBtnPwaInstall.hidden = false;
  });
  window.addEventListener("appinstalled", () => {
    state.deferredInstallPrompt = null;
    if (elBtnPwaInstall) elBtnPwaInstall.hidden = true;
    toast("J.A.R.V.I.S. installed on this device.");
  });
  elBtnPwaInstall?.addEventListener("click", async () => {
    const promptEvt = state.deferredInstallPrompt;
    if (!promptEvt) return;
    promptEvt.prompt();
    try {
      await promptEvt.userChoice;
    } catch {
      // ignore
    }
    state.deferredInstallPrompt = null;
    elBtnPwaInstall.hidden = true;
  });

  // ------------------------------------------------------------------
  // Passphrase-Encrypted Device Key Backup / Restore (Web Crypto PBKDF2 + AES-GCM)
  // ------------------------------------------------------------------
  function bytesToBase64(bytes) {
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }
  function base64ToBytes(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
  async function deriveAesKey(passphrase, saltBytes, iterations = 100000) {
    const enc = new TextEncoder();
    const baseKey = await crypto.subtle.importKey(
      "raw",
      enc.encode(passphrase),
      "PBKDF2",
      false,
      ["deriveKey"]
    );
    return crypto.subtle.deriveKey(
      { name: "PBKDF2", salt: saltBytes, iterations, hash: "SHA-256" },
      baseKey,
      { name: "AES-GCM", length: 256 },
      false,
      ["encrypt", "decrypt"]
    );
  }

  $("btn-export-enc-keys")?.addEventListener("click", async () => {
    if (!window.crypto?.subtle) {
      toast("Encrypted backups require HTTPS (or localhost).", "warn");
      return;
    }
    const saved = loadSavedDeviceKeys();
    const hasAny = Object.values(saved.provider_keys || {}).some(Boolean) || Boolean(saved.tavily_api_key);
    if (!hasAny) {
      toast("No saved device API keys to back up yet.", "warn");
      return;
    }
    const passphrase = window.prompt("Enter a passphrase (at least 8 characters) to encrypt your API key backup:");
    if (!passphrase || passphrase.length < 8) {
      if (passphrase !== null) toast("Backup cancelled — passphrase must be at least 8 characters.", "warn");
      return;
    }
    try {
      const salt = crypto.getRandomValues(new Uint8Array(16));
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const iterations = 210000;
      const key = await deriveAesKey(passphrase, salt, iterations);
      const plaintext = new TextEncoder().encode(JSON.stringify(saved));
      const cipherBuf = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
      const bundle = {
        format: "jarvis-encrypted-keys-v1",
        kdf: `PBKDF2-SHA256-${iterations}`,
        cipher: "AES-GCM-256",
        salt: bytesToBase64(salt),
        iv: bytesToBase64(iv),
        ciphertext: bytesToBase64(new Uint8Array(cipherBuf)),
      };
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "jarvis-keys-backup.enc.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast("Exported encrypted backup to jarvis-keys-backup.enc.json.");
    } catch (err) {
      toast(`Could not encrypt key backup: ${err?.message || err}`, "warn");
    }
  });

  $("btn-import-enc-keys")?.addEventListener("click", () => {
    if (!window.crypto?.subtle) {
      toast("Encrypted backups require HTTPS (or localhost).", "warn");
      return;
    }
    $("input-import-enc-keys")?.click();
  });

  $("input-import-enc-keys")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (!window.crypto?.subtle) {
      toast("Encrypted backups require HTTPS (or localhost).", "warn");
      return;
    }
    const passphrase = window.prompt("Enter the passphrase used to encrypt this key backup:");
    if (!passphrase) return;
    try {
      const bundle = JSON.parse(await file.text());
      if (bundle?.format !== "jarvis-encrypted-keys-v1" || !bundle.salt || !bundle.iv || !bundle.ciphertext) {
        throw new Error("Unsupported encrypted backup format.");
      }
      const kdfMatch = String(bundle.kdf || "").match(/PBKDF2-SHA256-(\d+)$/i);
      const parsedIter = kdfMatch ? Number(kdfMatch[1]) : 100000;
      const safeIter = Math.max(100000, Math.min(1000000, Number.isFinite(parsedIter) ? parsedIter : 100000));
      const key = await deriveAesKey(passphrase, base64ToBytes(bundle.salt), safeIter);
      const plainBuf = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: base64ToBytes(bundle.iv) },
        key,
        base64ToBytes(bundle.ciphertext)
      );
      const restored = JSON.parse(new TextDecoder().decode(plainBuf));
      if (!restored || typeof restored !== "object") throw new Error("Decrypted payload is invalid.");
      const cleanedRestored = sanitizeDeviceKeys(restored);
      state.rememberKeys = true;
      localStorage.setItem("jarvis_remember_keys", "true");
      if ($("cfg-remember-keys")) $("cfg-remember-keys").checked = true;
      localStorage.setItem(DEVICE_KEYS_STORAGE_KEY, JSON.stringify(cleanedRestored));
      state.failedSilentSyncLlmMap = {};
      state.failedSilentSyncTavily = "";
      state.lastKeySyncAt = 0;
      syncSavedDeviceKeysIfMissing(state.config);
      updateKeyStatusHints(state.config);
      toast("Encrypted API keys restored on this device.");
    } catch {
      toast("Could not decrypt backup — check your passphrase and file.", "warn");
    }
  });

  const VALID_PROVIDERS = new Set(["auto", "openai", "anthropic", "gemini", "dashscope", "deepseek", "ollama"]);
  const VALID_TTS_PROVIDERS = new Set(["auto", "edge", "gemini", "openai", "dashscope", "browser"]);
  const VALID_VOICE_PRESETS = new Set(Object.keys(VOICE_PRESET_DEFAULTS));
  const VALID_VOICE_LANGUAGES = new Set([
    "auto", "en-GB", "en-US", "en-IN", "ja-JP", "hi-IN", "es-ES", "fr-FR", "de-DE",
    "ko-KR", "zh-CN", "pt-BR", "it-IT", "ar-SA", "ru-RU", "ta-IN", "bn-IN", "id-ID",
  ]);
  function isAllowedSelectValue(id, fallbackSet, val) {
    const el = $(id);
    if (el && el.options && el.options.length) {
      return [...el.options].some((o) => o.value === val);
    }
    return fallbackSet.has(val);
  }

  $("btn-export-settings")?.addEventListener("click", () => {
    const data = {
      version: 2,
      ui_mode: state.uiMode || "jarvis",
      voice_language: state.voiceLanguage || "auto",
      voice_preset: state.voicePreset || "jarvis",
      voice_name: state.selectedVoiceName || "",
      speech_rate: state.speechRate,
      speech_pitch: state.speechPitch,
      tts_provider: $("cfg-tts")?.value || state.config?.tts_provider || "auto",
      cloud_tts_voice: ($("cfg-cloud-voice")?.value || state.cloudTtsVoice || "").trim(),
      lyria_model: $("cfg-lyria-model")?.value || state.config?.lyria_model || "lyria-4",
      music_source: $("cfg-music-source")?.value || localStorage.getItem("jarvis_music_source") || "youtube",
      provider: $("cfg-provider")?.value || state.config?.provider || "auto",
      model: $("cfg-model")?.value.trim() || "",
      openai_base_url: $("cfg-openai-base")?.value.trim() || "",
      ollama_host: $("cfg-ollama-host")?.value.trim() || "",
      wake_word: $("cfg-wake-word")?.value.trim() || "jarvis",
      user_name: $("cfg-user-name")?.value.trim() || "Sir",
      user_city: $("cfg-user-city")?.value.trim() || "Bengaluru",
      auto_listen: Boolean(state.autoListenAfterSpeak),
      remember_keys: Boolean(state.rememberKeys),
    };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "jarvis-settings.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Exported non-secret settings to jarvis-settings.json.");
  });

  $("btn-import-settings")?.addEventListener("click", () => {
    $("input-import-settings")?.click();
  });

  $("input-import-settings")?.addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      if (!parsed || typeof parsed !== "object") throw new Error("Invalid JSON file.");
      const updates = {};
      const importedDirtyIds = [];
      const skipped = [];
      const hasExplicitVoice =
        (typeof parsed.voice_language === "string" && parsed.voice_language.trim()) ||
        (typeof parsed.voice_preset === "string" && parsed.voice_preset.trim()) ||
        typeof parsed.cloud_tts_voice === "string";
      if (parsed.ui_mode === "anime" || parsed.ui_mode === "jarvis") {
        updates.ui_mode = parsed.ui_mode;
        if (!hasExplicitVoice) {
          setUiMode(parsed.ui_mode, { speakSample: false, persistToServer: false, announce: false });
        } else {
          state.uiMode = parsed.ui_mode;
          localStorage.setItem("jarvis_ui_mode", parsed.ui_mode);
          document.documentElement.dataset.theme = parsed.ui_mode === "anime" ? "anime" : "jarvis";
          if ($("cfg-ui-mode")) $("cfg-ui-mode").value = parsed.ui_mode;
          updateThemeToggleButton();
        }
      }
      if (typeof parsed.voice_language === "string" && parsed.voice_language.trim()) {
        const cleanLang = parsed.voice_language.trim();
        if (isAllowedSelectValue("cfg-voice-language", VALID_VOICE_LANGUAGES, cleanLang)) {
          updates.voice_language = cleanLang;
          state.voiceLanguage = cleanLang;
          localStorage.setItem("jarvis_voice_language", cleanLang);
          if ($("cfg-voice-language")) $("cfg-voice-language").value = cleanLang;
        } else {
          skipped.push("voice_language");
        }
      }
      if (typeof parsed.voice_preset === "string" && parsed.voice_preset.trim()) {
        const cleanPreset = parsed.voice_preset.trim().toLowerCase();
        if (isAllowedSelectValue("cfg-voice-preset", VALID_VOICE_PRESETS, cleanPreset)) {
          updates.voice_preset = cleanPreset;
          state.voicePreset = cleanPreset;
          localStorage.setItem("jarvis_voice_preset", cleanPreset);
          if ($("cfg-voice-preset")) $("cfg-voice-preset").value = cleanPreset;
        } else {
          skipped.push("voice_preset");
        }
      }
      if (typeof parsed.voice_name === "string") {
        state.selectedVoiceName = parsed.voice_name.trim();
        localStorage.setItem("jarvis_voice_name", state.selectedVoiceName);
      }
      if (typeof parsed.tts_provider === "string" && parsed.tts_provider.trim()) {
        const rawTts = parsed.tts_provider.trim().toLowerCase();
        const cleanTts = rawTts === "elevenlabs" ? "auto" : rawTts;
        if (isAllowedSelectValue("cfg-tts", VALID_TTS_PROVIDERS, cleanTts)) {
          updates.tts_provider = cleanTts;
          state.ttsBackendOverride = cleanTts;
          if ($("cfg-tts")) $("cfg-tts").value = cleanTts;
        } else {
          skipped.push("tts_provider");
        }
      }
      if (typeof parsed.lyria_model === "string" && parsed.lyria_model.trim()) {
        const cleanLyria = parsed.lyria_model.trim().toLowerCase();
        if (["lyria-4", "lyria-3.5", "lyria-3-clip-preview"].includes(cleanLyria)) {
          updates.lyria_model = cleanLyria;
          localStorage.setItem("jarvis_lyria_model", cleanLyria);
          if ($("cfg-lyria-model")) $("cfg-lyria-model").value = cleanLyria;
        } else {
          skipped.push("lyria_model");
        }
      }
      if (typeof parsed.music_source === "string" && (parsed.music_source === "youtube" || parsed.music_source === "spotify")) {
        localStorage.setItem("jarvis_music_source", parsed.music_source);
        if ($("cfg-music-source")) {
          $("cfg-music-source").value = parsed.music_source;
          $("cfg-music-source").dispatchEvent(new Event("change"));
        }
      }
      // Restore cloud_tts_voice AFTER setUiMode() so mode switching does not clear it.
      if (typeof parsed.cloud_tts_voice === "string") {
        const cleanCloudVoice = parsed.cloud_tts_voice.trim();
        updates.cloud_tts_voice = cleanCloudVoice;
        state.cloudTtsVoice = cleanCloudVoice;
        localStorage.setItem("jarvis_cloud_tts_voice", cleanCloudVoice);
      }
      if (typeof parsed.provider === "string" && parsed.provider.trim()) {
        const cleanProv = parsed.provider.trim().toLowerCase();
        if (isAllowedSelectValue("cfg-provider", VALID_PROVIDERS, cleanProv)) {
          updates.provider = cleanProv;
          importedDirtyIds.push("cfg-provider");
          if ($("cfg-provider")) $("cfg-provider").value = cleanProv;
        } else {
          skipped.push("provider");
        }
      }
      if (typeof parsed.model === "string") {
        updates.model = parsed.model.trim();
        importedDirtyIds.push("cfg-model");
        if ($("cfg-model")) $("cfg-model").value = updates.model;
      }
      if (typeof parsed.openai_base_url === "string") {
        updates.openai_base_url = parsed.openai_base_url.trim();
        importedDirtyIds.push("cfg-openai-base");
        if ($("cfg-openai-base")) $("cfg-openai-base").value = updates.openai_base_url;
      }
      if (typeof parsed.ollama_host === "string") {
        updates.ollama_host = parsed.ollama_host.trim();
        importedDirtyIds.push("cfg-ollama-host");
        if ($("cfg-ollama-host")) $("cfg-ollama-host").value = updates.ollama_host;
      }
      if (typeof parsed.wake_word === "string" && parsed.wake_word.trim()) {
        updates.wake_word = parsed.wake_word.trim();
        importedDirtyIds.push("cfg-wake-word");
        if ($("cfg-wake-word")) $("cfg-wake-word").value = updates.wake_word;
      }
      if (typeof parsed.user_name === "string" && parsed.user_name.trim()) {
        updates.user_name = parsed.user_name.trim();
        importedDirtyIds.push("cfg-user-name");
        if ($("cfg-user-name")) $("cfg-user-name").value = updates.user_name;
      }
      if (typeof parsed.user_city === "string" && parsed.user_city.trim()) {
        updates.user_city = parsed.user_city.trim();
        importedDirtyIds.push("cfg-user-city");
        if ($("cfg-user-city")) $("cfg-user-city").value = updates.user_city;
      }
      if (typeof parsed.speech_rate === "number" && Number.isFinite(parsed.speech_rate)) {
        const clampedRate = Math.max(0.75, Math.min(1.35, parsed.speech_rate));
        state.speechRate = clampedRate;
        localStorage.setItem("jarvis_speech_rate", String(clampedRate));
        if ($("cfg-speech-rate")) {
          $("cfg-speech-rate").value = String(clampedRate);
          syncRangePct($("cfg-speech-rate"));
          $("val-speech-rate").textContent = `${clampedRate.toFixed(2)}x`;
        }
      }
      if (typeof parsed.speech_pitch === "number" && Number.isFinite(parsed.speech_pitch)) {
        const clampedPitch = Math.max(0.65, Math.min(1.45, parsed.speech_pitch));
        state.speechPitch = clampedPitch;
        localStorage.setItem("jarvis_speech_pitch", String(clampedPitch));
        if ($("cfg-speech-pitch")) {
          $("cfg-speech-pitch").value = String(clampedPitch);
          syncRangePct($("cfg-speech-pitch"));
          $("val-speech-pitch").textContent = clampedPitch.toFixed(2);
        }
      }
      if (typeof parsed.auto_listen === "boolean") {
        state.autoListenAfterSpeak = parsed.auto_listen;
        if ($("cfg-auto-listen")) $("cfg-auto-listen").checked = parsed.auto_listen;
      }
      if (typeof parsed.remember_keys === "boolean") {
        state.rememberKeys = parsed.remember_keys;
        localStorage.setItem("jarvis_remember_keys", parsed.remember_keys ? "true" : "false");
        if ($("cfg-remember-keys")) $("cfg-remember-keys").checked = parsed.remember_keys;
        if (!parsed.remember_keys && window.confirm("Imported settings disable 'Remember API keys'. Delete saved device keys on this browser too?")) {
          clearSavedDeviceKeys();
          updateKeyStatusHints(state.config);
        }
      }
      const skipNote = skipped.length ? ` (skipped invalid: ${skipped.join(", ")})` : "";
      const doneMsg = `Imported settings (API keys are never exported/overwritten)${skipNote}.`;
      syncRecognitionLanguage();
      populateCloudVoices();
      loadVoices();
      if (Object.keys(updates).length) {
        if (sendConfigUpdate(updates, { kind: "prefs", clearDirty: importedDirtyIds, successToast: doneMsg }, { silentOffline: true })) {
          return;
        }
        const res = await fetch("/api/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updates),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          toast(`Could not apply imported settings: ${data.error || `HTTP ${res.status}`}`, "warn");
          return;
        }
        for (const id of importedDirtyIds) dirtyConfigFields.delete(id);
        applyConfigUI(data);
      }
      toast(doneMsg);
    } catch (err) {
      toast(`Could not import settings: ${err?.message || err}`, "warn");
    }
  });

  // ------------------------------------------------------------------
  // Persistent Studio Library (Lyria 4 direct + IndexedDB mirror)
  // ------------------------------------------------------------------
  const STUDIO_DB_NAME = "jarvis-studio-cache";
  const STUDIO_STORE_NAME = "tracks";
  const STUDIO_CACHE_MAX_TRACKS = 25;
  const STUDIO_CACHE_MAX_BYTES = 100 * 1024 * 1024;
  const studioBlobUrls = new Map();
  let studioDbPromise = null;
  let studioEditTrack = null;

  const elStudioLibList = $("studio-library-list");
  const elStudioLibCount = $("studio-library-count");
  const elStudioForm = $("form-studio-generate");
  const elStudioPrompt = $("input-studio-prompt");
  const elStudioModel = $("select-studio-model");
  const elStudioFormat = $("select-studio-format");
  const elStudioGenBtn = $("btn-studio-generate");
  const elStudioStatus = $("studio-gen-status");
  const elStudioEditBanner = $("studio-edit-banner");
  const elStudioEditLabel = $("studio-edit-label");
  const elStudioCancelEdit = $("btn-studio-cancel-edit");

  function openStudioDb() {
    if (studioDbPromise) return studioDbPromise;
    if (typeof indexedDB === "undefined") return Promise.resolve(null);
    studioDbPromise = new Promise((resolve) => {
      try {
        const req = indexedDB.open(STUDIO_DB_NAME, 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          if (!db.objectStoreNames.contains(STUDIO_STORE_NAME)) {
            db.createObjectStore(STUDIO_STORE_NAME, { keyPath: "id" });
          }
        };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
    return studioDbPromise;
  }

  async function idbGetAllStudioTracks() {
    const db = await openStudioDb();
    if (!db) return [];
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STUDIO_STORE_NAME, "readonly");
        const req = tx.objectStore(STUDIO_STORE_NAME).getAll();
        req.onsuccess = () => resolve(Array.isArray(req.result) ? req.result : []);
        req.onerror = () => resolve([]);
      } catch {
        resolve([]);
      }
    });
  }

  async function idbGetStudioTrack(trackId) {
    const db = await openStudioDb();
    if (!db || !trackId) return null;
    return new Promise((resolve) => {
      try {
        const tx = db.transaction(STUDIO_STORE_NAME, "readonly");
        const req = tx.objectStore(STUDIO_STORE_NAME).get(String(trackId));
        req.onsuccess = () => resolve(req.result || null);
        req.onerror = () => resolve(null);
      } catch {
        resolve(null);
      }
    });
  }

  async function idbPutStudioTrack(record) {
    const db = await openStudioDb();
    if (!db || !record?.id) return;
    await new Promise((resolve) => {
      try {
        const tx = db.transaction(STUDIO_STORE_NAME, "readwrite");
        tx.objectStore(STUDIO_STORE_NAME).put(record);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
    await pruneStudioCache();
  }

  async function idbDeleteStudioTrack(trackId) {
    const db = await openStudioDb();
    if (!db || !trackId) return;
    await new Promise((resolve) => {
      try {
        const tx = db.transaction(STUDIO_STORE_NAME, "readwrite");
        tx.objectStore(STUDIO_STORE_NAME).delete(String(trackId));
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
      } catch {
        resolve();
      }
    });
  }

  function revokeStudioBlobUrl(trackId) {
    const oldUrl = studioBlobUrls.get(trackId);
    if (oldUrl) {
      try { URL.revokeObjectURL(oldUrl); } catch {}
      studioBlobUrls.delete(trackId);
    }
  }

  async function pruneStudioCache() {
    const items = await idbGetAllStudioTracks();
    if (items.length <= STUDIO_CACHE_MAX_TRACKS) {
      const totalBytes = items.reduce((sum, item) => sum + (item?.blob?.size || Number(item?.size) || 0), 0);
      if (totalBytes <= STUDIO_CACHE_MAX_BYTES) return;
    }
    items.sort((a, b) => (Number(a?.created_at) || 0) - (Number(b?.created_at) || 0));
    let totalBytes = items.reduce((sum, item) => sum + (item?.blob?.size || Number(item?.size) || 0), 0);
    let count = items.length;
    for (const item of items) {
      if (count <= STUDIO_CACHE_MAX_TRACKS && totalBytes <= STUDIO_CACHE_MAX_BYTES) break;
      const sz = item?.blob?.size || Number(item?.size) || 0;
      revokeStudioBlobUrl(item.id);
      await idbDeleteStudioTrack(item.id);
      count -= 1;
      totalBytes -= sz;
    }
  }

  async function getStudioBlobUrl(trackId) {
    if (!trackId) return "";
    const cached = studioBlobUrls.get(trackId);
    if (cached) return cached;
    const rec = await idbGetStudioTrack(trackId);
    if (!rec?.blob || typeof URL?.createObjectURL !== "function") return "";
    try {
      const url = URL.createObjectURL(rec.blob);
      studioBlobUrls.set(trackId, url);
      return url;
    } catch {
      return "";
    }
  }

  window.JarvisStudioBlobFallback = (trackId) => getStudioBlobUrl(trackId);
  window.JarvisStudioDownloadFallback = (track) => downloadStudioTrack(track);

  async function cacheGeneratedTrackFromServer(rawTrack, preloadedBlob = null) {
    const tr = compactGeneratedTrack(rawTrack);
    if (!tr || !tr.id) return;
    try {
      let blob = preloadedBlob;
      if (!blob) {
        const res = await fetch(tr.stream_url, { cache: "no-store" });
        if (!res.ok) return;
        blob = await res.blob();
      }
      if (!blob || !blob.size) return;
      await idbPutStudioTrack({
        id: tr.id,
        title: tr.title,
        prompt: tr.prompt,
        model: tr.model,
        ext: tr.ext,
        mime_type: blob.type || tr.mime_type,
        size: blob.size || tr.size,
        lyrics: tr.lyrics,
        interaction_id: tr.interaction_id,
        parent_track_id: tr.parent_track_id,
        can_edit: tr.can_edit,
        stream_url: tr.stream_url,
        download_url: tr.download_url,
        created_at: tr.created_at || Math.floor(Date.now() / 1000),
        blob,
      });
    } catch {
      // Ignore storage quota or offline errors
    }
  }

  function safeTrackFilename(tr) {
    const slug = String(tr?.title || "jarvis-track")
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64) || "jarvis-track";
    const ext = String(tr?.ext || "mp3").toLowerCase() === "wav" ? "wav" : "mp3";
    return `${slug}.${ext}`;
  }

  async function playStudioTrack(tr) {
    if (!tr || !window.JarvisMusic?.playGenerated) return;
    if (tr.local_only) {
      const blobUrl = await getStudioBlobUrl(tr.id);
      if (!blobUrl) {
        toast("Audio copy expired on server and device cache.", "warn");
        return;
      }
      window.JarvisMusic.playGenerated({
        ...tr,
        playback_url: blobUrl,
        download_url: blobUrl,
        local_only: true,
      });
      return;
    }
    window.JarvisMusic.playGenerated(tr);
    // Warm device cache lazily so the track survives future Cloud Run cold starts.
    idbGetStudioTrack(tr.id).then((existing) => {
      if (!existing?.blob) cacheGeneratedTrackFromServer(tr);
    }).catch(() => {});
  }

  async function downloadStudioTrack(tr) {
    if (!tr) return;
    const filename = safeTrackFilename(tr);
    const triggerAnchor = (href) => {
      const a = document.createElement("a");
      a.href = href;
      a.download = filename;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
    };
    if (!tr.local_only && tr.download_url) {
      try {
        const probe = await fetch(tr.download_url, { cache: "no-store" });
        if (probe.ok) {
          const blob = await probe.blob();
          const url = URL.createObjectURL(blob);
          triggerAnchor(url);
          setTimeout(() => { try { URL.revokeObjectURL(url); } catch {} }, 10000);
          cacheGeneratedTrackFromServer(tr, blob).catch(() => {});
          return;
        }
      } catch {
        // Fall through to IndexedDB cached copy
      }
    }
    const blobUrl = await getStudioBlobUrl(tr.id);
    if (blobUrl) {
      triggerAnchor(blobUrl);
      toast("Downloaded cached copy from this device.");
      return;
    }
    toast("Track audio expired on server and device cache.", "warn");
  }

  function setStudioStatus(text, tone = "") {
    if (!elStudioStatus) return;
    const clean = String(text || "").trim();
    elStudioStatus.textContent = clean;
    elStudioStatus.classList.toggle("is-error", tone === "error");
    elStudioStatus.classList.toggle("is-ok", tone === "ok");
    elStudioStatus.hidden = !clean;
  }

  function syncStudioFormatAvailability() {
    if (!elStudioModel || !elStudioFormat) return;
    const isLyria4 = elStudioModel.value === "lyria-4";
    const wavOpt = elStudioFormat.querySelector('option[value="wav"]');
    if (wavOpt) wavOpt.disabled = !isLyria4;
    if (!isLyria4 && elStudioFormat.value === "wav") {
      elStudioFormat.value = "mp3";
    }
  }

  function exitStudioEditMode() {
    studioEditTrack = null;
    if (elStudioEditBanner) elStudioEditBanner.hidden = true;
    if (elStudioModel) elStudioModel.disabled = false;
    if (elStudioGenBtn && !elStudioGenBtn.disabled) elStudioGenBtn.textContent = "GENERATE";
    if (elStudioPrompt) elStudioPrompt.placeholder = "Describe a song (genre, mood, BPM, vocals, lyrics)…";
    syncStudioFormatAvailability();
  }

  function enterStudioEditMode(tr) {
    if (!tr?.id) return;
    studioEditTrack = tr;
    if (elStudioEditBanner) elStudioEditBanner.hidden = false;
    if (elStudioEditLabel) elStudioEditLabel.textContent = `Editing: ${tr.title}`;
    if (elStudioModel) {
      elStudioModel.value = "lyria-4";
      elStudioModel.disabled = true;
    }
    if (elStudioGenBtn && !elStudioGenBtn.disabled) elStudioGenBtn.textContent = "APPLY EDIT";
    if (elStudioPrompt) {
      elStudioPrompt.placeholder = "Describe changes (e.g. switch synth to electric guitar, extend ending by 30s)…";
      elStudioPrompt.focus();
    }
    syncStudioFormatAvailability();
  }

  function formatTrackBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${Math.round(n / 1024)} KB`;
    return n > 0 ? `${n} B` : "";
  }

  async function refreshStudioLibrary() {
    if (!elStudioLibList) return;
    const merged = new Map();

    // 1. Always load locally cached tracks first so songs persist across Cloud Run cold starts.
    const localItems = await idbGetAllStudioTracks();
    for (const rec of localItems) {
      const tr = compactGeneratedTrack(rec);
      if (!tr || !tr.id) continue;
      merged.set(tr.id, {
        ...tr,
        size: rec?.blob?.size || tr.size,
        local_only: true,
        has_blob: Boolean(rec?.blob),
      });
    }

    // 2. Overlay live server tracks when reachable.
    try {
      const res = await fetch("/api/music/generated", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        const serverItems = Array.isArray(data?.items) ? data.items : [];
        for (const raw of serverItems) {
          const tr = compactGeneratedTrack(raw);
          if (!tr || !tr.id) continue;
          const prev = merged.get(tr.id);
          merged.set(tr.id, {
            ...tr,
            local_only: false,
            has_blob: Boolean(prev?.has_blob),
          });
        }
      }
    } catch {
      // Keep locally cached tracks visible when offline
    }

    const items = Array.from(merged.values()).sort(
      (a, b) => (Number(b.created_at) || 0) - (Number(a.created_at) || 0),
    );
    if (elStudioLibCount) elStudioLibCount.textContent = String(items.length);

    if (!items.length) {
      elStudioLibList.innerHTML = '<p class="empty-hint">Generated Lyria 4 songs are saved here and cached on this device.</p>';
      return;
    }

    elStudioLibList.innerHTML = "";
    for (const tr of items) {
      const row = document.createElement("div");
      row.className = "data-row studio-lib-row";
      const top = document.createElement("div");
      top.className = "data-row-top";
      const title = document.createElement("span");
      title.className = "data-row-text";
      title.textContent = tr.title;
      const meta = document.createElement("span");
      meta.className = "panel-meta";
      meta.textContent = `${tr.model} · ${tr.ext.toUpperCase()}`;
      top.append(title, meta);

      const sub = document.createElement("div");
      sub.className = "studio-lib-meta";
      const tsParts = [];
      const sz = formatTrackBytes(tr.size);
      if (sz) tsParts.push(sz);
      if (tr.created_at) {
        try {
          tsParts.push(new Date(tr.created_at * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }));
        } catch {}
      }
      const infoSpan = document.createElement("span");
      infoSpan.textContent = tsParts.join(" · ");
      sub.appendChild(infoSpan);
      if (tr.local_only) {
        const badge = document.createElement("span");
        badge.className = "studio-lib-badge";
        badge.title = "Saved on this device after server restart";
        badge.textContent = "DEVICE CACHE";
        sub.appendChild(badge);
      }

      const acts = document.createElement("div");
      acts.className = "studio-lib-actions";
      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "mini-chip";
      playBtn.textContent = "PLAY";
      playBtn.disabled = tr.local_only && !tr.has_blob;
      playBtn.addEventListener("click", () => playStudioTrack(tr));

      const dlBtn = document.createElement("button");
      dlBtn.type = "button";
      dlBtn.className = "mini-chip";
      dlBtn.textContent = "DL";
      dlBtn.disabled = tr.local_only && !tr.has_blob;
      dlBtn.addEventListener("click", () => downloadStudioTrack(tr));
      acts.append(playBtn, dlBtn);

      if (tr.can_edit && !tr.local_only) {
        const remix = document.createElement("button");
        remix.type = "button";
        remix.className = "mini-chip";
        remix.textContent = "REMIX";
        remix.addEventListener("click", () => enterStudioEditMode(tr));
        acts.appendChild(remix);
      }

      const del = document.createElement("button");
      del.type = "button";
      del.className = "mini-chip danger";
      del.textContent = "DEL";
      del.addEventListener("click", async () => {
        if (!tr.local_only) {
          try {
            const r = await fetch(`/api/music/generated/${encodeURIComponent(tr.id)}`, { method: "DELETE" });
            if (!r.ok && r.status >= 500) {
              toast("Could not delete track from server — please retry.", "warn");
              return;
            }
          } catch {
            toast("Network error deleting track from server.", "warn");
            return;
          }
        }
        revokeStudioBlobUrl(tr.id);
        await idbDeleteStudioTrack(tr.id);
        if (state.activeGenTrack?.id === tr.id) state.activeGenTrack = null;
        if (studioEditTrack?.id === tr.id) exitStudioEditMode();
        refreshStudioLibrary();
      });
      acts.appendChild(del);
      row.append(top, sub, acts);
      elStudioLibList.appendChild(row);
    }
  }

  elStudioModel?.addEventListener("change", syncStudioFormatAvailability);
  elStudioCancelEdit?.addEventListener("click", exitStudioEditMode);
  syncStudioFormatAvailability();

  elStudioForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const promptText = String(elStudioPrompt?.value || "").trim();
    if (!promptText) {
      setStudioStatus("Describe the song or edit you want Lyria 4 to create.", "error");
      elStudioPrompt?.focus();
      return;
    }
    const editing = studioEditTrack;
    const model = editing ? "lyria-4" : String(elStudioModel?.value || "lyria-4");
    const outputFormat = model === "lyria-4" ? String(elStudioFormat?.value || "mp3") : "mp3";
    if (elStudioGenBtn) {
      elStudioGenBtn.disabled = true;
      elStudioGenBtn.textContent = editing ? "EDITING…" : "GENERATING…";
    }
    setStudioStatus(
      editing
        ? `Applying Lyria 4 edit to "${editing.title}"… this can take ~20–90 seconds.`
        : `Generating with ${model}… full songs can take ~20–90 seconds.`,
    );
    try {
      const payload = {
        prompt: promptText,
        model,
        output_format: outputFormat,
      };
      if (editing?.id) payload.previous_track_id = editing.id;
      const res = await fetch("/api/music/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data?.track) {
        const errMsg = String(data?.error || `Generation failed (HTTP ${res.status}).`);
        setStudioStatus(errMsg, "error");
        toast(errMsg.slice(0, 140), "warn", { dedupeKey: "lyria_error" });
        return;
      }
      const track = data.track;
      state.activeGenTrack = track;
      exitStudioEditMode();
      if (elStudioPrompt) elStudioPrompt.value = "";
      setStudioStatus(`Saved "${track.title}" to your Studio Library.`, "ok");
      await cacheGeneratedTrackFromServer(track);
      await refreshStudioLibrary();
      playStudioTrack(track);
      toast(`Generated "${track.title}" (${track.ext.toUpperCase()}).`);
    } catch (err) {
      const msg = `Could not reach Lyria 4 generator (${err?.message || err}).`;
      setStudioStatus(msg, "error");
      toast(msg, "warn", { dedupeKey: "lyria_error" });
    } finally {
      if (elStudioGenBtn) {
        elStudioGenBtn.disabled = false;
        elStudioGenBtn.textContent = studioEditTrack ? "APPLY EDIT" : "GENERATE";
      }
    }
  });

  $("btn-refresh-studio-library")?.addEventListener("click", refreshStudioLibrary);
  $("btn-drawer-systems")?.addEventListener("click", refreshStudioLibrary);

  // ------------------------------------------------------------------
  // Gemini Live Bidirectional Voice Toggle
  // ------------------------------------------------------------------
  const elBtnLiveVoice = $("btn-live-voice");
  function setLiveButtonActive(isOn) {
    if (!elBtnLiveVoice) return;
    elBtnLiveVoice.classList.toggle("is-active", Boolean(isOn));
    elBtnLiveVoice.setAttribute("aria-pressed", String(Boolean(isOn)));
  }
  elBtnLiveVoice?.addEventListener("click", async () => {
    if (!window.JarvisLiveVoice) {
      toast("Live voice module not loaded.", "warn");
      return;
    }
    if (window.JarvisLiveVoice.isActive()) {
      window.JarvisLiveVoice.stop();
      setLiveButtonActive(false);
      setHudState("idle", state.wakeWordEnabled ? idleWakeHint() : "Tap core or press Space to speak");
      return;
    }
    stopSpeaking();
    if (state.micActive || state.wakeWordEnabled) {
      state.micActive = false;
      state.wakeWordEnabled = false;
      stopRecognition();
      syncVoiceButtons();
    }
    let liveUserEl = null;
    let liveAsstEl = null;
    const started = await window.JarvisLiveVoice.start({
      onState: (mode, note) => {
        if (mode === "idle") {
          setLiveButtonActive(false);
          setHudState("idle", note || (state.wakeWordEnabled ? idleWakeHint() : "Tap core or press Space to speak"));
        } else {
          setLiveButtonActive(true);
          setHudState(mode, note || "Live voice active");
        }
      },
      onTranscript: (role, text) => {
        if (role === "user") {
          if (elInterim) elInterim.textContent = `“${text}”`;
          if (!liveUserEl) {
            appendUserMessage(text, "voice", { persist: true });
            liveUserEl = elTranscript?.lastElementChild?.querySelector(".msg-text") || null;
            liveAsstEl = null;
          } else {
            liveUserEl.textContent += ` ${text}`;
          }
        } else {
          if (!liveAsstEl) {
            const node = createAssistantNode();
            liveAsstEl = node.querySelector(".msg-text");
            liveUserEl = null;
          }
          if (liveAsstEl) liveAsstEl.textContent += text;
          scrollTranscript();
        }
      },
      onError: (msg) => {
        setLiveButtonActive(false);
        toast(msg || "Gemini Live voice unavailable.", "warn", { dedupeKey: "live-voice", durationMs: 5500 });
        addActivity(`Live voice: ${msg}`, "evt-warn");
      },
    });
    if (!started) setLiveButtonActive(false);
  });

  // ------------------------------------------------------------------
  // Background Web Push Notifications (VAPID)
  // ------------------------------------------------------------------
  const elBtnPushToggle = $("btn-push-toggle");
  const elBtnPushTest = $("btn-push-test");
  const elPushStatus = $("cfg-push-status");

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const b64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const raw = atob(b64);
    const out = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  async function refreshPushStatus() {
    if (!elBtnPushToggle || !elPushStatus) return;
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
      elBtnPushToggle.disabled = true;
      elPushStatus.textContent = "Web Push is not supported in this browser.";
      return;
    }
    try {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      elBtnPushToggle.textContent = sub ? "DISABLE PUSH" : "ENABLE PUSH";
      if (elBtnPushTest) elBtnPushTest.hidden = !sub;
      elPushStatus.textContent = sub
        ? "Push alerts enabled on this device for due reminders."
        : "Get due reminder notifications even when the HUD tab is closed (VAPID Web Push).";
    } catch {
      // ignore
    }
  }

  elBtnPushToggle?.addEventListener("click", async () => {
    try {
      const reg = await navigator.serviceWorker.ready;
      const existing = await reg.pushManager.getSubscription();
      if (existing) {
        const endpoint = existing.endpoint;
        await existing.unsubscribe();
        await fetch("/api/push/subscribe", {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ endpoint }),
        });
        toast("Background push notifications disabled.");
        refreshPushStatus();
        return;
      }
      const perm = await Notification.requestPermission();
      if (perm !== "granted") {
        toast("Notification permission denied in browser settings.", "warn");
        return;
      }
      const keyRes = await fetch("/api/push/vapid-public-key", { cache: "no-store" });
      const keyData = await keyRes.json();
      if (!keyRes.ok || !keyData?.public_key) {
        throw new Error("Could not fetch VAPID public key.");
      }
      const sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(keyData.public_key),
      });
      const subRes = await fetch("/api/push/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sub.toJSON()),
      });
      if (!subRes.ok) throw new Error("Server rejected push subscription.");
      toast("Background push notifications enabled!");
      refreshPushStatus();
    } catch (err) {
      toast(`Push setup failed: ${err?.message || err}`, "warn");
    }
  });

  elBtnPushTest?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/push/test", { method: "POST" });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) toast("Test push sent — check your notifications!");
      else toast(data.error || `Push test failed (HTTP ${res.status}).`, "warn");
    } catch (err) {
      toast(`Push test failed: ${err?.message || err}`, "warn");
    }
  });

  // ------------------------------------------------------------------
  // Local Desktop Companion Agent Pairing UI
  // ------------------------------------------------------------------
  const elBtnCompPair = $("btn-companion-pair");
  const elBtnCompRevoke = $("btn-companion-revoke");
  const elCompStatus = $("cfg-companion-status");
  const elCompCmdWrap = $("companion-cmd-wrap");
  const elCompCmdCode = $("companion-cmd-code");

  async function refreshCompanionStatus() {
    if (!elCompStatus) return;
    try {
      const res = await fetch("/api/companion/status", { cache: "no-store" });
      if (!res.ok) return;
      const st = await res.json();
      if (elBtnCompRevoke) elBtnCompRevoke.hidden = !st.paired;
      if (st.connected) {
        elCompStatus.textContent = `Connected: ${st.hostname || "PC"} (${st.os || "desktop"}) — ready for app, media, clipboard, and file tools.`;
      } else if (st.paired) {
        elCompStatus.textContent = "Pairing token active — waiting for companion daemon connection.";
      } else {
        elCompStatus.textContent = "Run the lightweight companion daemon on your computer to launch apps, control media, read clipboard, or inspect files safely.";
      }
    } catch {
      // ignore
    }
  }

  elBtnCompPair?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/companion/pair", { method: "POST" });
      const data = await res.json();
      if (!res.ok || !data.command) throw new Error(data.error || "Could not create pairing token.");
      if (elCompCmdCode) elCompCmdCode.textContent = data.command;
      if (elCompCmdWrap) elCompCmdWrap.hidden = false;
      if (elBtnCompRevoke) elBtnCompRevoke.hidden = false;
      if (elCompStatus) elCompStatus.textContent = "Token generated (shown once) — run the command below on your computer.";
      toast("Companion pairing command generated.");
    } catch (err) {
      toast(`Pairing failed: ${err?.message || err}`, "warn");
    }
  });

  $("btn-copy-companion-cmd")?.addEventListener("click", () => {
    const cmd = elCompCmdCode?.textContent || "";
    if (!cmd) return;
    const ok = copyTextReliable(cmd, {
      onAsyncDone: (asyncOk) => {
        if (asyncOk) toast("Companion command copied!");
        else toast("Select the command above and copy manually.", "warn");
      },
    });
    if (ok === true) toast("Companion command copied!");
    else if (ok === false) toast("Select the command above and copy manually.", "warn");
  });

  elBtnCompRevoke?.addEventListener("click", async () => {
    const res = await fetch("/api/companion/pair", { method: "DELETE" });
    if (res.ok) {
      if (elCompCmdWrap) elCompCmdWrap.hidden = true;
      if (elCompCmdCode) elCompCmdCode.textContent = "";
      toast("Companion pairing token revoked.");
      refreshCompanionStatus();
    }
  });

  // ------------------------------------------------------------------
  // Zero-Knowledge Encrypted Cloud Key Vault (Firestore)
  // ------------------------------------------------------------------
  const elVaultStatus = $("cfg-vault-status");
  $("btn-vault-save")?.addEventListener("click", async () => {
    if (!window.JarvisCloud?.saveKeyVault) {
      toast("Sign in with Google to use the encrypted cloud vault.", "warn");
      return;
    }
    if (!window.crypto?.subtle) {
      toast("Encrypted vault requires HTTPS (or localhost).", "warn");
      return;
    }
    const saved = loadSavedDeviceKeys();
    const hasAny = Object.values(saved.provider_keys || {}).some(Boolean) || Boolean(saved.tavily_api_key);
    if (!hasAny) {
      toast("No saved device API keys to upload yet.", "warn");
      return;
    }
    const passphrase = window.prompt("Create a vault passphrase (at least 8 chars) to encrypt your keys before saving to Firestore:");
    if (!passphrase || passphrase.length < 8) {
      if (passphrase !== null) toast("Cancelled — passphrase must be at least 8 characters.", "warn");
      return;
    }
    try {
      const salt = crypto.getRandomValues(new Uint8Array(16));
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const iterations = 210000;
      const key = await deriveAesKey(passphrase, salt, iterations);
      const plaintext = new TextEncoder().encode(JSON.stringify(saved));
      const cipherBuf = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext);
      const bundle = JSON.stringify({
        format: "jarvis-encrypted-keys-v1",
        kdf: `PBKDF2-SHA256-${iterations}`,
        cipher: "AES-GCM-256",
        salt: bytesToBase64(salt),
        iv: bytesToBase64(iv),
        ciphertext: bytesToBase64(new Uint8Array(cipherBuf)),
      });
      await window.JarvisCloud.saveKeyVault(bundle);
      if ($("btn-vault-delete")) $("btn-vault-delete").hidden = false;
      if (elVaultStatus) elVaultStatus.textContent = "Encrypted vault saved to Firestore (passphrase never leaves this browser).";
      toast("Encrypted API key vault synced to Firestore.");
    } catch (err) {
      toast(`Vault save failed: ${err?.message || err}`, "warn");
    }
  });

  $("btn-vault-load")?.addEventListener("click", async () => {
    if (!window.JarvisCloud?.loadKeyVault) {
      toast("Sign in with Google to unlock your cloud vault.", "warn");
      return;
    }
    if (!window.crypto?.subtle) {
      toast("Encrypted vault requires HTTPS (or localhost).", "warn");
      return;
    }
    try {
      const docData = await window.JarvisCloud.loadKeyVault();
      if (!docData?.bundle) {
        toast("No encrypted key vault found for this Google account.", "warn");
        return;
      }
      const passphrase = window.prompt("Enter your vault passphrase to decrypt and restore keys on this device:");
      if (!passphrase) return;
      const bundle = JSON.parse(docData.bundle);
      const kdfMatch = String(bundle.kdf || "").match(/PBKDF2-SHA256-(\d+)$/i);
      const safeIter = Math.max(100000, Math.min(1000000, kdfMatch ? Number(kdfMatch[1]) : 100000));
      const key = await deriveAesKey(passphrase, base64ToBytes(bundle.salt), safeIter);
      const plainBuf = await crypto.subtle.decrypt(
        { name: "AES-GCM", iv: base64ToBytes(bundle.iv) },
        key,
        base64ToBytes(bundle.ciphertext),
      );
      const restored = JSON.parse(new TextDecoder().decode(plainBuf));
      const cleaned = sanitizeDeviceKeys(restored);
      state.rememberKeys = true;
      localStorage.setItem("jarvis_remember_keys", "true");
      if ($("cfg-remember-keys")) $("cfg-remember-keys").checked = true;
      localStorage.setItem(DEVICE_KEYS_STORAGE_KEY, JSON.stringify(cleaned));
      state.failedSilentSyncLlmMap = {};
      state.failedSilentSyncTavily = "";
      state.lastKeySyncAt = 0;
      syncSavedDeviceKeysIfMissing(state.config);
      updateKeyStatusHints(state.config);
      if ($("btn-vault-delete")) $("btn-vault-delete").hidden = false;
      if (elVaultStatus) elVaultStatus.textContent = "Cloud vault unlocked and keys restored on this device.";
      toast("Cloud key vault decrypted and restored!");
    } catch {
      toast("Could not unlock vault — check your passphrase or Firestore rules.", "warn");
    }
  });

  $("btn-vault-delete")?.addEventListener("click", async () => {
    if (!window.JarvisCloud?.deleteKeyVault) return;
    if (!window.confirm("Delete your encrypted API key vault from Firestore?")) return;
    try {
      await window.JarvisCloud.deleteKeyVault();
      if ($("btn-vault-delete")) $("btn-vault-delete").hidden = true;
      if (elVaultStatus) elVaultStatus.textContent = "Encrypted vault deleted from Firestore.";
      toast("Encrypted key vault deleted.");
    } catch (err) {
      toast(`Could not delete vault: ${err?.message || err}`, "warn");
    }
  });

  $("btn-settings")?.addEventListener("click", () => {
    refreshPushStatus();
    refreshCompanionStatus();
  });

  // Boot — scrub any legacy ElevenLabs storage key and poisoned Classic Mode Japanese/auto language
  try {
    localStorage.removeItem("jarvis_elevenlabs_model");
  } catch {
    // ignore
  }
  const storedClassicLang = (localStorage.getItem("jarvis_jarvis_lang") || "").trim().toLowerCase();
  if (storedClassicLang && (storedClassicLang.startsWith("ja") || storedClassicLang === "auto")) {
    localStorage.removeItem("jarvis_jarvis_lang");
  }
  const storedAnimeLang = (localStorage.getItem("jarvis_anime_lang") || "").trim().toLowerCase();
  if (storedAnimeLang && !storedAnimeLang.startsWith("ja")) {
    localStorage.removeItem("jarvis_anime_lang");
  }
  if (state.uiMode === "jarvis" && (state.voiceLanguage || "").toLowerCase().startsWith("ja") && storedClassicLang.startsWith("ja")) {
    state.voiceLanguage = "en-GB";
    localStorage.setItem("jarvis_voice_language", "en-GB");
    localStorage.setItem("jarvis_jarvis_lang", "en-GB");
  }
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
    });
  }
  updateThemeToggleButton();
  syncVoiceButtons();
  restoreChatHistory();
  refreshStudioLibrary();
  startVoiceWaveLoop();
  connectWS();
})();
