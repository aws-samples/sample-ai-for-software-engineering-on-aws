# Requirements Document

## Introduction

Add a daily check-in to Cloud Tomato. A player can check in once a day and gets one item. On the seventh day in a row the item is a Melon Bomb. The server decides the date, in Beijing time (UTC+8). Items go into the player's bag, join the next online match automatically, and stay until they are used.

The scope is small on purpose: one table, two server routes, one landscape page and an entry on the home page, with no new dependencies.

### Assumptions (raise any objection in the review)

- Days 1 to 6 give items in a fixed order, not at random: Triple Tomato, Cloud Chili, Wind Fan, Lid Shield, Triple Tomato, Cloud Chili. Day 7 gives the Melon Bomb.
- After day 7, the next check-in starts again at day 1.
- An item leaves the bag only when it is used in a match. If it is not used, or the match is cancelled, the bag stays as it was.
- Check-in needs a network connection and a signed-in player. Matches against the computer do not use the bag.

## Glossary

- **Checkin_System**: the whole daily check-in feature, made of Checkin_Page and Checkin_API.
- **Checkin_Page**: the check-in page in `src/app/checkin.tsx`.
- **Checkin_API**: the check-in routes in `server/index.ts`, the only component that writes check-in data.
- **Checkin_Record**: one database row per player with the streak, the date of the last check-in and the bag.
- **Bag**: the items a player got from check-ins and has not used, with their counts.
- **Beijing_Date**: the calendar date of the server's current time in Beijing time (UTC+8).
- **Streak_Day**: the day of the streak the player is on, from 1 to 7.
- **Match_Service**: the code in `server/index.ts` that creates and starts online matches.
- **Home_Page**: the home page, `src/app/index.tsx`.
- **Player**: a signed-in player.

## Requirements

### Requirement 1: Check in once a day and get an item

**User Story:** As a player, I want to check in once a day and get an item, so that I have extra items in matches.

#### Acceptance Criteria

1. WHEN a Player requests a check-in and the Player has not checked in on the current Beijing_Date, THE Checkin_API SHALL record the check-in and add one item to the Player's Bag.
2. WHEN a check-in succeeds, THE Checkin_API SHALL return the item granted, the Streak_Day reached and the updated Bag.
3. IF a Player requests a check-in and has already checked in on the current Beijing_Date, THEN THE Checkin_API SHALL grant no item and return the existing state with an "already checked in" indication.
4. IF two check-in requests from the same Player for the same Beijing_Date arrive at the same time, THEN THE Checkin_API SHALL grant exactly one item.

### Requirement 2: Streaks and the reward on day 7

**User Story:** As a player, I want a better reward for checking in several days in a row, so that I have a reason to come back every day.

#### Acceptance Criteria

1. WHEN a Player checks in on the Beijing_Date immediately after the Player's last check-in date, THE Checkin_API SHALL increase the Streak_Day by one.
2. WHEN a Player checks in and the Player's last check-in date is earlier than the previous Beijing_Date, THE Checkin_API SHALL set the Streak_Day to 1.
3. WHEN a Player checks in for the first time, THE Checkin_API SHALL set the Streak_Day to 1.
4. WHEN a check-in reaches Streak_Day 7, THE Checkin_API SHALL grant one Melon Bomb.
5. WHEN a check-in reaches a Streak_Day from 1 to 6, THE Checkin_API SHALL grant the item assigned to that day in the assumptions above.
6. WHEN a Player checks in after having reached Streak_Day 7, THE Checkin_API SHALL set the Streak_Day to 1.

### Requirement 3: The server decides the date, in Beijing time

**User Story:** As a player, I want fair rules, so that nobody can claim early by changing the time on the phone.

#### Acceptance Criteria

1. THE Checkin_API SHALL determine the Beijing_Date from the server clock converted to UTC+8.
2. THE Checkin_API SHALL ignore any date or time sent by the client.
3. WHEN the server clock passes 00:00 Beijing time, THE Checkin_API SHALL treat the new Beijing_Date as a new check-in day.
4. WHEN the Checkin_Page displays whether today has been checked in, THE Checkin_Page SHALL use the Beijing_Date returned by the Checkin_API.

### Requirement 4: No check-in without a network connection

**User Story:** As a player, I want a clear message when there is no network, so that I know a connection is needed to check in.

#### Acceptance Criteria

1. IF the app cannot reach the server when a Player opens the Checkin_Page, THEN THE Checkin_Page SHALL show a message that check-in requires a network connection.
2. IF the app cannot reach the server when a Player taps the check-in button, THEN THE Checkin_Page SHALL show a message that check-in requires a network connection and SHALL NOT mark today as checked in.
3. WHILE the session status is offline, THE Checkin_Page SHALL disable the check-in button.

### Requirement 5: Bag items join online matches

**User Story:** As a player, I want the items I get to join my next online match, so that I can use them without doing anything else.

#### Acceptance Criteria

1. WHEN an online match starts, THE Match_Service SHALL add each participating Player's Bag items to that Player's starting items in the match.
2. WHEN a Player uses a special item in an online match while the item's count in the match before the throw is greater than its starting count, THE Match_Service SHALL reduce the matching count in the Player's Bag by one.
3. WHILE a Bag item has not been used, THE Checkin_System SHALL keep it in the Bag across matches and app restarts.
4. IF an online match ends or is abandoned with Bag items unused, THEN THE Checkin_System SHALL keep those items in the Bag.
5. THE Checkin_System SHALL NOT apply Bag items to matches against the computer.

### Requirement 6: The check-in page and its entry on the home page

**User Story:** As a player, I want to open the check-in page from the home page and see my progress and my bag, so that I know how many days are left until the Melon Bomb.

#### Acceptance Criteria

1. WHILE a Player is signed in, THE Home_Page SHALL show an entry to the Checkin_Page in landscape layout.
2. WHEN a Player opens the Checkin_Page, THE Checkin_Page SHALL show 7 days of progress, whether today has been checked in, and the Bag contents.
3. WHEN a check-in succeeds, THE Checkin_Page SHALL show the item granted.
4. IF a Player who is not signed in opens the Checkin_Page, THEN THE Checkin_Page SHALL show a prompt to start the game from the Home_Page.
5. THE Checkin_Page SHALL use the existing Backdrop, Card, Button and TopBar components and the landscape layout used by the other pages.

### Requirement 7: Storage and access

**User Story:** As a developer, I want to keep the existing way of accessing data, so that a player cannot change their own check-in data.

#### Acceptance Criteria

1. THE Checkin_System SHALL store Checkin_Record rows in a table created by a new file in the migrations directory.
2. THE Checkin_System SHALL allow a Player to read only the Player's own Checkin_Record.
3. THE Checkin_System SHALL allow only `server/index.ts` to insert or update Checkin_Record rows.
4. IF a request to the Checkin_API has no valid sign-in token, THEN THE Checkin_API SHALL reject it with status 401.
