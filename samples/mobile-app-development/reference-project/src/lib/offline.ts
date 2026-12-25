import { api } from './backend';

// Games against the computer run entirely on the phone, so they work in airplane
// mode. Results wait here and are uploaded the next time the network is back.

const KEY = 'cloud-tomato.pc-results';

interface PcResult {
  won: boolean;
  difficulty: string;
  at: string;
}

function read(): PcResult[] {
  try {
    return JSON.parse(globalThis.localStorage?.getItem(KEY) ?? '[]');
  } catch {
    return [];
  }
}

export function pendingPcResults(): number {
  return read().length;
}

export function queuePcResult(won: boolean, difficulty: string) {
  const list = [...read(), { won, difficulty, at: new Date().toISOString() }].slice(-50);
  globalThis.localStorage?.setItem(KEY, JSON.stringify(list));
}

/** Forgets queued results, e.g. when the account they belong to is deleted. */
export function clearPcResults() {
  globalThis.localStorage?.removeItem(KEY);
}

/** Uploads queued results; keeps them if the network is down. Returns how many synced. */
export async function syncPcResults(): Promise<number> {
  const list = read();
  if (!list.length) return 0;
  try {
    const { synced } = await api<{ synced: number }>('/api/pc-results', { results: list });
    globalThis.localStorage?.setItem(KEY, JSON.stringify(read().slice(list.length)));
    return synced;
  } catch {
    return 0;
  }
}
