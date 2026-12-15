# Response routing — one order, and a fallback that cannot go silent

Implementation: `response-routing.mjs` · tests: `response-routing.test.mjs` · **executed, 155
tests green** across the suite.

Every tracker response passes through the same four steps, in this order. The order is the
design; re-deriving it at a call site is how the silence creeps back in.

## 1. Attribution

The response GUID must match a request **we actually submitted**. If it does not, the response
is unrelated traffic: no ledger write, no ticket change, no message to our viewer.

A stranger's `409` is not "an unrecognized ending for our request." It is somebody else's
business, and treating it as ours would let random traffic manufacture viewer updates and
rewrite tickets that were fine.

For troubleshooting, the decision carries a `diagnostic` record instead of a ledger write, so
the caller can keep it in a **separate, bounded log** — never as a reward obligation.

## 1b. Protection — a settled record never regresses

If the ticket is already `completed` or `resolved`, **no later response may change it or speak
about it.** A duplicate `208` does not invalidate an earlier success, a straggling `102` cannot
un-complete it, and a late predicate hit or a `503` after the payoff says nothing about what
already happened. The response is recorded in the diagnostic log with
`reason: completed_record_protected` and applied to nothing.

This sits before shape validation on purpose: an unparseable status arriving *after* a confirmed
success is not evidence the success was false, so it must not be able to drag the ticket into
review.

Protection is scoped to settled records. The same `208` on a still-processing ticket is
ambiguous, and takes the terminal fallback like any other uninterpretable ending.

## 2. Shape

A missing or malformed `StatusCode` is a **protocol anomaly**, not an ending. It is persisted
with `reason_code: protocol_anomaly` and the original response preserved verbatim — and it
notifies nobody, because we do not know that the reward ended and will not claim that it did.

`"20O"`, `NaN`, `{}`, `""` and `undefined` all land here. None of them is "not 102, therefore
terminal."

## 3. Known outcomes

`102` → processing. `200` → completed. Registered predicates (currently
`isBallRedeemLocked`) → their own branch, with their own reason code.

## 4. Terminal fallback

**Any valid, matching, terminal response that no predicate claims becomes `needs_review`,
persisted with the original response, and the viewer gets the review line.**

That is the rule above all predicates. An unanticipated code — a future `409` reason, a `503`,
a `208` a duplicate-ticket path produced, a number nobody has invented yet — lands in review
rather than in silence. The next new code needs its own line only to be *more specific*; it
never needs a branch to prevent the viewer hearing nothing at all.

This is why the review line's wording has to stay boundary-free and blame-free. It is the one
sentence in the set that absorbs a case nobody anticipated, so it cannot assume what happened.

## Persist before notify
`applyRouting` writes the ledger record first, then sends. Enforced by assertion, not by
convention: the ordering test stands a status read inside the chat send and requires it to
already see `needs_review`.

Without that, a viewer who runs a status command in the gap gets the older "in progress" line
one second after chat told them it needs a look. Two commands, two stories, one system — and
the viewer's reasonable conclusion is that the bot is broken.

## Every notification records what was said, what was accepted, and what a viewer may have seen

Three facts, three fields, because collapsing them loses the one that matters:

| field | meaning |
|---|---|
| `intended_text` | the sanitized string we tried to send — **survives a failed send** |
| `sent_text` | what the transport accepted, or `null` |
| `viewer_may_have_seen` | `"yes"` · `"no"` · `"unknown"` — its own field, never derived from `sent_text` |

A string handed to the transport is not proof the viewer read it. Delivery stays `"unknown"`
until demonstrated separately; an observed **local broadcast** is transport evidence, not viewer
evidence, and still yields `"unknown"`.

`"no"` is reserved for evidence that the message never left — a transport reporting
`rejected_before_send`, or an exception explicitly marked `preDispatch`. **A plain thrown error
is not that evidence:** a timeout can fire after the bytes were sent, so an ambiguous failure is
recorded as `attempt: "failed"`, `dispatched: "unknown"`, `transport_evidence: "outcome_unknown"`,
`viewer_may_have_seen: "unknown"` — with `intended_text` kept either way, so a correction can say
*"the bot tried to tell you X and it may not have reached you"* rather than either claiming
delivery or pretending nothing was said.

`dispatched` is tri-state for the same reason: `true` only when dispatch was observed, `false`
only when a pre-dispatch rejection is confirmed, `"unknown"` when an attempt happened but the
outcome did not survive the exception. Replacing "definitely not sent" with "definitely
dispatched" would be the same error pointing the other way.

| shape | attempt | dispatched | transport_evidence | viewer_may_have_seen |
|---|---|---|---|---|
| transport accepted | `sent` | `true` | `transport_accepted` | `unknown` |
| local broadcast observed | `sent` | `true` | `local_broadcast_observed` | `unknown` |
| timeout / bare exception | `failed` | `"unknown"` | `outcome_unknown` | `unknown` |
| pre-dispatch rejection | `rejected` | `false` | `rejected_before_send` | `no` |
| delivery demonstrated separately | `sent` | `true` | any | `yes` |

A successful live test demonstrates that the delivery path works. It does not make every
subsequent message delivered, so that milestone must never be written into a per-message record.

That third sentence is the reason the field exists: with only "we have text / we don't," a
failed send, an unverified send and a delivered message all collapse into one shape.

`!gift` also has a job here — a viewer whose acknowledgment may never have arrived can ask, and
the answer comes from state rather than from whether one message landed.

## Resolution conflict — the one replay that earns attention

Protection stops a settled record from moving. It does not stop a *machine event* from
contradicting a *human decision*, and that case is different in kind:

> A late success arriving after a ticket was **manually resolved without confirmed fulfillment.**

The router does not reopen the ticket, does not send a second completion line, and does not
decide who is right. It appends a conflict record (`record_type: "conflict"`,
`reason_code: "late_success_after_manual_resolution"`) and raises a diagnostic with
`attention: true` for Blu3Hrt. If the human *did* confirm fulfillment, the same `200` is a
harmless replay: protected, silent, diagnostic only.

The conflict record also carries `prior_notification_delivery` — the earlier completion line's
`viewer_may_have_seen`, defaulting to `"unknown"` when absent. Blu3Hrt is looking at a record
where a human decided one thing and the machine did another; if he speaks and refers to a message
the viewer may never have received, that makes it worse.

Replay protection guards state transitions. It does not make any past statement true, and it is
not a ban on a human explaining that a claim was wrong.

## Deduplication

The once-per-ticket limit applies to **unprompted** fallback messages only. The state persists;
the noise does not. A viewer who asks later gets the same review answer on demand, for as long
as the ticket exists.

## Attribution also buys the copy

Because step 1 runs first, the review line only ever addresses a viewer whose GUID matched a
request we submitted. There is no risk of telling a stranger their unrelated request needs
review, and the sentence does not have to hedge about whether it is really theirs. The routing
does the hard work; the line gets to stay plain.

## What is not implemented

- The chat send itself. `applyRouting` takes an injected `notify`, so the ordering is proven
  without a live room, and the outbound gate (`room_liveness_unknown`) still applies to
  voluntary sends.
- Any predicate beyond the locked-ball one. Everything else currently lands in review, which is
  the intended safe default rather than a gap.
