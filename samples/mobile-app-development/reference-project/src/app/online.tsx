import { useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { GameView, type PlayingThrow } from '../components/GameView';
import { Backdrop, Button, Card, ChefAvatar, colors, Pulse, ResultOverlay, TopBar, useLandscape } from '../components/ui';
import { api, ApiError, getBackend } from '../lib/backend';
import { useSession } from '../lib/session';
import { isItemId, normalizeInventory, type ItemId } from '../shared/items';
import { normalizePaths, simulateThrow, type Side } from '../shared/physics';
import { resolveThrow } from '../shared/rules';
import type { MatchRow, ThrowRow } from '../shared/types';

const POLL_MS = 700;

export default function Online() {
  const s = useSession();
  const landscape = useLandscape();
  const [match, setMatch] = useState<MatchRow | null>(null);
  // Throws waiting to be animated; the first one is on screen. `turn` tells the
  // HP bar whether the server already applied a throw's damage.
  const [queue, setQueue] = useState<Pending[]>([]);
  const playing = queue[0] ?? null;
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const shownTurn = useRef(0); // highest turn whose throw is queued or played
  const lastTick = useRef(0);

  const findMatch = () => api<{ match: MatchRow }>('/api/match/find', {}).then((r) => r.match);
  const accept = (m: MatchRow) => {
    // Joining a match already in progress (after a reload): skip its history.
    shownTurn.current = Math.max(0, m.turn_no - 1);
    setMatch(m);
  };
  const showError = (e: unknown) => setErr(String((e as Error)?.message ?? e));

  const find = () => {
    setErr(null);
    setQueue([]);
    shownTurn.current = 0;
    findMatch().then(accept, showError);
  };

  useEffect(() => {
    if (s.status !== 'signedIn') return;
    let off = false;
    findMatch().then(
      (m) => !off && accept(m),
      (e) => !off && showError(e),
    );
    return () => {
      off = true;
    };
  }, [s.status]);

  // Poll the match and its new throws. These reads go straight to the Amplify
  // Data API; row level security only returns this player's own match.
  useEffect(() => {
    if (!match || match.status === 'finished' || match.status === 'abandoned') return;
    let stop = false;
    const tick = async () => {
      try {
        const backend = await getBackend();
        const { data: m } = await backend.from('matches').select('*').eq('id', match.id).maybeSingle();
        if (stop || !m) return;
        const row = m as MatchRow;
        if (row.turn_no - 1 > shownTurn.current) {
          const { data: ts } = await backend
            .from('throws')
            .select('*')
            .eq('match_id', row.id)
            .gt('turn_no', shownTurn.current)
            .order('turn_no', { ascending: true });
          const fresh = ((ts ?? []) as ThrowRow[]).filter((t) => t.turn_no > shownTurn.current);
          if (fresh.length) {
            shownTurn.current = fresh[fresh.length - 1].turn_no;
            // Judge sides by who I am, not by player1: that column is null once that player deletes their account.
            const mine: Side = row.player1 === s.userId ? 1 : 2;
            setQueue((q) => [...q, ...fresh.map((t) => toPending(t, t.player === s.userId ? mine : mine === 1 ? 2 : 1))]);
          }
        }
        setMatch(row);
        // The clock is the server's to enforce; we only remind it.
        if (row.status === 'active' && row.turn_deadline && Date.now() > Date.parse(row.turn_deadline) + 1500 && Date.now() - lastTick.current > 3000) {
          lastTick.current = Date.now();
          const { match: settled } = await api<{ match: MatchRow }>(`/api/match/${row.id}/tick`, {});
          if (!stop) setMatch(settled);
        }
      } catch {
        // transient network errors: try again on the next tick
      }
    };
    const t = setInterval(tick, POLL_MS);
    tick();
    return () => {
      stop = true;
      clearInterval(t);
    };
    // Restart polling only when the match itself changes, not on every poll result.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [match?.id, match?.status]);

  const throwTomato = async (angle: number, power: number, item: ItemId) => {
    if (!match || !s.userId) return;
    const side: Side = match.player1 === s.userId ? 1 : 2;
    const turn = match.turn_no;
    // Start the flight right away with the same physics and rules the server
    // runs; the server's answer is still the one that decides the HP.
    const predicted = simulateThrow({ side, angle, power, wind: match.wind, cloudHeight: match.cloud_height, item });
    const res = resolveThrow(
      {
        hp: { 1: match.hp1, 2: match.hp2 },
        shield: { 1: match.shield1, 2: match.shield2 },
        items: { 1: normalizeInventory(match.items1), 2: normalizeInventory(match.items2) },
      },
      side,
      predicted,
    );
    shownTurn.current = Math.max(shownTurn.current, turn);
    const mine: Pending = {
      turn,
      key: `${match.id}:${turn}`,
      side,
      item,
      paths: predicted.paths,
      outcome: predicted.outcome,
      damage: res.damage,
      blocked: res.blocked,
      cloudHeight: match.cloud_height,
    };
    setQueue((q) => [...q, mine]);
    setSending(true);
    try {
      const r = await api<{ throw: ThrowRow; match: MatchRow }>(`/api/match/${match.id}/throw`, { angle, power, item });
      setMatch(r.match);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const leave = async () => {
    if (match && (match.status === 'waiting' || match.status === 'active')) {
      await api(`/api/match/${match.id}/leave`, {}).catch(() => {});
    }
    s.refreshProfile().catch(() => {});
    router.back();
  };

  if (s.status !== 'signedIn') {
    return (
      <Center>
        <Text style={styles.body}>请先在首页开始游戏。</Text>
        <Button title="返回首页" onPress={() => router.replace('/')} />
      </Center>
    );
  }

  if (!match) {
    return (
      <Center>
        <Text style={styles.body}>{err ? `出错了：${err}` : '正在寻找对局…'}</Text>
        {err && <Button title="重试" onPress={find} />}
        <Button title="返回" kind="secondary" onPress={() => router.back()} />
      </Center>
    );
  }

  if (match.status === 'waiting') {
    return (
      <Center wide={landscape}>
        <View style={landscape ? styles.waitRow : { gap: 14 }}>
          <View style={styles.versus}>
            <View style={{ alignItems: 'center', gap: 6 }}>
              <ChefAvatar size={72} />
              <Text style={styles.vsName} numberOfLines={1}>
                {match.nick1}
              </Text>
            </View>
            <Text style={styles.vs}>VS</Text>
            <View style={{ alignItems: 'center', gap: 6 }}>
              <Pulse size={96}>
                <View style={styles.unknown}>
                  <Text style={styles.unknownText}>?</Text>
                </View>
              </Pulse>
              <Text style={styles.vsName}>等待加入</Text>
            </View>
          </View>
          <View style={[{ gap: 12 }, landscape && { flex: 1 }]}>
            <Text style={[styles.h2, landscape && { textAlign: 'left' }]}>正在等待对手</Text>
            <Text style={[styles.body, landscape && { textAlign: 'left' }]}>
              请另一台设备在首页点「在线对战」，两台设备就会自动配到同一局。2 分钟内没人加入，这一局会自动取消。
            </Text>
            <Button title="取消等待" kind="secondary" onPress={leave} />
          </View>
        </View>
      </Center>
    );
  }

  const mySide: Side = match.player1 === s.userId ? 1 : 2;
  // Show HP as of the throws already animated, so the bar does not drop before the tomato lands.
  const pendingThrows = queue.filter((t) => t.turn < match.turn_no); // only damage the server has already applied
  const hp: Record<Side, number> = {
    1: Math.min(100, match.hp1 + pendingThrows.reduce((a, t) => a + t.damage[1], 0)),
    2: Math.min(100, match.hp2 + pendingThrows.reduce((a, t) => a + t.damage[2], 0)),
  };
  const animating = queue.length > 0;
  const finished = match.status === 'finished' || match.status === 'abandoned';
  const myTurn = match.status === 'active' && match.turn_player === s.userId && !animating;
  const activeSide: Side | null = match.status === 'active' && match.turn_player ? (match.turn_player === match.player1 ? 1 : 2) : null;

  const opponent = mySide === 1 ? (match.nick2 ?? '对手') : match.nick1;
  const forfeited = match.status === 'finished' && match.hp1 > 0 && match.hp2 > 0;
  const title = '在线对战';
  const subtitle = `你是${mySide === 1 ? '红队' : '蓝队'}，对手是 ${opponent}`;
  const game = (
      <GameView
        layout={landscape ? 'landscape' : 'stack'}
        title={title}
        subtitle={subtitle}
        onBack={leave}
        footer={!finished ? <Button title="认输并离开" kind="glass" onPress={leave} /> : null}
        mySide={mySide}
        names={{ 1: match.nick1, 2: match.nick2 ?? '对手' }}
        hp={hp}
        shield={{ 1: !!match.shield1, 2: !!match.shield2 }}
        items={{ 1: normalizeInventory(match.items1), 2: normalizeInventory(match.items2) }}
        wind={match.wind}
        cloudHeight={match.cloud_height}
        activeSide={animating ? null : activeSide}
        canThrow={myTurn && !sending}
        deadline={match.turn_deadline ? Date.parse(match.turn_deadline) : null}
        playing={playing}
        onPlayed={(key) => setQueue((q) => (q[0]?.key === key ? q.slice(1) : q))}
        onThrow={throwTomato}
        banner={finished ? null : myTurn ? '轮到你了：在画面上按住往后拉，松手扔出' : animating ? ' ' : '等待对手出手…'}
        maxWidth={900}
      />
  );
  return (
    <Backdrop>
      {landscape ? (
        <>
          {game}
          {err && <Text style={[styles.err, styles.errFloat]}>{err}</Text>}
        </>
      ) : (
      <ScrollView contentContainerStyle={styles.page}>
      <TopBar title={title} subtitle={subtitle} onBack={leave} />
      {game}
      {err && <Text style={styles.err}>{err}</Text>}
      {!finished && <Button title="认输并离开" kind="ghost" onPress={leave} />}
      </ScrollView>
      )}
      {finished && !animating && (
        <ResultOverlay
          win={match.status === 'finished' && match.winner === s.userId}
          title={match.status === 'abandoned' ? '对局已取消' : match.winner === s.userId ? '你赢了！' : '你输了'}
          detail={
            forfeited
              ? match.winner === s.userId
                ? '对手连续两回合没有出手，或者离开了对局，判你获胜。'
                : '你连续两回合没有出手，或者离开了对局，判负。'
              : match.status === 'finished'
                ? '天梯积分已经更新，回到首页可以看到。'
                : null
          }
        >
          <Button title="再来一局" onPress={find} />
          <Button title="返回首页" kind="secondary" onPress={leave} />
        </ResultOverlay>
      )}
    </Backdrop>
  );
}

type Pending = PlayingThrow & { turn: number };

function toPending(t: ThrowRow, side: Side): Pending {
  const other: Side = side === 1 ? 2 : 1;
  return {
    turn: t.turn_no,
    key: `${t.match_id}:${t.turn_no}`,
    side,
    item: isItemId(t.item) ? t.item : 'tomato',
    paths: normalizePaths(t.path),
    outcome: t.outcome,
    damage: { 1: t.damage1, 2: t.damage2 },
    // The row stores the total the lid absorbed; the lid protects the side that was thrown at.
    blocked: { 1: other === 1 ? (t.blocked ?? 0) : 0, 2: other === 2 ? (t.blocked ?? 0) : 0 },
    cloudHeight: t.cloud_height ?? undefined,
  };
}

function Center({ children, wide }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <Backdrop>
      <ScrollView contentContainerStyle={styles.center}>
        <Card style={{ alignItems: 'stretch', maxWidth: wide ? 760 : 560 }}>{children}</Card>
      </ScrollView>
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', paddingHorizontal: 12, paddingTop: 20, paddingBottom: 40, gap: 14 },
  center: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', padding: 16 },
  waitRow: { flexDirection: 'row', alignItems: 'center', gap: 28 },
  h2: { fontSize: 22, fontWeight: '800', color: colors.ink, textAlign: 'center' },
  body: { fontSize: 15, color: colors.sub, lineHeight: 22, textAlign: 'center' },
  err: { fontSize: 13, color: '#eda188' },
  errFloat: { position: 'absolute', bottom: 8, left: 0, right: 0, textAlign: 'center' },
  versus: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 18, marginBottom: 6 },
  vs: { fontSize: 28, fontWeight: '900', color: '#c73e2a', fontStyle: 'italic' },
  vsName: { fontSize: 13, fontWeight: '700', color: colors.ink, maxWidth: 120 },
  unknown: { width: 72, height: 72, borderRadius: 36, backgroundColor: '#f1e5c6', alignItems: 'center', justifyContent: 'center' },
  unknownText: { fontSize: 34, fontWeight: '900', color: '#1f5f8b' },
});
