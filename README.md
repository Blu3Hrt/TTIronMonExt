# TTIronMonExt — TikTok & Twitch Bridge for Kaizo IronMon Tracker

Single-writer JSON transport bridge connecting **Twitch** (Streamer.bot EventSub) and **TikTok** (TikFinity → Streamer.bot WebSocket) to the **Kaizo IronMon Tracker** running in BizHawk.

## Repository Layout

```text
d:\Coding\TTIronMonExt\
  src\
    combined_client.cs      # Streamer.bot inline C# client ("TikTok Bridge")
    TikTokConnect.lua       # BizHawk IronMon Tracker Lua extension (v7.2)
  tests\
    csharp\
      sb_api_stub.cs        # Compile-only Streamer.bot CPH API stub
      client_stress_test.cs # Unit & multi-threaded concurrency test suite
    lua\
      test_tiktok_connect.py # Full lupa unit & integration suite for TikTokConnect.lua
  tools\
    test.py                 # Single command: compile + run all C# & Lua tests
    deploy.py               # Unified guarded deployer for Streamer.bot & BizHawk
    sync_overlay.py         # Generates OBS overlay gift icon index & menu data
    sb_doaction_args.py     # Manual Streamer.bot WebSocket DoAction helper
  overlay\
    tiktok-gifts-menu.html  # Animated OBS Browser Source menu (15s show / 45s wait)
    gift-index.js           # Lookup index for all local TTGifts/gifts/*.webp icons
    menu-data.js            # Active gift mappings (auto-synced by Lua & sync_overlay.py)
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

## In-Tracker Menu & Lua Console (`v7.1`)

- **Stream Connect → TikTok Dashboard** (live pending count badge when gifts are waiting):
  - **Queue** tab: active/waiting/timed-out gift cards with 1-click popup resolution (`Left | Mid | Right | Random` for balls, searchable Pokémon dropdown for favorites) and smart paging.
  - **Map** tab: current `Gift → Reward` table and `Edit Config` shortcut.
  - **Status** tab: live bridge connection state, queue/ball-queue/owed counts, inline `Show HUD Status` & `Verbose Console` toggles, `Log Info`, and `Config`.
- **BizHawk Lua Console (`_G.TT`)**: quiet timestamped logs by default (`[HH:MM:SS] [TT] TAG ...`) plus interactive helpers:
  - `TT.status()` — bridge, queue, mapping, and owed summary
  - `TT.queue()` — numbered pending TikTok gifts & active run ball queue
  - `TT.ledger()` — owed rewards and recent history
  - `TT.apply(i, val)` / `TT.restart(i)` / `TT.cancel(i)` — resolve, extend, or drop pending gift `#i`
  - `TT.verbose(true|false)` / `TT.help()` — toggle verbose logging or print commands

## OBS Stream Overlay (`overlay/tiktok-gifts-menu.html`)

Add `D:\Coding\TTIronMonExt\overlay\tiktok-gifts-menu.html` in OBS as a **Browser Source** (check **Local file**, transparent background, recommended size `540×500` for vertical or `1020×230` for horizontal).

- **Cycle:** Animates in with staggered gift cards, displays for **15s** with a smooth countdown bar, animates out, and rests hidden for **45s** before hot-reloading `menu-data.js` for the next cycle.
- **Auto-sync:** `TikTokConnect.lua` (v7.2) updates `overlay/menu-data.js` automatically on startup and whenever you save Gift Mappings in BizHawk (`TikTokConnect_OverlayMenuPath` in `Settings.ini`). Run `python tools\sync_overlay.py` anytime if you add new `.webp` files to `TTGifts\gifts\`.
- **Optional URL query parameters** (uncheck Local file and use `file:///D:/Coding/TTIronMonExt/overlay/tiktok-gifts-menu.html?...`):
  - `?preview=1` — keeps the menu visible continuously while positioning/sizing in OBS
  - `?show=15&wait=45` — override display and wait durations (seconds)
  - `?layout=vertical` (default) or `?layout=horizontal`
  - `?align=left` (default) or `?align=right`
  - `?theme=ironmon` (default purple/cyan/pink) or `?theme=tiktok` (dark carbon)
  - `?scale=1` — quick scale multiplier
  - `?opacity=0.85` (or `?opacity=85`) — overall menu opacity (`0.05`–`1` or `5`–`100`)
  - `?bgOpacity=0.6` (or `?bgOpacity=60`) — background translucency only (keeps gift icons & text 100% solid)
