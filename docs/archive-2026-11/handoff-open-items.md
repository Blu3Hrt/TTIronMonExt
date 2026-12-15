# Handoff — open items

Last updated 2026-11-13. Nothing here is authorized; each line says who can move it.

## 1. Recommended cleanup, awaiting Blu3Hrt's approval (NOT authorized)

**Disable one rule only: the `Game Controller` → `TT Bridge` event added for the
simulator test.**

Why: it is a second, independent automation path into the same broadcaster. It can invoke
Streamer.bot's `TikTok Bridge` action with none of our bridge's gift mapping, ledger, or
feedback safeguards in the loop. Leaving it enabled before a live session makes an
unfinished integration look live.

Its settings as recorded in TikFinity's `config` frame (capture `capture-step1b.jsonl`,
2026-11-13T19:53:28Z):

| field | value |
|---|---|
| trigger type | `gift` |
| gift id | `7569` |
| gift name | `Game Controller` |
| availableFor | `any` |
| enabled | `true` |
| bound action | `TT Bridge` |

Scope limits, deliberately narrow:

- **Do not** delete or modify the shared `TT Bridge` action — other events reference it.
- **Do not** touch the unrelated alerts (`Follow Alert`, `Gift Alert` at 100 coins,
  `Like Alert` at 100 likes).
- **Do not** touch `Money Gun` (id 7168) — already disabled, not part of this test.
- Record the settings above before any toggle, so the rule can be restored exactly.

## 2. Simulator forwarding behavior unknown

Recorded as a verification limit, not a defect. TikFinity's Event API is documented to
carry "all events of your TikTok livestream"; a simulated gift produced no `gift` frame
with a matching rule enabled. Simulator testing is parked — do not repeat it.

What each possible observation would and would not establish (keep these apart):

| observation | establishes | does **not** establish |
|---|---|---|
| simulated gift, no frame (already observed) | this attempt produced nothing | that simulation never forwards |
| simulated follow, no frame | one more negative observation | that all simulation stays inside TikFinity |
| simulated follow → `follow` frame | simulation *can* cross the API, for at least one type | that the gift class or that rule's binding works |
| real gift → `gift` frame on a live session | live forwarding works | anything about simulator forwarding |

Practical consequence: the bridge does not depend on simulator support, only on live
forwarding. So this question matters for reading TikFinity's behavior correctly, not for
whether the integration can ship.

## 3. Live gift payload not yet captured

Waits on a live session Blu3Hrt already intends to hold. No gift should be purchased and
no stream started to unblock this. What a live capture must yield: a `gift` frame carrying
a usable `giftId` and numeric TikTok user id. Catalog identity (`7569` / "Game Controller")
is known from the config frame but remains **unverified** until an event carries it.

## 4. Tracker round-trip — PASSED 2026-11-15

Approved by Blu3Hrt as written in `docs/step3-tests.md`, then run against the live folder.
`200 SUCCESS` in **1516 ms**, `AdditionalInfo.CommandRoles: Everyone`, 31 entries in
`AllowedEvents` (including `favorites`, `ballqueue`, both ball reward GUIDs, and the
extension events). Receipt: `receipts/roundtrip-b7d1c3a4-…-2026-11-15T20-36-20-124Z.json`.

Cleanup: our GUID was removed and nothing else. The queue was `[]` before and `[]` after;
no foreign entry appeared at any point. Both pre-test backups remain in the data folder.

**Three things this run settled, each contradicting something we assumed:**

1. **The tracker never writes `Tracker-Requests.json`.** It only reads it (`Network.updateByText`
   decodes `C.InboundFile`). The file is client-owned. Our earlier "60-second heartbeat on the
   queue file" was therefore impossible — nothing was ever going to tick. The real liveness
   signal is `ironmon_tracker/network/Requests.json`, saved every 60 s while connected; it
   ticked at 14:36:14 and the test fired on that.
2. **`Tracker-Responses.json` is transient.** The tracker rewrites it on the next poll after
   reading, so the 200 had to be copied in that window. The receipt captured it; the live file
   is `[]` again by design, not by anything we deleted.
3. **The tracker emits its own requests on connect** — `TS_Start`, `TS_GetRewardsList`,
   `TS_UpdateEvents` — queued into its own `RequestHandler.Requests`, not into our queue.

Not covered: game-state effects (none expected for this event), and anything about gifts.
`102` semantics remain untested because the event returned 200 on the first poll.

## 5. Real Ctrl+C through a real Windows console — PASSED 2026-11-13

Closed with evidence, not a console line. `node ctrlc-check.mjs` builds an isolated
fixture, seeds a foreign request, hashes the protected files, runs the real runner in
dry-run against that fixture, and forwards a genuine console interrupt.

Fixture `fixtures/ctrlc-2026-11-14T23-00-26-092Z`, `verdict.json`:

| check | result |
|---|---|
| runner exited | PASS (`signal=SIGINT`) |
| Ctrl+C actually pressed | PASS |
| queue byte-identical | PASS |
| foreign request still present | PASS |
| responses byte-identical | PASS |
| no ledger created | PASS |
| printed the release line | PASS |

7/7, verdict PASS. The dry run neither acquired nor released anything, and the seeded
foreign request survived untouched. Re-runnable any time: `node ctrlc-check.mjs`.

**Scope:** this closes the *isolated dry-run* interrupt only. It is not evidence of live
ownership release — releasing a queue the bridge actually owns goes through the tracker
round-trip in item 4, with its separately approved request and expected response.
