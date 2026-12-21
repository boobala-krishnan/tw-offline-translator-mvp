import {
  RecorderError,
  getAudioContextConstructor,
  mapGetUserMediaError,
} from './recorder';
import {
  TARGET_SAMPLE_RATE,
  encodeWavBlob,
  resampleLinear,
} from './wav';
import { VadSegmenter, type VadSegment } from './vad';

/** Client-side hard limit for any live WAV sent to /audio. */
export const MAX_LIVE_SEGMENT_SECONDS = 8;
const MAX_LIVE_WAV_SAMPLES = MAX_LIVE_SEGMENT_SECONDS * TARGET_SAMPLE_RATE;

export interface LiveSegment {
  clientSegmentId: string;
  /** 0-based emission sequence within the live session; skipped segments keep their sequence. */
  sequence: number;
  /** Released (set to null) by the queue after upload or discard. */
  blob: Blob | null;
  activeSpeechMs: number;
  durationMs: number;
  /** Session elapsed time when the segment ended (before upload). */
  sessionElapsedMs: number;
}

export interface LiveCaptureHandlers {
  onSegment: (segment: LiveSegment) => void;
  /** Invoked when the microphone track ends unexpectedly (not after stop/cancel). */
  onEnded?: () => void;
  /** Invoked if a captured segment cannot be encoded. */
  onError?: (error: RecorderError) => void;
}

export interface LiveCaptureOptions extends LiveCaptureHandlers {
  sessionId: string;
}

export interface LiveCapture {
  readonly sessionId: string;
  readonly sampleRate: number;
  /**
   * Manual Stop: release the microphone immediately, flush the current
   * utterance when it has enough active speech, and wait for flushed segments
   * to be encoded and handed to onSegment. Does not touch the upload queue.
   */
  stop(): Promise<void>;
  /** Cancel: release the microphone immediately and discard all in-flight work. */
  cancel(): Promise<void>;
}

export type StartLiveCapture = (options: LiveCaptureOptions) => Promise<LiveCapture>;

/** Create an ASCII session id safe for client_segment_id (^[A-Za-z0-9_-]{1,64}$). */
export function createLiveSessionId(): string {
  return `s${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

export function liveSegmentId(sessionId: string, sequence: number): string {
  return `live-${sessionId}-${sequence}`;
}

async function resampleSegment(samples: Float32Array, sourceRate: number): Promise<Float32Array> {
  if (sourceRate === TARGET_SAMPLE_RATE) {
    return samples;
  }
  const OfflineCtor = typeof window !== 'undefined' ? window.OfflineAudioContext : undefined;
  if (OfflineCtor && samples.length > 0) {
    try {
      const targetLength = Math.max(
        1,
        Math.ceil((samples.length * TARGET_SAMPLE_RATE) / sourceRate),
      );
      const offline = new OfflineCtor(1, targetLength, TARGET_SAMPLE_RATE);
      const buffer = offline.createBuffer(1, samples.length, sourceRate);
      const channelData = new Float32Array(samples.length);
      channelData.set(samples);
      buffer.copyToChannel(channelData, 0);
      const player = offline.createBufferSource();
      player.buffer = buffer;
      player.connect(offline.destination);
      player.start();
      const rendered = await offline.startRendering();
      return rendered.getChannelData(0).slice();
    } catch {
      // Fall back to the pure resampler below.
    }
  }
  return resampleLinear(samples, sourceRate, TARGET_SAMPLE_RATE);
}

/**
 * Live capture path: microphone -> AudioWorklet 20 ms frames -> VadSegmenter
 * -> 16 kHz mono 16-bit WAV -> onSegment. Separate from the Single clip
 * recorder. Always releases the stream, nodes, and AudioContext on stop,
 * cancel, setup failure, or microphone end.
 */
export async function startLiveCapture(options: LiveCaptureOptions): Promise<LiveCapture> {
  const { sessionId, onSegment, onEnded, onError } = options;
  if (typeof window !== 'undefined' && window.isSecureContext === false) {
    throw new RecorderError('insecure_context', 'Microphone access requires HTTPS or localhost.');
  }
  const mediaDevices = typeof navigator !== 'undefined' ? navigator.mediaDevices : undefined;
  if (!mediaDevices?.getUserMedia) {
    throw new RecorderError('unsupported_browser', 'Microphone capture is not supported in this browser.');
  }
  const AudioContextCtor = getAudioContextConstructor();
  if (!AudioContextCtor) {
    throw new RecorderError('unsupported_browser', 'Web Audio is not supported in this browser.');
  }

  // Create/resume the context synchronously in the Start click handler before
  // awaiting getUserMedia, so mobile autoplay policies allow it.
  let context: AudioContext;
  let resumePromise: Promise<void>;
  try {
    context = new AudioContextCtor();
    resumePromise = context.state === 'suspended' ? context.resume() : Promise.resolve();
    // Mark handled while getUserMedia is pending; the setup try block still
    // awaits the original rejection.
    void resumePromise.catch(() => undefined);
  } catch {
    throw new RecorderError('recording_failed', 'Audio capture could not be started.');
  }

  const closeContext = async (ctx: AudioContext | null): Promise<void> => {
    if (ctx && ctx.state !== 'closed') {
      try {
        await ctx.close();
      } catch {
        // Context already closing.
      }
    }
  };

  let stream: MediaStream;
  try {
    stream = await mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: false,
      },
    });
  } catch (error) {
    await closeContext(context);
    throw mapGetUserMediaError(error);
  }

  let source: MediaStreamAudioSourceNode | null = null;
  let collector: AudioWorkletNode | null = null;
  let sink: GainNode | null = null;
  let released = false;
  let stopping = false;
  let cancelled = false;
  let micEnded = false;
  let nextSequence = 0;
  let encodeQueue: Promise<void> = Promise.resolve();
  const sampleRate = context.sampleRate;
  const vad = new VadSegmenter({ sampleRate });
  const createdAt = performance.now();

  let resolveReleased: (() => void) | null = null;
  const releasedPromise = new Promise<void>((resolve) => {
    resolveReleased = resolve;
  });

  const releaseResources = (): Promise<void> => {
    if (released) {
      return releasedPromise;
    }
    released = true;
    // Disconnect and stop tracks synchronously: the microphone must be
    // released immediately even while AudioContext.close() is pending.
    try {
      if (collector) {
        collector.port.onmessage = null;
      }
    } catch {
      // Collector may not be fully initialized or already disconnected.
    }
    try {
      source?.disconnect();
      collector?.disconnect();
      sink?.disconnect();
    } catch {
      // Nodes may already be disconnected.
    }
    source = null;
    collector = null;
    sink = null;
    for (const track of stream.getTracks()) {
      track.onended = null;
      track.stop();
    }
    const closing = closeContext(context);
    // Update `releasedPromise` so later callers await the same close().
    void closing.then(() => resolveReleased?.());
    return closing;
  };

  let scheduleEmit: (raw: VadSegment) => void = () => undefined;

  try {
    await resumePromise;
    if (!context.audioWorklet || typeof AudioWorkletNode === 'undefined') {
      throw new RecorderError(
        'audio_worklet_unavailable',
        'Live mode requires AudioWorklet support in a secure browser context.',
      );
    }
    await context.audioWorklet.addModule(new URL('./audio-worklet.js', import.meta.url));

    source = context.createMediaStreamSource(stream);
    sink = context.createGain();
    sink.gain.value = 0;
    const node = new AudioWorkletNode(context, 'linguatw-live-frames', {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
      channelCountMode: 'explicit',
    });

    scheduleEmit = (raw: VadSegment): void => {
      const sequence = nextSequence;
      nextSequence += 1;
      const clientSegmentId = liveSegmentId(sessionId, sequence);
      const sessionElapsedMs = Math.round(performance.now() - createdAt);
      encodeQueue = encodeQueue
        .then(async () => {
          if (cancelled) {
            return;
          }
          const resampled = await resampleSegment(raw.samples, sampleRate);
          if (cancelled) {
            return;
          }
          const capped =
            resampled.length > MAX_LIVE_WAV_SAMPLES
              ? resampled.slice(0, MAX_LIVE_WAV_SAMPLES)
              : resampled;
          const blob = encodeWavBlob(capped, TARGET_SAMPLE_RATE);
          onSegment({
            clientSegmentId,
            sequence,
            blob,
            activeSpeechMs: raw.activeSpeechMs,
            durationMs: raw.durationMs,
            sessionElapsedMs,
          });
        })
        .catch(() => {
          if (!cancelled) {
            onError?.(
              new RecorderError('recording_failed', 'A live audio segment could not be encoded.'),
            );
          }
        });
    };

    node.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (stopping || cancelled || micEnded) {
        return;
      }
      const frame = event.data;
      if (!(frame instanceof Float32Array) || frame.length !== vad.frameSamples) {
        return;
      }
      const raw = vad.processFrame(frame);
      if (raw) {
        scheduleEmit(raw);
      }
    };
    collector = node;

    source.connect(node);
    node.connect(sink);
    sink.connect(context.destination);

    for (const track of stream.getTracks()) {
      track.onended = () => {
        if (stopping || cancelled) {
          return;
        }
        micEnded = true;
        onEnded?.();
      };
    }
  } catch (error) {
    await releaseResources();
    if (error instanceof RecorderError) {
      throw error;
    }
    throw new RecorderError('recording_failed', 'Live audio capture could not be started.');
  }

  let stopPromise: Promise<void> | null = null;
  let cancelPromise: Promise<void> | null = null;

  return {
    sessionId,
    sampleRate,
    stop(): Promise<void> {
      if (cancelPromise) {
        return cancelPromise;
      }
      if (stopPromise) {
        return stopPromise;
      }
      stopping = true;
      if (!micEnded) {
        const raw = vad.stop();
        if (raw) {
          scheduleEmit(raw);
        }
      }
      // releaseResources() stops tracks and disconnects nodes synchronously
      // before awaiting AudioContext.close(), then we wait only for the final
      // local WAV encoding so the flushed segment is handed to the queue.
      stopPromise = (async () => {
        await releaseResources();
        await encodeQueue;
      })();
      return stopPromise;
    },
    cancel(): Promise<void> {
      if (cancelPromise) {
        return cancelPromise;
      }
      cancelled = true;
      stopping = true;
      micEnded = true;
      vad.reset();
      cancelPromise = releaseResources();
      return cancelPromise;
    },
  };
}
