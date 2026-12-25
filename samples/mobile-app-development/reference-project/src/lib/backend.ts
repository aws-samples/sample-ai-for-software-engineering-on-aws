import { Platform } from 'react-native';
import { createClient, type BackendClient } from '@aws-amplifygen3/backend-client-js';

/**
 * Where the /api server lives.
 * - Web build hosted on Amplify: the same origin, so a relative path.
 * - Native app, or the web dev server: EXPO_PUBLIC_API_URL, the Amplify app URL
 *   (or http://localhost:8787 while running `npm run dev:api`).
 */
export const API_BASE: string = (process.env.EXPO_PUBLIC_API_URL ?? '').replace(/\/$/, '') ||
  (Platform.OS === 'web' ? '' : 'http://localhost:8787');

let clientPromise: Promise<BackendClient> | null = null;

/**
 * The Amplify backend client. The URL and publishable key come from /api/config
 * at startup, so the same app build works against any environment.
 * The publishable key is safe to ship: it only grants what row level security allows.
 */
export function getBackend(): Promise<BackendClient> {
  if (!clientPromise) {
    clientPromise = (async () => {
      const res = await fetch(`${API_BASE}/api/config`);
      if (!res.ok) throw new Error(`/api/config ${res.status}`);
      const { backendUrl, publishableKey } = (await res.json()) as { backendUrl: string; publishableKey: string };
      return createClient(backendUrl, publishableKey, {
        // Token mode on every platform: the backend is on another host than the
        // web page, and outside a browser the SDK would otherwise default to cookies.
        auth: { authMode: 'token', sessionStore: 'localStorage', storageKey: 'cloud-tomato' },
      });
    })().catch((e) => {
      clientPromise = null;
      throw e;
    });
  }
  return clientPromise;
}

export async function accessToken(): Promise<string | null> {
  const backend = await getBackend();
  const { data } = await backend.auth.getSession();
  return data.session?.access_token ?? null;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

/** Calls the game server with the signed-in player's JWT. */
export async function api<T>(path: string, body?: unknown, method: 'GET' | 'POST' = body === undefined ? 'GET' : 'POST'): Promise<T> {
  const token = await accessToken().catch(() => null);
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    headers: {
      'content-type': 'application/json',
      ...(token ? { authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, json.error ?? 'HTTP_ERROR', json.message ?? `HTTP ${res.status}`);
  return json as T;
}
