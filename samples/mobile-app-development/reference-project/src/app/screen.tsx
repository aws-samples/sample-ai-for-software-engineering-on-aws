import { useEffect, useMemo, useState } from 'react';
import { ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { GameView, type PlayingThrow } from '../components/GameView';
import { isItemId, normalizeInventory } from '../shared/items';
import { normalizePaths, type Side } from '../shared/physics';
import { Backdrop, Logo } from '../components/ui';
import { api, API_BASE } from '../lib/backend';
import type { ScreenData } from '../shared/types';

// The leaderboard screen. It reads through /api/screen (server code), because
// row level security would not let one player's account see everyone's matches.
export default function BigScreen() {
  const [data, setData] = useState<ScreenData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const { width } = useWindowDimensions();

  useEffect(() => {
    let stop = false;
    const load = () =>
      api<ScreenData>('/api/screen')
        .then((d) => !stop && (setData(d), setErr(null)))
        .catch((e) => !stop && setErr(String(e.message ?? e)));
    load();
    const t = setInterval(load, 1200);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, []);

  const wide = width > 1100;
  const joinUrl = API_BASE || (typeof window !== 'undefined' ? window.location.origin : '');

  return (
    <Backdrop>
    <ScrollView contentContainerStyle={styles.page}>
      <View style={styles.header}>
        <Logo width={340} />
        <Text style={styles.join}>Open {joinUrl.replace(/^https?:\/\//, '')} to join</Text>
      </View>
      {data && (
        <Text style={styles.stats}>
          Live {data.stats.active}  ·  Matches today {data.stats.matchesToday}  ·  Players {data.stats.players}
        </Text>
      )}
      {err && <Text style={styles.err}>Cannot load the leaderboard: {err}</Text>}

      <View style={[styles.body, wide && { flexDirection: 'row', alignItems: 'flex-start' }]}>
        <View style={[styles.grid, wide && { flex: 3 }]}>
          {data?.matches.length === 0 && <Text style={styles.empty}>No matches yet. Play the first one.</Text>}
          {data?.matches.slice(0, 4).map((m) => (
            <View key={m.id} style={[styles.tile, { width: wide ? '48%' : '100%' }]}>
              <LiveMatch m={m} />
            </View>
          ))}
        </View>
        <View style={[styles.board, wide && { flex: 1 }]}>
          <Text style={styles.boardTitle}>Leaderboard</Text>
          {data?.leaderboard.map((p, i) => (
            <View key={p.nickname + i} style={styles.boardRow}>
              <Text style={styles.rank}>{i + 1}</Text>
              <Text style={styles.boardName} numberOfLines={1}>
                {p.nickname}
              </Text>
              <Text style={styles.boardScore}>{p.rating}</Text>
            </View>
          ))}
        </View>
      </View>
    </ScrollView>
    </Backdrop>
  );
}

function LiveMatch({ m }: { m: ScreenData['matches'][number] }) {
  const [doneKey, setDoneKey] = useState<string | null>(null);
  const t = m.last_throw;
  const key = t ? `${t.match_id}:${t.turn_no}` : null;
  const playing = useMemo<PlayingThrow | null>(() => {
    if (!t || !key) return null;
    const side: Side = t.player === m.player1 ? 1 : 2;
    const hit: Side = side === 1 ? 2 : 1;
    return {
      key,
      side,
      item: isItemId(t.item) ? t.item : 'tomato',
      paths: normalizePaths(t.path),
      outcome: t.outcome,
      damage: { 1: t.damage1, 2: t.damage2 },
      blocked: { 1: hit === 1 ? (t.blocked ?? 0) : 0, 2: hit === 2 ? (t.blocked ?? 0) : 0 },
      cloudHeight: t.cloud_height ?? undefined,
    };
    // A throw never changes once stored, so its key identifies it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const showing = playing && playing.key !== doneKey ? playing : null;

  const status =
    m.status === 'finished' ? `${m.winner === m.player1 ? m.nick1 : m.nick2} wins` : m.turn_player === m.player1 ? `${m.nick1} to throw` : `${m.nick2} to throw`;

  return (
    <View>
      <GameView
        mySide={null}
        names={{ 1: m.nick1, 2: m.nick2 ?? '' }}
        hp={{ 1: m.hp1, 2: m.hp2 }}
        shield={{ 1: !!m.shield1, 2: !!m.shield2 }}
        items={{ 1: normalizeInventory(m.items1), 2: normalizeInventory(m.items2) }}
        wind={m.wind}
        cloudHeight={m.cloud_height}
        activeSide={m.status === 'active' && !showing ? (m.turn_player === m.player1 ? 1 : 2) : null}
        canThrow={false}
        deadline={m.turn_deadline ? Date.parse(m.turn_deadline) : null}
        playing={showing}
        onPlayed={setDoneKey}
      />
      <Text style={styles.tileStatus}>{status}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  page: { padding: 24, gap: 14 },
  header: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', gap: 12 },
  title: { fontSize: 34, fontWeight: '800', color: '#ffffff' },
  join: { fontSize: 20, color: '#9fd6ff' },
  stats: { fontSize: 18, color: '#c9d6e2' },
  err: { fontSize: 14, color: '#ff9a8f' },
  body: { gap: 18 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 16, justifyContent: 'space-between' },
  tile: { backgroundColor: 'rgba(255,255,255,0.08)', borderRadius: 22, padding: 10, borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)' },
  tileStatus: { fontSize: 16, color: '#ffffff', textAlign: 'center', fontWeight: '700' },
  empty: { fontSize: 22, color: '#c9d6e2', padding: 40 },
  board: { backgroundColor: 'rgba(5, 18, 38, 0.55)', borderRadius: 22, padding: 18, gap: 8, borderWidth: 1, borderColor: 'rgba(255,255,255,0.14)' },
  boardTitle: { fontSize: 22, fontWeight: '700', color: '#ffffff', marginBottom: 6 },
  boardRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  rank: { width: 28, fontSize: 18, fontWeight: '700', color: '#ffd166' },
  boardName: { flex: 1, fontSize: 18, color: '#ffffff' },
  boardScore: { fontSize: 18, fontWeight: '700', color: '#9fd6ff' },
});
