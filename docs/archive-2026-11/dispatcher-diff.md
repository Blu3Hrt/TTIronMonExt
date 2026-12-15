# Proposed dispatcher diff — teaching `SendChatMessage` where TikTok goes

Proposal only. Nothing in `Tracker Connect Code` has been edited; the file was read, not written.
Owner's decision: Blu3Hrt.

## Why this point, and not a forwarder

The client already holds the full response when it decides where to send:

```csharp
// TrackerConnectCode.cs:298
if (!string.IsNullOrEmpty(response.Message)) SendChatMessage(response.Message, response.Platform);
```

`response.Platform` is the platform echoed by the tracker. Verified in the installed tracker,
`network/RequestHandler.lua:193`:

```lua
-- processAndBuildResponse
Platform = request.Platform,
```

and `RequestHandler.lua:135` keeps it through the queue as well. So a request we tag `tiktok`
comes back tagged `tiktok`, with `GUID` and `Message` intact. Routing here needs **no** reward-id
or username matching — the response is already the right one.

## The diff

```csharp
// new constant, beside the existing ones
private const string PLATFORM_TIKTOK = "tiktok";
// TikTok's ceiling on this route is unpublished and untested. 200 is a PROVISIONAL value borrowed
// from the YouTube path; treat it as a placeholder to be measured, not as a limit we confirmed.
private const int TIKTOK_MESSAGE_CAP = 200;

private void SendChatMessage(string msg, string platform)
{
    var target = (platform ?? string.Empty).ToLower();

    if (target.Equals(PLATFORM_YOUTUBE))
    {
        foreach (string chunk in SplitMessageIntoChunks(msg, YOUTUBE_MESSAGE_CAP))
            CPH.SendYouTubeMessage(chunk.TrimStart(COMMAND_PREFIX), true);
    }
    else if (target.Equals(PLATFORM_TIKTOK))
    {
        // Hand the line back to the app that owns TikTok chat. Same chunking, same prefix strip.
        foreach (string chunk in SplitMessageIntoChunks(msg, TIKTOK_MESSAGE_CAP))
            CPH.WebsocketBroadcastJson(JsonConvert.SerializeObject(new
            {
                action = "sendChatbotMessage",
                args = new Dictionary<string, string> { { "message", chunk.TrimStart(COMMAND_PREFIX) } },
            }));
    }
    else
    {
        foreach (string chunk in SplitMessageIntoChunks(msg, TWITCH_MESSAGE_CAP))
            CPH.SendMessage(chunk.TrimStart(COMMAND_PREFIX), true);
    }
}
```

- Twitch and YouTube branches keep their exact existing behaviour; the `else` still catches every
  unknown platform, so nothing that works today starts routing to TikTok.
- `using Newtonsoft.Json;` is already at the top of the file (line 9).
- The broadcast shape matches the vendor's documented `sendChatbotMessage` push, and requires
  TikFinity's *"Allow Streamer.bot to push messages to TikFinity"* setting to be on.

**This is a local fork of a file the tracker ships.** `VERSION = "1.0.8"` is compared against the
tracker's own copy, so a tracker update will overwrite the branch without warning. Record it as a
patch with a test, not as a setting.

## Correlation hook (second tiny edit)

The GUID is generated inside the client, so nothing outside could see it. And a GUID alone
identifies the *tracker request*, not the pending record that produced it — so the hook writes a
durable line pairing both, to `data/ironmon-tiktok-requests.jsonl`:

```csharp
// in Vars, beside the existing properties
public string Corr { get { return getValue("corr"); } }

// AddNewRequestAndSend, before WriteRequestsToOutbound()
try {
    System.IO.File.AppendAllText(
        System.IO.Path.Combine(DATA_FOLDER, "ironmon-tiktok-requests.jsonl"),
        JsonConvert.SerializeObject(new {
            at = DateTime.UtcNow.ToString("o"),
            corr = VARS.Corr,
            reward = VARS.RewardId,
            input = request.Args.ContainsKey("Input") ? request.Args["Input"] : "",
            guid = request.GUID,
        }) + "\n");
} catch { }
```

A log line scrolls; a file survives. This is what turns "handed off" into a checkable fact — the
command action writes `handed_off`, and the presence of `corr` in this file proves the client
actually built the request. If the line is missing, the record stays for recovery and is never
resubmitted automatically.

**The hook needs `DATA_FOLDER` to resolve to the same folder the client already uses** — it does,
since the constant is `data` relative to the Streamer.bot working directory.

## Pending-gift behaviour — the part that is still not settled

Cadence's correction is right: a second **distinct** gift must not vanish behind prompt
suppression, and a duplicate delivery of the *same* gift is a different case.

What we have to distinguish them: nothing yet. TikFinity's documented placeholder list carries no
per-event id (`%giftId%`, `%repeatCount%`, `%coins%`, `%userId%` — no message or group id), so at
the Streamer.bot layer two frames from one streak and two purchases look identical.

Therefore the proposal is:

| situation | action |
|---|---|
| no pending entry | write `pending_<userId>` with a fresh `corr`, prompt |
| pending entry live, args identical | prompt suppressed, **arrival still recorded** as `probable_duplicate` |
| pending entry live, args differ | prompt suppressed, no overwrite, recorded as `additional_gift` |

**Every arrival is preserved for review.** Identical arguments do not justify discarding an
invocation: two genuine back-to-back gifts of the same kind are exactly what identical arguments
look like, and the heuristic cannot tell them from a duplicated frame. So the classification is a
label on a stored record, never a reason to drop one.

Review line, appended to `data/Gift-Review.jsonl`:

```json
{"at":"…","corr":"…","reason":"pending_exists","classification":"probable_duplicate|additional_gift","giftId":"…","repeatCount":0}
```

No ticket, no prompt, no tracker request. A human reads it before anything is owed, and a real
second gift is visible there rather than silently absorbed.

## What is still unverified, and what it blocks

| unknown | blocks | how it gets settled |
|---|---|---|
| placeholder names SB receives | every rule | the arg probe, 60 s, simulator |
| whether the simulator supplies a stable account id | testing the pairing action safely | same probe output |
| TikTok message ceiling | the chunk constant above | first real send, or vendor docs |
| streak frames vs repeat purchases at the SB layer | the duplicate heuristic | the probe, if it exposes a per-event id |

Until the first row is answered, "ready to wire" is not a claim I can make.
