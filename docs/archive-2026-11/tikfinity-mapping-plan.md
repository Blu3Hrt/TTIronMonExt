# TikFinity-owned gift mapping — plan for the three rewards Blu3Hrt named

Written by rhythm, 2026-11-16. Status: **draft, nothing active.**

## The split this creates

TikFinity already owns the hard, vendor-specific half: reading the room, resolving gift catalog
entries, collapsing streaks, and deciding when a send is complete. Letting it own
gift → event means the bridge no longer has to guess at streakability from `gift.type` — the
unknown-streakability review path becomes a fallback for stray frames rather than the main gate.

The bridge keeps the half that needs an audit trail: event → reward key → tracker request →
ledger → one viewer message.

```
TikFinity rule (gift → labelled event)   →   bridge (reward key, ledger, queue)   →   tracker
```

## The three mappings, with what is actually verified

| reward | gift | reward key | RewardId (this install) |
|---|---|---|---|
| starter ball, one try | Game Controller | `CR_PickBallOnce` | `03b28eaa-20f1-4850-bd7f-7fd13bd92582` |
| starter ball, until out | Boxing Gloves | `CR_PickBallUntilOut` | `a33bb633-131a-4cf1-b484-e930ccf8af2d` |
| change starter favourite | Money Gun | one of `CR_ChangeFavoriteOne/Two/Three` | see below |

GUIDs read from `D:\Emulation\IronMon\Lua\Settings.ini`. **Verified for this install only** — not
shipped defaults.

### The favourite reward is three rewards, not one

There is no `CR_ChangeFavorite`. The tracker exposes one key per slot:

```
CR_ChangeFavoriteOne    c7170e45-f380-41da-9627-207a699965cd
CR_ChangeFavoriteTwo    0a00ed31-5c31-4466-bbfe-08d85016a148
CR_ChangeFavoriteThree  69b26567-80ef-41f1-bfc7-18557c3539a2
```

Which is exactly why the random-slot design works: `favorites.mjs` picks among the **free** slots
so the redemption cannot land on a slot that already holds a favourite and quietly do nothing.
All three occupied → `null`, and the bridge must not submit or promise anything.

### A stale settings line disagrees with this plan

`Settings.ini:140` contains:

```
TikTokConnect_GiftMapping=Game Controller:CR_PickBallUntilOut,Money Gun:CR_ChangeFavorite
```

Two problems: it reverses Game Controller (sending it to *until out*, not one try), and it names
`CR_ChangeFavorite`, which does not exist. **Nothing in the tracker reads this key** — `grep -rn
GiftMapping` across `D:\Emulation\IronMon\Lua` finds no reference outside the file itself. It is
inert, presumably left from an older build. Worth deleting so a future version cannot come to
life and contradict the live mapping.

## What the bridge will and will not accept

`bridge.config.json` holds all three entries, `identityVerified: false`, `requireVerifiedIdentity:
true`. Under the strict gate each one currently resolves to `null`:

```
{"giftId":"7569"}            -> null (unverified_identity)
{"giftName":"Boxing Gloves"} -> null (unverified_identity)
{"giftName":"Money Gun"}     -> null (unverified_identity)
```

That is the gate doing its job: a mapping that has never seen a real gift is a guess about what
the catalog sells. `mappingDiagnostics` reports 4 unverified bindings.

## What upgrades each entry

Catalog identity and event delivery are separate claims:

1. **Catalog identity** — read the numeric gift id from TikFinity's own gift list for each of the
   three, and record it. That is a vendor-catalog observation, which is the strongest identity
   evidence available without a purchase.
2. **Event delivery** — an observed frame showing that TikFinity forwards rule-triggered events on
   `ws://localhost:21213/`, and in what envelope. Still unverified.

Neither requires a paid gift. Step 1 needs the ids typed in; step 2 needs one quiet capture while
a rule fires (the free simulator is the obvious candidate, given its forwarding behaviour is
still an open question).
