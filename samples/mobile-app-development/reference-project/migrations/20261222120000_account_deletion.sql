-- Account deletion: deleting a player must not delete the matches the opponent still needs.
--
-- matches.player1 and player2 were `references auth."user"(id) on delete cascade`, so deleting a user also
-- deleted every match they had played, with its throws. An opponent looking at such a match would keep polling
-- for a row that is gone.
--
-- With `on delete set null` the match stays and the player column becomes null. /api/account/delete first ends the
-- player's open matches, deletes matches with no other player, renames the player to "Deleted player" in the
-- matches that stay, and then deletes the user.
--
-- profiles and checkins are still deleted with the user, and throws with their match.
-- Apply this migration before the server version that has /api/account/delete.
alter table public.matches alter column player1 drop not null;

alter table public.matches drop constraint matches_player1_fkey;
alter table public.matches
  add constraint matches_player1_fkey foreign key (player1) references auth."user"(id) on delete set null;

alter table public.matches drop constraint matches_player2_fkey;
alter table public.matches
  add constraint matches_player2_fkey foreign key (player2) references auth."user"(id) on delete set null;
