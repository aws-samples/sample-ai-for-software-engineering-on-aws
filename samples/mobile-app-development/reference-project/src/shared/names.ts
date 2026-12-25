// Nicknames are generated, never typed, so nothing a visitor writes can end up
// on the leaderboard screen. The server validates that a nickname has this shape.

const ADJECTIVES = ['飞天', '迷糊', '暴躁', '优雅', '饥饿', '闪电', '害羞', '无敌', '佛系', '机智', '倔强', '快乐'];
const NOUNS = ['番茄', '厨师', '面包', '土豆', '汤勺', '布丁', '包子', '奶酪', '胡萝卜', '煎蛋', '寿司', '辣椒'];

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
