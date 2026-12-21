import { describe, expect, it } from 'vitest';
import { detectRepetition } from './conversation';

describe('detectRepetition', () => {
  it('returns false for short or normal translations', () => {
    expect(detectRepetition('')).toBe(false);
    expect(detectRepetition('Excuse me, where is the MRT station?')).toBe(false);
    expect(detectRepetition('hi hi hi hi')).toBe(false);
    expect(
      detectRepetition('Go straight for two intersections and you will see the station on your left.'),
    ).toBe(false);
  });

  it('detects runs of 5 or more identical consecutive words', () => {
    expect(detectRepetition('hi Hi Hi Hi hi thank you very much')).toBe(true);
    expect(detectRepetition('Please wait wait wait wait wait a moment please')).toBe(true);
  });

  it('detects alternating repetition loops with low unique-token ratio', () => {
    expect(detectRepetition('yes no yes no yes no yes no yes no')).toBe(true);
    expect(detectRepetition('thank you thank you thank you thank you thank you')).toBe(true);
  });

  it('ignores punctuation differences when checking repeated words', () => {
    expect(detectRepetition('hi, Hi! hi. HI? hi; there friend today')).toBe(true);
  });
});
