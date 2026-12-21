/** Live-mode view types shared by App, LivePanel, and tests. */

export type LivePhase = 'idle' | 'requesting' | 'listening' | 'draining';

export interface LiveSessionView {
  phase: LivePhase;
  pendingCount: number;
  inFlightSequence: number | null;
  inFlightClientSegmentId: string | null;
  acceptedCount: number;
  skippedCount: number;
  draining: boolean;
}

export interface LiveBanner {
  kind: 'hidden' | 'limit' | 'overflow' | 'mic';
  message: string;
}

export const INITIAL_LIVE_VIEW: LiveSessionView = {
  phase: 'idle',
  pendingCount: 0,
  inFlightSequence: null,
  inFlightClientSegmentId: null,
  acceptedCount: 0,
  skippedCount: 0,
  draining: false,
};

export const LIVE_SESSION_MAX_MS = 10 * 60 * 1000;
export const LIVE_SESSION_MAX_MINUTES = 10;
export const LIVE_TIMER_TICK_MS = 250;
