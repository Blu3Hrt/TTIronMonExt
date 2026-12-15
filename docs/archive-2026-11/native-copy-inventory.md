# Native path — viewer-facing string inventory

Source of truth: `streamerbot/IM_TikTok_Gift.cs` and `streamerbot/IM_TikTok_Command.cs`.
These strings are produced by the Streamer.bot C# actions and are **not** managed by
`copy.mjs`. The retired Node copy module is a reference contract, not the shipping voice.

Last reconciled against source: 2026-11-17.

## IM_TikTok_Gift — prompts (one per reward type)

```
BallPrompt:
"Thank you! Choose your ball: !ball left, !ball mid, !ball right, or !ball random. You have {WINDOW_SECONDS} seconds."

FavoritePrompt:
"Thank you! Choose a Pokémon with !favorite NAME, for example !favorite bulbasaur.
 If accepted, it will replace a randomly selected favorite slot. You have {WINDOW_SECONDS} seconds."
```

`WINDOW_SECONDS` renders as `90`. Both are emitted as a single line.

## IM_TikTok_Command — replies

| id | line | when |
|---|---|---|
| no_record | `No open pick on this account.` | no pending record for this account |
| expired | `That selection window has closed. It's logged for Blu3Hrt to review. Please don't send another gift to retry.` | pending record past its deadline |
| fav_empty | `Name a Pokémon with !favorite NAME, for example !favorite bulbasaur.` | favorite pending, blank params |
| fav_duplicate | `That Pokémon is already a favorite. Choose another within your original selection window. No additional gift needed.` | name matches an existing favorite — reachable only while the window is open |
| fav_unavailable | `I could not check that against the current favorites, so nothing was submitted. It is logged for Blu3Hrt.` | favorites cache unavailable — fail closed |
| ball_invalid | `Choose: !ball left, !ball mid, !ball right, or !ball random.` | params not a valid ball word |
| error | `Something went wrong on my end - it's logged for Blu3Hrt.` | handoff threw |

## Ordering guarantee for the duplicate/expiry pair

`fav_duplicate` and `expired` are a state pair, and the selector is **window-open**, not
duplicate-detected. Enforced by control flow, not by care:

```
entry == null                        → no_record
entry.expires_unix <= now            → expired        ← returns here, before any branch
entry.reward_key == "CR_ChangeFavorite"
    CheckFavorite(text) == Present    → fav_duplicate  ← only reachable window-open
```

The expiry check sits above the favorite branch, so `fav_duplicate` cannot be emitted for a
closed window. If that ordering ever changes, this line is the thing that must change with it.

## Rules held against each line

- No `ticket`, `ledger`, `needs review`, `reason code`, `tracker`
- No instruction to send another gift (the `expired` line is the single permitted mention,
  and it forbids retrying)
- Brace-free after rendering — no `{` or `}` reaches a viewer
- No name interpolation on this path: none of these actions reads the nickname. TikFinity
  documents a nickname parameter (and `%nickname%` in message templates), so this is an
  **unused capability, not an architectural ceiling.** Deferred because personalizing would
  require porting the sanitizer (strip `@`, letters/digits/underscore/space, length cap) into
  C#, which has no such function today — not because the strings would grow. If adopted, the
  slot is pre-agreed: name first, comma after, never mid-clause.
- `!gift` does not exist on this path and must not be referenced
- **The clock is named only in the prompts, never in a correction.** `ball_invalid` and
  `fav_duplicate` deliberately omit "90 seconds": restating a duration mid-window reads as a
  fresh one, and a fresh one is a lie. `fav_duplicate` points back to "your original selection
  window" instead of quoting a number. Decision, not omission.

## Deliberate variants vs the bridge copy

| native line | bridge equivalent | status |
|---|---|---|
| `No open pick on this account.` | `{name}, I don't see an open starter pick linked to your account…` | **deliberate variant**, short form, name-free. Live-use candidate: `I don't see an open starter pick linked to your account. Blu3Hrt can check that.` |

Any future divergence gets recorded here with an owner rather than drifting.

## Applying changes

Edits to these files reach the running app only after the actions are updated in
Streamer.bot — `install-streamerbot-actions.mjs --update` refuses while the app is
running, and pasting into the in-app editor is the alternative. Source edits therefore
do not change what a dry run exercises until that step happens.
