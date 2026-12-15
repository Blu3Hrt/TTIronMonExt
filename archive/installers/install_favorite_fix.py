"""Fix Twitch favorites: bind the missing reward triggers + install the persistence fix.

Two proven defects:
  1. "Ironmon: Change Starter Favorite #1/#3" had NO trigger on any action, so the
     redemption never reached the client (kerbypls, 08:49 - zero client log lines).
  2. AddNewRequestAndSend held requests in instance memory when it thought the tracker
     was offline, so the inline copy of a redemption could swallow it forever
     (RStarphoenix, 07:28 - "duplicate redemption" from the trigger copy, no file write).

Triggers are cloned from the working Favorite #2 trigger so the shape is exactly the
one Streamer.bot already accepts.
"""
import base64
import copy
import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
SOURCE = Path(r"C:/Users/young/AppData/Local/hermes/profiles/rhythm/workspace/ironmon-tiktok/combined_client.cs")
ACTION_PREFIX = "29fcd439"
EXPECTED_LIVE_MD5 = "0067e7404be2dcacdcf476c2914f4c97"  # the build installed this morning

FAV2 = "0a00ed31-5c31-4466-bbfe-08d85016a148"   # trigger exists, works
MISSING = {
    "c7170e45-f380-41da-9627-207a699965cd": "Ironmon: Change Starter Favorite #1",
    "69b26567-80ef-41f1-bfc7-18557c3539a2": "Ironmon: Change Starter Favorite #3",
}


def norm(t: str) -> str:
    return t.replace("\r\n", "\n")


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
                return node
            for v in node.values():
                hit = walk(v)
                if hit:
                    return hit
        elif isinstance(node, list):
            for v in node:
                hit = walk(v)
                if hit:
                    return hit
        return None

    return walk(tree)


def main() -> int:
    local = SOURCE.read_text(encoding="utf-8-sig")
    tree = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    action = find_action(tree)
    if action is None:
        print(f"REFUSED: action {ACTION_PREFIX} not found")
        return 3

    subs = [s for s in (action.get("subActions") or []) if isinstance(s, dict) and "byteCode" in s]
    if not subs:
        print("REFUSED: no byteCode sub-action")
        return 3
    live = base64.b64decode(subs[0]["byteCode"]).decode("utf-8")
    import hashlib
    live_md5 = hashlib.md5(live.encode()).hexdigest()
    print(f"live md5: {live_md5} ({len(live)} chars)")
    if live_md5 != EXPECTED_LIVE_MD5:
        print("REFUSED: live build is not the one this fix was written against.")
        return 5

    triggers = action.setdefault("triggers", [])
    by_reward = {str(t.get("rewardId", "")).lower(): t for t in triggers if isinstance(t, dict)}

    template = by_reward.get(FAV2)
    if not template:
        print(f"REFUSED: cannot find the working Favorite #2 trigger ({FAV2}) to clone")
        return 4

    added = []
    for rid, name in MISSING.items():
        if rid in by_reward:
            print(f"  already bound: {name}")
            continue
        new = copy.deepcopy(template)
        new["id"] = str(uuid.uuid4())
        new["rewardId"] = rid
        new["enabled"] = True
        triggers.append(new)
        added.append((name, rid))
        print(f"  will bind: {name} -> trigger {new['id']}")

    if sb_running():
        print("BLOCKED: Streamer.bot is running. Close it, then re-run this installer.")
        return 2

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ACTIONS.with_suffix(f".json.bak-favfix-{stamp}")
    shutil.copy2(ACTIONS, backup)
    print(f"backup: {backup}")

    subs[0]["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")
    ACTIONS.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    tree2 = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    action2 = find_action(tree2)
    after = base64.b64decode(
        [s for s in action2["subActions"] if "byteCode" in s][0]["byteCode"]).decode("utf-8")
    bound = {str(t.get("rewardId", "")).lower(): t.get("enabled")
             for t in action2["triggers"] if isinstance(t, dict)}

    checks = {
        "code round-trip": norm(after) == norm(local),
        "never gates on handshake": 'lock (_gate) { _requests.Add(request); }' in after
                                     and "_offlineRequests.Add" not in after,
        "unique temp name": 'Guid.NewGuid().ToString("N").Substring(0, 8) + ".tmp"' in after,
        "restamp on reconnect": "RefreshQueuedTimestamps();" in after,
        "fav #1 bound+enabled": bound.get("c7170e45-f380-41da-9627-207a699965cd") is True,
        "fav #3 bound+enabled": bound.get("69b26567-80ef-41f1-bfc7-18557c3539a2") is True,
        "fav #2 still bound": bound.get(FAV2) is True,
        "102 exception kept": "if (response.StatusCode != 102)" in after,
        "action enabled": bool(action2.get("enabled")),
    }
    for name, ok in checks.items():
        print(f" {name:<26}: {ok}")
    if not all(checks.values()):
        print("FAIL: verification mismatch. Restore:", backup)
        return 6
    print(f"RESULT: OK - {len(added)} trigger(s) added; start Streamer.bot")
    return 0


if __name__ == "__main__":
    sys.exit(main())
