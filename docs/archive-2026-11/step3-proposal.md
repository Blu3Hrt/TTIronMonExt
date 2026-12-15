# Step 3 proposal — SUPERSEDED

**Do not use this document.** It mixed a live round-trip with an ownership probe, and it
claimed the bridge sends `TS_Stop` on release when `bridge.release()` sends nothing. The
current split (Test A live round-trip / Test B offline ownership) is
[`step3-tests.md`](step3-tests.md).

Kept only so the correction is traceable.

# Step 3 proposal — tracker round-trip (awaiting Blu3Hrt's approval)

Not authorized. Nothing here has been sent. Read, amend, approve or reject.

## What is being tested

One request, written by the bridge into `D:\Streaming\Streamer.bot\data\Tracker-Requests.json`,
and the tracker's answer in `Tracker-Responses.json`. It tests the file round-trip and the
bridge's ownership handling — nothing else.

## The exact request

`EventKey: TS_UpdateEvents` — a core tracker event, chosen because its own source shows it
is read-only and ungated:

- `EventHandler.lua:446` — `UpdateEvents` has **no `Process` gate**, so it does not require
  `Args.Source == "Streamerbot"` and will fulfill on its own.
- Its `Fulfill` only enumerates enabled events and returns them:
  `AdditionalInfo = { AllowedEvents = "…", CommandRoles = "…" }`. It writes no game state,
  no party, no save file, and sends no chat.
- Observed risk, stated plainly: it is `Exclude = true`, so the tracker's own save path
  (`removedExcludedRequests()`) strips it from the requests file. That is why the proof is
  the *response*, not the request's persistence.

```json
[
  {
    "GUID": "b7d1c3a4-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "EventKey": "TS_UpdateEvents",
    "CreatedAt": "2026-11-14T23:30:00.000Z",
    "Username": "Blu3Hrt",
    "Platform": "tiktok",
    "Args": { "Input": "", "RewardId": "", "RewardName": "" }
  }
]
```

A fixed GUID, recorded before the test, so every consequence can be traced to it.

## Expected response

```json
[
  {
    "GUID": "b7d1c3a4-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
    "EventKey": "TS_UpdateEvents",
    "Platform": "tiktok",
    "StatusCode": 200,
    "AdditionalInfo": { "AllowedEvents": "<non-empty list>", "CommandRoles": "<role>" }
  }
]
```

**200 is the pass.** `102` means the request was accepted and is still processing — that is
not completion, and if it appears the correct move is to stop and inspect, not to retry or
to call it a pass.

Other outcomes and what they mean, all of them stop conditions:

| status | meaning |
|---|---|
| `400` | the payload is malformed — our bug |
| `404` | the event key is not registered in this tracker build |
| `503` | the event exists but is disabled |
| `208` | duplicate GUID — a stale entry from an earlier attempt is still in the queue |
| no response at all | the tracker is not reading the folder, or is not running |

## Does it change game state

**No.** No party or box write, no battle input, no save, no chat. The only writes are:
the queue file (ours, removed again by the tracker), the response file (tracker's own), and
the bridge's ledger entry recording the attempt.

## Preconditions

1. BizHawk running with the tracker loaded, connected in file/Text mode, and **idle** — not
   in an active run, not mid-battle.
2. **No other Stream Connect client running** (the Twitch client must be disconnected).
   `TS_UpdateEvents` is `Exclude = true`, and the tracker's save path purges excluded
   requests — including ones belonging to another client. With the queue empty and no other
   client attached this is theoretical, but it is the one side effect worth naming.
3. Tracker actions in Streamer.bot that could write this queue stay **disabled** for the
   duration (the legacy writer is already removed; `preflight.mjs` checks this).
4. Blu3Hrt approves this exact GUID, event key, and expected status **before** it is sent.

## Backup, and how ownership release is verified

Backup first, to a timestamped pair: `Tracker-Requests.json` and `Tracker-Responses.json`
as they are at that moment. Current state, for the record: queue `[]`, mtime
`Nov 13 07:47`.

Release is verified by observation, not by a log line:

1. **Before** seeding: write a **foreign** request into the queue with a GUID we do not own
   (`aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee`), and keep a copy of the file's bytes.
2. Send the test request. Both entries now sit in the queue.
3. On shutdown, the bridge purges only GUIDs it wrote, then sends `TS_Stop`.
4. **Pass for release:** the foreign GUID is still present and byte-identical, our GUID is
   gone, and `bridge.ourGuids` is empty.
5. Restore the queue to the exact pre-test bytes; leave both response entries in place as
   evidence.

If the foreign GUID disappears, the release logic is wrong and the bridge must not be run
against a live folder again until it is fixed.

## Cleanup

- Queue restored byte-for-byte to `[]` (verified by hash against the pre-test copy).
- Response file: test entries kept, not deleted — they are the evidence.
- Ledger: one entry for the test GUID, marked as a test, so it never reads as a real gift.
- Recorded in `docs/handoff-open-items.md` item 4 with the GUID, both statuses, and hashes.

## What this does NOT prove

Live viewer delivery, TikTok chat receipt, gift payload shape, or that a gift can complete a
reward. It proves the tracker reads a request from this folder and answers it, and that the
bridge can take and release the queue cleanly.
