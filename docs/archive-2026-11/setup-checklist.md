# Shortest remaining setup list

Written by rhythm, 2026-11-16. Ordered by risk, not by convenience. Nothing here is a broad
capture loop; each item is a small, bounded step.

## Known cosmetic collisions at launch (not defects)

**Two messages per gift is the baseline, not a bug.** `Gift Alert` fires on *min coins 100+* and speaks
for itself ("Thanks for {repeatcount}x {giftname}" + effect). The specific-gift events fire on gift
identity. After the bridge action is assigned, a Game Controller gift over 100 coins trips both rows:
TikFinity's alert, then our prompt. Expect the pair; don't chase it as a duplicate ticket.

**The alert's wording makes a different claim than ours.** A multiplier in the alert reads as "you
bought five of something", while one send is one prompt and five Roses are one obligation. It also
thanks twice in thirty seconds. Proposed, and Blu3Hrt's call since the alert is his: for the three
mapped gifts, drop the multiplier and the thanks from the alert, keep the name and the effect, and let
the prompt carry the gratitude. Nothing in the bridge needs to change either way.

## Connection state comes first

`node status.mjs` prints one line per hop: TikFinity app, Event API socket on `:21213`, Streamer.bot
on `:8080`, tracker heartbeat, and bridge file counts. It is read-only.

A dropped event socket leaves **no record anywhere** — no frame, no ticket, no log line — so it is
the only failure with no evidence trail, and therefore the first thing to check when a viewer says
they were ignored. Heartbeat `STALE` means the tracker has not written in over three minutes, which
tells you the gift could never have produced a request even if it arrived.

## 1. Bindings — ids supplied, gate still closed

| gift | gift id | reward key | RewardId (verified local) |
|---|---|---|---|
| Game Controller | **6581** | `CR_PickBallOnce` | `03b28eaa-…d92582` |
| Boxing Gloves | **6007** | `CR_PickBallUntilOut` | `a33bb633-…f8af2d` |
| Money Gun | **7168** | `CR_ChangeFavoriteOne/Two/Three` (random) | 3 slot GUIDs in `favorites.mjs` |

Ids supplied by Blu3Hrt 2026-11-16 and written into `bridge.config.json`. They are catalog
identity; every entry stays `identityVerified: false`, and nothing in this project turns that flag
on automatically. A matching frame is written to the evidence log by `gift-evidence.mjs` and stops
there — gift identity, streak handling, chat intake and viewer delivery are four separate checks,
and an observation does not open paid redemptions.

**One conflict to settle:** the rule installed in TikFinity on 2026-11-13 names gift **7569** as
"Game Controller"; the catalog id supplied later is **6581**. Bind `6581` in the bridge config and
leave `7569` logged as unmapped, so a wrong id cannot silently route to the wrong reward.

**A stale rule is not a cause of silence.** TikFinity's rules run *downstream* of the Event API, so a
gift that matches a dead rule still reaches the bridge: the overnight capture saw 28 frames while
TikFinity's own rules were active. Disabling the old `TT Bridge` rule is housekeeping (one duplicate
on-screen effect per gift), **not** a fix for a viewer hearing nothing. If a gifted viewer reports no
prompt, look at the connection state first — see below.

## 2. Identity metadata — settled by the first gift frame, whenever it arrives

Live frames must carry a usable `gift.type`. If they do not, the unknown-streakability gate parks
**every** gift in `needs_review` and gifted viewers hear nothing.

This is the highest-risk unknown in the setup, and it needs no special session: the next gift frame
of any kind answers it. Until then it stays open rather than assumed.

## 3. Chat intake — unverified

No chat frame was processed during the observed run: `run.log` contains zero chat lines. That is
weak evidence either way, since the bridge logs a chat line only when it matches an open ticket.

So `!ball` and `!favorite` intake from TikFinity's Event API is still unproven. Cheapest check: one
message in a live room while a short capture is running.

## 4. Viewer feedback — unverified, unchanged

Streamer.bot's local broadcast is the last observed hop. Whether TikTok prints the message for
viewers, and whether TikFinity relays our send, remain unverified. This is the gate on the paid
launch, not on the offline build.

## 5. One gift that may have been owed — Blu3Hrt's call

A real gift (`Rose`) from a viewer arrived during the stale process's session and produced a ticket
that expired without a selection:

```
ticket T-470cbea70cab    status needs_review    reason selection_expired
received 2026-11-16T04:13:48Z    gift_id 5655    diamond value 1
```

Whether a starter-ball reward was advertised or owed at that moment is a promotion question, not a
technical one. **Nothing was replayed, nothing will be.** Blu3Hrt decides whether it is owed.

## Cost summary

| item | cost | needs a live room |
|---|---|---|
| confirm `gift.type` when a gift frame happens to arrive | passive | no |
| resolve 6581 vs 7569 the same way | passive | no |
| chat intake | one typed message during a planned session | yes |
| viewer delivery | one approved outbound check | yes |

**No purchase and no solicited gift.** Nothing here asks anyone to send a gift, and there is no
evidence that sending one of these would be free or that Blu3Hrt can send to his own room. Chat
intake and the outbound check can be exercised in a planned session without gifts; gift frames are
observed if and when they occur.
