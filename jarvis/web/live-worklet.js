/* Off-main-thread PCM16 microphone capture processor for Gemini Live Voice. */
class JarvisPcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._targetRate = 16000;
    this._buffer = [];
    this._chunkSize = 1024;
  }

  _downsampleAndPack(floatSamples) {
    const inRate = sampleRate || 48000;
    let outLen = floatSamples.length;
    let outRate = inRate;
    let samples = floatSamples;

    if (inRate > this._targetRate) {
      const ratio = inRate / this._targetRate;
      outLen = Math.floor(floatSamples.length / ratio);
      const averaged = new Float32Array(outLen);
      for (let i = 0; i < outLen; i++) {
        const start = Math.floor(i * ratio);
        const end = Math.min(floatSamples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
        let sum = 0;
        for (let j = start; j < end; j++) sum += floatSamples[j];
        averaged[i] = sum / (end - start);
      }
      samples = averaged;
      outRate = this._targetRate;
    }

    const pcm = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    return { pcm, sampleRate: outRate };
  }

  process(inputs) {
    const channel = inputs?.[0]?.[0];
    if (!channel || !channel.length) return true;
    for (let i = 0; i < channel.length; i++) {
      this._buffer.push(channel[i]);
    }
    if (this._buffer.length >= this._chunkSize) {
      const chunk = new Float32Array(this._buffer);
      this._buffer.length = 0;
      const packed = this._downsampleAndPack(chunk);
      if (packed.pcm.length > 0) {
        this.port.postMessage(packed, [packed.pcm.buffer]);
      }
    }
    return true;
  }
}

registerProcessor("jarvis-pcm-capture", JarvisPcmCaptureProcessor);
