// Item artwork, drawn around (0, 0) in a roughly 28 x 28 box. Used both by the
// arena (projectiles in flight) and the item bar under it.

import Svg, { Circle, Ellipse, G, Path, Rect } from 'react-native-svg';
import type { ItemId } from '../shared/items';
import { paint } from './palette';

const LINE = '#4a1a10'; // the contour of red things

export function TomatoArt({ shine = true }: { shine?: boolean }) {
  return (
    <G>
      <Path d="M 0 -9 C 8 -12 13.5 -6 13 2 C 12.5 9.5 6.5 13 0 13 C -6.5 13 -12.5 9.5 -13 2 C -13.5 -6 -8 -12 0 -9 Z" fill={paint.cinnabar} stroke={LINE} strokeWidth={1.4} />
      <Path d="M 11.6 -2 C 12.6 6 7 11.8 0 11.8 C -4 11.8 -7.6 10.4 -9.8 7.6 C -3 10 8 8 11.6 -2 Z" fill={paint.cinnabarDeep} opacity={0.75} />
      {shine && <Path d="M -9.4 0.5 C -9.6 -4 -7 -7 -3.6 -7" stroke={paint.goldLight} strokeWidth={2} strokeLinecap="round" fill="none" />}
      <Path d="M -7.5 -8 Q -3 -9.6 -1 -8.4 L 0 -14 L 1.6 -8.4 Q 4 -9.6 7.5 -8 Q 4 -6 2.4 -6.2 Q 1.6 -3.6 0 -2.6 Q -1.4 -3.8 -2.2 -6.2 Q -5 -6 -7.5 -8 Z" fill={paint.malachite} stroke={paint.malachiteDeep} strokeWidth={1} />
    </G>
  );
}

export function MelonArt() {
  return (
    <G>
      <Circle cx={0} cy={0} r={14} fill={paint.malachite} stroke={paint.malachiteDeep} strokeWidth={1.6} />
      <Path d="M -8.5 -10.5 Q -13 0 -8.5 10.5 Q -4.5 0 -8.5 -10.5 Z M 0 -13.4 Q -4 0 0 13.4 Q 4 0 0 -13.4 Z M 8.5 -10.5 Q 4.5 0 8.5 10.5 Q 13 0 8.5 -10.5 Z" fill={paint.malachiteDeep} />
      <Path d="M -11 -3.5 Q -9.6 -8.6 -5.4 -11" stroke={paint.goldLight} strokeWidth={1.8} strokeLinecap="round" fill="none" />
      {/* fuse */}
      <Path d="M 3 -13 Q 7 -20 13 -17" stroke={paint.ochreDeep} strokeWidth={2} fill="none" strokeLinecap="round" />
      <Path d="M 14 -23 L 15.4 -18.6 L 19.6 -17.4 L 15.4 -16 L 14 -11.6 L 12.6 -16 L 8.6 -17.4 L 12.6 -18.6 Z" fill={paint.gold} />
      <Circle cx={14} cy={-17.3} r={1.7} fill={paint.cinnabar} />
    </G>
  );
}

export function ChiliArt() {
  return (
    <G>
      <Path d="M -12 -1 Q -6 6 4 3 Q 11 0.6 15 -6 Q 15.6 6 5 9.6 Q -7 13 -13 4 Z" fill={paint.cinnabar} stroke={LINE} strokeWidth={1.4} strokeLinejoin="round" />
      <Path d="M -8.4 5.4 Q -1 9 6.4 5.6" stroke={paint.goldLight} strokeWidth={1.5} strokeLinecap="round" fill="none" />
      <Path d="M -11 -2.4 Q -8.4 1.4 -11.6 5.4 Q -16.6 4 -15 -0.4 Q -13.6 -2.6 -11 -2.4 Z" fill={paint.malachite} stroke={paint.malachiteDeep} strokeWidth={1} />
      <Path d="M -14.6 0 Q -18 -3 -16 -8" stroke={paint.malachiteDeep} strokeWidth={2.4} fill="none" strokeLinecap="round" />
    </G>
  );
}

export function TripleArt() {
  return (
    <G>
      <G transform="translate(-8 5) scale(0.62)">
        <TomatoArt shine={false} />
      </G>
      <G transform="translate(8 5) scale(0.62)">
        <TomatoArt shine={false} />
      </G>
      <G transform="translate(0 -5) scale(0.7)">
        <TomatoArt />
      </G>
    </G>
  );
}

/** A folding fan of silk and lacquered bamboo. */
export function FanArt() {
  return (
    <G>
      <Path d="M -17 -3 A 18 18 0 0 1 17 -3 L 6.5 4.6 A 8 8 0 0 0 -6.5 4.6 Z" fill={paint.azuriteLight} stroke={paint.azuriteDeep} strokeWidth={1.4} strokeLinejoin="round" />
      <Path d="M -15 -5.4 A 16.4 16.4 0 0 1 15 -5.4" stroke={paint.gold} strokeWidth={2} fill="none" />
      <Path d="M -11 -10.6 L 0 11 M -4 -14.4 L 0 11 M 4 -14.4 L 0 11 M 11 -10.6 L 0 11 M -6.5 4.6 L 0 11 L 6.5 4.6" stroke={paint.azuriteDeep} strokeWidth={1.1} fill="none" />
      <Circle cx={0} cy={11} r={2.6} fill={paint.cinnabar} stroke={LINE} strokeWidth={1} />
      <Path d="M 0 13 V 17" stroke={paint.cinnabar} strokeWidth={2} strokeLinecap="round" />
    </G>
  );
}

/** A bronze pot lid. */
export function LidArt() {
  return (
    <G>
      <Ellipse cx={0} cy={3} rx={16} ry={9} fill={paint.ochreDeep} />
      <Ellipse cx={0} cy={1} rx={16} ry={9} fill={paint.gold} stroke={paint.ochreDeep} strokeWidth={1.4} />
      <Ellipse cx={0} cy={0} rx={11} ry={5.6} fill="none" stroke={paint.ochreDeep} strokeWidth={1.1} opacity={0.7} />
      <Path d="M -12.4 -1 Q -9 -5.4 -3 -6" stroke={paint.silkLight} strokeWidth={1.8} strokeLinecap="round" fill="none" />
      <Rect x={-4} y={-9} width={8} height={5.4} rx={2} fill={paint.cinnabar} stroke={LINE} strokeWidth={1} />
    </G>
  );
}

/** Head and shoulders of a cook, for the round portraits: 1 is the young one with a topknot, 2 the old one in a kerchief. */
export function CookPortrait({ side }: { side: 1 | 2 }) {
  const line = '#3a2a22';
  const cloth = side === 1 ? paint.cinnabarDeep : paint.azuriteDeep;
  return (
    <G strokeLinejoin="round" strokeLinecap="round">
      <Path d="M -20 19 Q -14 15.6 -6 15.6 H 6 Q 14 15.6 20 19 A 27.6 27.6 0 0 1 -20 19 Z" fill={cloth} />
      <Path d="M -6 16 L 2 23 M 7 15.6 L -6 27" stroke={paint.paper} strokeWidth={3.4} fill="none" />
      {side === 1 && <Path d="M -15 4 Q -17 -11 0 -12 Q 17 -11 15 4 H -15 Z" fill="#26302f" stroke={line} strokeWidth={1.2} />}
      <Ellipse cx={-13.4} cy={6} rx={2.8} ry={3.6} fill="#e9b98d" stroke={line} strokeWidth={1.1} />
      <Ellipse cx={13.4} cy={6} rx={2.8} ry={3.6} fill="#e9b98d" stroke={line} strokeWidth={1.1} />
      <Circle cx={0} cy={5} r={13} fill="#f4d0a6" stroke={line} strokeWidth={1.4} />
      {side === 1 ? (
        <G>
          <Path d="M -13 3 Q -12 -9 0 -9.6 Q 12 -9 13 3 Q 8 -4 1 -4.4 Q -7 -4 -13 3 Z" fill="#26302f" stroke={line} strokeWidth={1.1} />
          <Circle cx={0} cy={-17} r={7} fill="#26302f" stroke={line} strokeWidth={1.2} />
          <Path d="M -3.6 -18.6 Q -2.4 -21.4 0.6 -21.6" stroke="#6d7c79" strokeWidth={1.2} fill="none" />
          <Path d="M -6 -11 Q 0 -8.4 6 -11 M 6 -11 L 12 -14.4 M 6 -11 L 11.6 -8.6" stroke={paint.goldLight} strokeWidth={2.6} fill="none" />
        </G>
      ) : (
        <G>
          <Path d="M -14.4 0 Q -15 -19 0 -20 Q 15 -19 14.4 0 Q 0 -7 -14.4 0 Z" fill={cloth} stroke={line} strokeWidth={1.4} />
          <Path d="M -8 -8 Q -5 -15.4 2 -16" stroke={paint.azuriteLight} strokeWidth={1.3} fill="none" />
          <Path d="M -13.8 -0.6 Q 0 -7.4 13.8 -0.6" stroke={line} strokeWidth={4.6} fill="none" />
          <Path d="M -13.8 -0.6 Q 0 -7.4 13.8 -0.6" stroke={paint.paper} strokeWidth={2.8} fill="none" />
          <Path d="M -8 2.4 Q -5 0.4 -2.6 2 M 2.6 2 Q 5 0.4 8 2.4" stroke="#7c776c" strokeWidth={1.8} fill="none" />
          <Path d="M -5.6 14.6 Q 0 17.4 5.6 14.6 Q 5 23 0 26 Q -5 23 -5.6 14.6 Z" fill="#a8a396" stroke={line} strokeWidth={1.1} />
          <Path d="M 0 10.4 Q -5 9.4 -8.4 13.4 Q -4 14 0 12 Q 4 14 8.4 13.4 Q 5 9.4 0 10.4 Z" fill="#a8a396" stroke={line} strokeWidth={0.9} />
        </G>
      )}
      <Ellipse cx={-5} cy={5.4} rx={1.7} ry={2.3} fill="#2b1d14" />
      <Ellipse cx={5} cy={5.4} rx={1.7} ry={2.3} fill="#2b1d14" />
      <Circle cx={-8.4} cy={9.6} r={2.4} fill={paint.cinnabar} opacity={0.32} />
      <Circle cx={8.4} cy={9.6} r={2.4} fill={paint.cinnabar} opacity={0.32} />
      {side === 1 && <Path d="M -3.6 11.4 Q 0 14.6 3.6 11.4" stroke="#7a2a20" strokeWidth={1.7} fill="none" />}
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
