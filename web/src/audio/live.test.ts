import { afterEach, describe, expect, it, vi } from 'vitest';
import { RecorderError } from './recorder';
import {
  MAX_LIVE_SEGMENT_SECONDS,
  createLiveSessionId,
  liveSegmentId,
  startLiveCapture,
  type LiveSegment,
} from './live';

interface EnvOptions {
  sampleRate?: number;
  initialState?: 'suspended' | 'running';
  hasWorklet?: boolean;
  addModuleError?: Error;
  resumeError?: Error;
  contextMode?: 'default' | 'missing' | 'throw';
  mediaDevicesMode?: 'default' | 'missing' | 'no-gum';
  getUserMedia?: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  nodeError?: Error;
}

const restores: Array<() => void> = [];

function saveWindowProp(key: 'AudioContext' | 'webkitAudioContext' | 'isSecureContext'): void {
  const original = Object.getOwnPropertyDescriptor(window, key);
  restores.push(() => {
    if (original) {
      Object.defineProperty(window, key, original);
    } else {
      Reflect.deleteProperty(window as unknown as Record<string, unknown>, key);
    }
  });
}

function saveNavigatorProp(key: 'mediaDevices'): void {
  const original = Object.getOwnPropertyDescriptor(navigator, key);
  restores.push(() => {
    if (original) {
      Object.defineProperty(navigator, key, original);
    } else {
      Reflect.deleteProperty(navigator as unknown as Record<string, unknown>, key);
    }
  });
}

function installEnv(options: EnvOptions = {}) {
  const track = {
    kind: 'audio',
    stop: vi.fn(),
    onended: null as null | (() => void),
  };
  const stream = {
    getTracks: () => [track],
  } as unknown as MediaStream;
  const source = { connect: vi.fn(), disconnect: vi.fn() };
  const sink = { gain: { value: 1 }, connect: vi.fn(), disconnect: vi.fn() };
  const addModule = vi.fn(async (_url: string | URL) => {
    if (options.addModuleError) {
      throw options.addModuleError;
    }
  });
  const contexts: FakeAudioContext[] = [];
  const nodes: FakeAudioWorkletNode[] = [];

  class FakeAudioContext {
    state: 'suspended' | 'running' | 'closed';
    readonly sampleRate: number;
    readonly destination = {} as AudioDestinationNode;
    readonly audioWorklet = options.hasWorklet === false ? undefined : { addModule };
    readonly resume = vi.fn(async () => {
      if (options.resumeError) {
        throw options.resumeError;
      }
      this.state = 'running';
    });
    readonly close = vi.fn(async () => {
      this.state = 'closed';
    });
    readonly createMediaStreamSource = vi.fn(() => source);
    readonly createGain = vi.fn(() => sink);

    constructor() {
      this.state = options.initialState ?? 'suspended';
      this.sampleRate = options.sampleRate ?? 16_000;
      contexts.push(this);
    }
  }

  class FakeAudioWorkletNode {
    readonly port = {
      onmessage: null as ((event: MessageEvent<Float32Array>) => void) | null,
    };
    readonly connect = vi.fn();
    readonly disconnect = vi.fn();

    constructor(
      readonly context: unknown,
      readonly name: string,
      readonly nodeOptions: unknown,
    ) {
      if (options.nodeError) {
        throw options.nodeError;
      }
      nodes.push(this);
    }
  }

  saveWindowProp('AudioContext');
  saveWindowProp('webkitAudioContext');
  if (options.contextMode === 'missing') {
    Reflect.deleteProperty(window as unknown as Record<string, unknown>, 'AudioContext');
    Reflect.deleteProperty(window as unknown as Record<string, unknown>, 'webkitAudioContext');
  } else if (options.contextMode === 'throw') {
    class ThrowingAudioContext {
      constructor() {
        throw new Error('no audio');
      }
    }
    Object.defineProperty(window, 'AudioContext', {
      value: ThrowingAudioContext,
      configurable: true,
      writable: true,
    });
  } else {
    Object.defineProperty(window, 'AudioContext', {
      value: FakeAudioContext,
      configurable: true,
      writable: true,
    });
  }
  vi.stubGlobal('AudioWorkletNode', FakeAudioWorkletNode);

  const defaultGetUserMedia = async () => stream;
  const getUserMedia = vi.fn(options.getUserMedia ?? defaultGetUserMedia);

  saveNavigatorProp('mediaDevices');
  if (options.mediaDevicesMode === 'missing') {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: undefined,
      configurable: true,
    });
  } else if (options.mediaDevicesMode === 'no-gum') {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: {},
      configurable: true,
    });
  } else {
    Object.defineProperty(navigator, 'mediaDevices', {
      value: { getUserMedia },
      configurable: true,
    });
  }

  return {
    track,
    stream,
    source,
    sink,
    addModule,
    contexts,
    nodes,
    getUserMedia,
  };
}

function setSecureContext(value: boolean): void {
  saveWindowProp('isSecureContext');
  Object.defineProperty(window, 'isSecureContext', {
    value,
    configurable: true,
  });
}

function frame(sampleRate: number, amplitude: number): Float32Array {
  const size = Math.round(sampleRate * 0.02);
  const data = new Float32Array(size);
  data.fill(amplitude);
  return data;
}

function feed(
  node: { port: { onmessage: ((event: MessageEvent<Float32Array>) => void) | null } },
  frames: Float32Array[],
): void {
  for (const data of frames) {
    node.port.onmessage?.({ data } as MessageEvent<Float32Array>);
  }
}

function frames(count: number, sampleRate: number, amplitude: number): Float32Array[] {
  return Array.from({ length: count }, () => frame(sampleRate, amplitude));
}

async function waitForSegments(segments: LiveSegment[], count: number): Promise<void> {
  await vi.waitFor(() => expect(segments.length).toBeGreaterThanOrEqual(count));
}

async function readWav(blob: Blob): Promise<{ sampleRate: number; dataBytes: number; durationMs: number }> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const sampleRate = view.getUint32(24, true);
  const dataBytes = view.getUint32(40, true);
  return {
    sampleRate,
    dataBytes,
    durationMs: Math.round((dataBytes / 2 / sampleRate) * 1000),
  };
}

afterEach(() => {
  while (restores.length > 0) {
    restores.pop()?.();
  }
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('live capture — identifiers', () => {
  it('creates unique session ids that fit the backend client_segment_id charset', () => {
    const first = createLiveSessionId();
    const second = createLiveSessionId();
    expect(first).not.toBe(second);
    expect(first).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(liveSegmentId(first, 12)).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(liveSegmentId(first, 12)).toBe(`live-${first}-12`);
    expect(MAX_LIVE_SEGMENT_SECONDS).toBe(8);
  });
});

describe('live capture — startup', () => {
  it('creates and resumes the AudioContext synchronously before getUserMedia resolves, with AGC off', async () => {
    let resolveStream!: (stream: MediaStream) => void;
    const pendingStream = new Promise<MediaStream>((resolve) => {
      resolveStream = resolve;
    });
    const env = installEnv({
      initialState: 'suspended',
      getUserMedia: () => pendingStream,
    });
    const onSegment = vi.fn();

    const pending = startLiveCapture({ sessionId: 'sess1', onSegment });

    // Context/resume and the permission prompt start in the same click turn.
    expect(env.contexts).toHaveLength(1);
    const context = env.contexts[0]!;
    expect(context.resume).toHaveBeenCalledTimes(1);
    expect(env.getUserMedia).toHaveBeenCalledTimes(1);
    expect(env.getUserMedia).toHaveBeenCalledWith({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: false,
      },
    });
    expect(env.nodes).toHaveLength(0);

    resolveStream(env.stream);
    const capture = await pending;

    expect(capture.sessionId).toBe('sess1');
    expect(capture.sampleRate).toBe(16_000);
    expect(env.addModule).toHaveBeenCalledTimes(1);
    expect(String(env.addModule.mock.calls[0]![0])).toContain('audio-worklet.js');
    expect(env.nodes).toHaveLength(1);
    expect(env.nodes[0]!.name).toBe('linguatw-live-frames');
    expect(env.nodes[0]!.nodeOptions).toMatchObject({
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
      channelCountMode: 'explicit',
    });
    expect(env.source.connect).toHaveBeenCalledWith(env.nodes[0]);
    expect(env.nodes[0]!.connect).toHaveBeenCalledWith(env.sink);
    expect(env.sink.connect).toHaveBeenCalledWith(context.destination);
    expect(env.sink.gain.value).toBe(0);

    await capture.cancel();
  });

  it('rejects insecure contexts before opening the microphone or creating an AudioContext', async () => {
    setSecureContext(false);
    const env = installEnv();

    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'insecure_context' });
    expect(env.getUserMedia).not.toHaveBeenCalled();
    expect(env.contexts).toHaveLength(0);
  });

  it.each([
    ['missing mediaDevices', { mediaDevicesMode: 'missing' as const }, 'unsupported_browser'],
    ['missing getUserMedia', { mediaDevicesMode: 'no-gum' as const }, 'unsupported_browser'],
    ['missing AudioContext', { contextMode: 'missing' as const }, 'unsupported_browser'],
  ])('reports %s as an unsupported browser', async (_label, options, code) => {
    installEnv(options);
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code });
  });

  it('reports a failing AudioContext constructor without touching the microphone', async () => {
    const env = installEnv({ contextMode: 'throw' });
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'recording_failed' });
    expect(env.getUserMedia).not.toHaveBeenCalled();
  });

  it('maps a denied microphone permission and closes the pre-created AudioContext', async () => {
    const env = installEnv({
      getUserMedia: async () => {
        throw { name: 'NotAllowedError' };
      },
    });

    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'mic_denied' });
    expect(env.contexts).toHaveLength(1);
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);
  });

  it('reports a missing AudioWorklet, stops the stream, and closes the context', async () => {
    const env = installEnv({ hasWorklet: false });
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'audio_worklet_unavailable' });
    expect(env.track.stop).toHaveBeenCalledTimes(1);
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);
  });

  it('reports worklet module load and resume failures, always releasing the stream', async () => {
    const addFail = installEnv({ addModuleError: new Error('load failed') });
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'recording_failed' });
    expect(addFail.track.stop).toHaveBeenCalledTimes(1);
    expect(addFail.contexts[0]!.close).toHaveBeenCalledTimes(1);

    const resumeFail = installEnv({ resumeError: new Error('blocked') });
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'recording_failed' });
    expect(resumeFail.track.stop).toHaveBeenCalledTimes(1);
    expect(resumeFail.contexts[0]!.close).toHaveBeenCalledTimes(1);
  });

  it('releases the stream when AudioWorkletNode construction fails', async () => {
    const env = installEnv({ nodeError: new Error('worklet failed') });
    await expect(
      startLiveCapture({ sessionId: 's', onSegment: vi.fn() }),
    ).rejects.toMatchObject({ name: 'RecorderError', code: 'recording_failed' });
    expect(env.track.stop).toHaveBeenCalledTimes(1);
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);
  });
});

describe('live capture — segments and lifecycle', () => {
  it('emits one 16 kHz WAV segment per finished utterance and flushes on Stop after releasing the mic', async () => {
    const env = installEnv({ sampleRate: 48_000 });
    const segments: LiveSegment[] = [];
    const capture = await startLiveCapture({
      sessionId: 'sessA',
      onSegment: (segment) => segments.push(segment),
    });
    const node = env.nodes[0]!;
    expect(node.port.onmessage).not.toBeNull();

    // 200 ms pre-roll silence, 500 ms speech, 600 ms silence → endpoint at 500 ms silence.
    feed(node, [
      ...frames(10, 48_000, 0),
      ...frames(25, 48_000, 0.2),
      ...frames(30, 48_000, 0),
    ]);
    await waitForSegments(segments, 1);

    const first = segments[0]!;
    expect(first.clientSegmentId).toBe('live-sessA-0');
    expect(first.sequence).toBe(0);
    expect(first.activeSpeechMs).toBe(500);
    expect(first.durationMs).toBe(900);
    expect(first.sessionElapsedMs).toBeGreaterThanOrEqual(0);
    expect(first.blob).not.toBeNull();
    const wav = await readWav(first.blob!);
    expect(wav.sampleRate).toBe(16_000);
    expect(wav.durationMs).toBeGreaterThanOrEqual(895);
    expect(wav.durationMs).toBeLessThanOrEqual(905);
    expect(first.blob!.type.toLowerCase()).toContain('wav');

    // 500 ms of speech with no trailing silence: Stop must flush it.
    feed(node, frames(25, 48_000, 0.2));
    expect(segments).toHaveLength(1);

    const stopPromise = capture.stop();
    // The microphone and graph are released synchronously inside stop().
    expect(env.track.stop).toHaveBeenCalledTimes(1);
    expect(env.track.onended).toBeNull();
    expect(env.source.disconnect).toHaveBeenCalledTimes(1);
    expect(node.disconnect).toHaveBeenCalledTimes(1);
    expect(env.sink.disconnect).toHaveBeenCalledTimes(1);
    expect(node.port.onmessage).toBeNull();
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);

    await stopPromise;
    expect(segments).toHaveLength(2);
    const flushed = segments[1]!;
    expect(flushed.clientSegmentId).toBe('live-sessA-1');
    expect(flushed.sequence).toBe(1);
    expect(flushed.activeSpeechMs).toBe(500);
    // Five idle frames after the first endpoint became pre-roll (100 ms) + 500 ms speech.
    expect(flushed.durationMs).toBe(600);
    expect(flushed.blob).not.toBeNull();
    const flushedWav = await readWav(flushed.blob!);
    expect(flushedWav.sampleRate).toBe(16_000);
    expect(flushedWav.durationMs).toBeGreaterThanOrEqual(595);
    expect(flushedWav.durationMs).toBeLessThanOrEqual(605);

    // Seeing Stop again returns the same settled promise and does not flush twice.
    await capture.stop();
    expect(segments).toHaveLength(2);
    expect(env.track.stop).toHaveBeenCalledTimes(1);
  });

  it('does not flush speech shorter than the 400 ms minimum on Stop', async () => {
    const env = installEnv();
    const onSegment = vi.fn();
    const capture = await startLiveCapture({ sessionId: 'short', onSegment });
    const node = env.nodes[0]!;

    // Only 300 ms of speech: below minActiveMs.
    feed(node, frames(15, 16_000, 0.2));
    await capture.stop();

    expect(onSegment).not.toHaveBeenCalled();
    expect(env.track.stop).toHaveBeenCalledTimes(1);
  });

  it('Cancel releases the microphone immediately and discards the active utterance', async () => {
    const env = installEnv();
    const onSegment = vi.fn();
    const capture = await startLiveCapture({ sessionId: 'cancel', onSegment });
    const node = env.nodes[0]!;

    feed(node, frames(30, 16_000, 0.2));
    const cancelPromise = capture.cancel();

    expect(env.track.stop).toHaveBeenCalledTimes(1);
    expect(node.port.onmessage).toBeNull();
    expect(env.source.disconnect).toHaveBeenCalledTimes(1);
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);

    await cancelPromise;
    await Promise.resolve();
    await Promise.resolve();
    expect(onSegment).not.toHaveBeenCalled();

    // Stop after Cancel never flushes.
    await capture.stop();
    expect(onSegment).not.toHaveBeenCalled();
  });

  it('notifies onEnded once when the track ends and never flushes after a mic disconnect', async () => {
    const env = installEnv();
    const onSegment = vi.fn();
    const onEnded = vi.fn();
    const capture = await startLiveCapture({ sessionId: 'ended', onSegment, onEnded });
    const node = env.nodes[0]!;

    feed(node, frames(30, 16_000, 0.2));
    env.track.onended?.();
    expect(onEnded).toHaveBeenCalledTimes(1);

    // Frames racing with the end event are ignored.
    feed(node, frames(25, 16_000, 0.2));
    await capture.stop();

    expect(onSegment).not.toHaveBeenCalled();
    expect(env.track.stop).toHaveBeenCalledTimes(1);
    expect(env.contexts[0]!.close).toHaveBeenCalledTimes(1);
    expect(onEnded).toHaveBeenCalledTimes(1);
  });

  it('never emits a WAV longer than the 8 second hard cap', async () => {
    const env = installEnv({ sampleRate: 16_000 });
    const segments: LiveSegment[] = [];
    const capture = await startLiveCapture({
      sessionId: 'long',
      onSegment: (segment) => segments.push(segment),
    });
    const node = env.nodes[0]!;

    // 17 seconds of continuous speech: multiple hard cuts plus a final flush.
    feed(node, [...frames(10, 16_000, 0), ...frames(850, 16_000, 0.2)]);
    await capture.stop();

    expect(segments.length).toBeGreaterThanOrEqual(2);
    expect(segments.map((segment) => segment.sequence)).toEqual(
      segments.map((_segment, index) => index),
    );
    for (const segment of segments) {
      expect(segment.durationMs).toBeLessThanOrEqual(MAX_LIVE_SEGMENT_SECONDS * 1000);
      expect(segment.blob).not.toBeNull();
      const wav = await readWav(segment.blob!);
      expect(wav.sampleRate).toBe(16_000);
      expect(wav.durationMs).toBeLessThanOrEqual(MAX_LIVE_SEGMENT_SECONDS * 1000);
      expect(wav.dataBytes).toBeLessThanOrEqual(MAX_LIVE_SEGMENT_SECONDS * 16_000 * 2);
    }
    // The first hard cut is exactly 8 s.
    expect(segments[0]!.durationMs).toBe(8000);
  });

  it('ignores non-frame messages from the worklet', async () => {
    const env = installEnv();
    const onSegment = vi.fn();
    const capture = await startLiveCapture({ sessionId: 'junk', onSegment });
    const node = env.nodes[0]!;

    node.port.onmessage?.({ data: 'not-a-frame' } as unknown as MessageEvent<Float32Array>);
    node.port.onmessage?.({
      data: new Float32Array(10),
    } as unknown as MessageEvent<Float32Array>);
    await capture.stop();

    expect(onSegment).not.toHaveBeenCalled();
  });

  it('surfaces RecorderError instances from setup failure paths', async () => {
    installEnv({ hasWorklet: false });
    const caught = await startLiveCapture({ sessionId: 's', onSegment: vi.fn() }).catch(
      (error: unknown) => error,
    );
    expect(caught).toBeInstanceOf(RecorderError);
    expect((caught as RecorderError).code).toBe('audio_worklet_unavailable');
  });
});
