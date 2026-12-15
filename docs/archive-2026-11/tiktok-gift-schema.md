# TikTok gift schema — what the docs settle, and what they don't

Source: [`zerodytrash/TikTok-Live-Connector`](https://github.com/zerodytrash/TikTok-Live-Connector)
event reference (`https://ttlc.docs.isaackogan.com/events/gifts-and-goals/`) and the
[gifts and streaks guide](https://ttlc.docs.isaackogan.com/guides/gifts/). Read 2026-11-16.

Implementation: `tiktok-shape.mjs` · tests: `tiktok-shape.test.mjs` (7 tests, executed).

## Settled by the documentation
`WebcastEvent.GIFT` delivers a `WebcastGiftMessage` with:

| field | meaning |
|---|---|
| `giftId` | numeric gift catalog id |
| `repeatCount` | **cumulative** count for this streak update |
| `repeatEnd` | terminal marker for a streak |
| `comboCount` | combo count |
| `groupId` | groups the frames of one send |
| `msgId` | per-frame message id |
| `user.id` / `user.uniqueId` / `user.nickname` | sender identity |
| `gift.type` | `1` = streakable |
| `gift.name`, `gift.diamondCount` | gift metadata, when present |
| `extendedGiftInfo` | metadata resolved from the gift list, requires `enableExtendedGiftInfo: true` |

Two warnings the docs make explicitly, both of which we already honour:

- **Do not count every streak frame.** `repeatCount` is cumulative; counting each update
  multiplies the action. Docs example: for `gift.type === 1`, a frame with `repeatEnd !== 1` is
  an interim update.
- **A gift id is not a transaction.** `groupId` distinguishes concurrent sends, and
  `diamondCount` is metadata, not a payout figure.

## Finalisation rule (implemented)

- **Streakable** (`gift.type === 1`): a missing `repeatEnd` blocks finalisation; the terminal
  frame is still owed.
- **Known non-streakable** (`gift.type` present and not `1`): completes on arrival.
- **Unknown** (`gift.type` absent, `null`, or `""`): **withheld.** No automatic fulfilment,
  `requiresReview: true`, `reviewReason: "unknown_streakability"`, and the ticket is parked in
  `needs_review`. An interim streak frame with omitted metadata is indistinguishable from a
  single send, so an absent field is not a discriminator and cannot authorise action. The bridge
  sends no prompt for such a gift, because inviting a pick we may not honour is worse than asking
  a human first.

Establishing streakability requires verified gift metadata or a documented discriminator — not a
default.

## Not settled by the documentation

1. **Whether TikFinity forwards these frames at all** on its local Event API. Two simulator
   attempts produced zero gift frames; that is an unexplained negative observation, and no
   upstream doc speaks to the vendor app's forwarding behaviour.
2. **The local envelope's exact shape.** TikFinity wraps events as `{event, data}`; the docs
   describe the connector's payload, not what the desktop app re-emits after its own processing.
   `unwrapGift` accepts both, which is tolerance, not proof.
3. **Whether `extendedGiftInfo` is populated** by the vendor app. If it isn't, `giftName` and
   `diamondCount` may only arrive on the inner `gift` message, or not at all.
4. **Streak framing as delivered.** Docs show interim/terminal behaviour by example; the field is
   boolean in some builds and numeric in others, so `repeatEndRaw` is preserved and
   `streakSemantics: "documented_by_example"` marks the uncertainty.
5. **Catalog identity.** `7569` for "Game Controller" came from TikFinity's own config frame — a
   catalog observation, not a verified mapping. Only a captured live gift ties id, name and
   diamond count together.

## What that changes for the next stream

The parser is no longer a question mark: fields, id-as-string handling, streak marking and
metadata fallbacks are written and tested. Capture now has a **narrow** job — confirm that frames
arrive, confirm which envelope shape they use, and confirm whether extended metadata is present.

Everything else about delivery, mappings and reward fulfilment stays exactly as unverified as
`docs/verification-status.md` says.
