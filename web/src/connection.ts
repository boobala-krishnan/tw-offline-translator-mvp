import type { HealthResponse } from './api/types';

export type ConnectionState =
  | { status: 'checking' }
  | { status: 'online'; health: HealthResponse }
  | { status: 'offline'; message: string };
