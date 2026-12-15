# Step 3 — two separate tests

**Test A: PASSED 2026-11-15** — `200 SUCCESS` in 1516 ms against the live folder, receipt
`receipts/roundtrip-b7d1c3a4-…-2026-11-15T20-36-20-124Z.json`. **Test B: PASSED** (offline,
in the suite). Details in `docs/handoff-open-items.md` item 4.

Supersedes `step3-proposal.md`, which mixed a live round-trip with an ownership probe and
included a `TS_Stop` the code does not send.

---

# Test A — live tracker round-trip (needs Blu3Hrt's approval)

One request in, one matched response out. Nothing else.

## The exact request

`EventKey: TS_UpdateEvents` — a core tracker event whose own source shows it is read-only
and ungated:

- `EventHandler.lua:446`: `UpdateEvents` has **no `Process` gate**, so it does not require
  `Args.Source == "Streamerbot"` and fulfills on its own.
- Its `Fulfill` only enumerates enabled events and returns
  `AdditionalInfo = { AllowedEvents = …, CommandRoles = … }`. No party, box, battle, save
  or chat write.

```json
[{ "GUID": "b7d1c3a4-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
   "EventKey": "TS_UpdateEvents",
   "CreatedAt": 1794699495,
   "Username": "Blu3Hrt",
   "Platform": "tiktok",
   "Args": { "Input": "", "RewardId": "", "RewardName": "" } }]
```

`CreatedAt` is **seconds**, matching the tracker's own `IRequest:new` default
(`o.CreatedAt or os.time()`). An ISO string survives, but seconds is what the tracker
produces itself, so that is what we send.

## Decoder check, not just the handler

Traced through `RequestHandler.receiveJsonRequests` (`RequestHandler.lua:105-141`) — the
first code that touches our JSON:

- **`Args` must be a table.** For an EventKey it does not recognise, the decoder reads
  `request.Args.Command` and then `request.Args.RewardId`. A missing `Args` errors the read
  before the event is ever resolved. Ours is present with all three keys.
- **`EventKey` must exist in `EventHandler.Events`.** Core events are registered at startup
  (`EventHandler.lua:278-282`, `addNewEvent` per `CoreEvents` entry), so `TS_UpdateEvents`
  resolves. If it did not, the decoder would fall through to `Args.Command` /
  `Args.RewardId` and resolve to `None`.
- **`Platform` is free text inbound**; it only matters outbound through `validateMessage`,
  and this response carries `AdditionalInfo`, not a chat message.
- `GUID` and `CreatedAt` are defaulted if absent; both are supplied so the response can be
  matched to a pre-recorded id.

## Expected response

```json
[{ "GUID": "b7d1c3a4-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
   "EventKey": "TS_UpdateEvents",
   "Platform": "tiktok",
   "StatusCode": 200,
   "AdditionalInfo": { "AllowedEvents": "<non-empty>", "CommandRoles": "<role>" } }]
```

**200 is the pass.** `102` means accepted and still processing — not completion. If it
appears, the run ends INCONCLUSIVE, not green.

| status | meaning |
|---|---|
| `400` | malformed payload — our bug |
| `404` | event key not registered in this build |
| `503` | event exists but is disabled |
| `208` | duplicate GUID — a stale entry from an earlier attempt |
| none | the tracker is not reading this folder, or is not running |

## What the runner emits on its own: nothing

Verbatim from the code:

- `trackerio.mjs` defines `buildStartRequest`, `buildStopRequest`, `buildGetRewardsRequest`
  — **none is called outside tests.** No handshake traffic exists yet.
- `bridge.release()` (`bridge.mjs:206-224`) purges only GUIDs in `ourGuids` and writes the
  remainder. It does **not** send `TS_Stop`. The earlier draft said it did; that was wrong.
- Startup writes nothing. The first write happens when a mapped gift arrives.

Consequence: the runner cannot send this probe. It is a one-shot script, below.

## Does it change game state

No. Writes are: the queue file (ours; the tracker strips it because the event is
`Exclude = true`), the tracker's own response file, and this script's receipt.

The `Exclude` behaviour is the one side effect worth naming: the tracker's save path
(`removedExcludedRequests`) drops excluded requests, which would include another client's
`TS_*` entries. Precondition: **no other Stream Connect client attached.**

## Command and timeout

```
node tracker-roundtrip.mjs --folder "D:\Streaming\Streamer.bot\data" --guid b7d1c3a4-5e6f-4a7b-8c9d-0e1f2a3b4c5d --timeout 15 --confirm
```

Verified against a fixture folder:

- exits `2` without `--confirm`, writing nothing
- exits `4` and writes nothing when the queue is not empty, printing what is in it
- writes one request, then watches for up to 15 s
- exits `0` on 200 · `5` on any other status · `3` if no terminal response in time
- writes `receipts/roundtrip-<guid>.json`, and **deletes nothing**

## Cleanup — no automatic restore

The script never deletes and never rewrites the queue on the way out.

- Expected end state: the tracker has removed its own copy of the request, the response
  entry stays as evidence, and the receipt records the queue exactly as found afterwards.
- **If the queue contains anything unexpected — a foreign GUID, a duplicate, an entry we
  did not write — stop and preserve it.** Do not restore over it and do not clear it. That
  file is the evidence, and overwriting it is how a real incident becomes invisible.

## Preconditions

1. BizHawk running, tracker loaded, Text/file mode, **idle** — not mid-run, not mid-battle.
2. No other Stream Connect client attached.
3. Streamer.bot actions that could write this queue disabled for the duration
   (`preflight.mjs` checks this).
4. Blu3Hrt approves this GUID, event key, expected status and timeout **before** it runs.

---

# Test B — ownership preservation (already proven offline; no approval needed)

Separate question: on release, does the bridge leave other clients' requests intact?

It cannot be answered on the live folder while a real tracker consumes the queue — a
missing GUID there would not distinguish a bridge purge from the tracker's own removal. So
it lives in the offline suite, on a fixture, with a fully specified foreign request.

`bridge.test.mjs` → *"release preserves a foreign request byte-for-byte and purges only
ours"*:

```json
{ "GUID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  "EventKey": "CR_TikTokChat",
  "CreatedAt": 1700000000,
  "Username": "other-client",
  "Platform": "twitch",
  "Args": { "Input": "not ours", "RewardId": "", "RewardName": "" } }
```

Seeded, then the bridge writes its own request, then releases. Asserts: the foreign entry
survives, is deep-equal, is byte-identical to its original JSON, `ourGuids` is empty, and
the ticket was parked as `ownership_changed`.

**Status: passing.** 138 offline tests, 0 failures.

---

## Script self-tests (run before pointing it at the real folder)

The success path has been exercised, not just the refusals:

| scenario | result |
|---|---|
| no `--confirm` | exit `2`, nothing written |
| queue already dirty | exit `4`, entries printed, nothing written |
| no responder | exit `3` INCONCLUSIVE, request left in place |
| stand-in tracker answers `200` | exit `0` PASS, 758 ms, `AllowedEvents` printed |
| stand-in tracker answers `503` | exit `5` STOP, no retry |
| response pre-seeded for the GUID | exit `0` PASS, 258 ms |

Receipts are timestamped (`receipts/roundtrip-<guid>-<time>.json`) so a second attempt
cannot overwrite the first attempt's evidence.

---

## What neither test proves

Live viewer delivery, TikTok chat receipt, gift payload shape, or that a gift can complete a
reward. Test A proves the tracker reads a request from this folder and answers it; Test B
proves release doesn't eat another client's work.
