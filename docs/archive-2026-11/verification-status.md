# Verification status

Last updated by: rhythm, 2026-11-16

Rule: a row states what was **observed**, not what was built. "Broadcast observed on the
local bus" and "a viewer read a message" are different claims and never share a cell.

## Capability matrix

| capability | state | evidence |
|---|---|---|
| Module contracts (routing, copy, ledger, tracker io, config, shutdown) | **PASS** — automated | `node --test`: **186 passing**. Unit and contract level; see the caveat below. |
| Streamer.bot accepts `DoAction` and broadcasts `sendChatbotMessage` | **PASS** | Step 2, real bus, frame observed in **2 ms**, `otherBroadcasts: []` |
| TikFinity receives our chat frame | **NOT VERIFIED** | Requires the vendor app to acknowledge on a live room |
| TikFinity forwards gift frames to a local client | **OBSERVED** | 28 frames, 7 gifts, overnight 2026-11-15/16 — `docs/step1-capture-20261116.md`. Unplanned: a stale dry-run process, not a capture session. |
| TikTok prints the message to viewers | **NOT VERIFIED** | Requires a live room; no delivery channel demonstrated |
| Tracker reads one request and answers it | **PASS** | Step 3, `200` in **1516 ms**, 31 allowed events, queue `[]` before and after, receipt on file |
| Gift → ticket → tracker request, end to end | **PARTLY OBSERVED** | One real gift (Rose) produced a complete ticket; no tracker request has been built from it yet |
| A viewer's pick is applied in game | **NOT VERIFIED** | Depends on the two rows above; never exercised |
| Voluntary chat send from the runner | **NOT RUN** | Gated by `room_liveness_unknown`; the send path is stubbed in tests only |
| Held viewer copy (locked-pick line) | **HELD** | Releases only on an observed `409` + `ReasonCode: ball_redeem_locked` + matching GUID |
| Tracker patch | **PROPOSED** | Installed tracker untouched; acceptance tests unexecuted by design |
| Streamer.bot actions installed and compiling in-app | **PASS** | 155 → 157 actions; two `CS` errors found and fixed (`CPHInlineBase`, `Environment.ProcessPath`); zero errors on load |
| Dry mode blocks chat and tracker handoff | **PASS** | Step 0: `IM_TikTok_Command: DRY, chat suppressed: No open pick on this account.` |
| Gift intake → pending record → 90 s prompt | **PASS** | Isolated run, `smoke-data/`; `Tracker-Requests.json` unchanged |
| Duplicate arrival preserved, not overwritten | **PASS** | Review line `reason: pending_exists`, one record kept |
| Choice pairing reaches the stub with matching `corr` | **PASS** | `ironmon-tiktok-stub-handoff.jsonl`, `input: "Left"`, guid echoed back onto the record |
| Invalid choice / stranger account | **PASS** | Record stays `pending`, nothing submitted; stranger told no open pick |
| Deadline survives a Streamer.bot restart | **PASS** | `corr` and `expires_unix` identical across a verified process exit and fresh start |
| TikFinity's own argument handoff | **NOT VERIFIED** | Arguments were injected via `DoAction`; the vendor rule has not delivered them |
| Stub invoked by the tracker client with a real request | **NOT VERIFIED** | `dry=true` throughout; the live branch is unexercised |

## Isolated smoke test — 15 checks passed, 0 failed

Run 2026-11-16 20:41–20:57 CST against the installed actions, with `dataFolder` pinned to
`smoke-data/`, dry mode on, stub handoff only, synthetic account ids. Production folder verified
**absent** for all four bridge files before and after.

Two defects were found by running it, neither visible in any offline test:

- **A disabled action returns `true` and does nothing.** The stub inherited `enabled: false` from the
  pre-existing empty action, so `RunActionById` reported success while no code ran. The installer now
  forces `enabled` for that one named action only.
- **`CloseMainWindow()` is a silent no-op when the window is in the tray.** The restart check first
  "passed" without a restart happening. `WM_CLOSE` on the main handle closed it cleanly (`count=0`),
  after which the deadline check became a real result.

## What the 166 tests do and do not cover

They are **automated module and contract tests**, not end-to-end integration tests. They exercise
named paths: a duplicate response, an unattributed GUID, a malformed status, an uninterpretable
terminal code, a replay after success, a manual-resolution conflict, a failed send, an unmapped
gift, an ambiguous mapping, a dirty queue, a refused `--confirm`, an interrupt mid-run.

They do **not** establish that a gift reaches the tracker, that a viewer sees anything, or that
any reward completes. No suite can promise that. Two hops — TikFinity receipt and TikTok
delivery — have no test that could pass offline, and the gift→ticket hop has never been fed real
input.

## Field 1 — Verification progress

Stand-in tested → real broadcast observed → live viewer cycle verified. Only stage two is
reached.

## Field 2 — Paid-launch gate

**CLOSED.** Opens only when a live prompt → acceptance → correction cycle passes on top of the
rows still marked unverified above. Offline progress does not move this field.

## Recommendation for the next stream

**Receive-only capture.** Run `capture.mjs` during a planned stream and learn the real gift
payload. Do not activate gift mappings or paid redemptions on the strength of the offline work:
the mapping is unverified, delivery is unverified, and the tracker's response path has only ever
answered a query we wrote ourselves.

## Milestone wording that is earned

> Offline: 166 automated tests green, real Streamer.bot broadcast observed, and one read-only
> tracker round-trip returned `200` with real data. TikFinity receipt, TikTok delivery, live gift
> payloads, activated mappings, and any viewer-facing cycle remain unverified.
