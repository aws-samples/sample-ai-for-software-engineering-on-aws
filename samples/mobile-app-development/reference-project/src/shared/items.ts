// What each item does. Shared by the app (labels, icons, vs-computer mode) and
// the server (rules), so both always agree.

export type ItemId = 'tomato' | 'melon' | 'triple' | 'chili' | 'fan' | 'lid';

/** Items a player can spend; the plain tomato is unlimited. */
export type SpecialItem = Exclude<ItemId, 'tomato'>;

export type Inventory = Record<SpecialItem, number>;

export const SPECIAL_ITEMS: SpecialItem[] = ['melon', 'triple', 'chili', 'fan', 'lid'];

export const STARTING_INVENTORY: Inventory = { melon: 1, triple: 1, chili: 1, fan: 1, lid: 1 };

export interface ItemInfo {
  name: string;
  /** One sentence for the item bar: what it does and what it costs. */
  description: string;
}

export const ITEM_INFO: Record<ItemId, ItemInfo> = {
  tomato: { name: 'Tomato', description: 'A plain tomato. Unlimited.' },
  melon: { name: 'Melon Bomb', description: 'More damage, a bigger blast and hardly any wind drift, but a shorter range.' },
  triple: { name: 'Triple Tomato', description: 'Splits into three at the top of its flight. Covers more, but each one does less damage.' },
  chili: { name: 'Cloud Chili', description: 'Flies straight through the cloud pillar. Good when the pillar is high.' },
  fan: { name: 'Wind Fan', description: 'The wind has no effect on this throw.' },
  lid: { name: 'Lid Shield', description: 'Throws a tomato and raises a lid that halves the next damage you take.' },
};

export function isItemId(v: unknown): v is ItemId {
  return typeof v === 'string' && v in ITEM_INFO;
}

export function normalizeInventory(v: unknown): Inventory {
  const src = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>;
  const out = { ...STARTING_INVENTORY };
  for (const k of SPECIAL_ITEMS) {
    const n = Number(src[k]);
    out[k] = Number.isFinite(n) ? Math.max(0, Math.floor(n)) : STARTING_INVENTORY[k];
  }
  return out;
}
