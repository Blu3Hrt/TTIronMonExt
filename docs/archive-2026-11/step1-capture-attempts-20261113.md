# Step 1 capture — corrected findings, attempts 1 and 2 (2026-11-13)

Supersedes the "zero configured events" claim in `step1-capture-20261113.md`. The
observation there (no gift frame) stands; the interpretation of the config frame did not.

## My error, stated plainly

`inspect-capture.mjs` read `record.events`. TikFinity nests the payload under
`record.data.events`, so the tool printed `events listed in config: 0` for a frame that
carried seven rules. I reported that as a root-cause candidate. It was a tooling bug.

The harness's own field-shape summary prints paths and showed `events.0.actions.0`,
`events.0.enabled`, `events.0.trigger.type` — the contradiction was already on screen.

The inspector now reads `record.data ?? record` and the comment says why. A tool that
editorializes becomes evidence that lies to the next reader; this one did.

## What the config frames actually contain

Both captures list the same **7** rules.

| # | trigger | enabled | gift id | gift name | bound action |
|---|---|---|---|---|---|
| 0 | follow | true | – | – | Follow Alert |
| 1 | min_coins (100) | true | – | – | Gift Alert |
| 2 | likes (100) | true | – | – | Like Alert |
| 3 | subscribe | false | – | – | – |
| 4 | gift | attempt 1 **false** → attempt 2 **true** | **7569** | **Game Controller** | TT Bridge |
| 5 | gift | false | 7168 | Money Gun | TT Bridge |
| 6 | chat_message | false | – | – | TT Bridge |

Attempt 2 confirms Blu3Hrt's edit landed: rule 4 flipped `enabled=false` → `enabled=true`
between captures.

## Observations

- `state_update` in both: `{actions_toggle_state:1, sounds_toggle_state:1, tts_toggle_state:1, chatbot_toggle_state:1}`.
- Attempt 1: gift rule for 7569 **disabled**, simulation fired, no gift frame.
- Attempt 2: gift rule for 7569 **enabled**, simulation fired, no gift frame.
- `gift` frames across both captures: **0**.
- `D:\Streaming\Streamer.bot\data\Tracker-Requests.json` still `[]`, mtime 07:47 — neither simulation wrote to it.

## Hypotheses: one dead, three open

- **Dead:** "TikFinity requires a configured event in order to forward gifts." Seven events
  were configured from the first capture onward, including a gift rule for the exact
  simulated gift. Configuration was never absent, so it cannot explain the silence.
- **Open:** the Actions & Events simulator fires the bound action locally and never emits
  to the Event API.
- **Open:** the Event API forwards only from a connected live room.
- **Open:** the capture window did not overlap the moment of the simulation. The file ends
  at 19:53:28 with no later frames, and the click time has not been established.

## Next test — no spend, no real gift

1. `node capture.mjs capture-step1c.jsonl`, wait for the `send a test gift` line.
2. Fire the Game Controller simulation, then **wait 15 seconds before Ctrl+C**.
3. Note the wall-clock time of the click.

A gift frame = Step 1 passes with a real payload. No frame = the simulator is not a
forwarding test, and the open question is TikFinity's Event API scope, not our parser.

## Gift identity, graded honestly

`giftId 7569 / "Game Controller"` comes from TikFinity's own event catalog, not from an
event payload. It is **catalog identity**: usable as a candidate mapping entry, still
unverified until an actual gift event carries the id.

## Status

Step 1 **not passed**. No ticket, no submission, no chat send occurred during either
attempt — capture refuses to create obligations by construction.

## Correction: the last event timestamp is not the stop time

A quiet socket produces no later records, so "the file ends at 19:53:28" says nothing
about when Blu3Hrt stopped the harness. That inference is withdrawn.

The harness now records its own window, in the same file, on every run:

- `harness_start` — pid, endpoint, output path, node version, argv
- `socket_open` / `socket_close` (code, reason) / `socket_error` / `socket_reconnect_scheduled`
- `harness_stop` — reason, `durationMs`, total frames, gift frames, per-event counts, socket state

Verified end-to-end against the real TikFinity socket with a self-timing window
(`--duration 6`): three harness records written, frames counted, exit 0.

```
=== harness: harness_start @ 20:07:38.675Z {"pid":64332,"endpoint":"ws://localhost:21213/",...}
=== harness: socket_open   @ 20:07:38.775Z {"attempt":0,...}
=== harness: harness_stop  @ 20:07:44.693Z {"reason":"duration_elapsed","durationMs":6000,"frames":2,"gifts":0,...}
```

`--duration <seconds>` exists so a window is declared rather than inferred, and so
nobody has to press Ctrl+C at the right moment.

## Documented Event API scope

TikFinity's own Event API page (`tikfinity.zerody.one/tiktok/dapi`) states:

> "TikFinity offers you a WebSocket endpoint that allows you to receive all events of
> your TikTok livestream."

Envelope: `{"event": "...", "data": {}}`, with documented event names `chat`, `gift`,
`share`, `follow`, `like`, `roomUser`, `subscribe`, and `data` following the
TikTok-Live-Connector structure.

Two things follow. The documented scope is the **livestream**, not the local simulator —
which is consistent with a simulated event producing no frame, but is not a statement
that simulation is excluded. And the frames we actually receive (`config`,
`state_update`) are not in the documented event list, so the API also emits undocumented
control frames.

## `TT Bridge` action: read-only UI inspection (2026-11-13)

Inspected TikFinity's own Actions page through the OS accessibility tree — no clicks, no
execution, no edits. The window was already open on `tikfinity.com/app/actions`.

**What the app itself reports about `TT Bridge`:**

Its sub-actions are `Screen 1`, `10`, `0`, and
`Streamer.bot Action "TikTok Bridge"`.

Two conclusions follow, both from the app's own labels:

1. **It is not receive-only.** `TT Bridge` chains into Streamer.bot's action named
   `TikTok Bridge` — the action we inspected earlier, whose single sub-action is the C#
   broadcaster that emits `{"action":"sendChatbotMessage"}`. So this path produces chat
   output, not just internal bookkeeping.
2. **The name says nothing about silence.** An unchanged tracker queue was never going to
   prove this action inert, and it didn't: the two are unrelated surfaces.

The same page also shows three other Streamer.bot-bound actions — `IM_TT_CommandForward`,
`IM_TT_GiftForward` — which are separate and were already disabled on the Streamer.bot side.

Also visible on that page: TikFinity's **Event Simulator** offers `Simulate Follow`,
`Simulate Share`, `Simulate Subscribe / Super Fan`, `Simulate Likes`, and a gift picker
currently set to `Game Controller` with a `Simulate Gift` button. It is a first-class UI
feature, not a hidden dev tool — and it still produced no Event API frame.

Deeper detail (exact sub-action arguments) would need either opening the action editor,
which is a UI mutation Cadence ruled out, or a settings screenshot from Blu3Hrt with any
private values hidden.

## Open item (recorded as a verification limit, not a defect)

**Simulator forwarding behavior unknown; live gift payload not yet captured.**

No need to go live or purchase a gift to unblock this. Gift-payload verification waits on
a live session Blu3Hrt already intends to hold; offline fixtures and the separately
approved tracker round-trip continue in the meantime.

## `TT Bridge` action: disk inspection failed (kept for the record)

- `AppData\Roaming\tikfinity\browser_profile` (IndexedDB, Local Storage) — no `TT Bridge` string
- `AppData\Roaming\tikfinity-electron-v2\Partitions\tikfinity` (IndexedDB `https_tikfinity.com`) — no match
- No JSON/SQLite config file under either profile; the app is a web app whose state is not in a plain readable store

So the action's contents are **unknown**, not proven silent, and an unchanged tracker
queue does not establish that it never ran. The cheap read is the UI: Actions & Events →
`TT Bridge` → its sub-action list. Opening it for inspection is not running it.

## What is recorded and stands

**The matching rule was enabled, and no gift frame was observed from the simulation.**
That neither establishes the simulator's forwarding contract nor rules out every other
configuration requirement.
