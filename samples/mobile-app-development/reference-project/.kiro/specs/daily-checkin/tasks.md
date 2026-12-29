# Implementation Plan: daily check-in

## Overview

Six tasks: the table and the shared rules first, then the check script and the server routes, then the match and the pages, and a final check. The tasks only change code. They do not deploy, start a service or add a dependency.

## Tasks

- [x] 1. Add the migration, the shared type and the check-in rules
  - Create `migrations/20261222100000_daily_checkin.sql`: the `checkins` table with row level security, one select policy ("read your own row"), and read access only for `authenticated`
  - Add `CheckinRow` to `src/shared/types.ts`
  - Create `src/shared/checkin.ts`: `DAILY_REWARDS`, `beijingDate`, `previousDate`, `planCheckin`, `normalizeBag`, `withBag`, `bagAfterUse`
  - _Requirements: 1.1, 1.3, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.3, 7.1, 7.2, 7.3_

- [x] 2. Write the check script for the rules
  - Create `scripts/checkin-check.ts` with examples for: first check-in, second day in a row, Melon Bomb on day 7, back to day 1 after day 7, a missed day, a repeat on the same day, 15:59 and 16:00 UTC around midnight in Beijing, and the bag before and after use
  - Run `npx tsx scripts/checkin-check.ts` and confirm that every check passes
  - _Requirements: 1.3, 2.1, 2.2, 2.3, 2.4, 2.6, 3.1, 3.3, 5.1, 5.2, 5.3, 5.4_

- [x] 3. Add the check-in routes to the server
  - Add `GET /api/checkin` and `POST /api/checkin` to `server/index.ts`; both call `callerId` first and return 401 without a valid token
  - Take the date only from `beijingDate` of the server time; never read a date from the request body
  - Insert for the first check-in, and a conditional update with `eq('last_date', <old value>)` after that; on a key conflict or 0 updated rows, return `claimed: false`
  - Return 500 `CHECKIN_FAILED` on a database error
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 3.1, 3.2, 3.4, 7.3, 7.4_

- [x] 4. Bring bag items into online matches
  - In `joinOpenInvitation`, read both bags and build `items1` and `items2` with `withBag`
  - In `/api/match/:id/throw`, compute the thrower's new bag with `bagAfterUse(bag, item, <count before the throw>)` and write `checkins` only when it changed; a failed write is logged and does not affect the throw
  - Do not change matches against the computer
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

- [x] 5. Add the check-in page and its entry on the home page
  - Create `src/app/checkin.tsx` with `Backdrop`, `Card`, `Button`, `TopBar` and `useLandscape`, in two columns in landscape: progress and today's status on the left, the bag on the right
  - Request `GET /api/checkin` when the page opens; request `POST /api/checkin` when the button is pressed, and show the item
  - Not signed in: ask the player to start the game from the home page. `s.status === 'offline'`: disable the button. A request that fails with anything other than `ApiError`: say that a network connection is needed, and do not mark today as checked in
  - Add the entry to the landscape menu for signed-in players in `src/app/index.tsx`
  - _Requirements: 3.4, 4.1, 4.2, 4.3, 6.1, 6.2, 6.3, 6.4, 6.5_

- [x] 6. Final check
  - Run `npx tsc --noEmit` and `npx expo lint`, and fix every problem this change introduced
  - Run `npx tsx scripts/checkin-check.ts` again
  - Check against the requirements that the migration grants no write access, that the routes read no date from the client, and that the page handles being offline
  - Do not deploy or start a service
  - _Requirements: 4.1, 4.2, 4.3, 7.1, 7.2, 7.3, 7.4_

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2", "3"] },
    { "id": 2, "tasks": ["4", "5"] },
    { "id": 3, "tasks": ["6"] }
  ]
}
```
