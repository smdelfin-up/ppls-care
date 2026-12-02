/**
 * Module-level token holder + auth event bus (P-6.2).
 *
 * Kept outside React so the fetch client (`src/api/client.ts`) can read the
 * bearer token and report 401/403 without importing React, while
 * `AuthContext` mirrors the token into React state.
 */

export type AuthEvent = 'unauthorized' | 'forbidden';

let token: string | null = null;
const listeners = new Set<(event: AuthEvent) => void>();

export function getAuthToken(): string | null {
  return token;
}

export function setAuthToken(next: string | null): void {
  token = next;
}

/** Subscribe to auth events; returns an unsubscribe function. */
export function onAuthEvent(handler: (event: AuthEvent) => void): () => void {
  listeners.add(handler);
  return () => {
    listeners.delete(handler);
  };
}

export function emitAuthEvent(event: AuthEvent): void {
  for (const handler of listeners) handler(event);
}
