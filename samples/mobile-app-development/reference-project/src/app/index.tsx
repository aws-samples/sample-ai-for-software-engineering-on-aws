import { useState, type ReactNode } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import Svg, { Circle, G, Path } from 'react-native-svg';
import { ChiliArt, ItemIcon, TomatoArt } from '../components/art';
import { DemoArena } from '../components/DemoArena';
import { Backdrop, Button, Card, ChefAvatar, colors, Logo } from '../components/ui';
import { useSession } from '../lib/session';
import { pendingPcResults } from '../lib/offline';
import { randomNickname } from '../shared/names';

const MAX = 560;

export default function Home() {
  const s = useSession();
  const { width, height } = useWindowDimensions();
  const landscape = width > height;
  const [nickname, setNickname] = useState(randomNickname);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const inner = Math.min(MAX, width - 32);

  const start = async () => {
    setBusy(true);
    setErr(null);
    try {
      await s.signInAsGuest(nickname);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  };

  const pending = pendingPcResults();

  const insets = useSafeAreaInsets();
  if (landscape) {
    // Left: the logo and the live demo, sized to the screen height. Right: the menu, scrolling.
    const availH = height - insets.top - insets.bottom - 24;
    const availW = width - insets.left - insets.right - 24;
    const menuW = Math.min(420, availW * 0.44);
    const logoW = Math.min(360, availW - menuW - 24);
    const demoW = Math.max(200, Math.min(availW - menuW - 24, ((availH - logoW * 0.27 - 16) * 5) / 3));
    return (
      <Backdrop>
        <View style={[styles.land, { paddingTop: insets.top + 12, paddingBottom: insets.bottom + 12, paddingLeft: insets.left + 12, paddingRight: insets.right + 12 }]}>
          <View style={styles.landLeft}>
            <Logo width={logoW} />
            <View style={[styles.hero, { width: demoW }]}>
              <DemoArena maxWidth={demoW} />
              <LiveTag />
            </View>
          </View>
          <ScrollView style={{ width: menuW, flexGrow: 0 }} contentContainerStyle={styles.landMenu} showsVerticalScrollIndicator={false}>
        {s.status === 'loading' && <ActivityIndicator size="large" color="#ffffff" style={{ marginTop: 24 }} />}

        {s.status === 'offline' && (
          <>
            <Card>
              <Text style={styles.h2}>Cannot reach the server</Text>
              <Text style={styles.body}>Online matches need a network connection. You can still play the computer; results are uploaded when you are back online.</Text>
              <Button title="Reconnect" kind="secondary" onPress={s.retry} />
            </Card>
            <PcModes compact />
          </>
        )}

        {s.status === 'signedOut' && (
          <Card>
            <Text style={styles.kicker}>STEP 1: PICK A NICKNAME</Text>
            <View style={styles.nickRow}>
              <ChefAvatar size={48} />
              <Text style={[styles.nick, { fontSize: 17 }]} numberOfLines={1}>
                {nickname}
              </Text>
              <Pressable
                onPress={() => setNickname(randomNickname())}
                style={({ pressed }) => [styles.dice, pressed && { transform: [{ rotate: '-20deg' }, { scale: 0.92 }] }]}
                accessibilityLabel="Another nickname"
              >
                <Dice />
                <Text style={styles.diceText}>New</Text>
              </Pressable>
            </View>
            <Text style={styles.small}>No email needed. We create a temporary account for you. Your nickname appears on the leaderboard.</Text>
            <Button title="Start game" onPress={start} busy={busy} />
            {err && <Text style={styles.err}>Sign-in failed: {err}</Text>}
          </Card>
        )}

        {s.status === 'signedIn' && s.profile && (
          <>
            {/* Landscape phones are only ~410 dp tall, so this menu is tighter than the portrait one: everything fits without scrolling. */}
            <Card style={styles.landCard}>
              <View style={styles.nickRow}>
                <ChefAvatar size={42} />
                <Text style={[styles.nick, { fontSize: 20 }]} numberOfLines={1}>
                  {s.profile.nickname}
                </Text>
              </View>
              <View style={styles.stats}>
                <Stat label="Rating" value={String(s.profile.rating)} accent="#e8590c" tight />
                <Stat label="Online" value={`${s.profile.wins}W ${s.profile.losses}L`} tight />
                <Stat label="Beat computer" value={`${s.profile.pc_wins}×`} tight />
              </View>
              {pending > 0 && <Text style={styles.small}>{pending} results against the computer are waiting to be uploaded</Text>}
            </Card>

            <ModeTile
              onPress={() => router.push('/online')}
              gradient={['#ff7a5c', '#e4473a', '#b8281d']}
              icon={<VersusIcon />}
              title="Online match"
              desc="Play someone else and raise your rating"
              tight
            />
            <ModeTile
              onPress={() => router.push('/checkin')}
              gradient={['#ffc53d', '#f59f00', '#e8590c']}
              icon={<ItemIcon item="melon" size={40} />}
              title="Daily check-in"
              desc="One item a day, a Melon Bomb on day 7"
              tight
            />
            <PcModes compact />

            {/* One row of small links, as tall as the two buttons it replaces, so nothing is pushed off a ~410 dp screen. */}
            <View style={styles.landLinks}>
              <MiniLink title="Leaderboard" onPress={() => router.push('/screen')} />
              <MiniLink title="Privacy policy" onPress={() => router.push('/privacy')} />
              <MiniLink title="Delete account" onPress={() => router.push('/delete-account')} />
              <MiniLink title="Sign out" onPress={s.signOut} />
            </View>
          </>
        )}

        {s.status !== 'signedIn' && (
          <View style={styles.landLinks}>
            <MiniLink title="Leaderboard" onPress={() => router.push('/screen')} />
            <MiniLink title="Privacy policy" onPress={() => router.push('/privacy')} />
          </View>
        )}
        {s.status !== 'signedIn' && <Text style={styles.credit}>Built with Kiro, running on AWS Amplify</Text>}
          </ScrollView>
        </View>
      </Backdrop>
    );
  }

  return (
    <Backdrop>
      <ScrollView contentContainerStyle={styles.page}>
        <Logo width={Math.min(420, inner)} />
        <Text style={styles.tagline}>Drag to aim, throw tomatoes over the cloud pillar and hit the other chef</Text>

        <View style={[styles.hero, { width: inner }]}>
          <DemoArena maxWidth={inner} />
          <LiveTag />
        </View>

        {s.status === 'loading' && <ActivityIndicator size="large" color="#ffffff" style={{ marginTop: 24 }} />}

        {s.status === 'offline' && (
          <>
            <Card>
              <Text style={styles.h2}>Cannot reach the server</Text>
              <Text style={styles.body}>Online matches need a network connection. You can still play the computer; results are uploaded when you are back online.</Text>
              <Button title="Reconnect" kind="secondary" onPress={s.retry} />
            </Card>
            <PcModes />
          </>
        )}

        {s.status === 'signedOut' && (
          <Card>
            <Text style={styles.kicker}>STEP 1: PICK A NICKNAME</Text>
            <View style={styles.nickRow}>
              <ChefAvatar size={48} />
              <Text style={[styles.nick, { fontSize: 17 }]} numberOfLines={1}>
                {nickname}
              </Text>
              <Pressable
                onPress={() => setNickname(randomNickname())}
                style={({ pressed }) => [styles.dice, pressed && { transform: [{ rotate: '-20deg' }, { scale: 0.92 }] }]}
                accessibilityLabel="Another nickname"
              >
                <Dice />
                <Text style={styles.diceText}>New</Text>
              </Pressable>
            </View>
            <Text style={styles.small}>No email needed. We create a temporary account for you. Your nickname appears on the leaderboard.</Text>
            <Button title="Start game" onPress={start} busy={busy} />
            {err && <Text style={styles.err}>Sign-in failed: {err}</Text>}
          </Card>
        )}

        {s.status === 'signedIn' && s.profile && (
          <>
            <Card>
              <View style={styles.nickRow}>
                <ChefAvatar size={48} />
                <View style={{ flex: 1 }}>
                  <Text style={styles.nick} numberOfLines={1}>
                    {s.profile.nickname}
                  </Text>
                  <Text style={styles.small}>Temporary account, on this device only</Text>
                </View>
              </View>
              <View style={styles.stats}>
                <Stat label="Rating" value={String(s.profile.rating)} accent="#e8590c" />
                <Stat label="Online" value={`${s.profile.wins}W ${s.profile.losses}L`} />
                <Stat label="Beat computer" value={`${s.profile.pc_wins}×`} />
              </View>
              {pending > 0 && <Text style={styles.small}>{pending} results against the computer are waiting to be uploaded</Text>}
            </Card>

            <ModeTile
              onPress={() => router.push('/online')}
              gradient={['#ff7a5c', '#e4473a', '#b8281d']}
              icon={<VersusIcon />}
              title="Online match"
              desc="Play someone else, take turns, and raise your rating"
              big
            />
            <PcModes />

            <View style={styles.footer}>
              <Button title="Leaderboard" kind="glass" onPress={() => router.push('/screen')} style={{ flex: 1 }} />
              <Button title="Sign out" kind="glass" onPress={s.signOut} style={{ flex: 1 }} />
            </View>
            <View style={styles.footer}>
              <Button title="Privacy policy" kind="glass" onPress={() => router.push('/privacy')} style={{ flex: 1 }} />
              <Button title="Delete account" kind="glass" onPress={() => router.push('/delete-account')} style={{ flex: 1 }} />
            </View>
          </>
        )}

        {s.status !== 'signedIn' && <Button title="Leaderboard" kind="ghost" onPress={() => router.push('/screen')} />}
        {s.status !== 'signedIn' && <Button title="Privacy policy" kind="ghost" onPress={() => router.push('/privacy')} />}
        <Text style={styles.credit}>Built with Kiro, running on AWS Amplify</Text>
      </ScrollView>
    </Backdrop>
  );
}

function Stat({ label, value, accent, tight }: { label: string; value: string; accent?: string; tight?: boolean }) {
  return (
    <View style={[styles.stat, tight && { paddingVertical: 6 }]}>
      <Text style={[styles.statValue, tight && { fontSize: 16 }, accent && { color: accent }]} numberOfLines={1}>
        {value}
      </Text>
      <Text style={styles.statLabel}>{label}</Text>
    </View>
  );
}

function ModeTile({
  onPress,
  gradient,
  icon,
  title,
  desc,
  big,
  tight,
  dark,
}: {
  onPress: () => void;
  gradient: readonly [string, string, ...string[]];
  icon: ReactNode;
  title: string;
  desc: string;
  big?: boolean;
  tight?: boolean;
  dark?: boolean;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.tile, big && styles.tileBig, tight && styles.tileTight, pressed && { transform: [{ scale: 0.97 }] }, Platform.OS === 'web' && ({ cursor: 'pointer' } as object)]}
    >
      <LinearGradient colors={gradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={[StyleSheet.absoluteFill, { borderRadius: 22 }]} />
      <View style={styles.tileShine} />
      <View style={[styles.tileIcon, big && { width: 64, height: 64 }, tight && { width: 44, height: 44 }]}>{icon}</View>
      <View style={{ flex: 1 }}>
        <Text style={[styles.tileTitle, big && { fontSize: 22 }, tight && { fontSize: 18 }, dark && { color: colors.ink }]}>{title}</Text>
        <Text style={[styles.tileDesc, dark && { color: colors.sub }]}>{desc}</Text>
      </View>
      <Svg width={18} height={18} viewBox="0 0 20 20">
        <Path d="M 7 3 L 14 10 L 7 17" stroke={dark ? colors.ink : '#ffffff'} strokeWidth={3} fill="none" strokeLinecap="round" strokeLinejoin="round" />
      </Svg>
    </Pressable>
  );
}

/** A small text link for the landscape menu: 34 dp tall, so a row of them costs no more height than before. */
function MiniLink({ title, onPress }: { title: string; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      style={({ pressed }) => [styles.miniLink, pressed && { opacity: 0.6 }, Platform.OS === 'web' && ({ cursor: 'pointer' } as object)]}
    >
      <Text style={styles.miniLinkText} numberOfLines={1}>
        {title}
      </Text>
    </Pressable>
  );
}

function LiveTag() {
  return (
    <View style={styles.liveTag}>
      <View style={styles.liveDot} />
      <Text style={styles.liveText}>DEMO</Text>
    </View>
  );
}

function PcModes({ compact }: { compact?: boolean }) {
  const levels = [
    { level: 'easy', name: 'Easy', desc: 'The computer often misses. Good for a first game.', chilis: 1 },
    { level: 'normal', name: 'Normal', desc: 'The computer sometimes misses, and uses items.', chilis: 2 },
    { level: 'hard', name: 'Hard', desc: 'The computer hits almost every time.', chilis: 3 },
  ] as const;
  return (
    <View style={styles.pcBlock}>
      <Text style={styles.section}>Play the computer (works offline)</Text>
      {compact ? (
        <View style={{ flexDirection: 'row', gap: 8 }}>
          {levels.map((l) => (
            <Pressable
              key={l.level}
              onPress={() => router.push(`/pc?level=${l.level}`)}
              style={({ pressed }) => [styles.miniTile, pressed && { transform: [{ scale: 0.95 }] }]}
              accessibilityLabel={l.name}
            >
              <Chilis n={l.chilis} />
              <Text style={styles.miniName}>{l.name}</Text>
            </Pressable>
          ))}
        </View>
      ) : levels.map((l) => (
        <ModeTile
          key={l.level}
          onPress={() => router.push(`/pc?level=${l.level}`)}
          gradient={['#ffffff', '#f1f6fb']}
          icon={<Chilis n={l.chilis} />}
          title={l.name}
          desc={l.desc}
          dark
        />
      ))}
    </View>
  );
}

function Chilis({ n }: { n: number }) {
  return (
    <Svg width={48} height={36} viewBox="0 0 48 36">
      {Array.from({ length: 3 }, (_, i) => (
        <G key={i} transform={`translate(${9 + i * 15} 19) rotate(-50) scale(0.75)`} opacity={i < n ? 1 : 0.18}>
          <ChiliArt />
        </G>
      ))}
    </Svg>
  );
}

function VersusIcon() {
  return (
    <Svg width={56} height={56} viewBox="-30 -30 60 60">
      <Circle cx={0} cy={0} r={28} fill="#ffffff" opacity={0.2} />
      <G transform="translate(-9 -3) rotate(-20) scale(0.95)">
        <TomatoArt />
      </G>
      <G transform="translate(10 6) rotate(20) scale(0.95)">
        <TomatoArt />
      </G>
    </Svg>
  );
}

function Dice() {
  return (
    <Svg width={22} height={22} viewBox="0 0 24 24">
      <Path d="M 4 2 H 20 A 2 2 0 0 1 22 4 V 20 A 2 2 0 0 1 20 22 H 4 A 2 2 0 0 1 2 20 V 4 A 2 2 0 0 1 4 2 Z" fill="#ffffff" stroke="#1d2b3a" strokeWidth={2} />
      <Circle cx={8} cy={8} r={1.8} fill="#e4473a" />
      <Circle cx={16} cy={16} r={1.8} fill="#e4473a" />
      <Circle cx={12} cy={12} r={1.8} fill="#e4473a" />
    </Svg>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', paddingHorizontal: 16, paddingTop: 40, paddingBottom: 48, gap: 16 },
  tagline: { fontSize: 15, color: colors.onDarkSub, textAlign: 'center', maxWidth: MAX, lineHeight: 22, marginTop: -6 },
  hero: { borderRadius: 20, overflow: 'hidden' },
  liveTag: {
    position: 'absolute',
    top: 10,
    left: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 12,
    backgroundColor: 'rgba(5, 18, 38, 0.55)',
  },
  liveDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: '#ff6b6b' },
  liveText: { color: '#ffffff', fontSize: 12, fontWeight: '700' },
  h2: { fontSize: 22, fontWeight: '800', color: colors.ink },
  kicker: { fontSize: 14, fontWeight: '800', color: '#e8590c', letterSpacing: 0.5 },
  body: { fontSize: 15, color: colors.ink, lineHeight: 22 },
  small: { fontSize: 13, color: colors.sub, lineHeight: 19 },
  err: { fontSize: 13, color: colors.red },
  nickRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  nick: { fontSize: 24, fontWeight: '900', color: colors.ink, flexShrink: 1, flexGrow: 1 },
  dice: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 14,
    backgroundColor: '#fff4e6',
  },
  diceText: { fontSize: 14, fontWeight: '700', color: '#d9480f' },
  stats: { flexDirection: 'row', gap: 10 },
  stat: { flex: 1, backgroundColor: '#f3f7fb', borderRadius: 16, paddingVertical: 12, paddingHorizontal: 8, alignItems: 'center', gap: 2 },
  statValue: { fontSize: 18, fontWeight: '900', color: colors.ink },
  statLabel: { fontSize: 12, color: colors.sub },
  tile: {
    width: '100%',
    maxWidth: MAX,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    padding: 16,
    borderRadius: 22,
    overflow: 'hidden',
    ...Platform.select({
      web: { boxShadow: '0 8px 24px rgba(4, 20, 45, 0.3)' } as object,
      default: { elevation: 4 },
    }),
  },
  tileBig: { paddingVertical: 22 },
  tileTight: { paddingVertical: 10, gap: 10 },
  tileShine: { position: 'absolute', top: 0, left: 0, right: 0, height: '45%', backgroundColor: '#ffffff', opacity: 0.08 },
  tileIcon: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center' },
  tileTitle: { fontSize: 19, fontWeight: '900', color: '#ffffff' },
  tileDesc: { fontSize: 13, color: '#ffe3dc', marginTop: 3, lineHeight: 18 },
  pcBlock: { width: '100%', maxWidth: MAX, gap: 10 },
  section: { fontSize: 14, fontWeight: '700', color: colors.onDarkSub, marginTop: 6, marginLeft: 4 },
  footer: { width: '100%', maxWidth: MAX, flexDirection: 'row', gap: 10, marginTop: 4 },
  land: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 24 },
  landLeft: { alignItems: 'center', gap: 8 },
  landMenu: { gap: 12, paddingVertical: 4 },
  miniTile: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 2, paddingVertical: 8, borderRadius: 18, backgroundColor: '#ffffff' },
  landCard: { padding: 14, gap: 10 },
  landLinks: { flexDirection: 'row', gap: 8 },
  miniLink: { flexGrow: 1, flexShrink: 1, minHeight: 34, paddingHorizontal: 2, alignItems: 'center', justifyContent: 'center' },
  miniLinkText: { fontSize: 13, fontWeight: '600', color: colors.onDarkSub },
  miniName: { fontSize: 16, fontWeight: '900', color: colors.ink },
  credit: { fontSize: 12, color: 'rgba(255,255,255,0.45)', marginTop: 8 },
});
