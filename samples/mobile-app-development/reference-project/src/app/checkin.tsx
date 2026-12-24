import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { router } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ItemIcon } from '../components/art';
import { Backdrop, Button, Card, colors, TopBar, useLandscape } from '../components/ui';
import { api, ApiError } from '../lib/backend';
import { useSession } from '../lib/session';
import { DAILY_REWARDS, normalizeBag } from '../shared/checkin';
import { ITEM_INFO, SPECIAL_ITEMS, type Inventory, type SpecialItem } from '../shared/items';

interface CheckinStatus {
  today: string;
  streak: number;
  lastDate: string | null;
  bag: Inventory;
  checkedInToday: boolean;
}

interface CheckinResult {
  claimed: boolean;
  item?: SpecialItem | null;
  streak: number;
  bag: Inventory;
  today: string;
}

const OFFLINE_MSG = 'Checking in needs a network connection. Check it and try again.';

export default function Checkin() {
  const s = useSession();
  const landscape = useLandscape();
  const insets = useSafeAreaInsets();
  const [data, setData] = useState<CheckinStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [granted, setGranted] = useState<SpecialItem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.message : OFFLINE_MSG);

  const [attempt, setAttempt] = useState(0);

  const load = () => {
    setLoading(true);
    setErr(null);
    setAttempt((n) => n + 1);
  };

  useEffect(() => {
    if (s.status !== 'signedIn') return;
    let alive = true;
    api<CheckinStatus>('/api/checkin')
      .then((r) => alive && setData({ ...r, bag: normalizeBag(r.bag) }))
      .catch((e) => alive && fail(e))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [s.status, attempt]);

  const claim = async () => {
    setBusy(true);
    setErr(null);
    setNotice(null);
    setGranted(null);
    try {
      const r = await api<CheckinResult>('/api/checkin', {});
      setData({ today: r.today, streak: r.streak, lastDate: r.today, bag: normalizeBag(r.bag), checkedInToday: true });
      if (r.claimed && r.item) setGranted(r.item);
      else setNotice('You have already checked in today.');
    } catch (e) {
      // A network failure must not mark today as checked in, so `data` stays as it was.
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const offline = s.status === 'offline';
  if (s.status === 'signedOut') {
    return (
      <Backdrop>
        <ScrollView contentContainerStyle={styles.center}>
          <Card style={{ alignItems: 'stretch', maxWidth: 560 }}>
            <Text style={styles.body}>Start the game from the home screen first.</Text>
            <Button title="Back to home" onPress={() => router.replace('/')} />
          </Card>
        </ScrollView>
      </Backdrop>
    );
  }

  const reading = s.status === 'loading' || (s.status === 'signedIn' && loading);
  const done = data?.checkedInToday ?? false;
  const streak = data?.streak ?? 0;
  const bag = data?.bag;
  const owned = bag ? SPECIAL_ITEMS.filter((k) => bag[k] > 0) : [];

  const progress = (
    <Card style={landscape ? { ...styles.cardFill, ...styles.cardTight } : styles.cardFill}>
      <Text style={styles.h2}>Check-in streak: {streak} / 7 days</Text>
      <View style={styles.days}>
        {DAILY_REWARDS.map((item, i) => {
          const reached = i < streak;
          return (
            <View key={i} style={[styles.day, reached && styles.dayDone, i === 6 && styles.dayLast]}>
              <Text style={[styles.dayNo, reached && styles.dayTextDone]}>Day {i + 1}</Text>
              <ItemIcon item={item} size={landscape ? 28 : 32} />
            </View>
          );
        })}
      </View>
      <Text style={[styles.status, done && { color: '#2b8a3e' }]}>{reading ? 'Loading…' : done ? 'Checked in today' : 'Not checked in today'}</Text>
      {granted && <Text style={styles.ok}>You got 1 {ITEM_INFO[granted].name}</Text>}
      {notice && <Text style={styles.small}>{notice}</Text>}
      {offline && <Text style={styles.err}>Checking in needs a network connection.</Text>}
      {err && <Text style={styles.err}>{err}</Text>}
      <Button title={done ? 'Checked in today' : 'Check in'} onPress={claim} busy={busy} disabled={offline || reading || busy || done} style={styles.claimBtn} />
      {err && !data && <Button title="Try again" kind="secondary" onPress={load} disabled={offline} style={styles.claimBtn} />}
    </Card>
  );
  const actions = (
    <Card style={landscape ? { ...styles.cardFill, ...styles.cardTight } : styles.cardFill}>
      <Text style={styles.h2}>My bag</Text>
      {owned.length === 0 ? (
        <Text style={styles.small}>Your bag is empty. Check in to get an item.</Text>
      ) : (
        owned.map((k) => (
          <View key={k} style={styles.bagRow}>
            <ItemIcon item={k} size={24} />
            <Text style={styles.bagName}>{ITEM_INFO[k].name}</Text>
            <Text style={styles.bagCount}>×{bag![k]}</Text>
          </View>
        ))
      )}
      <Text style={styles.small}>Items in your bag join your next online match, until you use them up.</Text>
    </Card>
  );
  return (
    <Backdrop>
      <ScrollView
        contentContainerStyle={[
          styles.page,
          landscape && styles.pageTight,
          { paddingTop: insets.top + (landscape ? 8 : 20), paddingBottom: insets.bottom + (landscape ? 8 : 40), paddingLeft: insets.left + 12, paddingRight: insets.right + 12 },
        ]}
      >
        <TopBar title="Daily check-in" subtitle="Check in once a day and get an item" />
        {landscape ? (
          <View style={styles.row}>
            <View style={styles.col}>{progress}</View>
            <View style={styles.col}>{actions}</View>
          </View>
        ) : (
          <>
            {progress}
            {actions}
          </>
        )}
      </ScrollView>
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  page: { paddingHorizontal: 12, paddingTop: 20, paddingBottom: 40, gap: 14 },
  center: { flexGrow: 1, alignItems: 'center', justifyContent: 'center', padding: 16 },
  pageTight: { gap: 8 },
  row: { flexDirection: 'row', gap: 14, alignItems: 'stretch' },
  col: { flex: 1 },
  cardFill: { alignItems: 'stretch', gap: 10 },
  // Landscape phones are ~410 dp tall: smaller padding and gaps keep the claim button on screen.
  cardTight: { padding: 12, gap: 6 },
  claimBtn: { minHeight: 44, paddingVertical: 8 },
  h2: { fontSize: 20, fontWeight: '800', color: colors.ink },
  body: { fontSize: 15, color: colors.sub, lineHeight: 22, textAlign: 'center' },
  small: { fontSize: 13, color: colors.sub, lineHeight: 19 },
  days: { flexDirection: 'row', gap: 4 },
  day: { flex: 1, paddingVertical: 6, paddingHorizontal: 2, borderRadius: 10, backgroundColor: '#f3f7fb', alignItems: 'center', gap: 2 },
  dayDone: { backgroundColor: '#e8590c' },
  dayLast: { borderWidth: 2, borderColor: '#e8590c' },
  dayNo: { fontSize: 11, color: colors.sub },
  dayTextDone: { color: '#ffffff' },
  status: { fontSize: 16, fontWeight: '800', color: '#e8590c' },
  bagRow: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 1 },
  bagName: { flex: 1, fontSize: 15, color: colors.ink, fontWeight: '700' },
  bagCount: { fontSize: 15, color: colors.ink, fontWeight: '900' },
  ok: { fontSize: 14, fontWeight: '800', color: '#2b8a3e' },
  err: { fontSize: 13, color: colors.red },
});
