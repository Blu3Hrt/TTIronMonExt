# The Streamer.bot-native path — configuration, not a new system

Blu3Hrt's call, 2026-11-16: stop building what already exists. He is right, and the evidence is on
this machine.

## What already exists (verified 2026-11-16)

```
Tracker Connect Code   id 29fcd439-dfe8-47c3-a7a0-f96d0aaef02c   group "Tracker Integration"
                       enabled, 1 sub-action, 25,425 chars of C#, version 1.0.8
                       writes Tracker-Requests.json, reads Tracker-Responses.json
```

That is the official Stream Connect client, running inside Streamer.bot. It already:

- writes requests and reads responses on a one-second loop
- answers the tracker's handshake (`TS_Start`, `TS_GetRewardsList`, `TS_UpdateEvents`, `TS_Stop`)
- gates every request on `_allowedEvents`, so an unknown reward id is ignored
- completes or cancels a Twitch redemption **only** when the response carries both `RewardId` and
  `RedemptionId` — so a TikTok request with no `RedemptionId` can never touch a Twitch reward

Its `Execute()` has exactly two entry paths:

```csharp
if (!string.IsNullOrEmpty(VARS.CommandId))  ProcessCommandEvent();      // chat command
else if (!string.IsNullOrEmpty(VARS.RewardId)) ProcessChannelRedeemEvent();  // "redeem"
```

Neither is "gift". But nothing stops a gift from *supplying* the second one.

## The missing link, and it is not code

TikFinity's Streamer.bot Action sub-action transmits placeholders (documented at
`tikfinity.zerody.one/streamerbot-integration`):

```
%userId%  %username%  %nickname%  %giftId%  %giftName%
%coins%   %repeatCount%  %commandParams%  %likeCount%  ...
```

So the whole path is configurable:

```
TikFinity: gift Game Controller
  └─ Action: Set Argument rewardId = 03b28eaa-20f1-4850-bd7f-7fd13bd92582
             Set Argument user     = %username%
             Set Argument userId   = %userId%
             Set Argument userType = tiktok
             Set Argument rewardName = CR_PickBallOnce
  └─ Execute Action → Tracker Connect Code (29fcd439-…)
        └─ writes one Tracker-Requests.json entry
              └─ tracker applies the native reward
```

Three TikFinity rules, three reward ids, no new program:

| gift | rewardId to set |
|---|---|
| Game Controller (6581) | `03b28eaa-20f1-4850-bd7f-7fd13bd92582` |
| Boxing Gloves (6007) | `a33bb633-131a-4cf1-b484-e930ccf8af2d` |
| Money Gun (7168) | one of `c7170e45…` / `0a00ed31…` / `69b26567…` (random slot — pick in the rule) |

## What this replaces, and what it does not

Replaced: the Node bridge's outbound half — request building, queue merge, response polling,
handshake. That code was correct but redundant now. Keeping it would mean two writers on one queue,
which is the failure this project spent a week designing around.

Not replaced, and worth naming plainly:

1. **The viewer's actual choice.** A gift-driven request carries `Input` empty. Whether the tracker
   then asks for a ball pick, or applies it with no choice, is unverified — and it decides whether
   `!ball left` needs a bridge at all.
2. **Dedupe and audit.** The tracker does not know a streak fired twice; the client writes one
   request per invocation. Two `repeatCount` frames = two picks unless the rule fires once. That is
   a TikFinity-side setting (streak handling), not a code problem — but it must be checked, not
   assumed.
3. **Choice pairing and the ledger.** If the viewer's pick arrives as a chat message, something has
   to pair it with a pending request and remember the outcome. The tracker owns the queue, not the
   conversation.

## Recommendation

Wire the three rules, prove one gift-shaped invocation in isolation (arguments set, request written,
tracker responds), and then decide whether anything is left that genuinely needs the Node bridge.
Most of it, most likely, is not.

The one check before wiring: does the tracker accept a ball-pick request whose `Input` is empty.
If it applies the pick itself, the bridge's remaining job is audit only. If it waits for a choice,
pairing is the one piece worth keeping — and it is one function, not a system.
