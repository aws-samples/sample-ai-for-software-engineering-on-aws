import { memo } from 'react';
import { Platform, View, type ViewStyle } from 'react-native';
import Svg, { Circle, Defs, Ellipse, G, Line, LinearGradient, Path, RadialGradient, Rect, Stop, Text as SvgText } from 'react-native-svg';
import { CookPortrait, ItemArt, LidArt, TomatoArt } from './art';
import { curl, paint, plaque } from './palette';
import { SPECIAL_ITEMS, type Inventory, type ItemId } from '../shared/items';
import { CLOUD, guidePath, ISLANDS, MAX_HP, MAX_WIND, PLAYER_POS, WORLD, type Point, type Side } from '../shared/physics';

// World coordinates have y pointing up (sea at y = 0). SVG's y points down.
const W = WORLD.width;
const H = WORLD.height;
const sy = (y: number) => H - y;
const SEA_Y = sy(30); // where the water surface is drawn
const GROUND_Y = sy(ISLANDS[1].top);

/** A Song typeface goes with the painting. Android's "serif" is Noto Serif CJK. */
const FONT = Platform.select({ web: "'Songti SC', 'Noto Serif SC', 'Noto Serif CJK SC', SimSun, serif", android: 'serif', default: undefined });

/** Extra sky added above the scene on narrow screens, where the HUD is drawn larger. */
const COMPACT_PAD = 190;

export const SIDE_COLOR: Record<Side, string> = { 1: paint.cinnabar, 2: paint.azurite };

/** Deterministic pseudo-random numbers, so particles look the same every render. */
export const rnd = (i: number, k = 0) => {
  const v = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453;
  return v - Math.floor(v);
};
const mod = (a: number, n: number) => ((a % n) + n) % n;
const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const easeOut = (k: number) => 1 - (1 - k) * (1 - k);

/** 0 (calm) to 5 (gale), shown in the wind gauge. */
export const windLevel = (wind: number) => Math.min(5, Math.ceil(Math.abs(wind) / (MAX_WIND / 5)));

// ------------------------------------------------------------------ props

export interface FlyingProjectile {
  item: ItemId;
  x: number; // world coordinates
  y: number;
  vx: number;
  vy: number;
  trail: Point[];
}

export type EffectKind = 'splat' | 'water' | 'puff' | 'boom';

export interface Effect {
  id: number;
  kind: EffectKind;
  x: number; // world coordinates
  y: number;
  t0: number;
  item: ItemId;
  decal: boolean; // leaves a stain on the island
}

export interface FloatText {
  id: number;
  x: number; // SVG coordinates
  y: number;
  text: string;
  color: string;
  size: number;
  t0: number;
}

export interface Reaction {
  kind: 'hurt' | 'happy' | 'throw';
  t0: number;
}

export interface ArenaProps {
  width: number;
  /** Animation clock in seconds. */
  t: number;
  cloudHeight: number;
  wind: number;
  hp: Record<Side, number>;
  shield?: Record<Side, boolean>;
  items?: Record<Side, Inventory>;
  names: Record<Side, string>;
  activeSide: Side | null;
  aim?: { side: Side; angle: number; power: number; item: ItemId } | null;
  /** What the active cook holds while waiting to throw. */
  heldItem?: ItemId | null;
  projectiles?: FlyingProjectile[];
  effects?: Effect[];
  floats?: FloatText[];
  reactions?: Partial<Record<Side, Reaction>>;
  shake?: { t0: number; amp: number } | null;
  timerFraction?: number | null;
  timerSeconds?: number | null;
  /** HP bars drain smoothly; Arena keeps the trailing value between frames. */
  lagHp?: Record<Side, number>;
  /** Keep the arena at 5:3 whatever its width, for layouts where the height is what is short. */
  fixedRatio?: boolean;
  /** 'none' hides the player panels and the wind gauge (the home page's demo scene). */
  hud?: 'full' | 'none';
}

// ------------------------------------------------------------------ static layers

const FAR_RIDGE = `M -10 ${SEA_Y} V 404 Q 18 366 42 352 Q 54 356 66 374 Q 92 306 112 294 Q 126 304 138 332 Q 152 312 166 310 Q 190 338 214 394 Q 240 368 262 364 Q 288 398 306 440 Q 330 424 350 422 Q 378 450 404 478 Q 440 466 470 470 Q 520 486 556 474 Q 584 444 606 438 Q 624 446 640 458 Q 668 392 690 380 Q 704 384 716 400 Q 750 326 770 316 Q 786 326 800 354 Q 820 290 838 278 Q 856 294 872 338 Q 886 316 900 314 Q 926 342 950 384 Q 980 352 1010 350 V ${SEA_Y} Z`;
const NEAR_LEFT = `M -10 ${SEA_Y} V 420 Q 10 392 26 390 Q 44 322 64 312 Q 86 322 96 384 Q 112 364 128 368 Q 152 398 168 446 Q 186 430 206 432 Q 236 460 262 494 Q 300 512 330 ${SEA_Y} Z`;
const NEAR_RIGHT = `M 664 ${SEA_Y} Q 706 500 738 488 Q 762 448 786 440 Q 804 446 818 462 Q 834 376 856 356 Q 880 370 890 412 Q 912 378 930 376 Q 958 400 970 444 Q 990 430 1010 434 V ${SEA_Y} Z`;

/** A band of mist: a long lozenge with a gold line, as painters separate one row of mountains from the next. */
function Mist({ x, y, w, o }: { x: number; y: number; w: number; o: number }) {
  return (
    <G opacity={o}>
      <Rect x={x} y={y} width={w} height={14} rx={7} fill="#fffaea" />
      <Rect x={x + w * 0.22} y={y + 11} width={w * 0.62} height={12} rx={6} fill="#fffaea" />
      <Path d={`M ${x + 8} ${y} H ${x + w - 60}`} stroke={paint.gold} strokeWidth={1.2} strokeLinecap="round" />
      <Path d={`M ${x + w * 0.3} ${y + 23} H ${x + w * 0.76}`} stroke={paint.gold} strokeWidth={1} strokeLinecap="round" opacity={0.7} />
    </G>
  );
}

/** The drawings lie on top of each other. On the web, one that is not positioned would end up below the others. */
const LAYER = { position: 'absolute', top: 0, left: 0 } as const;

interface LayerSize {
  width: number;
  height: number;
  pad: number;
}
const viewBox = (pad: number) => `0 ${-pad} ${W} ${H + pad}`;

/*
 * react-native-svg draws the whole of an SVG again whenever any part of it changes. The arena is therefore
 * several SVGs on top of each other, each drawn only as often as its content needs:
 *   Scenery   once
 *   Ambient   15 times a second
 *   the cooks, the tomatoes and the wind gauge   every frame
 *   PlayerPanel   when something on it changes
 */

/** Everything that never moves: sky, sun, mountains, mist and the two islands. */
const Scenery = memo(function Scenery({ width, height, pad }: LayerSize) {
  return (
    <Svg width={width} height={height} viewBox={viewBox(pad)} style={LAYER}>
      <Defs>
        <LinearGradient id="ct-sky" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#d9b678" />
          <Stop offset="0.4" stopColor={paint.silk} />
          <Stop offset="0.85" stopColor={paint.silkLight} />
          <Stop offset="1" stopColor={paint.silkLight} />
        </LinearGradient>
        <RadialGradient id="ct-sunglow" cx="0.5" cy="0.5" r="0.5">
          <Stop offset="0" stopColor="#fffaea" stopOpacity="0.95" />
          <Stop offset="0.4" stopColor="#fff3cf" stopOpacity="0.5" />
          <Stop offset="1" stopColor="#fff3cf" stopOpacity="0" />
        </RadialGradient>
        <LinearGradient id="ct-sun" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#fffdf0" />
          <Stop offset="1" stopColor={paint.goldLight} />
        </LinearGradient>
        {/* mountains: azurite at the top, malachite below, bare silk at the foot */}
        <LinearGradient id="ct-far" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#7fb0b8" stopOpacity="0.75" />
          <Stop offset="0.55" stopColor="#a9cbb0" stopOpacity="0.55" />
          <Stop offset="1" stopColor={paint.silkLight} stopOpacity="0" />
        </LinearGradient>
        <LinearGradient id="ct-near" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#2f7396" />
          <Stop offset="0.38" stopColor="#4d9a8c" />
          <Stop offset="0.72" stopColor="#c0b77c" stopOpacity="0.85" />
          <Stop offset="1" stopColor={paint.silkLight} stopOpacity="0" />
        </LinearGradient>
        <LinearGradient id="ct-rock" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor={paint.malachite} />
          <Stop offset="0.3" stopColor={paint.azurite} />
          <Stop offset="0.68" stopColor={paint.azuriteDeep} />
          <Stop offset="1" stopColor={paint.ochreDeep} />
        </LinearGradient>
        <LinearGradient id="ct-facet" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor={paint.malachiteLight} stopOpacity="0.95" />
          <Stop offset="0.6" stopColor={paint.malachite} stopOpacity="0.55" />
          <Stop offset="1" stopColor={paint.ochre} stopOpacity="0.35" />
        </LinearGradient>
        <LinearGradient id="ct-grass" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor={paint.malachiteLight} />
          <Stop offset="1" stopColor={paint.malachite} />
        </LinearGradient>
        <RadialGradient id="ct-vignette" cx="0.5" cy="0.45" r="0.75">
          <Stop offset="0.6" stopColor="#5a3413" stopOpacity="0" />
          <Stop offset="1" stopColor="#5a3413" stopOpacity="0.38" />
        </RadialGradient>
      </Defs>
      <Rect x={0} y={-COMPACT_PAD} width={W} height={H + COMPACT_PAD} fill="url(#ct-sky)" />
      <Circle cx={640} cy={170} r={190} fill="url(#ct-sunglow)" />
      <Circle cx={640} cy={170} r={42} fill="url(#ct-sun)" stroke={paint.gold} strokeWidth={1.6} />
      <Circle cx={640} cy={170} r={52} fill="none" stroke={paint.gold} strokeWidth={1} opacity={0.6} />
      <Circle cx={640} cy={170} r={66} fill="none" stroke={paint.gold} strokeWidth={0.8} opacity={0.32} />
      <Path d={FAR_RIDGE} fill="url(#ct-far)" stroke={paint.gold} strokeWidth={1} strokeOpacity={0.55} strokeLinejoin="round" />
      <Mist x={210} y={404} w={260} o={0.75} />
      <Mist x={540} y={420} w={220} o={0.7} />
      <G opacity={0.72}>
        <Path d={NEAR_LEFT} fill="url(#ct-near)" stroke={paint.gold} strokeWidth={1.6} />
        <Path d={NEAR_RIGHT} fill="url(#ct-near)" stroke={paint.gold} strokeWidth={1.6} />
        {/* folds of the rock */}
        <Path d="M 64 312 Q 58 356 36 408 M 66 320 Q 74 372 68 436 M 128 368 Q 124 408 104 452 M 131 376 Q 146 410 146 456 M 856 356 Q 848 404 824 456 M 858 364 Q 870 410 864 470 M 930 376 Q 924 416 902 462 M 933 384 Q 950 420 948 466 M 786 440 Q 780 466 762 492" stroke={paint.azuriteDeep} strokeWidth={1.6} fill="none" opacity={0.5} strokeLinecap="round" />
      </G>
      <Mist x={-60} y={486} w={330} o={0.85} />
      <Mist x={690} y={500} w={360} o={0.85} />
      <Mist x={330} y={516} w={330} o={0.6} />
      <IslandBody side={1} />
      <IslandBody side={2} />
      <Rect x={0} y={-pad} width={W} height={H + pad} fill="url(#ct-vignette)" />
    </Svg>
  );
});

function rockPath(x1: number, x2: number) {
  const top = GROUND_Y;
  const mid = (x1 + x2) / 2;
  return [
    `M ${x1 - 8} ${top + 4}`,
    `L ${x2 + 8} ${top + 4}`,
    `Q ${x2 + 4} ${top + 40} ${x2 - 10} ${top + 62}`,
    `L ${x2 - 4} ${top + 92}`,
    `Q ${x2 - 30} ${SEA_Y + 6} ${mid + 30} ${SEA_Y + 14}`,
    `L ${mid - 34} ${SEA_Y + 14}`,
    `Q ${x1 + 26} ${SEA_Y + 4} ${x1 + 6} ${top + 96}`,
    `L ${x1 + 12} ${top + 60}`,
    `Q ${x1 - 6} ${top + 38} ${x1 - 8} ${top + 4}`,
    'Z',
  ].join(' ');
}

const IslandBody = memo(function IslandBody({ side }: { side: Side }) {
  const { x1, x2 } = ISLANDS[side];
  const top = GROUND_Y;
  const mid = (x1 + x2) / 2;
  const turf = `M ${x1 - 14} ${top + 9} Q ${x1 - 12} ${top - 2} ${x1 + 4} ${top} H ${x2 - 4} Q ${x2 + 12} ${top - 2} ${x2 + 14} ${top + 9} Q ${x2 + 2} ${top + 20} ${x2 - 22} ${top + 14} Q ${mid + 44} ${top + 26} ${mid + 14} ${top + 15} Q ${mid - 22} ${top + 28} ${mid - 46} ${top + 15} Q ${x1 + 10} ${top + 22} ${x1 - 14} ${top + 9} Z`;
  const dir = side === 1 ? 1 : -1;
  const crateX = PLAYER_POS[side].x - dir * 46;
  return (
    <G>
      <Path d={rockPath(x1, x2)} fill="url(#ct-rock)" stroke={paint.gold} strokeWidth={2} strokeLinejoin="round" />
      {/* faces of the rock, each with a gold edge */}
      <Path d={`M ${x1 + 8} ${top + 14} Q ${x1 + 26} ${top + 30} ${x1 + 34} ${top + 84} Q ${x1 + 14} ${top + 74} ${x1 + 4} ${top + 40} Z`} fill="url(#ct-facet)" />
      <Path d={`M ${mid - 40} ${top + 16} Q ${mid - 10} ${top + 34} ${mid - 6} ${top + 104} Q ${mid - 34} ${top + 96} ${mid - 46} ${top + 58} Z`} fill="url(#ct-facet)" />
      <Path d={`M ${mid + 22} ${top + 16} Q ${mid + 54} ${top + 30} ${mid + 50} ${top + 88} Q ${mid + 26} ${top + 78} ${mid + 18} ${top + 44} Z`} fill="url(#ct-facet)" />
      <Path
        d={`M ${x1 + 8} ${top + 14} Q ${x1 + 26} ${top + 30} ${x1 + 34} ${top + 84} M ${mid - 40} ${top + 16} Q ${mid - 10} ${top + 34} ${mid - 6} ${top + 104} M ${mid + 22} ${top + 16} Q ${mid + 54} ${top + 30} ${mid + 50} ${top + 88} M ${x1 + 44} ${top + 40} Q ${x1 + 50} ${top + 70} ${x1 + 46} ${top + 100} M ${x2 - 22} ${top + 24} Q ${x2 - 16} ${top + 50} ${x2 - 26} ${top + 78}`}
        stroke={paint.goldLight}
        strokeWidth={1.6}
        fill="none"
        strokeLinecap="round"
        opacity={0.75}
      />
      {/* turf */}
      <Path d={turf} fill="url(#ct-grass)" stroke={paint.malachiteDeep} strokeWidth={1.6} />
      <Path d={`M ${x1} ${top + 3.5} H ${x2}`} stroke={paint.goldLight} strokeWidth={1.6} strokeLinecap="round" opacity={0.9} />
      {/* moss dots, the way painters mark plants on a rock */}
      {[0.14, 0.2, 0.55, 0.61, 0.8].map((f, i) => (
        <Ellipse key={i} cx={x1 + (x2 - x1) * f} cy={top + 9 + (i % 2) * 3} rx={3.4} ry={1.9} fill={paint.malachiteDeep} opacity={0.75} />
      ))}
      {/* a lacquer box of ammunition behind the cook */}
      <G transform={`translate(${crateX} ${top - 1})`}>
        <G transform="translate(-8 -23) scale(0.55)">
          <TomatoArt shine={false} />
        </G>
        <G transform="translate(8 -23) scale(0.55)">
          <TomatoArt shine={false} />
        </G>
        <G transform="translate(0 -28) scale(0.55)">
          <TomatoArt />
        </G>
        <Path d="M -18 -18 H 18 L 15 0 H -15 Z" fill={paint.ink} stroke={paint.gold} strokeWidth={1.6} strokeLinejoin="round" />
        <Path d={curl(0, -7, 5, 3)} stroke={paint.gold} strokeWidth={1.4} fill="none" strokeLinecap="round" />
      </G>
    </G>
  );
});

const Pillar = memo(function Pillar({ height }: { height: number }) {
  const { x1, x2 } = CLOUD;
  const top = sy(height);
  const mid = (x1 + x2) / 2;
  const blobs: { x: number; y: number; r: number; d: number }[] = [];
  // Large clouds left and right in turn, with small ones tucked in between, so that no pattern shows.
  for (let y = top + 66, i = 0; y < SEA_Y + 10; y += 30, i++) {
    const f = i % 2 ? 1 : -1;
    blobs.push({ x: mid - f * (22 + rnd(i, 6) * 6), y: y - 8, r: 14 + rnd(i, 5) * 5, d: 0 }, { x: mid + f * (12 + rnd(i, 4) * 5), y, r: 27 + rnd(i, 3) * 6, d: f });
  }
  const cap = [
    { x: x1 + 8, y: top + 34, r: 23, d: 1 },
    { x: x2 - 8, y: top + 36, r: 22, d: -1 },
    { x: mid, y: top + 28, r: 28, d: 1 },
  ];
  // Drawn from the bottom up: each cloud covers the one below it, and its own contour stays visible.
  const all = [...blobs.reverse(), ...cap];
  return (
    <G>
      <Rect x={x1 + 4} y={top + 30} width={x2 - x1 - 8} height={SEA_Y - top - 26} fill="url(#ct-pillar)" />
      {all.map((b, i) => (
        <G key={i}>
          <Circle cx={b.x} cy={b.y} r={b.r} fill={b.d === 0 ? '#d3e5df' : '#fffdf5'} stroke="#5f97a0" strokeWidth={1.8} />
          {b.d !== 0 && <Path d={curl(0, 0, b.r * 0.62)} transform={`translate(${b.x} ${b.y}) scale(${b.d} 1)`} stroke={paint.gold} strokeWidth={1.7} fill="none" strokeLinecap="round" />}
        </G>
      ))}
      <Rect x={mid - 74} y={SEA_Y - 6} width={148} height={13} rx={6.5} fill="#fffdf5" stroke="#5f97a0" strokeWidth={1.4} />
    </G>
  );
});

// ------------------------------------------------------------------ animated layers

const CLOUD_BODY = 'M -84 14 Q -86 5 -74 5 H -56 Q -60 -12 -42 -14 Q -34 -34 -10 -30 Q 6 -42 24 -28 Q 46 -30 48 -8 Q 66 -8 64 5 H 96 Q 106 6 104 11 Q 102 15 92 14 Z';
const CLOUD_CURLS = `${curl(-38, -2, 11, 3)} ${curl(-8, -12, 14)} ${curl(28, -10, 13)} M -112 14 H -92 M 66 21 H 118 M -40 21 H 40`;

/** An auspicious cloud with a flat base, curls and a trailing tail. */
const SkyCloud = memo(function SkyCloud() {
  return (
    <G>
      <Path d={CLOUD_BODY} fill="#fffaea" stroke="#6f9ea2" strokeWidth={1.8} strokeLinejoin="round" />
      <Path d={CLOUD_CURLS} stroke={paint.gold} strokeWidth={1.7} fill="none" strokeLinecap="round" />
    </G>
  );
});

function SkyClouds({ t, wind }: { t: number; wind: number }) {
  const layers = [
    { y: 132, s: 0.95, o: 0.95, base: 120, v: 0.18 },
    { y: 222, s: 0.6, o: 0.85, base: 620, v: 0.12 },
    { y: 296, s: 0.75, o: 0.85, base: 860, v: 0.15 },
    { y: 176, s: 0.5, o: 0.7, base: 380, v: 0.09 },
  ];
  const span = W + 320;
  return (
    <G>
      {layers.map((l, i) => {
        const v = 4 + wind * l.v * 6;
        return (
          <G key={i} transform={`translate(${mod(l.base + t * v, span) - 160} ${l.y}) scale(${l.s})`} opacity={l.o}>
            <SkyCloud />
          </G>
        );
      })}
    </G>
  );
}

/** Two cranes: white wings with ink tips, a long neck and a red crown. */
function Cranes({ t, wind }: { t: number; wind: number }) {
  const span = W + 200;
  return (
    <G>
      {[0, 1].map((i) => {
        const x = mod(200 + i * 150 + t * (22 + wind * 0.2), span) - 100;
        const y = 236 + i * 30 + Math.sin(t * 0.8 + i) * 10;
        const f = Math.sin(t * 4.5 + i * 1.4) * 11;
        return (
          <G key={i} transform={`translate(${x} ${y}) scale(${i ? 0.8 : 1})`}>
            <Path d="M -10 1 L -27 4 M -10 2 L -26 7" stroke={paint.ink} strokeWidth={1.2} strokeLinecap="round" />
            <Path d={`M 6 0 Q 0 ${-6 - f} -15 ${-9 - f * 1.4} Q -8 ${-2 - f * 0.4} -8 1 Z`} fill="#fffdf5" stroke={paint.ink} strokeWidth={1.2} strokeLinejoin="round" />
            <Path d="M -11 1 Q 0 -4 10 -1 Q 17 -5 25 -4 L 32 -3 L 25 -2 Q 17 -2 10 2 Q 0 5 -11 1 Z" fill="#fffdf5" stroke={paint.ink} strokeWidth={1.1} strokeLinejoin="round" />
            <Circle cx={24.5} cy={-4.4} r={1.5} fill={paint.cinnabar} />
          </G>
        );
      })}
    </G>
  );
}

/** Wind made visible: streaks whose speed, length and number follow the wind. */
function WindStreaks({ t, wind }: { t: number; wind: number }) {
  const strength = Math.abs(wind) / MAX_WIND;
  if (strength < 0.04) return null;
  const dir = Math.sign(wind);
  const speed = 160 + 520 * strength;
  const count = Math.round(6 + 14 * strength);
  const span = W + 300;
  const len = 30 + 90 * strength;
  const out = [];
  for (let i = 0; i < count; i++) {
    const y = 110 + rnd(i, 1) * 360;
    const head = mod(rnd(i, 2) * span + dir * t * speed * (0.75 + rnd(i, 3) * 0.5), span) - 150;
    const tail = head - dir * len;
    const wob = Math.sin(t * 3 + i) * 5;
    // fade in and out across the screen so streaks don't pop
    const edge = clamp01(Math.min(head + 50, W + 50 - head) / 120);
    const r = 5 + rnd(i, 5) * 5;
    out.push(
      <Path
        key={i}
        d={`M ${tail} ${y} Q ${(head + tail) / 2} ${y - 6 + wob} ${head} ${y} a ${r} ${r} 0 1 ${dir > 0 ? 0 : 1} ${-dir * r} ${-r}`}
        stroke="#4f8790"
        strokeWidth={1.6 + rnd(i, 4) * 1.6}
        strokeLinecap="round"
        fill="none"
        opacity={(0.2 + 0.32 * strength) * edge}
      />,
    );
  }
  // a few leaves tumbling in strong wind
  if (strength > 0.3) {
    for (let i = 0; i < 4; i++) {
      const x = mod(rnd(i, 7) * span + dir * t * speed * 0.55, span) - 150;
      const y = 180 + rnd(i, 8) * 220 + Math.sin(t * 2.4 + i * 2) * 26;
      out.push(
        <G key={`l${i}`} transform={`translate(${x} ${y}) rotate(${(t * 260 * dir + i * 90) % 360})`}>
          <Path d="M -7 0 Q 0 -6 7 0 Q 0 6 -7 0 Z" fill={i % 2 ? paint.cinnabar : paint.gold} />
          <Line x1={-7} y1={0} x2={7} y2={0} stroke={paint.ochreDeep} strokeWidth={1} />
        </G>,
      );
    }
  }
  return <G>{out}</G>;
}

function wavePath(base: number, amp: number, length: number, phase: number) {
  const parts = [`M 0 ${H}`, `L 0 ${base}`];
  for (let x = 0; x <= W; x += 20) {
    parts.push(`L ${x} ${base + Math.sin((x / length) * Math.PI * 2 + phase) * amp}`);
  }
  parts.push(`L ${W} ${H} Z`);
  return parts.join(' ');
}

const SCALE_R = 17;
/** One row of the fish-scale waves that border old robes and porcelain. */
const scaleRow = (y: number, shift: number, r: number) =>
  `M ${-2 * SCALE_R + shift} ${y} ` + Array.from({ length: Math.ceil(W / (2 * SCALE_R)) + 3 }, () => `a ${r} ${r} 0 0 1 ${2 * r} 0${r < SCALE_R ? ` m ${2 * (SCALE_R - r)} 0` : ''}`).join(' ');
const SCALES = [0, 1, 2].map((k) => [SCALE_R, SCALE_R - 6].map((r) => scaleRow(SEA_Y + 17 + k * 9, (k % 2) * SCALE_R + (SCALE_R - r), r)).join(' ')).join(' ');

function Sea({ t, wind }: { t: number; wind: number }) {
  const push = (wind / MAX_WIND) * 0.8;
  return (
    <G>
      <Rect x={0} y={SEA_Y - 4} width={W} height={H - SEA_Y + 4} fill="url(#ct-sea)" />
      <Path d={wavePath(SEA_Y - 5, 3.5, 140, t * (1.4 + push))} fill="#7fb7b0" stroke={paint.silkLight} strokeWidth={1.6} />
      <Path d={wavePath(SEA_Y + 2, 3.5, 110, -t * 1.1 + 1.7)} fill="#2f7f8c" stroke={paint.gold} strokeWidth={1.2} />
      <G transform={`translate(${mod(t * (9 + wind * 0.15), 2 * SCALE_R)} ${Math.sin(t * 1.3) * 1.5})`}>
        <Path d={SCALES} fill="none" stroke={paint.silkLight} strokeWidth={1.3} opacity={0.6} />
      </G>
      {/* foam where the islands meet the sea */}
      {([1, 2] as Side[]).map((s) => {
        const mid = (ISLANDS[s].x1 + ISLANDS[s].x2) / 2;
        const k = Math.sin(t * 2.2 + s) * 4;
        return (
          <Path
            key={s}
            d={`M ${mid - 92 - k} ${SEA_Y + 14} q 8 -13 18 -4 q 10 -13 22 -3 q 14 -12 28 -1 q 14 -12 28 0 q 12 -11 24 1 q 12 -12 24 1 q 12 -9 ${22 + 2 * k} 6 Z`}
            fill="#fffdf5"
            stroke="#5f97a0"
            strokeWidth={1.4}
            strokeLinejoin="round"
          />
        );
      })}
    </G>
  );
}

const PAD = 'M -30 4 Q -34 -6 -20 -8 Q -14 -18 0 -14 Q 14 -19 20 -8 Q 34 -6 30 4 Q 14 9 0 5 Q -14 9 -30 4 Z';
const NEEDLES = 'M -18 2 L -21 -4 M -18 2 L -18 -5 M -18 2 L -15 -4 M 0 1 L -4 -7 M 0 1 L 0 -9 M 0 1 L 4 -7 M 18 2 L 15 -4 M 18 2 L 18 -5 M 18 2 L 21 -4';

/** An old pine leaning out over the edge of the island. */
function Pine({ side, t, wind }: { side: Side; t: number; wind: number }) {
  const x = side === 1 ? ISLANDS[1].x1 + 20 : ISLANDS[2].x2 - 20;
  const f = side === 1 ? 1 : -1;
  const sway = ((wind / MAX_WIND) * 7 + Math.sin(t * 1.5 + side) * (1.2 + Math.abs(wind) / 50)) * f;
  const pads = [
    { x: -26, y: -52, s: 0.8, k: 0.6 },
    { x: 18, y: -66, s: 0.7, k: 0.8 },
    { x: -16, y: -86, s: 0.95, k: 1 },
    { x: 4, y: -106, s: 0.72, k: 1.25 },
  ];
  return (
    <G transform={`translate(${x} ${GROUND_Y + 2}) scale(${f} 1)`}>
      <Path d="M -6 0 Q -2 -22 -13 -40 Q -20 -56 -10 -72 Q -4 -84 0 -102 L 4 -101 Q 3 -84 -1 -70 Q -8 -56 -3 -42 Q 6 -24 8 0 Z" fill={paint.ochre} stroke={paint.ochreDeep} strokeWidth={1.6} strokeLinejoin="round" />
      <Path d="M -12 -44 Q -20 -48 -28 -50 M -4 -54 Q 6 -58 16 -62 M -8 -74 Q -14 -80 -18 -84" stroke={paint.ochreDeep} strokeWidth={3.4} fill="none" strokeLinecap="round" />
      <Path d="M 0 -8 q 3 -3 1 -8 M -5 -30 q 4 -1 4 -7 M -10 -58 q 4 0 5 -6" stroke={paint.ochreDeep} strokeWidth={1.2} fill="none" />
      {pads.map((p, i) => (
        <G key={i} transform={`translate(${p.x + sway * p.k} ${p.y + Math.sin(t * 2.1 + i) * 0.8}) scale(${p.s}) rotate(${sway * 0.5})`}>
          <Path d={PAD} fill={i % 2 ? paint.malachite : '#2f7a68'} stroke={paint.malachiteDeep} strokeWidth={1.8} strokeLinejoin="round" />
          <Path d={NEEDLES} stroke={paint.malachiteLight} strokeWidth={1.5} strokeLinecap="round" />
        </G>
      ))}
    </G>
  );
}

/** Team flag that streams out in the wind's direction and droops in a calm. */
function Flag({ side, t, wind }: { side: Side; t: number; wind: number }) {
  const px = side === 1 ? ISLANDS[1].x2 - 18 : ISLANDS[2].x1 + 18;
  const top = GROUND_Y - 78;
  const strength = Math.abs(wind) / MAX_WIND;
  const dir = wind === 0 ? (side === 1 ? 1 : -1) : Math.sign(wind);
  const L = 40;
  const extend = 0.35 + 0.65 * strength;
  const droop = (1 - strength) * 18;
  const flutter = 2 + 5 * strength;
  const speed = 5 + 9 * strength;
  const n = 6;
  const upper: string[] = [];
  const lower: string[] = [];
  for (let i = 0; i <= n; i++) {
    const s = i / n;
    const wave = Math.sin(s * 5 - t * speed) * flutter * s;
    const x = px + dir * L * extend * s;
    upper.push(`${x} ${top + droop * s * s + wave}`);
    lower.push(`${x} ${top + 24 + droop * s * s * 1.2 + wave}`);
  }
  const d = `M ${upper.join(' L ')} L ${lower.reverse().join(' L ')} Z`;
  return (
    <G>
      <Line x1={px} y1={GROUND_Y + 2} x2={px} y2={top - 6} stroke={paint.ink} strokeWidth={2.6} strokeLinecap="round" />
      <Path d={`M ${px} ${top - 17} l 4 8 l -4 5 l -4 -5 Z`} fill={paint.gold} stroke={paint.ochreDeep} strokeWidth={1} />
      <Path d={d} fill={SIDE_COLOR[side]} stroke={paint.gold} strokeWidth={2} strokeLinejoin="round" />
    </G>
  );
}

/** What moves slowly behind the cooks: clouds, cranes, the pillar, the sea and the pines. */
const Ambient = memo(function Ambient({ width, height, pad, t, wind, cloudHeight }: LayerSize & { t: number; wind: number; cloudHeight: number }) {
  return (
    <Svg width={width} height={height} viewBox={viewBox(pad)} style={LAYER}>
      <Defs>
        <LinearGradient id="ct-sea" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#3d8c93" />
          <Stop offset="1" stopColor={paint.azuriteDeep} />
        </LinearGradient>
        <LinearGradient id="ct-pillar" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#fffdf5" />
          <Stop offset="1" stopColor="#d9e6dd" />
        </LinearGradient>
      </Defs>
      <SkyClouds t={t} wind={wind} />
      <Cranes t={t} wind={wind} />
      <Pillar height={cloudHeight} />
      <Sea t={t} wind={wind} />
      <Pine side={1} t={t} wind={wind} />
      <Pine side={2} t={t} wind={wind} />
    </Svg>
  );
});
const AMBIENT_FPS = 15;

// ------------------------------------------------------------------ the cooks

const LINE = '#3a2a22'; // the contour of the figures
const SKIN = '#f4d0a6';
const HAIR = '#26302f';

/** The parts of a cook that never change, so that React does not compare them again on every frame. */
const CookBody = memo(function CookBody({ side }: { side: Side }) {
  const f = side === 1 ? 1 : -1;
  return (
    <G>
      {/* trousers bound at the shin, and cloth shoes with a white sole */}
      <Path d="M -13 -18 H -3 L -4 -4 H -11 Z M 3 -18 H 13 L 12 -4 H 5 Z" fill={paint.ink} stroke={LINE} strokeWidth={1.2} strokeLinejoin="round" />
      <Path d="M -11.6 -9 H -3.8 M -11.3 -6 H -4 M 4.2 -9 H 12 M 4.6 -6 H 11.8" stroke={paint.paperDeep} strokeWidth={1.8} />
      <Path d="M -13 1.5 Q -13 -4.5 -7 -4.5 Q -4 -4 0 -1.6 Q 2.4 -0.4 2 1.5 Z M 3 1.5 Q 3 -4.5 9 -4.5 Q 12 -4 16 -1.6 Q 18.4 -0.4 18 1.5 Z" fill="#1b2727" />
      <Path d="M -13 2.2 H 2 M 3 2.2 H 18" stroke={paint.paper} strokeWidth={1.8} strokeLinecap="round" />
      {/* back arm, with the sleeve turned up */}
      <Path d="M -14 -46 Q -24 -34 -20 -22" stroke={LINE} strokeWidth={12} strokeLinecap="round" fill="none" />
      <Path d="M -14 -46 Q -24 -34 -20 -22" stroke={SIDE_COLOR[side]} strokeWidth={9} strokeLinecap="round" fill="none" />
      <Path d="M -21.4 -28 L -20.4 -24" stroke={paint.paper} strokeWidth={10.5} />
      <Circle cx={-20} cy={-19} r={5} fill={SKIN} stroke={LINE} strokeWidth={1.4} />
      {/* short robe */}
      <Path d="M -22 -13 Q -23 -40 -16 -52 Q 0 -59 16 -52 Q 23 -40 22 -13 Q 0 -8 -22 -13 Z" fill={SIDE_COLOR[side]} stroke={LINE} strokeWidth={1.8} strokeLinejoin="round" />
      {/* The collar crosses over to the wearer's right. The flip undoes the figure's own, so that neither cook wears it the wrong way round. */}
      <G transform={`scale(${f} 1)`} fill="none">
        <Path d="M -8 -55 L 2 -43" stroke={LINE} strokeWidth={7} />
        <Path d="M -8 -55 L 2 -43" stroke={paint.paperDeep} strokeWidth={4.4} />
        <Path d="M 9 -55 L -15 -30" stroke={LINE} strokeWidth={7.6} />
        <Path d="M 9 -55 L -15 -30" stroke={paint.paper} strokeWidth={5} />
        <Path d="M 10.2 -53.4 L -13.6 -28.8" stroke={paint.gold} strokeWidth={1.1} />
      </G>
      {/* linen apron under a sash */}
      <Path d="M -15 -29 H 15 L 17.5 -11.5 Q 0 -6.5 -17.5 -11.5 Z" fill={paint.paper} stroke={LINE} strokeWidth={1.4} strokeLinejoin="round" />
      <Path d={curl(0, -18, 5, 3)} stroke={SIDE_COLOR[side]} strokeWidth={1.6} fill="none" strokeLinecap="round" />
      <Rect x={-20.5} y={-33} width={41} height={6.4} rx={2.4} fill={paint.gold} stroke={LINE} strokeWidth={1.4} />
    </G>
  );
});

const CookHead = memo(function CookHead({ side }: { side: Side }) {
  return (
    <G>
      <Circle cx={0} cy={-68} r={17} fill={SKIN} stroke={LINE} strokeWidth={1.8} />
      {/* hair: black for the young cook, grey under the kerchief for the old one */}
      {side === 1 ? (
        <G>
          <Path d="M 15 -76 Q 11 -88 -3 -87 Q -19 -86 -18.6 -68 Q -18.4 -59 -12 -54 Q -10 -60 -10 -66 Q -8 -77 4 -78 Q 11 -78.4 15 -76 Z" fill={HAIR} stroke={LINE} strokeWidth={1.2} strokeLinejoin="round" />
          <Path d="M -14 -70 Q -12 -80 -2 -83" stroke="#5f6f6c" strokeWidth={1.4} fill="none" strokeLinecap="round" />
        </G>
      ) : (
        <Path d="M -17 -74 Q -19 -60 -11 -54 Q -9 -62 -9 -74 Z" fill="#8f8b80" stroke={LINE} strokeWidth={1.2} strokeLinejoin="round" />
      )}
      <Ellipse cx={-10} cy={-66} rx={3.6} ry={4.4} fill="#e9b98d" stroke={LINE} strokeWidth={1.2} />
      <Circle cx={9} cy={-62} r={4} fill={paint.cinnabar} opacity={0.32} />
    </G>
  );
});

function Cook({
  side,
  t,
  hp,
  active,
  shield,
  aim,
  held,
  reaction,
}: {
  side: Side;
  t: number;
  hp: number;
  active: boolean;
  shield: boolean;
  aim: { angle: number; power: number; item: ItemId } | null;
  held: ItemId | null;
  reaction?: Reaction;
}) {
  const { x } = PLAYER_POS[side];
  const f = side === 1 ? 1 : -1;
  const down = hp <= 0;
  const since = reaction ? t - reaction.t0 : 99;
  const hurt = reaction?.kind === 'hurt' && since < 1.1;
  const happy = reaction?.kind === 'happy' && since < 1.3;
  const throwing = reaction?.kind === 'throw' && since < 0.35;

  let bob = Math.sin(t * 2.4 + side) * 1.6;
  let shakeX = 0;
  if (happy) bob -= Math.abs(Math.sin(since * 9)) * 9 * (1 - since / 1.3);
  if (hurt) shakeX = Math.sin(since * 70) * 4 * (1 - since / 1.1);
  const tilt = down ? -14 : hurt ? -6 * (1 - since / 1.1) : 0;

  // Arm angle in the cook's own frame: 0 points forward, positive turns down.
  let arm = 55 + Math.sin(t * 2.4 + side) * 4;
  if (aim) {
    const back = 180 - aim.angle;
    arm = 55 + (back + 20 - 55) * Math.min(1, 0.45 + aim.power * 0.8);
  } else if (throwing) {
    const k = since / 0.35;
    arm = 160 - 230 * easeOut(k);
  } else if (active && held) {
    arm = 120 + Math.sin(t * 3) * 6;
  }
  if (down) arm = 80;
  const blink = (t + side * 1.7) % 3.6 < 0.12;
  const sashSway = Math.sin(t * 2 + side * 1.3) * 1.6; // cloth ends and the beard
  const handItem = aim ? aim.item : !throwing && active && held ? held : null;

  return (
    <G transform={`translate(${x + shakeX} ${GROUND_Y + bob})`}>
      {active && !down && (
        <G>
          <Ellipse cx={0} cy={2} rx={44 + Math.sin(t * 4) * 4} ry={10} fill={paint.goldLight} opacity={0.6 + Math.sin(t * 4) * 0.15} />
          <Path
            d={`M -10 ${-128 + Math.sin(t * 5) * 4} L 10 ${-128 + Math.sin(t * 5) * 4} L 0 ${-114 + Math.sin(t * 5) * 4} Z`}
            fill={SIDE_COLOR[side]}
            stroke={paint.goldLight}
            strokeWidth={2.5}
          />
        </G>
      )}
      <Ellipse cx={0} cy={3} rx={28} ry={6} fill={paint.malachiteDeep} opacity={0.45} />
      <G transform={`scale(${f} 1) rotate(${tilt})`}>
        <CookBody side={side} />
        <Path d={`M 11 -28 q ${3 + sashSway} 7 ${1 + sashSway} 14 l 4 -1 q 2 -7 -1 -13 Z M 10 -28 q ${-3 + sashSway} 6 ${-4 + sashSway} 11 l 4 1 q 3 -6 3 -12 Z`} fill={paint.gold} stroke={LINE} strokeWidth={1.1} strokeLinejoin="round" />
        <Circle cx={11} cy={-29.8} r={3.3} fill={paint.goldLight} stroke={LINE} strokeWidth={1.2} />
        <CookHead side={side} />
        {down ? (
          <G stroke="#3b2a20" strokeWidth={2.2} strokeLinecap="round">
            <Line x1={1} y1={-74} x2={6} y2={-69} />
            <Line x1={6} y1={-74} x2={1} y2={-69} />
            <Line x1={9} y1={-74} x2={14} y2={-69} />
            <Line x1={14} y1={-74} x2={9} y2={-69} />
          </G>
        ) : hurt ? (
          <G stroke="#3b2a20" strokeWidth={2.2} strokeLinecap="round" fill="none">
            <Path d="M 1 -74 L 6 -71 L 1 -68" />
            <Path d="M 14 -74 L 9 -71 L 14 -68" />
          </G>
        ) : blink ? (
          <G stroke="#3b2a20" strokeWidth={2.2} strokeLinecap="round">
            <Line x1={1} y1={-70} x2={6} y2={-70} />
            <Line x1={9} y1={-70} x2={14} y2={-70} />
          </G>
        ) : (
          <G>
            <Ellipse cx={4} cy={-71} rx={2.6} ry={3.4} fill="#2b1d14" />
            <Ellipse cx={12} cy={-71} rx={2.6} ry={3.4} fill="#2b1d14" />
            <Circle cx={4.8} cy={-72.4} r={0.9} fill="#ffffff" />
            <Circle cx={12.8} cy={-72.4} r={0.9} fill="#ffffff" />
            {aim && (
              <G stroke="#3b2a20" strokeWidth={2} strokeLinecap="round">
                <Line x1={1} y1={-78} x2={7} y2={-76} />
                <Line x1={10} y1={-76} x2={16} y2={-78} />
              </G>
            )}
          </G>
        )}
        <Path d="M 15 -67 Q 19 -65 15 -63" stroke={LINE} strokeWidth={1.6} fill="none" strokeLinecap="round" />
        {side === 2 && !aim && <Path d="M 0 -77 Q 4 -80 7.5 -77.4 M 9.6 -77.4 Q 13 -80 16 -77" stroke="#7c776c" strokeWidth={2.4} strokeLinecap="round" fill="none" />}
        {hurt || down ? (
          <Ellipse cx={9} cy={-58} rx={3.4} ry={4} fill="#7a2a20" />
        ) : happy ? (
          <Path d="M 3 -60 Q 9 -52 15 -60 Z" fill="#7a2a20" />
        ) : aim ? (
          <Line x1={5} y1={-58} x2={13} y2={-59} stroke="#7a2a20" strokeWidth={2.2} strokeLinecap="round" />
        ) : (
          <Path d="M 4 -60 Q 9 -56 14 -60" stroke="#7a2a20" strokeWidth={2.2} fill="none" strokeLinecap="round" />
        )}
        {side === 2 && (
          <Path d="M 9 -61.6 Q 4 -63 0.4 -57.6 Q 5 -57.4 9 -59.6 Q 14 -57.4 18.6 -58.4 Q 15.4 -63 9 -61.6 Z" fill="#a8a396" stroke={LINE} strokeWidth={0.9} strokeLinejoin="round" />
        )}
        {hurt && <Path d="M 2 -78 Q 10 -84 16 -76 Q 20 -68 12 -66 Q 4 -66 2 -72 Z" fill={paint.cinnabar} opacity={0.9 * (1 - since / 1.1)} />}
        {/* headwear: a topknot tied with a ribbon, or a wrapped kerchief knotted at the back */}
        <G transform={`translate(0 ${side === 1 ? -84 : -87.5}) rotate(${Math.sin(t * 2.4 + side) * 2 + (down ? -20 : 0)})`}>
          {side === 1 ? (
            <G>
              <Path d={`M -7 -3 q -9 ${-1 + sashSway} -17 ${4 + sashSway * 2} l 3 4 q 8 -5 15 -4 Z M -7 -2 q -7 4 -11 ${11 + sashSway} l 5 1 q 3 -7 8 -9 Z`} fill={SIDE_COLOR[side]} stroke={LINE} strokeWidth={1.1} strokeLinejoin="round" />
              <Path d="M -11 -8 Q -13 -20 -2.5 -20.5 Q 8 -20 6.4 -8 Q 5 -1 -2.4 -1 Q -10 -1 -11 -8 Z" fill={HAIR} stroke={LINE} strokeWidth={1.2} />
              <Path d="M -7.6 -10 Q -7 -16.6 -1 -17" stroke="#5f6f6c" strokeWidth={1.4} fill="none" strokeLinecap="round" />
              <Path d="M -9 -3 Q -2.4 1 4.6 -3" stroke={LINE} strokeWidth={6} fill="none" strokeLinecap="round" />
              <Path d="M -9 -3 Q -2.4 1 4.6 -3" stroke={SIDE_COLOR[side]} strokeWidth={4} fill="none" strokeLinecap="round" />
            </G>
          ) : (
            <G>
              <Path d={`M -16 8 q -8 4 ${-9 + sashSway} 15 l 5 1 q 1 -7 7 -12 Z M -16 8 q -4 8 ${-2 + sashSway} 17 l 5 -1 q -2 -8 1 -14 Z`} fill={SIDE_COLOR[side]} stroke={LINE} strokeWidth={1.1} strokeLinejoin="round" />
              <Path d="M -18.4 9 Q -20 -13 -5 -15.6 Q 7 -17 10 -7 Q 17.6 -4 17 8 Q 0 0 -18.4 9 Z" fill={SIDE_COLOR[side]} stroke={LINE} strokeWidth={1.7} strokeLinejoin="round" />
              <Path d="M -12 -1 Q -8 -11 2 -12 M 10 -7 Q 4 -5 -2 1" stroke={paint.azuriteLight} strokeWidth={1.4} fill="none" strokeLinecap="round" />
              <Path d="M -18 8 Q 0 -1 16.8 7.4" stroke={LINE} strokeWidth={6} fill="none" strokeLinecap="round" />
              <Path d="M -18 8 Q 0 -1 16.8 7.4" stroke={paint.paper} strokeWidth={3.8} fill="none" strokeLinecap="round" />
              <Circle cx={-17} cy={8.6} r={3.4} fill={paint.paper} stroke={LINE} strokeWidth={1.2} />
            </G>
          )}
        </G>
        {/* throwing arm */}
        <G transform={`translate(8 -46) rotate(${arm})`}>
          <Line x1={12} y1={0} x2={23} y2={0} stroke={LINE} strokeWidth={9.4} />
          <Line x1={12} y1={0} x2={23} y2={0} stroke={SKIN} strokeWidth={6.6} />
          <Line x1={0} y1={0} x2={12} y2={0} stroke={LINE} strokeWidth={13} strokeLinecap="round" />
          <Line x1={0} y1={0} x2={12} y2={0} stroke={SIDE_COLOR[side]} strokeWidth={10} strokeLinecap="round" />
          <Line x1={13} y1={0} x2={17.4} y2={0} stroke={LINE} strokeWidth={14} />
          <Line x1={14} y1={0} x2={16.4} y2={0} stroke={paint.paper} strokeWidth={11.4} />
          <Circle cx={25} cy={0} r={5.5} fill={SKIN} stroke={LINE} strokeWidth={1.4} />
          {handItem && (
            <G transform={`translate(30 0) rotate(${-arm}) scale(0.72)`}>
              <ItemArt item={handItem} />
            </G>
          )}
        </G>
        {/* the old cook's goatee hangs in front of his arm */}
        {side === 2 && (
          <Path d={`M 2.5 -53.6 Q 9 -50 15 -54.6 Q 15.4 -45 ${9 + sashSway * 0.6} -38 Q 4 -44 2.5 -53.6 Z`} fill="#a8a396" stroke={LINE} strokeWidth={1.2} strokeLinejoin="round" />
        )}
        {shield && (
          <G transform="translate(-24 -36) rotate(-80) scale(1.25)">
            <LidArt />
            <Ellipse cx={-6} cy={-1} rx={5} ry={1.5} fill="#ffffff" opacity={0.4 + 0.4 * Math.sin(t * 4)} />
          </G>
        )}
      </G>
      {down && (
        <G transform={`translate(0 -112)`}>
          {[0, 1, 2].map((i) => {
            const a = t * 3 + (i * Math.PI * 2) / 3;
            return (
              <SvgText fontFamily={FONT} key={i} x={Math.cos(a) * 20} y={Math.sin(a) * 6} fontSize={14} fill={paint.gold} textAnchor="middle">
                ★
              </SvgText>
            );
          })}
        </G>
      )}
    </G>
  );
}

// ------------------------------------------------------------------ flight and effects

const TRAIL_COLOR: Record<ItemId, string> = {
  tomato: paint.cinnabar,
  fan: paint.cinnabar,
  lid: paint.cinnabar,
  triple: paint.cinnabar,
  melon: paint.malachite,
  chili: '#d9772b',
};

/** A brush stroke along the points: thin where it starts, as wide as `width` at the last one. */
function brush(pts: Point[], width: number): string {
  const left: string[] = [];
  const right: string[] = [];
  const n = pts.length - 1;
  for (let i = 0; i <= n; i++) {
    const [x0, y0] = pts[Math.max(0, i - 1)];
    const [x1, y1] = pts[Math.min(n, i + 1)];
    const len = Math.hypot(x1 - x0, y1 - y0) || 1;
    const h = (width / 2) * (i / n);
    const nx = (-(y1 - y0) / len) * h;
    const ny = ((x1 - x0) / len) * h;
    left.push(`${(pts[i][0] + nx).toFixed(1)} ${(pts[i][1] + ny).toFixed(1)}`);
    right.push(`${(pts[i][0] - nx).toFixed(1)} ${(pts[i][1] - ny).toFixed(1)}`);
  }
  return `M ${left.join(' L ')} L ${right.reverse().join(' L ')} Z`;
}

function Projectiles({ list, t }: { list: FlyingProjectile[]; t: number }) {
  return (
    <G>
      {list.map((p, i) => {
        const rot = p.item === 'chili' ? (Math.atan2(-p.vy, p.vx) * 180) / Math.PI : (t * 600 * (p.vx >= 0 ? 1 : -1)) % 360;
        const scale = p.item === 'melon' ? 1.15 : p.item === 'triple' ? 0.78 : 1;
        const art = p.item === 'fan' || p.item === 'lid' || p.item === 'triple' ? 'tomato' : p.item;
        const pts: Point[] = [...p.trail.map(([x, y]): Point => [x, sy(y)]), [p.x, sy(p.y)]];
        return (
          <G key={i}>
            {pts.length > 2 && (
              <G>
                <Path d={brush(pts, 20 * scale)} fill={TRAIL_COLOR[p.item]} opacity={0.55} />
                <Path d={brush(pts, 7 * scale)} fill={paint.goldLight} opacity={0.8} />
              </G>
            )}
            {p.item === 'chili' && (
              <Circle cx={p.x - p.vx * 0.03} cy={sy(p.y - p.vy * 0.03)} r={9 + Math.sin(t * 40) * 2} fill={paint.gold} opacity={0.6} />
            )}
            <G transform={`translate(${p.x} ${sy(p.y)}) rotate(${rot}) scale(${scale})`}>
              <ItemArt item={art} />
            </G>
          </G>
        );
      })}
    </G>
  );
}

const JUICE: Record<ItemId, string> = {
  tomato: paint.cinnabar,
  fan: paint.cinnabar,
  lid: paint.cinnabar,
  triple: paint.cinnabar,
  melon: '#d9503f',
  chili: '#d9772b',
};

/** An ink blot with uneven points, for the moment of impact. */
function blot(id: number, r: number): string {
  const n = 14;
  const at = (i: number) => {
    const a = (i / n) * Math.PI * 2;
    const d = r * (i % 2 ? 0.55 + rnd(id, i) * 0.15 : 0.85 + rnd(id, i) * 0.45);
    return [Math.cos(a) * d, Math.sin(a) * d];
  };
  const mid = (i: number) => {
    const [ax, ay] = at(i % n);
    const [bx, by] = at((i + 1) % n);
    return `${((ax + bx) / 2).toFixed(1)} ${((ay + by) / 2).toFixed(1)}`;
  };
  return `M ${mid(0)} ` + Array.from({ length: n }, (_, i) => `Q ${at((i + 1) % n).map((v) => v.toFixed(1)).join(' ')} ${mid(i + 1)}`).join(' ') + ' Z';
}

function EffectView({ e, t, layer }: { e: Effect; t: number; layer: 'decal' | 'fx' }) {
  const age = t - e.t0;
  if (layer === 'decal' && !e.decal) return null;
  const x = e.x;
  const y = sy(e.y);
  if (e.kind === 'water') {
    if (layer === 'decal') return null;
    const k = clamp01(age / 1.0);
    if (k >= 1) return null;
    return (
      <G>
        <Ellipse cx={x} cy={SEA_Y + 4} rx={12 + 50 * k} ry={3 + 8 * k} fill="none" stroke="#fffdf5" strokeWidth={3} opacity={1 - k} />
        {Array.from({ length: 12 }, (_, i) => {
          const vx = (rnd(e.id, i) - 0.5) * 140;
          const vy = -(220 + rnd(e.id, i + 20) * 200);
          const px = x + vx * age;
          const py = SEA_Y + vy * age + 520 * age * age;
          return py < SEA_Y + 6 ? <Circle key={i} cx={px} cy={py} r={2.5 + rnd(e.id, i + 40) * 3} fill="#fffdf5" stroke="#5f97a0" strokeWidth={1.2} opacity={1 - k * 0.6} /> : null;
        })}
      </G>
    );
  }
  if (e.kind === 'puff') {
    if (layer === 'decal') return null;
    const k = clamp01(age / 0.9);
    if (k >= 1) return null;
    return (
      <G>
        {Array.from({ length: 9 }, (_, i) => {
          const a = rnd(e.id, i) * Math.PI * 2;
          const d = 14 + 50 * easeOut(k) * (0.6 + rnd(e.id, i + 9) * 0.6);
          return <Circle key={i} cx={x + Math.cos(a) * d} cy={y + Math.sin(a) * d} r={10 + 10 * k} fill="#fffdf5" stroke="#5f97a0" strokeWidth={1.6} opacity={1 - k} />;
        })}
        <Circle cx={x} cy={y} r={8} fill={JUICE[e.item]} opacity={0.8 * (1 - k)} />
      </G>
    );
  }
  // splat and boom
  const big = e.kind === 'boom';
  const life = big ? 1.1 : 0.85;
  const k = clamp01(age / life);
  const decalK = clamp01(age / 3.2);
  if (decalK >= 1) return null;
  const color = JUICE[e.item];
  const drops = big ? 22 : 14;
  if (layer === 'decal') {
    return (
      <G opacity={0.75 * (1 - decalK)}>
        <Ellipse cx={x} cy={GROUND_Y + 2} rx={big ? 34 : 22} ry={big ? 7 : 5} fill={color} />
        <Circle cx={x - (big ? 30 : 20)} cy={GROUND_Y + 1} r={3} fill={color} />
        <Circle cx={x + (big ? 32 : 22)} cy={GROUND_Y + 3} r={2.5} fill={color} />
      </G>
    );
  }
  return (
    <G>
      {k < 1 && (
        <G>
          {big && <Circle cx={x} cy={y} r={30 + 90 * easeOut(k)} fill="url(#ct-flash)" opacity={1 - k} />}
          <Path d={blot(e.id, big ? 46 : 30)} transform={`translate(${x} ${y}) scale(${0.4 + 0.8 * easeOut(clamp01(k * 2.5))})`} fill={color} opacity={0.85 * (1 - k)} />
          <Circle cx={x} cy={y} r={10 + (big ? 80 : 50) * easeOut(k)} fill="none" stroke={paint.gold} strokeWidth={5 * (1 - k)} opacity={1 - k} />
          {Array.from({ length: drops }, (_, i) => {
            const a = -Math.PI * (0.05 + 0.9 * rnd(e.id, i));
            const v = (big ? 220 : 150) + rnd(e.id, i + 50) * (big ? 260 : 190);
            const px = x + Math.cos(a) * v * age;
            const py = y + Math.sin(a) * v * age + 700 * age * age;
            const r = (2.5 + rnd(e.id, i + 90) * 4) * (1 - k * 0.7);
            return <Circle key={i} cx={px} cy={py} r={r} fill={i % 4 === 0 && e.item === 'melon' ? paint.malachite : color} opacity={1 - k * 0.5} />;
          })}
          {/* seeds */}
          {Array.from({ length: 5 }, (_, i) => {
            const a = -Math.PI * (0.15 + 0.7 * rnd(e.id, i + 130));
            const v = 120 + rnd(e.id, i + 140) * 120;
            return (
              <Ellipse
                key={`s${i}`}
                cx={x + Math.cos(a) * v * age}
                cy={y + Math.sin(a) * v * age + 650 * age * age}
                rx={2.2}
                ry={1.3}
                fill={e.item === 'melon' ? paint.ink : paint.goldLight}
                opacity={1 - k}
              />
            );
          })}
        </G>
      )}
    </G>
  );
}

function Floats({ list, t }: { list: FloatText[]; t: number }) {
  return (
    <G>
      {list.map((f) => {
        const age = t - f.t0;
        const k = clamp01(age / 1.6);
        if (k >= 1) return null;
        const pop = age < 0.18 ? 0.5 + (age / 0.18) * 0.8 : 1.3 - Math.min(0.3, (age - 0.18) * 1.5);
        const rise = 46 * easeOut(k);
        const opacity = k < 0.7 ? 1 : 1 - (k - 0.7) / 0.3;
        return (
          <G key={f.id} transform={`translate(${f.x} ${f.y - rise}) scale(${pop})`} opacity={opacity}>
            <SvgText fontFamily={FONT} x={0} y={0} fontSize={f.size} fontWeight="bold" textAnchor="middle" stroke={paint.paper} strokeWidth={8} strokeLinejoin="round" fill={paint.paper}>
              {f.text}
            </SvgText>
            <SvgText fontFamily={FONT} x={0} y={0} fontSize={f.size} fontWeight="bold" textAnchor="middle" fill={f.color}>
              {f.text}
            </SvgText>
          </G>
        );
      })}
    </G>
  );
}

function AimGuide({ aim, wind, cloudHeight }: { aim: NonNullable<ArenaProps['aim']>; wind: number; cloudHeight: number }) {
  const pts = guidePath({ side: aim.side, angle: aim.angle, power: aim.power, wind, cloudHeight, item: aim.item });
  const { x } = PLAYER_POS[aim.side];
  // A horizontal power meter on the rock under the cook's feet.
  const barW = 110;
  const barX = x - barW / 2;
  const barY = GROUND_Y + 22;
  const fill = barW * aim.power;
  const hue = aim.power < 0.5 ? paint.malachiteLight : aim.power < 0.8 ? paint.gold : '#e2674c';
  return (
    <G>
      {pts.map(([px, py], i) => (
        <Circle key={i} cx={px} cy={sy(py)} r={Math.max(2, 6 - i * 0.35)} fill={paint.cinnabar} stroke={paint.paper} strokeWidth={1.8} opacity={1 - i / (pts.length + 4)} />
      ))}
      <Rect x={barX - 3} y={barY - 3} width={barW + 6} height={18} rx={9} fill={paint.night} stroke={paint.gold} strokeWidth={1.4} opacity={0.92} />
      <Rect x={barX} y={barY} width={Math.max(0, fill)} height={12} rx={6} fill={hue} />
      <Rect x={barX + 3} y={barY + 2} width={Math.max(0, fill - 6)} height={3} rx={1.5} fill="#ffffff" opacity={0.4} />
    </G>
  );
}

// ------------------------------------------------------------------ HUD

/** Where a part of the HUD goes: its corner in the arena's coordinates, its own scale, and pixels per unit. */
interface Placement {
  x: number;
  y: number;
  k: number;
  scale: number;
}
const placed = ({ x, y, k, scale }: Placement, box: { x: number; y: number; w: number; h: number }) => ({
  width: box.w * k * scale,
  height: box.h * k * scale,
  viewBox: `${box.x} ${box.y} ${box.w} ${box.h}`,
  style: { position: 'absolute', left: (x + box.x * k) * scale, top: (y + box.y * k) * scale } as const,
});

const PlayerPanel = memo(function PlayerPanel({
  x,
  y,
  k,
  scale,
  side,
  name,
  hp,
  lag,
  shield,
  items,
  active,
  timerFraction,
  timerSeconds,
  t,
}: {
  side: Side;
  name: string;
  hp: number;
  lag: number;
  shield: boolean;
  items?: Inventory;
  active: boolean;
  timerFraction: number | null;
  timerSeconds: number | null;
  t: number;
} & Placement) {
  const pw = 340;
  const x0 = 0;
  const left = side === 1;
  const ax = left ? x0 + 42 : x0 + pw - 42;
  const ay = 54;
  const barW = 236;
  const barX = left ? x0 + 82 : x0 + pw - 82 - barW;
  const frac = clamp01(hp / MAX_HP);
  const lagFrac = clamp01(lag / MAX_HP);
  const low = frac <= 0.3;
  const ringR = 30;
  const circ = 2 * Math.PI * ringR;
  const urgent = timerSeconds != null && timerSeconds <= 5;
  return (
    <Svg {...placed({ x, y, k, scale }, { x: -4, y: 8, w: pw + 8, h: 106 })}>
      <Defs>
        <LinearGradient id="ct-hp1" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#e2674c" />
          <Stop offset="1" stopColor="#ab2c1b" />
        </LinearGradient>
        <LinearGradient id="ct-hp2" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#5b9fc4" />
          <Stop offset="1" stopColor={paint.azurite} />
        </LinearGradient>
      </Defs>
      <Path d={plaque(x0, 12, pw, 88, 11)} fill={paint.night} opacity={0.86} />
      <Path d={plaque(x0 + 4, 16, pw - 8, 80, 10)} fill="none" stroke={active ? paint.goldLight : paint.gold} strokeWidth={active ? 2.6 : 1} opacity={active ? 1 : 0.55} />
      {/* avatar */}
      <Circle cx={ax} cy={ay} r={26} fill={SIDE_COLOR[side]} stroke={paint.gold} strokeWidth={1.6} />
      <G transform={`translate(${ax} ${ay}) scale(0.9)`}>
        <CookPortrait side={side} />
      </G>
      {active && timerFraction != null && (
        <G>
          <Circle cx={ax} cy={ay} r={ringR} fill="none" stroke="#ffffff" strokeWidth={5} opacity={0.2} />
          <Circle
            cx={ax}
            cy={ay}
            r={ringR}
            fill="none"
            stroke={urgent ? '#f0765c' : paint.goldLight}
            strokeWidth={5}
            strokeLinecap="round"
            strokeDasharray={`${circ * clamp01(timerFraction)} ${circ}`}
            transform={`rotate(-90 ${ax} ${ay})`}
          />
          {urgent && (
            <G transform={`translate(${ax} ${ay + 40}) scale(${1 + 0.15 * Math.sin(t * 12)})`}>
              <SvgText fontFamily={FONT} x={0} y={8} fontSize={22} fontWeight="bold" fill="#d9482f" textAnchor="middle" stroke="#ffffff" strokeWidth={4}>
                {timerSeconds}
              </SvgText>
              <SvgText fontFamily={FONT} x={0} y={8} fontSize={22} fontWeight="bold" fill="#d9482f" textAnchor="middle">
                {timerSeconds}
              </SvgText>
            </G>
          )}
        </G>
      )}
      <SvgText fontFamily={FONT} x={left ? barX : barX + barW} y={42} fontSize={21} fontWeight="bold" fill={paint.silkLight} textAnchor={left ? 'start' : 'end'}>
        {name}
      </SvgText>
      {/* HP bar: dark track, white trailing bar, coloured bar */}
      <Rect x={barX} y={52} width={barW} height={20} rx={4} fill="#000000" opacity={0.4} stroke={paint.gold} strokeWidth={1} />
      <Rect x={left ? barX : barX + barW * (1 - lagFrac)} y={52} width={barW * lagFrac} height={20} rx={4} fill={paint.goldLight} opacity={0.9} />
      <Rect
        x={left ? barX : barX + barW * (1 - frac)}
        y={52}
        width={barW * frac}
        height={20}
        rx={4}
        fill={`url(#ct-hp${side})`}
        opacity={low ? 0.75 + 0.25 * Math.sin(t * 8) : 1}
      />
      <Rect x={left ? barX + 6 : barX + barW * (1 - frac) + 6} y={55} width={Math.max(0, barW * frac - 12)} height={2} rx={1} fill="#ffffff" opacity={0.4} />
      <SvgText fontFamily={FONT} x={left ? barX + barW - 10 : barX + 10} y={68} fontSize={15} fontWeight="bold" fill="#ffffff" textAnchor={left ? 'end' : 'start'}>
        {hp}
      </SvgText>
      {/* remaining items and the shield */}
      <G>
        {(() => {
          const icons: { key: string; item: ItemId; on: boolean }[] = [];
          if (shield) icons.push({ key: 'shield', item: 'lid', on: true });
          for (const it of SPECIAL_ITEMS) icons.push({ key: it, item: it, on: (items?.[it] ?? 0) > 0 });
          return icons.map((ic, i) => {
            const cx = left ? barX + 10 + i * 24 : barX + barW - 10 - i * 24;
            return (
              <G key={ic.key} transform={`translate(${cx} 86) scale(0.5)`} opacity={ic.on ? 1 : 0.22}>
                {ic.key === 'shield' && <Circle cx={0} cy={0} r={20} fill={paint.goldLight} opacity={0.5 + 0.3 * Math.sin(t * 4)} />}
                <ItemArt item={ic.item} />
              </G>
            );
          });
        })()}
      </G>
    </Svg>
  );
});

function Pinwheel({ t, wind }: { t: number; wind: number }) {
  const rot = (t * wind * 9) % 360;
  return (
    <G transform={`translate(-76 50) rotate(${rot})`}>
      {[0, 90, 180, 270].map((a, i) => (
        <Path key={a} d="M 0 0 L 0 -16 Q 10 -12 8 -2 Z" fill={[paint.cinnabar, paint.gold, '#5b9fc4', paint.malachiteLight][i]} transform={`rotate(${a})`} />
      ))}
      <Circle cx={0} cy={0} r={2.5} fill="#ffffff" />
    </G>
  );
}

function WindGauge({ t, wind, ...at }: { t: number; wind: number } & Placement) {
  const level = windLevel(wind);
  const dir = Math.sign(wind);
  const cx = 0;
  const label = level === 0 ? '无风' : `${dir > 0 ? '向右' : '向左'}的风 ${level} 级`;
  return (
    <Svg {...placed(at, { x: -108, y: 8, w: 216, h: 84 })}>
      <Path d={plaque(cx - 104, 12, 208, 76, 11)} fill={paint.night} opacity={0.86} />
      <Path d={plaque(cx - 100, 16, 200, 68, 10)} fill="none" stroke={paint.gold} strokeWidth={1} opacity={0.55} />
      <Pinwheel t={t} wind={wind} />
      <SvgText fontFamily={FONT} x={cx + 14} y={43} fontSize={19} fontWeight="bold" fill={paint.silkLight} textAnchor="middle">
        {label}
      </SvgText>
      {Array.from({ length: 5 }, (_, i) => {
        // chevrons light up one after another in the wind's direction
        const pos = dir >= 0 ? i : 4 - i;
        const lit = i < level;
        const wave = 0.5 + 0.5 * Math.sin(t * (4 + level * 1.5) - (dir || 1) * pos * 1.2);
        const x = cx - 30 + pos * 22;
        return (
          <Path
            key={i}
            d={dir >= 0 ? 'M -5 -7 L 3 0 L -5 7' : 'M 5 -7 L -3 0 L 5 7'}
            transform={`translate(${x} 66)`}
            stroke={lit ? (level >= 4 ? '#ee8a5c' : paint.goldLight) : '#ffffff'}
            strokeWidth={4}
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
            opacity={lit ? 0.35 + 0.65 * wave : 0.15}
          />
        );
      })}
    </Svg>
  );
}

// ------------------------------------------------------------------ the arena

export function Arena(p: ArenaProps) {
  const showHud = p.hud !== 'none';
  const compact = p.width < 600 && !p.fixedRatio;
  const pad = compact && showHud ? COMPACT_PAD : 0;
  const size = { width: p.width, height: (p.width * (H + pad)) / W, pad };
  const t = p.t;

  // The whole picture shakes, slightly enlarged so that its edges stay out of sight.
  let shake: ViewStyle['transform'];
  if (p.shake) {
    const k = clamp01((t - p.shake.t0) / 0.45);
    if (k < 1) {
      const a = p.shake.amp * (1 - k) * (1 - k);
      const px = p.width / W;
      shake = [{ translateX: Math.sin(t * 73) * a * px }, { translateY: Math.cos(t * 61) * a * 0.6 * px }, { scale: 1 + a * 0.003 }];
    }
  }

  // HUD placement: along the top on wide screens; larger, in the extra sky, on phones held upright.
  const at = { k: compact ? 1.4 : 1, scale: p.width / W };
  const panelX: Record<Side, number> = compact ? { 1: 8, 2: W - 8 - 340 * at.k } : { 1: 14, 2: W - 14 - 340 };
  const lag = p.lagHp ?? p.hp;
  return (
    <View style={{ width: size.width, height: size.height, overflow: 'hidden' }}>
      <View style={{ ...LAYER, width: size.width, height: size.height, transform: shake }}>
        <Scenery {...size} />
        <Ambient {...size} t={Math.floor(t * AMBIENT_FPS) / AMBIENT_FPS} wind={p.wind} cloudHeight={Math.round(p.cloudHeight)} />
        <Svg width={size.width} height={size.height} viewBox={viewBox(pad)} style={LAYER}>
          <Defs>
            <RadialGradient id="ct-flash" cx="0.5" cy="0.5" r="0.5">
              <Stop offset="0" stopColor="#fffbe6" stopOpacity="1" />
              <Stop offset="0.5" stopColor={paint.goldLight} stopOpacity="0.8" />
              <Stop offset="1" stopColor={paint.cinnabar} stopOpacity="0" />
            </RadialGradient>
          </Defs>
          <Flag side={1} t={t} wind={p.wind} />
          <Flag side={2} t={t} wind={p.wind} />
          {p.effects?.map((e) => <EffectView key={`d${e.id}`} e={e} t={t} layer="decal" />)}
          {([1, 2] as Side[]).map((s) => (
            <Cook
              key={s}
              side={s}
              t={t}
              hp={p.hp[s]}
              active={p.activeSide === s}
              shield={!!p.shield?.[s]}
              aim={p.aim && p.aim.side === s ? p.aim : null}
              held={p.activeSide === s ? (p.heldItem ?? 'tomato') : null}
              reaction={p.reactions?.[s]}
            />
          ))}
          <WindStreaks t={t} wind={p.wind} />
          {p.aim && <AimGuide aim={p.aim} wind={p.wind} cloudHeight={p.cloudHeight} />}
          {p.projectiles && <Projectiles list={p.projectiles} t={t} />}
          {p.effects?.map((e) => <EffectView key={e.id} e={e} t={t} layer="fx" />)}
          <Floats list={p.floats ?? []} t={t} />
        </Svg>
      </View>
      {showHud &&
        ([1, 2] as Side[]).map((s) => {
          const active = p.activeSide === s;
          const shield = !!p.shield?.[s];
          const seconds = active ? (p.timerSeconds ?? null) : null;
          const pulses = shield || p.hp[s] <= MAX_HP * 0.3 || (seconds != null && seconds <= 5);
          return (
            <PlayerPanel
              key={s}
              {...at}
              x={panelX[s]}
              y={compact ? -6 : 0}
              side={s}
              name={p.names[s]}
              hp={p.hp[s]}
              lag={lag[s]}
              shield={shield}
              items={p.items?.[s]}
              active={active}
              timerFraction={active && p.timerFraction != null ? Math.round(p.timerFraction * 150) / 150 : null}
              timerSeconds={seconds}
              t={pulses ? t : 0}
            />
          );
        })}
      {showHud && <WindGauge {...at} x={W / 2} y={compact ? 112 : 0} t={t} wind={p.wind} />}
    </View>
  );
}
