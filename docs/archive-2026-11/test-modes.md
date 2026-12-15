# Test modes — what each one proves, and what it does not

Written by rhythm, 2026-11-16. Rule: a mode is named by what it can prove, never by what someone
hopes to conclude from it.

## `node parser-check.mjs` — command parsing only

Proves the bridge understands viewer commands and pairs them to the right ticket. Nothing else.

| property | how it is guaranteed |
|---|---|
| no tracker request persisted | the tracker stub's folder is a fresh temp dir and its `write` diverts the payload into memory; the script asserts the folder is still empty at the end |
| no chat delivered | the chat stub only pushes text into an array |
| no ledger file | `createLedger({})` with no path, so persistence is a no-op |
| a real deadline in copy | asserts the prompt says `90 seconds` and contains no `{` |

Cases, as executed 2026-11-16 (**7/7 pass**):

1. the gift prompt quotes a real deadline, not a placeholder
2. a ball choice is paired to the open ticket (`!ball left` → `attempted_command`)
3. the tracker payload carries the viewer's choice (`Args.Input = left`)
4. an invalid choice re-prompts and leaves the pick open — the typo does not burn the redemption
5. a stranger is answered generically and never hears an acceptance line
6. a status inquiry answers from the ledger
7. the isolated tracker folder stayed empty

### What this mode cannot tell you

- whether TikFinity forwards chat messages at all — the messages are injected, not received
- whether a tracker request is accepted — the payload is built and dropped
- whether a viewer sees anything — nothing is sent
- anything about gifts, streaks, or reward fulfilment

## Capture mode — `node capture.mjs` — reception only

Writes raw frames to JSONL with `ticket_created: false`, `submitted_to_tracker: false`,
`chat_sent: false`. Imports no ledger, tracker or chat module, so it structurally cannot create an
obligation.

Proves **reception**: which events arrive, in which envelope, carrying which fields.
It does **not** prove the parser works — a `!ball left` line in its log shows a message arrived,
not that a pending ticket was found or that a choice was recorded. That is `parser-check.mjs`.

## Outbound delivery check — listed separately, not run yet

Proves *delivery*, not transport: the message printed in a live room where a viewer can read it.
Streamer.bot's local broadcast (Step 2, 2 ms, observed) proves transport only, and that milestone
must never be recorded as per-message evidence.

Requires a live room and Blu3Hrt's explicit go. It is not part of stream-day observation.

## Live gift frames — passive, no mode

No harness runs to produce them. If a gift of any kind arrives while a capture is running, it
records `gift.type` and settles the 6581/7569 conflict. If none arrives, both questions stay open
and nothing is assumed in the meantime.

## Summary

| claim | mode | status |
|---|---|---|
| commands are parsed and paired | `parser-check.mjs` | **7/7 pass, executed** |
| events arrive on the socket | `capture.mjs` | reception observed (28 frames, overnight) |
| a tracker accepts our request | `tracker-roundtrip.mjs` | **PASS** 2026-11-15, `200` in 1516 ms |
| a viewer reads our message | outbound check | **not run** |
| a gift is fulfilled end to end | none | **not verified** |
