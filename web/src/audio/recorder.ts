import {
  TARGET_SAMPLE_RATE,
  concatChunks,
  encodeWavBlob,
  isTooShort,
  resampleLinear,
} from './wav';

export type RecorderErrorCode =
  | 'mic_denied'
  | 'mic_missing'
  | 'mic_busy'
  | 'mic_unavailable'
  | 'insecure_context'
  | 'unsupported_browser'
  | 'audio_worklet_unavailable'
  | 'recording_failed'
  | 'too_short';

export class RecorderError extends Error {
  readonly code: RecorderErrorCode;

  constructor(code: RecorderErrorCode, message: string) {
    super(message);
    this.name = 'RecorderError';
    this.code = code;
  }
}

export interface ActiveRecording {
  /** Finish capture, release the microphone, and return a 16 kHz mono WAV blob. */
  stop(): Promise<Blob>;
  /** Abandon capture and release the microphone without producing audio. */
  cancel(): Promise<void>;
}

export type StartRecording = () => Promise<ActiveRecording>;

export function mapGetUserMediaError(error: unknown): RecorderError {
  const name =
    typeof error === 'object' && error !== null && 'name' in error
      ? String((error as { name: unknown }).name)
      : '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return new RecorderError('mic_denied', 'Microphone permission was denied.');
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') {
    return new RecorderError('mic_missing', 'No microphone was found.');
  }
  if (name === 'NotReadableError' || name === 'AbortError') {
    return new RecorderError('mic_busy', 'The microphone is in use or unavailable.');
  }
  return new RecorderError('mic_unavailable', 'The microphone could not be opened.');
}

export function getAudioContextConstructor(): typeof AudioContext | undefined {
  if (typeof window === 'undefined') {
    return undefined;
  }
  const legacy = window as unknown as { webkitAudioContext?: typeof AudioContext };
  return window.AudioContext ?? legacy.webkitAudioContext;
}

/**
 * Start capturing mono PCM from the microphone using the Web Audio API.
 * The stream is always released on stop(), cancel(), and setup failures.
 */
export async function startRecording(): Promise<ActiveRecording> {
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

  let stream: MediaStream;
  try {
    stream = await mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (error) {
    throw mapGetUserMediaError(error);
  }

  let context: AudioContext | null = null;
  let source: MediaStreamAudioSourceNode | null = null;
  let collector: AudioWorkletNode | ScriptProcessorNode | null = null;
  let sink: GainNode | null = null;
  const chunks: Float32Array[] = [];
  let stopped = false;
  let finalized = false;

  const releaseResources = async (): Promise<void> => {
    try {
      source?.disconnect();
      collector?.disconnect();
      sink?.disconnect();
    } catch {
      // Nodes may already be disconnected; releasing the stream matters more.
    }
    source = null;
    collector = null;
    sink = null;
    for (const track of stream.getTracks()) {
      track.onended = null;
      track.stop();
    }
    if (context && context.state !== 'closed') {
      try {
        await context.close();
      } catch {
        // Context already closing.
      }
    }
    context = null;
  };

  try {
    context = new AudioContextCtor();
    if (context.state === 'suspended') {
      await context.resume();
    }
    source = context.createMediaStreamSource(stream);
    sink = context.createGain();
    sink.gain.value = 0;

    if (context.audioWorklet && typeof AudioWorkletNode !== 'undefined') {
      await context.audioWorklet.addModule(new URL('./audio-worklet.js', import.meta.url));
      const node = new AudioWorkletNode(context, 'linguatw-pcm-collector', {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        channelCount: 1,
      });
      node.port.onmessage = (event: MessageEvent<Float32Array>) => {
        if (!stopped && event.data instanceof Float32Array) {
          chunks.push(event.data);
        }
      };
      collector = node;
    } else if (typeof context.createScriptProcessor === 'function') {
      const node = context.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (event: AudioProcessingEvent) => {
        if (!stopped) {
          chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
        }
      };
      collector = node;
    } else {
      throw new RecorderError('unsupported_browser', 'Audio capture is not supported in this browser.');
    }

    source.connect(collector);
    collector.connect(sink);
    sink.connect(context.destination);
  } catch (error) {
    await releaseResources();
    if (error instanceof RecorderError) {
      throw error;
    }
    throw new RecorderError('recording_failed', 'Audio capture could not be started.');
  }

  for (const track of stream.getTracks()) {
    track.onended = () => {
      stopped = true;
    };
  }

  const resample = async (samples: Float32Array, sourceRate: number): Promise<Float32Array> => {
    if (sourceRate === TARGET_SAMPLE_RATE) {
      return samples;
    }
    const OfflineCtor = window.OfflineAudioContext;
    if (OfflineCtor && samples.length > 0) {
      try {
        const targetLength = Math.max(1, Math.ceil((samples.length * TARGET_SAMPLE_RATE) / sourceRate));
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
  };

  return {
    async stop(): Promise<Blob> {
      if (finalized) {
        throw new RecorderError('recording_failed', 'This recording has already been finalized.');
      }
      finalized = true;
      stopped = true;
      const sourceRate = context?.sampleRate ?? TARGET_SAMPLE_RATE;
      await releaseResources();
      const samples = concatChunks(chunks);
      if (samples.length === 0 || isTooShort(samples, sourceRate)) {
        throw new RecorderError('too_short', 'The recording was too short.');
      }
      const resampled = await resample(samples, sourceRate);
      return encodeWavBlob(resampled, TARGET_SAMPLE_RATE);
    },
    async cancel(): Promise<void> {
      if (finalized) {
        return;
      }
      finalized = true;
      stopped = true;
      await releaseResources();
      chunks.length = 0;
    },
  };
}
