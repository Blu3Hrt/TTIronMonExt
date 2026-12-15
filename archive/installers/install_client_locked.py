"""Install the thread-safety + atomic-write batch into the live 'TikTok Bridge'.

Guard: the live byteCode must be the cleanup build (markers present, no lock code),
so this only ever applies on top of the revision that was reviewed. Requires
Streamer.bot closed — it rewrites actions.json wholesale.
"""
import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
SOURCE = Path(r"C:/Users/young/AppData/Local/hermes/profiles/rhythm/workspace/ironmon-tiktok/combined_client.cs")
ACTION_PREFIX = "29fcd439"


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
    local = SOURCE.read_text(encoding="utf-8-sig")

    tree = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    found = find_code_node(tree)
    if not found:
        print(f"REFUSED: could not locate action {ACTION_PREFIX} with a byteCode sub-action")
        return 3
    action, sub = found
    live = base64.b64decode(sub["byteCode"]).decode("utf-8")

    print(f"live  : {len(live)} chars")
    print(f"local : {len(local)} chars")

    pre = {
        "live is the cleanup build": "PruneUnansweredRequestsLocked" not in live and "WriteFileAtomic" not in live,
        "live has the cleanup prune": "PruneUnansweredRequests" in live,
        "live keeps 102 exception": "if (response.StatusCode != 102)" in live,
        "already installed?": "_gate" in live,
    }
    for name, ok in pre.items():
        print(f"  {name:<28}: {ok}")
    if pre["already installed?"]:
        print("RESULT: already installed, nothing to do.")
        return 0
    if not all(v for k, v in pre.items() if k != "already installed?"):
        print("REFUSED: live action is not the revision this batch was written against.")
        return 5

    if sb_running():
        print("BLOCKED: Streamer.bot is running. Close it, then re-run this installer.")
        return 2

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ACTIONS.with_suffix(f".json.bak-lock-{stamp}")
    shutil.copy2(ACTIONS, backup)
    print(f"backup: {backup}")

    sub["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")
    ACTIONS.write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    tree2 = json.loads(ACTIONS.read_text(encoding="utf-8-sig"))
    action2, sub2 = find_code_node(tree2)
    after = base64.b64decode(sub2["byteCode"]).decode("utf-8")

    checks = {
        "round-trip": norm(after) == norm(local),
        "gate field": "private readonly object _gate = new object();" in after,
        "atomic writer": "private static bool WriteFileAtomic(" in after,
        "no in-place truncate": "File.CreateText(_outboundFile)" not in after,
        "push claims before send": "shouldPush = !_pushedResponses.Contains(pushKey);" in after,
        "prune locked": "PruneUnansweredRequestsLocked" in after,
        "102 kept": "if (response.StatusCode != 102)" in after,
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
