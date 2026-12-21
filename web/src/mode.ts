export type Mode = 'local' | 'demo';

/** Alias for compatibility with mobile UI design docs. */
export type AppMode = Mode;

export type RecordingState = 'idle' | 'requesting' | 'recording' | 'processing';

/** Local backend sub-modes. Single clip stays the default fallback. */
export type LocalSubmode = 'single' | 'live';

/** Mobile UI capture mode. */
export type LocalCaptureMode = 'live' | 'single';

/** Full live session state machine. */
export type LiveSessionState =
  | 'idle'
  | 'cold_start'
  | 'listening'
  | 'backlog'
  | 'draining'
  | 'hidden_stopped'
  | 'ended'
  | 'error';

export type BackendHealth = 'ready' | 'checking' | 'unreachable';

export type PhoneTheme = 'light' | 'dark' | 'system';

export type CardOrder = 'newest_bottom' | 'newest_first';

export interface SessionLimits {
  maxSessionSeconds: number;
  maxAcceptedSegments: number;
  maxQueueDepth: number;
  backlogWarnDepth: number;
}

export const DEFAULT_SESSION_LIMITS: SessionLimits = {
  maxSessionSeconds: 600,
  maxAcceptedSegments: 60,
  maxQueueDepth: 4,
  backlogWarnDepth: 2,
};

export function formatElapsed(seconds: number): string {
  const clamped = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}
