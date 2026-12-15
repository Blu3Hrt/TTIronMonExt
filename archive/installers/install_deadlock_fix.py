"""Install concurrency/deadlock fix and remove redundant Twitch triggers.

Guards on the exact live md5 (8f75579da020805a3a16c6d58aa4175a) of TikTok Bridge
and verifies Active Channel Point Redeems (44badd1c...) is enabled with its wildcard
Twitch reward trigger before removing the 4 redundant direct reward triggers on
TikTok Bridge (29fcd439...).
"""
import base64
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
REQUESTS_FILE = Path(r"D:/Streaming/Streamer.bot/data/Tracker-Requests.json")
SOURCE = Path(r"D:/Coding/TTIronMonExt/combined_client.cs")

TIKTOK_BRIDGE_ID = "29fcd439-dfe8-47c3-a7a0-f96d0aaef02c"
ACTIVE_REDEEMS_ID = "44badd1c-3e7a-456f-8c33-7523cdfb1a5e"
EXPECTED_LIVE_MD5 = "8f75579da020805a3a16c6d58aa4175a"
STUCK_DEC8_GUID = "TT-6800018682014811141-1796739248--1629568203"


def norm(t: str) -> str:
    return t.replace("\r\n", "\n")


def sb_running() -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Streamer.bot.exe"],
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
    except Exception as exc:
        print(f"could not check processes: {exc}")
        return True
    return "Streamer.bot.exe" in out


def find_action(tree, action_id: str):
    for a in tree.get("actions", []):
        if isinstance(a, dict) and str(a.get("id", "")).lower() == action_id.lower():
            return a
    return None


def main() -> int:
    local = SOURCE.read_text(encoding="utf-8-sig")
    tree = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))

    bridge = find_action(tree, TIKTOK_BRIDGE_ID)
    if bridge is None:
        print(f"REFUSED: action {TIKTOK_BRIDGE_ID} not found")
        return 3

    redeems = find_action(tree, ACTIVE_REDEEMS_ID)
    if redeems is None or not redeems.get("enabled"):
        print(f"REFUSED: Active Channel Point Redeems ({ACTIVE_REDEEMS_ID}) missing or disabled")
        return 3

    has_wildcard = any(
        t.get("type") == 112 and t.get("enabled") and (t.get("rewardId") or "") == ""
        for t in (redeems.get("triggers") or [])
    )
    calls_bridge = any(
        s.get("enabled") and str(s.get("actionId", "")).lower() == TIKTOK_BRIDGE_ID.lower()
        for s in (redeems.get("subActions") or [])
    )
    if not (has_wildcard and calls_bridge):
        print("REFUSED: Active Channel Point Redeems does not have enabled wildcard trigger -> TikTok Bridge")
        return 4

    subs = [s for s in (bridge.get("subActions") or []) if isinstance(s, dict) and "byteCode" in s]
    if not subs:
        print("REFUSED: no byteCode sub-action on TikTok Bridge")
        return 3

    live = base64.b64decode(subs[0]["byteCode"]).decode("utf-8")
    live_md5 = hashlib.md5(live.encode("utf-8")).hexdigest()
    print(f"live md5: {live_md5} ({len(live)} chars)")
    if live_md5 != EXPECTED_LIVE_MD5:
        print(f"REFUSED: expected live md5 {EXPECTED_LIVE_MD5}, found {live_md5}")
        return 5

    if sb_running():
        print("BLOCKED: Streamer.bot is still running. Stop it before installing.")
        return 2

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ACTIONS.with_suffix(f".json.bak-deadlockfix-{stamp}")
    shutil.copy2(ACTIONS, backup)
    print(f"backup: {backup}")

    # Install updated C# client
    subs[0]["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")

    # Remove redundant direct Twitch reward triggers (type 112) on TikTok Bridge
    old_triggers = bridge.get("triggers") or []
    removed_triggers = [t for t in old_triggers if t.get("type") == 112]
    kept_triggers = [t for t in old_triggers if t.get("type") != 112]
    bridge["triggers"] = kept_triggers
    print(f"removed {len(removed_triggers)} redundant type-112 trigger(s) from TikTok Bridge (kept {len(kept_triggers)})")

    ACTIONS.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    # Verify round-trip
    tree2 = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    bridge2 = find_action(tree2, TIKTOK_BRIDGE_ID)
    redeems2 = find_action(tree2, ACTIVE_REDEEMS_ID)
    after = base64.b64decode(
        [s for s in bridge2["subActions"] if "byteCode" in s][0]["byteCode"]
    ).decode("utf-8")
    new_md5 = hashlib.md5(after.encode("utf-8")).hexdigest()

    checks = {
        "code round-trip": norm(after) == norm(local),
        "singleton poller": "Interlocked.CompareExchange(ref _pollerActive, 1, 0)" in after,
        "cleanup locked": "lock (_gate)" in after and "CleanupOldResponses" in after,
        "poll/write gates": "_pollGate" in after and "_writeGate" in after and "_initGate" in after,
        "redemption lock": "_redemptionGate" in after,
        "local Vars (no shared VARS)": "private Vars VARS" not in after and "var vars = new Vars(localArgs);" in after,
        "restamp age cap": "MAX_RESTAMP_AGE_SECONDS" in after,
        "102 exception kept": "if (response.StatusCode != 102" in after,
        "TikTok Bridge enabled": bool(bridge2.get("enabled")),
        "0 redundant reward triggers": not any(t.get("type") == 112 for t in (bridge2.get("triggers") or [])),
        "Active Redeems wildcard OK": bool(redeems2 and redeems2.get("enabled"))
            and any(t.get("type") == 112 and t.get("enabled") and (t.get("rewardId") or "") == "" for t in (redeems2.get("triggers") or [])),
    }
    for name, ok in checks.items():
        print(f"  {name:<28}: {ok}")
    if not all(checks.values()):
        print("FAIL: verification mismatch. Restore:", backup)
        return 6

    # Clear the single 7-day-old stuck Dec-8 chat request if still present
    if REQUESTS_FILE.exists():
        try:
            reqs = json.loads(REQUESTS_FILE.read_text(encoding="utf-8-sig") or "[]")
            if isinstance(reqs, list) and len(reqs) == 1 and reqs[0].get("GUID") == STUCK_DEC8_GUID:
                REQUESTS_FILE.write_text("[]", encoding="utf-8")
                print(f"cleared stuck Dec-8 chat request ({STUCK_DEC8_GUID}) from Tracker-Requests.json")
            else:
                print(f"Tracker-Requests.json left untouched ({len(reqs) if isinstance(reqs, list) else '?'} item(s))")
        except Exception as exc:
            print(f"warning checking Tracker-Requests.json: {exc}")

    print(f"RESULT: OK - installed new md5 {new_md5} ({len(after)} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
