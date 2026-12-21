/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { DEMO_NOTE, DEMO_PHRASES, nextDemoPhrase } from './phrasebook';

describe('demo phrasebook', () => {
  it('contains non-empty Traditional Chinese and English pairs', () => {
    expect(DEMO_PHRASES.length).toBeGreaterThanOrEqual(6);
    for (const phrase of DEMO_PHRASES) {
      expect(phrase.transcriptZhTw.trim().length).toBeGreaterThan(0);
      expect(phrase.translationEn.trim().length).toBeGreaterThan(0);
    }
  });

  it('is deterministic and wraps around forwards and backwards', () => {
    expect(nextDemoPhrase(0)).toEqual({ phrase: DEMO_PHRASES[0], resolvedIndex: 0 });
    expect(nextDemoPhrase(DEMO_PHRASES.length)).toEqual({
      phrase: DEMO_PHRASES[0],
      resolvedIndex: 0,
    });
    expect(nextDemoPhrase(DEMO_PHRASES.length + 3).resolvedIndex).toBe(3);
    expect(nextDemoPhrase(-1).resolvedIndex).toBe(DEMO_PHRASES.length - 1);
    expect(nextDemoPhrase(2)).toEqual(nextDemoPhrase(2));
  });

  it('labels demo output as a phrasebook rather than model output', () => {
    expect(DEMO_NOTE.toLowerCase()).toContain('phrasebook');
    expect(DEMO_NOTE.toLowerCase()).toContain('no model');
  });

  it('stays in sync with backend/linguatw/services/demo.py', () => {
    const pythonPath = resolve(process.cwd(), '../backend/linguatw/services/demo.py');
    const pythonSource = readFileSync(pythonPath, 'utf8');
    const matches = [...pythonSource.matchAll(/DemoPhrase\("([^"]+)", "([^"]+)"\)/g)];
    const backendPhrases = matches.map((match) => ({
      transcriptZhTw: match[1],
      translationEn: match[2],
    }));
    expect(backendPhrases).toEqual(DEMO_PHRASES);
  });
});
