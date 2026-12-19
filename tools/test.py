"""Unified test & verification runner for TTIronMonExt.

Runs:
  1. Standalone C# compile of src/combined_client.cs against tests/csharp/sb_api_stub.cs (zero warnings)
  2. Full C# unit + concurrency stress suite (tests/csharp/client_stress_test.cs)
  3. Lua compile + unit/integration suite (tests/lua/test_tiktok_connect.py)
  4. Optional --check-drift against live Streamer.bot actions.json & BizHawk TikTokConnect.lua
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_CS = ROOT / "src" / "combined_client.cs"
SRC_LUA = ROOT / "src" / "TikTokConnect.lua"
STUB_CS = ROOT / "tests" / "csharp" / "sb_api_stub.cs"
STRESS_CS = ROOT / "tests" / "csharp" / "client_stress_test.cs"
NEWTONSOFT = ROOT / "lib" / "Newtonsoft.Json.dll"
LUA_TEST = ROOT / "tests" / "lua" / "test_tiktok_connect.py"
POKEDEX_TEST = ROOT / "tests" / "pokedex" / "test_pokedex_server.py"

CSC = Path(r"C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/MSBuild/Current/Bin/Roslyn/csc.exe")
NETSTANDARD = Path(r"C:/Program Files (x86)/Reference Assemblies/Microsoft/Framework/.NETFramework/v4.8.1/Facades/netstandard.dll")

LIVE_ACTIONS = Path(r"D:/Streaming/Streamer.bot/data/actions.json")
LIVE_LUA = Path(r"D:/Emulation/IronMon/Lua/extensions/TikTokConnect.lua")
TIKTOK_BRIDGE_ID = "29fcd439-dfe8-47c3-a7a0-f96d0aaef02c"


def md5_text(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def run_step(label: str, cmd: list[str], cwd: Path = ROOT) -> bool:
    print(f"\n=== {label} ===")
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)
    if res.returncode != 0:
        print(f"FAIL: {label} exited with code {res.returncode}")
        return False
    print(f"OK: {label}")
    return True


def test_csharp() -> bool:
    if not CSC.exists():
        print(f"FAIL: Roslyn compiler not found at {CSC}")
        return False
    with tempfile.TemporaryDirectory(prefix="ttironmon_build_") as tmp:
        tmp_path = Path(tmp)
        dll_out = tmp_path / "combined_check.dll"
        exe_out = tmp_path / "client_stress_test.exe"
        # Copy Newtonsoft.Json.dll beside the test exe so .NET Framework resolves it
        shutil.copy2(NEWTONSOFT, tmp_path / "Newtonsoft.Json.dll")

        ok1 = run_step(
            "C# Standalone Compile (zero warnings)",
            [
                str(CSC),
                "/nologo",
                "/warnaserror",
                "/target:library",
                "/define:STANDALONE",
                f"/r:{NEWTONSOFT}",
                f"/r:{NETSTANDARD}",
                f"/out:{dll_out}",
                str(STUB_CS),
                str(SRC_CS),
            ],
        )
        if not ok1:
            return False

        ok2 = run_step(
            "C# Stress Test Compile",
            [
                str(CSC),
                "/nologo",
                "/warnaserror",
                "/target:exe",
                "/define:STANDALONE",
                f"/r:{NEWTONSOFT}",
                f"/r:{NETSTANDARD}",
                f"/out:{exe_out}",
                str(STRESS_CS),
                str(SRC_CS),
            ],
        )
        if not ok2:
            return False

        return run_step("C# Unit & Concurrency Stress Suite", [str(exe_out)])


def test_lua() -> bool:
    # Prefer direct python if lupa is installed, otherwise uv --with lupa
    try:
        import lupa  # noqa: F401
        cmd = [sys.executable, str(LUA_TEST), str(SRC_LUA)]
    except ImportError:
        uv = shutil.which("uv")
        if not uv:
            print("FAIL: neither 'lupa' in current Python nor 'uv' on PATH")
            return False
        cmd = [uv, "run", "--no-project", "--with", "lupa", "python", str(LUA_TEST), str(SRC_LUA)]
    return run_step("Lua Compile + Unit/Integration Suite", cmd)


def test_pokedex() -> bool:
    return run_step("Pokedex SQLite & HTTP Server Suite", [sys.executable, str(POKEDEX_TEST)])


def check_drift() -> bool:
    print("\n=== Live Drift Check ===")
    ok = True
    local_cs = SRC_CS.read_text(encoding="utf-8-sig")
    local_cs_md5 = md5_text(local_cs)
    if LIVE_ACTIONS.exists():
        tree = json.loads(LIVE_ACTIONS.read_text(encoding="utf-8-sig"))
        bridge = next(
            (a for a in tree.get("actions", []) if str(a.get("id", "")).lower() == TIKTOK_BRIDGE_ID),
            None,
        )
        if bridge:
            sub = next((s for s in bridge.get("subActions", []) if "byteCode" in s), None)
            live_cs = base64.b64decode(sub["byteCode"]).decode("utf-8") if sub else ""
            live_cs_md5 = md5_text(live_cs)
            match = local_cs_md5 == live_cs_md5
            print(f"  C# client : local={local_cs_md5} live={live_cs_md5} match={match}")
            if not match:
                ok = False
        else:
            print("  C# client : TikTok Bridge action not found")
            ok = False
    else:
        print(f"  C# client : {LIVE_ACTIONS} not accessible")

    local_lua = SRC_LUA.read_text(encoding="utf-8-sig")
    local_lua_md5 = md5_text(local_lua)
    if LIVE_LUA.exists():
        live_lua = LIVE_LUA.read_text(encoding="utf-8-sig")
        live_lua_md5 = md5_text(live_lua)
        match = local_lua_md5 == live_lua_md5
        print(f"  Lua ext   : local={local_lua_md5} live={live_lua_md5} match={match}")
        if not match:
            ok = False
    else:
        print(f"  Lua ext   : {LIVE_LUA} not accessible")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TTIronMonExt build & test suite.")
    parser.add_argument("--csharp-only", action="store_true", help="Run only C# compile and tests")
    parser.add_argument("--lua-only", action="store_true", help="Run only Lua compile and tests")
    parser.add_argument("--check-drift", action="store_true", help="Compare src/ against live files")
    ns = parser.parse_args()

    ok = True
    if not ns.lua_only:
        ok = test_csharp() and ok
    if not ns.csharp_only:
        ok = test_lua() and ok
    if not ns.csharp_only and not ns.lua_only:
        ok = test_pokedex() and ok
    if ns.check_drift:
        check_drift()

    print("\n" + ("ALL CHECKS PASSED." if ok else "TESTS FAILED."))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
