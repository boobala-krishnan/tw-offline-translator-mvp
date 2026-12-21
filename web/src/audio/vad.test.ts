import { describe, expect, it } from 'vitest';
import {
  VAD_DEFAULTS,
  VadSegmenter,
  frameSamplesForRate,
  rmsOf,
  type VadSegment,
} from './vad';

const RATE = 16_000;
const FRAME = frameSamplesForRate(RATE);
const FRAME_MS = 20;

function frame(value: number): Float32Array {
  return new Float32Array(FRAME).fill(value);
}

function feed(segmenter: VadSegmenter, count: number, value: number): VadSegment[] {
  const emitted: VadSegment[] = [];
  for (let index = 0; index < count; index += 1) {
    const segment = segmenter.processFrame(frame(value));
    if (segment) {
      emitted.push(segment);
    }
  }
  return emitted;
}

function newSegmenter(): VadSegmenter {
  return new VadSegmenter({ sampleRate: RATE });
}

describe('VadSegmenter framing and basics', () => {
  it('derives 20 ms frame sizes from the actual capture sample rate', () => {
    expect(frameSamplesForRate(16_000)).toBe(320);
    expect(frameSamplesForRate(44_100)).toBe(882);
    expect(frameSamplesForRate(48_000)).toBe(960);

    const segmenter = new VadSegmenter({ sampleRate: 48_000 });
    expect(segmenter.frameSamples).toBe(960);
    expect(segmenter.frameDurationMs).toBeCloseTo(20, 5);
    expect(() => segmenter.processFrame(new Float32Array(320))).toThrow(RangeError);
    expect(() => new VadSegmenter({ sampleRate: 0 })).toThrow(RangeError);
  });

  it('keeps idle through silence and emits nothing', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 250, 0)).toEqual([]);
    expect(segmenter.state).toBe('idle');
    expect(segmenter.stop()).toBeNull();
  });

  it('computes RMS correctly', () => {
    expect(rmsOf(new Float32Array([1, -1, 1, -1]))).toBeCloseTo(1, 6);
    expect(rmsOf(new Float32Array([0, 0, 0]))).toBe(0);
    expect(rmsOf(new Float32Array([]))).toBe(0);
  });
});

describe('VadSegmenter pre-roll, minimum speech, and tail trimming', () => {
  it('prepends 300 ms of pre-roll and trims 500 ms trailing silence to 200 ms', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 20, 0)).toEqual([]);
    // 20 speech frames = 400 ms active speech (including the 3 onset frames).
    expect(feed(segmenter, 20, 0.1)).toEqual([]);
    // 24 silent frames = 480 ms: below the 500 ms endpoint window.
    expect(feed(segmenter, 24, 0)).toEqual([]);

    const emitted = feed(segmenter, 1, 0);
    expect(emitted).toHaveLength(1);
    const segment = emitted[0]!;
    expect(segment.reason).toBe('silence');
    expect(segment.activeSpeechMs).toBe(400);
    // 300 ms pre-roll + 400 ms speech + 200 ms retained tail = 900 ms.
    expect(segment.durationMs).toBe(900);
    expect(segment.samples.length).toBe((900 / 1000) * RATE);

    // Verify exact layout: pre-roll silence, speech, trimmed 200 ms tail.
    expect(segment.samples[0]).toBe(0);
    expect(segment.samples[15 * FRAME - 1]).toBe(0);
    expect(segment.samples[15 * FRAME]).toBeCloseTo(0.1, 5);
    expect(segment.samples[35 * FRAME - 1]).toBeCloseTo(0.1, 5);
    expect(segment.samples[35 * FRAME]).toBe(0);
    expect(segment.samples[45 * FRAME - 1]).toBe(0);
    expect(segmenter.state).toBe('idle');
  });

  it('rejects a 60 ms noise blip even with pre-roll and tail present', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 20, 0)).toEqual([]);
    // 3 frames triggers ONSET -> SPEECH, but only 60 ms is active speech.
    expect(feed(segmenter, 3, 0.1)).toEqual([]);
    expect(feed(segmenter, 25, 0)).toEqual([]);
    expect(segmenter.state).toBe('idle');
    expect(segmenter.noiseFloor).toBeGreaterThan(0);
  });

  it('rejects 380 ms of active speech and accepts exactly 400 ms', () => {
    const rejected = newSegmenter();
    expect(feed(rejected, 19, 0.1)).toEqual([]);
    expect(feed(rejected, 25, 0)).toEqual([]);
    expect(rejected.state).toBe('idle');

    const accepted = newSegmenter();
    expect(feed(accepted, 19, 0.1)).toEqual([]);
    expect(feed(accepted, 1, 0.1)).toEqual([]);
    const emitted = feed(accepted, 25, 0);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.activeSpeechMs).toBe(400);
  });

  it('restores active speech after a short pause and resets the trailing counter', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 15, 0.1)).toEqual([]);
    // 400 ms of silence: still below the 500 ms endpoint window.
    expect(feed(segmenter, 20, 0)).toEqual([]);
    expect(segmenter.state).toBe('trailing');
    // Speech resumes; the prior pause no longer counts toward endpointing.
    expect(feed(segmenter, 10, 0.1)).toEqual([]);
    expect(feed(segmenter, 24, 0)).toEqual([]);
    const emitted = feed(segmenter, 1, 0);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.activeSpeechMs).toBe(500);
  });
});

describe('VadSegmenter soft cap and hard cap', () => {
  it('shortens the end window to 250 ms once active speech reaches 6 s', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 300, 0.1)).toEqual([]);
    expect(segmenter.state).toBe('speech');
    // 12 silent frames = 240 ms: still under the shortened 250 ms window.
    expect(feed(segmenter, 12, 0)).toEqual([]);
    const emitted = feed(segmenter, 1, 0);
    expect(emitted).toHaveLength(1);
    const segment = emitted[0]!;
    expect(segment.reason).toBe('soft_cap');
    expect(segment.activeSpeechMs).toBe(VAD_DEFAULTS.softCapMs);
    // 300 active + 10 retained tail frames (the 13th silence frame pushes the
    // 260 ms trailing region past 250 ms, then it is trimmed to 200 ms).
    expect(segment.durationMs).toBe(6_200);
  });

  it('keeps the 500 ms end window when active speech is just under 6 s', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 299, 0.1)).toEqual([]);
    expect(feed(segmenter, 13, 0)).toEqual([]);
    expect(feed(segmenter, 11, 0)).toEqual([]);
    const emitted = feed(segmenter, 1, 0);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.reason).toBe('silence');
    expect(emitted[0]!.activeSpeechMs).toBe(5_980);
    expect(emitted[0]!.durationMs).toBe(299 * FRAME_MS + 10 * FRAME_MS);
  });

  it('hard-cuts continuous speech at exactly 8 s including pre-roll', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 15, 0)).toEqual([]);
    // 385 speech frames + 15 pre-roll frames = 400 frames = 8 s.
    expect(feed(segmenter, 384, 0.1)).toEqual([]);
    const emitted = feed(segmenter, 1, 0.1);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.reason).toBe('hard_cap');
    expect(emitted[0]!.durationMs).toBe(8_000);
    expect(emitted[0]!.samples.length).toBe(8 * RATE);
    expect(emitted[0]!.activeSpeechMs).toBe(7_700);
  });

  it('carries the last 200 ms into the next segment after a hard cut', () => {
    const segmenter = newSegmenter();
    // Immediate speech: first hard cut after 400 frames (8 s).
    expect(feed(segmenter, 399, 0.1)).toEqual([]);
    const first = feed(segmenter, 1, 0.1);
    expect(first).toHaveLength(1);
    expect(segmenter.state).toBe('speech');

    // Continue with a distinct amplitude so the carryover is identifiable.
    expect(feed(segmenter, 20, 0.2)).toEqual([]);
    expect(feed(segmenter, 24, 0)).toEqual([]);
    const second = feed(segmenter, 1, 0);
    expect(second).toHaveLength(1);
    const segment = second[0]!;
    expect(segment.reason).toBe('silence');
    // 200 ms carry + 400 ms active speech + 200 ms tail = 800 ms.
    expect(segment.durationMs).toBe(800);
    expect(segment.activeSpeechMs).toBe(400);
    expect(segment.samples.length).toBe((800 / 1000) * RATE);
    // First 10 frames are the 0.1 carry; next 20 frames are the new 0.2 speech.
    expect(segment.samples[0]).toBeCloseTo(0.1, 5);
    expect(segment.samples[10 * FRAME - 1]).toBeCloseTo(0.1, 5);
    expect(segment.samples[10 * FRAME]).toBeCloseTo(0.2, 5);
    expect(segment.samples[30 * FRAME - 1]).toBeCloseTo(0.2, 5);
    expect(segment.samples[30 * FRAME]).toBe(0);
  });

  it('never emits a segment longer than 8 s across a long continuous utterance', () => {
    const segmenter = newSegmenter();
    const emitted: { index: number; segment: VadSegment }[] = [];
    for (let index = 1; index <= 900; index += 1) {
      const segment = segmenter.processFrame(frame(0.1));
      if (segment) {
        emitted.push({ index, segment });
      }
    }
    expect(emitted.map((item) => item.index)).toEqual([400, 790]);
    for (const { segment } of emitted) {
      expect(segment.reason).toBe('hard_cap');
      expect(segment.durationMs).toBeLessThanOrEqual(8_000);
      expect(segment.samples.length).toBeLessThanOrEqual(8 * RATE);
    }
    expect(emitted[0]!.segment.activeSpeechMs).toBe(8_000);
    expect(emitted[1]!.segment.activeSpeechMs).toBe(7_800);
  });
});

describe('VadSegmenter noise floor adaptation', () => {
  it('detects speech immediately after Start without calibration silence', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 19, 0.05)).toEqual([]);
    expect(feed(segmenter, 1, 0.05)).toEqual([]);
    const emitted = feed(segmenter, 25, 0);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.activeSpeechMs).toBe(400);
    // No pre-roll existed, so the segment is just speech plus 200 ms tail.
    expect(emitted[0]!.durationMs).toBe(600);
  });

  it('does not trigger on steady background noise below the start threshold', () => {
    const segmenter = newSegmenter();
    // Default floor is 0.006 -> start threshold 0.018; 0.01 stays under it.
    expect(feed(segmenter, 500, 0.01)).toEqual([]);
    expect(segmenter.state).toBe('idle');
    // Once speech starts at 0.1 it is still detected.
    expect(feed(segmenter, 20, 0.1)).toEqual([]);
    expect(feed(segmenter, 25, 0)).toHaveLength(1);
  });

  it('decays the noise floor faster downward than upward and clamps it', () => {
    const rising = new VadSegmenter({ sampleRate: RATE, defaultFloor: 0.02 });
    rising.processFrame(frame(0.04)); // below 3x floor = 0.06
    const rise = rising.noiseFloor - 0.02;

    const falling = new VadSegmenter({ sampleRate: RATE, defaultFloor: 0.02 });
    falling.processFrame(frame(0)); // above 0.02 -> decay toward 0
    const fall = 0.02 - falling.noiseFloor;

    expect(rise).toBeGreaterThan(0);
    expect(fall).toBeGreaterThan(rise * 5);
    expect(falling.noiseFloor).toBeGreaterThanOrEqual(VAD_DEFAULTS.minFloor);

    const clampedHigh = new VadSegmenter({
      sampleRate: RATE,
      defaultFloor: 0.02,
      maxFloor: 0.03,
    });
    for (let index = 0; index < 500; index += 1) {
      clampedHigh.processFrame(frame(0.08)); // below 3x floor until clamped
    }
    expect(clampedHigh.noiseFloor).toBeLessThanOrEqual(0.03);
    expect(clampedHigh.noiseFloor).toBeGreaterThanOrEqual(VAD_DEFAULTS.minFloor);
  });

  it('keeps failed onset frames in history so speech right after a blip still has pre-roll', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 20, 0)).toEqual([]);
    expect(feed(segmenter, 2, 0.1)).toEqual([]); // failed onset
    expect(feed(segmenter, 1, 0)).toEqual([]);
    expect(segmenter.state).toBe('idle');
    expect(feed(segmenter, 20, 0.1)).toEqual([]);
    const emitted = feed(segmenter, 25, 0);
    expect(emitted).toHaveLength(1);
    expect(emitted[0]!.activeSpeechMs).toBe(400);
    // 300 ms pre-roll was available from the frames before onset.
    expect(emitted[0]!.durationMs).toBe(900);
  });
});

describe('VadSegmenter manual stop', () => {
  it('flushes an utterance with at least 400 ms of active speech', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 20, 0.1)).toEqual([]);
    const segment = segmenter.stop();
    expect(segment).not.toBeNull();
    expect(segment!.reason).toBe('stop');
    expect(segment!.activeSpeechMs).toBe(400);
    expect(segment!.durationMs).toBe(400);
    expect(segmenter.state).toBe('idle');
    expect(segmenter.stop()).toBeNull();
  });

  it('includes pre-roll and available trailing silence up to 200 ms on stop flush', () => {
    const withSmallTail = newSegmenter();
    expect(feed(withSmallTail, 15, 0)).toEqual([]);
    expect(feed(withSmallTail, 20, 0.1)).toEqual([]);
    expect(feed(withSmallTail, 5, 0)).toEqual([]);
    const small = withSmallTail.stop();
    expect(small).not.toBeNull();
    expect(small!.durationMs).toBe(300 + 400 + 100);

    const withLongTail = newSegmenter();
    expect(feed(withLongTail, 15, 0)).toEqual([]);
    expect(feed(withLongTail, 20, 0.1)).toEqual([]);
    expect(feed(withLongTail, 15, 0)).toEqual([]);
    const long = withLongTail.stop();
    expect(long).not.toBeNull();
    expect(long!.durationMs).toBe(300 + 400 + 200);
  });

  it('discards utterances below 400 ms of active speech on stop', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 19, 0.1)).toEqual([]);
    expect(segmenter.stop()).toBeNull();
    expect(segmenter.state).toBe('idle');

    // Stop during ONSET also discards.
    expect(feed(segmenter, 2, 0.1)).toEqual([]);
    expect(segmenter.state).toBe('onset');
    expect(segmenter.stop()).toBeNull();

    // State is clean for the next utterance.
    expect(feed(segmenter, 20, 0.1)).toEqual([]);
    expect(feed(segmenter, 25, 0)).toHaveLength(1);
  });

  it('discards below-threshold active speech after a hard cut carryover', () => {
    const segmenter = newSegmenter();
    expect(feed(segmenter, 400, 0.1)).toHaveLength(1);
    // Only 200 ms of speech after the hard cut: carry + active < min active.
    expect(feed(segmenter, 10, 0.1)).toEqual([]);
    expect(segmenter.stop()).toBeNull();
    expect(segmenter.state).toBe('idle');
  });
});
