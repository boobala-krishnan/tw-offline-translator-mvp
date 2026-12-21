/**
 * Pure, deterministic energy-based voice activity detector and utterance
 * segmenter for live translation. No Web Audio or DOM APIs are used here so
 * the state machine can be unit-tested with synthetic PCM frames.
 *
 * Frames are 20 ms at the capture context's actual sample rate. Segment
 * trimming and the 8 s hard cap are sample-accurate; resampling to 16 kHz
 * happens only when a segment is emitted.
 */

export type VadState = 'idle' | 'onset' | 'speech' | 'trailing';

export type VadEmitReason = 'silence' | 'soft_cap' | 'hard_cap' | 'stop';

export interface VadSegment {
  /** Raw mono PCM at the sample rate supplied to the segmenter. Never > 8 s. */
  samples: Float32Array;
  /** Active speech time, excluding pre-roll and trimmed trailing silence. */
  activeSpeechMs: number;
  /** Total emitted audio duration including pre-roll/tail/carry. */
  durationMs: number;
  reason: VadEmitReason;
}

export interface VadOptions {
  sampleRate: number;
  frameMs?: number;
  preRollMs?: number;
  onsetFrames?: number;
  minActiveMs?: number;
  endSilenceMs?: number;
  softCapMs?: number;
  softEndSilenceMs?: number;
  hardCapMs?: number;
  trailingTailMs?: number;
  carryMs?: number;
  defaultFloor?: number;
  minFloor?: number;
  maxFloor?: number;
  alphaDown?: number;
  alphaUp?: number;
  startFactor?: number;
  holdFactor?: number;
}

export const VAD_DEFAULTS = {
  frameMs: 20,
  preRollMs: 300,
  onsetFrames: 3,
  minActiveMs: 400,
  endSilenceMs: 500,
  softCapMs: 6_000,
  softEndSilenceMs: 250,
  hardCapMs: 8_000,
  trailingTailMs: 200,
  carryMs: 200,
  defaultFloor: 0.006,
  minFloor: 0.0005,
  maxFloor: 0.08,
  alphaDown: 0.15,
  alphaUp: 0.02,
  startFactor: 3,
  holdFactor: 1.8,
} as const;

export function frameSamplesForRate(sampleRate: number, frameMs: number = VAD_DEFAULTS.frameMs): number {
  return Math.max(1, Math.round((sampleRate * frameMs) / 1000));
}

export function rmsOf(samples: Float32Array): number {
  if (samples.length === 0) {
    return 0;
  }
  let sum = 0;
  for (let index = 0; index < samples.length; index += 1) {
    const value = samples[index] ?? 0;
    sum += value * value;
  }
  return Math.sqrt(sum / samples.length);
}

function totalLength(chunks: readonly Float32Array[]): number {
  let total = 0;
  for (const chunk of chunks) {
    total += chunk.length;
  }
  return total;
}

function appendCapped(
  chunks: Float32Array[],
  chunk: Float32Array,
  maxSamples: number,
): Float32Array[] {
  if (maxSamples <= 0 || chunk.length === 0) {
    return [];
  }
  const next = [...chunks, chunk];
  let total = totalLength(next);
  while (next.length > 0 && total > maxSamples) {
    const excess = total - maxSamples;
    const first = next[0]!;
    if (first.length <= excess) {
      next.shift();
      total -= first.length;
    } else {
      next[0] = first.slice(excess);
      total -= excess;
    }
  }
  return next;
}

export class VadSegmenter {
  readonly sampleRate: number;
  readonly frameSamples: number;
  readonly frameDurationMs: number;

  private readonly onsetFrameCount: number;
  private readonly minActiveSamples: number;
  private readonly endSilenceSamples: number;
  private readonly softCapSamples: number;
  private readonly softEndSilenceSamples: number;
  private readonly hardCapSamples: number;
  private readonly tailSamples: number;
  private readonly carrySamples: number;
  private readonly preRollSamples: number;
  private readonly defaultFloor: number;
  private readonly minFloor: number;
  private readonly maxFloor: number;
  private readonly alphaDown: number;
  private readonly alphaUp: number;
  private readonly startFactor: number;
  private readonly holdFactor: number;

  private currentState: VadState = 'idle';
  private currentFloor: number;
  private preRoll: Float32Array[] = [];
  private onsetBuffer: Float32Array[] = [];
  private buffer: Float32Array[] = [];
  private totalBuffered = 0;
  private activeSamples = 0;
  private trailingSamples = 0;

  constructor(options: VadOptions) {
    if (!Number.isFinite(options.sampleRate) || options.sampleRate <= 0) {
      throw new RangeError('VadSegmenter requires a positive sample rate');
    }
    const merged: Required<VadOptions> = { ...VAD_DEFAULTS, ...options };
    this.sampleRate = options.sampleRate;
    this.frameSamples = frameSamplesForRate(options.sampleRate, merged.frameMs);
    this.frameDurationMs = (this.frameSamples / this.sampleRate) * 1000;

    const samples = (ms: number): number => Math.round((this.sampleRate * ms) / 1000);
    this.preRollSamples = samples(merged.preRollMs);
    this.onsetFrameCount = Math.max(1, Math.round(merged.onsetFrames));
    this.minActiveSamples = samples(merged.minActiveMs);
    this.endSilenceSamples = samples(merged.endSilenceMs);
    this.softCapSamples = samples(merged.softCapMs);
    this.softEndSilenceSamples = samples(merged.softEndSilenceMs);
    this.hardCapSamples = samples(merged.hardCapMs);
    this.tailSamples = samples(merged.trailingTailMs);
    this.carrySamples = samples(merged.carryMs);

    this.defaultFloor = merged.defaultFloor;
    this.minFloor = merged.minFloor;
    this.maxFloor = merged.maxFloor;
    this.currentFloor = Math.min(this.maxFloor, Math.max(this.minFloor, this.defaultFloor));
    this.alphaDown = merged.alphaDown;
    this.alphaUp = merged.alphaUp;
    this.startFactor = merged.startFactor;
    this.holdFactor = merged.holdFactor;
  }

  get state(): VadState {
    return this.currentState;
  }

  /** Current adaptive noise floor RMS estimate (exposed for tests/diagnostics). */
  get noiseFloor(): number {
    return this.currentFloor;
  }

  get startThreshold(): number {
    return this.currentFloor * this.startFactor;
  }

  get holdThreshold(): number {
    return this.currentFloor * this.holdFactor;
  }

  /**
   * Feed exactly one 20 ms frame. Returns a segment when the frame completes
   * an utterance (silence endpoint, soft cap, or hard cap); otherwise null.
   */
  processFrame(frame: Float32Array): VadSegment | null {
    if (frame.length !== this.frameSamples) {
      throw new RangeError(
        `Expected a frame of ${this.frameSamples} samples, received ${frame.length}`,
      );
    }
    const rms = rmsOf(frame);

    if (this.currentState === 'idle') {
      this.updateNoiseFloor(rms);
      if (rms > this.startThreshold) {
        this.currentState = 'onset';
        this.onsetBuffer = [frame];
        return null;
      }
      this.preRoll = appendCapped(this.preRoll, frame, this.preRollSamples);
      return null;
    }

    if (this.currentState === 'onset') {
      if (rms > this.startThreshold) {
        this.onsetBuffer.push(frame);
        if (this.onsetBuffer.length >= this.onsetFrameCount) {
          this.activateFromOnset();
        }
        return null;
      }
      // Onset was a short blip. Keep the failed frames as recent history so a
      // real utterance starting immediately afterwards still gets its pre-roll.
      for (const pending of this.onsetBuffer) {
        this.preRoll = appendCapped(this.preRoll, pending, this.preRollSamples);
      }
      this.preRoll = appendCapped(this.preRoll, frame, this.preRollSamples);
      this.onsetBuffer = [];
      this.currentState = 'idle';
      return null;
    }

    return this.processActiveFrame(frame, rms);
  }

  /**
   * Manual stop flush. Emits the in-progress utterance only when it contains
   * at least the minimum active speech; otherwise discards it.
   */
  stop(): VadSegment | null {
    if (this.currentState === 'speech' || this.currentState === 'trailing') {
      return this.finishSegment('stop');
    }
    this.reset();
    return null;
  }

  /** Discard all in-progress audio and return to idle. */
  reset(): void {
    this.currentState = 'idle';
    this.preRoll = [];
    this.onsetBuffer = [];
    this.buffer = [];
    this.totalBuffered = 0;
    this.activeSamples = 0;
    this.trailingSamples = 0;
  }

  private updateNoiseFloor(rms: number): void {
    const alpha = rms < this.currentFloor ? this.alphaDown : this.alphaUp;
    const next = this.currentFloor + (rms - this.currentFloor) * alpha;
    this.currentFloor = Math.min(this.maxFloor, Math.max(this.minFloor, next));
  }

  private activateFromOnset(): void {
    this.buffer = [...this.preRoll, ...this.onsetBuffer];
    this.totalBuffered = totalLength(this.buffer);
    this.activeSamples = totalLength(this.onsetBuffer);
    this.trailingSamples = 0;
    this.preRoll = [];
    this.onsetBuffer = [];
    this.currentState = 'speech';
  }

  private processActiveFrame(frame: Float32Array, rms: number): VadSegment | null {
    this.buffer.push(frame);
    this.totalBuffered += frame.length;

    if (rms > this.holdThreshold) {
      this.currentState = 'speech';
      this.activeSamples += frame.length;
      this.trailingSamples = 0;
    } else {
      this.currentState = 'trailing';
      this.trailingSamples += frame.length;
    }

    // Hard cap wins over endpoint processing so no emitted segment can exceed 8 s.
    if (this.totalBuffered >= this.hardCapSamples) {
      return this.emitHardCut();
    }

    if (this.currentState === 'trailing') {
      const endWindow =
        this.activeSamples >= this.softCapSamples
          ? this.softEndSilenceSamples
          : this.endSilenceSamples;
      if (this.trailingSamples >= endWindow) {
        return this.finishSegment(
          this.activeSamples >= this.softCapSamples ? 'soft_cap' : 'silence',
        );
      }
    }
    return null;
  }

  private hasMinimumSpeech(): boolean {
    return this.activeSamples >= this.minActiveSamples;
  }

  private emittedActiveMs(maxSamples: number): number {
    const active = Math.min(this.activeSamples, maxSamples);
    return Math.round((active / this.sampleRate) * 1000);
  }

  private buildPrefix(sampleCount: number): Float32Array {
    const length = Math.max(0, Math.min(sampleCount, this.totalBuffered));
    const output = new Float32Array(length);
    let offset = 0;
    for (const chunk of this.buffer) {
      if (offset >= length) {
        break;
      }
      const take = Math.min(chunk.length, length - offset);
      if (take === chunk.length) {
        output.set(chunk, offset);
      } else {
        output.set(chunk.subarray(0, take), offset);
      }
      offset += take;
    }
    return output;
  }

  private finishSegment(reason: Exclude<VadEmitReason, 'hard_cap'>): VadSegment | null {
    if (!this.hasMinimumSpeech()) {
      this.reset();
      return null;
    }
    const dropTrailing = Math.max(0, this.trailingSamples - this.tailSamples);
    const length = Math.max(0, this.totalBuffered - dropTrailing);
    const samples = this.buildPrefix(length);
    const segment: VadSegment = {
      samples,
      activeSpeechMs: this.emittedActiveMs(samples.length),
      durationMs: Math.round((samples.length / this.sampleRate) * 1000),
      reason,
    };
    this.reset();
    return segment;
  }

  private emitHardCut(): VadSegment {
    const samples = this.buildPrefix(this.hardCapSamples);
    const segment: VadSegment = {
      samples,
      activeSpeechMs: this.emittedActiveMs(samples.length),
      durationMs: Math.round((samples.length / this.sampleRate) * 1000),
      reason: 'hard_cap',
    };

    // Carry the last ~200 ms into the next segment's pre-roll and continue in
    // SPEECH, matching the documented state machine (EMIT -> SPEECH).
    const carryLength = Math.min(this.carrySamples, samples.length);
    const carry = samples.slice(samples.length - carryLength);
    this.currentState = 'speech';
    this.preRoll = [];
    this.onsetBuffer = [];
    this.buffer = carry.length > 0 ? [carry] : [];
    this.totalBuffered = carry.length;
    this.activeSamples = 0;
    this.trailingSamples = 0;
    return segment;
  }
}
