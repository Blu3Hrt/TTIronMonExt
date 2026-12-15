"""Install the cleanup batch into the live 'TikTok Bridge' action.

Guard: the live byteCode must be byte-identical (newline-normalised) to the
snapshot taken before this cleanup, so the patch only ever applies to the exact
revision that was reviewed. Anything else refuses.
"""
import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
BASE = Path(r"C:/Users/young/AppData/Local/hermes/profiles/rhythm/workspace/ironmon-tiktok/combined_client.cs.bak-cleanup-20261203-183414")
SOURCE = Path(r"C:/Users/young/AppData/Local/hermes/profiles/rhythm/workspace/ironmon-tiktok/combined_client.cs")
ACTION_PREFIX = "29fcd439"
SUBACTION_NAME = "Tracker Integration"


def norm(text: str) -> str:
    return text.replace("\r\n", "\n")


def sb_running() -> bool:
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True, timeout=30).stdout
    except Exception as exc:  # noqa: BLE001
        print(f"could not check processes: {exc}")
        return True
    return "Streamer.bot.exe" in out


def find_code_node(tree):
    def walk(node):
        if isinstance(node, dict):
            if str(node.get("id", "")).lower().startswith(ACTION_PREFIX):
                for sub in (node.get("subActions") or []):
                    if isinstance(sub, dict) and "byteCode" in sub:
                        return node, sub
            for value in node.values():
                hit = walk(value)
                if hit:
                    return hit
        elif isinstance(node, list):
            for value in node:
                hit = walk(value)
                if hit:
                    return hit
        return None

    return walk(tree)


def main() -> int:
    if sb_running():
        print("REFUSED: Streamer.bot is running.")
        return 2

    tree = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    found = find_code_node(tree)
    if not found:
        print(f"REFUSED: could not locate action {ACTION_PREFIX} with a byteCode sub-action")
        return 3
    action, sub = found

    live = base64.b64decode(sub["byteCode"]).decode("utf-8")
    base = BASE.read_text(encoding="utf-8-sig")
    local = SOURCE.read_text(encoding="utf-8-sig")

    print(f"live  : {len(live)} chars")
    print(f"base  : {len(base)} chars (reviewed snapshot)")
    print(f"local : {len(local)} chars")

    if "PruneUnansweredRequests" in live and "specialResponse = CheckSpecialServerEvent" in live and norm(live) != norm(base):
        print("NOTE: live differs from the reviewed snapshot; refusing to guess.")
        return 5
    if norm(live) != norm(base):
        print("REFUSED: live action is not the snapshot this cleanup was written against.")
        return 5

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ACTIONS.with_suffix(f".json.bak-cleanup-{stamp}")
    shutil.copy2(ACTIONS, backup)
    print(f"backup: {backup}")

    sub["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")
    ACTIONS.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    tree2 = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    action2, sub2 = find_code_node(tree2)
    after = base64.b64decode(sub2["byteCode"]).decode("utf-8")

    checks = {
        "round-trip": norm(after) == norm(local),
        "prune before early return": "PruneUnansweredRequests();\n\t\t\treturn;" in norm(after),
        "102 kept": "if (response.StatusCode != 102)" in after,
        "special after dedupe": after.index("_receivedResponses.ContainsKey") < after.index("bool specialResponse = CheckSpecialServerEvent"),
        "null-safe specials": "string eventKey = response.EventKey ?? string.Empty;" in after,
        "combo guid": '"TT-" + userId + "-" + giftName + "-" + combo' in after,
        "testmode fail-closed": "assuming test mode and skipping Twitch calls" in after,
        "trace removed": "TRACE_KEYS" not in after and "TRACE_BRANCH" not in after,
        "debug log off": "DEBUG_LOG_EVENTS = false" in after,
        "action enabled": bool(action2.get("enabled")),
    }
    for name, ok in checks.items():
        print(f" {name:<26}: {ok}")

    if not all(checks.values()):
        print("FAIL: verification mismatch. Restore:", backup)
        return 6
    print("RESULT: OK - start Streamer.bot")
    return 0


if __name__ == "__main__":
    sys.exit(main())
