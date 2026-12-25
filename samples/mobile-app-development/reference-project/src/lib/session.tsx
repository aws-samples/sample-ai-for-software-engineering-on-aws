import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, getBackend } from './backend';
import { clearPcResults, syncPcResults } from './offline';
import type { ProfileRow } from '../shared/types';

type Status = 'loading' | 'signedOut' | 'signedIn' | 'offline';

interface SessionValue {
  status: Status;
  userId: string | null;
  profile: ProfileRow | null;
  error: string | null;
  signInAsGuest: (nickname: string) => Promise<void>;
  refreshProfile: () => Promise<void>;
  signOut: () => Promise<void>;
  afterAccountDeleted: () => Promise<void>;
  retry: () => void;
}

const SessionContext = createContext<SessionValue | null>(null);

// The guest's generated email and password, so the app can sign in again when
// the session expires. They belong to a throwaway account with no personal data.
const GUEST_KEY = 'cloud-tomato.guest';

interface GuestCredentials {
  email: string;
  password: string;
}

function readGuest(): GuestCredentials | null {
  try {
    return JSON.parse(globalThis.localStorage?.getItem(GUEST_KEY) ?? 'null');
  } catch {
    return null;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>('loading');
  const [userId, setUserId] = useState<string | null>(null);
  const [profile, setProfile] = useState<ProfileRow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const loadProfile = useCallback(async () => {
    const backend = await getBackend();
    // Row level security returns only the caller's own profile row.
    const { data, error: e } = await backend.from('profiles').select('*').maybeSingle();
    if (e) throw new Error(e.message);
    setProfile((data as ProfileRow | null) ?? null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const backend = await getBackend();
        let { data } = await backend.auth.getSession();
        if (!data.session) {
          const guest = readGuest();
          if (guest) {
            const r = await backend.auth.signIn.email(guest);
            if (r.error) globalThis.localStorage?.removeItem(GUEST_KEY);
            ({ data } = await backend.auth.getSession());
          }
        }
        if (cancelled) return;
        if (data.session) {
          setUserId(data.session.user.id);
          await loadProfile();
          setStatus('signedIn');
          syncPcResults().then((n) => {
            if (n > 0) loadProfile().catch(() => {});
          });
        } else {
          setStatus('signedOut');
        }
      } catch (e) {
        if (cancelled) return;
        setError(String((e as Error).message ?? e));
        setStatus('offline');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [attempt, loadProfile]);

  const signInAsGuest = useCallback(
    async (nickname: string) => {
      setError(null);
      const creds = await api<GuestCredentials & { userId: string }>('/api/guest', { nickname });
      globalThis.localStorage?.setItem(GUEST_KEY, JSON.stringify({ email: creds.email, password: creds.password }));
      const backend = await getBackend();
      const r = await backend.auth.signIn.email({ email: creds.email, password: creds.password });
      if (r.error) throw new Error(r.error.message);
      setUserId(creds.userId);
      await loadProfile();
      setStatus('signedIn');
    },
    [loadProfile],
  );

  const signOut = useCallback(async () => {
    const backend = await getBackend();
    await backend.auth.signOut();
    globalThis.localStorage?.removeItem(GUEST_KEY);
    setUserId(null);
    setProfile(null);
    setStatus('signedOut');
  }, []);

  /** After the server deleted this account: sign out locally, even if the server no longer knows the session. */
  const afterAccountDeleted = useCallback(async () => {
    try {
      const backend = await getBackend();
      await backend.auth.signOut();
    } catch {
      // the session is already gone on the server
    }
    globalThis.localStorage?.removeItem(GUEST_KEY);
    clearPcResults();
    setUserId(null);
    setProfile(null);
    setStatus('signedOut');
  }, []);

  const value = useMemo<SessionValue>(
    () => ({
      status,
      userId,
      profile,
      error,
      signInAsGuest,
      refreshProfile: loadProfile,
      signOut,
      afterAccountDeleted,
      retry: () => {
        setStatus('loading');
        setAttempt((n) => n + 1);
      },
    }),
    [status, userId, profile, error, signInAsGuest, loadProfile, signOut, afterAccountDeleted],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const v = useContext(SessionContext);
  if (!v) throw new Error('useSession must be used inside SessionProvider');
  return v;
}
