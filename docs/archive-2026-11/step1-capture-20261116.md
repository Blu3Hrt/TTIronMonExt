# Step 1 evidence — gift frames observed on the TikFinity Event API

Recorded by rhythm, 2026-11-16. **Provenance: unplanned.** These observations came from a stale
`main.mjs --dry-run` process left running since 2026-11-13 06:54, not from a capture session. The
process was pointed at a fixture folder, so it created no obligations and wrote nothing to the
live queue. It was stopped on 2026-11-16 after its log was preserved.

Source of truth: `%LOCALAPPDATA%\hermes\profiles\rhythm\cache\scratch\cadence-fixture\run.log`
(1,235,638 bytes) plus its sibling `bridge-ledger.jsonl`. Copy kept as
`run.log.saved-<timestamp>`.

## What this settles

**TikFinity does forward gift frames to a local Event API client on `ws://localhost:21213/`.**

The parked question — *"simulator forwarding behavior unknown"* — was a statement about the free
simulator, and it does not generalise to live frames. The client that logged these is not
TikFinity's UI: it was a Node process holding its own WebSocket connection.

```
28 gift observations   7 distinct gifts   12:54:55 → 05:14:30 (local, overnight)
```

| gift | observations |
|---|---|
| Heart Me | 14 |
| Ice Cream Cone | 6 |
| Popular Vote | 2 |
| Blu3 Dino | 2 |
| Hearts | 1 |
| Money Gun | 1 |
| Night Star | 1 |

One of Blu3Hrt's three rewards — **Money Gun** — appears in this list, so the gift is real in this
room, not a guess from a catalog page.

## The one fully-recorded example

`Rose`, sent 2026-11-16T04:13:48Z, produced a complete ledger entry:

```
gift_id          5655
gift_name        Rose
tiktok_user_id   7160383732948223022      (stable numeric account id)
viewer_username  asurahendo
gift_event_id    7708617728244960031      (msgId — dedupe identity)
diamond_count    1     source: data.diamondCount
repeat_count     1
streakable       true
streak_closed    false → true (second frame, 3 s later)
```

So a single frame carries everything the bridge needs for attribution and deduplication:
**catalog identity (`giftId`), stable account id (`user`), and a per-send identity (`msgId` /
`groupId`)**. No TikFinity rule has to relay any of it.

## What this does not settle

- **Viewer delivery.** Nothing here shows a message reached TikTok chat. Streamer.bot's broadcast
  is still the last observed hop.
- **Raw frame shape.** The log records parsed fields, not the wire bytes. `run.log` proves the
  fields arrived; an actual capture file still has to preserve the envelope for the record.
- **Gift ids for the other two rewards.** Only `Rose` (5655) has a recorded id. Game Controller,
  Boxing Gloves and Money Gun need their ids read from TikFinity's gift list or from a blocked-gift
  observation with the observation log wired up.
- **Rule-triggered handoff.** Whether TikFinity rules fire anything additional for these gifts is
  still unobserved — and, per the finding above, not required for the data path.

## Consequence for the plan

The bridge does not need TikFinity to *pass* anything. It needs a **gift id → reward key** table,
and the Event API supplies the rest. TikFinity rules stay optional, useful only for on-screen
alerts or chat effects Blu3Hrt wants independently of the redemption.

## Connection behaviour (observed, not explained)

`run.log` contains **24,675** `TikFinity disconnected; retrying in 3s` lines against **2**
`TikFinity connected` lines. The client never held a steady session, so gift frames arrived during
short connected windows rather than in a continuous stream.

That is *not* evidence that a second WebSocket client is refused — a local server can serve several
clients, and this client's own flapping is the simpler explanation. It does mean two things for the
design:

1. Reconnect handling is load-bearing, not defensive polish.
2. De-duplication on `msgId` is what makes a flapping connection survivable: a frame replayed after
   a reconnect must not create a second ticket.

Cleanup note: the stale process was an **untracked background consumer collecting viewer gift data
for three days**. That is the problem — not port contention. It was stopped on 2026-11-16 after its
log was preserved.
