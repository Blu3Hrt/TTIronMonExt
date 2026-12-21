#!/usr/bin/env python3
"""Unit & HTTP API tests for tools/pokedex_server.py (SQLite rolling 6-Pokemon team + full Pokedex)."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import pokedex_server as ps  # noqa: E402


def main() -> int:
    passed = 0
    failed = 0

    def check(cond: bool, msg: str) -> None:
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  PASS: {msg}")
        else:
            failed += 1
            print(f"  FAIL: {msg}")

    with tempfile.TemporaryDirectory(prefix="tt_pokedex_test_") as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "test.db"
        snap_path = tmp_dir / "pokedex-snapshot.json"
        db = ps.PokedexDB(db_path, snap_path)

        # 1. Rolling 6-Pokemon team + full Pokedex persistence across 8 catches
        sample_mons = [
            (129, "Magikarp", 200, False, "common", "Rose", 1),
            (25, "Pikachu", 300, False, "common", "Rose", 1),
            (94, "Gengar", 500, False, "rare", "Game Controller", 100),
            (130, "Gyarados", 540, False, "epic", "Boxing Gloves", 299),
            (149, "Dragonite", 600, False, "legendary", "Money Gun", 500),
            (384, "Rayquaza", 680, True, "legendary", "Money Gun", 500),
            (150, "Mewtwo", 680, False, "legendary", "Tip $10", 1000),
            (25, "Pikachu", 300, True, "uncommon", "Doughnut", 25),  # Duplicate species, NEW shiny!
        ]

        results = []
        for idx, (pid, name, bst, shiny, tier, gift, coins) in enumerate(sample_mons, start=1):
            r = db.record_catch(
                user="@AshKetchum",
                user_id="ash-123",
                platform="tiktok",
                pokemon_id=pid,
                pokemon_name=name,
                bst=bst,
                is_shiny=shiny,
                tier=tier,
                gift=gift,
                coins=coins,
                event_id=f"EVT-{idx}",
            )
            results.append(r)

        check(results[0]["isNewDex"] is True and results[0]["dexCount"] == 1, "first catch flagged as NEW DEX (1/386)")
        check(results[7]["isNewDex"] is False and results[7]["isNewShiny"] is True,
              "repeat species caught Shiny is NOT new dex, IS new shiny")

        latest = results[-1]
        team_ids = [m["pokemonId"] for m in latest["team"]]
        check(len(latest["team"]) == 6, f"active team capped at 6 most recent Pokemon (got {len(latest['team'])})")
        check(team_ids == [25, 150, 384, 149, 130, 94],
              f"active team is newest-first 6 catches (dropped oldest Magikarp & 1st Pikachu): {team_ids}")
        check(latest["dexCount"] == 7, f"full Pokedex preserves all 7 unique species even after team rotates: {latest['dexCount']}")
        check(latest["totalCatches"] == 8 and latest["shinyCount"] == 2 and latest["shinySpeciesCount"] == 2,
              "tracks total catches (8) and shiny counts (2)")
        check(latest["pokedex"]["25"]["count"] == 2 and latest["pokedex"]["25"]["shiny"] == 1,
              "Pokedex entry tracks per-species catch count and shiny count")

        # 2. Idempotent duplicate eventId protection
        dup = db.record_catch(
            user="AshKetchum",
            pokemon_id=384,
            pokemon_name="Rayquaza",
            bst=680,
            is_shiny=True,
            tier="legendary",
            gift="Money Gun",
            coins=500,
            event_id="EVT-6",
        )
        check(dup.get("duplicate") is True and dup["totalCatches"] == 8,
              "duplicate eventId is idempotent and does not double-count catch")

        # 3. Snapshot JSON exported cleanly for GitHub Pages (deterministic when DB unchanged)
        check(snap_path.is_file(), "pokedex-snapshot.json auto-exported on catch")
        raw_snap_1 = snap_path.read_text(encoding="utf-8")
        snap = json.loads(raw_snap_1)
        check(snap["stats"]["trainers"] == 1 and snap["stats"]["totalCatches"] == 8 and snap["stats"]["communityDex"] == 7,
              "snapshot JSON aggregates community stats accurately")
        db.export_snapshot(snap_path)
        raw_snap_2 = snap_path.read_text(encoding="utf-8")
        check(raw_snap_1 == raw_snap_2,
              "export_snapshot is byte-identical when no new catches occurred (prevents empty git commits)")

        # 4. Live HTTP server endpoints (/api/health, /api/catch, /api/trainer, /api/snapshot, /)
        server = ThreadingHTTPServer(("127.0.0.1", 0), ps.make_handler(db, ROOT / "pokedex-web", snap_path))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"

            # POST /api/catch for a second trainer
            req = urllib.request.Request(
                f"{base}/api/catch",
                data=json.dumps({
                    "user": "Misty",
                    "platform": "kofi",
                    "pokemonId": 121,
                    "pokemonName": "Starmie",
                    "bst": 520,
                    "isShiny": False,
                    "tier": "rare",
                    "gift": "Tip $5",
                    "coins": 500,
                    "eventId": "KOFI-1",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                cors = resp.headers.get("Access-Control-Allow-Origin")
            check(body["ok"] is True and body["isNewDex"] is True and cors == "*",
                  "POST /api/catch records new trainer with CORS header")

            # GET /api/trainer/<name>?format=chat
            with urllib.request.urlopen(f"{base}/api/trainer/AshKetchum?format=chat", timeout=5) as resp:
                chat_txt = resp.read().decode("utf-8")
            check("★Pikachu" in chat_txt and "Dex: 7/386" in chat_txt,
                  f"GET /api/trainer?format=chat formats team summary: {chat_txt}")

            # GET /api/snapshot
            with urllib.request.urlopen(f"{base}/api/snapshot", timeout=5) as resp:
                api_snap = json.loads(resp.read().decode("utf-8"))
            check(api_snap["stats"]["trainers"] == 2 and api_snap["stats"]["communityDex"] == 8,
                  "GET /api/snapshot reflects both trainers and 8 unique community species")

            # GET / serves pokedex-web/index.html
            with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
                html = resp.read().decode("utf-8")
            check("IronMon Community Pokédex" in html, "GET / serves pokedex-web/index.html")

            # GET /admin serves local streamer control panel
            with urllib.request.urlopen(f"{base}/admin", timeout=5) as resp:
                admin_html = resp.read().decode("utf-8")
            check("Direct Tip" in admin_html and "/api/manual-roll" in admin_html,
                  "GET /admin serves local streamer tip-roll panel")

            # POST /api/manual-roll ($5 CashApp -> Legendary BST 600-720 + live alert queued)
            roll_req = urllib.request.Request(
                f"{base}/api/manual-roll",
                data=json.dumps({
                    "user": "CashAppFan",
                    "amountUsd": 5,
                    "source": "CashApp",
                    "forceShiny": True,
                    "triggerAlert": True,
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(roll_req, timeout=5) as resp:
                roll_body = json.loads(resp.read().decode("utf-8"))
            r_mon = roll_body["rolled"]
            check(
                roll_body["ok"] is True
                and 600 <= r_mon["bst"] <= 720
                and r_mon["tier"] == "legendary"
                and r_mon["isShiny"] is True
                and roll_body["alertSeq"] == 1,
                f"POST /api/manual-roll ($5 CashApp) rolled Legendary in-range: {r_mon['pokemonName']} (BST {r_mon['bst']})",
            )

            # GET /api/manual-alerts?since=0 returns the queued live alert
            with urllib.request.urlopen(f"{base}/api/manual-alerts?since=0", timeout=5) as resp:
                alerts_body = json.loads(resp.read().decode("utf-8"))
            check(
                alerts_body["ok"] is True
                and alerts_body["seq"] == 1
                and len(alerts_body["alerts"]) == 1
                and alerts_body["alerts"][0]["pokemon"]["id"] == r_mon["pokemonId"],
                "GET /api/manual-alerts delivers pre-rolled alert to pokemon-cry-alert.html",
            )

            # POST /api/catch/shiny flips shiny off cleanly
            cid = roll_body["catchId"]
            shiny_req = urllib.request.Request(
                f"{base}/api/catch/shiny",
                data=json.dumps({"catchId": cid, "isShiny": False}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(shiny_req, timeout=5) as resp:
                shiny_body = json.loads(resp.read().decode("utf-8"))
            check(shiny_body["ok"] is True and shiny_body["shinyCount"] == 0,
                  "POST /api/catch/shiny rebuilds trainer shiny count cleanly")

            # POST /api/catch/undo removes catch & cleans up empty trainer
            undo_req = urllib.request.Request(
                f"{base}/api/catch/undo",
                data=json.dumps({"catchId": cid}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(undo_req, timeout=5) as resp:
                undo_body = json.loads(resp.read().decode("utf-8"))
            check(undo_body["ok"] is True and undo_body["found"] is False,
                  "POST /api/catch/undo removes catch and cleans up 0-catch trainer")

            # 5. Display name rename with permanent account_id + @handle alias preservation
            r_orig = db.record_catch(
                user="OldDisplayName ✨",
                user_id="6834847136066487301",
                handle="usofchiky",
                platform="tiktok",
                pokemon_id=57,
                pokemon_name="Primeape",
                bst=455,
                is_shiny=True,
                tier="rare",
                gift="Rose",
                coins=1,
                event_id="RENAME-1",
            )
            r_renamed = db.record_catch(
                user="BrandNewName 2027",
                user_id="6834847136066487301",
                handle="usofchiky",
                platform="tiktok",
                pokemon_id=253,
                pokemon_name="Grovyle",
                bst=405,
                is_shiny=False,
                tier="uncommon",
                gift="Doughnut",
                coins=25,
                event_id="RENAME-2",
            )
            check(
                r_renamed["trainerKey"] == r_orig["trainerKey"]
                and r_renamed["displayName"] == "BrandNewName 2027"
                and r_renamed["totalCatches"] == 2
                and r_renamed["dexCount"] == 2,
                "display name change with same numeric account_id updates existing profile without duplicating",
            )
            by_old = db.get_trainer("OldDisplayName ✨")
            by_handle = db.get_trainer("usofchiky")
            check(
                by_old["found"] is True and by_old["displayName"] == "BrandNewName 2027"
                and by_handle["found"] is True and by_handle["displayName"] == "BrandNewName 2027",
                "old display name and @handle both resolve to renamed trainer profile",
            )

            # 6. POST /api/trainers/merge merges a separate Twitch profile into the TikTok trainer
            db.record_catch(
                user="ChikyTwitch",
                user_id="99887766",
                platform="twitch",
                pokemon_id=131,
                pokemon_name="Lapras",
                bst=535,
                is_shiny=False,
                tier="epic",
                gift="200 Bits",
                coins=200,
                event_id="MERGE-TW-1",
            )
            merge_req = urllib.request.Request(
                f"{base}/api/trainers/merge",
                data=json.dumps({"source": "ChikyTwitch", "target": "BrandNewName 2027"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(merge_req, timeout=5) as resp:
                merge_body = json.loads(resp.read().decode("utf-8"))
            check(
                merge_body["ok"] is True
                and merge_body["totalCatches"] == 3
                and merge_body["dexCount"] == 3
                and "chikytwitch" in (merge_body.get("aliases") or []),
                "POST /api/trainers/merge combines catches/Dex and preserves merged name as alias",
            )

            # 7. POST /api/trainers/alias adds a custom alias lookup
            alias_req = urllib.request.Request(
                f"{base}/api/trainers/alias",
                data=json.dumps({"trainer": "BrandNewName 2027", "alias": "@ChikyAlt"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(alias_req, timeout=5) as resp:
                alias_body = json.loads(resp.read().decode("utf-8"))
            with urllib.request.urlopen(f"{base}/api/trainer/ChikyAlt?format=chat", timeout=5) as resp:
                alias_chat = resp.read().decode("utf-8")
            check(
                alias_body["ok"] is True and "BrandNewName 2027" in alias_chat and "Dex: 3/386" in alias_chat,
                "POST /api/trainers/alias resolves custom alias in !team/!dex chat lookup",
            )
        finally:
            server.shutdown()
            server.server_close()

    print(f"\nPokedex suite summary: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
