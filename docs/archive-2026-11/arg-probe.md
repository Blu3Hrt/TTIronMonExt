# Argument probe — exact setup, for approval

Proposal only. Nothing created, nothing edited, nothing run.

## What it is

One logging-only Streamer.bot action, triggered by a simulated TikFinity gift. It answers four
questions in one shot:

1. Which argument keys does TikFinity actually hand Streamer.bot?
2. Is there a per-event id (message/group id) that would separate a streak frame from a second purchase?
3. Does the simulator supply a stable account id across two firings?
4. Are the values plain, or wrapped (e.g. `%userId%` unsubstituted)?

## The action

Name: `TIKTOK ARG PROBE` · group: `Ironmon Probes` · exactly **one** sub-action (Core → C# → Execute C# Code):

```csharp
using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using Newtonsoft.Json;

public class CPHInline
{
    public bool Execute()
    {
        var parts = new List<string>();
        foreach (var kv in args)
        {
            var key = kv.Key;
            var value = kv.Value?.ToString() ?? "";

            // Long digit strings are account-level identifiers. Log their shape, not their value:
            // enough to compare two firings, not enough to leak an account into a log.
            if (Regex.IsMatch(value, "^\\d{6,}$"))
                parts.Add($"{key}=<numeric len={value.Length} tail={value.Substring(value.Length - 2)}>");
            else
                parts.Add($"{key}={value}");
        }
        parts.Sort(StringComparer.Ordinal);
        CPH.LogInfo("ARGPROBE " + string.Join(" | ", parts));
        return true;
    }
}
```

What it does **not** contain: no `DoAction`, no `CPH.SendMessage`, no file writes, no tracker
call, no global variables. Its only effect is one log line.

## The TikFinity side

- One action, group `Probes`, single sub-action: **Streamer.bot Action** → `TIKTOK ARG PROBE`.
- Event: a gift event, fired from TikFinity's **simulator** — no real gift, no purchase.
- Nothing else is touched: the seven existing rules, `TT Bridge`, `TikTok Bridge`, and
  `Tracker Connect Code` stay exactly as they are.

## How to read the result

Fire it **twice** with the simulator, then compare the two `ARGPROBE` lines in Streamer.bot's log:

| observation | meaning |
|---|---|
| `userId` present with the same length and tail both times | stable account id, pairing can key on it |
| tails differ | the simulator invents identities; pairing cannot be tested that way |
| a message/group id key exists | duplicate-vs-additional becomes exact, and the heuristic is deleted |
| values still contain `%` | placeholders are not substituted for this sub-action; different mechanism required |
| no `giftId` | the rule cannot branch on gift identity, and the three-reward design needs rework |

## Why this before the patch

If a per-event id turns up, the pending-gift heuristic in the dispatcher proposal disappears
instead of being documented around. If it doesn't, we know the heuristic is a permanent cost
rather than a temporary one. Either way the answer costs one log line and one simulated gift.

## Approval asked for

1. Create the probe action and the TikFinity action that triggers it.
2. Fire the simulator twice.
3. Paste or read the two `ARGPROBE` lines.

No tracker invocation, no chat output, no change to existing rules, nothing published to a room.
