// Row shapes shared by the app and the /api server.

import type { Inventory, ItemId } from './items';

export type MatchStatus = 'waiting' | 'active' | 'finished' | 'abandoned';

export interface MatchRow {
  id: string;
  status: MatchStatus;
  /** null once that player has deleted their account; the match is kept for the opponent. */
  player1: string | null;
  player2: string | null;
  nick1: string;
  nick2: string | null;
  hp1: number;
  hp2: number;
  turn_player: string | null;
  turn_no: number;
  wind: number;
  cloud_height: number;
  turn_deadline: string | null;
  winner: string | null;
  items1: Inventory;
  items2: Inventory;
  shield1: boolean;
  shield2: boolean;
  created_at: string;
  updated_at: string;
}

export type ThrowOutcome = 'direct' | 'splash' | 'miss' | 'cloud' | 'sea' | 'timeout';

export interface ThrowRow {
  id: number;
  match_id: string;
  turn_no: number;
  player: string;
  angle: number | null;
  power: number | null;
  wind: number;
  damage1: number;
  damage2: number;
  outcome: ThrowOutcome;
  item: ItemId;
  blocked: number;
  /** The cloud height the throw met; null on rows from before it changed every turn. */
  cloud_height: number | null;
  /** A list of paths (older rows hold a single path); read it with normalizePaths. */
  path: unknown;
  created_at: string;
}

export interface ProfileRow {
  id: string;
  nickname: string;
  rating: number;
  wins: number;
  losses: number;
  pc_wins: number;
  pc_losses: number;
}

export interface CheckinRow {
  user_id: string;
  streak: number;
  /** Beijing date of the last check-in, YYYY-MM-DD. */
  last_date: string | null;
  bag: Inventory;
  updated_at: string;
}

export interface ScreenData {
  matches: (MatchRow & { last_throw: ThrowRow | null })[];
  leaderboard: Pick<ProfileRow, 'nickname' | 'rating' | 'wins' | 'losses' | 'pc_wins'>[];
  stats: { active: number; players: number; matchesToday: number };
  generatedAt: string;
}
