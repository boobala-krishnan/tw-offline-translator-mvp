import { ApiError, type LinguaTwApi } from '../api/client';
import type { AudioResponse } from '../api/types';
import type { LiveSegment } from '../audio/live';

export const MAX_PENDING_SEGMENTS = 4;
export const BACKLOG_WARNING_DEPTH = 2;
export const MAX_ACCEPTED_SEGMENTS = 60;

/**
 * Timeout sizing from the Phase 0 measurements recorded in docs/EVALS.md:
 * - cold start (first request loads both models): max(30 s, 2 × ~5.9 s) = 30 s
 * - warm p95 backend total ~2.0 s: max(12 s, 2.5 × ~2.0 s) = 12 s
 */
export const LIVE_COLD_START_TIMEOUT_MS = 30_000;
export const LIVE_WARM_TIMEOUT_MS = 12_000;
export const HTTP_RETRY_BACKOFF_MS = 750;
export const NETWORK_RETRY_BACKOFF_MS = 500;

export type QueueFailureReason =
  | 'timeout'
  | 'validation'
  | 'contract'
  | 'backend_unavailable'
  | 'backend_error';

export interface QueueFailure {
  error: ApiError;
  reason: QueueFailureReason;
}

export interface SegmentQueueSnapshot {
  pendingCount: number;
  inFlightSequence: number | null;
  inFlightClientSegmentId: string | null;
  acceptedCount: number;
  skippedCount: number;
  draining: boolean;
}

export interface SegmentQueueCallbacks {
  onUpdate?: (snapshot: SegmentQueueSnapshot) => void;
  /** Called once per accepted (200) segment, in sequence order. */
  onAccepted?: (result: AudioResponse, segment: LiveSegment, acceptedNumber: number) => void;
  /** Called when the backend returned 422 no_speech; not counted as accepted. */
  onSkipped?: (segment: LiveSegment, skippedCount: number) => void;
  /** Non-retryable or retry-exhausted failure; pending blobs have already been released. */
  onFatal?: (failure: QueueFailure, segment: LiveSegment) => void;
  /** A new segment arrived while 4 were already pending; pending blobs were released. */
  onOverflow?: (segment: LiveSegment, snapshot: SegmentQueueSnapshot) => void;
  /** The accepted-card cap was reached; pending blobs were released. */
  onLimitReached?: () => void;
  /** Manual drain or overflow drain completed (not called on cancel/fatal/limit). */
  onDrained?: () => void;
}

export interface SegmentQueueOptions {
  api: LinguaTwApi;
  callbacks?: SegmentQueueCallbacks;
  /** Explicit local ASR engine ID; omitted keeps the backend default (Whisper). */
  asrModel?: string;
  maxPending?: number;
  maxAccepted?: number;
  coldStartTimeoutMs?: number;
  warmTimeoutMs?: number;
  backoffMs?: { http?: number; network?: number };
}

type ProcessOutcome = 'accepted' | 'skipped' | 'fatal' | 'limit' | 'cancelled';

function releaseBlob(segment: LiveSegment): void {
  segment.blob = null;
}

function isApiError(caught: unknown): caught is ApiError {
  return caught instanceof ApiError;
}

function toQueueError(caught: unknown): ApiError {
  if (isApiError(caught)) {
    return caught;
  }
  return new ApiError('backend_unreachable', 'Could not reach the local backend.', {
    retryable: true,
  });
}

function retryKind(error: ApiError): 'http' | 'network' | null {
  if (error.code === 'backend_unreachable') {
    return 'network';
  }
  if (error.status === 502 || error.status === 503 || error.status === 504) {
    return 'http';
  }
  return null;
}

/**
 * Sequential, bounded upload queue for live segments.
 *
 * - One request is in flight at a time; uploads overlap capture naturally.
 * - Pending depth 4: a fifth segment overflows and stops the session.
 * - Retries once for network errors and HTTP 502/503/504 (including
 *   backend_busy); never retries client timeouts.
 * - 422 is dispatched by structured code: no_speech is skipped silently,
 *   any other 422 stops the session as a non-retryable contract error.
 * - Blobs are nulled/released as soon as they are uploaded or discarded.
 */
export class SegmentQueue {
  private readonly api: LinguaTwApi;
  private readonly callbacks: SegmentQueueCallbacks;
  private readonly maxPending: number;
  private readonly maxAccepted: number;
  private readonly coldStartTimeoutMs: number;
  private readonly warmTimeoutMs: number;
  private readonly backoffHttpMs: number;
  private readonly backoffNetworkMs: number;
  private readonly asrModel: string | undefined;

  private pending: LiveSegment[] = [];
  private inFlight: LiveSegment | null = null;
  private activeController: AbortController | null = null;
  private acceptedCount = 0;
  private skippedCount = 0;
  private accepting = true;
  private draining = false;
  private cancelled = false;
  private failed = false;
  private overflowed = false;
  private limitReached = false;
  private working = false;

  private backoffTimer: ReturnType<typeof setTimeout> | null = null;
  private backoffResolve: (() => void) | null = null;
  private drainWaiters: Array<() => void> = [];

  constructor(options: SegmentQueueOptions) {
    this.api = options.api;
    this.callbacks = options.callbacks ?? {};
    this.maxPending = options.maxPending ?? MAX_PENDING_SEGMENTS;
    this.maxAccepted = options.maxAccepted ?? MAX_ACCEPTED_SEGMENTS;
    this.coldStartTimeoutMs = options.coldStartTimeoutMs ?? LIVE_COLD_START_TIMEOUT_MS;
    this.warmTimeoutMs = options.warmTimeoutMs ?? LIVE_WARM_TIMEOUT_MS;
    this.backoffHttpMs = options.backoffMs?.http ?? HTTP_RETRY_BACKOFF_MS;
    this.backoffNetworkMs = options.backoffMs?.network ?? NETWORK_RETRY_BACKOFF_MS;
    this.asrModel = options.asrModel?.trim() || undefined;
  }

  get snapshot(): SegmentQueueSnapshot {
    return {
      pendingCount: this.pending.length,
      inFlightSequence: this.inFlight ? this.inFlight.sequence : null,
      inFlightClientSegmentId: this.inFlight ? this.inFlight.clientSegmentId : null,
      acceptedCount: this.acceptedCount,
      skippedCount: this.skippedCount,
      draining: this.draining,
    };
  }

  /**
   * Accept a captured segment. Returns false when the segment was rejected
   * (overflow or no longer accepting); its blob is released in that case.
   */
  enqueue(segment: LiveSegment): boolean {
    if (!this.accepting || this.cancelled || this.failed || this.overflowed || this.limitReached) {
      releaseBlob(segment);
      return false;
    }

    if (this.pending.length >= this.maxPending) {
      releaseBlob(segment);
      this.accepting = false;
      this.overflowed = true;
      this.draining = true;
      this.releasePending();
      this.notify();
      this.callbacks.onOverflow?.(segment, this.snapshot);
      // The single in-flight request is allowed to finish; Cancel can abort it.
      if (!this.working) {
        this.completeWithoutWorker();
      }
      return false;
    }

    this.pending.push(segment);
    this.notify();
    void this.runWorker();
    return true;
  }

  /**
   * Manual Stop / overflow drain: stop accepting, finish the in-flight request
   * and all already-queued segments sequentially. Resolves when settled.
   */
  drain(): Promise<void> {
    if (this.cancelled) {
      return Promise.resolve();
    }
    this.accepting = false;
    this.draining = true;
    this.notify();
    if (!this.working && this.pending.length === 0 && this.inFlight === null) {
      const promise = Promise.resolve();
      if (!this.failed && !this.limitReached) {
        this.callbacks.onDrained?.();
      }
      return promise;
    }
    const promise = new Promise<void>((resolve) => {
      this.drainWaiters.push(resolve);
    });
    if (!this.working && this.pending.length > 0) {
      void this.runWorker();
    }
    return promise;
  }

  /**
   * Cancel: abort queued and in-flight work, release every blob, and ignore
   * late responses.
   */
  cancel(): void {
    if (this.cancelled) {
      return;
    }
    this.cancelled = true;
    this.accepting = false;
    this.draining = false;
    this.overflowed = false;
    this.failed = false;
    this.cancelBackoff();
    this.activeController?.abort();
    this.activeController = null;
    if (this.inFlight) {
      releaseBlob(this.inFlight);
    }
    this.inFlight = null;
    this.releasePending();
    this.resolveDrainWaiters();
    this.notify();
  }

  private async runWorker(): Promise<void> {
    if (this.working) {
      return;
    }
    this.working = true;
    this.notify();
    try {
      while (
        !this.cancelled &&
        !this.failed &&
        !this.overflowed &&
        !this.limitReached &&
        this.pending.length > 0
      ) {
        const segment = this.pending.shift()!;
        this.inFlight = segment;
        this.notify();
        const outcome = await this.processSegment(segment);
        releaseBlob(segment);
        this.inFlight = null;
        this.activeController = null;
        if (this.cancelled) {
          break;
        }
        this.notify();
        if (outcome === 'fatal' || outcome === 'cancelled') {
          break;
        }
      }
    } finally {
      this.working = false;
      this.inFlight = null;
      this.activeController = null;
      const naturalDrain =
        !this.cancelled && !this.failed && !this.limitReached && (this.draining || this.overflowed);
      if (this.cancelled) {
        this.resolveDrainWaiters();
      } else {
        this.resolveDrainWaiters();
        if (naturalDrain) {
          this.callbacks.onDrained?.();
        }
      }
      this.notify();
    }
  }

  private completeWithoutWorker(): void {
    this.resolveDrainWaiters();
    if (!this.cancelled && !this.failed && !this.limitReached) {
      this.callbacks.onDrained?.();
    }
    this.notify();
  }

  private resolveDrainWaiters(): void {
    const waiters = this.drainWaiters;
    this.drainWaiters = [];
    for (const resolve of waiters) {
      resolve();
    }
  }

  private notify(): void {
    this.callbacks.onUpdate?.(this.snapshot);
  }

  private releasePending(): void {
    for (const pending of this.pending) {
      releaseBlob(pending);
    }
    this.pending = [];
  }

  private async processSegment(segment: LiveSegment): Promise<ProcessOutcome> {
    const blob = segment.blob;
    if (!blob) {
      this.fail(
        segment,
        new ApiError('invalid_response', 'The live audio segment was empty.', {
          status: 0,
          retryable: false,
        }),
        'contract',
      );
      return 'fatal';
    }

    let retries = 0;
    for (;;) {
      if (this.cancelled) {
        return 'cancelled';
      }
      const controller = new AbortController();
      this.activeController = controller;
      try {
        const result = await this.api.analyzeAudio(blob, `linguatw-live-${segment.sequence}.wav`, {
          signal: controller.signal,
          timeoutMs: segment.sequence === 0 ? this.coldStartTimeoutMs : this.warmTimeoutMs,
          clientSegmentId: segment.clientSegmentId,
          sequence: segment.sequence,
          ...(this.asrModel ? { asrModel: this.asrModel } : {}),
        });
        if (this.cancelled) {
          return 'cancelled';
        }
        if (
          result.client_segment_id !== segment.clientSegmentId ||
          result.sequence !== segment.sequence
        ) {
          this.fail(
            segment,
            new ApiError(
              'invalid_response',
              'The local backend response did not match the live segment.',
              { status: 0, retryable: false },
            ),
            'contract',
          );
          return 'fatal';
        }

        this.acceptedCount += 1;
        const acceptedNumber = this.acceptedCount;
        this.callbacks.onAccepted?.(result, segment, acceptedNumber);
        if (this.acceptedCount >= this.maxAccepted) {
          this.limitReached = true;
          this.accepting = false;
          this.releasePending();
          this.callbacks.onLimitReached?.();
          this.notify();
          return 'limit';
        }
        this.notify();
        return 'accepted';
      } catch (caught) {
        if (this.cancelled) {
          return 'cancelled';
        }
        const error = toQueueError(caught);

        if (error.status === 422 && error.code === 'no_speech') {
          this.skippedCount += 1;
          this.callbacks.onSkipped?.(segment, this.skippedCount);
          this.notify();
          return 'skipped';
        }
        if (error.status === 422) {
          this.fail(segment, error, 'validation');
          return 'fatal';
        }
        if (error.code === 'timeout') {
          // Never retry timeouts: the previous Whisper call may still hold the ASR lock.
          this.fail(segment, error, 'timeout');
          return 'fatal';
        }

        const kind = retryKind(error);
        if (kind !== null && retries < 1) {
          retries += 1;
          const delay = kind === 'http' ? this.backoffHttpMs : this.backoffNetworkMs;
          await this.waitBackoff(delay);
          if (this.cancelled) {
            return 'cancelled';
          }
          continue;
        }
        this.fail(segment, error, kind !== null ? 'backend_unavailable' : 'backend_error');
        return 'fatal';
      } finally {
        if (this.activeController === controller) {
          this.activeController = null;
        }
      }
    }
  }

  private fail(segment: LiveSegment, error: ApiError, reason: QueueFailureReason): void {
    this.failed = true;
    this.accepting = false;
    this.releasePending();
    this.callbacks.onFatal?.({ error, reason }, segment);
    this.notify();
  }

  private waitBackoff(ms: number): Promise<void> {
    if (ms <= 0) {
      return Promise.resolve();
    }
    return new Promise<void>((resolve) => {
      const done = (): void => {
        this.backoffTimer = null;
        this.backoffResolve = null;
        resolve();
      };
      this.backoffResolve = done;
      this.backoffTimer = setTimeout(done, ms);
    });
  }

  private cancelBackoff(): void {
    if (this.backoffTimer !== null) {
      clearTimeout(this.backoffTimer);
      this.backoffTimer = null;
    }
    const resolve = this.backoffResolve;
    this.backoffResolve = null;
    resolve?.();
  }
}
