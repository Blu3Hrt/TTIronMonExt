# Compile-ready package — files, install order, verification status

Written by rhythm, 2026-11-16. Nothing installed. Two C# actions, one patch, TikFinity config.

## Files

```
streamerbot/IM_TikTok_Gift.cs           action 1 — gift → pending record → prompt
streamerbot/IM_TikTok_Command.cs        action 2 — !ball / !favorite → validate → handoff
streamerbot/IM_STUB_TrackerHandoff.cs   capture-only stand-in for the tracker client (dry mode)
docs/dispatcher-diff.md                 the TikTok branch for Tracker Connect Code + corr/guid hook
docs/smoke-test.md                      one isolated procedure, dry by default
docs/streamerbot-packaging.md           lifecycle and the four separate facts
docs/arg-probe.md                       the logging-only action if argument keys disagree
docs/game-controller-one-try.md         the older end-to-end write-up (kept for reference)
```

## Install order

1. **Backups.** `data/actions.json`, `data/Settings.ini` — copies, no edits.
2. **Probe first** (optional but recommended): create `TIKTOK ARG PROBE`, fire one simulated gift,
   read the `ARGPROBE` line. If the key for the account id is not `userId`, adjust `Get()` in both
   actions — nothing else changes.
3. **Stub action.** New action `IM_STUB_TrackerHandoff` → C# → paste → compile. Note its action id
   into `STUB_HANDOFF_ACTION` in `IM_TikTok_Command.cs`.
4. **Action 1.** New action `IM_TikTok_Gift` → C# sub-action → paste `IM_TikTok_Gift.cs` → Save &
   Compile.
5. **Action 2.** New action `IM_TikTok_Command` → C# sub-action → paste `IM_TikTok_Command.cs` →
   Save & Compile.
6. **Dry flag.** Global `ironmon_dry_handoff` is a **bool**, and absence means DRY — you do not
   have to create it to be safe. Do not create it as text; a text value is treated as DRY too.
   Only an explicit bool `false` selects the real tracker client, and that is step 3b.
7. **TikFinity.** Three gift rules → Streamer.bot Action → `IM_TikTok_Gift`; one command rule for
   `!ball` and one for `!favorite` → `IM_TikTok_Command`. Enable *"Allow Streamer.bot to push
   messages to TikFinity"*.
8. **Patch `Tracker Connect Code`** — only with Blu3Hrt's approval, and last:
   - add `PLATFORM_TIKTOK`, `TIKTOK_MESSAGE_CAP` (provisional 200)
   - add the `tiktok` branch to `SendChatMessage`
   - add `Corr` property + the JSONL hook in `AddNewRequestAndSend`
9. **Run `docs/smoke-test.md`** in one sitting, dry mode, then ask before step 3b.

Note on step 8: `Tracker Connect Code` is shipped by the tracker (`VERSION 1.0.8`), and a tracker
update overwrites it — record that change as a patch, not as a setting.

## Two safety rules built into the code

**Fail closed on the flag.** `IsDry()` returns `true` unless `ironmon_dry_handoff` exists, reads as a
bool, and is explicitly `false`. Any exception, wrong type, missing global or empty value means stub
hand-off and silent chat.

**Dry mode suppresses chat, not just submission.** In dry mode no `sendChatbotMessage` is ever
emitted: the prompt or acknowledgment text goes to `data/ironmon-tiktok-dry-chat.jsonl` with
`suppressed: true`. A simulated gift therefore cannot produce a reward acknowledgment in a room.

## Compile status — done, with the real interface assembly

Compiled with Roslyn 4.11 (`Microsoft.Net.Compilers.Toolset`) against
`D:\Streaming\Streamer.bot\Streamer.bot.Plugin.Interface.dll` (Streamer.bot 1.0.7), `Newtonsoft.Json.dll`,
`Common.dll`, and the .NET 8.0.34 reference set.

```
IM_TikTok_Gift.dll            exit 0
IM_TikTok_Command.dll         exit 0
IM_STUB_TrackerHandoff.dll    exit 0
```

Two real findings that would have broken the first paste:

1. **`public class CPHInline : CPHInlineBase` is required.** Without the base class, `CPH` and `args`
   do not exist as names — 11 compile errors in the gift action alone. The `using
   Streamer.bot.Plugin.Interface;` is part of the fix.
2. **`Execute()` needs `override`.** The base declares it virtual; hiding it compiles only with a
   warning and is not the contract Streamer.bot invokes.

Compiling against the real assembly also verified the API surface I assumed:
`CPH.SetArgument(string, object)`, `CPH.RunActionById(string, bool)`,
`CPH.GetGlobalVar<T>(string, bool)`, `CPH.WebsocketBroadcastJson(string)`,
`CPH.LogInfo/LogWarn/LogError`, and the `args` dictionary.

**Still not verified:** that Streamer.bot's own in-app compiler accepts these files (it uses the
same Roslyn, so this is very likely), and any runtime behaviour. Compilation is not execution.

## What has to be exercised before any loss-path claim

Steps 1–5 of `docs/smoke-test.md`, then the live-only list. Until then the accurate statement is:

> The lifecycle is designed so a paid gift is never deleted and never auto-resubmitted, and every
> state change is written to a file. It has not been run.

## Live-only checks (separate, not covered by the smoke test)

1. TikFinity relaying `sendChatbotMessage` into a real TikTok room.
2. A viewer actually seeing the prompt.
3. Real streak frames: one invocation per send, or one per frame.
4. TikTok message ceiling on that route.
5. One real gift from a real viewer, end to end.
