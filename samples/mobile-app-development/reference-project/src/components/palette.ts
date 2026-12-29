// The look of the game: a Chinese blue-and-green landscape painting. Mineral colours on aged silk, with
// gold contour lines. Every colour of the scene and the screens comes from here.

export const paint = {
  // silk and paper
  silk: '#efdcae',
  silkLight: '#faf0d2',
  silkDeep: '#d3ac6b',
  paper: '#fbf5e4',
  paperDeep: '#f1e5c6',
  // ink
  ink: '#22302f',
  inkSoft: '#5f6a62',
  night: '#0d2430',
  // azurite, malachite, ochre
  azurite: '#1f5f8b',
  azuriteDeep: '#123f63',
  azuriteLight: '#8fbdd0',
  malachite: '#3f8f78',
  malachiteDeep: '#1d5a50',
  malachiteLight: '#93c4a2',
  ochre: '#b98046',
  ochreDeep: '#6b4327',
  // accents
  cinnabar: '#c73e2a',
  cinnabarDeep: '#8a2416',
  cinnabarLight: '#eda188',
  gold: '#d3a23c',
  goldLight: '#f3d88f',
};

/** A curl of an auspicious cloud: half circles that get smaller, starting at the left end of the curl. */
export function curl(cx: number, cy: number, r: number, turns = 4): string {
  let x = cx - r;
  let d = r * 1.8;
  let s = 1;
  const parts = [`M ${x.toFixed(1)} ${cy}`];
  for (let i = 0; i < turns; i++) {
    x += s * d;
    parts.push(`A ${(d / 2).toFixed(1)} ${(d / 2).toFixed(1)} 0 0 1 ${x.toFixed(1)} ${cy}`);
    d *= 0.68;
    s = -s;
  }
  return parts.join(' ');
}

/** A plaque: a rectangle whose corners are cut inwards, as on old signboards. */
export function plaque(x: number, y: number, w: number, h: number, r: number): string {
  return `M ${x + r} ${y} H ${x + w - r} A ${r} ${r} 0 0 0 ${x + w} ${y + r} V ${y + h - r} A ${r} ${r} 0 0 0 ${x + w - r} ${y + h} H ${x + r} A ${r} ${r} 0 0 0 ${x} ${y + h - r} V ${y + r} A ${r} ${r} 0 0 0 ${x + r} ${y} Z`;
}
