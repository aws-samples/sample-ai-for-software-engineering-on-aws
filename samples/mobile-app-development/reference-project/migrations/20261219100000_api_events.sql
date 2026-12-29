-- What the /api server just did, one row per handled request, for the demo page's live log.
-- No policy and no grant: players can neither read nor write this table. Only the /api server,
-- signed as service_role, inserts rows and serves recent ones through GET /api/events.
create table public.api_events (
  id         bigint generated always as identity primary key,
  at         timestamptz not null default now(),
  route      text not null,
  status     integer not null,
  ms         integer not null,
  parts      text[] not null default '{}',  -- which parts of the backend took part: auth, db, api
  summary    text not null
);

create index api_events_at_idx on public.api_events (at desc);

alter table public.api_events enable row level security;
