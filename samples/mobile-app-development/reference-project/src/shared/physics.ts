// Shared by the app (vs-computer mode, aiming guide, animation) and by the
// /api server (the authoritative result of every online throw). Pure TypeScript,
// no platform APIs, so both sides run exactly the same rules.

import type { ItemId } from './items';

export const WORLD = { width: 1000, height: 600 } as const;

export const GRAVITY = 420; // world units / s^2, pointing down
export const DT = 1 / 60; // simulation step, seconds
export const MAX_TIME = 10; // seconds before a throw is called a miss
export const PATH_EVERY = 2; // keep every 2nd step in the returned path (30 points/s)
export const PATH_RATE = 60 / PATH_EVERY; // path points per second

export const MAX_HP = 100;
export const HIT_RADIUS = 36;

export const MIN_ANGLE = 10;
export const MAX_ANGLE = 85;
export const MIN_SPEED = 200;
export const MAX_SPEED = 720;
export const MAX_WIND = 90; // horizontal acceleration, world units / s^2

export const TURN_SECONDS = 15;

export type Side = 1 | 2;
export type Point = [number, number];

export interface Island {
  x1: number;
  x2: number;
  top: number;
}

export const ISLANDS: Record<Side, Island> = {
  1: { x1: 60, x2: 240, top: 170 },
  2: { x1: 760, x2: 940, top: 170 },
};

/** Where each cook stands (the centre of the hit circle and the launch point). */
export const PLAYER_POS: Record<Side, { x: number; y: number }> = {
  1: { x: 150, y: 215 },
  2: { x: 850, y: 215 },
};

/** The cloud pillar between the islands; its height changes every match. */
export const CLOUD = { x1: 465, x2: 535 } as const;
export const MIN_CLOUD = 140;
export const MAX_CLOUD = 280;

export type Outcome = 'direct' | 'splash' | 'miss' | 'cloud' | 'sea';

/** How a projectile flies and hurts. */
interface Ballistics {
  speedMul: number;
  windMul: number;
  direct: number;
  splash: number;
  splashRadius: number;
  pierceCloud: boolean;
}

const TOMATO: Ballistics = { speedMul: 1, windMul: 1, direct: 34, splash: 24, splashRadius: 140, pierceCloud: false };

export const BALLISTICS: Record<ItemId, Ballistics> = {
  tomato: TOMATO,
  fan: TOMATO, // the wind is zeroed instead
  lid: TOMATO, // a normal throw; the shield is handled in rules.ts
  melon: { speedMul: 0.88, windMul: 0.35, direct: 46, splash: 30, splashRadius: 190, pierceCloud: false },
  chili: { speedMul: 1.04, windMul: 1, direct: 34, splash: 16, splashRadius: 90, pierceCloud: true },
  triple: { speedMul: 1, windMul: 1, direct: 15, splash: 10, splashRadius: 100, pierceCloud: false },
};

export interface ThrowInput {
  side: Side; // who throws
  angle: number; // degrees above horizontal, towards the opponent
  power: number; // 0..1
  wind: number; // world units / s^2, + is towards the right
  cloudHeight: number;
  item?: ItemId;
}

export interface Projectile {
  outcome: Outcome;
  /** Sampled positions, one every PATH_EVERY steps, plus the end point. */
  path: Point[];
  impact: { x: number; y: number };
  damage: Record<Side, number>;
}

export interface ThrowResult {
  item: ItemId;
  /** The best outcome among the projectiles (a triple throw has three). */
  outcome: Outcome;
  /** Total damage dealt to player 1 and player 2, before any shield. */
  damage: Record<Side, number>;
  projectiles: Projectile[];
  /** Convenience: the paths of all projectiles. */
  paths: Point[][];
  /** The first projectile's impact, used by the computer's aiming. */
  impact: { x: number; y: number };
}

export function clampAngle(angle: number): number {
  return Math.min(MAX_ANGLE, Math.max(MIN_ANGLE, angle));
}

export function clampPower(power: number): number {
  return Math.min(1, Math.max(0, power));
}

export function speedFor(power: number, item: ItemId = 'tomato'): number {
  return (MIN_SPEED + (MAX_SPEED - MIN_SPEED) * clampPower(power)) * BALLISTICS[item].speedMul;
}

/** The wind a throw actually feels. */
export function effectiveWind(wind: number, item: ItemId = 'tomato'): number {
  return item === 'fan' ? 0 : wind * BALLISTICS[item].windMul;
}

const round1 = (v: number) => Math.round(v * 10) / 10;

interface Flight {
  x: number;
  y: number;
  vx: number;
  vy: number;
  step: number;
  path: Point[];
}

/**
 * Advances one projectile with fixed time steps until it hits a cook, the
 * cloud, an island, the sea, or leaves the world. With `stopAtApex`, it stops
 * (returning null) the moment it starts falling, so a triple tomato can split.
 */
function fly(f: Flight, side: Side, wind: number, cloudHeight: number, b: Ballistics, stopAtApex = false): Projectile | null {
  const target: Side = side === 1 ? 2 : 1;
  const damage: Record<Side, number> = { 1: 0, 2: 0 };
  const end = (outcome: Outcome): Projectile => {
    const last = f.path[f.path.length - 1];
    const p: Point = [round1(f.x), round1(f.y)];
    if (!last || last[0] !== p[0] || last[1] !== p[1]) f.path.push(p);
    return { outcome, path: f.path, impact: { x: p[0], y: p[1] }, damage };
  };

  const maxSteps = Math.ceil(MAX_TIME / DT);
  while (f.step < maxSteps) {
    f.step++;
    const px = f.x;
    const py = f.y;
    f.vx += wind * DT;
    f.vy -= GRAVITY * DT;
    f.x += f.vx * DT;
    f.y += f.vy * DT;
    if (f.step % PATH_EVERY === 0) f.path.push([round1(f.x), round1(f.y)]);

    const t = PLAYER_POS[target];
    if (segmentDistance(px, py, f.x, f.y, t.x, t.y) <= HIT_RADIUS) {
      damage[target] = b.direct;
      return end('direct');
    }

    if (!b.pierceCloud && f.x >= CLOUD.x1 && f.x <= CLOUD.x2 && f.y <= cloudHeight) return end('cloud');

    if (f.vy < 0) {
      if (stopAtApex) return null;
      for (const s of [1, 2] as Side[]) {
        const isl = ISLANDS[s];
        if (py >= isl.top && f.y < isl.top && f.x >= isl.x1 && f.x <= isl.x2) {
          f.y = isl.top;
          for (const who of [1, 2] as Side[]) {
            const d = Math.abs(f.x - PLAYER_POS[who].x);
            damage[who] = Math.max(0, Math.round(b.splash * (1 - d / b.splashRadius)));
          }
          return end(damage[1] + damage[2] > 0 ? 'splash' : 'miss');
        }
      }
    }

    if (f.y <= 0) {
      f.y = 0;
      return end('sea');
    }
    if (f.x < -300 || f.x > WORLD.width + 300) return end('miss');
  }
  return end('miss');
}

const OUTCOME_RANK: Record<Outcome, number> = { direct: 4, splash: 3, cloud: 2, sea: 1, miss: 0 };

export function simulateThrow(input: ThrowInput): ThrowResult {
  const item: ItemId = input.item ?? 'tomato';
  const b = BALLISTICS[item];
  const wind = effectiveWind(input.wind, item);
  const angle = (clampAngle(input.angle) * Math.PI) / 180;
  const speed = speedFor(input.power, item);
  const dir = input.side === 1 ? 1 : -1;
  const start = PLAYER_POS[input.side];

  const f: Flight = {
    x: start.x,
    y: start.y,
    vx: dir * speed * Math.cos(angle),
    vy: speed * Math.sin(angle),
    step: 0,
    path: [[round1(start.x), round1(start.y)]],
  };

  let projectiles: Projectile[];
  if (item === 'triple') {
    const early = fly(f, input.side, wind, input.cloudHeight, { ...b, direct: 30 }, true);
    if (early) {
      projectiles = [early];
    } else {
      // Split at the top of the arc: one slower, one as is, one faster.
      projectiles = [0.78, 1, 1.22].map((k, i) =>
        fly(
          { x: f.x, y: f.y, vx: f.vx * k, vy: f.vy + (1 - i) * 25, step: f.step, path: f.path.map((p) => [p[0], p[1]] as Point) },
          input.side,
          wind,
          input.cloudHeight,
          b,
        )!,
      );
    }
  } else {
    projectiles = [fly(f, input.side, wind, input.cloudHeight, b)!];
  }

  const damage: Record<Side, number> = { 1: 0, 2: 0 };
  for (const p of projectiles) {
    damage[1] += p.damage[1];
    damage[2] += p.damage[2];
  }
  const best = projectiles.reduce((a, p) => (OUTCOME_RANK[p.outcome] > OUTCOME_RANK[a.outcome] ? p : a), projectiles[0]);
  return {
    item,
    outcome: best.outcome,
    damage,
    projectiles,
    paths: projectiles.map((p) => p.path),
    impact: projectiles[Math.floor(projectiles.length / 2)].impact,
  };
}

function segmentDistance(ax: number, ay: number, bx: number, by: number, cx: number, cy: number): number {
  const abx = bx - ax;
  const aby = by - ay;
  const len2 = abx * abx + aby * aby;
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((cx - ax) * abx + (cy - ay) * aby) / len2));
  const dx = ax + abx * t - cx;
  const dy = ay + aby * t - cy;
  return Math.sqrt(dx * dx + dy * dy);
}

/** The first part of the flight, for the dotted aiming guide (no collisions). */
export function guidePath(input: ThrowInput, seconds = 0.45): Point[] {
  const item = input.item ?? 'tomato';
  const angle = (clampAngle(input.angle) * Math.PI) / 180;
  const speed = speedFor(input.power, item);
  const wind = effectiveWind(input.wind, item);
  const dir = input.side === 1 ? 1 : -1;
  let x = PLAYER_POS[input.side].x;
  let y = PLAYER_POS[input.side].y;
  let vx = dir * speed * Math.cos(angle);
  let vy = speed * Math.sin(angle);
  const out: Point[] = [];
  const steps = Math.round(seconds / DT);
  for (let i = 1; i <= steps; i++) {
    vx += wind * DT;
    vy -= GRAVITY * DT;
    x += vx * DT;
    y += vy * DT;
    if (i % 3 === 0) out.push([x, y]);
  }
  return out;
}

/** Stored throws hold either one path (older rows) or a list of paths. */
export function normalizePaths(v: unknown): Point[][] {
  if (!Array.isArray(v) || v.length === 0) return [];
  if (Array.isArray(v[0]) && typeof v[0][0] === 'number') return [v as Point[]];
  return (v as Point[][]).filter((p) => Array.isArray(p));
}

export function randomWind(rand: () => number = Math.random): number {
  return Math.round((rand() * 2 - 1) * MAX_WIND);
}

export function randomCloud(rand: () => number = Math.random): number {
  return Math.round(MIN_CLOUD + rand() * (MAX_CLOUD - MIN_CLOUD));
}

/** The cloud height for the next turn: random, but at least 30 away from the current one so the change is visible. */
export function nextCloud(current: number, rand: () => number = Math.random): number {
  for (let i = 0; i < 8; i++) {
    const h = randomCloud(rand);
    if (Math.abs(h - current) >= 30) return h;
  }
  return current + 30 <= MAX_CLOUD ? current + 30 : current - 30;
}
