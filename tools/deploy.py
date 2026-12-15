"""Unified guarded deployer for Streamer.bot C# client and BizHawk Lua extension.

Safety invariants:
  1. Runs tools/test.py first (unless --skip-tests is explicitly passed).
  2. Refuses to edit actions.json while Streamer.bot.exe is running.
  3. Refuses to edit TikTokConnect.lua while EmuHawk.exe is running.
  4. Requires --expect-client-md5 / --expect-lua-md5 to match live md5 (prevents blind overwrites).
  5. Writes timestamped backups into dedicated backups/ subfolders.
  6. Uses atomic temp-file + os.replace() and verifies exact round-trip hash.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_CS = ROOT / "src" / "combined_client.cs"
SRC_LUA = ROOT / "src" / "TikTokConnect.lua"
TEST_SCRIPT = ROOT / "tools" / "test.py"

LIVE_ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
LIVE_ACTIONS_BACKUPS = Path(r"D:/Streaming/Streamer.bot/data/backups")
LIVE_LUA = Path(r"D:/Emulation/IronMon/Lua/extensions/TikTokConnect.lua")
LIVE_LUA_BACKUPS = Path(r"D:/Emulation/IronMon/Lua/extensions/backups")

TIKTOK_BRIDGE_ID = "29fcd439-dfe8-47c3-a7a0-f96d0aaef02c"
ACTIVE_REDEEMS_ID = "44badd1c-3e7a-456f-8c33-7523cdfb1a5e"


def md5_text(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def norm(text: str) -> str:
    return text.replace("\r\n", "\n")


def process_running(image_name: str) -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image_name}"],
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout
    return image_name.lower() in out.lower()


def atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(content, encoding=encoding)
    os.replace(tmp, target)


def get_live_client_info():
    tree = json.loads(LIVE_ACTIONS.read_text(encoding="utf-8-sig"))
    bridge = next(
        (a for a in tree.get("actions", []) if str(a.get("id", "")).lower() == TIKTOK_BRIDGE_ID),
        None,
    )
    if not bridge:
        raise RuntimeError(f"Action {TIKTOK_BRIDGE_ID} not found in {LIVE_ACTIONS}")
    sub = next((s for s in bridge.get("subActions", []) if "byteCode" in s), None)
    if not sub:
        raise RuntimeError("No byteCode sub-action found on TikTok Bridge")
    code = base64.b64decode(sub["byteCode"]).decode("utf-8")
    return tree, bridge, sub, code, md5_text(code)


def show_status() -> int:
    local_cs = SRC_CS.read_text(encoding="utf-8-sig")
    local_lua = SRC_LUA.read_text(encoding="utf-8-sig")
    _, _, _, live_cs, live_cs_md5 = get_live_client_info()
    live_lua = LIVE_LUA.read_text(encoding="utf-8-sig")
    live_lua_md5 = md5_text(live_lua)

    print(f"Streamer.bot.exe running : {process_running('Streamer.bot.exe')}")
    print(f"EmuHawk.exe running      : {process_running('EmuHawk.exe')}")
    print(f"C# client  local md5     : {md5_text(local_cs)} ({len(local_cs)} chars)")
    print(f"C# client  live  md5     : {live_cs_md5} ({len(live_cs)} chars)  match={md5_text(local_cs) == live_cs_md5}")
    print(f"Lua ext    local md5     : {md5_text(local_lua)} ({len(local_lua)} chars)")
    print(f"Lua ext    live  md5     : {live_lua_md5} ({len(live_lua)} chars)  match={md5_text(local_lua) == live_lua_md5}")
    return 0


def deploy_client(expect_md5: str, dry_run: bool) -> int:
    local = SRC_CS.read_text(encoding="utf-8-sig")
    tree, bridge, sub, live, live_md5 = get_live_client_info()
    print(f"[client] live md5: {live_md5} ({len(live)} chars)")
    if live_md5.lower() != expect_md5.lower():
        print(f"REFUSED: live C# md5 {live_md5} != expected {expect_md5}")
        return 5
    if process_running("Streamer.bot.exe"):
        print("BLOCKED: Streamer.bot.exe is running. Close it before deploying client.")
        return 2

    new_md5 = md5_text(local)
    if dry_run:
        print(f"[client] DRY-RUN OK: would replace {live_md5} -> {new_md5} ({len(local)} chars)")
        return 0

    LIVE_ACTIONS_BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = LIVE_ACTIONS_BACKUPS / f"actions.json.bak-{stamp}"
    shutil.copy2(LIVE_ACTIONS, backup)
    print(f"[client] backup: {backup}")

    sub["byteCode"] = base64.b64encode(local.encode("utf-8")).decode("ascii")
    atomic_write_text(LIVE_ACTIONS, json.dumps(tree, indent=2, ensure_ascii=False), encoding="utf-8-sig")

    _, bridge2, _, after, after_md5 = get_live_client_info()
    redeems2 = next(
        (a for a in json.loads(LIVE_ACTIONS.read_text(encoding="utf-8-sig")).get("actions", [])
         if str(a.get("id", "")).lower() == ACTIVE_REDEEMS_ID),
        None,
    )
    checks = {
        "round-trip match": norm(after) == norm(local),
        "new md5 verified": after_md5 == new_md5,
        "TikTok Bridge enabled": bool(bridge2.get("enabled")),
        "Active Redeems enabled": bool(redeems2 and redeems2.get("enabled")),
        "FileShare.ReadWrite": "FileShare.ReadWrite" in after,
        "outbound dirty retry": "_outboundDirty" in after,
        "empty rewards guard": "rewards.Count == 0" in after,
    }
    for name, ok in checks.items():
        print(f"  {name:<26}: {ok}")
    if not all(checks.values()):
        print(f"FAIL: verification failed; restore from {backup}")
        return 6
    print(f"[client] DEPLOY OK -> md5 {after_md5} ({len(after)} chars)")
    return 0


def deploy_lua(expect_md5: str, dry_run: bool) -> int:
    local = SRC_LUA.read_text(encoding="utf-8-sig")
    live = LIVE_LUA.read_text(encoding="utf-8-sig")
    live_md5 = md5_text(live)
    new_md5 = md5_text(local)
    print(f"[lua] live md5: {live_md5} ({len(live)} chars)")
    if live_md5.lower() != expect_md5.lower():
        print(f"REFUSED: live Lua md5 {live_md5} != expected {expect_md5}")
        return 5
    if process_running("EmuHawk.exe"):
        print("BLOCKED: EmuHawk.exe is running. Close BizHawk (with no paid rewards outstanding) before deploying Lua.")
        return 2

    if dry_run:
        print(f"[lua] DRY-RUN OK: would replace {live_md5} -> {new_md5} ({len(local)} chars)")
        return 0

    LIVE_LUA_BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = LIVE_LUA_BACKUPS / f"TikTokConnect.lua.bak-{stamp}"
    shutil.copy2(LIVE_LUA, backup)
    print(f"[lua] backup: {backup}")

    atomic_write_text(LIVE_LUA, local, encoding="utf-8")
    after = LIVE_LUA.read_text(encoding="utf-8-sig")
    after_md5 = md5_text(after)
    if after_md5 != new_md5:
        print(f"FAIL: Lua round-trip mismatch; restore from {backup}")
        return 6
    print(f"[lua] DEPLOY OK -> md5 {after_md5} ({len(after)} chars)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Guarded deployer for TTIronMonExt.")
    parser.add_argument("--status", action="store_true", help="Print live vs local hashes and process status")
    parser.add_argument("--target", choices=["client", "lua", "both"], help="Component to deploy")
    parser.add_argument("--expect-client-md5", help="Required expected live C# byteCode md5")
    parser.add_argument("--expect-lua-md5", help="Required expected live TikTokConnect.lua md5")
    parser.add_argument("--dry-run", action="store_true", help="Verify guards without writing files")
    parser.add_argument("--skip-tests", action="store_true", help="Skip pre-deploy tools/test.py gate")
    ns = parser.parse_args()

    if ns.status:
        return show_status()
    if not ns.target:
        parser.error("specify --status or --target client|lua|both")

    if not ns.skip_tests:
        res = subprocess.run([sys.executable, str(TEST_SCRIPT)], cwd=str(ROOT))
        if res.returncode != 0:
            print("BLOCKED: tools/test.py failed; refusing to deploy.")
            return res.returncode

    if ns.target in ("client", "both"):
        if not ns.expect_client_md5:
            parser.error("--expect-client-md5 is required when deploying client")
        rc = deploy_client(ns.expect_client_md5, ns.dry_run)
        if rc != 0:
            return rc

    if ns.target in ("lua", "both"):
        if not ns.expect_lua_md5:
            parser.error("--expect-lua-md5 is required when deploying lua")
        rc = deploy_lua(ns.expect_lua_md5, ns.dry_run)
        if rc != 0:
            return rc

    return 0


if __name__ == "__main__":
    sys.exit(main())
