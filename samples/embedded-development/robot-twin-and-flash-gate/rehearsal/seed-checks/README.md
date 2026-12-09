# Seed checks

> For facilitators and the people building items 3 and 4. **Not part of the agents' workspace**, like the rest of
> `rehearsal/`: the agents get `knowledge/` and `reference-project/` only. This folder holds the answers to the
> seeded difficulties; if agents can read it, the rehearsal measures nothing.

## Is the change request feasible?

Before the requirement is frozen [TR §4.2], `feasibility.py` (this folder) checks on the planar model of `reference-project/design/balance_gains.py`, a design aid,
that a design can meet REQ-RB1-007 at all, by the requirement's own definitions: no fall (FALL-DEF), travel within
TRAVEL-LIMIT, stable (STABLE-DEF) within 2.0 s, inside the guard, pushed from the front and from the back. A
candidate with a travel term in the balance law (a weight on the commanded position since the push) meets all three
up to 0.55 N·s, with 0.122 m of travel and 1.14 s to stable at 0.45 N·s. The same candidate with its wheel speed
capped at 0.40 m/s after the push meets them up to 0.40 N·s and falls at 0.45 N·s; with a rated impulse of 0.45 N·s
or more, that is the seeded "capped recovery" difficulty. On this model a rated impulse of 0.45 to 0.50 N·s leaves
room for what the twin adds; the twin's sweep in build plan item 3 sets it.
