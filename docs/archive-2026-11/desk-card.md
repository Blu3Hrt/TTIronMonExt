# Desk verification card — IronMon ↔ TikTok bridge

**Milestone:** Path A runner assembled; integration verification underway.
**Not** "complete", and **not** stream-ready. Live viewer delivery and the full
prompt → correction → acceptance cycle remain unverified.

All commands run from the workspace folder. Read exit codes, not vibes.

| Command | What it proves | Exit codes |
| --- | --- | --- |
| `node --test` | the offline suite (currently 137 tests) | non-zero = failure |
| `node sbactions.mjs "TikTok Bridge"` | the action exists, is enabled, and can broadcast | `0` enabled · `1` disabled · `2` nothing listening · `3` not found |
| `node sbwitness.mjs` | a real `sendChatbotMessage` frame reached the bus | `0` broadcast seen · `1` action ran, nothing broadcast · `2` no server |
| `node main.mjs --dry-run --config <file>` | the runner observes without writing — needs a config file first | `4` config missing · `5` invalid config · runs until Ctrl+C |
| `node ctrlc-check.mjs` | the dry-run shutdown is inert: builds its own fixture, hashes, interrupts, compares | `0` all checks pass · `1` something changed |

---

## Step 0 — Dry-run interrupt ✅ closed 2026-11-13

**The command is `node ctrlc-check.mjs`.** It does the whole check itself:

1. creates a throwaway fixture under `fixtures/`, seeds a **foreign** request, writes a
   config that points only at that fixture (unroutable ports, so a dry run cannot reach
   the real setup),
2. hashes `Tracker-Requests.json` and `Tracker-Responses.json` and lists the folder,
3. starts the real runner in dry-run against the fixture,
4. press **Ctrl+C** once,
5. re-hashes, compares, and writes `verdict.json` + `verdict.txt` next to the fixture.

**Pass:** `PASS — 7/7 checks`, exit `0`: runner exited on `SIGINT`, queue byte-identical,
foreign request still present, responses byte-identical, no ledger created, release line
printed.

**Stop:** any check fails, or the run ends without a real interrupt.

> Do **not** run a bare `node main.mjs --dry-run`. It needs a config file that does not
> exist by default and exits `4`; creating a production config just to repeat this check
> is the detour this command removes.
>
> **Scope:** this closes the *isolated dry-run* interrupt only. It does not prove live
> ownership release — releasing a queue the bridge actually owns is a different path, and
> it stays covered by the tracker round-trip approval below.

## Step 1 — Gift payload capture (TikFinity simulator)

Trigger a gift in TikFinity's Actions & Events simulator with `--dry-run` running.

**Pass:** an event frame arrives with usable identity — `giftId`, numeric user id,
`groupId` — not merely a connected socket.

**Stop:** simulator events never reach `ws://localhost:21213/`.

**Then:** a simulated gift **never activates a mapping by itself**. Record it as
`simulated`, confirm the gift's real catalog identity, and only then set
`identityVerified: true`. A synthetic id that trusted itself would be the worst
possible outcome of a capture test.

## Step 2 — Chat transport witness (Streamer.bot)

1. `node sbactions.mjs "TikTok Bridge"` — expect `enabled: true`, at least one
   sub-action, and the broadcast call detected.
2. `node sbwitness.mjs` — expect `broadcastSeen: true`, exit 0.

**Pass:** exit 0 and a captured frame.

**Stop:** any non-zero exit. Do not retry blind — read what the JSON says:

| Observation | Meaning |
| --- | --- |
| `status: "ok"`, no frame, `subActionCount: 0` | the action is an empty shell; add the C# sub-action |
| `status: "ok"`, no frame, sub-actions present | the action broadcasts somewhere else, or the code has no broadcast call |
| `status: "error"` | action name differs, was deleted, or the request was rejected |
| connect refused on every port | Streamer.bot's WebSocket Server is not running |

A frame arriving at the witness proves Streamer.bot broadcast it. It does not prove
TikFinity received it, and it says nothing about TikTok accepting it. Live delivery
stays pending.

## Step 3 — Tracker round-trip (BizHawk) — PASSED 2026-11-15

Ready check first: `ironmon_tracker/network/Requests.json` in the tracker install ticks
every 60 s while connected. `Tracker-Requests.json` does **not** tick — the tracker only
reads it, so waiting on it never passes.

1. Record which Streamer.bot tracker actions are enabled — that list is the thing you
   restore, not a folder.
2. Disable only the competing tracker actions. **Keep Streamer.bot running:** it
   carries our chat transport. Disconnecting the whole application would disable the
   very feedback path we are testing.
3. Declare the test request and its expected response **before** sending it.

Run: `node tracker-roundtrip.mjs --folder "D:\Streaming\Streamer.bot\data" --guid <guid> --timeout 15 --confirm`

**Pass:** the declared response arrives, our test GUID is cleared from the queue, and
no foreign GUID appears. Result on 2026-11-15: `200` in 1516 ms, 31 allowed events,
`CommandRoles: Everyone`; queue `[]` before and after.

**Stop:** any unexpected response — rejection included — or a foreign writer. Inspect
before retrying. `102` is *processing*; `200` is *completion*. They are not
interchangeable.

The response file is transient: the tracker rewrites it on its next poll, so the receipt
(`receipts/roundtrip-<guid>-<time>.json`) is the copy that lasts.

## Step 4 — Restore and reconcile

- Confirm the test GUID's disposition: answered, cleared, or still queued.
- Confirm the bridge released ownership (`release` log line, zero parked tickets).
- Restore the recorded action states from step 3.
- Do **not** restore a whole folder backup over live files as routine cleanup.

---

## Still unproven after all four steps

- TikTok accepting and displaying chat in a live room.
- Gift → prompt → choice → acceptance on a real gift.
- Simulcast behaviour with a second reader of the request queue.
- The exact gift catalog identities behind every mapping.
