# Game Controller → one try, configuration-native

Written by rhythm, 2026-11-16. Nothing here has been applied: no rule was created, no argument was
set, no settings file was edited.

## Finding 1 — an empty `Input` is not rejected, it is *resolved randomly*

Read from the installed tracker (`D:\Emulation\IronMon\Lua`, 9.4.0), `network/EventHandler.lua`:

```lua
-- CR_PickBallOnce.Process
EventHandler.queueRequestForLater("BallRedeems", request)
...
local input = Utils.toLowerUTF8(request.SanitizedInput)
if Utils.isNilOrEmpty(input) then
    input = Utils.toLowerUTF8((request.Args or {}).RewardName or "")
end
local direction, ballNumber = parseBallChoice(input)
TrackerScreen.PokeBalls.chosenBall = ballNumber
EventHandler.Queues.BallRedeems.HasPickedBall = true          -- consumed here
```

`parseBallChoice` matches the configured words (`O_WordForLeft` = "Left", "Mid", "Right",
"Random"), and **when nothing matches it returns a random ball**:

```lua
-- Otherwise, default to a random ball choice
local keyword = tostring(event["O_WordForRandom"] or "")
local ballNumber = TrackerScreen.randomlyChooseBall() or math.random(3)
```

So the answer to "what happens with empty input" is: the redemption is consumed as a **random**
pick, immediately, and `HasPickedBall` latches. There is no later opportunity to supply a choice.

**Consequence:** submitting a reward request before the viewer's choice is settled spends the gift
on a coin flip. Pairing must happen *before* the tracker sees the request — which is what Cadence
said, and now we have the line of source that proves it.

## Finding 2 — the Streamer.bot argument syntax is NOT established

I proposed `%userId%` / `%username%` in the previous message from TikFinity's docs page. That was
too quick, and the screenshot's brace-style placeholders (`{giftname}`, `{repeatcount}`) are
evidence that the *message* placeholder syntax is braces.

What I could verify locally: the installed Electron bundle (`C:\Program Files\TikFinity\resources\app.asar`,
version 1.0.4) contains **neither** `%userId%` **nor** `{giftname}`. The UI is served remotely, so
the placeholder table is not on disk and cannot be read here. Current state:

| syntax | evidence |
|---|---|
| `{giftname}`, `{repeatcount}`, `{coins}`, `{likecount}`, `{totallikecount}`, `{comment}`, `{submonth}` | Blu3Hrt's screenshot of *Send Chatbot Message* |
| `%userId%`, `%username%`, `%giftId%`, `%commandParams%` | TikFinity docs page for *Streamer.bot Action* |
| what Streamer.bot actually receives as `args` keys | **unverified** |

### The 60-second probe that settles it (no stream, no gift)

1. Create a Streamer.bot action **"Arg Probe"** with one sub-action: Core → C# → Execute C# Code:

   ```csharp
   public bool Execute() {
       CPH.LogInfo("ARGPROBE " + Newtonsoft.Json.JsonConvert.SerializeObject(args));
       return true;
   }
   ```

2. In TikFinity, create one action with the Streamer.bot Action sub-action pointing at it, and use
   the built-in **simulator** to fire a test gift.
3. Read Streamer.bot's log line starting `ARGPROBE`.

Whichever keys appear — `userId`, `%userId%`, `giftname`, something else — is the real contract.
Answer it once and every rule after that is copy-paste.

## Finding 3 — what the tracker client needs, exactly

`Tracker Connect Code` (`29fcd439-…`, enabled, v1.0.8) enters its request path only when `args`
carries `rewardId` or `commandId`:

- `rewardId` present → writes `{RewardName, RewardId, RedemptionId, Input, Counter}` and leaves
  `EventKey` empty so the tracker resolves which reward fired
- `_allowedEvents` gate: an unknown `rewardId` is silently ignored
- `Input` is what `parseBallChoice` reads, so **the viewer's choice must arrive as `Input`**
- no `RedemptionId` → the Twitch-fulfil branch is skipped entirely (`CompleteIfChannelRedeem`
  returns unless both `RewardId` and `RedemptionId` are present), so a TikTok request can never
  touch a Twitch reward

## The workflow, one gift end to end

```
TikFinity rule "Game Controller → ball pick"
├── Action 1: Send Chatbot Message
│     "{nickname}, thank you! Choose your ball: !ball left, !ball mid, !ball right,
│      or !ball random. You have 90 seconds."
│     (brace syntax as shown in the app; nickname placeholder per the screenshot table)
├── Action 2: Streamer.bot Action → "Ball Pick: remember who owes a choice"
│     stores {userId, expiry} so the next !ball from that account is accepted
└── (no request is written here — the gift alone must not spend the pick)

TikFinity chat-command rule "!ball"
├── Action 3: Streamer.bot Action → "Ball Pick: submit"
│     Set Argument rewardId  = 03b28eaa-20f1-4850-bd7f-7fd13bd92582
│     Set Argument user      = <tiktok username arg>
│     Set Argument userId    = <tiktok user id arg>
│     Set Argument userType  = tiktok
│     Set Argument rewardName= CR_PickBallOnce
│     Set Argument input     = <the !ball parameter>
│     Execute Action → Tracker Connect Code (29fcd439-…)
└── Tracker applies the pick, answers 102 → 200, and posts its own completion line
```

## The one custom step, named

**Pairing** — remembering that this account owes a ball choice, until when, and refusing a `!ball`
from anyone who does not. It cannot be configuration because it is state: TikFinity rules are
stateless, and the tracker's own queue only holds requests that were already submitted.

It belongs in Streamer.bot, not in a new process: `CPH.SetGlobalVar` / `CPH.GetGlobalVar` already
exist and `Tracker Connect Code` uses them. Roughly thirty lines of C# in two small actions.

Everything else — prompt, submission, response handling, Twitch-reward safety — is existing
configuration.

## What this retires

The Node bridge's request building, queue merge, response polling and handshake: all already
implemented in v1.0.8. Keeping the bridge alive alongside it means two writers on one queue.

Still worth keeping, if anything: an audit log of what each viewer was told and what the tracker
answered. That is a logging question, not a plumbing one, and it can be a Streamer.bot action.

## Gap closure (per Cadence, 2026-11-16)

### 1. Store before prompting

The prompt goes out only after the pending record is written:

```
pending_<userId> = {expiresUnix, rewardId, issuedAt}
```

`CPH.SetGlobalVar` persists across restarts. A repeated gift invocation **must not overwrite an
unexpired record**: if a valid pending entry exists, the prompt is suppressed (the viewer already
has a window). Expired entries are replaced. This prevents a second gift from silently resetting
the first one's deadline and preventing both from being distinguishable.

### 2. Validate before submitting

Accepted input, case- and space-insensitive: `left`, `mid`, `middle`, `right`, `random`.
Anything else — blank, a typo, another viewer's command — **stays pending**: no submission, no
clearing of the pending record, window unchanged, so the viewer can correct inside the original
window.

The tracker's random fallback is precisely what this blocks: `parseBallChoice` treats unrecognised
input as "pick a random ball", and `HasPickedBall` latches at that moment.

### 3. The TikTok return route — verified, and it does not exist today

`TrackerConnectCode.cs`, line 298 and `SendChatMessage` (lines 374-390):

```csharp
if (!string.IsNullOrEmpty(response.Message)) SendChatMessage(response.Message, response.Platform);

private void SendChatMessage(string msg, string platform) {
    if (platform.ToLower().Equals("youtube")) CPH.SendYouTubeMessage(...);
    else CPH.SendMessage(...);     // Twitch chat
}
```

A request tagged `tiktok` falls into the `else`, so **the tracker's completion line goes to Twitch
chat, never to TikTok**. Native response handling exists; the return *route* for TikTok does not.

Two honest options:

| option | what the viewer on TikTok hears |
|---|---|
| leave it | nothing after the prompt; the completion line appears on Twitch only |
| one small action of ours | reads the response file for our reward, broadcasts `sendChatbotMessage` through TikFinity |

Option two is the piece worth building if a TikTok completion matters in v1 — roughly twenty
lines, in Streamer.bot, alongside the pairing actions. It is a *forwarder*, not a ledger.

### Recovery logging — what and where

`CPH.SetGlobalVar` for state; one append-only log line per stage for recovery:

```
gift_received     userId, giftId, receivedAt
choice_accepted   userId, choice, submissionAt
submitted         rewardId, username, choice, acceptedAt
outcome           status, messageText, seenAt
```

The submission GUID is generated inside the tracker client, so it is not available to a sibling
action. Matching the outcome therefore uses *reward id + username + window*, and must be recorded
as approximate correlation rather than presented as a GUID-keyed fact.

## Open, and unverified

- The placeholder names Streamer.bot actually receives (the 60-second probe settles it).
- Whether the simulator supplies a stable account id — inspect the probe output, do not assume it.
- `{nickname}` personalization: not established by the screenshot's placeholder list, so prompts
  ship without a viewer name until it is verified.

## Order of work, when Blu3Hrt approves

1. Run the arg probe, write down the real key names.
2. Create the two pairing actions (custom step).
3. Create the Game Controller rule and the `!ball` command rule.
4. Fire one simulated gift in the simulator, confirm: prompt appears, request appears with the
   right `Input`, tracker answers, completion line arrives.
5. Only then wire Boxing Gloves and Money Gun the same way.
