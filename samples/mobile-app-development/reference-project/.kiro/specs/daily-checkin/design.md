# Design Document: daily check-in

## Overview

Add a daily check-in to Cloud Tomato. The server decides what "today" is, in Beijing time. A player can check in once a day and gets one item. The item goes into the bag, joins the next online match, and stays until it is used.

### Key decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| Storage | A new table `checkins`, one row per player: streak, date of the last check-in, bag | One table is enough, and existing tables stay as they are |
| Writes | Only `server/index.ts` writes, as service_role; players read their own row through row level security | The existing way of working (requirement 7) |
| Date | Server time plus 8 hours, as `YYYY-MM-DD`; any time from the client is ignored | Requirement 3. Beijing time has no daylight saving time, so adding 8 hours is enough |
| Where the rules live | Pure functions in `src/shared/checkin.ts`, used by the server and the page | Same as `items.ts` and `rules.ts`, and easy to check with a script |
| No double rewards | A conditional update (`last_date` must still have the value that was read); the first check-in is an insert, and a key conflict means "already checked in" | Requests at the same moment give one item (requirement 1.4) |
| Bag items in a match | Added to both players' starting items when the match starts; after a throw, the bag loses one if the item used came from it | No new column on `matches`, and a cancelled match leaves the bag alone (requirement 5) |
| Items for days 1 to 6 | A fixed order | Predictable and easy to check |

## Architecture

```mermaid
flowchart LR
  Home[Home page index.tsx] --> Page[Check-in page checkin.tsx]
  Page -- GET and POST /api/checkin --> API[server/index.ts]
  API -- service_role --> DB[(checkins)]
  API --> Shared[src/shared/checkin.ts]
  Page --> Shared
  Match[/api/match/find and /throw/] -- bag --> DB
```

```mermaid
sequenceDiagram
  participant P as Check-in page
  participant S as Server
  participant D as checkins
  P->>S: POST /api/checkin (with the sign-in token)
  S->>S: today = beijingDate(server time)
  S->>D: read the player's row
  alt already checked in today
    S-->>P: 200 { claimed: false, current state }
  else can check in
    S->>S: planCheckin(row, today)
    S->>D: insert, or update ... where last_date = old value
    alt written
      S-->>P: 200 { claimed: true, item, streak, bag }
    else another request was first
      S-->>P: 200 { claimed: false, current state }
    end
  end
```

## Components and Interfaces

### 1. `src/shared/checkin.ts` (new)

```ts
export interface CheckinState {
  streak: number;          // days in a row; 0 means never
  lastDate: string | null; // Beijing date of the last check-in, YYYY-MM-DD
  bag: Inventory;
}

/** The item for each of the 7 days; index 0 is day 1. */
export const DAILY_REWARDS: SpecialItem[] = ['triple', 'chili', 'fan', 'lid', 'triple', 'chili', 'melon'];

export function beijingDate(now: Date): string;
export function previousDate(date: string): string;
/** The result of checking in today, or null if the player already has. */
export function planCheckin(state: CheckinState, today: string): { streak: number; item: SpecialItem; bag: Inventory } | null;
/** The bag after a throw: loses one of a special item if the match held more than the standard amount before the throw. */
export function bagAfterUse(bag: Inventory, item: ItemId, countBefore: number): Inventory;
/** The items at the start of a match: the standard ones plus the bag. */
export function withBag(start: Inventory, bag: Inventory): Inventory;
```

Rules of `planCheckin`:

- `lastDate === today`: return `null`.
- `lastDate === previousDate(today)` and `streak < 7`: `streak + 1`.
- Anything else (never, a missed day, or day 7 last time): `streak = 1`.
- The item is `DAILY_REWARDS[streak - 1]`, and the bag gets one more of it.

### 2. `server/index.ts` (changed)

| Route | What it does |
| --- | --- |
| `GET /api/checkin` | Returns `{ today, streak, lastDate, bag, checkedInToday }` (requirement 3.4) |
| `POST /api/checkin` | Checks in and returns `{ claimed, item, streak, bag, today }`; `claimed: false` means the player already checked in today |

Both routes call `callerId` first and return 401 without a valid token (requirement 7.4).

Writes:

- No row: `insert`. A key conflict means another request was first; read again and return.
- A row: `update ... eq('user_id', uid).eq('last_date', <old value>)` with `select()`. No row returned means the player already checked in.

Matches:

- `joinOpenInvitation` reads both bags: `items1 = withBag(STARTING_INVENTORY, bag1)`, and the same for `items2`. No row counts as an empty bag.
- `/api/match/:id/throw` notes how many of the item the thrower had before the throw (`before.items[side][item]`) and then computes the bag with `bagAfterUse(bag, item, countBefore)`. An item from a check-in during the match is not lost: when the count was not above the standard amount, the standard item was used and the bag stays as it is. Cancelling, giving up and running out of time do not touch the bag.
- Matches against the computer run on the phone and do not read the bag (requirement 5.5).

### 3. `src/app/checkin.tsx` (new)

Same structure as `online.tsx`, in two columns in landscape.

- Left: seven boxes in a row, each with the day and the item's `ItemIcon`. Completed days are highlighted and day 7 has an outline. Below them: today's status, the result or an error, and the check-in button.
- Right: the bag, one row per item with icon, name and count.
- A phone in landscape is about 410 dp high. The page is about 280 dp high plus the safe areas, so the button is visible without scrolling.
- Offline: the button is disabled when `s.status === 'offline'`. When a request fails with anything other than `ApiError`, the page says that a network connection is needed and does not mark today as checked in.

### 4. `src/app/index.tsx` (changed)

A `ModeTile` for the check-in, below the one for online matches in the landscape menu. The portrait layout does not change (requirement 6.1 covers landscape only).

## Data Models

`migrations/20261222100000_daily_checkin.sql`:

```sql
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
```

`authenticated` gets no write access, so every write goes through the server (requirements 7.1 to 7.3). `normalizeBag` in `checkin.ts` treats a missing or invalid count as 0.

## Error Handling

| Case | What happens |
| --- | --- |
| No token, or an invalid one | 401 `UNAUTHENTICATED` |
| The player has no profile | 403 `NO_PROFILE`, as in the other routes |
| Already checked in, or another request was first | 200 with `claimed: false` |
| Database error | 500 `CHECKIN_FAILED`; the page shows the error and does not mark today as checked in |
| No network, or the server cannot be reached | The page says that a connection is needed, and the button can be pressed again |
| The bag cannot be written after a throw | Logged; the throw still counts. The item may be available once more in the next match, which is acceptable |
| A date in the request body | Ignored; the server never reads it |

## Testing Strategy

No property-based tests: the only rule is a fixed cycle of 7 days, which examples cover completely.

| What | How | Requirements |
| --- | --- | --- |
| The functions in `checkin.ts` | `scripts/checkin-check.ts`, with examples | 1.1, 1.3, 2.1 to 2.6, 3.1, 3.3, 5.1 to 5.4 |
| Types and code style | `npx tsc --noEmit` and `npx expo lint` | all |
| The migration | Review: row level security is on, one select policy, no write access | 7.1 to 7.3 |
| The routes (401, requests at the same moment, client time) | Review: no date is read from the body, writes are conditional, `callerId` comes first | 1.4, 3.2, 7.4 |
| The page | Review, and a manual check on a device | 4.1 to 4.3, 6.1 to 6.5 |

## Correctness Properties

None are defined, because this feature has no property-based tests. See the testing strategy.
