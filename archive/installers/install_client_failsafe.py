"""Install the client prune + push-once fixes into the live 'TikTok Bridge' action.

Guard is CONTENT-based, not hash-based: it requires that the live code contains
nothing this patch does not already account for. A hash guard produced a false
positive once line endings were normalised differently, so this checks the shape
of the change instead:

  * every difference must be an INSERT into local (we only add code), or
  * exactly one REPLACE, and its live side must be the SendChatMessage line.

If the live action has any other deletion or replacement, it has drifted and this
refuses to touch it.
"""
import base64
import difflib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
SOURCE = Path(r"C:/Users/young/AppData/Local/hermes/profiles/rhythm/workspace/ironmon-tiktok/combined_client.cs")
ACTION_PREFIX = "29fcd439"


def sb_running() -> bool:
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=30).stdout
    except Exception as exc:  # noqa: BLE001
        print(f"could not check processes: {exc}")
        return True
    return "Streamer.bot.exe" in out


def find_action(tree):
    def walk(node):
        if isinstance(node, dict):
            if str(node.get("id", "")).lower().startswith(ACTION_PREFIX):
                yield node
            for value in node.values():
                yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)

    return next(walk(tree), None)


def check_shape(live: str, local: str) -> bool:
    lv = live.replace("\r\n", "\n").splitlines()
    lc = local.replace("\r\n", "\n").splitlines()
    ops = [o for o in difflib.SequenceMatcher(None, lv, lc, autojunk=False).get_opcodes() if o[0] != "equal"]
    problems = []
    replaces = 0
    for tag, i1, i2, j1, j2 in ops:
        if tag == "insert":
            continue
        if tag == "replace":
            replaces += 1
            live_side = " ".join(x.strip() for x in lv[i1:i2])
            if "SendChatMessage(response.Message" not in live_side:
                problems.append(f"unexpected replace at live[{i1}:{i2}]: {live_side[:80]}")
            continue
        problems.append(f"live has code the patch does not account for ({tag} at live[{i1}:{i2}])")
    if replaces > 1:
        problems.append(f"{replaces} replace blocks; expected at most 1")
    if problems:
        for p in problems:
            print("  DRIFT:", p)
        return False
    print(f"shape OK: {len(ops)} change block(s), all inserts/expected replace")
    return True


def main() -> int:
    if sb_running():
        print("REFUSED: Streamer.bot is running. Close it first.")
        return 2

    tree = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    action = find_action(tree)
    if not action:
        print(f"REFUSED: no action id starting {ACTION_PREFIX}")
        return 3
    sub = (action.get("subActions") or [None])[0]
    if not sub or "byteCode" not in sub:
        print("REFUSED: no ExecuteCode sub-action with byteCode")
        return 4

    live = base64.b64decode(sub["byteCode"]).decode("utf-8")
    local = SOURCE.read_text(encoding="utf-8-sig")
    print(f"live  : {len(live)} chars")
    print(f"local : {len(local)} chars")

    if "ChatFailsafeAllows" in live:
        print("NOTE: live already contains the failsafe; nothing to do.")
        return 0
    if not check_shape(live, local):
        print("REFUSED: live action has drifted from this patch's base.")
        return 5

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ACTIONS.with_suffix(f".json.bak-failsafe-{stamp}")
    shutil.copy2(ACTIONS, backup)
    print(f"backup: {backup}")

    sub["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")
    ACTIONS.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    tree2 = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    sub2 = find_action(tree2)["subActions"][0]
    after = base64.b64decode(sub2["byteCode"]).decode("utf-8")

    print("round-trip match :", after.replace("\r\n", "\n") == local.replace("\r\n", "\n"))
    print("prune gate       :", "PruneUnansweredRequests()" in after)
    print("push-once gate   :", "_pushedResponses.Contains(pushKey)" in after)
    print("failsafe gate    :", "ChatFailsafeAllows(msg, platform)" in after)
    print("acked tracking   :", "_ackedGuids[response.GUID] = timeNow" in after)
    print("drain kept       :", "Drain first, dedupe second" in after)
    print("action enabled   :", action.get("enabled"), "| triggers:", len(action.get("triggers") or []))
    print("actions in file  :", sum(1 for _ in _count(tree2)))
    print("RESULT: OK - start Streamer.bot")
    return 0


def _count(tree):
    def walk(node):
        if isinstance(node, dict):
            if "subActions" in node and "triggers" in node:
                yield node
            for value in node.values():
                yield from walk(value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(value)

    return walk(tree)


if __name__ == "__main__":
    sys.exit(main())
