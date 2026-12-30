/* Bidirectional Gemini Live Voice client (AudioWorklet PCM16 mic -> /ws/live -> 24kHz audio playback + barge-in). */
(() => {
  "use strict";

  const INPUT_RATE = 16000;
  const OUTPUT_RATE = 24000;

  let ws = null;
  let active = false;
  let micStream = null;
  let inCtx = null;
  let outCtx = null;
  let workletNode = null;
  let processor = null;
  let sourceNode = null;
  let nextPlayTime = 0;
  let playingSources = [];
  let callbacks = {
    onState: () => {},
    onTranscript: () => {},
    onError: () => {},
  };

  function pcm16BytesToBase64(bytes) {
    const chunk = 0x8000;
    const parts = [];
    for (let i = 0; i < bytes.length; i += chunk) {
      parts.push(String.fromCharCode.apply(null, bytes.subarray(i, i + chunk)));
    }
    return btoa(parts.join(""));
  }

  function floatToPcm16Packet(floatSamples, inRate) {
    let samples = floatSamples;
    let outRate = inRate || INPUT_RATE;
    if (outRate > INPUT_RATE) {
      const ratio = outRate / INPUT_RATE;
      const outLen = Math.floor(floatSamples.length / ratio);
      const averaged = new Float32Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const start = Math.floor(i * ratio);
        const end = Math.min(floatSamples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
        let sum = 0;
        for (let j = start; j < end; j++) sum += floatSamples[j];
        averaged[i] = sum / (end - start);
      }
      samples = averaged;
      outRate = INPUT_RATE;
    }
    const pcm = new Int16Array(samples.length);
    for (let i = 0; i < samples.length; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return {
      data: pcm16BytesToBase64(new Uint8Array(pcm.buffer)),
      sampleRate: Math.max(8000, Math.min(48000, Math.round(outRate))),
    };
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

  function cleanupAudioAndSocket({ sendStop = true } = {}) {
    stopScheduledPlayback();
    if (workletNode) {
      try {
        workletNode.port.onmessage = null;
        workletNode.disconnect();
      } catch {}
      workletNode = null;
    }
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
    if (outCtx) {
      outCtx.close().catch(() => {});
      outCtx = null;
      nextPlayTime = 0;
    }
    if (ws) {
      const old = ws;
      ws = null;
      try {
        if (sendStop && old.readyState === WebSocket.OPEN) old.send(JSON.stringify({ type: "stop" }));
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
      } else if (msg.type === "turn_complete" || msg.type === "interaction_status") {
        if (msg.interaction_status === "IN_PROGRESS") {
          callbacks.onState("thinking", "Thinking…");
        } else if (msg.type === "turn_complete" && !playingSources.length && active) {
          callbacks.onState("listening", "Live active — speak anytime");
        }
      } else if (msg.type === "error") {
        receivedError = true;
        callbacks.onError(msg.message || "Gemini Live voice error.");
        stop({ sendStop: false });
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
        cleanupAudioAndSocket({ sendStop: false });
        if (!ready && !receivedError && evt?.reason) {
          callbacks.onError(`Live session closed: ${evt.reason}`);
        }
        callbacks.onState("idle", ready ? "Live voice ended" : "");
      }
    };

    return true;
  }

  async function beginMicCapture(socket) {
    if (!micStream || !active) return;
    inCtx = new (window.AudioContext || window.webkitAudioContext)();
    if (inCtx.state === "suspended") await inCtx.resume().catch(() => {});
    if (!active || !micStream || !inCtx) return;
    sourceNode = inCtx.createMediaStreamSource(micStream);

    if (inCtx.audioWorklet && typeof AudioWorkletNode !== "undefined") {
      try {
        await inCtx.audioWorklet.addModule("/static/live-worklet.js?v=1");
        if (!active || !inCtx || !sourceNode) return;
        const node = new AudioWorkletNode(inCtx, "jarvis-pcm-capture", {
          numberOfInputs: 1,
          numberOfOutputs: 0,
        });
        node.port.onmessage = (ev) => {
          if (!active || !socket || socket.readyState !== WebSocket.OPEN) return;
          const pcm = ev.data?.pcm;
          if (!pcm || !pcm.length) return;
          const sr = Math.max(8000, Math.min(48000, Math.round(Number(ev.data.sampleRate) || INPUT_RATE)));
          const b64 = pcm16BytesToBase64(new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength));
          socket.send(JSON.stringify({ type: "audio", data: b64, sample_rate: sr }));
        };
        workletNode = node;
        sourceNode.connect(node);
        return;
      } catch {
        // Fall back to ScriptProcessorNode below if AudioWorklet fails to load.
      }
    }

    if (!active || !inCtx || !sourceNode) return;
    processor = inCtx.createScriptProcessor(2048, 1, 1);
    const inRate = inCtx.sampleRate || 48000;
    processor.onaudioprocess = (ev) => {
      if (!active || !socket || socket.readyState !== WebSocket.OPEN) return;
      const input = ev.inputBuffer.getChannelData(0);
      const pkt = floatToPcm16Packet(input, inRate);
      socket.send(JSON.stringify({ type: "audio", data: pkt.data, sample_rate: pkt.sampleRate }));
    };
    sourceNode.connect(processor);
    processor.connect(inCtx.destination);
  }

  function stop({ sendStop = true } = {}) {
    if (!active && !ws) return;
    cleanupAudioAndSocket({ sendStop });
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
