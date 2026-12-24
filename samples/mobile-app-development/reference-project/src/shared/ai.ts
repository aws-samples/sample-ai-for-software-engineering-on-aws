import type { Inventory, ItemId } from './items';
import { clampAngle, clampPower, MAX_ANGLE, MIN_ANGLE, PLAYER_POS, Side, simulateThrow } from './physics';

export type Difficulty = 'easy' | 'normal' | 'hard';

const NOISE: Record<Difficulty, { angle: number; power: number }> = {
  easy: { angle: 9, power: 0.12 },
  normal: { angle: 4, power: 0.05 },
  hard: { angle: 0.8, power: 0.01 },
};

/** How often the computer uses an item when the situation suits it. */
const ITEM_SENSE: Record<Difficulty, number> = { easy: 0.25, normal: 0.5, hard: 0.85 };

export interface Aim {
  angle: number;
  power: number;
  item: ItemId;
}

/** Gaussian noise via Box-Muller. */
function gauss(rand: () => number): number {
  const u = Math.max(rand(), 1e-9);
  const v = rand();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

/** Picks an item that suits the wind, the cloud and the computer's health. */
export function chooseItem(
  wind: number,
  cloudHeight: number,
  myHp: number,
  inventory: Inventory,
  difficulty: Difficulty,
  rand: () => number = Math.random,
): ItemId {
  const sense = ITEM_SENSE[difficulty];
  const wants: ItemId[] = [];
  if (inventory.fan > 0 && Math.abs(wind) > 55) wants.push('fan');
  if (inventory.chili > 0 && cloudHeight > 230) wants.push('chili');
  if (inventory.lid > 0 && myHp <= 50) wants.push('lid');
  if (inventory.melon > 0 && Math.abs(wind) < 40) wants.push('melon');
  if (inventory.triple > 0) wants.push('triple');
  if (!wants.length || rand() > sense) return 'tomato';
  return wants[Math.floor(rand() * wants.length)];
}

/**
 * The computer searches angle and power for the throw that lands closest to
 * the opponent under the current wind and cloud, then misses by an amount that
 * depends on the difficulty.
 */
export function computerAim(
  side: Side,
  wind: number,
  cloudHeight: number,
  difficulty: Difficulty,
  item: ItemId = 'tomato',
  rand: () => number = Math.random,
): Aim {
  const target = PLAYER_POS[side === 1 ? 2 : 1];
  let best = { angle: 45, power: 0.7 };
  let bestScore = Infinity;

  for (let angle = MIN_ANGLE + 10; angle <= MAX_ANGLE; angle += 2.5) {
    for (let power = 0.3; power <= 1.0001; power += 0.02) {
      const r = simulateThrow({ side, angle, power, wind, cloudHeight, item });
      const enemy = side === 1 ? 2 : 1;
      const score =
        r.damage[enemy] > 0
          ? -r.damage[enemy] + r.damage[side] * 2
          : Math.abs(r.impact.x - target.x) + (r.outcome === 'cloud' ? 400 : 0);
      if (score < bestScore) {
        bestScore = score;
        best = { angle, power };
      }
    }
  }

  const n = NOISE[difficulty];
  return {
    angle: clampAngle(best.angle + gauss(rand) * n.angle),
    power: clampPower(best.power + gauss(rand) * n.power),
    item,
  };
}
