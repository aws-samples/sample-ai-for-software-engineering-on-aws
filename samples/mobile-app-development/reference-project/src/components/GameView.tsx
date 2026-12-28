import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Platform, Pressable, StyleSheet, Text, useWindowDimensions, View, type GestureResponderEvent, type LayoutChangeEvent } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Arena, SIDE_COLOR, type Effect, type EffectKind, type FloatText, type FlyingProjectile, type Reaction } from './Arena';
import { ItemIcon } from './art';
import { paint } from './palette';
import { FONT } from './ui';
import { haptics } from '../lib/haptics';
import { ITEM_INFO, SPECIAL_ITEMS, type Inventory, type ItemId } from '../shared/items';
import {
  clampAngle,
  CLOUD,
  ISLANDS,
  MAX_ANGLE,

  MIN_ANGLE,
  PATH_RATE,
  PLAYER_POS,
  TURN_SECONDS,
  WORLD,
  type Point,
  type Side,
} from '../shared/physics';
import type { ThrowOutcome } from '../shared/types';

export interface PlayingThrow {
  key: string;
  side: Side;
  item: ItemId;
  paths: Point[][];
  outcome: ThrowOutcome;
  /** Damage actually taken by each side (after shields). */
  damage: Record<Side, number>;
  /** Damage the lid absorbed, per side. */
  blocked?: Record<Side, number>;
  /** The cloud height this throw met (it changes every turn). */
  cloudHeight?: number;
}

export interface GameViewProps {
  mySide: Side | null;
  names: Record<Side, string>;
  hp: Record<Side, number>;
  shield?: Record<Side, boolean>;
  items?: Record<Side, Inventory>;
  wind: number;
  cloudHeight: number;
  activeSide: Side | null;
  canThrow: boolean;
  deadline: number | null;
  playing: PlayingThrow | null;
  onPlayed?: (key: string) => void;
  /** Provide to make this a playable view with an item bar. */
  onThrow?: (angle: number, power: number, item: ItemId) => void;
  banner?: string | null;
  maxWidth?: number;
  /** false: no player panels, wind gauge or caption line (the home page's demo scene). */
  hud?: boolean;
  /** 'landscape': the arena fills the screen height, items on the left, status on the right. */
  layout?: 'stack' | 'landscape';
  /** Landscape only: page title and subtitle in the right column, and a back button. */
  title?: string;
  subtitle?: string;
  onBack?: () => void;
  /** Landscape only: extra controls at the bottom of the right column. */
  footer?: ReactNode;
}

const OUTCOME_TEXT: Record<ThrowOutcome, string> = {
  direct: '正中！',
  splash: '溅到了',
  miss: '落空',
  cloud: '撞上云柱',
  sea: '掉进海里',
  timeout: '超时，跳过这一回合',
};

const EPOCH = Date.now();
const clock = () => (Date.now() - EPOCH) / 1000;

interface Flight {
  key: string;
  throw: PlayingThrow;
  start: number;
  landed: boolean[];
  resolvedAt: number | null;
}

/** Everything the arena needs for one frame. Built by the frame loop, rendered from state. */
interface Scene {
  t: number;
  flying: boolean;
  projectiles: FlyingProjectile[];
  effects: Effect[];
  floats: FloatText[];
  reactions: Partial<Record<Side, Reaction>>;
  shake: { t0: number; amp: number } | null;
  caption: string | null;
  lagHp: Record<Side, number>;
  remaining: number | null;
  cloud: number;
}

/** Mutable animation state, touched only by the frame loop and event handlers. */
interface Engine {
  flight: Flight | null;
  lastKey: string | null;
  effects: Effect[];
  floats: FloatText[];
  reactions: Partial<Record<Side, Reaction>>;
  shake: { t0: number; amp: number } | null;
  caption: string | null;
  lagHp: Record<Side, number>;
  cloud: number;
  nextId: number;
}

function newEngine(hp: Record<Side, number>, cloud: number): Engine {
  return { flight: null, lastKey: null, effects: [], floats: [], reactions: {}, shake: null, caption: null, lagHp: { ...hp }, cloud, nextId: 1 };
}

function impactKind(end: Point, item: ItemId, cloudHeight: number): { kind: EffectKind | null; decal: boolean } {
  const [x, y] = end;
  if (x < -20 || x > WORLD.width + 20) return { kind: null, decal: false };
  if (y <= 1) return { kind: 'water', decal: false };
  if (item !== 'chili' && x >= CLOUD.x1 - 2 && x <= CLOUD.x2 + 2 && y <= cloudHeight + 2) return { kind: 'puff', decal: false };
  const onIsland = ([1, 2] as Side[]).some((s) => Math.abs(y - ISLANDS[s].top) < 1 && x >= ISLANDS[s].x1 && x <= ISLANDS[s].x2);
  return { kind: item === 'melon' ? 'boom' : 'splat', decal: onIsland };
}

function startFlight(e: Engine, th: PlayingThrow, now: number) {
  const paths = th.paths.filter((x) => x.length > 0);
  e.lastKey = th.key;
  e.flight = { key: th.key, throw: { ...th, paths }, start: now, landed: paths.map(() => false), resolvedAt: null };
  e.caption = null;
  if (th.outcome !== 'timeout') e.reactions[th.side] = { kind: 'throw', t0: now };
}

function spawnImpact(e: Engine, f: Flight, end: Point, cloudHeight: number, now: number) {
  const { kind, decal } = impactKind(end, f.throw.item, cloudHeight);
  if (!kind) return;
  e.effects.push({ id: e.nextId++, kind, x: end[0], y: end[1], t0: now, item: f.throw.item, decal });
  const amp = kind === 'boom' ? 14 : kind === 'splat' ? 6 : 3;
  const prev = e.shake && now - e.shake.t0 < 0.3 ? e.shake.amp : 0;
  e.shake = { t0: now, amp: Math.max(amp, prev) };
}

function resolveFlight(e: Engine, f: Flight, mySide: Side | null, now: number) {
  f.resolvedAt = now;
  const th = f.throw;
  const target: Side = th.side === 1 ? 2 : 1;
  if (th.outcome !== 'timeout') {
    const hurt = mySide ? th.damage[mySide] : 0;
    const dealt = mySide ? th.damage[mySide === 1 ? 2 : 1] : 0;
    if (hurt > 0) haptics.hurt();
    else if (dealt > 0) haptics.hit();
    else haptics.miss();
  }
  for (const s of [1, 2] as Side[]) {
    const head = WORLD.height - PLAYER_POS[s].y - 110;
    if (th.damage[s] > 0) {
      e.reactions[s] = { kind: 'hurt', t0: now };
      e.floats.push({ id: e.nextId++, x: PLAYER_POS[s].x, y: head, text: `-${th.damage[s]}`, color: SIDE_COLOR[s], size: 44, t0: now });
    }
    const b = th.blocked?.[s] ?? 0;
    if (b > 0) e.floats.push({ id: e.nextId++, x: PLAYER_POS[s].x, y: head + 36, text: `锅盖挡下 ${b}`, color: paint.ink, size: 22, t0: now + 0.15 });
  }
  if (th.damage[target] > 0 && th.damage[th.side] === 0) e.reactions[th.side] = { kind: 'happy', t0: now };
  const prefix = th.item === 'tomato' || th.outcome === 'timeout' ? '' : `${ITEM_INFO[th.item].name}：`;
  e.caption = prefix + OUTCOME_TEXT[th.outcome];
  if (th.outcome === 'direct') {
    e.floats.push({ id: e.nextId++, x: WORLD.width / 2, y: 190, text: th.item === 'melon' ? '轰！' : '正中！', color: paint.cinnabar, size: 64, t0: now });
  }
}

/** Advances the engine to `now` and returns what to draw. */
function advance(e: Engine, p: GameViewProps, now: number, dt: number): { scene: Scene; played: string | null } {
  let played: string | null = null;
  if (p.playing && p.playing.key !== e.lastKey) startFlight(e, p.playing, now);
  const f = e.flight;
  const projectiles: FlyingProjectile[] = [];
  if (f) {
    const el = now - f.start;
    f.throw.paths.forEach((path, i) => {
      if (!f.landed[i] && el * PATH_RATE >= path.length - 1) {
        f.landed[i] = true;
        spawnImpact(e, f, path[path.length - 1], f.throw.cloudHeight ?? p.cloudHeight, now);
      }
    });
    if (f.resolvedAt == null && f.landed.every(Boolean)) resolveFlight(e, f, p.mySide, now);
    if (f.resolvedAt != null && now - f.resolvedAt > 1.4) {
      e.flight = null;
      e.caption = null;
      played = f.key;
    }
    f.throw.paths.forEach((path, i) => {
      if (f.landed[i] || path.length < 2) return;
      const pos = Math.min(path.length - 1.001, Math.max(0, el * PATH_RATE));
      const i0 = Math.floor(pos);
      const k = pos - i0;
      const a = path[i0];
      const b = path[i0 + 1];
      const trail: Point[] = [];
      for (let j = Math.max(0, i0 - 7); j <= i0; j++) trail.push(path[j]);
      projectiles.push({
        item: f.throw.item,
        x: a[0] + (b[0] - a[0]) * k,
        y: a[1] + (b[1] - a[1]) * k,
        vx: (b[0] - a[0]) * PATH_RATE,
        vy: (b[1] - a[1]) * PATH_RATE,
        trail,
      });
    });
  }
  // HP bars: the light trailing bar drains towards the real value.
  for (const s of [1, 2] as Side[]) {
    const lag = e.lagHp[s];
    e.lagHp[s] = lag > p.hp[s] ? Math.max(p.hp[s], lag - dt * 45) : p.hp[s];
  }
  // The cloud pillar grows or shrinks smoothly to a new turn's height; a
  // throw in flight always sees the height it was thrown against.
  const cloudTarget = e.flight?.throw.cloudHeight ?? p.cloudHeight;
  const gap = cloudTarget - e.cloud;
  e.cloud = Math.abs(gap) < 0.5 ? cloudTarget : e.cloud + gap * Math.min(1, dt * 4);
  e.effects = e.effects.filter((x) => now - x.t0 < 3.4);
  e.floats = e.floats.filter((x) => now - x.t0 < 1.7);
  const remaining = p.deadline ? Math.max(0, (p.deadline - Date.now()) / 1000) : null;
  return {
    played,
    scene: {
      t: now,
      flying: !!e.flight,
      projectiles,
      effects: [...e.effects],
      floats: [...e.floats],
      reactions: { ...e.reactions },
      shake: e.shake,
      caption: e.caption,
      lagHp: { ...e.lagHp },
      remaining,
      cloud: e.cloud,
    },
  };
}

const EMPTY_SCENE: Scene = {
  t: 0,
  flying: false,
  projectiles: [],
  effects: [],
  floats: [],
  reactions: {},
  shake: null,
  caption: null,
  lagHp: { 1: 100, 2: 100 },
  remaining: null,
  cloud: 200,
};

export function GameView(p: GameViewProps) {
  const [width, setWidth] = useState(0);
  const [aim, setAim] = useState<{ angle: number; power: number } | null>(null);
  const [chosen, setChosen] = useState<ItemId>('tomato');
  const win = useWindowDimensions();
  const [landBox, setLandBox] = useState<{ width: number; height: number } | null>(null);
  const insets = useSafeAreaInsets();
  const [scene, setScene] = useState<Scene>(() => ({ ...EMPTY_SCENE, lagHp: { ...p.hp }, cloud: p.cloudHeight }));

  // If the chosen item ran out (used, or a new match started), fall back to a tomato.
  const myItems = p.mySide && p.items ? p.items[p.mySide] : null;
  const selected: ItemId = chosen !== 'tomato' && myItems && myItems[chosen] <= 0 ? 'tomato' : chosen;

  // The frame loop is created once; it reads the latest props here.
  const live = useRef({ p });
  useLayoutEffect(() => {
    live.current.p = p;
  });
  const lastTick = useRef(0);

  // ---------------------------------------------------------------- frame loop
  useEffect(() => {
    const engine = newEngine(live.current.p.hp, live.current.p.cloudHeight);
    let raf = 0;
    let lastDraw = 0;
    let lastFrame = clock();
    const frame = () => {
      const now = clock();
      const dt = Math.min(0.1, now - lastFrame);
      lastFrame = now;
      const { scene: next, played } = advance(engine, live.current.p, now, dt);
      // 60 fps while something moves, 30 fps when idle.
      const busy = next.flying || next.effects.length > 0 || next.floats.length > 0;
      if (busy || now - lastDraw > 1 / 30) {
        lastDraw = now;
        setScene(next);
      }
      if (played) live.current.p.onPlayed?.(played);
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, []);

  // ---------------------------------------------------------------- landscape sizes
  // Fit the arena (5:3) to the screen height and keep room for the two side columns.
  // Measure the space the page actually gives us; the window size is only a first guess
  // (on desktop browsers it includes scrollbars and browser chrome).
  const box = landBox ?? { width: win.width, height: win.height };
  const availW = box.width - insets.left - insets.right - 16;
  const availH = box.height - insets.top - insets.bottom - 16;
  const leftW = 72;
  const rightW = Math.max(130, Math.min(240, availW * 0.2));
  const aw = Math.max(200, Math.min(availW - leftW - rightW - 20, (availH * WORLD.width) / WORLD.height, 1200));
  const chip = Math.max(40, Math.min(64, (availH - 52 - 5 * 6) / 6));
  const arenaWidth = p.layout === 'landscape' ? aw : width;

  // ---------------------------------------------------------------- slingshot
  // Pull back from wherever you touch: the direction opposite the drag is the
  // throw direction, the length of the drag is the power.
  const dragFrom = useRef<{ x: number; y: number } | null>(null);
  const canDrag = () => !!p.canThrow && p.mySide != null;
  const onGrant = (e: GestureResponderEvent) => {
    dragFrom.current = { x: e.nativeEvent.pageX, y: e.nativeEvent.pageY };
    lastTick.current = 0;
    setAim({ angle: 45, power: 0 });
  };
  const onMove = (e: GestureResponderEvent) => {
    const from = dragFrom.current;
    if (!from || !p.mySide) return;
    const dx = e.nativeEvent.pageX - from.x;
    const dy = e.nativeEvent.pageY - from.y;
    const towards = p.mySide === 1 ? -dx : dx; // pulling away from the opponent
    const len = Math.sqrt(dx * dx + dy * dy);
    const raw = (Math.atan2(Math.max(dy, 0), Math.max(towards, 1)) * 180) / Math.PI; // pulling down throws up
    const angle = clampAngle(raw);
    // A full-power pull is about half the arena wide, so a casual thumb pull is ~60%.
    const power = Math.min(1, len / Math.max(160, arenaWidth * 0.55));
    const stepNo = Math.floor(power * 10);
    if (stepNo !== lastTick.current) {
      lastTick.current = stepNo;
      haptics.charge(power);
    }
    setAim({ angle, power });
  };
  const onRelease = () => {
    dragFrom.current = null;
    if (aim && aim.power > 0.05 && p.canThrow) {
      haptics.release();
      p.onThrow?.(aim.angle, aim.power, selected);
      setChosen('tomato');
    }
    setAim(null);
  };
  const onCancel = () => {
    dragFrom.current = null;
    setAim(null);
  };

  const onLayout = (e: LayoutChangeEvent) => {
    setWidth(Math.min(e.nativeEvent.layout.width, p.maxWidth ?? 9999));
  };

  // ---------------------------------------------------------------- view
  const timerFraction = scene.remaining != null && p.activeSide && !scene.flying ? scene.remaining / TURN_SECONDS : null;
  const timerSeconds = scene.remaining != null && timerFraction != null ? Math.ceil(scene.remaining) : null;
  const aimView = aim && p.mySide ? { side: p.mySide, angle: aim.angle, power: aim.power, item: selected } : null;
  const heldItem = p.activeSide && p.activeSide === p.mySide ? selected : 'tomato';
  const showBar = !!p.onThrow && p.mySide != null;

  let hudText: string = scene.caption ?? p.banner ?? ' ';
  if (aim) hudText = `角度 ${Math.round(aim.angle)}°（${MIN_ANGLE}~${MAX_ANGLE}）    力度 ${Math.round(aim.power * 100)}%`;

  const arenaView = (w: number) => (
      <View
        testID={p.hud === false ? undefined : "arena"}
        onStartShouldSetResponder={canDrag}
        onMoveShouldSetResponder={canDrag}
        onResponderTerminationRequest={() => false}
        onResponderGrant={onGrant}
        onResponderMove={onMove}
        onResponderRelease={onRelease}
        onResponderTerminate={onCancel}
        style={[styles.arena, Platform.OS === 'web' && ({ touchAction: 'none', userSelect: 'none' } as object)]}>
        {w > 0 && (
          <Arena
            width={w}
            t={scene.t}
            cloudHeight={scene.cloud}
            wind={p.wind}
            hp={p.hp}
            shield={p.shield}
            items={p.items}
            names={p.names}
            activeSide={scene.flying ? null : p.activeSide}
            aim={aimView}
            heldItem={heldItem}
            projectiles={scene.projectiles}
            effects={scene.effects}
            floats={scene.floats}
            reactions={scene.reactions}
            shake={scene.shake}
            timerFraction={timerFraction}
            timerSeconds={timerSeconds}
            lagHp={scene.lagHp}
            hud={p.hud === false ? 'none' : 'full'}
            fixedRatio={p.layout === 'landscape'}
          />
        )}
      </View>
  );

  if (p.layout === 'landscape') {
    return (
      <View
        onLayout={(e) => {
          const { width: w, height: h } = e.nativeEvent.layout;
          if (!landBox || Math.abs(landBox.width - w) > 1 || Math.abs(landBox.height - h) > 1) setLandBox({ width: w, height: h });
        }}
        style={[styles.land, { paddingTop: insets.top + 8, paddingBottom: insets.bottom + 8, paddingLeft: insets.left + 8, paddingRight: insets.right + 8 }]}>
        <View style={[styles.leftRail, { width: leftW }]}>
          {p.onBack && (
            <Pressable onPress={p.onBack} style={({ pressed }) => [styles.back, pressed && { transform: [{ scale: 0.92 }] }]} accessibilityLabel="返回">
              <Text style={styles.backText}>‹</Text>
            </Pressable>
          )}
          {showBar && <ItemRail size={chip} side={p.mySide!} items={myItems} selected={selected} onSelect={setChosen} />}
        </View>
        {arenaView(aw)}
        <View style={[styles.rightRail, { width: rightW }]}>
          {p.title && <Text style={styles.landTitle}>{p.title}</Text>}
          {p.subtitle && <Text style={styles.landSub}>{p.subtitle}</Text>}
          <View style={[styles.landHint, aim && styles.hudPillAim]}>
            <Text style={[styles.landHintText, aim && styles.hudAim]}>{aim ? `角度 ${Math.round(aim.angle)}°\n力度 ${Math.round(aim.power * 100)}%` : hudText}</Text>
          </View>
          {showBar && (
            <Text style={styles.landDesc}>
              <Text style={{ fontWeight: '800', color: paint.goldLight }}>{ITEM_INFO[selected].name}</Text>
              {'：'}
              {ITEM_INFO[selected].description}
            </Text>
          )}
          <View style={{ flex: 1 }} />
          {p.footer}
        </View>
      </View>
    );
  }

  return (
    <View style={styles.wrap} onLayout={onLayout}>
      {arenaView(width)}
      {p.hud !== false && (
        <View style={[styles.hud, { width: width || '100%' }]}>
          <View style={[styles.hudPill, aim && styles.hudPillAim]}>
            <Text style={[styles.hudText, aim && styles.hudAim]}>{hudText}</Text>
          </View>
        </View>
      )}
      {showBar && width > 0 && (
        <ItemBar width={width} side={p.mySide!} items={myItems} selected={selected} onSelect={setChosen} enabled={p.canThrow} />
      )}
    </View>
  );
}

function ItemRail({
  size,
  side,
  items,
  selected,
  onSelect,
}: {
  size: number;
  side: Side;
  items: Inventory | null;
  selected: ItemId;
  onSelect: (item: ItemId) => void;
}) {
  const all: ItemId[] = ['tomato', ...SPECIAL_ITEMS];
  return (
    <View style={{ gap: 6 }}>
      {all.map((it) => {
        const count = it === 'tomato' ? Infinity : (items?.[it] ?? 0);
        const empty = count <= 0;
        const on = selected === it;
        return (
          <Pressable
            key={it}
            disabled={empty}
            onPress={() => {
              haptics.tick();
              onSelect(it);
            }}
            accessibilityLabel={ITEM_INFO[it].name}
            style={({ pressed }) => [
              styles.railChip,
              { width: size, height: size },
              on && { borderColor: SIDE_COLOR[side], backgroundColor: paint.goldLight },
              empty && styles.chipEmpty,
              pressed && !empty && { transform: [{ scale: 0.92 }] },
            ]}
          >
            <ItemIcon item={it} size={size * 0.62} dim={empty} />
            <View style={[styles.badge, styles.badgeSmall, { backgroundColor: empty ? '#b9b49f' : on ? SIDE_COLOR[side] : paint.ink }]}>
              <Text style={[styles.badgeText, { fontSize: 10 }]}>{count === Infinity ? '∞' : count}</Text>
            </View>
          </Pressable>
        );
      })}
    </View>
  );
}

function ItemBar({
  width,
  side,
  items,
  selected,
  onSelect,
  enabled,
}: {
  width: number;
  side: Side;
  items: Inventory | null;
  selected: ItemId;
  onSelect: (item: ItemId) => void;
  enabled: boolean;
}) {
  const all: ItemId[] = ['tomato', ...SPECIAL_ITEMS];
  const narrow = width < 560;
  return (
    <View style={[styles.bar, { width }]}>
      <View style={styles.chips}>
        {all.map((it) => {
          const count = it === 'tomato' ? Infinity : (items?.[it] ?? 0);
          const empty = count <= 0;
          const on = selected === it;
          return (
            <Pressable
              key={it}
              disabled={empty}
              onPress={() => {
                haptics.tick();
                onSelect(it);
              }}
              style={({ pressed }) => [
                styles.chip,
                on && { borderColor: SIDE_COLOR[side], backgroundColor: paint.goldLight },
                empty && styles.chipEmpty,
                pressed && !empty && { transform: [{ scale: 0.94 }] },
              ]}
            >
              <ItemIcon item={it} size={narrow ? 32 : 38} dim={empty} />
              {!narrow && (
                <Text style={[styles.chipName, empty && { color: '#8d8a78' }]} numberOfLines={1}>
                  {ITEM_INFO[it].name}
                </Text>
              )}
              <View style={[styles.badge, narrow && styles.badgeSmall, { backgroundColor: empty ? '#b9b49f' : on ? SIDE_COLOR[side] : paint.ink }]}>
                <Text style={styles.badgeText}>{count === Infinity ? '∞' : count}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      <Text style={styles.desc} numberOfLines={2}>
        <Text style={{ fontWeight: '800', color: paint.goldLight }}>{ITEM_INFO[selected].name}</Text>
        {'  '}
        {ITEM_INFO[selected].description}
        {!enabled ? '  （轮到你时拖动画面出手）' : ''}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { width: '100%', alignItems: 'center' },
  arena: {
    borderRadius: 6,
    overflow: 'hidden',
    ...Platform.select({
      web: { boxShadow: '0 10px 30px rgba(10, 40, 80, 0.25)' } as object,
      default: { elevation: 6 },
    }),
  },
  hud: { minHeight: 52, justifyContent: 'center', alignItems: 'center', paddingVertical: 8 },
  hudPill: { paddingHorizontal: 18, paddingVertical: 7, borderRadius: 6, borderWidth: 1, borderColor: 'rgba(243, 216, 143, 0.45)', backgroundColor: 'rgba(13, 36, 48, 0.6)' },
  hudPillAim: { backgroundColor: paint.paper },
  hudText: { fontSize: 16, fontWeight: '700', color: paint.silkLight, textAlign: 'center' },
  hudAim: { color: paint.cinnabarDeep, fontVariant: ['tabular-nums'] },
  bar: { gap: 8 },
  land: { flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
  leftRail: { alignSelf: 'stretch', alignItems: 'center', justifyContent: 'center', gap: 10 },
  rightRail: { alignSelf: 'stretch', paddingVertical: 4, gap: 8 },
  back: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: 'rgba(13, 36, 48, 0.6)',
    borderWidth: 1,
    borderColor: 'rgba(243, 216, 143, 0.6)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  backText: { color: paint.goldLight, fontSize: 30, fontWeight: '700', marginTop: -4 },
  railChip: {
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: 8,
    borderWidth: 2,
    borderColor: paint.gold,
    backgroundColor: paint.paper,
  },
  landTitle: { fontFamily: FONT, fontSize: 18, fontWeight: '900', color: paint.goldLight, letterSpacing: 1 },
  landSub: { fontSize: 12, color: '#c9d5c0', lineHeight: 17, marginTop: -4 },
  landHint: { padding: 10, borderRadius: 6, borderWidth: 1, borderColor: 'rgba(243, 216, 143, 0.45)', backgroundColor: 'rgba(13, 36, 48, 0.6)' },
  landHintText: { fontSize: 15, fontWeight: '800', color: paint.silkLight, lineHeight: 21 },
  landDesc: { fontSize: 13, color: '#d8dfca', lineHeight: 19 },
  chips: { flexDirection: 'row', gap: 8, justifyContent: 'space-between' },
  chip: {
    flex: 1,
    alignItems: 'center',
    paddingVertical: 8,
    paddingHorizontal: 4,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: paint.gold,
    backgroundColor: paint.paper,
    ...Platform.select({
      web: { boxShadow: '0 3px 10px rgba(10, 40, 80, 0.12)', cursor: 'pointer' } as object,
      default: { elevation: 2 },
    }),
  },
  chipEmpty: { backgroundColor: 'rgba(251, 245, 228, 0.35)', borderColor: 'rgba(211, 162, 60, 0.35)' },
  chipName: { fontSize: 13, fontWeight: '600', color: paint.ink, marginTop: 2 },
  badge: { position: 'absolute', top: 4, right: 6, minWidth: 20, height: 20, borderRadius: 10, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 5 },
  badgeSmall: { top: 2, right: 2, minWidth: 16, height: 16, borderRadius: 8, paddingHorizontal: 3 },
  badgeText: { color: '#ffffff', fontSize: 12, fontWeight: '800' },
  desc: { fontSize: 14, color: '#d8dfca', lineHeight: 20, minHeight: 40 },
});

