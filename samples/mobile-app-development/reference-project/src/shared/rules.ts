// How a throw changes a duel: item use, the lid shield and damage.
// The server applies this to online matches; the app applies it against the computer.

import { normalizeInventory, type Inventory, type ItemId } from './items';
import { MAX_HP, type Side, type ThrowResult } from './physics';

export interface DuelState {
  hp: Record<Side, number>;
  shield: Record<Side, boolean>;
  items: Record<Side, Inventory>;
}

export function canUse(state: DuelState, side: Side, item: ItemId): boolean {
  return item === 'tomato' || (state.items[side][item] ?? 0) > 0;
}

export interface Resolution {
  state: DuelState;
  /** Damage actually taken, after shields. */
  damage: Record<Side, number>;
  /** Damage a shield absorbed. */
  blocked: Record<Side, number>;
  /** Who won, if the throw ended the duel. */
  winner: Side | null;
}

export function resolveThrow(state: DuelState, side: Side, result: ThrowResult): Resolution {
  const other: Side = side === 1 ? 2 : 1;
  const next: DuelState = {
    hp: { ...state.hp },
    shield: { ...state.shield },
    items: { 1: normalizeInventory(state.items[1]), 2: normalizeInventory(state.items[2]) },
  };
  if (result.item !== 'tomato') next.items[side][result.item] = Math.max(0, next.items[side][result.item] - 1);

  const damage: Record<Side, number> = { 1: 0, 2: 0 };
  const blocked: Record<Side, number> = { 1: 0, 2: 0 };
  for (const who of [1, 2] as Side[]) {
    let d = result.damage[who];
    if (d > 0 && next.shield[who]) {
      const half = Math.floor(d / 2);
      blocked[who] = half;
      d -= half;
      next.shield[who] = false;
    }
    damage[who] = d;
    next.hp[who] = Math.max(0, Math.min(MAX_HP, next.hp[who] - d));
  }

  // The lid goes up after this throw, so it protects against the next one.
  if (result.item === 'lid') next.shield[side] = true;

  const winner: Side | null = next.hp[other] === 0 ? side : next.hp[side] === 0 ? other : null;
  return { state: next, damage, blocked, winner };
}
