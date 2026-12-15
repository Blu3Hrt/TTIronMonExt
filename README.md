# TTIronMonExt — TikTok & Twitch Bridge for Kaizo IronMon Tracker

Single-writer JSON transport bridge connecting **Twitch** (Streamer.bot EventSub) and **TikTok** (TikFinity → Streamer.bot WebSocket) to the **Kaizo IronMon Tracker** running in BizHawk.

## Repository Layout

```text
d:\Coding\TTIronMonExt\
  src\
    combined_client.cs      # Streamer.bot inline C# client ("TikTok Bridge")
    TikTokConnect.lua       # BizHawk IronMon Tracker Lua extension (v7.0)
  tests\
    csharp\
      sb_api_stub.cs        # Compile-only Streamer.bot CPH API stub
      client_stress_test.cs # Unit & multi-threaded concurrency test suite
    lua\
      test_tiktok_connect.py # Full lupa unit & integration suite for TikTokConnect.lua
  tools\
    test.py                 # Single command: compile + run all C# & Lua tests
    deploy.py               # Unified guarded deployer for Streamer.bot & BizHawk
    sb_doaction_args.py     # Manual Streamer.bot WebSocket DoAction helper
  lib\
    Newtonsoft.Json.dll     # Reference assembly for standalone C# builds
  docs\
    archive-2026-11\        # Superseded Nov-2026 design notes
  archive\
    installers\             # Retired single-use install_*.py scripts
  HANDOFF-2026-12-15.md     # Operational handoff & live-state record
```

## Quick Commands

Run the full C# + Lua compile and test suite:

```powershell
python tools\test.py
```

Check live vs local md5 hashes and running processes:

```powershell
python tools\deploy.py --status
```

Deploy guarded (runs tests, checks processes are closed, backs up to `backups/`, atomic replace, round-trip verification):

```powershell
python tools\deploy.py --target both --expect-client-md5 <md5> --expect-lua-md5 <md5>
```

## Chat Commands for TikTok Gift Choices

- **Starter Ball gifts** (`Game Controller`, `Boxing Gloves`): `!ball left`, `!ball mid`, `!ball right`, or `!ball random`
- **Favorite Pokémon gifts** (`Money Gun`): `!fav <Pokemon>` (or `!favorite <Pokemon>`)
- **Extend timer**: `!refresh`
