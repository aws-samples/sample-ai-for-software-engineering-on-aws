/// <reference types="node" />
// The game's server code, deployed by Amplify as a Node.js server under /api.
//
// Clients can only READ their own rows (row level security). Every write goes
// through this file, which signs its database calls as service_role, so a
// player who edits the page or the app cannot change wind, damage or turns.

import { serve } from '@hono/node-server';
import { Hono, type Context } from 'hono';
import { cors } from 'hono/cors';
import { randomBytes, randomUUID } from 'node:crypto';
import { createClient, parseBearerToken } from '@aws-amplifygen3/backend-client-js';
import { createServerAdmin } from '@aws-amplifygen3/auth-js/server';
import { fromNodeProviderChain } from '@aws-sdk/credential-providers';

import {
  MAX_HP,
  PATH_RATE,
  TURN_SECONDS,
  clampAngle,
  clampPower,
  nextCloud,
  randomCloud,
  randomWind,
  simulateThrow,
  type Side,
} from '../src/shared/physics';
import { isValidNickname, randomNickname } from '../src/shared/names';
import { ITEM_INFO, SPECIAL_ITEMS, STARTING_INVENTORY, isItemId, normalizeInventory, type Inventory, type ItemId } from '../src/shared/items';
import { bagAfterUse, beijingDate, normalizeBag, planCheckin, withBag } from '../src/shared/checkin';
import { canUse, resolveThrow, type DuelState } from '../src/shared/rules';
import { DELETE_ACCOUNT, PRIVACY_POLICY, type PolicyDoc } from '../src/shared/policy';
import type { MatchRow, ProfileRow, ScreenData, ThrowRow } from '../src/shared/types';

const BACKEND_URL = mustEnv('AMPLIFY_BACKEND_URL');
const PUBLISHABLE_KEY = mustEnv('AMPLIFY_BACKEND_PUBLISHABLE_KEY');

function mustEnv(name: string): string {
  const v = process.env[name];
  if (!v) throw new Error(`${name} is not set`);
  return v;
}

/** service_role: bypasses RLS. Server-side only. */
const db = createClient(BACKEND_URL, { awsCredentialsProvider: fromNodeProviderChain() });
const authAdmin = createServerAdmin({ baseUrl: `${BACKEND_URL}/auth` });

const WAITING_TTL_MS = 120_000; // an unanswered invitation expires after 2 minutes
const ACTIVE_STALE_MS = 180_000; // an active match nobody touched for 3 minutes is abandoned
const GRACE_MS = 1500;
const ELO_K = 32;

const app = new Hono();

// ------------------------------------------------------------------ request log for the demo page

type Part = 'auth' | 'db' | 'api';
const notes = new WeakMap<Request, { summary: string; parts: Part[] }>();

/** Describes, in one sentence for the demo page, what this request did. */
function note(c: Ctx, summary: string, parts: Part[] = ['api', 'db']) {
  notes.set(c.req.raw, { summary, parts });
}

// After a described request, record it with its status and duration. The insert is not awaited,
// so the player never waits for the log.
app.use('/api/*', async (c, next) => {
  const t0 = performance.now();
  await next();
  const n = notes.get(c.req.raw);
  if (!n) return;
  const route = `${c.req.method} ${c.req.path.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/i, ':id')}`;
  void db
    .from('api_events')
    .insert({ route, status: c.res.status, ms: Math.round(performance.now() - t0), parts: n.parts, summary: n.summary })
    .then(({ error }) => error && console.error('api_events', error.message));
});

// Local development only: the Expo dev server runs on another port.
app.use('/api/*', cors({ origin: (o) => (/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(o) ? o : null) }));

app.onError((err, c) => {
  console.error('unhandled', err);
  return c.json({ error: 'INTERNAL', message: '服务器出错了，请稍后再试' }, 500);
});

// ------------------------------------------------------------------ helpers

type Ctx = Context;

function fail(c: Ctx, status: 400 | 401 | 403 | 404 | 409 | 429 | 500, error: string, message?: string) {
  return c.json({ error, message: message ?? error }, status);
}

/**
 * Who is calling: asks the backend, with the caller's own JWT, for auth.uid().
 * The backend verifies the token; the answer is cached until the token expires,
 * so later calls with the same token skip that round trip.
 */
const identityCache = new Map<string, { uid: string; until: number }>();
async function callerId(c: Ctx): Promise<string | null> {
  const header = c.req.header('authorization') ?? '';
  const jwt = header.startsWith('Bearer ') ? header.slice(7).trim() : '';
  if (!jwt) return null;
  const hit = identityCache.get(jwt);
  if (hit && hit.until > Date.now()) return hit.uid;

  const asUser = createClient(BACKEND_URL, PUBLISHABLE_KEY, { webTokenProvider: () => jwt });
  const { data, error } = await asUser.rpc('whoami');
  if (error || typeof data !== 'string' || !data) return null;

  let exp = Date.now() + 5 * 60_000;
  try {
    const claimExp = Number(parseBearerToken(jwt).claims.exp) * 1000;
    if (Number.isFinite(claimExp)) exp = Math.min(exp, claimExp - 5_000);
  } catch {
    // keep the 5-minute default
  }
  if (identityCache.size > 5000) identityCache.clear();
  identityCache.set(jwt, { uid: data, until: exp });
  return data;
}

async function getMatch(id: string): Promise<MatchRow | null> {
  const { data, error } = await db.from('matches').select('*').eq('id', id).maybeSingle();
  if (error) throw new Error(`load match: ${error.message}`);
  return (data as MatchRow | null) ?? null;
}

async function getProfile(id: string): Promise<ProfileRow | null> {
  const { data, error } = await db.from('profiles').select('*').eq('id', id).maybeSingle();
  if (error) throw new Error(`load profile: ${error.message}`);
  return (data as ProfileRow | null) ?? null;
}

const nowIso = () => new Date().toISOString();
const isUuid = (s: string) => /^[0-9a-f-]{36}$/i.test(s);
const isUserId = (s: string) => /^[A-Za-z0-9_-]{1,64}$/.test(s);

function sideOf(m: MatchRow, uid: string): Side | null {
  if (m.player1 === uid) return 1;
  if (m.player2 === uid) return 2;
  return null;
}

function deadlineAfter(animSeconds: number): string {
  return new Date(Date.now() + (animSeconds + TURN_SECONDS) * 1000).toISOString();
}

/** Elo update for a finished online match. */
async function recordResult(winner: string, loser: string) {
  const [w, l] = await Promise.all([getProfile(winner), getProfile(loser)]);
  if (!w || !l) return;
  const expectedW = 1 / (1 + 10 ** ((l.rating - w.rating) / 400));
  const delta = Math.max(1, Math.round(ELO_K * (1 - expectedW)));
  await Promise.all([
    db.from('profiles').update({ rating: w.rating + delta, wins: w.wins + 1 }).eq('id', w.id),
    db.from('profiles').update({ rating: Math.max(100, l.rating - delta), losses: l.losses + 1 }).eq('id', l.id),
  ]);
}

/** Finishes a match in favour of `winner`, if it is still active. */
async function forfeit(m: MatchRow, winner: string): Promise<MatchRow> {
  const loser = (winner === m.player1 ? m.player2 : m.player1)!; // an active match has both players
  const { data } = await db
    .from('matches')
    .update({ status: 'finished', winner, turn_player: null, turn_deadline: null, updated_at: nowIso() })
    .eq('id', m.id)
    .eq('status', 'active')
    .select()
    .maybeSingle();
  if (data) await recordResult(winner, loser);
  return ((data as MatchRow | null) ?? (await getMatch(m.id)))!;
}

/**
 * Applies whatever the clock says is due: an expired invitation is abandoned,
 * a turn past its deadline is skipped, and a player who misses two turns in a
 * row forfeits.
 */
async function settleClock(m: MatchRow): Promise<MatchRow> {
  const now = Date.now();
  if (m.status === 'waiting' && now - Date.parse(m.created_at) > WAITING_TTL_MS) {
    await db.from('matches').update({ status: 'abandoned', updated_at: nowIso() }).eq('id', m.id).eq('status', 'waiting');
    return (await getMatch(m.id))!;
  }
  if (m.status !== 'active' || !m.turn_deadline || !m.turn_player) return m;
  if (now < Date.parse(m.turn_deadline) + GRACE_MS) return m;

  const { data: prev } = await db
    .from('throws')
    .select('player, outcome')
    .eq('match_id', m.id)
    .eq('turn_no', m.turn_no - 2)
    .maybeSingle();
  const other = (m.turn_player === m.player1 ? m.player2 : m.player1)!;
  if (prev && prev.player === m.turn_player && prev.outcome === 'timeout') return forfeit(m, other);

  const { error } = await db.from('throws').insert({
    match_id: m.id,
    turn_no: m.turn_no,
    player: m.turn_player,
    wind: m.wind,
    cloud_height: m.cloud_height,
    outcome: 'timeout',
    path: [],
  });
  if (error) return (await getMatch(m.id))!; // someone else settled this turn
  const { data } = await db
    .from('matches')
    .update({
      turn_no: m.turn_no + 1,
      turn_player: other,
      wind: randomWind(),
      cloud_height: nextCloud(m.cloud_height),
      turn_deadline: deadlineAfter(0),
      updated_at: nowIso(),
    })
    .eq('id', m.id)
    .eq('turn_no', m.turn_no)
    .select()
    .maybeSingle();
  return ((data as MatchRow | null) ?? (await getMatch(m.id)))!;
}

// ------------------------------------------------------------------ routes

app.get('/api/health', (c) => c.json({ ok: true, time: nowIso() }));

/** The backend URL and publishable key, so the native app needs only this server's URL. */
app.get('/api/config', (c) => c.json({ backendUrl: BACKEND_URL, publishableKey: PUBLISHABLE_KEY }));

app.get('/api/nickname', (c) => c.json({ nickname: randomNickname() }));

// A new player gets an account without typing an email: the server creates a
// verified user with a random password, and the app signs in with it.
const guestLog = new Map<string, number[]>();
app.post('/api/guest', async (c) => {
  const ip = (c.req.header('x-forwarded-for') ?? 'unknown').split(',')[0].trim();
  const recent = (guestLog.get(ip) ?? []).filter((t) => Date.now() - t < 60_000);
  if (recent.length >= 20) return fail(c, 429, 'TOO_MANY_GUESTS', '请稍后再试');
  guestLog.set(ip, [...recent, Date.now()]);

  const body: any = await c.req.json().catch(() => ({}));
  const nickname = isValidNickname(body?.nickname) ? body.nickname : randomNickname();
  const email = `guest-${randomUUID()}@guest.cloud-tomato.example`;
  const password = randomBytes(18).toString('base64url');

  const { data, error } = await authAdmin.createUser({ email, password, name: nickname, data: { emailVerified: true } });
  if (error || !data.user) return fail(c, 500, 'CREATE_USER_FAILED', error?.message);

  const { error: pErr } = await db.from('profiles').insert({ id: data.user.id, nickname });
  if (pErr) return fail(c, 500, 'CREATE_PROFILE_FAILED', pErr.message);

  note(c, `为新访客「${nickname}」创建账号，并在 profiles 表写入玩家资料`, ['api', 'auth', 'db']);
  return c.json({ email, password, nickname, userId: data.user.id });
});

/** Joins an open invitation, or opens one. Returns the caller's current match. */
app.post('/api/match/find', async (c) => {
  const uid = await callerId(c);
  if (!uid || !isUserId(uid)) return fail(c, 401, 'UNAUTHENTICATED');
  const me = await getProfile(uid);
  if (!me) return fail(c, 403, 'NO_PROFILE');

  // Already in a match? Settle its clock and return it if it is still open.
  const { data: mine } = await db
    .from('matches')
    .select('*')
    .or(`player1.eq.${uid},player2.eq.${uid}`)
    .in('status', ['waiting', 'active'])
    .order('created_at', { ascending: false })
    .limit(3);
  for (const row of (mine ?? []) as MatchRow[]) {
    let m = await settleClock(row);
    if (m.status === 'active' && Date.now() - Date.parse(m.updated_at) > ACTIVE_STALE_MS) {
      await db.from('matches').update({ status: 'abandoned', updated_at: nowIso() }).eq('id', m.id);
      continue;
    }
    if (m.status === 'waiting' || m.status === 'active') return c.json({ match: m });
  }

  const joined = await joinOpenInvitation(c, uid, me.nickname);
  if (joined) return c.json({ match: joined });

  const { data: created, error } = await db
    .from('matches')
    .insert({ player1: uid, nick1: me.nickname, status: 'waiting' })
    .select()
    .single();
  if (error) throw new Error(`create match: ${error.message}`);

  // Two players who press Online match at the same moment both find no invitation and both open one, and
  // a waiting player only polls their own match, so they would wait for each other forever. The one
  // who opened later gives way: it withdraws its own invitation and joins the earlier one.
  const invitation = created as unknown as MatchRow;
  const { data: earlier } = await db
    .from('matches')
    .select('id')
    .eq('status', 'waiting')
    .neq('player1', uid)
    .is('player2', null)
    .lt('created_at', invitation.created_at)
    .gt('created_at', new Date(Date.now() - WAITING_TTL_MS).toISOString())
    .limit(1);
  if (earlier?.length) {
    const { data: withdrawn } = await db
      .from('matches')
      .update({ status: 'abandoned', updated_at: nowIso() })
      .eq('id', invitation.id)
      .eq('status', 'waiting')
      .is('player2', null)
      .select('id')
      .maybeSingle();
    // Someone may have joined this invitation in the meantime; then it stays.
    if (withdrawn) {
      const rejoined = await joinOpenInvitation(c, uid, me.nickname);
      if (rejoined) return c.json({ match: rejoined });
      const { data: again, error: againErr } = await db
        .from('matches')
        .insert({ player1: uid, nick1: me.nickname, status: 'waiting' })
        .select()
        .single();
      if (againErr) throw new Error(`create match: ${againErr.message}`);
      note(c, `「${me.nickname}」发起了在线对战，正在等待对手加入`);
      return c.json({ match: again });
    }
    const { data: current } = await db.from('matches').select('*').eq('id', invitation.id).maybeSingle();
    return c.json({ match: current ?? invitation });
  }
  note(c, `「${me.nickname}」发起了在线对战，正在等待对手加入`);
  return c.json({ match: created });
});

/** Joins the oldest fresh invitation from someone else. Returns the joined match, or null. */
async function joinOpenInvitation(c: Ctx, uid: string, nickname: string): Promise<MatchRow | null> {
  const { data: open } = await db
    .from('matches')
    .select('id, player1')
    .eq('status', 'waiting')
    .neq('player1', uid)
    .gt('created_at', new Date(Date.now() - WAITING_TTL_MS).toISOString())
    .order('created_at', { ascending: true })
    .limit(5);
  for (const { id, player1 } of (open ?? []) as { id: string; player1: string }[]) {
    // Each player's check-in bag is added to the standard starting items; no row means an empty bag.
    const [bag1, bag2] = await Promise.all([readBag(player1), readBag(uid)]);
    const { data } = await db
      .from('matches')
      .update({
        player2: uid,
        nick2: nickname,
        status: 'active',
        hp1: MAX_HP,
        hp2: MAX_HP,
        items1: withBag(STARTING_INVENTORY, bag1),
        items2: withBag(STARTING_INVENTORY, bag2),
        shield1: false,
        shield2: false,
        turn_no: 1,
        turn_player: player1, // the player who waited throws first
        wind: randomWind(),
        cloud_height: randomCloud(),
        turn_deadline: deadlineAfter(2),
        updated_at: nowIso(),
      })
      .eq('id', id)
      .eq('status', 'waiting')
      .is('player2', null)
      .select()
      .maybeSingle();
    if (data) {
      note(c, `「${nickname}」加入了「${(data as MatchRow).nick1}」的对局，服务器决定了风力和先手`);
      return data as MatchRow;
    }
  }

  return null;
}

/** A player's check-in bag for match setup. A missing row or a read failure counts as an empty bag. */
async function readBag(uid: string) {
  const { data, error } = await db.from('checkins').select('bag').eq('user_id', uid).maybeSingle();
  if (error) console.error(`load bag for ${uid}: ${error.message}`);
  return normalizeBag((data as { bag: unknown } | null)?.bag);
}

/** After a throw, deduct one from the thrower's bag if the item used came from it. Failures are logged and never affect the throw. */
async function saveBagAfterThrow(uid: string, item: ItemId, countBefore: number) {
  try {
    const bag = await readBag(uid);
    const next = bagAfterUse(bag, item, countBefore);
    if (SPECIAL_ITEMS.every((k) => next[k] === bag[k])) return;
    const { error } = await db.from('checkins').update({ bag: next, updated_at: nowIso() }).eq('user_id', uid);
    if (error) console.error(`save bag for ${uid}: ${error.message}`);
  } catch (e) {
    console.error(`save bag for ${uid}:`, e);
  }
}

/** The authoritative throw: the client sends angle and power, the server decides the rest. */
app.post('/api/match/:id/throw', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const id = c.req.param('id');
  if (!isUuid(id)) return fail(c, 400, 'BAD_MATCH_ID');

  const body: any = await c.req.json().catch(() => null);
  const angle = Number(body?.angle);
  const power = Number(body?.power);
  if (!Number.isFinite(angle) || !Number.isFinite(power)) return fail(c, 400, 'BAD_THROW', 'angle and power are required');

  let m = await getMatch(id);
  if (!m) return fail(c, 404, 'NO_MATCH');
  m = await settleClock(m);
  const side = sideOf(m, uid);
  if (!side) return fail(c, 403, 'NOT_YOUR_MATCH');
  if (m.status !== 'active') return fail(c, 409, 'MATCH_NOT_ACTIVE');
  if (m.turn_player !== uid) return fail(c, 409, 'NOT_YOUR_TURN', '还没轮到你');

  const item = body?.item === undefined ? 'tomato' : body.item;
  if (!isItemId(item)) return fail(c, 400, 'BAD_ITEM');
  const before: DuelState = {
    hp: { 1: m.hp1, 2: m.hp2 },
    shield: { 1: m.shield1, 2: m.shield2 },
    items: { 1: normalizeInventory(m.items1), 2: normalizeInventory(m.items2) },
  };
  if (!canUse(before, side, item)) return fail(c, 409, 'ITEM_USED_UP', `${ITEM_INFO[item].name}已经用完了`);

  const result = simulateThrow({
    side,
    angle: clampAngle(angle),
    power: clampPower(power),
    wind: m.wind,
    cloudHeight: m.cloud_height,
    item,
  });
  const r = resolveThrow(before, side, result);

  const { data: thrown, error: tErr } = await db
    .from('throws')
    .insert({
      match_id: m.id,
      turn_no: m.turn_no,
      player: uid,
      angle: clampAngle(angle),
      power: clampPower(power),
      wind: m.wind,
      cloud_height: m.cloud_height,
      item,
      damage1: r.damage[1],
      damage2: r.damage[2],
      blocked: r.blocked[1] + r.blocked[2],
      outcome: result.outcome,
      path: result.paths,
    })
    .select()
    .single();
  if (tErr) return fail(c, 409, 'TURN_ALREADY_PLAYED', tErr.message);

  const other = (side === 1 ? m.player2 : m.player1)!;
  const winner = r.winner === null ? null : r.winner === side ? uid : other;
  const animSeconds = Math.max(...result.paths.map((p) => p.length)) / PATH_RATE;
  const duel = {
    hp1: r.state.hp[1],
    hp2: r.state.hp[2],
    shield1: r.state.shield[1],
    shield2: r.state.shield[2],
    items1: r.state.items[1],
    items2: r.state.items[2],
    turn_no: m.turn_no + 1,
    updated_at: nowIso(),
  };

  const { data: updated } = await db
    .from('matches')
    .update(
      winner
        ? { ...duel, status: 'finished', winner, turn_player: null, turn_deadline: null }
        : { ...duel, turn_player: other, wind: randomWind(), cloud_height: nextCloud(m.cloud_height), turn_deadline: deadlineAfter(animSeconds) },
    )
    .eq('id', m.id)
    .eq('turn_no', m.turn_no)
    .select()
    .single();

  if (updated) await saveBagAfterThrow(uid, item, item === 'tomato' ? 0 : before.items[side][item]);
  if (winner) await recordResult(winner, winner === uid ? other : uid);
  const foe: Side = side === 1 ? 2 : 1;
  const hit = r.damage[foe];
  note(
    c,
    `「${side === 1 ? m.nick1 : m.nick2}」扔出${ITEM_INFO[item].name}（角度 ${Math.round(clampAngle(angle))}°，力度 ${Math.round(clampPower(power) * 100)}%），` +
      (hit > 0 ? `服务器算出对手掉了 ${hit} 点血` : '服务器判定没有打中') +
      (winner ? '，比赛结束，天梯积分已结算' : ''),
  );
  return c.json({ throw: thrown as ThrowRow, match: updated as MatchRow });
});

/** Clients call this when a turn's deadline has passed; the server decides. */
app.post('/api/match/:id/tick', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const id = c.req.param('id');
  if (!isUuid(id)) return fail(c, 400, 'BAD_MATCH_ID');
  const m = await getMatch(id);
  if (!m || !sideOf(m, uid)) return fail(c, 404, 'NO_MATCH');
  const after = await settleClock(m);
  if (after.turn_no !== m.turn_no || after.status !== m.status) {
    const late = m.turn_player === m.player1 ? m.nick1 : m.nick2;
    note(c, after.status === 'finished' ? `「${late}」连续两回合没有出手，服务器判他认输` : `「${late}」超时没有出手，服务器跳过了这一回合`);
  }
  return c.json({ match: after });
});

app.post('/api/match/:id/leave', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const id = c.req.param('id');
  if (!isUuid(id)) return fail(c, 400, 'BAD_MATCH_ID');
  const m = await getMatch(id);
  if (!m || !sideOf(m, uid)) return fail(c, 404, 'NO_MATCH');
  if (m.status === 'waiting') {
    await db.from('matches').update({ status: 'abandoned', updated_at: nowIso() }).eq('id', m.id).eq('status', 'waiting');
    note(c, `「${m.nick1}」取消了等待`);
    return c.json({ match: await getMatch(m.id) });
  }
  if (m.status === 'active') {
    note(c, `「${m.player1 === uid ? m.nick1 : m.nick2}」认输离开，服务器结算了天梯积分`);
    return c.json({ match: await forfeit(m, (m.player1 === uid ? m.player2 : m.player1)!) });
  }
  return c.json({ match: m });
});

/** Results of games against the computer, queued on the phone while offline. */
app.post('/api/pc-results', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const body: any = await c.req.json().catch(() => null);
  const results = Array.isArray(body?.results) ? body.results.slice(0, 50) : [];
  const won = results.filter((r: { won?: unknown }) => r?.won === true).length;
  const lost = results.length - won;
  const me = await getProfile(uid);
  if (!me) return fail(c, 403, 'NO_PROFILE');
  await db.from('profiles').update({ pc_wins: me.pc_wins + won, pc_losses: me.pc_losses + lost }).eq('id', uid);
  if (results.length) note(c, `「${me.nickname}」的 ${results.length} 局对战电脑战绩已同步到数据库（赢 ${won} 局，输 ${lost} 局）`);
  return c.json({ synced: results.length });
});

// ------------------------------------------------------------------ daily check-in

/** One player's check-in row as the client sees it. Today's date is always the server's Beijing date. */
function checkinView(row: { streak: number; last_date: string | null; bag: unknown } | null, today: string) {
  const lastDate = row?.last_date ?? null;
  return {
    today,
    streak: row?.streak ?? 0,
    lastDate,
    bag: normalizeBag(row?.bag),
    checkedInToday: lastDate === today,
  };
}

async function getCheckin(uid: string) {
  const { data, error } = await db.from('checkins').select('*').eq('user_id', uid).maybeSingle();
  if (error) throw new Error(`load checkin: ${error.message}`);
  return (data as { streak: number; last_date: string | null; bag: unknown } | null) ?? null;
}

app.get('/api/checkin', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const me = await getProfile(uid);
  if (!me) return fail(c, 403, 'NO_PROFILE');
  try {
    return c.json(checkinView(await getCheckin(uid), beijingDate(new Date())));
  } catch (e) {
    console.error('checkin get', e);
    return fail(c, 500, 'CHECKIN_FAILED');
  }
});

app.post('/api/checkin', async (c) => {
  const uid = await callerId(c);
  if (!uid) return fail(c, 401, 'UNAUTHENTICATED');
  const me = await getProfile(uid);
  if (!me) return fail(c, 403, 'NO_PROFILE');
  // The date comes only from the server clock; the request body is never read.
  const today = beijingDate(new Date());
  try {
    const row = await getCheckin(uid);
    const plan = planCheckin({ streak: row?.streak ?? 0, lastDate: row?.last_date ?? null, bag: normalizeBag(row?.bag) }, today);
    if (!plan) return c.json({ claimed: false, ...checkinView(row, today) });

    const next = { streak: plan.streak, last_date: today, bag: plan.bag, updated_at: nowIso() };
    let won: boolean;
    if (!row) {
      const { error } = await db.from('checkins').insert({ user_id: uid, ...next });
      if (error && error.code !== '23505') throw new Error(error.message);
      won = !error; // a primary-key clash means a concurrent request already claimed today
    } else {
      const { data, error } = await db.from('checkins').update(next).eq('user_id', uid).eq('last_date', row.last_date).select();
      if (error) throw new Error(error.message);
      won = (data ?? []).length > 0;
    }
    if (!won) return c.json({ claimed: false, ...checkinView(await getCheckin(uid), today) });

    note(c, `「${me.nickname}」完成每日签到，连续第 ${plan.streak} 天，领到了「${ITEM_INFO[plan.item].name}」`);
    return c.json({
      claimed: true,
      item: plan.item,
      streak: plan.streak,
      bag: plan.bag,
      today,
      lastDate: today,
      checkedInToday: true,
    });
  } catch (e) {
    console.error('checkin post', e);
    return fail(c, 500, 'CHECKIN_FAILED');
  }
});

// ------------------------------------------------------------------ account deletion

const DELETED_NICKNAME = '已注销玩家';

/**
 * Ends every match the player is still in, so nobody is left waiting on a player who is gone:
 * an open invitation is abandoned, an active match is a forfeit (the opponent wins and the rating
 * is settled as usual). Repeats a few times because an invitation can be joined while this runs.
 */
async function endOpenMatches(uid: string) {
  for (let round = 0; round < 4; round++) {
    const { data, error } = await db
      .from('matches')
      .select('*')
      .or(`player1.eq.${uid},player2.eq.${uid}`)
      .in('status', ['waiting', 'active']);
    if (error) throw new Error(`load open matches: ${error.message}`);
    const open = (data ?? []) as MatchRow[];
    if (!open.length) return;
    for (const m of open) {
      if (m.status === 'active' && m.player1 && m.player2) {
        await forfeit(m, m.player1 === uid ? m.player2 : m.player1);
      } else {
        await db.from('matches').update({ status: 'abandoned', updated_at: nowIso() }).eq('id', m.id).eq('status', 'waiting');
      }
    }
  }
  throw new Error('open matches did not settle');
}

/**
 * Deletes a player and their data. See migrations/20261222120000_account_deletion.sql for why the
 * order matters: match rows reference the user, and the opponent still needs the ones they played.
 *   1. end open matches (an active one is lost by this player),
 *   2. delete matches with no other player left (waiting/abandoned invitations, or the opponent is
 *      already deleted); their throws go with them,
 *   3. rename this player to DELETED_NICKNAME in the matches kept for the opponent,
 *   4. delete the auth user: the account, sessions, profile and check-ins go with it, and the foreign
 *      keys on matches are set to null.
 */
app.post('/api/account/delete', async (c) => {
  const uid = await callerId(c);
  if (!uid || !isUserId(uid)) return fail(c, 401, 'UNAUTHENTICATED');
  try {
    const me = await getProfile(uid);
    await endOpenMatches(uid);

    const gone = [
      db.from('matches').delete().eq('player1', uid).is('player2', null),
      db.from('matches').delete().eq('player2', uid).is('player1', null),
    ];
    for (const q of gone) {
      const { error } = await q;
      if (error) throw new Error(`delete solo matches: ${error.message}`);
    }
    for (const [side, nick] of [['player1', 'nick1'], ['player2', 'nick2']] as const) {
      const { error } = await db.from('matches').update({ [nick]: DELETED_NICKNAME }).eq(side, uid);
      if (error) throw new Error(`rename in matches: ${error.message}`);
    }
    // The live log names players in its summaries; drop the lines that name this one.
    if (me) await db.from('api_events').delete().like('summary', `*「${me.nickname}」*`);

    const { error: delErr } = await authAdmin.deleteUser({ userId: uid });
    if (delErr) throw new Error(`delete user: ${delErr.message}`);
    // Defensive: normally gone through the foreign keys already.
    await db.from('checkins').delete().eq('user_id', uid);
    await db.from('profiles').delete().eq('id', uid);

    for (const [jwt, v] of identityCache) if (v.uid === uid) identityCache.delete(jwt);
    note(c, '有玩家注销了账号，账号和玩家数据已删除', ['api', 'auth', 'db']);
    return c.json({ deleted: true });
  } catch (e) {
    console.error('account delete', e);
    return fail(c, 500, 'DELETE_FAILED', '删除没有完成，请稍后重试');
  }
});

// ------------------------------------------------------------------ public pages

const PAGE_STYLE = `
  body{font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;max-width:760px;margin:0 auto;padding:20px 16px 48px;color:#1d2b3a;line-height:1.7}
  h1{font-size:26px} h2{font-size:19px;margin-top:28px} li{margin:6px 0}
  .notice{background:#fff4e6;border:1px solid #f59f00;border-radius:8px;padding:10px 14px;font-weight:700}`;

const escapeHtml = (s: string) => s.replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);

/** Renders a policy document from src/shared/policy.ts as a complete web page. */
function renderPolicy(doc: PolicyDoc, link: { href: string; text: string }): string {
  const e = escapeHtml;
  const body = [
    doc.notice ? `<p class="notice">${e(doc.notice)}</p>` : '',
    `<h1>${e(doc.title)}</h1>`,
    ...(doc.intro ?? []).map((p) => `<p>${e(p)}</p>`),
    ...doc.sections.map(
      (sec) =>
        `<h2>${e(sec.heading)}</h2>` +
        (sec.paragraphs ?? []).map((p) => `<p>${e(p)}</p>`).join('') +
        (sec.items ? `<ul>${sec.items.map((i) => `<li>${e(i)}</li>`).join('')}</ul>` : ''),
    ),
    `<p><a href="${link.href}">${e(link.text)}</a></p>`,
  ].join('');
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${e(doc.title)}</title><style>${PAGE_STYLE}</style></head><body>${body}</body></html>`;
}

const PRIVACY_PAGE = renderPolicy(PRIVACY_POLICY, { href: '/api/pages/delete-account', text: '怎样删除账号' });
const DELETE_ACCOUNT_PAGE = renderPolicy(DELETE_ACCOUNT, { href: '/api/pages/privacy', text: '隐私政策' });

app.get('/api/pages/privacy', (c) => c.html(PRIVACY_PAGE));
app.get('/api/pages/delete-account', (c) => c.html(DELETE_ACCOUNT_PAGE));

/** The leaderboard screen: live matches, their latest throw and the leaderboard. */
app.get('/api/screen', async (c) => {
  const since = new Date(Date.now() - ACTIVE_STALE_MS).toISOString();
  const startOfDay = new Date();
  startOfDay.setHours(0, 0, 0, 0);

  const [{ data: live }, { data: board }, { count: players }, { count: today }] = await Promise.all([
    db.from('matches').select('*').in('status', ['active', 'finished']).gt('updated_at', since).order('updated_at', { ascending: false }).limit(6),
    db.from('profiles').select('nickname, rating, wins, losses, pc_wins').order('rating', { ascending: false }).limit(10),
    db.from('profiles').select('*', { count: 'exact', head: true }),
    db.from('matches').select('*', { count: 'exact', head: true }).gt('created_at', startOfDay.toISOString()).neq('status', 'abandoned'),
  ]);

  const matches = (live ?? []) as MatchRow[];
  const lastThrows = new Map<string, ThrowRow>();
  if (matches.length) {
    const { data: throws } = await db
      .from('throws')
      .select('*')
      .in('match_id', matches.map((m) => m.id))
      .order('turn_no', { ascending: false })
      .limit(60);
    for (const t of (throws ?? []) as ThrowRow[]) if (!lastThrows.has(t.match_id)) lastThrows.set(t.match_id, t);
  }

  const payload: ScreenData = {
    matches: matches.map((m) => ({ ...m, last_throw: lastThrows.get(m.id) ?? null })),
    leaderboard: (board ?? []) as ScreenData['leaderboard'],
    stats: { active: matches.filter((m) => m.status === 'active').length, players: players ?? 0, matchesToday: today ?? 0 },
    generatedAt: nowIso(),
  };
  return c.json(payload);
});

/** The demo page's live log: the newest described requests, after the given id. */
app.get('/api/events', async (c) => {
  const after = Number(c.req.query('after') ?? 0);
  let q = db.from('api_events').select('id, at, route, status, ms, parts, summary').order('id', { ascending: false }).limit(20);
  if (Number.isFinite(after) && after > 0) q = q.gt('id', after);
  const { data, error } = await q;
  if (error) throw new Error(`load events: ${error.message}`);
  // Keep the table small: now and then drop rows older than a day.
  if (Math.random() < 0.01) void db.from('api_events').delete().lt('at', new Date(Date.now() - 86_400_000).toISOString()).then(() => {});
  return c.json({ events: data ?? [] });
});

app.all('/api/*', (c) => fail(c, 404, 'NOT_FOUND'));

const port = Number(process.env.PORT ?? 8787);
const hostname = process.env.HOST ?? '127.0.0.1';
serve({ fetch: app.fetch, port, hostname }, (info) => console.log(`cloud-tomato api listening on ${hostname}:${info.port}`));
