import { describe, expect, it } from 'vitest';
import {
  TARGET_SAMPLE_RATE,
  concatChunks,
  encodeWavBlob,
  encodeWavBytes,
  isTooShort,
  resampleLinear,
} from './wav';

function readAscii(bytes: Uint8Array, start: number, length: number): string {
  return String.fromCharCode(...bytes.slice(start, start + length));
}

describe('encodeWavBytes', () => {
  it('writes a canonical 16-bit mono PCM WAV header', () => {
    const samples = new Float32Array([0, 0.5, -0.5, 1]);
    const buffer = encodeWavBytes(samples, 16000);
    const bytes = new Uint8Array(buffer);
    const view = new DataView(buffer);

    expect(bytes.length).toBe(44 + samples.length * 2);
    expect(readAscii(bytes, 0, 4)).toBe('RIFF');
    expect(view.getUint32(4, true)).toBe(36 + samples.length * 2);
    expect(readAscii(bytes, 8, 4)).toBe('WAVE');
    expect(readAscii(bytes, 12, 4)).toBe('fmt ');
    expect(view.getUint32(16, true)).toBe(16);
    expect(view.getUint16(20, true)).toBe(1); // PCM
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint32(28, true)).toBe(32000); // byte rate
    expect(view.getUint16(32, true)).toBe(2); // block align
    expect(view.getUint16(34, true)).toBe(16); // bits per sample
    expect(readAscii(bytes, 36, 4)).toBe('data');
    expect(view.getUint32(40, true)).toBe(samples.length * 2);
  });

  it('encodes signed little-endian samples and clamps out-of-range values', () => {
    const buffer = encodeWavBytes(new Float32Array([0, 1, -1, 2, -2, 0.5]), 16000);
    const view = new DataView(buffer);
    expect(view.getInt16(44, true)).toBe(0);
    expect(view.getInt16(46, true)).toBe(32767);
    expect(view.getInt16(48, true)).toBe(-32768);
    expect(view.getInt16(50, true)).toBe(32767);
    expect(view.getInt16(52, true)).toBe(-32768);
    expect(view.getInt16(54, true)).toBe(16384); // 0.5 * 32767 rounded
  });

  it('produces an audio/wav blob of the expected size', async () => {
    const blob = encodeWavBlob(new Float32Array(1600), TARGET_SAMPLE_RATE);
    expect(blob.type).toBe('audio/wav');
    expect(blob.size).toBe(44 + 1600 * 2);
    const view = new DataView(await blob.arrayBuffer());
    expect(view.getUint32(24, true)).toBe(16000);
  });
});

describe('concatChunks', () => {
  it('concatenates chunks in order', () => {
    const result = concatChunks([
      new Float32Array([0.1, 0.2]),
      new Float32Array([0.3]),
      new Float32Array([0.4, 0.5]),
    ]);
    expect(Array.from(result)).toEqual([
      Math.fround(0.1),
      Math.fround(0.2),
      Math.fround(0.3),
      Math.fround(0.4),
      Math.fround(0.5),
    ]);
  });

  it('returns an empty array for no chunks', () => {
    expect(concatChunks([]).length).toBe(0);
  });
});

describe('resampleLinear', () => {
  it('returns a copy when rates match', () => {
    const input = new Float32Array([0.25, -0.25]);
    const output = resampleLinear(input, 16000, 16000);
    expect(Array.from(output)).toEqual([0.25, -0.25]);
    expect(output).not.toBe(input);
  });

  it('downsamples 48 kHz to 16 kHz with the expected length', () => {
    const input = new Float32Array(4800);
    for (let i = 0; i < input.length; i += 1) {
      input[i] = i / 4800;
    }
    const output = resampleLinear(input, 48000, 16000);
    expect(output.length).toBe(1600);
    expect(output[0]).toBeCloseTo(0, 5);
    expect(output[1]).toBeCloseTo(3 / 4800, 5);
    expect(output[1599]).toBeLessThanOrEqual(1);
  });

  it('upsamples 8 kHz to 16 kHz', () => {
    const output = resampleLinear(new Float32Array([0, 1]), 8000, 16000);
    expect(output.length).toBe(4);
    expect(Array.from(output)).toEqual([0, 0.5, 1, 1]);
  });

  it('handles an empty signal', () => {
    expect(resampleLinear(new Float32Array(0), 48000, 16000).length).toBe(0);
  });
});

describe('isTooShort', () => {
  it('matches the backend 0.25 second minimum', () => {
    expect(isTooShort(new Float32Array(3999), 16000)).toBe(true);
    expect(isTooShort(new Float32Array(4000), 16000)).toBe(false);
  });
});
