/**
 * Pure helpers that turn captured PCM samples into a 16 kHz mono 16-bit WAV
 * blob. Kept free of Web Audio APIs so they can be unit-tested in Node/jsdom.
 */

export const TARGET_SAMPLE_RATE = 16_000;
export const MIN_DURATION_SECONDS = 0.25;
export const MAX_RECORDING_SECONDS = 12;

export function concatChunks(chunks: readonly Float32Array[]): Float32Array {
  let total = 0;
  for (const chunk of chunks) {
    total += chunk.length;
  }
  const output = new Float32Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    output.set(chunk, offset);
    offset += chunk.length;
  }
  return output;
}

/** Linear-interpolation resampler used as a fallback when OfflineAudioContext is unavailable. */
export function resampleLinear(input: Float32Array, inputRate: number, outputRate: number): Float32Array {
  if (inputRate === outputRate || input.length === 0) {
    return input.slice();
  }
  const outLength = Math.max(1, Math.round((input.length * outputRate) / inputRate));
  const output = new Float32Array(outLength);
  const step = inputRate / outputRate;
  const last = input.length - 1;
  for (let i = 0; i < outLength; i += 1) {
    const position = i * step;
    const index = Math.floor(position);
    if (index >= last) {
      output[i] = input[last] ?? 0;
      continue;
    }
    const fraction = position - index;
    const a = input[index] ?? 0;
    const b = input[index + 1] ?? 0;
    output[i] = a + (b - a) * fraction;
  }
  return output;
}

export function encodeWavBytes(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const bytesPerSample = 2;
  const dataLength = samples.length * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataLength);
  const view = new DataView(buffer);

  const writeText = (offset: number, text: string): void => {
    for (let i = 0; i < text.length; i += 1) {
      view.setUint8(offset + i, text.charCodeAt(i));
    }
  };

  writeText(0, 'RIFF');
  view.setUint32(4, 36 + dataLength, true);
  writeText(8, 'WAVE');
  writeText(12, 'fmt ');
  view.setUint32(16, 16, true); // PCM fmt chunk size
  view.setUint16(20, 1, true); // format = PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * bytesPerSample, true); // byte rate
  view.setUint16(32, bytesPerSample, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeText(36, 'data');
  view.setUint32(40, dataLength, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const raw = samples[i] ?? 0;
    const clamped = Math.max(-1, Math.min(1, raw));
    const int16 = clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
    view.setInt16(offset, int16, true);
    offset += bytesPerSample;
  }
  return buffer;
}

export function encodeWavBlob(samples: Float32Array, sampleRate = TARGET_SAMPLE_RATE): Blob {
  return new Blob([encodeWavBytes(samples, sampleRate)], { type: 'audio/wav' });
}

export function isTooShort(samples: Float32Array, sampleRate: number): boolean {
  return samples.length / sampleRate < MIN_DURATION_SECONDS;
}
