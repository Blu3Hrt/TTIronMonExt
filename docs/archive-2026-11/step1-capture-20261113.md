# Step 1 capture — first attempt, 2026-11-13

## Observation (what the socket delivered)

Capture file: `capture-2026-11-13T19-42-53-813Z.jsonl`, two frames in ~3 seconds.

| field | value |
|---|---|
| events received | `state_update`, `config` |
| `state_update.state` | `{actions_toggle_state:1, sounds_toggle_state:1, tts_toggle_state:1, chatbot_toggle_state:1}` |
| `config.events` | **7 entries** — the `[]` in this row was an inspector bug, corrected below |
| gift frames | `0` |
| simulation fired | Game Controller gift, via TikFinity's Actions & Events simulator |
| result | no gift frame observed |

That is the whole finding: **the socket received configuration messages, and the Game Controller simulation produced no observed gift frame.**

## Not established

- That TikFinity requires a configured event in order to forward gifts, simulated or real. Plausible and consistent with an empty list, but not proven by an empty list.
- That the simulator delivers anything to the Event API at all, for any event type.
- That forwarding needs a live room, or that only real (non-simulated) gifts forward.
- That `config.events` reflects the running app's in-memory rule set rather than a saved file.

## Controlled test for the next attempt

One change at a time, no real gift, no spend.

1. Save one enabled rule matching a gift trigger, with **no audio or visual output**.
2. Reconnect the harness and read the `config` frame: record the literal `events[i].type`, `events[i].trigger.type`, `events[i].trigger.availableFor`, and `events[i].enabled`. These are the facts we are missing.
3. Repeat the same Game Controller simulation.
4. Record whether a `gift` frame appears.

## Interpretation rules (to prevent over-reading)

- `events: 1` does **not** establish a correct rule. It establishes one listed entry.
- `events: 0` does **not** uniquely mean a failed save or a disabled event. It could be a different store, a save not yet applied, or a list that excludes the simulator's trigger class.
- No gift frame after a saved rule does **not** mean the rule is wrong. It is a preserved result, not a fault to repair.
- Do not ask Blu3Hrt to send a real gift to settle any of this. If the simulation cannot forward, that is a finding, and the remaining question gets answered on the first real stream or not at all.

## Status

Step 1 remains **not passed**. Capture mode is receive-only by construction: it imports no ledger, tracker, or chat module, and refuses to overwrite an existing capture file.
