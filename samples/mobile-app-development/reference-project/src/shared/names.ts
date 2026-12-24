// Nicknames are generated, never typed, so nothing a player writes can end up
// on the leaderboard. The server validates that a nickname has this shape.

const ADJECTIVES = ['Flying', 'Dizzy', 'Grumpy', 'Fancy', 'Hungry', 'Speedy', 'Shy', 'Mighty', 'Zen', 'Clever', 'Bold', 'Happy'];
const NOUNS = ['Tomato', 'Chef', 'Bread', 'Potato', 'Ladle', 'Donut', 'Bun', 'Cheese', 'Carrot', 'Egg', 'Sushi', 'Chili'];

export function randomNickname(rand: () => number = Math.random): string {
  const a = ADJECTIVES[Math.floor(rand() * ADJECTIVES.length)];
  const n = NOUNS[Math.floor(rand() * NOUNS.length)];
  const num = String(Math.floor(rand() * 10000)).padStart(4, '0');
  return `${a}${n}#${num}`;
}

export function isValidNickname(name: unknown): name is string {
  if (typeof name !== 'string') return false;
  const m = /^(.+?)#(\d{4})$/.exec(name);
  if (!m) return false;
  return ADJECTIVES.some((a) => m[1].startsWith(a) && NOUNS.includes(m[1].slice(a.length)));
}
