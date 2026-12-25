-- Cloud Tomato: players, matches and throws.
--
-- Access model (the point of the demo):
--   * Clients get SELECT only, filtered by row level security to their own rows.
--   * Every write (matchmaking, throws, damage, ratings) goes through the app's
--     /api server code, which signs its calls as service_role. A player who edits
--     the web page or the app therefore cannot change wind, damage or turn order.

-- ---------------------------------------------------------------- profiles
create table public.profiles (
  id         text primary key references auth."user"(id) on delete cascade,
  nickname   text not null check (char_length(nickname) between 1 and 24),
  rating     integer not null default 1000,
  wins       integer not null default 0,
  losses     integer not null default 0,
  pc_wins    integer not null default 0,
  pc_losses  integer not null default 0,
  created_at timestamptz not null default now()
);

create index profiles_rating_idx on public.profiles (rating desc);

alter table public.profiles enable row level security;

create policy "profiles_select_own" on public.profiles for select
  to authenticated using ((select auth.uid()) = id);

grant select on public.profiles to authenticated;

-- ---------------------------------------------------------------- matches
create table public.matches (
  id            uuid primary key default gen_random_uuid(),
  status        text not null default 'waiting'
                check (status in ('waiting', 'active', 'finished', 'abandoned')),
  player1       text not null references auth."user"(id) on delete cascade,
  player2       text references auth."user"(id) on delete cascade,
  nick1         text not null,
  nick2         text,
  hp1           integer not null default 100,
  hp2           integer not null default 100,
  turn_player   text,
  turn_no       integer not null default 0,
  wind          real not null default 0,
  cloud_height  real not null default 260,
  turn_deadline timestamptz,
  winner        text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

create index matches_player1_idx on public.matches (player1);
create index matches_player2_idx on public.matches (player2);
create index matches_status_idx on public.matches (status, created_at);

alter table public.matches enable row level security;

-- A player sees only the matches they play in.
create policy "matches_select_participant" on public.matches for select
  to authenticated
  using ((select auth.uid()) = player1 or (select auth.uid()) = player2);

grant select on public.matches to authenticated;

-- ---------------------------------------------------------------- throws
create table public.throws (
  id         bigint generated always as identity primary key,
  match_id   uuid not null references public.matches(id) on delete cascade,
  turn_no    integer not null,
  player     text not null,
  angle      real,
  power      real,
  wind       real not null,
  damage1    integer not null default 0,
  damage2    integer not null default 0,
  outcome    text not null
             check (outcome in ('direct', 'splash', 'miss', 'cloud', 'sea', 'timeout')),
  path       jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now(),
  unique (match_id, turn_no)
);

create index throws_match_idx on public.throws (match_id, turn_no);

alter table public.throws enable row level security;

-- A throw is visible to the two players of its match. The subquery on matches is
-- itself filtered by matches_select_participant.
create policy "throws_select_participant" on public.throws for select
  to authenticated
  using (exists (
    select 1 from public.matches m
    where m.id = match_id
      and ((select auth.uid()) = m.player1 or (select auth.uid()) = m.player2)
  ));

grant select on public.throws to authenticated;

-- ---------------------------------------------------------------- whoami
-- The /api server calls this with the player's own JWT to learn who is calling.
-- SECURITY INVOKER (the default): it only reports the caller's own id.
create function public.whoami()
returns text
language sql
stable
set search_path = ''
as $$ select auth.uid() $$;

revoke execute on function public.whoami() from public;
grant execute on function public.whoami() to authenticated;
