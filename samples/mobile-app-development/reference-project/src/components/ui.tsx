import { Children, useEffect, useState, type ReactNode } from "react";
import { ActivityIndicator, Animated, Easing, Platform, Pressable, StyleSheet, Text, useWindowDimensions, View, type ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { router } from 'expo-router';
import Svg, { Circle, Defs, G, LinearGradient as SvgGradient, Path, Rect, Stop, Text as SvgText } from 'react-native-svg';
import { CookPortrait, TomatoArt } from './art';
import { LOGO_GLYPHS } from './logoGlyphs';
import { paint } from './palette';

export const colors = {
  bg: paint.night,
  ink: paint.ink,
  sub: paint.inkSoft,
  onDark: paint.silkLight,
  onDarkSub: '#c9d5c0',
  red: paint.cinnabar,
  blue: paint.azurite,
  card: paint.paper,
  gold: paint.goldLight,
};

/** True when the screen is wider than tall: the app runs in landscape on phones. */
export function useLandscape() {
  const { width, height } = useWindowDimensions();
  return width > height;
}

/** Song type for titles and the art; running text stays in the system's sans serif, which is easier to read small. */
export const FONT = Platform.select({ web: "'Songti SC', 'Noto Serif SC', 'Noto Serif CJK SC', SimSun, serif", android: 'serif', default: undefined });

const shadow = (y: number, blur: number, alpha: number): ViewStyle =>
  Platform.select({
    web: { boxShadow: `0 ${y}px ${blur}px rgba(4, 20, 45, ${alpha})` } as ViewStyle,
    default: { shadowColor: '#04142d', shadowOpacity: alpha, shadowRadius: blur / 2, shadowOffset: { width: 0, height: y }, elevation: Math.round(y) },
  })!;

// ------------------------------------------------------------------ page backdrop

const FLECKS = Array.from({ length: 46 }, (_, i) => ({ x: (i * 263) % 1000, y: (i * 137) % 620, r: i % 7 === 0 ? 2.6 : 1.3, o: 0.22 + ((i * 7) % 10) / 22 }));

/** Behind every page: dark indigo paper with flecks of gold, and mountains drawn in gold line at the foot. */
export function Backdrop({ children }: { children: ReactNode }) {
  return (
    <View style={styles.backdrop}>
      <LinearGradient colors={['#0b1f2a', '#103545', '#17505c', '#2b7470']} locations={[0, 0.4, 0.78, 1]} style={StyleSheet.absoluteFill} />
      <View style={[StyleSheet.absoluteFill, { overflow: 'hidden' }]} pointerEvents="none">
        <Svg width="100%" height="100%" preserveAspectRatio="xMidYMax slice" viewBox="0 0 1000 1000">
          {FLECKS.map((f, i) => (
            <Path key={i} d={`M ${f.x} ${f.y - f.r * 1.5} L ${f.x + f.r} ${f.y} L ${f.x} ${f.y + f.r} L ${f.x - f.r * 1.2} ${f.y} Z`} fill={paint.goldLight} opacity={f.o} />
          ))}
          <Path d="M 0 1000 V 872 Q 60 800 96 796 Q 130 812 158 866 Q 190 836 214 838 Q 262 880 300 924 Q 420 968 520 940 Q 600 900 640 894 Q 676 830 712 814 Q 752 838 776 884 Q 806 850 836 850 Q 880 890 920 918 L 1000 890 V 1000 Z" fill="#123f4d" stroke={paint.gold} strokeWidth={1.4} strokeOpacity={0.5} />
          <Path d="M 96 796 Q 88 850 60 900 M 98 804 Q 112 860 106 920 M 712 814 Q 700 866 672 910 M 714 822 Q 730 876 724 930 M 214 838 Q 206 880 184 914 M 836 850 Q 830 886 812 920" stroke={paint.gold} strokeWidth={1.1} fill="none" opacity={0.35} strokeLinecap="round" />
          <Path d="M 0 952 Q 120 930 250 950 T 500 948 T 750 951 T 1000 944 V 1000 H 0 Z" fill="#0e3442" stroke={paint.gold} strokeWidth={1.2} strokeOpacity={0.45} />
          <Path d="M 0 974 Q 140 958 280 974 T 560 970 T 820 974 T 1000 968 V 1000 H 0 Z" fill="#0b2935" stroke={paint.gold} strokeWidth={1} strokeOpacity={0.35} />
        </Svg>
      </View>
      {children}
    </View>
  );
}

// ------------------------------------------------------------------ logo

export function Logo({ width = 360 }: { width?: number }) {
  const h = width * 0.27;
  // The characters shrink and grow a little, as in handwriting. The tomato is the seal at the end.
  const at = [
    { x: 12, y: 72, s: 0.62 },
    { x: 67, y: 74, s: 0.62 },
    { x: 124, y: 77, s: 0.74 },
    { x: 184, y: 77, s: 0.74 },
    { x: 252, y: 73, s: 0.6 },
    { x: 304, y: 75, s: 0.64 },
  ];
  return (
    <Svg width={width} height={h} viewBox="0 0 400 108" accessibilityLabel="云岛番茄大战">
      <Defs>
        <SvgGradient id="logo-fill" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#fff6da" />
          <Stop offset="1" stopColor={paint.goldLight} />
        </SvgGradient>
      </Defs>
      {at.map((a, i) => (
        <G key={i} transform={`translate(${a.x} ${a.y}) scale(${a.s})`}>
          <Path d={LOGO_GLYPHS[i]} fill="#04121a" opacity={0.55} transform="translate(3 4)" />
          <Path d={LOGO_GLYPHS[i]} fill={i === 2 || i === 3 ? '#e4573c' : 'url(#logo-fill)'} />
        </G>
      ))}
      <Rect x={370} y={50} width={23} height={27} rx={3} fill={paint.cinnabar} />
      <Rect x={372} y={52} width={19} height={23} rx={2} fill="none" stroke={paint.silkLight} strokeWidth={0.9} />
      <Path transform="translate(-5 0)" d="M 386.5 58 C 391 56.4 394 59.4 393.6 63.6 C 393.2 68 390 70.6 386.5 70.6 C 383 70.6 379.8 68 379.4 63.6 C 379 59.4 382 56.4 386.5 58 Z M 383 57 L 386.5 58.6 L 390 57 M 386.5 58.6 V 54.6" fill="none" stroke={paint.silkLight} strokeWidth={1.4} strokeLinecap="round" />
      <Path d="M 34 97 H 114 M 282 97 H 362" stroke={paint.gold} strokeWidth={1} />
      <Path d="M 118 97 l 4 -3 l 4 3 l -4 3 Z M 270 97 l 4 -3 l 4 3 l -4 3 Z" fill={paint.gold} />
      <SvgText fontFamily={FONT} x={198} y={101} fontSize={11.5} fontWeight="700" textAnchor="middle" fill={paint.goldLight} letterSpacing={0.6}>
        Kiro × AWS Amplify
      </SvgText>
    </Svg>
  );
}

// ------------------------------------------------------------------ chef avatar

export function ChefAvatar({ size = 56, side = 1 }: { size?: number; side?: 1 | 2 }) {
  return (
    <Svg width={size} height={size} viewBox="-30 -30 60 60">
      <Circle cx={0} cy={0} r={28.6} fill={side === 1 ? paint.cinnabar : paint.azurite} stroke={paint.gold} strokeWidth={1.8} />
      <CookPortrait side={side} />
    </Svg>
  );
}

// ------------------------------------------------------------------ buttons and cards

type ButtonKind = 'primary' | 'secondary' | 'ghost' | 'glass';

export function Button({
  title,
  onPress,
  kind = 'primary',
  disabled,
  busy,
  style,
  icon,
}: {
  title: string;
  onPress: () => void;
  kind?: ButtonKind;
  disabled?: boolean;
  busy?: boolean;
  style?: ViewStyle;
  icon?: ReactNode;
}) {
  const off = disabled || busy;
  const text = kind === 'primary' || kind === 'glass' ? paint.silkLight : kind === 'ghost' ? colors.onDarkSub : colors.ink;
  const body = busy ? (
    <ActivityIndicator color={text} />
  ) : (
    <View style={styles.btnRow}>
      {icon}
      <Text numberOfLines={1} style={[styles.btnText, { color: text }, kind === 'ghost' && styles.ghostText]}>{title}</Text>
    </View>
  );
  return (
    <Pressable
      onPress={onPress}
      disabled={off}
      style={({ pressed }) => [
        styles.btn,
        kind === 'primary' && [styles.primary, shadow(6, 16, 0.35)],
        kind === 'secondary' && [styles.secondary, shadow(4, 12, 0.18)],
        kind === 'glass' && styles.glass,
        kind === 'ghost' && styles.ghost,
        off && { opacity: 0.55 },
        pressed && { transform: [{ scale: 0.97 }, { translateY: 2 }] },
        Platform.OS === 'web' && ({ cursor: off ? 'default' : 'pointer' } as ViewStyle),
        style,
      ]}
    >
      {kind === 'primary' && (
        <LinearGradient colors={['#d4513a', paint.cinnabar, '#a83020']} locations={[0, 0.5, 1]} style={[StyleSheet.absoluteFill, { borderRadius: 10 }]} />
      )}
      {kind === 'primary' && <View style={styles.primaryLine} />}
      {body}
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  return (
    <View style={[styles.card, shadow(6, 18, 0.22), style]}>
      <View style={styles.cardLine} pointerEvents="none" />
      {children}
    </View>
  );
}

/** Back button and a title, for game pages. */
export function TopBar({ title, subtitle, onBack }: { title: string; subtitle?: string; onBack?: () => void }) {
  return (
    <View style={styles.topBar}>
      <Pressable
        onPress={onBack ?? (() => (router.canGoBack() ? router.back() : router.replace('/')))}
        style={({ pressed }) => [styles.back, pressed && { transform: [{ scale: 0.92 }] }]}
        accessibilityLabel="返回"
      >
        <Svg width={20} height={20} viewBox="0 0 20 20">
          <Path d="M 13 3 L 6 10 L 13 17" stroke="#ffffff" strokeWidth={2.8} fill="none" strokeLinecap="round" strokeLinejoin="round" />
        </Svg>
      </Pressable>
      <View style={{ flex: 1 }}>
        <Text style={styles.topTitle}>{title}</Text>
        {subtitle && <Text style={styles.topSub}>{subtitle}</Text>}
      </View>
    </View>
  );
}

/** A soft pulsing ring, used while waiting for an opponent. */
export function Pulse({ size = 160, children }: { size?: number; children: ReactNode }) {
  const v = useState(() => new Animated.Value(0))[0];
  useEffect(() => {
    const loop = Animated.loop(Animated.timing(v, { toValue: 1, duration: 1800, easing: Easing.out(Easing.quad), useNativeDriver: Platform.OS !== 'web' }));
    loop.start();
    return () => loop.stop();
  }, [v]);
  const ring = (delay: number) => {
    const p = Animated.modulo(Animated.add(v, delay), 1);
    return (
      <Animated.View
        style={[
          styles.ring,
          { width: size, height: size, borderRadius: size / 2 },
          { opacity: p.interpolate({ inputRange: [0, 1], outputRange: [0.6, 0] }), transform: [{ scale: p.interpolate({ inputRange: [0, 1], outputRange: [0.5, 1.2] }) }] },
        ]}
      />
    );
  };
  return (
    <View style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}>
      {ring(0)}
      {ring(0.5)}
      {children}
    </View>
  );
}

/** The end-of-match card that pops over the arena, with confetti for a win. */
export function ResultOverlay({
  win,
  title,
  detail,
  children,
}: {
  win: boolean;
  title: string;
  detail?: string | null;
  children?: ReactNode;
}) {
  const { height } = useWindowDimensions();
  const row = height < 520; // landscape phones: icon on the left, text and buttons on the right
  const pop = useState(() => new Animated.Value(0))[0];
  const fall = useState(() => new Animated.Value(0))[0];
  useEffect(() => {
    const native = Platform.OS !== 'web';
    Animated.spring(pop, { toValue: 1, friction: 6, tension: 80, useNativeDriver: native }).start();
    Animated.timing(fall, { toValue: 1, duration: 2600, easing: Easing.linear, useNativeDriver: native }).start();
  }, [pop, fall]);
  const confetti = win
    ? Array.from({ length: 26 }, (_, i) => {
        const x = ((i * 37) % 100) - 50;
        const drift = ((i * 53) % 40) - 20;
        const c = [paint.cinnabar, paint.goldLight, '#5b9fc4', paint.malachiteLight, paint.gold][i % 5];
        return (
          <Animated.View
            key={i}
            style={[
              styles.confetti,
              {
                left: `${50 + x}%`,
                backgroundColor: c,
                width: i % 3 ? 8 : 6,
                height: i % 3 ? 14 : 6,
                borderRadius: i % 3 ? 2 : 3,
                opacity: fall.interpolate({ inputRange: [0, 0.8, 1], outputRange: [1, 1, 0] }),
                transform: [
                  { translateY: fall.interpolate({ inputRange: [0, 1], outputRange: [-40 - (i % 7) * 20, 420 + (i % 5) * 40] }) },
                  { translateX: fall.interpolate({ inputRange: [0, 1], outputRange: [0, drift * 3] }) },
                  { rotate: fall.interpolate({ inputRange: [0, 1], outputRange: ['0deg', `${(i % 2 ? 1 : -1) * (360 + i * 40)}deg`] }) },
                ],
              },
            ]}
          />
        );
      })
    : null;
  return (
    <View style={styles.overlay} pointerEvents="box-none">
      <View style={styles.overlayDim} />
      {confetti}
      <Animated.View
        style={[
          styles.resultCard,
          row && styles.resultRow,
          shadow(16, 40, 0.4),
          { opacity: pop, transform: [{ scale: pop.interpolate({ inputRange: [0, 1], outputRange: [0.7, 1] }) }] },
        ]}
      >
        <Svg width={96} height={96} viewBox="-50 -50 100 100">
          {win ? (
            <G>
              <Circle cx={0} cy={0} r={45} fill={paint.paperDeep} stroke={paint.gold} strokeWidth={1.6} />
              <Path d="M -24 -30 L 24 -30 L 20 2 Q 0 20 -20 2 Z" fill={paint.gold} stroke={paint.ochreDeep} strokeWidth={3} />
              <Path d="M -24 -24 Q -40 -22 -34 -6 Q -30 4 -18 2" stroke={paint.ochreDeep} strokeWidth={4} fill="none" />
              <Path d="M 24 -24 Q 40 -22 34 -6 Q 30 4 18 2" stroke={paint.ochreDeep} strokeWidth={4} fill="none" />
              <Rect x={-5} y={10} width={10} height={14} fill={paint.cinnabar} />
              <Rect x={-18} y={24} width={36} height={8} rx={3} fill={paint.cinnabar} />
              <Path d="M -10 -22 L -4 -22 L -6 -4 Z" fill="#ffffff" opacity={0.6} />
            </G>
          ) : (
            <G>
              <Circle cx={0} cy={0} r={45} fill={paint.paperDeep} stroke={paint.azurite} strokeWidth={1.6} />
              <G transform="scale(2.4) translate(0 2)">
                <TomatoArt />
              </G>
              <Path d="M -14 22 Q 0 14 14 22" stroke="#7a2a20" strokeWidth={3} fill="none" strokeLinecap="round" />
            </G>
          )}
        </Svg>
        <View style={row ? { flex: 1, gap: 6 } : { alignSelf: 'stretch', alignItems: 'center', gap: 8 }}>
          <Text style={[styles.resultTitle, { color: win ? paint.cinnabar : colors.ink }, row && { textAlign: 'left', fontSize: 26 }]}>{title}</Text>
          {detail ? <Text style={[styles.resultDetail, row && { textAlign: 'left' }]}>{detail}</Text> : null}
          <View style={[{ alignSelf: 'stretch', gap: 10, marginTop: 6 }, row && { flexDirection: 'row' }]}>
            {row ? Children.map(children, (c) => <View style={{ flex: 1 }}>{c}</View>) : children}
          </View>
        </View>
      </Animated.View>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: colors.bg },
  card: {
    width: '100%',
    maxWidth: 560,
    backgroundColor: colors.card,
    borderRadius: 12,
    padding: 20,
    gap: 14,
  },
  cardLine: { position: 'absolute', top: 5, left: 5, right: 5, bottom: 5, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(179, 130, 40, 0.55)' },
  btn: {
    borderRadius: 10,
    paddingVertical: 15,
    paddingHorizontal: 14,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 54,
    overflow: 'hidden',
  },
  btnRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  primary: { backgroundColor: colors.red },
  primaryLine: { position: 'absolute', top: 4, left: 4, right: 4, bottom: 4, borderRadius: 7, borderWidth: 1, borderColor: paint.goldLight, opacity: 0.75 },
  secondary: { backgroundColor: paint.paperDeep, borderWidth: 1, borderColor: paint.gold },
  glass: { backgroundColor: 'rgba(13, 36, 48, 0.6)', borderWidth: 1, borderColor: 'rgba(243, 216, 143, 0.5)' },
  ghost: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10 },
  btnText: { fontFamily: FONT, fontSize: 18, fontWeight: '900', letterSpacing: 1 },
  ghostText: { fontSize: 15, fontWeight: '600', letterSpacing: 1 },
  topBar: { width: '100%', maxWidth: 900, flexDirection: 'row', alignItems: 'center', gap: 12 },
  back: {
    width: 42,
    height: 42,
    borderRadius: 21,
    backgroundColor: 'rgba(13, 36, 48, 0.6)',
    borderWidth: 1,
    borderColor: 'rgba(243, 216, 143, 0.6)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  topTitle: { fontFamily: FONT, fontSize: 21, fontWeight: '900', color: paint.silkLight, letterSpacing: 1 },
  topSub: { fontSize: 13, color: colors.onDarkSub, marginTop: 2 },
  ring: { position: 'absolute', borderWidth: 3, borderColor: paint.goldLight },
  overlay: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0, alignItems: 'center', justifyContent: 'center', padding: 20, zIndex: 10 },
  overlayDim: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(8, 24, 32, 0.6)' },
  confetti: { position: 'absolute', top: 0 },
  resultCard: {
    width: '100%',
    maxWidth: 380,
    backgroundColor: paint.paper,
    borderWidth: 1.5,
    borderColor: paint.gold,
    borderRadius: 14,
    padding: 24,
    alignItems: 'center',
    gap: 8,
  },
  resultRow: { flexDirection: 'row', maxWidth: 620, alignItems: 'center', gap: 22, padding: 22 },
  resultTitle: { fontFamily: FONT, fontSize: 30, fontWeight: '900', textAlign: 'center' },
  resultDetail: { fontSize: 15, color: colors.sub, textAlign: 'center', lineHeight: 22 },
});
