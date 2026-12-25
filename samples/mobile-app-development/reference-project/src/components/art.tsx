// Item artwork, drawn around (0, 0) in a roughly 28 x 28 box. Used both by the
// arena (projectiles in flight) and the item bar under it.

import Svg, { Circle, Ellipse, G, Path, Rect } from 'react-native-svg';
import type { ItemId } from '../shared/items';

export function TomatoArt({ shine = true }: { shine?: boolean }) {
  return (
    <G>
      <Circle cx={0} cy={1} r={12} fill="#e0301e" />
      <Circle cx={-1.5} cy={0} r={11} fill="#f2432c" />
      {shine && <Ellipse cx={-4.5} cy={-3.5} rx={3.6} ry={2.4} fill="#ffffff" opacity={0.75} transform="rotate(-30)" />}
      <Path d="M -6 -9 L -1.5 -8 L 0 -13 L 1.5 -8 L 6 -9 L 2.5 -6 L 0 -7 L -2.5 -6 Z" fill="#2f9e44" />
      <Rect x={-1} y={-16} width={2} height={5} rx={1} fill="#2b7a37" />
    </G>
  );
}

export function MelonArt() {
  return (
    <G>
      <Circle cx={0} cy={0} r={14} fill="#2b8a3e" />
      <Path d="M -10 -10 Q -4 0 -10 10" stroke="#174d24" strokeWidth={2.4} fill="none" />
      <Path d="M -3 -13.6 Q 3 0 -3 13.6" stroke="#174d24" strokeWidth={2.4} fill="none" />
      <Path d="M 5 -13 Q 11 0 5 13" stroke="#174d24" strokeWidth={2.4} fill="none" />
      <Ellipse cx={-5} cy={-6} rx={4} ry={2.6} fill="#ffffff" opacity={0.45} transform="rotate(-35)" />
      {/* fuse */}
      <Path d="M 4 -13 Q 8 -19 13 -18" stroke="#7a5230" strokeWidth={2} fill="none" />
      <Circle cx={13.5} cy={-18} r={2.6} fill="#ffd43b" />
      <Circle cx={13.5} cy={-18} r={1.3} fill="#ff6b00" />
    </G>
  );
}

export function ChiliArt() {
  return (
    <G>
      <Path d="M -12 2 Q -6 10 6 8 Q 13 6 14 -2 Q 8 3 -2 2 Q -8 1 -12 2 Z" fill="#d62818" />
      <Path d="M -9 2.5 Q -3 7 6 5.5" stroke="#ff8a70" strokeWidth={1.6} fill="none" opacity={0.8} />
      <Path d="M -12 2 Q -16 -1 -15 -6" stroke="#2f9e44" strokeWidth={3} fill="none" strokeLinecap="round" />
      <Path d="M -14 2 L -10 -1 L -9 4 Z" fill="#2f9e44" />
    </G>
  );
}

export function TripleArt() {
  return (
    <G>
      <G transform="translate(-7 4) scale(0.62)">
        <TomatoArt shine={false} />
      </G>
      <G transform="translate(7 4) scale(0.62)">
        <TomatoArt shine={false} />
      </G>
      <G transform="translate(0 -5) scale(0.7)">
        <TomatoArt />
      </G>
    </G>
  );
}

export function FanArt() {
  return (
    <G>
      <Path d="M 0 0 L -13 -9 Q -14 -16 -6 -16 Z" fill="#4dabf7" />
      <Path d="M 0 0 L 13 -9 Q 14 -16 6 -16 Z" fill="#74c0fc" />
      <Path d="M 0 0 L -4 -15 Q 0 -18 4 -15 Z" fill="#a5d8ff" />
      <Path d="M 0 0 L -16 -2 Q -18 -9 -13 -9 Z" fill="#339af0" />
      <Path d="M 0 0 L 16 -2 Q 18 -9 13 -9 Z" fill="#339af0" />
      <Rect x={-1.5} y={0} width={3} height={14} rx={1.5} fill="#8d5524" />
      <Circle cx={0} cy={0} r={2.4} fill="#f8f9fa" stroke="#495057" strokeWidth={1} />
    </G>
  );
}

export function LidArt() {
  return (
    <G>
      <Ellipse cx={0} cy={3} rx={15} ry={9} fill="#868e96" />
      <Ellipse cx={0} cy={1} rx={15} ry={9} fill="#ced4da" />
      <Ellipse cx={0} cy={0} rx={11} ry={6} fill="#e9ecef" />
      <Ellipse cx={-5} cy={-2} rx={4} ry={1.6} fill="#ffffff" opacity={0.9} />
      <Rect x={-4} y={-8} width={8} height={4} rx={2} fill="#343a40" />
    </G>
  );
}

export function ItemArt({ item }: { item: ItemId }) {
  switch (item) {
    case 'melon':
      return <MelonArt />;
    case 'chili':
      return <ChiliArt />;
    case 'triple':
      return <TripleArt />;
    case 'fan':
      return <FanArt />;
    case 'lid':
      return <LidArt />;
    default:
      return <TomatoArt />;
  }
}

export function ItemIcon({ item, size = 36, dim = false }: { item: ItemId; size?: number; dim?: boolean }) {
  return (
    <Svg width={size} height={size} viewBox="-20 -20 40 40" opacity={dim ? 0.35 : 1}>
      <ItemArt item={item} />
    </Svg>
  );
}
