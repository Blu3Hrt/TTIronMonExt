# Smoke test — one isolated run, three things proven

Written by rhythm, 2026-11-16. Procedure only; nothing here has been executed.

Everything below runs with **one simulated gift**, in a private test room or the simulator, with the
tracker running and Streamer.bot connected. No paid gift, no live audience.

## Installer note — one scoped exception

The isolate installer may force `enabled = true` on exactly one action: `IM_STUB_TrackerHandoff`, the
smoke-test stub, which the test requires to run. Every other action keeps whatever enabled state it
had. Filling an existing action never re-enables it as a general rule — a deliberately disabled
action stays disabled.

## Preparations

1. Back up `data/actions.json` (Streamer.bot) and `data/Settings.ini` (tracker) — copies, not
   permissions to edit.
2. Record the current contents of:
   - `data/ironmon-tiktok-pending.json` (expect: absent)
   - `data/ironmon-tiktok-requests.jsonl` (expect: absent)
   - `data/ironmon-tiktok-gift-review.jsonl` (expect: absent)
   - `data/Tracker-Requests.json` (expect: `[]`)
3. Confirm the tracker is running and its Stream Connect shows connected in Streamer.bot's log
   (`Tracker Connect Code`: `START:` line).

## Step 0 — prove the flag fails closed

The global `ironmon_dry_handoff` is a **bool**. Read it as `false` ONLY when it exists and is
explicitly false; absent, empty, text-typed, or unreadable all mean DRY.

Do this before any TikFinity rule is enabled:

1. Delete the global (or never create it).
2. Run `IM_TikTok_Command` manually from Streamer.bot's action menu with no open record.
3. Expect the log line `IM_TikTok_Command: DRY, chat suppressed: No open pick on this account.`

If that line appears, an absent flag cannot reach TikTok. If instead you see a `sendChatbotMessage`
broadcast or nothing at all, stop: the flag is not governing the path and step 1 is unsafe.

## Step 1 — gift arguments arrive

Fire one simulated **Game Controller** gift.

| check | expected |
|---|---|
| Streamer.bot log | `IM_TikTok_Gift: pending <corr> reward=CR_PickBallOnce window=90s` |
| `ironmon-tiktok-pending.json` | one entry: `corr`, `gift_id: "6581"`, `state: "pending"`, `expires_unix ≈ issued_unix + 90` |
| `Tracker-Requests.json` | **unchanged** — still `[]`. A gift alone must not spend the pick |
| `ironmon-tiktok-dry-chat.jsonl` | one line, `suppressed: true`, the prompt text with "90 seconds" |
| TikTok chat | **nothing.** In dry mode no line reaches TikFinity at all |

If the log shows `missing giftId/userId`, the argument keys are not what the C# reads — stop and
run the `ARGPROBE` action, do not guess further.

## Step 2 — choice pairing

Type `!ball left` from the **same** account.

| check | expected |
|---|---|
| `pending.json` | `state` moves `pending → submitting → dry_handoff_captured` |
| `requests.jsonl` | one line with the **same `corr`**, `input: "Left"`, and a `guid` |
| `pending.json` | `request_guid` equals that `guid` |
| Streamer.bot log | `corr=… state=client_request_created guid=…` |

Then type `!ball sideways` from the same account.

| check | expected |
|---|---|
| Tracker-Requests | **no new request** |
| `pending.json` | unchanged (already submitted; no new record) |
| `dry-chat.jsonl` | one clarifying line, `suppressed: true`, nothing implying a pick was taken |

Then type `!ball mid` from a **different** account that never gifted.

| check | expected |
|---|---|
| any file | unchanged |
| `dry-chat.jsonl` | "No open pick on this account.", `suppressed: true` |

## Step 3 — client handoff, captured by a stub

The hand-off target is decided by a Streamer.bot global, `ironmon_dry_handoff`:

```
true  → RunActionById(IM_STUB_TrackerHandoff)   captures arguments, writes nothing
false → RunActionById(Tracker Connect Code)     live path
```

Set `ironmon_dry_handoff = true` before this step.

| check | expected |
|---|---|
| `ironmon-tiktok-stub-handoff.jsonl` | one line with the **same `corr`**, `input: "Left"`, `reward_name: "CR_PickBallOnce"`, `reward: 03b28eaa-…`, `user_type: "tiktok"`, a stub `guid`, `stub: true` |
| `pending.json` | `state: "dry_handoff_captured"`, `request_guid` = the stub's guid |
| `Tracker-Requests.json` | **still `[]`** — the stub does not queue anything |
| tracker UI | unchanged; no ball spent |

This proves argument propagation from `SetArgument` through `RunActionById` into another action,
which is the one API behaviour the docs assert but no test had exercised. It does **not** prove the
tracker accepted anything.

## Step 3b — real starter selection (separate approval)

Only with Blu3Hrt's explicit go, and only outside a live audience:

```
ironmon_dry_handoff = false
```

| check | expected |
|---|---|
| `Tracker-Requests.json` | one request, `Args.Input: "Left"`, `Platform: "tiktok"` |
| `pending.json` | `state: "submitted_outcome_pending"` — **not** settled, not archived away |
| tracker UI | the ball picked is Left, not random |
| `Tracker-Responses.json` | terminal status for that GUID |

This step spends a real reward and changes run state, so it is not part of the isolated smoke test.

## Step 4 — duplication behaviour (no extra gift needed)

Retype `!ball right` from the same account immediately.

| check | expected |
|---|---|
| new request | **none** (record already `client_request_created`, and the window is closing) |
| review file | no bogus "additional gift" entry |

## Step 5 — restart safety

Restart Streamer.bot while a **fresh** simulated gift is pending (steps 1, then restart before
step 2).

| check | expected |
|---|---|
| `pending.json` after restart | same `corr`, same `expires_unix` — the deadline did not reset |
| if the window passed during the restart | record is `expired_unreviewed`, still present with its original deadline |
| `ironmon-tiktok-gift-review.jsonl` | an `expired_unresolved` line for that `corr` |

## What each step proves, and what it cannot

| fact | proven by |
|---|---|
| gift arguments arrive with usable identity | step 1 |
| store-before-prompt | step 1 (prompt text exists only after the record) |
| pairing + validation + random-fallback guard | steps 2, 3 |
| argument propagation into the invoked action | step 3 |
| the tracker processed a request | step 3b (separate approval) |
| deadline survives a restart | step 5 |
| a TikTok viewer reads our line | **not provable here** — live only |

## Live-only checks, deliberately separate

1. Whether TikFinity relays `sendChatbotMessage` to a real TikTok room.
2. Whether a viewer sees the prompt, or only the streamer's own app shows it.
3. Real streak frames: does a `repeatCount` rise invoke the gift action once or N times?
4. TikTok's message ceiling on that route (the provisional 200).
5. A real gift from a real viewer, end to end, including the completion line.

## Honest limits of this document

This procedure has not been run. It is designed from source reading and the client's documented
behaviour, and it will almost certainly need one correction after the first pass — the argument key
names are still unconfirmed. Any claim that every loss path is eliminated would be premature until
steps 1–5 have been exercised on this machine.
