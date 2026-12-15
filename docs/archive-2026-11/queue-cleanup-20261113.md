# Queue cleanup record — 2026-11-13

**What happened.** Twelve `CR_TikTokChat` requests were written into the live tracker
queue (`D:\Streaming\Streamer.bot\data\Tracker-Requests.json`) by the legacy V6.4
sub-action inside Streamer.bot's `TikTok Bridge` action. They were created by transport
probes that called `DoAction` — a probe I described as outbound-only. It was not
outbound-only: the invoked action contained a sub-action that appends to the queue.

**Backup.** `D:\Streaming\Streamer.bot\data\Tracker-Requests.json.bridge-backup-20261113-074718`

**Removed entries — all `EventKey: CR_TikTokChat`, `Platform: TikTok`, `Username: Anonymous`.**

| CreatedAt (epoch) | GUID | Input |
| --- | --- | --- |
| 1794575730 | 75d25868-a9ca-4d15-840b-0bfcfd249fee | bridge witness test |
| 1794575980 | d694d51a-2bf1-487c-bef0-bc07a1e57d69 | bridge witness test |
| 1794575996 | 7ee50521-a6b7-4f47-873f-a8789fc6d4b4 | bridge witness test |
| 1794576158 | d3b02496-629c-4b69-9103-8fa527ceb632 | bridge witness test |
| 1794576690 | b877d2f3-1302-498f-8d88-b70554ee3f27 | bridge witness test |
| 1794576708 | 5f50f288-645f-4749-97ee-fd7e186a3856 | bridge witness test |
| 1794576833 | 31280a9f-9972-41fd-89e2-d56edc622ea4 | bridge witness test |
| 1794576867 | 08545045-1858-46ca-8811-cbc6615dfb33 | bridge witness test |
| 1794577024 | 8788a1dc-7ff1-4508-93e6-a091e48bdc10 | bridge witness test |
| 1794577182 | 862ffe48-4fc3-4790-8700-8d2a729db541 | bridge witness test |
| 1794577308 | 8e01c344-9611-4e98-ba5f-d3ca881b27f5 | subscription test |
| 1794577487 | 53be7a55-1e4a-41e4-8086-3c2c1ca874c4 | bridge witness test |

**What is established.** The twelve entries were present in the queue file and are no
longer present. The file is now `[]`.

**What is not established.** Whether any consumer had already read or acted on them.
A backup preserves evidence; it does not undo a request a reader already processed.
Tracker-side effects of these twelve entries are unverified. BizHawk was not running
during the window, and `Tracker-Responses.json` showed no responses keyed to these
GUIDs at the time of removal — but a reader that consumed the file and wrote nothing
would leave no trace.

**Consent rule going forward.** No action invocation while any enabled sub-action
touches the queue. Enforced by `preflight.mjs` (exit 7), not by memory. Any further
live-queue cleanup requires Blu3Hrt's approval with the exact GUIDs and backup path
stated first.

**Rollback material.** The V6.4 source is intact at
`D:\Coding\TikTok IronMon\streamerbot\TikTokBridge.cs` (13,531 bytes, 2 references to
`CR_TikTokChat` / `Tracker-Requests.json`), so re-adding the sub-action is a paste.

It is **not** recoverable from `actions.json.bak`: that file now reports 1 sub-action
and 0 triggers, i.e. it was rewritten after the edit. Streamer.bot keeps only one
`.bak`, so it is not a version history. Whether an export was taken first is not
established from the file system — no export artefact appears in the data folder.

