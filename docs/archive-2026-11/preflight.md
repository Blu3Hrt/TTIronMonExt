# Preflight: Streamer.bot's two roles

Read this before any live test. The single most expensive mistake in this setup is
confusing two independent Streamer.bot jobs and disabling the wrong one.

## Role A — chat transport (we depend on it)

Streamer.bot carries our **outbound TikTok chat**. The bridge connects to Streamer.bot's
main WebSocket Server and calls `DoAction`; the action broadcasts
`{"action":"sendChatbotMessage","args":{"message":"..."}}`; TikFinity posts it to chat.

If Streamer.bot is closed, the bridge cannot tell a viewer anything: no prompt, no
acceptance, no correction. Every reply in `copy.mjs` dies silently.

**Never disable this to prove ownership.**

## Role B — tracker client (must be released)

Streamer.bot's Tracker integration also writes and clears
`D:\Streaming\Streamer.bot\data\Tracker-Requests.json`. The tracker accepts whichever
client speaks and each client clears the queue, so two writers eat each other's
requests. Exactly one client may own that file.

Ownership is released by disabling the **tracker actions only** — actions whose
sub-actions read or write the Tracker request/response files, for example
`Tracker Connect Code` and `Connection Data Folder`. It is **not** released by
closing Streamer.bot.

| Goal | Wrong action | Right action |
|---|---|---|
| Give the bridge the request queue | Close Streamer.bot | Disable the tracker actions |
| Keep chat replies working | — | Leave Streamer.bot running and connected |

## Preflight checks, in order

1. **Chat transport is alive.** With `TikTok Bridge` enabled, run:
   `node sbclient.mjs 8090 "TikTok Bridge" "bridge test"`
   Pass = text appears in TikTok chat. Fail = stop; nothing downstream is testable.
2. **Request queue is ours.** Read `Tracker-Requests.json`. Any GUID in it that the
   bridge did not create is a foreign writer — `findForeignGuids()` in
   `trackerio.mjs` is the check. A dirty queue means Role B is still live.
3. **Clear, don't squat.** Empty the queue of our own GUIDs before releasing
   ownership. Leftover requests are not inert: the other client will execute them.
4. **Handshake.** The bridge must send `Args.Source = "Streamerbot"` and
   `Args.Version = "1.0.5"` on `TS_Start`, or the tracker never leaves `Listen` and
   nags about updates.
5. **Reward list.** `TS_GetRewardsList` must carry the real reward list. An empty
   answer silently disables every reward event.

## Possible causes — hypotheses, not diagnoses

Each row is a candidate, not a verdict. Several of them produce the same symptom, so
keep the exact response, the exact timeout, and the raw frames before concluding
anything. `sbwitness.mjs` reports `doActionReply`, `elapsedMs` and `timedOut` for
this reason: the next step should follow evidence, not a guess.

| Symptom | Possible causes |
|---|---|
| No `Hello` frame | Wrong port; wrong server type (Custom vs main); server not started; bind address excludes loopback |
| `DoAction` returns an error status | Action name typo; action deleted; action disabled; request shape rejected |
| `ok` but no broadcast observed | Action ran without the C# broadcast sub-action; broadcast sent but our client not yet subscribed; broadcast delayed past the timeout |
| Requests vanish or double-fire | Two clients on the queue; leftover GUIDs from a previous owner |
| Replies stop mid-stream | Streamer.bot disconnected; action disabled mid-session; TikFinity lost its own connection |
| Tracker UI stuck on "Connecting" | Handshake missing `Args.Source`; missing `Args.Version`; DataFolder empty or wrong |
| Rewards greyed out in Streamer Connect | `TS_GetRewardsList` answered empty; reward ids not yet bound |

Evidence to keep for every run: the full witness JSON, the Streamer.bot response
frame verbatim, and the timestamp of the attempt.


## Known ceiling

Simultaneous redemption clients on one tracker are **unsupported** in v1. One owner
at a time, enforced by the toggle plus the foreign-GUID preflight. A `Platform`
filter on the Twitch side reduces chat cross-talk but is not access control.
