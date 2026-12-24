// The rules of the daily check-in: dates, rewards and the bag. Shared by the server and the check-in page.

import { SPECIAL_ITEMS, STARTING_INVENTORY } from './items';
import type { Inventory, ItemId, SpecialItem } from './items';

export interface CheckinState {
  /** Days in a row; 0 means the player has never checked in. */
  streak: number;
  /** Beijing date of the last check-in, YYYY-MM-DD. */
  lastDate: string | null;
  bag: Inventory;
}

/** The item for each of the 7 days; index 0 is day 1. */
export const DAILY_REWARDS: SpecialItem[] = ['triple', 'chili', 'fan', 'lid', 'triple', 'chili', 'melon'];

const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

/** The Beijing date (UTC+8, no daylight saving time) for the server time. */
export function beijingDate(now: Date): string {
  return new Date(now.getTime() + 8 * HOUR_MS).toISOString().slice(0, 10);
}

/** The day before the given date (YYYY-MM-DD). */
export function previousDate(date: string): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) - DAY_MS).toISOString().slice(0, 10);
}

/** Missing or invalid counts are treated as 0. */
export function normalizeBag(v: unknown): Inventory {
  const src = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>;
  const out = { melon: 0, triple: 0, chili: 0, fan: 0, lid: 0 } as Inventory;
  for (const k of SPECIAL_ITEMS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) ? Math.max(0, Math.floor(n)) : 0;
  }
  return out;
}

/** The result of checking in today, or null if the player already has. */
export function planCheckin(
  state: CheckinState,
  today: string,
): { streak: number; item: SpecialItem; bag: Inventory } | null {
  if (state.lastDate === today) return null;
  const continued = state.lastDate === previousDate(today) && state.streak < 7;
  const streak = continued ? state.streak + 1 : 1;
  const item = DAILY_REWARDS[streak - 1];
  const bag = { ...normalizeBag(state.bag) };
  bag[item] += 1;
  return { streak, item, bag };
}

/** The items at the start of a match: the standard ones plus the bag. */
export function withBag(start: Inventory, bag: Inventory): Inventory {
  const b = normalizeBag(bag);
  const out = { ...start };
  for (const k of SPECIAL_ITEMS) out[k] = start[k] + b[k];
  return out;
}

/**
 * The bag after a throw. If the match held more of this special item than the standard amount,
 * the one used came from the bag, so the bag loses one (never below 0). Otherwise it is unchanged.
 */
export function bagAfterUse(bag: Inventory, item: ItemId, countBefore: number): Inventory {
  const b = normalizeBag(bag);
  if (item === 'tomato') return b;
  if (countBefore <= STARTING_INVENTORY[item]) return b;
  return { ...b, [item]: Math.max(0, b[item] - 1) };
}
