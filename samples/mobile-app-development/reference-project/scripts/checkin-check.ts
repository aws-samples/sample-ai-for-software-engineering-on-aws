// Example-based checks of the rules in src/shared/checkin.ts. Run: npx tsx scripts/checkin-check.ts
import assert from 'node:assert/strict';
import {
  DAILY_REWARDS, beijingDate, previousDate, planCheckin, withBag, bagAfterUse,
  type CheckinState,
} from '../src/shared/checkin';
import { STARTING_INVENTORY, type Inventory } from '../src/shared/items';

const EMPTY: Inventory = { melon: 0, triple: 0, chili: 0, fan: 0, lid: 0 };
const fresh: CheckinState = { streak: 0, lastDate: null, bag: EMPTY };

let n = 0;
function test(name: string, fn: () => void) {
  fn();
  n++;
  console.log('ok  ', name);
}

test('first check-in: day 1, Triple Tomato', () => {
  const r = planCheckin(fresh, '2026-12-20');
  assert.deepEqual(r, { streak: 1, item: 'triple', bag: { ...EMPTY, triple: 1 } });
});

test('day 2 in a row: Cloud Chili, and the bag adds up', () => {
  const r = planCheckin({ streak: 1, lastDate: '2026-12-20', bag: { ...EMPTY, triple: 1 } }, '2026-12-21');
  assert.deepEqual(r, { streak: 2, item: 'chili', bag: { ...EMPTY, triple: 1, chili: 1 } });
});

test('day 7 gives the Melon Bomb', () => {
  const r = planCheckin({ streak: 6, lastDate: '2026-12-26', bag: EMPTY }, '2026-12-27');
  assert.equal(r?.streak, 7);
  assert.equal(r?.item, 'melon');
  assert.equal(r?.bag.melon, 1);
  assert.equal(DAILY_REWARDS[6], 'melon');
});

test('after day 7 the count starts again at day 1', () => {
  const r = planCheckin({ streak: 7, lastDate: '2026-12-27', bag: EMPTY }, '2026-12-28');
  assert.equal(r?.streak, 1);
  assert.equal(r?.item, DAILY_REWARDS[0]);
});

test('a missed day starts again at day 1', () => {
  const r = planCheckin({ streak: 4, lastDate: '2026-12-20', bag: EMPTY }, '2026-12-22');
  assert.equal(r?.streak, 1);
  assert.equal(r?.item, 'triple');
});

test('a second check-in on the same day returns null', () => {
  assert.equal(planCheckin({ streak: 3, lastDate: '2026-12-20', bag: EMPTY }, '2026-12-20'), null);
});

test('the day before, across months and years', () => {
  assert.equal(previousDate('2027-01-01'), '2026-12-31');
  assert.equal(previousDate('2026-03-01'), '2026-02-28');
  const r = planCheckin({ streak: 2, lastDate: '2026-12-31', bag: EMPTY }, '2027-01-01');
  assert.equal(r?.streak, 3);
});

test('15:59 and 16:00 UTC are on either side of midnight in Beijing', () => {
  assert.equal(beijingDate(new Date('2026-12-20T15:59:59.999Z')), '2026-12-20');
  assert.equal(beijingDate(new Date('2026-12-20T16:00:00.000Z')), '2026-12-21');
  assert.equal(beijingDate(new Date('2026-12-31T16:00:00.000Z')), '2027-01-01');
  // check-ins just before and just after midnight count as two days in a row
  const a = planCheckin(fresh, beijingDate(new Date('2026-12-20T15:59:00Z')))!;
  const b = planCheckin(
    { streak: a.streak, lastDate: '2026-12-20', bag: a.bag },
    beijingDate(new Date('2026-12-20T16:00:00Z')),
  );
  assert.equal(b?.streak, 2);
});

test('withBag: standard items plus the bag', () => {
  assert.deepEqual(withBag(STARTING_INVENTORY, { ...EMPTY, triple: 2, melon: 1 }), {
    melon: 2, triple: 3, chili: 1, fan: 1, lid: 1,
  });
  assert.deepEqual(withBag(STARTING_INVENTORY, EMPTY), STARTING_INVENTORY);
});

test('bagAfterUse: more than the standard amount in the match, so the bag loses 1', () => {
  const bag = { ...EMPTY, triple: 2 };
  assert.equal(bagAfterUse(bag, 'triple', 3).triple, 1);
});

test('bagAfterUse: a bag of 1 (2 in the match) becomes 0 after use', () => {
  const bag = { ...EMPTY, triple: 1 };
  const start = withBag(STARTING_INVENTORY, bag);
  assert.equal(start.triple, 2);
  assert.equal(bagAfterUse(bag, 'triple', start.triple).triple, 0);
});

test('bagAfterUse: an empty bag never goes below 0', () => {
  assert.equal(bagAfterUse(EMPTY, 'triple', 2).triple, 0);
});

test('bagAfterUse: an item from a check-in during a match is not lost', () => {
  // the bag starts empty, so the match has the standard 1 triple
  const start = withBag(STARTING_INVENTORY, EMPTY);
  assert.equal(start.triple, STARTING_INVENTORY.triple);
  // check in during the match: the bag gets 1 triple
  const bag = planCheckin(fresh, '2026-12-20')!.bag;
  assert.equal(bag.triple, 1);
  // use the standard one (1 before the throw, not more than the standard amount)
  const after = bagAfterUse(bag, 'triple', start.triple);
  assert.deepEqual(after, bag);
  assert.equal(after.triple, 1);
});

test('bagAfterUse: a plain tomato leaves the bag alone', () => {
  const bag = { ...EMPTY, triple: 2, melon: 1 };
  assert.deepEqual(bagAfterUse(bag, 'tomato', 99), bag);
});

console.log(`\nall ${n} checks passed`);
