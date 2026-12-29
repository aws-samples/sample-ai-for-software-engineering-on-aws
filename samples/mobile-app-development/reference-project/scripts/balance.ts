// Plays many computer-vs-computer matches and reports how long they take.
import { MAX_HP, nextCloud, randomCloud, randomWind, simulateThrow, type Side } from '../src/shared/physics';
import { chooseItem, computerAim, type Difficulty } from '../src/shared/ai';
import { STARTING_INVENTORY } from '../src/shared/items';
import { resolveThrow, type DuelState } from '../src/shared/rules';

function match(d: Difficulty) {
  let cloud = randomCloud();
  let duel: DuelState = {
    hp: { 1: MAX_HP, 2: MAX_HP },
    shield: { 1: false, 2: false },
    items: { 1: { ...STARTING_INVENTORY }, 2: { ...STARTING_INVENTORY } },
  };
  let side: Side = 1, turns = 0;
  const outcomes: Record<string, number> = {};
  while (duel.hp[1] > 0 && duel.hp[2] > 0 && turns < 80) {
    const wind = randomWind();
    const item = chooseItem(wind, cloud, duel.hp[side], duel.items[side], d);
    const r = simulateThrow({ side, ...computerAim(side, wind, cloud, d, item), wind, cloudHeight: cloud });
    outcomes[r.outcome] = (outcomes[r.outcome] ?? 0) + 1;
    duel = resolveThrow(duel, side, r).state;
    side = side === 1 ? 2 : 1; turns++;
    cloud = nextCloud(cloud);
  }
  return { turns, outcomes };
}
for (const d of ['easy', 'normal', 'hard'] as Difficulty[]) {
  const runs = Array.from({ length: 300 }, () => match(d));
  const t = runs.map((r) => r.turns).sort((a, b) => a - b);
  const all: Record<string, number> = {};
  runs.forEach((r) => Object.entries(r.outcomes).forEach(([k, v]) => (all[k] = (all[k] ?? 0) + v)));
  const total = Object.values(all).reduce((a, b) => a + b, 0);
  const pct = Object.fromEntries(Object.entries(all).map(([k, v]) => [k, Math.round((100 * v) / total)]));
  console.log(d.padEnd(7), 'turns median', t[150], 'p90', t[270], JSON.stringify(pct));
}
