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
  tomato: { name: '番茄', description: '普通番茄，不限次数。' },
  melon: { name: '西瓜炸弹', description: '伤害更高，炸开的范围更大，几乎不受风影响，但飞不了那么远。' },
  triple: { name: '三连番茄', description: '飞到最高点时分成三个，覆盖范围更大，但每个的伤害更低。' },
  chili: { name: '穿云辣椒', description: '可以直接穿过中间的云柱，适合云柱很高的时候。' },
  fan: { name: '定风扇', description: '这一次出手完全不受风的影响。' },
  lid: { name: '锅盖护盾', description: '照常扔出一个番茄，并举起锅盖：下一次受到的伤害减半。' },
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
