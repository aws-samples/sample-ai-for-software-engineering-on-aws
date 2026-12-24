// End-to-end check against a deployed environment:
//   APP_URL=https://... npx tsx scripts/e2e.ts
//
// Two guest players play a full online match through /api, and the script
// checks that the Data API refuses every shortcut a cheating player would try.

import { createClient } from '@aws-amplifygen3/backend-client-js';
import type { MatchRow, ThrowRow } from '../src/shared/types';
import { computerAim } from '../src/shared/ai';
import type { ItemId } from '../src/shared/items';

const APP = (process.env.APP_URL ?? '').replace(/\/$/, '');
if (!APP) throw new Error('set APP_URL');

let failures = 0;
const check = (ok: boolean, what: string, detail?: unknown) => {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}${detail !== undefined && !ok ? `  ${JSON.stringify(detail)}` : ''}`);
  if (!ok) failures++;
};

async function http<T>(path: string, token?: string, body?: unknown): Promise<{ status: number; json: T }> {
  const res = await fetch(`${APP}${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'content-type': 'application/json', ...(token ? { authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return { status: res.status, json: (await res.json().catch(() => ({}))) as T };
}

async function newPlayer(config: { backendUrl: string; publishableKey: string }) {
  const { json: g } = await http<{ email: string; password: string; nickname: string; userId: string }>('/api/guest', undefined, {});
  const backend = createClient(config.backendUrl, config.publishableKey, { auth: { authMode: 'token', sessionStore: 'memory' } });
  const r = await backend.auth.signIn.email({ email: g.email, password: g.password });
  if (r.error) throw new Error(`sign-in failed: ${r.error.message}`);
  const { data } = await backend.auth.getSession();
  const token = data.session!.access_token;
  return { ...g, backend, token };
}

async function main() {
  const t0 = Date.now();
  const { json: config } = await http<{ backendUrl: string; publishableKey: string }>('/api/config');
  check(!!config.backendUrl && !!config.publishableKey, '/api/config returns the backend URL and publishable key');

  const a = await newPlayer(config);
  const b = await newPlayer(config);
  const c = await newPlayer(config); // a bystander
  check(a.userId !== b.userId, `two guests created: ${a.nickname} / ${b.nickname}`);

  // Each player reads only their own profile.
  const { data: profs } = await a.backend.from('profiles').select('id');
  check(profs?.length === 1 && profs[0].id === a.userId, 'RLS: a player sees only their own profile', profs);

  // Matchmaking.
  const { json: fa } = await http<{ match: MatchRow }>('/api/match/find', a.token, {});
  check(fa.match?.status === 'waiting', 'player A opens an invitation', fa);
  const { json: fb } = await http<{ match: MatchRow }>('/api/match/find', b.token, {});
  check(fb.match?.id === fa.match.id && fb.match.status === 'active', 'player B joins the same match', fb);
  const id = fb.match.id;

  // ---- cheating attempts -------------------------------------------------
  const ins = await a.backend.from('throws').insert({ match_id: id, turn_no: 1, player: a.userId, wind: 0, damage2: 100, outcome: 'direct' });
  check(!!ins.error, 'cheat: inserting a throw with 100 damage is refused', ins.error?.code);

  const upd = await a.backend.from('matches').update({ hp2: 0 }).eq('id', id).select();
  check(!!upd.error || (upd.data ?? []).length === 0, 'cheat: setting the opponent\'s HP to 0 is refused', upd.error?.code ?? upd.data);

  const peek = await c.backend.from('matches').select('*').eq('id', id);
  check(!peek.error && (peek.data ?? []).length === 0, 'cheat: a bystander cannot read the match', peek.data);

  const early = await http<{ error: string }>(`/api/match/${id}/throw`, b.token, { angle: 45, power: 0.8 });
  check(early.status === 409 && early.json.error === 'NOT_YOUR_TURN', 'cheat: throwing out of turn is refused', early);

  const noAuth = await http<{ error: string }>(`/api/match/${id}/throw`, undefined, { angle: 45, power: 0.8 });
  check(noAuth.status === 401, 'a throw without a signed-in player is refused', noAuth.status);

  // ---- play the match ----------------------------------------------------
  let m = fb.match;
  const latency: number[] = [];
  // Player A opens with the melon bomb, player B with the lid; A later tries the melon again.
  const opened = new Set<string>();
  const clouds = new Set<number>([m.cloud_height]);
  let triedAgain = false;
  for (let turn = 0; turn < 60 && m.status === 'active'; turn++) {
    const p = m.turn_player === a.userId ? a : b;
    const side = m.turn_player === m.player1 ? 1 : 2;
    let item: ItemId = 'tomato';
    if (!opened.has(p.userId)) item = p === a ? 'melon' : 'lid';
    else if (p === a && !triedAgain) {
      triedAgain = true;
      const again = await http<{ error: string }>(`/api/match/${id}/throw`, p.token, { angle: 45, power: 0.7, item: 'melon' });
      check(again.status === 409 && again.json.error === 'ITEM_USED_UP', 'cheat: using the melon bomb a second time is refused', again);
    }
    const aim = computerAim(side, m.wind, m.cloud_height, 'normal', item);
    const t = Date.now();
    const r = await http<{ throw: ThrowRow; match: MatchRow; error?: string }>(`/api/match/${id}/throw`, p.token, aim);
    latency.push(Date.now() - t);
    if (r.status !== 200) {
      check(false, `turn ${m.turn_no} throw`, r);
      break;
    }
    if (turn === 0) check(r.json.throw.cloud_height === m.cloud_height, 'the throw records the cloud height it was thrown against', r.json.throw.cloud_height);
    m = r.json.match;
    clouds.add(m.cloud_height);
    if (!opened.has(p.userId)) {
      opened.add(p.userId);
      const inv = side === 1 ? m.items1 : m.items2;
      const left = (inv as Record<string, number>)[item];
      check(r.json.throw.item === item && left === 0, `${item} is recorded on the throw and removed from the inventory`, { item: r.json.throw.item, left });
      if (item === 'lid' && m.status === 'active') check((side === 1 ? m.shield1 : m.shield2) === true, 'the lid raises a shield for the next throw', m);
    }
    console.log(
      `      turn ${r.json.throw.turn_no}: ${p.nickname} ${r.json.throw.item.padEnd(6)} ${r.json.throw.outcome.padEnd(6)} dmg ${r.json.throw.damage1}/${r.json.throw.damage2} blocked ${r.json.throw.blocked}  hp ${m.hp1}/${m.hp2}  ${latency[latency.length - 1]}ms`,
    );
  }
  check(clouds.size >= Math.min(3, m.turn_no - 1), `the cloud pillar changed height between turns (${[...clouds].join(', ')})`, [...clouds]);
  check(m.status === 'finished' && !!m.winner, `match finished, winner ${m.winner === a.userId ? a.nickname : b.nickname}`, m.status);

  const { data: seen } = await a.backend.from('throws').select('turn_no').eq('match_id', id);
  check((seen ?? []).length === m.turn_no - 1, `player A reads all ${m.turn_no - 1} throws of their match through the Data API`, seen?.length);

  // Two players who press Online match at the same moment must end up in the same match.
  for (let round = 1; round <= 3; round++) {
    const [p, q] = await Promise.all([newPlayer(config), newPlayer(config)]);
    const [rp, rq] = await Promise.all([
      http<{ match: MatchRow }>('/api/match/find', p.token, {}),
      http<{ match: MatchRow }>('/api/match/find', q.token, {}),
    ]);
    // The one who opened first is still told "waiting"; it sees the match turn active on its next read.
    const { data: now } = await p.backend.from('matches').select('*').eq('id', rp.json.match.id).maybeSingle();
    const same = rp.json.match.id === rq.json.match.id;
    check(same && (now as MatchRow | null)?.status === 'active', `simultaneous matchmaking, round ${round}: both players are in one active match`, {
      p: rp.json.match?.id,
      q: rq.json.match?.id,
      status: (now as MatchRow | null)?.status,
    });
    await Promise.all([p, q].map((x) => http(`/api/match/${rp.json.match.id}/leave`, x.token, {})));
  }

  const { json: screen } = await http<{ leaderboard: unknown[] }>('/api/screen');
  check(Array.isArray(screen.leaderboard) && screen.leaderboard.length > 0, '/api/screen returns the leaderboard');

  // Daily check-in: one item a day, whatever the client sends.
  type Checkin = { claimed: boolean; item: string; streak: number; bag: Record<string, number> };
  const guest = await newPlayer(config);
  check((await http('/api/checkin', undefined, {})).status === 401, 'check-in without a token is refused');
  const race = await Promise.all(Array.from({ length: 5 }, () => http<Checkin>('/api/checkin', guest.token, { today: '2099-01-01' })));
  check(race.filter((r) => r.json.claimed).length === 1, 'five check-ins at the same moment give one item', race.map((r) => r.json));
  const again = await http<Checkin>('/api/checkin', guest.token, { today: '2099-01-02' });
  check(again.json.claimed === false && again.json.streak === 1 && again.json.bag.triple === 1, 'a date sent by the client is ignored', again.json);
  const forged = await guest.backend.from('checkins').update({ streak: 6 }).eq('user_id', guest.userId).select();
  check(!!forged.error, 'a player cannot change their own check-in row', forged.data);

  // The item from the check-in joins the next match. Deleting the account ends the match in favour of the opponent.
  const rival = await newPlayer(config);
  await http('/api/match/find', guest.token, {});
  const joined = (await http<{ match: MatchRow }>('/api/match/find', rival.token, {})).json.match;
  const cItems = (joined.player1 === guest.userId ? joined.items1 : joined.items2) as Record<string, number>;
  check(cItems.triple === 2, 'the item from the check-in is in the match', cItems);
  check((await http('/api/account/delete', undefined, {})).status === 401, 'account deletion without a token is refused');
  check((await http<{ deleted: boolean }>('/api/account/delete', guest.token, {})).json.deleted === true, 'the account is deleted');
  const back = await guest.backend.auth.signIn.email({ email: guest.email, password: guest.password });
  check(!!back.error, 'a deleted account cannot sign in');
  const { data: kept } = await rival.backend.from('matches').select('*').eq('id', joined.id).maybeSingle();
  const k = kept as MatchRow | null;
  check(k?.status === 'finished' && k.winner === rival.userId && [k.nick1, k.nick2].includes('Deleted player'), 'the opponent keeps the match, wins it, and no longer sees the nickname', k);

  latency.sort((x, y) => x - y);
  console.log(`\nthrow latency ms: median ${latency[Math.floor(latency.length / 2)]}, max ${latency[latency.length - 1]}`);
  console.log(`total ${((Date.now() - t0) / 1000).toFixed(1)}s, ${failures} failure(s)`);
  process.exit(failures ? 1 : 0);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
