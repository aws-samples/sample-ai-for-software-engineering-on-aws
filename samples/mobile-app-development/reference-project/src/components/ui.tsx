import { Children, useEffect, useState, type ReactNode } from "react";
import { ActivityIndicator, Animated, Easing, Platform, Pressable, StyleSheet, Text, useWindowDimensions, View, type ViewStyle } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { router } from 'expo-router';
import Svg, { Circle, Defs, Ellipse, G, LinearGradient as SvgGradient, Path, Rect, Stop, Text as SvgText } from 'react-native-svg';
import { TomatoArt } from './art';

export const colors = {
  bg: '#0d2b4d',
  ink: '#1d2b3a',
  sub: '#5b6b7b',
  onDark: '#ffffff',
  onDarkSub: '#bcd6ee',
  red: '#e4473a',
  blue: '#2f7de1',
  card: '#ffffff',
  gold: '#ffd43b',
};

/** True when the screen is wider than tall: the app runs in landscape on phones. */
export function useLandscape() {
  const { width, height } = useWindowDimensions();
  return width > height;
}

export const FONT = Platform.OS === 'web' ? "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Helvetica Neue', Arial, sans-serif" : undefined;

const shadow = (y: number, blur: number, alpha: number): ViewStyle =>
  Platform.select({
    web: { boxShadow: `0 ${y}px ${blur}px rgba(4, 20, 45, ${alpha})` } as ViewStyle,
    default: { shadowColor: '#04142d', shadowOpacity: alpha, shadowRadius: blur / 2, shadowOffset: { width: 0, height: y }, elevation: Math.round(y) },
  })!;

// ------------------------------------------------------------------ page backdrop

/** The evening sky behind every page: deep blue at the top, warmer at the horizon, with a strip of sea. */
export function Backdrop({ children }: { children: ReactNode }) {
  return (
    <View style={styles.backdrop}>
      <LinearGradient colors={['#0a1f3d', '#14427a', '#2f7cc4', '#7fc2ec']} locations={[0, 0.35, 0.75, 1]} style={StyleSheet.absoluteFill} />
      <View style={[StyleSheet.absoluteFill, { overflow: 'hidden' }]} pointerEvents="none">
        <Svg width="100%" height="100%" preserveAspectRatio="xMidYMax slice" viewBox="0 0 1000 1000">
          {/* stars in the dark part of the sky */}
          {Array.from({ length: 40 }, (_, i) => (
            <Circle key={i} cx={(i * 263) % 1000} cy={(i * 137) % 340} r={i % 5 === 0 ? 2.2 : 1.3} fill="#ffffff" opacity={0.25 + ((i * 7) % 10) / 25} />
          ))}
          <Path d="M 0 930 Q 120 905 250 925 T 500 922 T 750 925 T 1000 918 L 1000 1000 L 0 1000 Z" fill="#1e6fae" opacity={0.55} />
          <Path d="M 0 955 Q 140 935 280 955 T 560 950 T 820 955 T 1000 948 L 1000 1000 L 0 1000 Z" fill="#124f86" opacity={0.75} />
        </Svg>
      </View>
      {children}
    </View>
  );
}

// ------------------------------------------------------------------ logo

export function Logo({ width = 360 }: { width?: number }) {
  const h = width * 0.27;
  return (
    <Svg width={width} height={h} viewBox="0 0 400 108">
      <Defs>
        <SvgGradient id="logo-fill" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#ffb199" />
          <Stop offset="0.45" stopColor="#ff5a3c" />
          <Stop offset="1" stopColor="#c8261a" />
        </SvgGradient>
      </Defs>
      <G transform="translate(30 50) rotate(-14) scale(1.55)">
        <TomatoArt />
      </G>
      <G transform="translate(222 0)">
        <SvgText fontFamily={FONT} x={4} y={74} fontSize={54} fontWeight="900" textAnchor="middle" fill="#7a1c12" opacity={0.55}>
          云岛番茄大战
        </SvgText>
        <SvgText fontFamily={FONT} x={0} y={68} fontSize={54} fontWeight="900" textAnchor="middle" stroke="#ffffff" strokeWidth={10} strokeLinejoin="round" fill="#ffffff">
          云岛番茄大战
        </SvgText>
        <SvgText fontFamily={FONT} x={0} y={68} fontSize={54} fontWeight="900" textAnchor="middle" fill="url(#logo-fill)">
          云岛番茄大战
        </SvgText>
      </G>
      <Rect x={112} y={83} width={220} height={22} rx={11} fill="#ffd43b" />
      <SvgText fontFamily={FONT} x={222} y={99} fontSize={12} fontWeight="800" textAnchor="middle" fill="#5c3b00">
        Kiro × AWS Amplify
      </SvgText>
    </Svg>
  );
}

// ------------------------------------------------------------------ chef avatar

export function ChefAvatar({ size = 56, color = colors.red }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="-30 -30 60 60">
      <Circle cx={0} cy={0} r={29} fill={color} />
      <Circle cx={0} cy={0} r={29} fill="#ffffff" opacity={0.12} />
      <Circle cx={0} cy={7} r={15} fill="#ffd8b5" />
      <Circle cx={-8} cy={-11} r={9} fill="#ffffff" />
      <Circle cx={8} cy={-11} r={9} fill="#ffffff" />
      <Circle cx={0} cy={-16} r={10} fill="#ffffff" />
      <Rect x={-12} y={-6} width={24} height={6} rx={2} fill="#ffffff" />
      <Ellipse cx={-5} cy={6} rx={2} ry={2.6} fill="#2b1d14" />
      <Ellipse cx={5} cy={6} rx={2} ry={2.6} fill="#2b1d14" />
      <Circle cx={-9} cy={12} r={2.6} fill="#ff9e9e" opacity={0.6} />
      <Circle cx={9} cy={12} r={2.6} fill="#ff9e9e" opacity={0.6} />
      <Path d="M -4 14 Q 0 18 4 14" stroke="#7a2a20" strokeWidth={1.8} fill="none" strokeLinecap="round" />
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
  const text = kind === 'primary' || kind === 'glass' ? '#ffffff' : kind === 'ghost' ? colors.onDarkSub : colors.ink;
  const body = busy ? (
    <ActivityIndicator color={text} />
  ) : (
    <View style={styles.btnRow}>
      {icon}
      <Text style={[styles.btnText, { color: text }, kind === 'ghost' && styles.ghostText]}>{title}</Text>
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
        <LinearGradient colors={['#ff7a5c', '#e4473a', '#c22f23']} locations={[0, 0.55, 1]} style={[StyleSheet.absoluteFill, { borderRadius: 18 }]} />
      )}
      {kind === 'primary' && <View style={styles.primaryShine} />}
      {body}
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  return <View style={[styles.card, shadow(10, 30, 0.28), style]}>{children}</View>;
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
        const c = ['#ff6b6b', '#ffd43b', '#4dabf7', '#69db7c', '#ff922b'][i % 5];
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
              <Circle cx={0} cy={0} r={46} fill="#fff3bf" />
              <Path d="M -24 -30 L 24 -30 L 20 2 Q 0 20 -20 2 Z" fill="#fcc419" stroke="#e67700" strokeWidth={3} />
              <Path d="M -24 -24 Q -40 -22 -34 -6 Q -30 4 -18 2" stroke="#e67700" strokeWidth={4} fill="none" />
              <Path d="M 24 -24 Q 40 -22 34 -6 Q 30 4 18 2" stroke="#e67700" strokeWidth={4} fill="none" />
              <Rect x={-5} y={10} width={10} height={14} fill="#e67700" />
              <Rect x={-18} y={24} width={36} height={8} rx={3} fill="#e67700" />
              <Path d="M -10 -22 L -4 -22 L -6 -4 Z" fill="#ffffff" opacity={0.6} />
            </G>
          ) : (
            <G>
              <Circle cx={0} cy={0} r={46} fill="#e7f1fb" />
              <G transform="scale(2.4) translate(0 2)">
                <TomatoArt />
              </G>
              <Path d="M -14 22 Q 0 14 14 22" stroke="#7a2a20" strokeWidth={3} fill="none" strokeLinecap="round" />
            </G>
          )}
        </Svg>
        <View style={row ? { flex: 1, gap: 6 } : { alignSelf: 'stretch', alignItems: 'center', gap: 8 }}>
          <Text style={[styles.resultTitle, { color: win ? '#e8590c' : colors.ink }, row && { textAlign: 'left', fontSize: 26 }]}>{title}</Text>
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
    borderRadius: 24,
    padding: 20,
    gap: 14,
  },
  btn: {
    borderRadius: 18,
    paddingVertical: 15,
    paddingHorizontal: 20,
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 54,
    overflow: 'hidden',
  },
  btnRow: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  primary: { backgroundColor: colors.red, borderBottomWidth: 4, borderBottomColor: '#9e2219' },
  primaryShine: { position: 'absolute', top: 3, left: 14, right: 14, height: 14, borderRadius: 8, backgroundColor: '#ffffff', opacity: 0.22 },
  secondary: { backgroundColor: '#ffffff' },
  glass: { backgroundColor: 'rgba(255,255,255,0.14)', borderWidth: 1, borderColor: 'rgba(255,255,255,0.25)' },
  ghost: { backgroundColor: 'transparent', minHeight: 44, paddingVertical: 10 },
  btnText: { fontSize: 17, fontWeight: '800', letterSpacing: 0.5 },
  ghostText: { fontSize: 15, fontWeight: '600' },
  topBar: { width: '100%', maxWidth: 900, flexDirection: 'row', alignItems: 'center', gap: 12 },
  back: {
    width: 42,
    height: 42,
    borderRadius: 21,
    backgroundColor: 'rgba(255,255,255,0.16)',
    borderWidth: 1,
    borderColor: 'rgba(255,255,255,0.25)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  topTitle: { fontSize: 20, fontWeight: '800', color: '#ffffff' },
  topSub: { fontSize: 13, color: colors.onDarkSub, marginTop: 2 },
  ring: { position: 'absolute', borderWidth: 3, borderColor: '#ffd43b' },
  overlay: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0, alignItems: 'center', justifyContent: 'center', padding: 20, zIndex: 10 },
  overlayDim: { position: "absolute", top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(5, 18, 38, 0.55)' },
  confetti: { position: 'absolute', top: 0 },
  resultCard: {
    width: '100%',
    maxWidth: 380,
    backgroundColor: '#ffffff',
    borderRadius: 28,
    padding: 24,
    alignItems: 'center',
    gap: 8,
  },
  resultRow: { flexDirection: 'row', maxWidth: 620, alignItems: 'center', gap: 22, padding: 22 },
  resultTitle: { fontSize: 30, fontWeight: '900', textAlign: 'center' },
  resultDetail: { fontSize: 15, color: colors.sub, textAlign: 'center', lineHeight: 22 },
});
