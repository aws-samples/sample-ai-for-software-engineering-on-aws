import { memo } from 'react';
import { Platform } from 'react-native';
import Svg, { Circle, Defs, Ellipse, G, Line, LinearGradient, Path, RadialGradient, Rect, Stop, Text as SvgText } from 'react-native-svg';
import { ItemArt, LidArt, TomatoArt } from './art';
import { SPECIAL_ITEMS, type Inventory, type ItemId } from '../shared/items';
import { CLOUD, guidePath, ISLANDS, MAX_HP, MAX_WIND, PLAYER_POS, WORLD, type Point, type Side } from '../shared/physics';

// World coordinates have y pointing up (sea at y = 0). SVG's y points down.
const W = WORLD.width;
const H = WORLD.height;
const sy = (y: number) => H - y;
const SEA_Y = sy(30); // where the water surface is drawn
const GROUND_Y = sy(ISLANDS[1].top);

/** SVG text otherwise falls back to a serif font on the web. */
const FONT = Platform.OS === 'web' ? "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', 'Helvetica Neue', Arial, sans-serif" : undefined;

/** Extra sky added above the scene on narrow screens, where the HUD is drawn larger. */
const COMPACT_PAD = 190;

export const SIDE_COLOR: Record<Side, string> = { 1: '#e4473a', 2: '#2f7de1' };
const SIDE_LIGHT: Record<Side, string> = { 1: '#ff9a8b', 2: '#7cc0ff' };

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
  /** 'none' hides the player panels and the wind gauge (the home page's demo scene). */
  hud?: 'full' | 'none';
}

// ------------------------------------------------------------------ static layers

const Gradients = memo(function Gradients() {
  return (
    <Defs>
      <LinearGradient id="ct-sky" x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor="#1f4f8f" />
        <Stop offset="0.45" stopColor="#5aa6e6" />
        <Stop offset="0.8" stopColor="#bfe3f7" />
        <Stop offset="1" stopColor="#ffe2b8" />
      </LinearGradient>
      <RadialGradient id="ct-sunglow" cx="0.5" cy="0.5" r="0.5">
        <Stop offset="0" stopColor="#fff6d6" stopOpacity="0.95" />
        <Stop offset="0.35" stopColor="#ffe8a3" stopOpacity="0.45" />
        <Stop offset="1" stopColor="#ffe8a3" stopOpacity="0" />
      </RadialGradient>
      <LinearGradient id="ct-sea" x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor="#2fa8c9" />
        <Stop offset="1" stopColor="#0d4f86" />
      </LinearGradient>
      <LinearGradient id="ct-rock" x1="0" y1="0" x2="1" y2="1">
        <Stop offset="0" stopColor="#c48a55" />
        <Stop offset="0.6" stopColor="#8a5a34" />
        <Stop offset="1" stopColor="#5b3a22" />
      </LinearGradient>
      <LinearGradient id="ct-grass" x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor="#8ee05f" />
        <Stop offset="1" stopColor="#3f9b35" />
      </LinearGradient>
      <LinearGradient id="ct-pillar" x1="0" y1="0" x2="1" y2="0">
        <Stop offset="0" stopColor="#ffffff" />
        <Stop offset="0.7" stopColor="#eef4fb" />
        <Stop offset="1" stopColor="#c9d9ec" />
      </LinearGradient>
      <LinearGradient id="ct-hp1" x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor="#ff8f7f" />
        <Stop offset="1" stopColor="#d93a2b" />
      </LinearGradient>
      <LinearGradient id="ct-hp2" x1="0" y1="0" x2="0" y2="1">
        <Stop offset="0" stopColor="#82c4ff" />
        <Stop offset="1" stopColor="#2a6fd0" />
      </LinearGradient>
      <RadialGradient id="ct-vignette" cx="0.5" cy="0.45" r="0.75">
        <Stop offset="0.62" stopColor="#001022" stopOpacity="0" />
        <Stop offset="1" stopColor="#001022" stopOpacity="0.32" />
      </RadialGradient>
      <RadialGradient id="ct-flash" cx="0.5" cy="0.5" r="0.5">
        <Stop offset="0" stopColor="#fffbe0" stopOpacity="1" />
        <Stop offset="0.5" stopColor="#ffc94d" stopOpacity="0.7" />
        <Stop offset="1" stopColor="#ff7b00" stopOpacity="0" />
      </RadialGradient>
    </Defs>
  );
});

const Backdrop = memo(function Backdrop() {
  return (
    <G>
      <Rect x={0} y={-COMPACT_PAD} width={W} height={H + COMPACT_PAD} fill="url(#ct-sky)" />
      <Circle cx={640} cy={170} r={170} fill="url(#ct-sunglow)" />
      <Circle cx={640} cy={170} r={42} fill="#fff4cf" />
      <Circle cx={640} cy={170} r={34} fill="#fffaf0" />
      {/* distant islands in the haze */}
      <Path d={`M 0 ${SEA_Y} L 0 500 Q 60 470 120 492 Q 190 452 260 488 Q 330 470 380 ${SEA_Y} Z`} fill="#8fb9da" opacity={0.65} />
      <Path d={`M 600 ${SEA_Y} Q 660 478 720 486 Q 800 444 880 482 Q 950 462 1000 478 L 1000 ${SEA_Y} Z`} fill="#8fb9da" opacity={0.6} />
      <Path d={`M 300 ${SEA_Y} Q 380 508 460 512 Q 540 496 640 ${SEA_Y} Z`} fill="#a9cbe5" opacity={0.7} />
    </G>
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
  const bumps: string[] = [`M ${x1 - 12} ${top + 10}`];
  for (let x = x1 - 12; x < x2 + 12; x += 16) bumps.push(`Q ${x + 8} ${top - 7} ${x + 16} ${top}`);
  bumps.push(`L ${x2 + 12} ${top + 12} Q ${(x1 + x2) / 2} ${top + 22} ${x1 - 12} ${top + 10} Z`);
  const dir = side === 1 ? 1 : -1;
  const crateX = PLAYER_POS[side].x - dir * 46;
  return (
    <G>
      <Path d={rockPath(x1, x2)} fill="url(#ct-rock)" />
      {/* rock strata and cracks */}
      <Path d={`M ${x1 + 10} ${top + 34} Q ${(x1 + x2) / 2} ${top + 44} ${x2 - 6} ${top + 30}`} stroke="#6b4426" strokeWidth={3} fill="none" opacity={0.5} />
      <Path d={`M ${x1 + 24} ${top + 70} Q ${(x1 + x2) / 2} ${top + 80} ${x2 - 20} ${top + 66}`} stroke="#6b4426" strokeWidth={3} fill="none" opacity={0.4} />
      <Path d={`M ${x1 + 60} ${top + 92} L ${x1 + 72} ${top + 110} L ${x1 + 66} ${top + 124}`} stroke="#4a2e19" strokeWidth={2} fill="none" opacity={0.5} />
      <Ellipse cx={x1 + 40} cy={top + 50} rx={10} ry={6} fill="#d9a06b" opacity={0.5} />
      <Ellipse cx={x2 - 46} cy={top + 84} rx={8} ry={5} fill="#d9a06b" opacity={0.45} />
      {/* hanging vines */}
      <Path d={`M ${x1 + 6} ${top + 8} Q ${x1} ${top + 30} ${x1 + 8} ${top + 48}`} stroke="#3f9b35" strokeWidth={4} fill="none" strokeLinecap="round" />
      <Path d={`M ${x2 - 14} ${top + 8} Q ${x2 - 6} ${top + 26} ${x2 - 12} ${top + 40}`} stroke="#3f9b35" strokeWidth={4} fill="none" strokeLinecap="round" />
      {/* grass cap */}
      <Path d={bumps.join(' ')} fill="url(#ct-grass)" />
      <Path d={`M ${x1 - 8} ${top + 12} Q ${(x1 + x2) / 2} ${top + 22} ${x2 + 8} ${top + 12}`} stroke="#2f7d29" strokeWidth={3} fill="none" opacity={0.6} />
      {[0.18, 0.42, 0.66, 0.86].map((f, i) => {
        const x = x1 + (x2 - x1) * f;
        return <Path key={i} d={`M ${x - 5} ${top} L ${x - 2} ${top - 9} L ${x} ${top} L ${x + 3} ${top - 11} L ${x + 5} ${top}`} fill="#5cbf45" />;
      })}
      {/* a crate of ammunition behind the cook */}
      <G transform={`translate(${crateX} ${top - 2})`}>
        <Rect x={-16} y={-20} width={32} height={20} rx={3} fill="#b7793f" stroke="#7a4e25" strokeWidth={2} />
        <Line x1={-16} y1={-10} x2={16} y2={-10} stroke="#7a4e25" strokeWidth={2} />
        <G transform="translate(-7 -22) scale(0.55)">
          <TomatoArt />
        </G>
        <G transform="translate(7 -23) scale(0.55)">
          <TomatoArt />
        </G>
        <G transform="translate(0 -27) scale(0.55)">
          <TomatoArt />
        </G>
      </G>
    </G>
  );
});

const Pillar = memo(function Pillar({ height }: { height: number }) {
  const { x1, x2 } = CLOUD;
  const top = sy(height);
  const mid = (x1 + x2) / 2;
  const blobs: { x: number; y: number; r: number }[] = [];
  for (let y = top + 52, i = 0; y < SEA_Y + 10; y += 30, i++) {
    blobs.push({ x: i % 2 ? x2 - 4 : x1 + 4, y, r: 18 + rnd(i, 3) * 6 });
  }
  const cap = [
    { x: x1 + 12, y: top + 28, r: 24 },
    { x: x2 - 12, y: top + 30, r: 22 },
    { x: mid, y: top + 24, r: 24 },
  ];
  return (
    <G>
      <Rect x={x1} y={top + 24} width={x2 - x1} height={SEA_Y - top - 10} fill="url(#ct-pillar)" />
      {[...blobs, ...cap].map((b, i) => (
        <Circle key={`s${i}`} cx={b.x + 3} cy={b.y + 4} r={b.r} fill="#bccfe4" />
      ))}
      {[...blobs, ...cap].map((b, i) => (
        <Circle key={`w${i}`} cx={b.x} cy={b.y} r={b.r} fill="#ffffff" />
      ))}
      {cap.map((b, i) => (
        <Circle key={`h${i}`} cx={b.x - b.r * 0.3} cy={b.y - b.r * 0.35} r={b.r * 0.35} fill="#ffffff" opacity={0.9} />
      ))}
      <Ellipse cx={mid} cy={SEA_Y + 4} rx={48} ry={7} fill="#ffffff" opacity={0.55} />
    </G>
  );
});

// ------------------------------------------------------------------ animated layers

function Rays({ t }: { t: number }) {
  return (
    <G transform={`translate(640 170) rotate(${(t * 4) % 360})`} opacity={0.12}>
      {Array.from({ length: 12 }, (_, i) => (
        <Path key={i} d="M -9 -50 L 0 -260 L 9 -50 Z" fill="#fff6d0" transform={`rotate(${i * 30})`} />
      ))}
    </G>
  );
}

function SkyCloud({ x, y, s, o }: { x: number; y: number; s: number; o: number }) {
  return (
    <G transform={`translate(${x} ${y}) scale(${s})`} opacity={o}>
      <Ellipse cx={0} cy={12} rx={70} ry={16} fill="#dcebf7" />
      <Circle cx={-34} cy={2} r={22} fill="#ffffff" />
      <Circle cx={-4} cy={-10} r={30} fill="#ffffff" />
      <Circle cx={30} cy={0} r={22} fill="#ffffff" />
      <Ellipse cx={0} cy={12} rx={62} ry={12} fill="#ffffff" />
    </G>
  );
}

function SkyClouds({ t, wind }: { t: number; wind: number }) {
  const layers = [
    { y: 128, s: 0.9, o: 0.85, base: 120, v: 0.18 },
    { y: 215, s: 0.6, o: 0.7, base: 620, v: 0.12 },
    { y: 290, s: 0.75, o: 0.75, base: 860, v: 0.15 },
    { y: 170, s: 0.5, o: 0.55, base: 380, v: 0.09 },
  ];
  const span = W + 320;
  return (
    <G>
      {layers.map((l, i) => {
        const v = 4 + wind * l.v * 6;
        return <SkyCloud key={i} x={mod(l.base + t * v, span) - 160} y={l.y} s={l.s} o={l.o} />;
      })}
    </G>
  );
}

function Birds({ t, wind }: { t: number; wind: number }) {
  const span = W + 200;
  return (
    <G>
      {[0, 1].map((i) => {
        const x = mod(200 + i * 380 + t * (22 + wind * 0.2), span) - 100;
        const y = 240 + i * 40 + Math.sin(t * 0.8 + i) * 12;
        const flap = Math.sin(t * 9 + i * 2);
        return (
          <Path
            key={i}
            d={`M ${x - 9} ${y} Q ${x - 4} ${y - 6 * flap} ${x} ${y} Q ${x + 4} ${y - 6 * flap} ${x + 9} ${y}`}
            stroke="#24405e"
            strokeWidth={2.2}
            fill="none"
            strokeLinecap="round"
            opacity={0.55}
          />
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
    out.push(
      <Path
        key={i}
        d={`M ${tail} ${y} Q ${(head + tail) / 2} ${y - 6 + wob} ${head} ${y}`}
        stroke="#ffffff"
        strokeWidth={1.6 + rnd(i, 4) * 1.6}
        strokeLinecap="round"
        fill="none"
        opacity={(0.18 + 0.5 * strength) * edge}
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
          <Path d="M -7 0 Q 0 -6 7 0 Q 0 6 -7 0 Z" fill={i % 2 ? '#7bc950' : '#e8a33d'} />
          <Line x1={-7} y1={0} x2={7} y2={0} stroke="#3c6e1f" strokeWidth={1} />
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

function Sea({ t, wind }: { t: number; wind: number }) {
  const push = (wind / MAX_WIND) * 0.8;
  return (
    <G>
      <Rect x={0} y={SEA_Y - 4} width={W} height={H - SEA_Y + 4} fill="url(#ct-sea)" />
      <Path d={wavePath(SEA_Y - 6, 3.5, 140, t * (1.4 + push))} fill="#4cc3dd" opacity={0.7} />
      <Path d={wavePath(SEA_Y + 2, 4, 110, -t * 1.1 + 1.7)} fill="#2491bb" opacity={0.85} />
      <Path d={wavePath(SEA_Y + 14, 3, 90, t * (1.8 + push) + 3)} fill="#13679f" opacity={0.9} />
      {Array.from({ length: 9 }, (_, i) => {
        const x = mod(i * 117 + t * (14 + wind * 0.3), W + 40) - 20;
        const k = 0.5 + 0.5 * Math.sin(t * 2 + i * 1.3);
        return <Ellipse key={i} cx={x} cy={SEA_Y + 8 + (i % 3) * 7} rx={10 + k * 8} ry={1.6} fill="#ffffff" opacity={0.35 * k} />;
      })}
      {/* foam where the islands meet the sea */}
      {([1, 2] as Side[]).map((s) => {
        const mid = (ISLANDS[s].x1 + ISLANDS[s].x2) / 2;
        const k = Math.sin(t * 2.2 + s);
        return <Ellipse key={s} cx={mid} cy={SEA_Y + 12} rx={78 + k * 6} ry={6} fill="#ffffff" opacity={0.45 + 0.15 * k} />;
      })}
    </G>
  );
}

function Palm({ side, t, wind }: { side: Side; t: number; wind: number }) {
  const x = side === 1 ? ISLANDS[1].x1 + 18 : ISLANDS[2].x2 - 18;
  const lean = side === 1 ? -6 : 6;
  const sway = (wind / MAX_WIND) * 14 + Math.sin(t * 1.7 + side) * (2 + Math.abs(wind) / 30);
  return (
    <G transform={`translate(${x} ${GROUND_Y + 2})`}>
      <Path d={`M -4 0 Q ${lean - 4} -40 ${lean} -84 L ${lean + 6} -84 Q ${lean + 4} -40 5 0 Z`} fill="#9c6a3c" />
      {[-70, -50, -30].map((y, i) => (
        <Line key={i} x1={lean * ((-y) / 84) - 4} y1={y} x2={lean * ((-y) / 84) + 5} y2={y + 2} stroke="#7a4e25" strokeWidth={2} />
      ))}
      <G transform={`translate(${lean + 3} -86) rotate(${sway})`}>
        {[-150, -110, -70, -30, 10].map((a, i) => (
          <Path
            key={i}
            d="M 0 0 Q 22 -14 46 4 Q 24 -4 0 4 Z"
            fill={i % 2 ? '#3f9b35' : '#56b847'}
            transform={`rotate(${a + Math.sin(t * 2.3 + i) * 3})`}
          />
        ))}
        <Circle cx={-3} cy={4} r={5} fill="#6b4426" />
        <Circle cx={4} cy={5} r={5} fill="#7a4e25" />
      </G>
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
      <Line x1={px} y1={GROUND_Y + 2} x2={px} y2={top - 6} stroke="#5c4033" strokeWidth={3} strokeLinecap="round" />
      <Circle cx={px} cy={top - 7} r={3.5} fill="#ffd43b" />
      <Path d={d} fill={SIDE_COLOR[side]} />
      <Path d={d} fill="#ffffff" opacity={0.15} transform={`translate(0 ${-3})`} />
    </G>
  );
}

// ------------------------------------------------------------------ the cooks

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
  const handItem = aim ? aim.item : !throwing && active && held ? held : null;

  return (
    <G transform={`translate(${x + shakeX} ${GROUND_Y + bob})`}>
      {active && !down && (
        <G>
          <Ellipse cx={0} cy={2} rx={44 + Math.sin(t * 4) * 4} ry={10} fill="#fff3a3" opacity={0.55 + Math.sin(t * 4) * 0.15} />
          <Path
            d={`M -10 ${-128 + Math.sin(t * 5) * 4} L 10 ${-128 + Math.sin(t * 5) * 4} L 0 ${-114 + Math.sin(t * 5) * 4} Z`}
            fill={SIDE_COLOR[side]}
            stroke="#ffffff"
            strokeWidth={2.5}
          />
        </G>
      )}
      <Ellipse cx={0} cy={3} rx={28} ry={6} fill="#1d3b1a" opacity={0.3} />
      <G transform={`scale(${f} 1) rotate(${tilt})`}>
        {/* legs */}
        <Rect x={-12} y={-18} width={9} height={18} rx={4} fill="#34385a" />
        <Rect x={3} y={-18} width={9} height={18} rx={4} fill="#34385a" />
        <Ellipse cx={-6} cy={-1} rx={8} ry={4} fill="#22243a" />
        <Ellipse cx={10} cy={-1} rx={8} ry={4} fill="#22243a" />
        {/* back arm */}
        <Path d="M -14 -46 Q -24 -34 -20 -22" stroke="#f4f4f4" strokeWidth={9} strokeLinecap="round" fill="none" />
        <Circle cx={-20} cy={-21} r={5} fill="#ffd8b5" />
        {/* jacket and apron */}
        <Path d="M -20 -16 Q -23 -40 -16 -52 Q 0 -60 16 -52 Q 23 -40 20 -16 Z" fill="#ffffff" stroke="#d5dbe3" strokeWidth={2} />
        <Path d="M -16 -38 L 16 -38 L 18 -16 L -18 -16 Z" fill={SIDE_COLOR[side]} />
        <Path d="M -16 -38 L 16 -38" stroke={SIDE_LIGHT[side]} strokeWidth={3} />
        <Rect x={-6} y={-32} width={12} height={8} rx={2} fill={SIDE_LIGHT[side]} opacity={0.7} />
        <Circle cx={-5} cy={-46} r={1.8} fill="#9aa5b1" />
        <Circle cx={5} cy={-46} r={1.8} fill="#9aa5b1" />
        {/* neck scarf */}
        <Path d="M -9 -53 Q 0 -48 9 -53 L 7 -49 Q 0 -45 -7 -49 Z" fill={SIDE_COLOR[side]} />
        {/* head */}
        <Circle cx={0} cy={-68} r={17} fill="#ffd8b5" stroke="#d9a47a" strokeWidth={1.5} />
        <Circle cx={-14} cy={-68} r={4} fill="#f5c39a" />
        <Circle cx={9} cy={-62} r={4} fill="#ff9e9e" opacity={0.55} />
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
        <Path d="M 15 -67 Q 19 -65 15 -63" stroke="#d9a47a" strokeWidth={2} fill="none" strokeLinecap="round" />
        {side === 2 && <Path d="M 6 -61 Q 10 -64 14 -61 Q 17 -60 19 -62 Q 18 -57 13 -58 Q 10 -59 6 -57 Q 3 -58 6 -61 Z" fill="#4a2e19" />}
        {hurt || down ? (
          <Ellipse cx={9} cy={-58} rx={3.4} ry={4} fill="#7a2a20" />
        ) : happy ? (
          <Path d="M 3 -60 Q 9 -52 15 -60 Z" fill="#7a2a20" />
        ) : aim ? (
          <Line x1={5} y1={-58} x2={13} y2={-59} stroke="#7a2a20" strokeWidth={2.2} strokeLinecap="round" />
        ) : (
          <Path d="M 4 -60 Q 9 -56 14 -60" stroke="#7a2a20" strokeWidth={2.2} fill="none" strokeLinecap="round" />
        )}
        {hurt && <Path d="M 2 -78 Q 10 -84 16 -76 Q 20 -68 12 -66 Q 4 -66 2 -72 Z" fill="#e8392b" opacity={0.85 * (1 - since / 1.1)} />}
        {/* chef hat */}
        <G transform={`translate(0 ${-84}) rotate(${Math.sin(t * 2.4 + side) * 2 + (down ? -20 : 0)})`}>
          <Rect x={-14} y={-6} width={28} height={9} rx={2} fill="#ffffff" stroke="#d5dbe3" strokeWidth={1.5} />
          <Circle cx={-9} cy={-13} r={10} fill="#ffffff" stroke="#d5dbe3" strokeWidth={1.5} />
          <Circle cx={9} cy={-13} r={10} fill="#ffffff" stroke="#d5dbe3" strokeWidth={1.5} />
          <Circle cx={0} cy={side === 2 ? -22 : -19} r={12} fill="#ffffff" stroke="#d5dbe3" strokeWidth={1.5} />
          <Rect x={-13} y={-6} width={26} height={4} fill="#ffffff" />
        </G>
        {/* throwing arm */}
        <G transform={`translate(8 -46) rotate(${arm})`}>
          <Line x1={0} y1={0} x2={22} y2={0} stroke="#f4f4f4" strokeWidth={9} strokeLinecap="round" />
          <Circle cx={24} cy={0} r={5.5} fill="#ffd8b5" />
          {handItem && (
            <G transform={`translate(30 0) rotate(${-arm}) scale(0.72)`}>
              <ItemArt item={handItem} />
            </G>
          )}
        </G>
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
              <SvgText fontFamily={FONT} key={i} x={Math.cos(a) * 20} y={Math.sin(a) * 6} fontSize={14} fill="#ffd43b" textAnchor="middle">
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
  tomato: '#ff7a66',
  fan: '#ff7a66',
  lid: '#ff7a66',
  triple: '#ff8f7a',
  melon: '#8ce99a',
  chili: '#ffa94d',
};

function Projectiles({ list, t }: { list: FlyingProjectile[]; t: number }) {
  return (
    <G>
      {list.map((p, i) => {
        const n = p.trail.length;
        const rot = p.item === 'chili' ? (Math.atan2(-p.vy, p.vx) * 180) / Math.PI : (t * 600 * (p.vx >= 0 ? 1 : -1)) % 360;
        const scale = p.item === 'melon' ? 1.15 : p.item === 'triple' ? 0.78 : 1;
        const art = p.item === 'fan' || p.item === 'lid' || p.item === 'triple' ? 'tomato' : p.item;
        return (
          <G key={i}>
            {p.trail.map(([x, y], j) => (
              <Circle key={j} cx={x} cy={sy(y)} r={2 + (6 * (j + 1)) / n} fill={TRAIL_COLOR[p.item]} opacity={(0.55 * (j + 1)) / n} />
            ))}
            {p.item === 'chili' && (
              <Circle cx={p.x - p.vx * 0.03} cy={sy(p.y - p.vy * 0.03)} r={9 + Math.sin(t * 40) * 2} fill="#ffd43b" opacity={0.55} />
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
  tomato: '#e8392b',
  fan: '#e8392b',
  lid: '#e8392b',
  triple: '#ef4a36',
  melon: '#ff5d73',
  chili: '#ff7a1a',
};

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
        <Ellipse cx={x} cy={SEA_Y + 4} rx={12 + 50 * k} ry={3 + 8 * k} fill="none" stroke="#ffffff" strokeWidth={3} opacity={1 - k} />
        {Array.from({ length: 12 }, (_, i) => {
          const vx = (rnd(e.id, i) - 0.5) * 140;
          const vy = -(220 + rnd(e.id, i + 20) * 200);
          const px = x + vx * age;
          const py = SEA_Y + vy * age + 520 * age * age;
          return py < SEA_Y + 6 ? <Circle key={i} cx={px} cy={py} r={2.5 + rnd(e.id, i + 40) * 3} fill="#e3f6ff" opacity={1 - k * 0.6} /> : null;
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
          return <Circle key={i} cx={x + Math.cos(a) * d} cy={y + Math.sin(a) * d} r={10 + 10 * k} fill="#ffffff" opacity={0.9 * (1 - k)} />;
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
          <Circle cx={x} cy={y} r={10 + (big ? 80 : 50) * easeOut(k)} fill="none" stroke={color} strokeWidth={4 * (1 - k)} opacity={1 - k} />
          {Array.from({ length: drops }, (_, i) => {
            const a = -Math.PI * (0.05 + 0.9 * rnd(e.id, i));
            const v = (big ? 220 : 150) + rnd(e.id, i + 50) * (big ? 260 : 190);
            const px = x + Math.cos(a) * v * age;
            const py = y + Math.sin(a) * v * age + 700 * age * age;
            const r = (2.5 + rnd(e.id, i + 90) * 4) * (1 - k * 0.7);
            return <Circle key={i} cx={px} cy={py} r={r} fill={i % 4 === 0 && e.item === 'melon' ? '#2b8a3e' : color} opacity={1 - k * 0.5} />;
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
                fill={e.item === 'melon' ? '#212529' : '#ffe8a3'}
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
            <SvgText fontFamily={FONT} x={0} y={0} fontSize={f.size} fontWeight="bold" textAnchor="middle" stroke="#ffffff" strokeWidth={7} strokeLinejoin="round" fill="#ffffff">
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
  const hue = aim.power < 0.5 ? '#51cf66' : aim.power < 0.8 ? '#fcc419' : '#ff6b6b';
  return (
    <G>
      {pts.map(([px, py], i) => (
        <Circle key={i} cx={px} cy={sy(py)} r={Math.max(2, 6 - i * 0.35)} fill="#ffffff" stroke="#1b2b3a" strokeWidth={1.5} opacity={1 - i / (pts.length + 4)} />
      ))}
      <Rect x={barX - 3} y={barY - 3} width={barW + 6} height={18} rx={9} fill="#0b1e33" opacity={0.6} />
      <Rect x={barX} y={barY} width={Math.max(0, fill)} height={12} rx={6} fill={hue} />
      <Rect x={barX + 3} y={barY + 2} width={Math.max(0, fill - 6)} height={3} rx={1.5} fill="#ffffff" opacity={0.4} />
    </G>
  );
}

// ------------------------------------------------------------------ HUD

function Panel({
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
}) {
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
    <G>
      <Rect x={x0} y={12} width={pw} height={88} rx={22} fill="#0b1e33" opacity={0.55} />
      <Rect x={x0 + 1} y={13} width={pw - 2} height={86} rx={21} fill="none" stroke={active ? SIDE_LIGHT[side] : '#ffffff'} strokeWidth={active ? 2.5 : 1} opacity={active ? 0.9 : 0.2} />
      {/* avatar */}
      <Circle cx={ax} cy={ay} r={26} fill={SIDE_COLOR[side]} />
      <Circle cx={ax} cy={ay + 4} r={14} fill="#ffd8b5" />
      <Circle cx={ax - 7} cy={ay - 12} r={8} fill="#ffffff" />
      <Circle cx={ax + 7} cy={ay - 12} r={8} fill="#ffffff" />
      <Circle cx={ax} cy={ay - 16} r={9} fill="#ffffff" />
      <Circle cx={ax - 4} cy={ay + 3} r={1.8} fill="#2b1d14" />
      <Circle cx={ax + 4} cy={ay + 3} r={1.8} fill="#2b1d14" />
      {active && timerFraction != null && (
        <G>
          <Circle cx={ax} cy={ay} r={ringR} fill="none" stroke="#ffffff" strokeWidth={5} opacity={0.2} />
          <Circle
            cx={ax}
            cy={ay}
            r={ringR}
            fill="none"
            stroke={urgent ? '#ff6b6b' : '#ffd43b'}
            strokeWidth={5}
            strokeLinecap="round"
            strokeDasharray={`${circ * clamp01(timerFraction)} ${circ}`}
            transform={`rotate(-90 ${ax} ${ay})`}
          />
          {urgent && (
            <G transform={`translate(${ax} ${ay + 40}) scale(${1 + 0.15 * Math.sin(t * 12)})`}>
              <SvgText fontFamily={FONT} x={0} y={8} fontSize={22} fontWeight="bold" fill="#ff6b6b" textAnchor="middle" stroke="#ffffff" strokeWidth={4}>
                {timerSeconds}
              </SvgText>
              <SvgText fontFamily={FONT} x={0} y={8} fontSize={22} fontWeight="bold" fill="#ff6b6b" textAnchor="middle">
                {timerSeconds}
              </SvgText>
            </G>
          )}
        </G>
      )}
      <SvgText fontFamily={FONT} x={left ? barX : barX + barW} y={42} fontSize={21} fontWeight="bold" fill="#ffffff" textAnchor={left ? 'start' : 'end'}>
        {name}
      </SvgText>
      {/* HP bar: dark track, white trailing bar, coloured bar */}
      <Rect x={barX} y={52} width={barW} height={20} rx={10} fill="#000000" opacity={0.35} />
      <Rect x={left ? barX : barX + barW * (1 - lagFrac)} y={52} width={barW * lagFrac} height={20} rx={10} fill="#fff3bf" opacity={0.9} />
      <Rect
        x={left ? barX : barX + barW * (1 - frac)}
        y={52}
        width={barW * frac}
        height={20}
        rx={10}
        fill={`url(#ct-hp${side})`}
        opacity={low ? 0.75 + 0.25 * Math.sin(t * 8) : 1}
      />
      <Rect x={left ? barX + 6 : barX + barW * (1 - frac) + 6} y={55} width={Math.max(0, barW * frac - 12)} height={5} rx={2.5} fill="#ffffff" opacity={0.35} />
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
                {ic.key === 'shield' && <Circle cx={0} cy={0} r={20} fill="#74c0fc" opacity={0.5 + 0.3 * Math.sin(t * 4)} />}
                <ItemArt item={ic.item} />
              </G>
            );
          });
        })()}
      </G>
    </G>
  );
}

function Pinwheel({ t, wind }: { t: number; wind: number }) {
  const rot = (t * wind * 9) % 360;
  return (
    <G transform={`translate(-76 50) rotate(${rot})`}>
      {[0, 90, 180, 270].map((a, i) => (
        <Path key={a} d="M 0 0 L 0 -16 Q 10 -12 8 -2 Z" fill={['#ff6b6b', '#ffd43b', '#4dabf7', '#69db7c'][i]} transform={`rotate(${a})`} />
      ))}
      <Circle cx={0} cy={0} r={2.5} fill="#ffffff" />
    </G>
  );
}

function WindGauge({ t, wind }: { t: number; wind: number }) {
  const level = windLevel(wind);
  const dir = Math.sign(wind);
  const cx = 0;
  const label = level === 0 ? 'No wind' : `Wind ${level} ${dir > 0 ? 'right' : 'left'}`;
  return (
    <G>
      <Rect x={cx - 104} y={14} width={208} height={74} rx={22} fill="#0b1e33" opacity={0.55} />
      <Pinwheel t={t} wind={wind} />
      <SvgText fontFamily={FONT} x={cx + 14} y={43} fontSize={19} fontWeight="bold" fill="#ffffff" textAnchor="middle">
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
            stroke={lit ? (level >= 4 ? '#ffa94d' : '#a5d8ff') : '#ffffff'}
            strokeWidth={4}
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
            opacity={lit ? 0.35 + 0.65 * wave : 0.15}
          />
        );
      })}
    </G>
  );
}

// ------------------------------------------------------------------ the arena

export function Arena(p: ArenaProps) {
  const showHud = p.hud !== 'none';
  const compact = p.width < 600;
  const pad = compact && showHud ? COMPACT_PAD : 0;
  const height = (p.width * (H + pad)) / W;
  // HUD placement: along the top on wide screens; larger, in the extra sky, on phones.
  const k = compact ? 1.4 : 1;
  const panelAt: Record<Side, string> = compact
    ? { 1: `translate(8 ${-pad - 6}) scale(${k})`, 2: `translate(${W - 8 - 340 * k} ${-pad - 6}) scale(${k})` }
    : { 1: 'translate(14 0)', 2: `translate(${W - 14 - 340} 0)` };
  const gaugeAt = compact ? `translate(${W / 2} ${-pad + 112}) scale(${k})` : `translate(${W / 2} 0)`;
  const t = p.t;
  let sx = 0;
  let syy = 0;
  if (p.shake) {
    const k = clamp01((t - p.shake.t0) / 0.45);
    if (k < 1) {
      const a = p.shake.amp * (1 - k) * (1 - k);
      sx = Math.sin(t * 73) * a;
      syy = Math.cos(t * 61) * a * 0.6;
    }
  }
  const lag = p.lagHp ?? p.hp;
  return (
    <Svg width={p.width} height={height} viewBox={`0 ${-pad} ${W} ${H + pad}`}>
      <Gradients />
      <G transform={`translate(${sx} ${syy})`}>
        <Backdrop />
        <Rays t={t} />
        <SkyClouds t={t} wind={p.wind} />
        <Birds t={t} wind={p.wind} />
        <Pillar height={Math.round(p.cloudHeight)} />
        <Sea t={t} wind={p.wind} />
        <IslandBody side={1} />
        <IslandBody side={2} />
        <Palm side={1} t={t} wind={p.wind} />
        <Palm side={2} t={t} wind={p.wind} />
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
      </G>
      <Rect x={0} y={-pad} width={W} height={H + pad} fill="url(#ct-vignette)" />
      {showHud && (
        <G>
      <G transform={panelAt[1]}>
      <Panel
        side={1}
        name={p.names[1]}
        hp={p.hp[1]}
        lag={lag[1]}
        shield={!!p.shield?.[1]}
        items={p.items?.[1]}
        active={p.activeSide === 1}
        timerFraction={p.timerFraction ?? null}
        timerSeconds={p.timerSeconds ?? null}
        t={t}
      />
      </G>
      <G transform={panelAt[2]}>
      <Panel
        side={2}
        name={p.names[2]}
        hp={p.hp[2]}
        lag={lag[2]}
        shield={!!p.shield?.[2]}
        items={p.items?.[2]}
        active={p.activeSide === 2}
        timerFraction={p.timerFraction ?? null}
        timerSeconds={p.timerSeconds ?? null}
        t={t}
      />
      </G>
      <G transform={gaugeAt}>
        <WindGauge t={t} wind={p.wind} />
      </G>
        </G>
      )}
    </Svg>
  );
}
