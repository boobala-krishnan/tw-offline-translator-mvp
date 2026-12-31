import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, type AnalyzeAudioOptions, type LinguaTwApi } from '../api/client';
import type { AudioResponse } from '../api/types';
import type { LiveSegment } from '../audio/live';
import {
  BACKLOG_WARNING_DEPTH,
  LIVE_COLD_START_TIMEOUT_MS,
  LIVE_WARM_TIMEOUT_MS,
  MAX_ACCEPTED_SEGMENTS,
  MAX_PENDING_SEGMENTS,
  SegmentQueue,
  type SegmentQueueCallbacks,
} from './segment-queue';

const BASE_URL = 'http://127.0.0.1:8000';

function makeSegment(sequence: number): LiveSegment {
  return {
    clientSegmentId: `live-session-${sequence}`,
    sequence,
    blob: new Blob([new Uint8Array([sequence, sequence + 1])], { type: 'audio/wav' }),
    activeSpeechMs: 900,
    durationMs: 1300,
    sessionElapsedMs: 2000 + sequence * 1000,
  };
}

function makeResponse(
  options: AnalyzeAudioOptions | undefined,
  overrides: Partial<AudioResponse> = {},
): AudioResponse {
  const sequence = options?.sequence ?? 0;
  return {
    mode: 'local',
    transcript_zh_tw: `第${sequence + 1}句`,
    translation_en: `Sentence ${sequence + 1}`,
    asr_model: 'openai/whisper-small',
    translation_model: 'agentlans/zhtw-en',
    audio_duration_ms: 1300,
    traditional_conversion: 'opencc-s2twp',
    timing_ms: { decode: 2, asr: 100, translation: 40, total: 142 },
    client_segment_id: options?.clientSegmentId ?? null,
    sequence: options?.sequence ?? null,
    ...overrides,
  };
}

type AnalyzeImpl = (
  audio: Blob,
  filename?: string,
  options?: AnalyzeAudioOptions,
) => Promise<AudioResponse>;

function makeApi(analyze: AnalyzeImpl) {
  const analyzeAudio = vi.fn(analyze);
  const api: LinguaTwApi = {
    baseUrl: BASE_URL,
    getHealth: vi.fn(async () => {
      throw new Error('not used');
    }),
    getAsrModels: vi.fn(async () => {
      throw new Error('not used');
    }),
    analyzeAudio,
    translate: vi.fn(async () => {
      throw new Error('not used');
    }),
    demo: vi.fn(async () => {
      throw new Error('not used');
    }),
  };
  return { api, analyzeAudio };
}

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function settle(): Promise<void> {
  for (let index = 0; index < 20; index += 1) {
    await Promise.resolve();
  }
}

function collectCallbacks() {
  const accepted: Array<{ response: AudioResponse; segment: LiveSegment; number: number }> = [];
  const skipped: Array<{ segment: LiveSegment; count: number }> = [];
  const fatal: Array<{ error: ApiError; reason: string }> = [];
  const overflow: LiveSegment[] = [];
  const updates: number[] = [];
  let limited = 0;
  let drained = 0;

  const callbacks: SegmentQueueCallbacks = {
    onUpdate: (snapshot) => updates.push(snapshot.pendingCount),
    onAccepted: (response, segment, number) => accepted.push({ response, segment, number }),
    onSkipped: (segment, count) => skipped.push({ segment, count }),
    onFatal: (failure) => fatal.push({ error: failure.error, reason: failure.reason }),
    onOverflow: (segment) => overflow.push(segment),
    onLimitReached: () => {
      limited += 1;
    },
    onDrained: () => {
      drained += 1;
    },
  };

  return {
    callbacks,
    accepted,
    skipped,
    fatal,
    overflow,
    updates,
    get limited() {
      return limited;
    },
    get drained() {
      return drained;
    },
  };
}

const noBackoff = { http: 0, network: 0 };

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe('SegmentQueue — constants', () => {
  it('matches the documented v2 limits and timeouts', () => {
    expect(MAX_PENDING_SEGMENTS).toBe(4);
    expect(BACKLOG_WARNING_DEPTH).toBe(2);
    expect(MAX_ACCEPTED_SEGMENTS).toBe(60);
    expect(LIVE_COLD_START_TIMEOUT_MS).toBe(30_000);
    expect(LIVE_WARM_TIMEOUT_MS).toBe(12_000);
  });
});

describe('SegmentQueue — sequential processing', () => {
  it('uploads one segment at a time in order, numbers accepted cards, and releases blobs', async () => {
    const gates = new Map<number, Deferred<AudioResponse>>();
    const { api, analyzeAudio } = makeApi((_audio, _filename, options) => {
      const gate = deferred<AudioResponse>();
      gates.set(options!.sequence!, gate);
      return gate.promise;
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });

    const segments = [makeSegment(0), makeSegment(1), makeSegment(2)];
    for (const segment of segments) {
      expect(queue.enqueue(segment)).toBe(true);
    }

    // Only the first request starts; the other two wait in the queue.
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(queue.snapshot.pendingCount).toBe(2);
    expect(queue.snapshot.inFlightSequence).toBe(0);

    const firstCall = analyzeAudio.mock.calls[0]!;
    expect(firstCall[1]).toBe('linguatw-live-0.wav');
    expect(firstCall[2]).toMatchObject({
      clientSegmentId: 'live-session-0',
      sequence: 0,
      timeoutMs: LIVE_COLD_START_TIMEOUT_MS,
    });
    expect(firstCall[2]?.signal).toBeInstanceOf(AbortSignal);

    gates.get(0)!.resolve(makeResponse(firstCall[2]));
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(analyzeAudio.mock.calls[1]![2]).toMatchObject({
      sequence: 1,
      timeoutMs: LIVE_WARM_TIMEOUT_MS,
    });
    expect(segments[0]!.blob).toBeNull();
    expect(segments[1]!.blob).not.toBeNull();

    gates.get(1)!.resolve(makeResponse(analyzeAudio.mock.calls[1]![2]));
    await settle();
    expect(analyzeAudio).toHaveBeenCalledTimes(3);
    gates.get(2)!.resolve(makeResponse(analyzeAudio.mock.calls[2]![2]));
    await settle();

    expect(observed.accepted.map((item) => item.number)).toEqual([1, 2, 3]);
    expect(observed.accepted.map((item) => item.segment.sequence)).toEqual([0, 1, 2]);
    expect(observed.accepted.map((item) => item.response.translation_en)).toEqual([
      'Sentence 1',
      'Sentence 2',
      'Sentence 3',
    ]);
    expect(observed.fatal).toHaveLength(0);
    expect(segments.every((segment) => segment.blob === null)).toBe(true);
    expect(queue.snapshot).toMatchObject({
      pendingCount: 0,
      inFlightSequence: null,
      inFlightClientSegmentId: null,
      acceptedCount: 3,
      skippedCount: 0,
    });
  });

  it('passes the selected asrModel to every queued request and omits it otherwise', async () => {
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) =>
      makeResponse(options),
    );
    const observed = collectCallbacks();
    const explicit = new SegmentQueue({
      api,
      callbacks: observed.callbacks,
      backoffMs: noBackoff,
      asrModel: '  tinyasr-zh-traditional  ',
    });
    explicit.enqueue(makeSegment(0));
    await settle();
    explicit.enqueue(makeSegment(1));
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(analyzeAudio.mock.calls[0]![2]).toMatchObject({
      asrModel: 'tinyasr-zh-traditional',
      sequence: 0,
    });
    expect(analyzeAudio.mock.calls[1]![2]).toMatchObject({
      asrModel: 'tinyasr-zh-traditional',
      sequence: 1,
    });

    const defaults = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    defaults.enqueue(makeSegment(2));
    await settle();
    expect(analyzeAudio.mock.calls[2]![2]).not.toHaveProperty('asrModel');

    const blank = new SegmentQueue({
      api,
      callbacks: observed.callbacks,
      backoffMs: noBackoff,
      asrModel: '   ',
    });
    blank.enqueue(makeSegment(3));
    await settle();
    expect(analyzeAudio.mock.calls[3]![2]).not.toHaveProperty('asrModel');
  });

  it('keeps pending depth up to four and overflows when a fifth queued segment arrives', async () => {
    const first = deferred<AudioResponse>();
    const { api, analyzeAudio } = makeApi(() => first.promise);
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });

    const inFlight = makeSegment(0);
    const pending = [makeSegment(1), makeSegment(2), makeSegment(3), makeSegment(4)];
    const overflowing = makeSegment(5);

    expect(queue.enqueue(inFlight)).toBe(true);
    for (const segment of pending) {
      expect(queue.enqueue(segment)).toBe(true);
    }
    expect(queue.snapshot.pendingCount).toBe(4);
    expect(queue.snapshot.inFlightSequence).toBe(0);

    // Fifth waiting segment exceeds depth 4.
    expect(queue.enqueue(overflowing)).toBe(false);
    expect(observed.overflow).toEqual([overflowing]);
    expect(overflowing.blob).toBeNull();
    for (const segment of pending) {
      expect(segment.blob).toBeNull();
    }
    expect(queue.snapshot.pendingCount).toBe(0);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(observed.fatal).toHaveLength(0);
    expect(observed.drained).toBe(0);

    // Once the single in-flight request settles, the queue drains without starting queued work.
    first.resolve(makeResponse(analyzeAudio.mock.calls[0]![2]));
    await settle();

    expect(observed.accepted).toHaveLength(1);
    expect(observed.accepted[0]!.number).toBe(1);
    expect(observed.accepted[0]!.segment).toBe(inFlight);
    expect(inFlight.blob).toBeNull();
    expect(observed.drained).toBe(1);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(queue.snapshot.pendingCount).toBe(0);
    expect(queue.snapshot.inFlightSequence).toBeNull();

    // Nothing else is accepted after overflow.
    const late = makeSegment(6);
    expect(queue.enqueue(late)).toBe(false);
    expect(late.blob).toBeNull();
  });
});

describe('SegmentQueue — retries and error dispatch', () => {
  it.each([
    ['network failure', new ApiError('backend_unreachable', 'offline', { retryable: true })],
    ['HTTP 502', new ApiError('bad_gateway', 'bad gateway', { status: 502, retryable: true })],
    ['HTTP 503 backend_busy', new ApiError('backend_busy', 'busy', { status: 503, retryable: true })],
    ['HTTP 504', new ApiError('gateway_timeout', 'gateway timeout', { status: 504, retryable: true })],
  ])('retries once after a transient %s and accepts the retry', async (_label, error) => {
    let attempt = 0;
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) => {
      attempt += 1;
      if (attempt === 1) {
        throw error;
      }
      return makeResponse(options);
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const segment = makeSegment(0);

    queue.enqueue(segment);
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(observed.fatal).toHaveLength(0);
    expect(observed.accepted).toHaveLength(1);
    expect(observed.accepted[0]!.number).toBe(1);
    expect(segment.blob).toBeNull();
    expect(queue.snapshot.acceptedCount).toBe(1);
  });

  it('stops after the single retry also fails and releases queued blobs', async () => {
    const { api, analyzeAudio } = makeApi(async () => {
      throw new ApiError('backend_busy', 'busy', { status: 503, retryable: true });
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const first = makeSegment(0);
    const second = makeSegment(1);

    queue.enqueue(first);
    queue.enqueue(second);
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(observed.accepted).toHaveLength(0);
    expect(observed.fatal).toHaveLength(1);
    expect(observed.fatal[0]!.reason).toBe('backend_unavailable');
    expect(observed.fatal[0]!.error.code).toBe('backend_busy');
    expect(first.blob).toBeNull();
    expect(second.blob).toBeNull();
    expect(observed.drained).toBe(0);
  });

  it('never retries a client timeout', async () => {
    const { api, analyzeAudio } = makeApi(async () => {
      throw new ApiError('timeout', 'timed out', { retryable: true });
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const segment = makeSegment(0);

    queue.enqueue(segment);
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(observed.fatal).toHaveLength(1);
    expect(observed.fatal[0]!.reason).toBe('timeout');
    expect(observed.fatal[0]!.error.code).toBe('timeout');
    expect(segment.blob).toBeNull();
  });

  it('skips a 422 no_speech without accepting a card or consuming the numbered sequence', async () => {
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) => {
      if (options!.sequence === 0) {
        throw new ApiError('no_speech', 'No speech detected.', { status: 422 });
      }
      return makeResponse(options);
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const skippedSegment = makeSegment(0);
    const spokenSegment = makeSegment(1);

    queue.enqueue(skippedSegment);
    queue.enqueue(spokenSegment);
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(observed.skipped).toHaveLength(1);
    expect(observed.skipped[0]!.segment).toBe(skippedSegment);
    expect(observed.skipped[0]!.count).toBe(1);
    expect(observed.accepted).toHaveLength(1);
    // The skipped silent segment leaves no gap in live card numbers.
    expect(observed.accepted[0]!.number).toBe(1);
    expect(observed.accepted[0]!.response.sequence).toBe(1);
    expect(observed.fatal).toHaveLength(0);
    expect(queue.snapshot).toMatchObject({ acceptedCount: 1, skippedCount: 1 });
    expect(skippedSegment.blob).toBeNull();
    expect(spokenSegment.blob).toBeNull();
  });

  it('treats any other 422 as a non-retryable validation failure', async () => {
    for (const code of ['invalid_request', 'invalid_audio', 'audio_too_short']) {
      const { api, analyzeAudio } = makeApi(async () => {
        throw new ApiError(code, 'Rejected.', { status: 422 });
      });
      const observed = collectCallbacks();
      const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
      const segment = makeSegment(0);

      queue.enqueue(segment);
      await settle();

      expect(analyzeAudio).toHaveBeenCalledTimes(1);
      expect(observed.accepted).toHaveLength(0);
      expect(observed.skipped).toHaveLength(0);
      expect(observed.fatal).toHaveLength(1);
      expect(observed.fatal[0]!.reason).toBe('validation');
      expect(observed.fatal[0]!.error.code).toBe(code);
      expect(segment.blob).toBeNull();
    }
  });

  it('stops as a contract error when the echoed segment identity does not match', async () => {
    for (const overrides of [
      { client_segment_id: 'live-session-999' },
      { sequence: 9 },
      { client_segment_id: null, sequence: null },
    ]) {
      const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) =>
        makeResponse(options, overrides),
      );
      const observed = collectCallbacks();
      const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
      const segment = makeSegment(0);

      queue.enqueue(segment);
      await settle();

      expect(analyzeAudio).toHaveBeenCalledTimes(1);
      expect(observed.accepted).toHaveLength(0);
      expect(observed.fatal).toHaveLength(1);
      expect(observed.fatal[0]!.reason).toBe('contract');
      expect(observed.fatal[0]!.error.code).toBe('invalid_response');
      expect(segment.blob).toBeNull();
    }
  });

  it('treats a non-API rejection as a transient network failure', async () => {
    let attempt = 0;
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) => {
      attempt += 1;
      if (attempt === 1) {
        throw new TypeError('network down');
      }
      return makeResponse(options);
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });

    queue.enqueue(makeSegment(0));
    await settle();

    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(observed.accepted).toHaveLength(1);
    expect(observed.fatal).toHaveLength(0);
  });

  it('waits for the retry backoff and aborts cleanly when cancelled during backoff', async () => {
    vi.useFakeTimers();
    const { api, analyzeAudio } = makeApi(async () => {
      throw new ApiError('backend_busy', 'busy', { status: 503, retryable: true });
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: { http: 750 } });
    const segment = makeSegment(0);

    queue.enqueue(segment);
    await vi.advanceTimersByTimeAsync(0);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(observed.fatal).toHaveLength(0);

    // Still waiting on the 750 ms backoff; Cancel resolves the backoff without a retry.
    const drainPromise = queue.drain();
    queue.cancel();
    await drainPromise;
    await vi.advanceTimersByTimeAsync(2000);

    expect(analyzeAudio).toHaveBeenCalledTimes(1);
    expect(observed.fatal).toHaveLength(0);
    expect(observed.accepted).toHaveLength(0);
    expect(observed.drained).toBe(0);
    expect(segment.blob).toBeNull();
  });

  it('does not retry after the retry backoff when the retry succeeds', async () => {
    vi.useFakeTimers();
    let attempt = 0;
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) => {
      attempt += 1;
      if (attempt === 1) {
        throw new ApiError('backend_busy', 'busy', { status: 503, retryable: true });
      }
      return makeResponse(options);
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: { http: 750 } });

    queue.enqueue(makeSegment(0));
    await vi.advanceTimersByTimeAsync(0);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(749);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(1);
    await settle();
    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(observed.accepted).toHaveLength(1);
    expect(observed.fatal).toHaveLength(0);
  });
});

describe('SegmentQueue — limits, drain and cancel', () => {
  it('counts only accepted cards toward the 60-segment cap and skips silent segments', async () => {
    // Use a smaller cap to exercise the same logic quickly; the default 60 is asserted above.
    const { api, analyzeAudio } = makeApi(async (_audio, _filename, options) => {
      if (options!.sequence === 1) {
        throw new ApiError('no_speech', 'No speech detected.', { status: 422 });
      }
      return makeResponse(options);
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({
      api,
      callbacks: observed.callbacks,
      maxAccepted: 2,
      backoffMs: noBackoff,
    });
    const segments = [makeSegment(0), makeSegment(1), makeSegment(2), makeSegment(3)];
    for (const segment of segments) {
      queue.enqueue(segment);
    }
    await settle();

    expect(observed.accepted.map((item) => item.number)).toEqual([1, 2]);
    expect(observed.accepted.map((item) => item.segment.sequence)).toEqual([0, 2]);
    expect(observed.skipped).toHaveLength(1);
    expect(observed.limited).toBe(1);
    expect(observed.fatal).toHaveLength(0);
    expect(analyzeAudio).toHaveBeenCalledTimes(3);
    expect(segments[3]!.blob).toBeNull();
    expect(segments.every((segment) => segment.blob === null)).toBe(true);
    expect(observed.drained).toBe(0);

    const afterLimit = makeSegment(4);
    expect(queue.enqueue(afterLimit)).toBe(false);
    expect(afterLimit.blob).toBeNull();
  });

  it('drains queued work sequentially after Stop, rejects new segments, and calls onDrained once', async () => {
    const gates: Array<Deferred<AudioResponse>> = [];
    const { api, analyzeAudio } = makeApi((_audio, _filename, options) => {
      const gate = deferred<AudioResponse>();
      gates.push(gate);
      return gate.promise.then((response) => response ?? makeResponse(options));
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const first = makeSegment(0);
    const second = makeSegment(1);

    queue.enqueue(first);
    queue.enqueue(second);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    let drainResolved = false;
    const drainPromise = queue.drain().then(() => {
      drainResolved = true;
    });
    await settle();
    expect(drainResolved).toBe(false);

    const rejected = makeSegment(2);
    expect(queue.enqueue(rejected)).toBe(false);
    expect(rejected.blob).toBeNull();

    gates[0]!.resolve(makeResponse(analyzeAudio.mock.calls[0]![2]));
    await settle();
    expect(analyzeAudio).toHaveBeenCalledTimes(2);
    expect(drainResolved).toBe(false);

    gates[1]!.resolve(makeResponse(analyzeAudio.mock.calls[1]![2]));
    await drainPromise;
    await settle();

    expect(observed.accepted.map((item) => item.number)).toEqual([1, 2]);
    expect(observed.drained).toBe(1);
    expect(first.blob).toBeNull();
    expect(second.blob).toBeNull();
    expect(drainResolved).toBe(true);
  });

  it('resolves drain immediately and calls onDrained once when nothing is in flight', async () => {
    const { api } = makeApi(async () => {
      throw new Error('not used');
    });
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });

    await queue.drain();
    expect(observed.drained).toBe(1);
  });

  it('cancels the in-flight request and pending segments, releasing blobs and ignoring late responses', async () => {
    const first = deferred<AudioResponse>();
    const { api, analyzeAudio } = makeApi(() => first.promise);
    const observed = collectCallbacks();
    const queue = new SegmentQueue({ api, callbacks: observed.callbacks, backoffMs: noBackoff });
    const inFlight = makeSegment(0);
    const pending = makeSegment(1);

    queue.enqueue(inFlight);
    queue.enqueue(pending);
    const callOptions = analyzeAudio.mock.calls[0]![2]!;
    const drainPromise = queue.drain();

    queue.cancel();
    await drainPromise;

    expect(callOptions.signal?.aborted).toBe(true);
    expect(inFlight.blob).toBeNull();
    expect(pending.blob).toBeNull();
    expect(queue.snapshot).toMatchObject({ pendingCount: 0, inFlightSequence: null });

    // Late resolution must not produce a card.
    first.resolve(makeResponse(callOptions));
    await settle();

    expect(observed.accepted).toHaveLength(0);
    expect(observed.fatal).toHaveLength(0);
    expect(observed.skipped).toHaveLength(0);
    expect(observed.drained).toBe(0);
    expect(analyzeAudio).toHaveBeenCalledTimes(1);

    // Cancelling again is a no-op.
    queue.cancel();
  });
});
