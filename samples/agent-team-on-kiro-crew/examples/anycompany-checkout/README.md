# Example: one Kiro Crew Bot runs a checkout team

This example needs no app and no setup script. One person works with one [Kiro Crew](https://kiro.dev/docs/crew/)
Bot that owns a small checkout service for AnyCompany, a fictional online store. In four messages:

1. The Bot splits a ticket into two workers that run at the same time, each on its own git branch and worktree.
2. It checks the merged result itself and asks the person before anything reaches `main`.
3. The person corrects one team habit once; the Bot saves it as a lesson.
4. The next ticket follows that habit without being told.

The project under [`project/`](project/) is a small Python 3.10 service with standard-library tests. All names in it
are invented.

## What you need

- [Kiro Crew](https://kiro.dev/docs/crew/) 0.16 or newer, running and signed in, with credits.
- git and Python 3.10 or newer.

## Set it up

1. Copy the project into a folder of its own and commit it as release CHK-100:

   ```bash
   mkdir -p ~/workplace
   cp -R examples/anycompany-checkout/project ~/workplace/anycompany-checkout
   cd ~/workplace/anycompany-checkout
   git init -q -b main
   git add -A
   git -c user.name="AnyCompany Dev" -c user.email=dev@anycompany.example \
     commit -q -m "[CHK-100] First release: cart pricing and checkout()"
   git tag demo-start
   python3 -m unittest discover -s tests -q
   ```

2. In Kiro Crew, open **Bots → New Bot**, name it `Checkout Team Bot` and create it. When it asks what it is for,
   answer that it runs the checkout service in `~/workplace/anycompany-checkout`. The messages below name the
   folder too, so the Bot's default workspace is fine.

3. In the Bot's chat, send the four messages below one at a time.

## The four messages

**1. Split a ticket into two workers.**

```text
Ticket CHK-101: Add discount codes to checkout, with tests and docs.
Repo: ~/workplace/anycompany-checkout (branch main).

Split it into two workers that run at the same time, each in its own git worktree under
~/workplace/anycompany-checkout-worktrees/ on its own branch. Skip the plan review and start both workers now.
1. Code and tests, branch demo/chk-101-code: add checkout/discounts.py with two codes. SAVE10 takes 10% off the
   subtotal, rounded down to the cent. FLAT5 takes 500 cents off and needs a subtotal of at least 2000 cents.
   checkout(items, discount_code=None) returns discount_cents, and tax is charged on the subtotal after the discount.
   An unknown code raises ValueError. Add unit tests for each case. Do not edit docs/.
2. Docs, branch demo/chk-101-docs: document discount_code and discount_cents in docs/API.md with one example.
   Docs only.

When both are done, check yourself that the tests pass with both branches merged (no extra worker for that), then
ask me for approval before you merge anything into main.
```

The Bot opens two worker sessions. Its **Profile** card (the name pill at the top of its chat) lists them on the
**Sessions** tab; open either one to read it or type into it. When both
report back, the Bot merges the branches in a scratch worktree, runs the tests, and asks you with two buttons. Press
the one that merges.

**2. Correct one habit, once.**

```text
Review note from me: on this team every commit message starts with the ticket id in brackets, like
"[CHK-101] Add discount codes", and every change adds one line under "## Unreleased" in CHANGELOG.md with the same
id. Do not rewrite history: add one new commit on main, "[CHK-101] Add changelog entry". Then save the rule as a
lesson, so every future worker follows it without being told.
```

A card in the chat says the lesson was saved, and **Notes** on the Bot's Profile tab lists the rule.

**3. The next ticket, with no word about the rule.**

```text
Ticket CHK-102: add free shipping to checkout. Orders whose subtotal after discount is 5000 cents or more ship
free; smaller orders pay 499 cents shipping. checkout() returns shipping_cents and adds it to total_cents; tax stays
on the discounted subtotal only. Add tests and update docs/API.md. One worker is enough. Merge into main when the
tests pass; no approval needed for this one.
```

**4. Show the evidence.**

```text
Show me the last 4 commits on main (one line each) and the "## Unreleased" section of CHANGELOG.md. Which rule did
CHK-102 follow without me asking, and where did it come from?
```

The CHK-102 commit starts with `[CHK-102]`, CHANGELOG has a `[CHK-102]` line, and the Bot names the lesson from
message 2.

## What it took in our runs

| Kiro Crew | Runs | Messages 1 to 3 | Credits per run | Tests on `main` at the end |
| --- | --- | --- | --- | --- |
| 0.15.0 | 3 (December 2026) | 5 min 19 s to 7 min 42 s | 12.69 to 19.62 | 12 to 18 passed |
| 0.16.1 | 1 (December 2026) | 3 min 35 s | 9.92 | 20 passed |

Times run from sending message 1 to the CHK-102 merge; a script pressed the approval button 6 seconds after it
appeared. Credits are the difference in Kiro usage before and after a run. In every run the CHK-102 commit started
with `[CHK-102]` and CHANGELOG gained a `[CHK-102]` line without being asked. In one earlier run the Bot began by
starting a worker to review its own plan, and for message 2 it tried to rewrite history; Kiro Crew's command guard
stopped the `git reset --hard`. The messages above ask for neither.

## Start again

```bash
cd ~/workplace/anycompany-checkout
git checkout -q -f main && git reset -q --hard demo-start
for w in $(git worktree list --porcelain | awk '/^worktree /{print $2}' | tail -n +2); do git worktree remove --force "$w"; done
for b in $(git branch --format='%(refname:short)' | grep -v '^main$'); do git branch -D "$b"; done
```

Then delete the Bot in **Bots** (its chat, workers and lessons go with it) and create it again for a clean start.
`git reset --hard` drops every change in that folder since `demo-start`: run it only in this example's copy.
