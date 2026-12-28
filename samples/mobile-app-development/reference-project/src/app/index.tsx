import { useState, type ReactNode } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import Svg, { Circle, G, Path } from 'react-native-svg';
import { ChiliArt, ItemIcon, TomatoArt } from '../components/art';
import { DemoArena } from '../components/DemoArena';
import { curl, paint } from '../components/palette';
import { Backdrop, Button, Card, ChefAvatar, colors, FONT, Logo } from '../components/ui';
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
            <View style={[styles.hero, { width: demoW + 4 }]}>
              <DemoArena maxWidth={demoW} />
              <LiveTag />
            </View>
          </View>
          <ScrollView style={{ width: menuW, flexGrow: 0 }} contentContainerStyle={styles.landMenu} showsVerticalScrollIndicator={false}>
        {s.status === 'loading' && <ActivityIndicator size="large" color="#ffffff" style={{ marginTop: 24 }} />}

        {s.status === 'offline' && (
          <>
            <Card>
              <Text style={styles.h2}>暂时连不上服务器</Text>
              <Text style={styles.body}>在线对战需要网络。对战电脑不需要联网，战绩会在联网后自动同步到云端。</Text>
              <Button title="重新连接" kind="secondary" onPress={s.retry} />
            </Card>
            <PcModes compact />
          </>
        )}

        {s.status === 'signedOut' && (
          <Card>
            <Text style={styles.kicker}>第一步：给自己起个昵称</Text>
            <View style={styles.nickRow}>
              <ChefAvatar size={48} />
              <Text style={[styles.nick, { fontSize: 19 }]} numberOfLines={1}>
                {nickname}
              </Text>
              <Pressable
                onPress={() => setNickname(randomNickname())}
                style={({ pressed }) => [styles.dice, pressed && { transform: [{ rotate: '-20deg' }, { scale: 0.92 }] }]}
                accessibilityLabel="换一个昵称"
              >
                <Dice />
                <Text style={styles.diceText}>换一个</Text>
              </Pressable>
            </View>
            <Text style={styles.small}>不需要注册邮箱。我们会为你创建一个临时账号，昵称会显示在排行榜上。</Text>
            <Button title="开始游戏" onPress={start} busy={busy} />
            {err && <Text style={styles.err}>登录失败：{err}</Text>}
          </Card>
        )}

        {s.status === 'signedIn' && s.profile && (
          <>
            {/* Landscape phones are only ~410 dp tall, so this menu is tighter than the portrait one: everything fits without scrolling. */}
            <Card style={styles.landCard}>
              <View style={styles.nickRow}>
                <ChefAvatar size={38} />
                <Text style={[styles.nick, styles.landNick]} numberOfLines={1}>
                  {s.profile.nickname}
                </Text>
              </View>
              <View style={styles.stats}>
                <Stat label="天梯积分" value={String(s.profile.rating)} accent={paint.cinnabar} tight />
                <Stat label="在线战绩" value={`${s.profile.wins} 胜 ${s.profile.losses} 负`} tight />
                <Stat label="打败电脑" value={`${s.profile.pc_wins} 次`} tight />
              </View>
              {pending > 0 && <Text style={styles.small}>还有 {pending} 局对战电脑的战绩等待同步到云端</Text>}
            </Card>

            <ModeTile
              onPress={() => router.push('/online')}
              gradient={['#d4513a', paint.cinnabar, '#9c2c1c']}
              icon={<VersusIcon size={44} />}
              title="在线对战"
              desc="和身边的人配对，赢了涨天梯积分"
              tight
            />
            <ModeTile
              onPress={() => router.push('/checkin')}
              gradient={['#4d9a86', '#2f7a68', paint.malachiteDeep]}
              icon={<View style={styles.iconDisc}><ItemIcon item="melon" size={34} /></View>}
              title="每日签到"
              desc="每天领一个道具，连续 7 天送西瓜炸弹"
              tight
            />
            <PcModes compact />

            {/* One row of small links, as tall as the two buttons it replaces, so nothing is pushed off a ~410 dp screen. */}
            <View style={styles.landLinks}>
              <MiniLink title="排行榜" onPress={() => router.push('/screen')} />
              <MiniLink title="隐私政策" onPress={() => router.push('/privacy')} />
              <MiniLink title="注销账号" onPress={() => router.push('/delete-account')} />
              <MiniLink title="退出登录" onPress={s.signOut} />
            </View>
          </>
        )}

        {s.status !== 'signedIn' && (
          <View style={styles.landLinks}>
            <MiniLink title="排行榜" onPress={() => router.push('/screen')} />
            <MiniLink title="隐私政策" onPress={() => router.push('/privacy')} />
          </View>
        )}
        {s.status !== 'signedIn' && <Text style={styles.credit}>用 Kiro 编写，部署在 AWS Amplify 上</Text>}
          </ScrollView>
        </View>
      </Backdrop>
    );
  }

  return (
    <Backdrop>
      <ScrollView contentContainerStyle={styles.page}>
        <Logo width={Math.min(420, inner)} />
        <Text style={styles.tagline}>拖动屏幕瞄准，把番茄扔过中间的云柱，砸中对面的厨师</Text>

        <View style={[styles.hero, { width: inner + 4 }]}>
          <DemoArena maxWidth={inner} />
          <LiveTag />
        </View>

        {s.status === 'loading' && <ActivityIndicator size="large" color="#ffffff" style={{ marginTop: 24 }} />}

        {s.status === 'offline' && (
          <>
            <Card>
              <Text style={styles.h2}>暂时连不上服务器</Text>
              <Text style={styles.body}>在线对战需要网络。对战电脑不需要联网，战绩会在联网后自动同步到云端。</Text>
              <Button title="重新连接" kind="secondary" onPress={s.retry} />
            </Card>
            <PcModes />
          </>
        )}

        {s.status === 'signedOut' && (
          <Card>
            <Text style={styles.kicker}>第一步：给自己起个昵称</Text>
            <View style={styles.nickRow}>
              <ChefAvatar size={48} />
              <Text style={[styles.nick, { fontSize: 19 }]} numberOfLines={1}>
                {nickname}
              </Text>
              <Pressable
                onPress={() => setNickname(randomNickname())}
                style={({ pressed }) => [styles.dice, pressed && { transform: [{ rotate: '-20deg' }, { scale: 0.92 }] }]}
                accessibilityLabel="换一个昵称"
              >
                <Dice />
                <Text style={styles.diceText}>换一个</Text>
              </Pressable>
            </View>
            <Text style={styles.small}>不需要注册邮箱。我们会为你创建一个临时账号，昵称会显示在排行榜上。</Text>
            <Button title="开始游戏" onPress={start} busy={busy} />
            {err && <Text style={styles.err}>登录失败：{err}</Text>}
          </Card>
        )}

        {s.status === 'signedIn' && s.profile && (
          <>
            <Card>
              <View style={styles.nickRow}>
                <ChefAvatar size={48} />
                <View style={{ flex: 1 }}>
                  <Text style={[styles.nick, { fontSize: 19 }]} numberOfLines={1}>
                    {s.profile.nickname}
                  </Text>
                  <Text style={styles.small}>临时账号，换一台设备需要重新开始</Text>
                </View>
              </View>
              <View style={styles.stats}>
                <Stat label="天梯积分" value={String(s.profile.rating)} accent={paint.cinnabar} />
                <Stat label="在线战绩" value={`${s.profile.wins} 胜 ${s.profile.losses} 负`} />
                <Stat label="打败电脑" value={`${s.profile.pc_wins} 次`} />
              </View>
              {pending > 0 && <Text style={styles.small}>还有 {pending} 局对战电脑的战绩等待同步到云端</Text>}
            </Card>

            <ModeTile
              onPress={() => router.push('/online')}
              gradient={['#d4513a', paint.cinnabar, '#9c2c1c']}
              icon={<VersusIcon />}
              title="在线对战"
              desc="和身边的人配对，轮流出手，赢了涨天梯积分"
              big
            />
            <PcModes />

            <View style={styles.footer}>
              <Button title="排行榜" kind="glass" onPress={() => router.push('/screen')} style={{ flex: 1 }} />
              <Button title="退出登录" kind="glass" onPress={s.signOut} style={{ flex: 1 }} />
            </View>
            <View style={styles.footer}>
              <Button title="隐私政策" kind="glass" onPress={() => router.push('/privacy')} style={{ flex: 1 }} />
              <Button title="注销账号" kind="glass" onPress={() => router.push('/delete-account')} style={{ flex: 1 }} />
            </View>
          </>
        )}

        {s.status !== 'signedIn' && <Button title="排行榜" kind="ghost" onPress={() => router.push('/screen')} />}
        {s.status !== 'signedIn' && <Button title="隐私政策" kind="ghost" onPress={() => router.push('/privacy')} />}
        <Text style={styles.credit}>用 Kiro 编写，部署在 AWS Amplify 上</Text>
      </ScrollView>
    </Backdrop>
  );
}

function Stat({ label, value, accent, tight }: { label: string; value: string; accent?: string; tight?: boolean }) {
  return (
    <View style={[styles.stat, tight && { paddingVertical: 4 }]}>
      <Text style={[styles.statValue, tight && { fontSize: 16, lineHeight: 20 }, accent && { color: accent }]} numberOfLines={1}>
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
      <LinearGradient colors={gradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={[StyleSheet.absoluteFill, { borderRadius: 12 }]} />
      <Svg width={150} height={70} viewBox="0 0 150 70" style={styles.tileCloud}>
        <Path d={`${curl(44, 42, 17)} ${curl(82, 30, 22)} ${curl(122, 40, 18)} M 2 58 H 148 M 30 66 H 120`} stroke={dark ? paint.gold : paint.goldLight} strokeWidth={1.6} fill="none" strokeLinecap="round" opacity={0.2} />
      </Svg>
      <View style={[styles.tileLine, dark && { borderColor: paint.gold }]} />
      <View style={[styles.tileIcon, big && { width: 64, height: 64 }, tight && { width: 44, height: 44 }]}>{icon}</View>
      <View style={{ flex: 1 }}>
        <Text style={[styles.tileTitle, big && { fontSize: 22 }, tight && { fontSize: 18, lineHeight: 23 }, dark && { color: colors.ink }]}>{title}</Text>
        <Text style={[styles.tileDesc, dark && { color: colors.sub }]}>{desc}</Text>
      </View>
      <Svg width={18} height={18} viewBox="0 0 20 20">
        <Path d="M 7 3 L 14 10 L 7 17" stroke={dark ? colors.ink : paint.goldLight} strokeWidth={3} fill="none" strokeLinecap="round" strokeLinejoin="round" />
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
      <Text style={styles.liveText}>电脑演示中</Text>
    </View>
  );
}

function PcModes({ compact }: { compact?: boolean }) {
  const levels = [
    { level: 'easy', name: '简单', desc: '电脑经常失手，适合第一次玩', chilis: 1 },
    { level: 'normal', name: '普通', desc: '电脑偶尔失手，会用道具', chilis: 2 },
    { level: 'hard', name: '困难', desc: '电脑几乎每次都打得很准', chilis: 3 },
  ] as const;
  return (
    <View style={[styles.pcBlock, compact && { gap: 6 }]}>
      <Text style={[styles.section, compact && { marginTop: 0 }]}>对战电脑（不需要联网）</Text>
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
          gradient={[paint.paper, paint.paperDeep]}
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

function VersusIcon({ size = 56 }: { size?: number }) {
  return (
    <Svg width={size} height={size} viewBox="-30 -30 60 60">
      <Circle cx={0} cy={0} r={27} fill={paint.paper} stroke={paint.gold} strokeWidth={1.6} />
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
      <Path d="M 4 2 H 20 A 2 2 0 0 1 22 4 V 20 A 2 2 0 0 1 20 22 H 4 A 2 2 0 0 1 2 20 V 4 A 2 2 0 0 1 4 2 Z" fill={paint.paper} stroke={paint.ink} strokeWidth={2} />
      <Circle cx={8} cy={8} r={1.8} fill={paint.cinnabar} />
      <Circle cx={16} cy={16} r={1.8} fill={paint.cinnabar} />
      <Circle cx={12} cy={12} r={1.8} fill={paint.cinnabar} />
    </Svg>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', paddingHorizontal: 16, paddingTop: 40, paddingBottom: 48, gap: 16 },
  tagline: { fontSize: 15, color: colors.onDarkSub, textAlign: 'center', maxWidth: MAX, lineHeight: 22, marginTop: -6 },
  hero: { borderRadius: 6, overflow: 'hidden', borderWidth: 2, borderColor: paint.gold },
  liveTag: {
    position: 'absolute',
    top: 10,
    left: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 4,
    backgroundColor: 'rgba(13, 36, 48, 0.82)',
  },
  liveDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: '#e2674c' },
  liveText: { color: paint.silkLight, fontSize: 12, fontWeight: '700' },
  h2: { fontFamily: FONT, fontSize: 22, fontWeight: '800', color: colors.ink },
  kicker: { fontFamily: FONT, fontSize: 15, fontWeight: '900', color: paint.cinnabar, letterSpacing: 1 },
  body: { fontSize: 15, color: colors.ink, lineHeight: 22 },
  small: { fontSize: 13, color: colors.sub, lineHeight: 19 },
  err: { fontSize: 13, color: colors.red },
  nickRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  nick: { fontFamily: FONT, fontSize: 24, fontWeight: '900', color: colors.ink, flexShrink: 1, flexGrow: 1 },
  dice: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: paint.gold,
    backgroundColor: paint.paperDeep,
  },
  diceText: { fontSize: 14, fontWeight: '700', color: paint.cinnabarDeep },
  stats: { flexDirection: 'row', gap: 10 },
  stat: { flex: 1, backgroundColor: paint.paperDeep, borderRadius: 8, paddingVertical: 12, paddingHorizontal: 8, alignItems: 'center', gap: 2 },
  statValue: { fontFamily: FONT, fontSize: 18, fontWeight: '900', color: colors.ink },
  statLabel: { fontSize: 12, lineHeight: 16, color: colors.sub },
  tile: {
    width: '100%',
    maxWidth: MAX,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    padding: 16,
    borderRadius: 12,
    overflow: 'hidden',
    ...Platform.select({
      web: { boxShadow: '0 8px 24px rgba(4, 20, 45, 0.3)' } as object,
      default: { elevation: 4 },
    }),
  },
  tileBig: { paddingVertical: 22 },
  tileTight: { paddingVertical: 7, gap: 10 },
  iconDisc: { width: 42, height: 42, borderRadius: 21, borderWidth: 1.2, borderColor: paint.gold, backgroundColor: paint.paper, alignItems: 'center', justifyContent: 'center' },
  tileCloud: { position: 'absolute', right: 14, bottom: -14 },
  tileLine: { position: 'absolute', top: 4, left: 4, right: 4, bottom: 4, borderRadius: 8, borderWidth: 1, borderColor: paint.goldLight, opacity: 0.6 },
  tileIcon: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center' },
  tileTitle: { fontFamily: FONT, fontSize: 19, fontWeight: '900', color: paint.silkLight, letterSpacing: 1.5 },
  tileDesc: { fontSize: 13, color: '#f6e7c8', marginTop: 3, lineHeight: 18 },
  pcBlock: { width: '100%', maxWidth: MAX, gap: 10 },
  section: { fontSize: 14, lineHeight: 18, fontWeight: '700', color: colors.onDarkSub, marginTop: 6, marginLeft: 4 },
  footer: { width: '100%', maxWidth: MAX, flexDirection: 'row', gap: 10, marginTop: 4 },
  land: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 24 },
  landLeft: { alignItems: 'center', gap: 8 },
  landMenu: { gap: 8, paddingVertical: 2 },
  miniTile: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 2, paddingVertical: 6, borderRadius: 10, borderWidth: 1, borderColor: paint.gold, backgroundColor: paint.paper },
  landCard: { padding: 12, gap: 8 },
  // Fixed line heights: a serif line is much taller on Android than in a browser, and this menu has to fit.
  landNick: { fontSize: 20, lineHeight: 26 },
  landLinks: { flexDirection: 'row', gap: 8 },
  miniLink: { flex: 1, minHeight: 34, paddingHorizontal: 2, alignItems: 'center', justifyContent: 'center' },
  miniLinkText: { fontSize: 13, fontWeight: '600', color: colors.onDarkSub },
  miniName: { fontFamily: FONT, fontSize: 16, lineHeight: 20, fontWeight: '900', color: colors.ink },
  credit: { fontSize: 12, color: 'rgba(255,255,255,0.45)', marginTop: 8 },
});
