/* Bidirectional Gemini Live Voice client (PCM16 16kHz mic -> /ws/live -> 24kHz audio playback + barge-in). */
(() => {
  "use strict";

  const INPUT_RATE = 16000;
  const OUTPUT_RATE = 24000;

  let ws = null;
  let active = false;
  let micStream = null;
  let inCtx = null;
  let outCtx = null;
  let processor = null;
  let sourceNode = null;
  let nextPlayTime = 0;
  let playingSources = [];
  let callbacks = {
    onState: () => {},
    onTranscript: () => {},
    onError: () => {},
  };

  function floatToPcm16Base64(floatSamples, inRate) {
    let samples = floatSamples;
    if (inRate !== INPUT_RATE && inRate > INPUT_RATE) {
      const ratio = inRate / INPUT_RATE;
      const outLen = Math.floor(floatSamples.length / ratio);
      samples = new Float32Array(outLen);
      for (let i = 0; i < outLen; i++) {
        samples[i] = floatSamples[Math.floor(i * ratio)];
      }
    }
    const pcm = new Int16Array(samples.length);
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const bytes = new Uint8Array(pcm.buffer);
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }

  function stopScheduledPlayback() {
    for (const src of playingSources) {
      try {
        src.stop();
        src.disconnect();
      } catch {
        // ignore
      }
    }
    playingSources = [];
    if (outCtx) {
      nextPlayTime = outCtx.currentTime;
    }
  }

  function queuePcm24Base64(b64, sampleRate = OUTPUT_RATE) {
    if (!outCtx) {
      outCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate });
    }
    if (outCtx.state === "suspended") {
      outCtx.resume().catch(() => {});
    }
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const sampleCount = Math.floor(bytes.byteLength / 2);
    if (!sampleCount) return;
    const view = new DataView(bytes.buffer, bytes.byteOffset, sampleCount * 2);
    const audioBuf = outCtx.createBuffer(1, sampleCount, sampleRate);
    const channel = audioBuf.getChannelData(0);
    for (let i = 0; i < sampleCount; i++) {
      channel[i] = view.getInt16(i * 2, true) / 32768;
    }
    const src = outCtx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(outCtx.destination);
    const startAt = Math.max(outCtx.currentTime + 0.02, nextPlayTime);
    src.start(startAt);
    nextPlayTime = startAt + audioBuf.duration;
    playingSources.push(src);
    src.onended = () => {
      playingSources = playingSources.filter((s) => s !== src);
      if (!playingSources.length && active) {
        callbacks.onState("listening", "Live voice active — speak anytime");
      }
    };
    callbacks.onState("speaking", "Gemini Live speaking — interrupt anytime");
  }

  function cleanupAudioAndSocket() {
    stopScheduledPlayback();
    if (processor) {
      try { processor.disconnect(); } catch {}
      processor.onaudioprocess = null;
      processor = null;
    }
    if (sourceNode) {
      try { sourceNode.disconnect(); } catch {}
      sourceNode = null;
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => {
        try { t.stop(); } catch {}
      });
      micStream = null;
    }
    if (inCtx) {
      inCtx.close().catch(() => {});
      inCtx = null;
    }
    if (ws) {
      const old = ws;
      ws = null;
      try {
        if (old.readyState === WebSocket.OPEN) old.send(JSON.stringify({ type: "stop" }));
        old.close();
      } catch {}
    }
    active = false;
  }

  async function start(opts = {}) {
    if (active) return true;
    callbacks = { ...callbacks, ...opts };
    if (!navigator.mediaDevices?.getUserMedia) {
      callbacks.onError("Microphone streaming is unavailable in this browser.");
      return false;
    }
    callbacks.onState("thinking", "Connecting Gemini Live voice…");
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });
    } catch (err) {
      callbacks.onError(`Microphone permission required for Live voice: ${err?.message || err}`);
      callbacks.onState("idle", "");
      return false;
    }

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${proto}://${window.location.host}/ws/live`);
    ws = socket;
    active = true;

    let ready = false;
    let receivedError = false;
    socket.onmessage = (evt) => {
      let msg;
      try {
        msg = JSON.parse(evt.data);
      } catch {
        return;
      }
      if (msg.type === "ready") {
        ready = true;
        callbacks.onState("listening", `Live active (${msg.voice || "audio"}) — speak anytime`);
        beginMicCapture(socket);
      } else if (msg.type === "audio" && msg.data) {
        queuePcm24Base64(msg.data, Number(msg.sample_rate) || OUTPUT_RATE);
      } else if (msg.type === "interrupted") {
        stopScheduledPlayback();
        callbacks.onState("listening", "Interrupted — listening");
      } else if (msg.type === "input_transcript" && msg.text) {
        callbacks.onTranscript("user", msg.text);
      } else if (msg.type === "output_transcript" && msg.text) {
        callbacks.onTranscript("assistant", msg.text);
      } else if (msg.type === "status" && msg.message) {
        callbacks.onState("listening", String(msg.message));
      } else if (msg.type === "turn_complete") {
        if (msg.interaction_status === "IN_PROGRESS") {
          callbacks.onState("thinking", "Thinking…");
        } else if (!playingSources.length && active) {
          callbacks.onState("listening", "Live active — speak anytime");
        }
      } else if (msg.type === "error") {
        receivedError = true;
        callbacks.onError(msg.message || "Gemini Live voice error.");
        stop();
      }
    };

    socket.onerror = () => {
      if (!receivedError) {
        receivedError = true;
        callbacks.onError("Could not connect to Gemini Live voice socket.");
      }
    };

    socket.onclose = (evt) => {
      if (active) {
        cleanupAudioAndSocket();
        if (!ready && !receivedError && evt?.reason) {
          callbacks.onError(`Live session closed: ${evt.reason}`);
        }
        callbacks.onState("idle", ready ? "Live voice ended" : "");
      }
    };

    return true;
  }

  function beginMicCapture(socket) {
    if (!micStream || !active) return;
    inCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (inCtx.state === "suspended") inCtx.resume().catch(() => {});
    sourceNode = inCtx.createMediaStreamSource(micStream);
    processor = inCtx.createScriptProcessor(2048, 1, 1);
    const inRate = inCtx.sampleRate || 48000;
    processor.onaudioprocess = (ev) => {
      if (!active || !socket || socket.readyState !== WebSocket.OPEN) return;
      const input = ev.inputBuffer.getChannelData(0);
      const b64 = floatToPcm16Base64(input, inRate);
      socket.send(JSON.stringify({ type: "audio", data: b64, sample_rate: INPUT_RATE }));
    };
    sourceNode.connect(processor);
    processor.connect(inCtx.destination);
  }

  function stop() {
    if (!active && !ws) return;
    cleanupAudioAndSocket();
    callbacks.onState("idle", "");
  }

  function sendText(text) {
    if (active && ws && ws.readyState === WebSocket.OPEN && text) {
      ws.send(JSON.stringify({ type: "text", text: String(text) }));
      return true;
    }
    return false;
  }

  window.JarvisLiveVoice = {
    isActive: () => active,
    start,
    stop,
    toggle: (opts) => (active ? (stop(), false) : start(opts)),
    sendText,
  };
})();
