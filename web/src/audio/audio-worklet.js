/* AudioWorklet processor that forwards mono PCM frames to the main thread. */
class LinguaTwPcmCollector extends AudioWorkletProcessor {
  process(inputs) {
    const input = inputs[0];
    const channel = input && input[0];
    if (channel && channel.length > 0) {
      this.port.postMessage(channel.slice());
    }
    return true;
  }
}

registerProcessor('linguatw-pcm-collector', LinguaTwPcmCollector);

/**
 * Live-mode processor: aggregates arbitrary render-quantum input into exact
 * 20 ms mono frames at the AudioContext's actual sample rate and posts each
 * frame to the main thread for VAD. Nothing is persisted or synthesized here.
 */
class LinguaTwLiveFrames extends AudioWorkletProcessor {
  constructor() {
    super();
    this.frameSize = Math.max(1, Math.round(sampleRate * 0.02));
    this.frame = new Float32Array(this.frameSize);
    this.filled = 0;
  }

  process(inputs) {
    const input = inputs[0];
    const channel = input && input[0];
    if (!channel || channel.length === 0) {
      return true;
    }
    let index = 0;
    while (index < channel.length) {
      const needed = this.frameSize - this.filled;
      const take = Math.min(needed, channel.length - index);
      this.frame.set(channel.subarray(index, index + take), this.filled);
      this.filled += take;
      index += take;
      if (this.filled === this.frameSize) {
        this.port.postMessage(this.frame.slice());
        this.filled = 0;
      }
    }
    return true;
  }
}

registerProcessor('linguatw-live-frames', LinguaTwLiveFrames);
