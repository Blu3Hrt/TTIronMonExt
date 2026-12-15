# Packaging the logic into Streamer.bot — no background app

Written by rhythm, 2026-11-16. Proposal. Nothing pasted, compiled, or run.

## Shape

Two actions, both inside Streamer.bot, both triggered by TikFinity events:

| action | triggered by | job |
|---|---|---|
| `IM_TikTok_Gift` | gift rule (Game Controller / Boxing Gloves / Money Gun) | store pending record, post prompt, preserve duplicates |
| `IM_TikTok_Command` | chat rule (`!ball`, `!favorite`) | validate, clear pending, hand the request to the tracker client |

Code: `streamerbot/IM_TikTok_Gift.cs`, `streamerbot/IM_TikTok_Command.cs`.

State: `data/ironmon-tiktok-pending.json` (one entry per account, `corr` + expiry), plus
`data/ironmon-tiktok-gift-review.jsonl` for arrivals that could not be prompted. Both files survive
a Streamer.bot restart, which a global variable does not guarantee in the same inspectable way.

## The three behaviours being preserved

- **90-second window** — `WINDOW_SECONDS = 90`, written into the prompt text and the record, so the
  copy and the expiry cannot drift.
- **Random favourite slot** — chosen at submit time, across all three slots, because the tracker
  replaces whatever is there and the prompt says so. No "slot is taken" logic: that would turn a
  paid change into a no-op.
- **Duplicate check** — the same Pokémon twice is rejected with the window left open; an invalid
  ball word re-prompts without touching the record.

## Why the command action does not write `Tracker-Requests.json`

That file has one owner: `Tracker Connect Code` keeps its own in-memory list and rewrites the file
wholesale. A second writer's entry would be erased on the next rewrite — silently. So the command
action feeds the client instead of competing with it.

## The Streamer.bot APIs — checked against the docs, not assumed

| call | documented signature | what it means here |
|---|---|---|
| `CPH.SetArgument(string variableName, object value)` | "Set an argument to be used in **subsequent sub-actions**" | values set in C# are visible to what runs after it |
| `CPH.RunActionById(string actionId, bool runImmediately = true)` | `true` runs the action inline "like a sub-action"; returns success | inline execution is the documented path for arg propagation |
| `CPH.RunAction(string actionName, bool)` | same, **by name** | my first draft passed an id here — wrong overload, corrected |

Sources: `docs.streamer.bot/api/csharp/methods/core/arguments/set-argument`,
`…/core/actions/run-action-by-id`, `…/core/actions/run-action`.

So the command action calls `RunActionById(TRACKER_CONNECT_ACTION, true)` — inline, with the
arguments it just set — and treats the returned bool as "the action executed", not as "a request
was written".

## Submit lifecycle (no early clearing)

```
pending  →  submitting  →  client_request_created
                        ↘  handoff_unconfirmed   (action ran, no request line)
                        ↘  handoff_failed        (call threw)
   any of these, once expired → archived with its original deadline, never deleted
```

Four distinct facts, and the code keeps them apart:

| fact | how it is known |
|---|---|
| the action executed | `RunActionById(...)` returned `true` |
| the client built a request for **our** corr | `corr` + `guid` appear in `ironmon-tiktok-requests.jsonl` |
| the tracker accepted it | a response for that GUID in `Tracker-Responses.json` |
| the viewer saw anything | live only — nothing here proves it |

`handoff_unconfirmed` exists because the first two are different: the client returns `true` and
parks requests in memory while the tracker is offline, so "ran" is not "request written".

- `submitting` is persisted **before** the handoff, with `corr`, the chosen input and the reward
  GUID. A crash mid-handoff leaves a recoverable record rather than a vanished gift.
- Records are never deleted by the happy path or by expiry. Expiry marks a state
  (`expired_unresolved`, `expired_submitted`, …) and archives a review line with the original
  `issued_unix` / `expires_unix`.
- Deadline persistence: loading marks expired records, it does not remove them, and a live record
  keeps its original `expires_unix`. Restarting Streamer.bot does not extend anyone's window.

## What stays in the Node workspace

Nothing that needs to run. The tested modules (`response-routing`, `copy`, `favorites`, `ledger`)
remain as the reference implementation the C# was mirrored from, and `parser-check.mjs` keeps
working as an offline check of the same decisions. No daemon, no port, no process to babysit.

## Still unverified, in order of risk

1. Argument key names TikFinity actually sends — the docs establish *that* they are passed, not the
   exact key spelling in the `args` dictionary. One log line settles it.
2. Whether the simulator supplies a stable account id (same probe).
3. Whether TikFinity relays `sendChatbotMessage` to a live TikTok room (delivery, live-only).
4. TikTok's message ceiling on that route (provisional 200 in the dispatcher patch).
5. Whether a gift's `repeatCount` frames arrive as separate action invocations.
6. Whether `RunActionById(..., true)` actually carries the argument stack into the tracker client —
   documented as inline execution, but only a smoke test proves it end to end.
