import { simulateThrow, randomWind, randomCloud } from '../src/shared/physics';
import { computerAim } from '../src/shared/ai';
import { ITEM_INFO, type ItemId } from '../src/shared/items';

const t0 = Date.now();
for (const d of ['easy', 'normal', 'hard'] as const) {
  const tally: Record<string, number> = {};
  let dmg = 0;
  const N = 200;
  for (let i = 0; i < N; i++) {
    const wind = randomWind(), cloud = randomCloud();
    const aim = computerAim(1, wind, cloud, d);
    const r = simulateThrow({ side: 1, ...aim, wind, cloudHeight: cloud });
    tally[r.outcome] = (tally[r.outcome] ?? 0) + 1;
    dmg += r.damage[2];
  }
  console.log(d.padEnd(7), JSON.stringify(tally), 'avg dmg', (dmg / N).toFixed(1));
}
console.log('ms per AI aim', ((Date.now() - t0) / 600).toFixed(1));

// Each item, aimed by the hard computer: how often and how hard it hits.
for (const item of Object.keys(ITEM_INFO) as ItemId[]) {
  let dmg = 0, hits = 0;
  const N = 150;
  for (let i = 0; i < N; i++) {
    const wind = randomWind(), cloud = randomCloud();
    const aim = computerAim(1, wind, cloud, 'hard', item);
    const r = simulateThrow({ side: 1, ...aim, wind, cloudHeight: cloud });
    dmg += r.damage[2];
    if (r.damage[2] > 0) hits++;
  }
  console.log(item.padEnd(7), 'hit rate', Math.round((100 * hits) / N) + '%', 'avg dmg', (dmg / N).toFixed(1));
}
const r = simulateThrow({ side: 2, angle: 55, power: 0.85, wind: 0, cloudHeight: 300, item: 'triple' });
console.log('triple sample', r.outcome, 'paths', r.paths.length, r.paths.map((p) => p.length));
