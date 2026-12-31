export type EntrySource = 'local' | 'live' | 'demo';

export interface LiveEntryMeta {
  /** 0-based segment emission order inside the live session. */
  sequence: number;
  /** 1-based accepted-card number. Skipped `no_speech` segments leave no gaps. */
  liveNumber: number;
  /** Session elapsed time when the segment ended, before upload. */
  sessionElapsedMs: number;
  /** Trimmed segment duration sent as WAV. */
  segmentDurationMs: number;
}

export interface EntryMeta {
  asrModel: string;
  asrEngine?: string;
  asrEngineName?: string;
  asrRuntime?: string;
  translationModel: string;
  audioDurationMs: number;
  totalMs: number;
  traditionalConversion: 'opencc-s2twp' | 'none';
  live?: LiveEntryMeta;
}

export interface ConversationEntry {
  id: string;
  source: EntrySource;
  transcriptZhTw: string;
  translationEn: string;
  createdAt: number;
  /** Present on live cards; used to deduplicate rendered entries. */
  clientSegmentId?: string;
  /** True when the English output trips the repetition-loop detector. */
  repetitionDetected?: boolean;
  meta?: EntryMeta;
}

/**
 * Lightweight client-side guard for Marian repetition loops
 * (e.g., "hi Hi Hi Hi Hi..."). Clamps display on mobile instead of
 * letting a bad decode take over the entire viewport.
 */
export function detectRepetition(text: string): boolean {
  const tokens = text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s]/gu, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  if (tokens.length < 8) return false;

  // Run-length check: 5+ identical words in a row.
  let run = 1;
  for (let i = 1; i < tokens.length; i += 1) {
    run = tokens[i] === tokens[i - 1] ? run + 1 : 1;
    if (run >= 5) return true;
  }

  // Unique-token ratio check for alternating loops.
  const unique = new Set(tokens).size;
  return unique / tokens.length < 0.25;
}

const timeFormatter = new Intl.DateTimeFormat(undefined, {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
});

export function formatEntryTime(timestamp: number): string {
  return timeFormatter.format(timestamp);
}
