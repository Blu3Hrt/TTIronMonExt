# Upstream patch proposal — a distinct status for a blocked ball redeem

**Status: proposal only. Blu3Hrt's installed tracker has not been touched.**

Written against the live install `D:\Emulation\IronMon\Lua` (tracker 9.4.0), verified by
source reading on 2026-11-15. Line numbers are from that build.

## Approval request

1. **The patch itself** — apply to a copy first, diff, then decide. Nothing here is
   authorized by anything else in this document.
2. **The viewer line is not released by this patch.** Not by a merge, not by a review, not by
   green tests against an uninstalled file. It is released only by observing a `409` that
   carries `ReasonCode: ball_redeem_locked` **for the matching request GUID**, from a patched
   tracker, during a controlled test — a bare `409` proves something conflicted, not what.
   That verification needs no paid gift, no TikTok LIVE session, and no disruption to a live
   challenge run; viewer-facing delivery is a separate gate. If the patch never runs on
   Blu3Hrt's install, the line never ships, and nothing in v1 depends on it.

   The predicate exists in code and is tested (`isBallRedeemLocked`): status, reason and GUID
   must all match, and a bare `409`, a wrong reason, a mismatched GUID, `200`, `102` and `null`
   each fail it. Against every install that exists today it returns false, because no shipped
   tracker emits `409`.

**Proposed versus executed.** Every tracker-side case in §7 is a *proposed acceptance test*.
None of them has been executed, because the code they test does not exist yet. The bridge's
145 passing tests prove the *client* handles the shapes; they are not evidence that the Lua
patch passes anything.

---

## 1. The defect

`RequestHandler.processAndBuildResponse` (`network/RequestHandler.lua:232-237`):

```lua
local readyToFulfill = not event.Process or event:Process(request)
if not readyToFulfill then
    response.StatusCode = RequestHandler.StatusCodes.PROCESSING   -- 102
    return response
end
```

Every refusal and every "not yet" leaves by that one door. A request blocked because the
seed already has a starter pick is indistinguishable on the wire from one that is simply
waiting for the player to reach the lab.

And it does not just look queued — it **stays** queued:

```lua
if response.StatusCode ~= RequestHandler.StatusCodes.PROCESSING then
    RequestHandler.removeRequest(request.GUID)
end
```

`RequestHandler.lua:177-179`. A 102 is never removed, and `request.SentResponse = true`
means it is never answered again. The entry leaks for the life of the session.

## 2. Two further protocol defects found alongside it

**`AutoComplete = true` is attached to the blocked 102.** For any reward-type event,
`processAndBuildResponse` pre-fills:

```lua
response.AdditionalInfo = { RewardId = …, RedemptionId = …, AutoComplete = true }
```

(`RequestHandler.lua:195-200`). On success this is overwritten by the event's own
`O_AutoComplete`; on a 102 there is no success path to overwrite it. So a ball redeem that
can never be applied is reported with the one flag that instructs a client the redemption may
be completed. That is an instruction on the wire, not evidence that anything was refunded or
left unconsumed — those are separate claims and neither is established here.

**A blocked request is queued anyway, and viewers can see it.**
`CR_PickBallOnce.Process` calls `queueRequestForLater("BallRedeems", request)`
(`EventHandler.lua:641`) *before* the lock check at `:642`. The blocked request is inserted
into `EventHandler.Queues.BallRedeems.Requests` — and `EventData.getBallQueue`
(`data/EventData.lua:1274-1279`) counts exactly that table to build the `!ballqueue` reply.
So a redeem that can never be applied inflates the pick count viewers are told about:

```
BallQueue ► 2 ball picks in queue        -- one of them is unfulfillable
```

Two collections, one request, one leak.

## 3. Verified lifecycle — when a lock clears

| question | finding |
|---|---|
| set at | `EventHandler.lua:659` (game already has a Pokémon → past the lab), `:693` (after a successful one-try pick), `:736`/`:777` (same for until-out) |
| cleared at | only `EventHandler.reset()` (`:45-52`), which rebuilds `Queues.BallRedeems` |
| reset called from | only `Network.initialize()` (`Network.lua:57`) |
| `Network.initialize` called from | `FileManager.executeEachFile("initialize", …)` at `Main.lua:178` — **on game load**, not on Connect, not on an in-game new run |
| effect | the lock lasts for the life of the loaded game session |

**So the lifecycle answer is: it does not clear within a run, and it does not clear on a new
run started inside the same loaded game.** It clears when the game is loaded again and the
tracker re-initializes.

That is why the wording question stays open: "this run" is what players understand, "this
seed" is what the code means, and the verified boundary is the game session — a third thing
neither phrase names. Do not settle the copy until Blu3Hrt picks which inaccuracy he can
live with, because the accurate phrase ("until the game is reloaded") is not viewer language.

## 4. What the blocked request consumed

Nothing in game state. It does not set `HasPickedBall`, `ChosenUsername` or
`ChosenDirection` (all three are assigned at `:672-674`, after the lock check returns), and
it does not move the chosen ball. It does insert itself into the internal ball queue (see
§2) and it is never removed.

What it "consumed" outside the tracker is a channel-points redemption, which is the client's
business, not the tracker's. The tracker has no refund concept and this patch does not add one.

## 5. Proposed change (minimal)

No new event, no behavior change on any path that works today.

1. `RequestHandler.StatusCodes.CONFLICT = 409`.
2. `CR_PickBallOnce` / `CR_PickBallUntilOut` `Process`, on the already-locked branch, attach
   a reason to the request instead of only returning false:
   ```lua
   request.BlockedReason = "ball_redeem_locked"
   return false
   ```
   No boundary in the identifier. `seed` and `run` are both wrong — the lock clears on game
   load, which is neither — and a reason code that names the wrong boundary gets quoted later
   by someone who trusts it.
3. `processAndBuildResponse`, before the generic `not readyToFulfill` branch:
   ```lua
   if not readyToFulfill then
       if request.BlockedReason then
           response.StatusCode = RequestHandler.StatusCodes.CONFLICT
           response.ReasonCode = request.BlockedReason
           response.Message = RequestHandler.validateMessage(
               "Ball pick not applied: starter selection is locked for this game session.",
               request.Platform)
           return response
       end
       response.StatusCode = RequestHandler.StatusCodes.PROCESSING
       return response
   end
   ```
   The `Message` must stand alone. Third-party `409` handling is unverified and only our client
   reads `ReasonCode`, so a human reading the raw response has to get the whole story from that
   sentence. "Game session" is operator language on purpose: it is the detail that surprises
   people — a new run inside the loaded game does not clear the lock.
4. Keep `ReasonCode` a separate field from `Message`, so a machine branches on the former and
   a human reads the latter. `Message` says "not applied" and stays silent on duration.
5. On the blocked branch, set `AutoComplete = false`. That is an instruction to a client, and
   nothing more: it does not refund a redemption, does not prove one was left unconsumed, and
   does not establish that any third-party client honours it.
6. **Terminal cleanup must cover both collections.** Removing the request from
   `RequestHandler.Requests` (which a non-102 status does for free) leaves it in
   `EventHandler.Queues.BallRedeems.Requests`. Preferred fix: **check the lock before queuing**
   — move `queueRequestForLater` below the `CannotRedeemThisSeed` branch at `:642`, so the entry
   never exists. If ordering cannot be changed safely, remove by GUID afterwards:

   ```lua
   EventHandler.Queues.BallRedeems.Requests[request.GUID] = nil
   ```

   Either way: do **not** set `request.IsCancelled`. That flag routes a re-read of the same
   GUID into `FAIL` with `"Cancelled."` (`RequestHandler.lua:216-220`), which would report a
   cancelled request where the truth is "blocked by state". And do not touch
   `ActiveRequest` — the locked branch never assigns it (`:644-646` runs only when the lock is
   clear), so a stale clear could only damage a legitimate waiting pick.

   Existing leaked entries need no migration; `EventHandler.reset()` clears the table on game
   load.

Free consequences: the request is removed (non-102), the leak closes, and the client gets a
terminal answer it can act on. That is why the diagnosis fix and the lifetime fix are the
same patch.

## 6. `409` versus `503`

- `503` already means "this event is disabled" in this protocol (`RequestHandler.lua:24`).
  Reusing it would conflate "the operator turned the reward off" with "the run is past the
  lab" — the two need different handling and different copy.
- `409` is unused by the tracker today. `RequestHandler.receiveJsonRequests` ignores status
  codes on the inbound path, so no reader-side surprise exists.
- **Unverified:** how third-party clients treat an unknown code. The reference Streamer.bot
  C# is *not* on disk in this install — `network/StreamerbotCodeImport.txt` is 0 bytes — so
  I can describe this proposal's effect on our client and cannot claim it for others.
  Mitigation: the change only affects requests that are already permanently stuck, so a
  client that ignores 409 is no worse off than today, provided it does not read 409 as
  success.

## 7. Test plan

**Tracker side — PROPOSED acceptance tests. None executed; the patch does not exist yet.**

1. Two consecutive one-try redeems in a fixture: first reaches the lab path, second returns
   `409` with `ReasonCode == "ball_redeem_locked"` and `AutoComplete == false`.
2. **`RequestHandler.Requests` is clean** after processing — the blocked GUID is gone.
3. **`EventHandler.Queues.BallRedeems.Requests` is clean** — same GUID absent, asserted
   separately, because passing (2) proves nothing about the ball queue.
4. **`!ballqueue` count is unchanged by a blocked redeem.** `EventData.getBallQueue` reports
   the same number before and after the blocked request; no phantom pick appears.
5. **A valid waiting request survives intact.** With one legitimate until-out redeem pending
   in the lab, a blocked request must leave: that GUID present in both collections, its
   `ActiveRequest` unchanged, `ChosenUsername`/`ChosenDirection` unchanged, and the counted
   queue size exactly 1.
6. A blocked request never sets `HasPickedBall` / `ChosenUsername` / `ChosenDirection`.
7. An until-out redeem that is merely waiting still returns `102`, not `409` — the new code
   must not swallow legitimate processing.
8. `Message` is non-empty and within the platform cap.
9. Regression: `TS_UpdateEvents`, `CR_ChangeFavorite`, and `CMD_*` events return exactly what
   they returned before the patch.

10. **The release condition for held copy binds three things, not one.** A status code, its
    reason, and the request GUID it answers must all match before the viewer line ships:
    a bare conflict proves something conflicted, not why, and a correct reason arriving on a
    different GUID proves nothing about ours. Express it as a tested predicate rather than a
    sentence in a document — status alone, reason alone, a mismatched GUID, a success status
    and a processing status must each fail it. This verification is also cheaper than it
    sounds: a controlled tracker test satisfies it, so no paid event, no live session, and no
    disruption to a real run is required. Delivery to viewers stays a separate gate.

**Client side — EXECUTED. 147 passing, all green** (`roundtrip-logic.test.mjs`):

- `409` classifies as `blocked`, never as `success`
- `describeStatus(409)` reads "blocked by current tracker state; the request will not be applied"
- `102` remains processing, `208/400/404/503` remain unexpected

## 8. Expected behavior after the patch — and what it does not promise

**New blocked requests no longer increase `!ballqueue`. Legitimate pending picks are unchanged.**

That is the whole claim. Preventing new ghost entries is **not** the same as removing existing
ones: with the check-before-queue fix, a request that was already leaked before the patch stays
in `Queues.BallRedeems.Requests` until the tracker re-initializes. Whether a given session's
count drops depends on the installation and reload procedure, not on the patch.

So nobody should promise a count drop, and nobody should put a caveat about it in chat. If the
number looks different after a reload, the honest explanation is that it became accurate. Any
overlay, screenshot, or clip quoting yesterday's count will disagree with today's — that is the
change, and it belongs in a release note rather than in `!ballqueue` output we do not own.

## 9. Rollback

Patch applies to a **copy** of `ironmon_tracker/network/`. Nothing is applied to the live
install without Blu3Hrt's approval, and the copy is diffed before and after. If applied and
rejected later, restore the two files from the copy's originals — both are user data-free, so
no tracker state is involved.

## 10. What this does not fix

- No refund, no re-queue, no "try again later" semantics.
- Does not retroactively clean existing ghost entries; see §8.
- Does not make the tracker's own `!ballqueue` copy say anything about the change, and we do
  not own that output.
- No change to Twitch-side messaging; the tracker's own `O_SendMessage` line already fires on
  success and is unaffected.
- Does not make simultaneous redemption clients safe. That stays unsupported in v1.
