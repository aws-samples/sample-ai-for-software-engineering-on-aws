-- The cloud pillar now changes height every turn. Each throw records the
-- height it was thrown against, so replays draw the right pillar.
alter table public.throws add column cloud_height real;
