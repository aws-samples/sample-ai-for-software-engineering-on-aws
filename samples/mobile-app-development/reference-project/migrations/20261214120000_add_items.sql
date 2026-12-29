-- Items: each player's remaining items and the lid shield live on the match;
-- each throw records the item it used. path now holds a list of paths (a
-- triple tomato has three). All of it is still written only by /api.

alter table public.matches
  add column items1  jsonb   not null default '{"melon":1,"triple":1,"chili":1,"fan":1,"lid":1}'::jsonb,
  add column items2  jsonb   not null default '{"melon":1,"triple":1,"chili":1,"fan":1,"lid":1}'::jsonb,
  add column shield1 boolean not null default false,
  add column shield2 boolean not null default false;

alter table public.throws
  add column item    text    not null default 'tomato'
                     check (item in ('tomato', 'melon', 'triple', 'chili', 'fan', 'lid')),
  add column blocked integer not null default 0;
