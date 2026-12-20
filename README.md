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
    build_pokemon_bst.py    # Extracts Gen 1-3 Pokemon BST dataset from PokemonData.lua
    pokedex_server.py       # Local SQLite viewer team (6 recent) & Pokedex API + web server
    pokedex_admin.html      # Local-only streamer panel (/admin) for CashApp/Venmo/PayPal rolls
    start_pokedex_server.bat # Hidden background launcher for the local Pokedex server (port 8765)
    stop_pokedex_server.bat # Final GitHub Pages publish + clean background shutdown
    sb_doaction_args.py     # Manual Streamer.bot WebSocket DoAction helper
  overlay\
    tiktok-gifts-menu.html  # Animated OBS Browser Source menu (15s show / 45s wait)
    pokemon-cry-alert.html  # BST-scaled Pokemon sprite + cry alert + 6-mon team strip
    pokemon-bst.js          # Gen 1-3 Pokemon (#1-#386) exact National Dex ID & BST dataset
    gift-index.js           # Lookup index for all local TTGifts/gifts/*.webp icons
    menu-data.js            # Active gift mappings (auto-synced by Lua & sync_overlay.py)
  pokedex-web\
    index.html              # Mobile-ready Community Pokedex & 6-Pokemon Team viewer (GitHub Pages)
    pokedex-snapshot.json   # Public JSON snapshot exported from local SQLite DB
    pokemon-bst.js          # Gen 1-3 Pokemon dataset for static hosting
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

## Chat Commands

- **Starter Ball gifts** (`Game Controller`, `Boxing Gloves`): `!ball left`, `!ball mid`, `!ball right`, or `!ball random`
- **Favorite Pokémon gifts** (`Money Gun`): `!fav <Pokemon>` (or `!favorite <Pokemon>`)
- **Extend timer**: `!refresh`
- **Viewer Team & Pokédex** (Twitch & TikTok — works even when BizHawk is closed): `!team`, `!dex` (or `!team @Username` / `!dex @Username` to look up another viewer). Twitch replies include a direct link to `https://blu3hrt.github.io/TTIronMonExt/?trainer=<Name>`; TikTok replies omit external URLs for TikTok Live safety.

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

Add `D:\Coding\TTIronMonExt\overlay\tiktok-gifts-menu.html` in OBS / Meld Studio as a **Browser Source** (check **Local file**, transparent background, recommended size `590×510` for vertical auto-scrolling or `1280×240` for horizontal).

- **Cycle & Auto-Scroll:** Oversized mobile-readable cards glide into a fixed viewport (`410px` default height, customizable via `?height=`) and smoothly auto-scroll top → bottom during the **15s** show window, animate out, and rest hidden for **45s** before hot-reloading `menu-data.js`.
- **Built-in BST Tiers menu (`?mode=`):**
  - `?mode=rotate` *(default)* — alternates **Gift Rewards** ↔ **Pokémon Catch BST Tiers** each cycle
  - `?mode=rewards` — Gift Rewards only
  - `?mode=bst` — dedicated **BST Tiers** menu only (great as a separate Browser Source!)
  - `?mode=scroll` — shows Gift Rewards followed by BST Tiers in one smooth scrolling pass
- **Auto-sync:** `TikTokConnect.lua` (v7.2) updates `overlay/menu-data.js` automatically on startup and whenever you save Gift Mappings in BizHawk (`TikTokConnect_OverlayMenuPath` in `Settings.ini`). Run `python tools\sync_overlay.py` anytime if you add new `.webp` files to `TTGifts\gifts\`.
- **Optional URL query parameters** (`file:///D:/Coding/TTIronMonExt/overlay/tiktok-gifts-menu.html?...`):
  - `?preview=1` — keeps the menu visible continuously (gently looping scroll) while positioning/sizing
  - `?show=15&wait=45` — override display and wait durations (seconds)
  - `?height=410` — visible scroll viewport height in pixels (vertical mode)
  - `?layout=vertical` (default) or `?layout=horizontal`
  - `?align=left` (default) or `?align=right`
  - `?theme=ironmon` (default purple/cyan/pink) or `?theme=tiktok` (dark carbon)
  - `?scale=1` — quick scale multiplier
  - `?opacity=0.85` (or `?opacity=85`) — overall menu opacity (`0.05`–`1` or `5`–`100`)
  - `?bgOpacity=0.6` (or `?bgOpacity=60`) — background translucency only (keeps gift icons & text 100% solid)
  - `?tiktokSafe=1` — shows TikTok-only labels (`Any Gift`, Coins-only BST tiers, `Full Dex in bio!`, zero off-platform terms)
  - `?twitchOnly=1` — shows Bits/Tips-only ranges on BST tiers
  - `?hideCry=1` — hides the Pokémon Cry Alert card if you only want the 3 mapped rewards

## BST-Scaled Pokémon Cry Alert (`overlay/pokemon-cry-alert.html`)

Add `D:\Coding\TTIronMonExt\overlay\pokemon-cry-alert.html` in OBS / Meld Studio as a **Browser Source** (recommended size `520×430` to include the 6-Pokémon team strip; enable **Control audio via OBS** if you want a separate volume slider).

- **Live connections (zero extra setup):**
  - Connects to **TikFinity WebSocket** (`ws://localhost:21213/`) for all TikTok gifts (including small unmapped gifts like Roses & Doughnuts).
  - Connects to **Streamer.bot WebSocket** (`ws://127.0.0.1:8080/`) for Twitch Cheers, Ko-fi/StreamElements/Streamlabs tips (`$1 = 100 coins`), and custom `pokemonCryAlert` broadcasts.
- **Gift Value → BST Tiers (Gen 1–3, 386 Pokémon) & Anti-Spam Cooldowns:**
  - `1–9` coins → **Common** (BST `180–310`) — `20s` global / `30s` per-user cooldown
  - `10–49` coins → **Uncommon** (BST `311–425`) — `10s` global / `15s` per-user cooldown
  - `50–199` coins → **Rare** (BST `426–525`) — `3s` global cooldown
  - `200–499` coins → **Epic** (BST `526–599`) — **no cooldown**, priority queue
  - `500+` coins / `$5+` tips → **Legendary** (BST `600–720`) — **no cooldown**, priority queue
  - Rapid combo gifts (e.g., 10× Rose) are merged over a `1.8s` window into one upgraded pull.
- **Preview & URL flags:** Open `file:///D:/Coding/TTIronMonExt/overlay/pokemon-cry-alert.html?test=1` in any browser to test every tier, shiny sparkles, cries, combo merging, 6-Pokémon team strip, and spam cooldowns. Flags: `?volume=0.65`, `?duration=4.5`, `?tinyCd=20`, `?smallCd=10`, `?midCd=3`, `?comboMs=1800`, `?shinyRate=0.04`, `?cry=legacy|latest`, `?opacity=1`, `?bgOpacity=0.94`, `?scale=1`, `?theme=ironmon|tiktok`, `?api=http://127.0.0.1:8765` (or `off`), `?team=0` (hide mini team strip), `?debug=1` (live WS badge).

## Viewer 6-Pokémon Team Database & Free GitHub Pages Pokédex

Every Pokémon caught through `pokemon-cry-alert.html` is automatically saved to a local SQLite database (`data/viewer_pokedex.db`) via `tools/pokedex_server.py`:

- **Start the local DB server:** Double-click `tools\start_pokedex_server.bat` (or run `python tools\pokedex_server.py --port 8765`).
  - Live catches record to `POST http://127.0.0.1:8765/api/catch` and return the viewer's **6 most recent Pokémon (active team)**, **Team BST**, and **`★ NEW DEX!`** status directly to the alert overlay.
  - Browse locally anytime at `http://127.0.0.1:8765/` (shows leaderboards, every viewer's 6-Pokémon team, BST Tiers guide, and full 386-species Pokédex with clickable cries).
  - **Manual Direct-Tip Roller (CashApp / Venmo / PayPal):** Open `http://127.0.0.1:8765/admin` (local-only, never published to GitHub Pages) to enter a viewer's name and `$` amount (`$1`–`$20+`), roll a random in-range Gen 1–3 Pokémon + Shiny chance, save it to SQLite, trigger the live on-screen alert + cry, or undo/toggle Shiny in 1 click.
- **Host online for \$0/month on GitHub Pages (24/7 even when your PC is off):**
  1. Push this repo to GitHub and enable **Settings → Pages → Source: GitHub Actions** (`.github/workflows/deploy-pokedex-pages.yml` is already included).
  2. Publish new catches anytime with `python tools\pokedex_server.py --publish-now`, or run the server with `--auto-push-minutes 10` during stream to update the live GitHub Pages site automatically every 10 minutes.
