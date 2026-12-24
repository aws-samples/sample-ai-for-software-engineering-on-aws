-- Daily check-in: one row per player with the streak, the date of the last check-in and the bag.
--
-- Access works as for the other tables:
--   * clients can read only their own row (row level security);
--   * every write goes through the /api server as service_role, so a player cannot change it.

create table public.checkins (
  user_id    text primary key references auth."user"(id) on delete cascade,
  streak     integer not null default 0 check (streak between 0 and 7),
  last_date  date,
  bag        jsonb not null default '{"melon":0,"triple":0,"chili":0,"fan":0,"lid":0}'::jsonb,
  updated_at timestamptz not null default now()
);

alter table public.checkins enable row level security;

create policy "checkins_select_own" on public.checkins for select
  to authenticated using ((select auth.uid()) = user_id);

grant select on public.checkins to authenticated;
