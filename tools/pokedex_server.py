#!/usr/bin/env python3
"""Local SQLite database & HTTP API server for Viewer Pokemon Teams (recent 6) & full Pokedex.

Stores all catches permanently in `data/viewer_pokedex.db`, tracks each viewer's
most recent 6 Pokemon as their active team + full 386-species Gen 1-3 Pokedex,
serves the interactive web viewer locally, and exports `pokedex-web/pokedex-snapshot.json`
for free $0/mo hosting on GitHub Pages.

Zero third-party Python dependencies (uses stdlib sqlite3 + http.server).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
MELODY_CATCH_WEBHOOK_URL = os.getenv(
    "MELODY_CATCH_WEBHOOK_URL",
    "http://127.0.0.1:8000/api/integrations/pokemon-catch",
).strip()


def _notify_melody_async(payload: Dict[str, Any]) -> None:
    """Best-effort non-blocking webhook push to Melody AI Co-Host (safe if Melody is offline)."""
    if not MELODY_CATCH_WEBHOOK_URL:
        return

    def _send() -> None:
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = Request(
                MELODY_CATCH_WEBHOOK_URL,
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=1.5):
                pass
        except Exception:
            # Melody may be offline; never interfere with Pokedex recording
            pass

    threading.Thread(target=_send, daemon=True).start()
DEFAULT_DB_PATH = REPO_ROOT / "data" / "viewer_pokedex.db"
DEFAULT_WEB_DIR = REPO_ROOT / "pokedex-web"
DEFAULT_SNAPSHOT_PATH = DEFAULT_WEB_DIR / "pokedex-snapshot.json"
DEFAULT_ADMIN_HTML = REPO_ROOT / "tools" / "pokedex_admin.html"
DEFAULT_BST_JS = REPO_ROOT / "overlay" / "pokemon-bst.js"
DEX_TOTAL = 386
TEAM_SIZE = 6
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Exact 1-to-1 match with overlay/pokemon-cry-alert.html TIERS ($1 USD = 100 coins)
BST_TIERS: List[Dict[str, Any]] = [
    {"id": "common",    "label": "Common",    "minCoins": 1,   "maxCoins": 9,      "minBst": 180, "maxBst": 310, "shinyRate": 0.04},
    {"id": "uncommon",  "label": "Uncommon",  "minCoins": 10,  "maxCoins": 49,     "minBst": 311, "maxBst": 425, "shinyRate": 0.05},
    {"id": "rare",      "label": "Rare",      "minCoins": 50,  "maxCoins": 199,    "minBst": 426, "maxBst": 525, "shinyRate": 0.07},
    {"id": "epic",      "label": "Epic",      "minCoins": 200, "maxCoins": 499,    "minBst": 526, "maxBst": 599, "shinyRate": 0.10},
    {"id": "legendary", "label": "Legendary", "minCoins": 500, "maxCoins": 999999, "minBst": 600, "maxBst": 720, "shinyRate": 0.15},
]
_POKEMON_POOL_CACHE: Optional[List[Dict[str, Any]]] = None


def load_pokemon_bst_pool() -> List[Dict[str, Any]]:
    """Load Gen 1-3 Pokemon (#1-#386) with exact BSTs from overlay/pokemon-bst.js."""
    global _POKEMON_POOL_CACHE
    if _POKEMON_POOL_CACHE is not None:
        return _POKEMON_POOL_CACHE
    for candidate in (DEFAULT_BST_JS, DEFAULT_WEB_DIR / "pokemon-bst.js"):
        if candidate.is_file():
            txt = candidate.read_text(encoding="utf-8")
            m = re.search(r"=\s*(\[.*\]);", txt, re.S)
            if m:
                _POKEMON_POOL_CACHE = json.loads(m.group(1))
                return _POKEMON_POOL_CACHE
    raise RuntimeError("Could not locate pokemon-bst.js dataset")


def resolve_tier(coins: int, tier_override: Optional[str] = None) -> Dict[str, Any]:
    if tier_override:
        t_clean = tier_override.strip().lower()
        for t in BST_TIERS:
            if t["id"] == t_clean or t["label"].lower() == t_clean:
                return t
    c = max(1, int(coins))
    for t in reversed(BST_TIERS):
        if c >= t["minCoins"]:
            return t
    return BST_TIERS[0]


def roll_pokemon_for_donation(
    *,
    amount_usd: Optional[float] = None,
    coins: Optional[int] = None,
    tier_override: Optional[str] = None,
    force_shiny: bool = False,
) -> Dict[str, Any]:
    """Roll a random in-range Gen 1-3 Pokemon + Shiny check for a direct tip/gift."""
    if coins is not None and int(coins) > 0:
        eff_coins = int(coins)
    elif amount_usd is not None and float(amount_usd) > 0:
        eff_coins = max(1, int(round(float(amount_usd) * 100)))
    else:
        eff_coins = 100  # default $1

    tier = resolve_tier(eff_coins, tier_override)
    pool = [m for m in load_pokemon_bst_pool() if tier["minBst"] <= int(m["bst"]) <= tier["maxBst"]]
    if not pool:
        pool = load_pokemon_bst_pool()
    chosen = random.choice(pool)
    is_shiny = bool(force_shiny) or (random.random() < float(tier["shinyRate"]))
    return {
        "pokemonId": int(chosen["id"]),
        "pokemonName": str(chosen["name"]),
        "bst": int(chosen["bst"]),
        "isShiny": is_shiny,
        "tier": tier["id"],
        "tierLabel": tier["label"],
        "coins": eff_coins,
        "shinyRate": float(tier["shinyRate"]),
    }


class ManualAlertQueue:
    """Thread-safe ring buffer for live on-stream alerts triggered by /api/manual-roll."""

    def __init__(self, cap: int = 40):
        self._lock = threading.Lock()
        self._seq = 0
        self._cap = cap
        self._items: List[Dict[str, Any]] = []

    def current_seq(self) -> int:
        with self._lock:
            return self._seq

    def push(self, alert: Dict[str, Any]) -> int:
        with self._lock:
            self._seq += 1
            entry = dict(alert)
            entry["seq"] = self._seq
            self._items.append(entry)
            if len(self._items) > self._cap:
                self._items = self._items[-self._cap:]
            return self._seq

    def since(self, last_seq: int) -> Dict[str, Any]:
        with self._lock:
            newer = [dict(x) for x in self._items if int(x["seq"]) > last_seq]
            return {"seq": self._seq, "alerts": newer}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_trainer_key(user: str, user_id: Optional[str] = None, platform: str = "tiktok") -> str:
    """Stable lowercase lookup key for a trainer."""
    base = (user or user_id or "viewer").strip().lower()
    clean = re.sub(r"\s+", " ", base)
    # Remove leading @ so "@CoolUser" and "CoolUser" unify cleanly
    clean = clean.lstrip("@").strip()
    if not clean:
        clean = (user_id or "viewer").strip().lower()
    return clean


def is_permanent_account_id(account_id: Optional[str], display_name: str = "") -> bool:
    """True when account_id looks like a real platform user ID (e.g. numeric TikTok/Twitch ID)."""
    if not account_id:
        return False
    s = str(account_id).strip()
    if not s or s.lower() in ("anon", "anonymous", "viewer", "supporter"):
        return False
    if s.isdigit():
        return True
    return normalize_trainer_key(s) != normalize_trainer_key(display_name)


class PokedexDB:
    """Thread-safe SQLite store for viewer catches, rolling 6-Pokemon teams, and full Pokedex."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH, snapshot_path: Optional[Path] = DEFAULT_SNAPSHOT_PATH):
        self.db_path = Path(db_path)
        self.snapshot_path = Path(snapshot_path) if snapshot_path else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS trainers (
                    trainer_key   TEXT PRIMARY KEY,
                    display_name  TEXT NOT NULL,
                    platform      TEXT NOT NULL DEFAULT 'tiktok',
                    account_id    TEXT,
                    total_catches INTEGER NOT NULL DEFAULT 0,
                    total_coins   INTEGER NOT NULL DEFAULT 0,
                    first_seen    TEXT NOT NULL,
                    last_seen     TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS catches (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    trainer_key   TEXT NOT NULL REFERENCES trainers(trainer_key) ON DELETE CASCADE,
                    pokemon_id    INTEGER NOT NULL,
                    pokemon_name  TEXT NOT NULL,
                    bst           INTEGER NOT NULL,
                    is_shiny      INTEGER NOT NULL DEFAULT 0,
                    tier          TEXT NOT NULL DEFAULT 'common',
                    gift_name     TEXT NOT NULL DEFAULT '',
                    coins         INTEGER NOT NULL DEFAULT 1,
                    platform      TEXT NOT NULL DEFAULT 'tiktok',
                    event_id      TEXT UNIQUE,
                    caught_at     TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_catches_trainer_recent
                    ON catches(trainer_key, id DESC);

                CREATE TABLE IF NOT EXISTS pokedex_entries (
                    trainer_key     TEXT NOT NULL REFERENCES trainers(trainer_key) ON DELETE CASCADE,
                    pokemon_id      INTEGER NOT NULL,
                    pokemon_name    TEXT NOT NULL,
                    bst             INTEGER NOT NULL,
                    catch_count     INTEGER NOT NULL DEFAULT 1,
                    shiny_count     INTEGER NOT NULL DEFAULT 0,
                    first_caught_at TEXT NOT NULL,
                    last_caught_at  TEXT NOT NULL,
                    PRIMARY KEY (trainer_key, pokemon_id)
                );

                CREATE TABLE IF NOT EXISTS trainer_aliases (
                    alias_key    TEXT PRIMARY KEY,
                    trainer_key  TEXT NOT NULL REFERENCES trainers(trainer_key) ON DELETE CASCADE,
                    created_at   TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_trainers_platform_account
                    ON trainers(platform, account_id);

                CREATE INDEX IF NOT EXISTS idx_trainer_aliases_trainer
                    ON trainer_aliases(trainer_key);
                """
            )
            # Backfill aliases for any existing trainers so lookups always work
            now_iso = utc_now_iso()
            for r in conn.execute("SELECT trainer_key, display_name FROM trainers").fetchall():
                self._record_alias_locked(conn, r["trainer_key"], r["trainer_key"], now_iso)
                self._record_alias_locked(conn, r["display_name"], r["trainer_key"], now_iso)

    def _record_alias_locked(
        self,
        conn: sqlite3.Connection,
        raw_alias: Optional[str],
        trainer_key: str,
        now_iso: str,
        overwrite: bool = False,
    ) -> None:
        if not raw_alias:
            return
        alias_key = normalize_trainer_key(str(raw_alias))
        if not alias_key or alias_key in ("viewer", "anon", "anonymous", "supporter", "tiktok viewer", "twitch viewer"):
            return
        if overwrite:
            conn.execute(
                """
                INSERT INTO trainer_aliases (alias_key, trainer_key, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(alias_key) DO UPDATE SET trainer_key = excluded.trainer_key
                """,
                (alias_key, trainer_key, now_iso),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO trainer_aliases (alias_key, trainer_key, created_at) VALUES (?, ?, ?)",
                (alias_key, trainer_key, now_iso),
            )

    def _resolve_trainer_key_locked(
        self,
        conn: sqlite3.Connection,
        *,
        display_name: str,
        user_id: Optional[str] = None,
        handle: Optional[str] = None,
        platform: str = "tiktok",
    ) -> Optional[str]:
        # 1. Permanent platform account_id (survives any display name or @handle change!)
        if is_permanent_account_id(user_id, display_name):
            uid = str(user_id).strip()
            row = conn.execute(
                "SELECT trainer_key FROM trainers WHERE LOWER(platform) = LOWER(?) AND account_id = ? LIMIT 1",
                (platform, uid),
            ).fetchone()
            if row is not None:
                return row["trainer_key"]
            if uid.isdigit():
                row2 = conn.execute(
                    "SELECT trainer_key FROM trainers WHERE account_id = ? LIMIT 1",
                    (uid,),
                ).fetchone()
                if row2 is not None:
                    return row2["trainer_key"]

        # 2. Alias lookup (previous display names, @handles, merged cross-platform names)
        candidates = []
        if display_name:
            candidates.append(normalize_trainer_key(display_name))
        if handle:
            candidates.append(normalize_trainer_key(handle))
        for cand in candidates:
            if not cand:
                continue
            row = conn.execute(
                "SELECT trainer_key FROM trainer_aliases WHERE alias_key = ? LIMIT 1",
                (cand,),
            ).fetchone()
            if row is not None:
                return row["trainer_key"]
            row2 = conn.execute(
                "SELECT trainer_key FROM trainers WHERE trainer_key = ? OR LOWER(display_name) = ? LIMIT 1",
                (cand, cand),
            ).fetchone()
            if row2 is not None:
                return row2["trainer_key"]
        return None

    def record_catch(
        self,
        *,
        user: str,
        pokemon_id: int,
        pokemon_name: str,
        bst: int,
        is_shiny: bool = False,
        tier: str = "common",
        gift: str = "Gift",
        coins: int = 1,
        platform: str = "tiktok",
        user_id: Optional[str] = None,
        handle: Optional[str] = None,
        event_id: Optional[str] = None,
        caught_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        display_name = (user or handle or user_id or "Viewer").strip().lstrip("@") or "Viewer"
        clean_uid = str(user_id).strip() if user_id else None
        if clean_uid == "":
            clean_uid = None
        clean_handle = str(handle).strip().lstrip("@") if handle else None
        if clean_handle == "":
            clean_handle = None

        pokemon_id = int(pokemon_id)
        bst = int(bst)
        coins = max(0, int(coins))
        shiny_int = 1 if is_shiny else 0
        now_iso = caught_at or utc_now_iso()
        clean_event_id = str(event_id).strip() if event_id else None
        if clean_event_id == "":
            clean_event_id = None

        with self._lock, closing(self._connect()) as conn, conn:
            # Idempotent dedupe if the same event_id arrives twice
            if clean_event_id is not None:
                dup = conn.execute(
                    "SELECT trainer_key FROM catches WHERE event_id = ?",
                    (clean_event_id,),
                ).fetchone()
                if dup is not None:
                    summary = self._get_trainer_summary_locked(conn, dup["trainer_key"])
                    summary["ok"] = True
                    summary["duplicate"] = True
                    summary["isNewDex"] = False
                    summary["isNewShiny"] = False
                    return summary

            resolved_key = self._resolve_trainer_key_locked(
                conn,
                display_name=display_name,
                user_id=clean_uid,
                handle=clean_handle,
                platform=platform,
            )

            if resolved_key is None:
                trainer_key = normalize_trainer_key(display_name, clean_uid, platform)
                # Guard against rare key collision with a different permanent account_id
                clash = conn.execute(
                    "SELECT account_id FROM trainers WHERE trainer_key = ?",
                    (trainer_key,),
                ).fetchone()
                if clash is not None and clean_uid and clash["account_id"] and clash["account_id"] != clean_uid:
                    trainer_key = f"{platform.lower()}:{clean_uid}"
                conn.execute(
                    """
                    INSERT INTO trainers (trainer_key, display_name, platform, account_id,
                                          total_catches, total_coins, first_seen, last_seen)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (trainer_key, display_name, platform, clean_uid, coins, now_iso, now_iso),
                )
            else:
                trainer_key = resolved_key
                prev = conn.execute(
                    "SELECT display_name, account_id FROM trainers WHERE trainer_key = ?",
                    (trainer_key,),
                ).fetchone()
                # Preserve old display name in aliases if the viewer renamed themselves
                if prev is not None and prev["display_name"] and prev["display_name"] != display_name:
                    self._record_alias_locked(conn, prev["display_name"], trainer_key, now_iso)
                # Prefer a real permanent account_id if the existing record didn't have one yet
                new_acct = clean_uid if is_permanent_account_id(clean_uid, display_name) else None
                conn.execute(
                    """
                    UPDATE trainers
                       SET display_name = ?,
                           platform = COALESCE(NULLIF(?, ''), platform),
                           account_id = COALESCE(NULLIF(account_id, ''), ?),
                           total_catches = total_catches + 1,
                           total_coins = total_coins + ?,
                           last_seen = ?
                     WHERE trainer_key = ?
                    """,
                    (display_name, platform, new_acct or clean_uid, coins, now_iso, trainer_key),
                )

            # Record current display name, trainer key, and @handle as searchable aliases
            self._record_alias_locked(conn, trainer_key, trainer_key, now_iso)
            self._record_alias_locked(conn, display_name, trainer_key, now_iso, overwrite=True)
            if clean_handle:
                self._record_alias_locked(conn, clean_handle, trainer_key, now_iso, overwrite=True)

            conn.execute(
                """
                INSERT INTO catches (trainer_key, pokemon_id, pokemon_name, bst, is_shiny,
                                     tier, gift_name, coins, platform, event_id, caught_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trainer_key,
                    pokemon_id,
                    pokemon_name,
                    bst,
                    shiny_int,
                    tier,
                    gift,
                    coins,
                    platform,
                    clean_event_id,
                    now_iso,
                ),
            )

            dex_row = conn.execute(
                "SELECT catch_count, shiny_count FROM pokedex_entries WHERE trainer_key = ? AND pokemon_id = ?",
                (trainer_key, pokemon_id),
            ).fetchone()
            is_new_dex = dex_row is None
            is_new_shiny = bool(is_shiny and (dex_row is None or int(dex_row["shiny_count"]) == 0))

            if dex_row is None:
                conn.execute(
                    """
                    INSERT INTO pokedex_entries (trainer_key, pokemon_id, pokemon_name, bst,
                                                 catch_count, shiny_count, first_caught_at, last_caught_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (trainer_key, pokemon_id, pokemon_name, bst, shiny_int, now_iso, now_iso),
                )
            else:
                conn.execute(
                    """
                    UPDATE pokedex_entries
                       SET catch_count = catch_count + 1,
                           shiny_count = shiny_count + ?,
                           last_caught_at = ?
                     WHERE trainer_key = ? AND pokemon_id = ?
                    """,
                    (shiny_int, now_iso, trainer_key, pokemon_id),
                )

            summary = self._get_trainer_summary_locked(conn, trainer_key)
            summary["ok"] = True
            summary["duplicate"] = False
            summary["isNewDex"] = is_new_dex
            summary["isNewShiny"] = is_new_shiny

        if self.snapshot_path is not None:
            self.export_snapshot(self.snapshot_path)
        return summary

    def _get_trainer_summary_locked(self, conn: sqlite3.Connection, trainer_key: str) -> Dict[str, Any]:
        t = conn.execute(
            "SELECT * FROM trainers WHERE trainer_key = ?",
            (trainer_key,),
        ).fetchone()
        if t is None:
            return {
                "found": False,
                "trainerKey": trainer_key,
                "displayName": trainer_key,
                "team": [],
                "teamBst": 0,
                "dexCount": 0,
                "dexTotal": DEX_TOTAL,
                "shinyCount": 0,
                "shinySpeciesCount": 0,
                "totalCatches": 0,
                "pokedex": {},
            }

        team_rows = conn.execute(
            """
            SELECT id, pokemon_id, pokemon_name, bst, is_shiny, tier, gift_name, coins, platform, caught_at
              FROM catches
             WHERE trainer_key = ?
             ORDER BY id DESC
             LIMIT ?
            """,
            (trainer_key, TEAM_SIZE),
        ).fetchall()

        team = [
            {
                "catchId": r["id"],
                "pokemonId": r["pokemon_id"],
                "name": r["pokemon_name"],
                "bst": r["bst"],
                "isShiny": bool(r["is_shiny"]),
                "tier": r["tier"],
                "gift": r["gift_name"],
                "coins": r["coins"],
                "platform": r["platform"],
                "caughtAt": r["caught_at"],
            }
            for r in team_rows
        ]

        dex_rows = conn.execute(
            """
            SELECT pokemon_id, pokemon_name, bst, catch_count, shiny_count, first_caught_at, last_caught_at
              FROM pokedex_entries
             WHERE trainer_key = ?
             ORDER BY pokemon_id ASC
            """,
            (trainer_key,),
        ).fetchall()

        pokedex: Dict[str, Dict[str, Any]] = {}
        shiny_total = 0
        shiny_species = 0
        for r in dex_rows:
            sc = int(r["shiny_count"])
            shiny_total += sc
            if sc > 0:
                shiny_species += 1
            pokedex[str(r["pokemon_id"])] = {
                "count": int(r["catch_count"]),
                "shiny": sc,
                "first": r["first_caught_at"],
                "last": r["last_caught_at"],
            }

        alias_rows = conn.execute(
            "SELECT alias_key FROM trainer_aliases WHERE trainer_key = ? ORDER BY alias_key ASC",
            (trainer_key,),
        ).fetchall()
        cur_disp_norm = normalize_trainer_key(t["display_name"])
        aliases = [r["alias_key"] for r in alias_rows if r["alias_key"] != cur_disp_norm]

        return {
            "found": True,
            "trainerKey": t["trainer_key"],
            "displayName": t["display_name"],
            "aliases": aliases,
            "platform": t["platform"],
            "totalCatches": int(t["total_catches"]),
            "totalCoins": int(t["total_coins"]),
            "firstSeen": t["first_seen"],
            "lastSeen": t["last_seen"],
            "team": team,
            "teamBst": sum(m["bst"] for m in team),
            "dexCount": len(dex_rows),
            "dexTotal": DEX_TOTAL,
            "shinyCount": shiny_total,
            "shinySpeciesCount": shiny_species,
            "pokedex": pokedex,
        }

    def get_trainer(self, query: str) -> Dict[str, Any]:
        raw = str(query or "").strip()
        key = normalize_trainer_key(raw)
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT trainer_key FROM trainers
                 WHERE trainer_key = ? OR LOWER(display_name) = ? OR account_id = ?
                 LIMIT 1
                """,
                (key, key, raw),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT trainer_key FROM trainer_aliases WHERE alias_key = ? LIMIT 1",
                    (key,),
                ).fetchone()
            if row is None:
                return self._get_trainer_summary_locked(conn, key)
            return self._get_trainer_summary_locked(conn, row["trainer_key"])

    def add_alias(self, trainer_query: str, alias: str) -> Dict[str, Any]:
        alias_clean = normalize_trainer_key(alias)
        if not alias_clean:
            return {"ok": False, "error": "Alias cannot be empty"}
        with self._lock, closing(self._connect()) as conn, conn:
            t_info = self.get_trainer(trainer_query)
            if not t_info.get("found"):
                return {"ok": False, "error": f"Trainer '{trainer_query}' not found"}
            t_key = t_info["trainerKey"]
            self._record_alias_locked(conn, alias_clean, t_key, utc_now_iso(), overwrite=True)
            summary = self._get_trainer_summary_locked(conn, t_key)
        if self.snapshot_path is not None:
            self.export_snapshot(self.snapshot_path)
        summary["ok"] = True
        return summary

    def merge_trainers(self, source_query: str, target_query: str) -> Dict[str, Any]:
        """Merge source trainer's catches, Pokedex entries, and aliases into target trainer."""
        with self._lock, closing(self._connect()) as conn, conn:
            src_info = self.get_trainer(source_query)
            dst_info = self.get_trainer(target_query)
            if not src_info.get("found"):
                return {"ok": False, "error": f"Source trainer '{source_query}' not found"}
            if not dst_info.get("found"):
                return {"ok": False, "error": f"Target trainer '{target_query}' not found"}
            src_key = src_info["trainerKey"]
            dst_key = dst_info["trainerKey"]
            if src_key == dst_key:
                return {"ok": False, "error": "Source and target are already the same trainer"}

            src_row = conn.execute("SELECT display_name, account_id FROM trainers WHERE trainer_key = ?", (src_key,)).fetchone()
            dst_row = conn.execute("SELECT display_name, account_id FROM trainers WHERE trainer_key = ?", (dst_key,)).fetchone()
            old_aliases = [
                r["alias_key"]
                for r in conn.execute("SELECT alias_key FROM trainer_aliases WHERE trainer_key = ?", (src_key,)).fetchall()
            ]

            conn.execute("UPDATE catches SET trainer_key = ? WHERE trainer_key = ?", (dst_key, src_key))
            conn.execute("DELETE FROM trainer_aliases WHERE trainer_key = ?", (src_key,))
            conn.execute("DELETE FROM pokedex_entries WHERE trainer_key = ?", (src_key,))
            conn.execute("DELETE FROM trainers WHERE trainer_key = ?", (src_key,))

            # Adopt source's account_id if target didn't have a permanent one
            if (not dst_row["account_id"] or not is_permanent_account_id(dst_row["account_id"], dst_row["display_name"])) and src_row["account_id"]:
                conn.execute("UPDATE trainers SET account_id = ? WHERE trainer_key = ?", (src_row["account_id"], dst_key))

            now_iso = utc_now_iso()
            self._record_alias_locked(conn, src_key, dst_key, now_iso, overwrite=True)
            self._record_alias_locked(conn, src_row["display_name"], dst_key, now_iso, overwrite=True)
            for al in old_aliases:
                self._record_alias_locked(conn, al, dst_key, now_iso, overwrite=True)

            self._rebuild_trainer_aggregates_locked(conn, dst_key)
            summary = self._get_trainer_summary_locked(conn, dst_key)

        if self.snapshot_path is not None:
            self.export_snapshot(self.snapshot_path)
        summary["ok"] = True
        summary["mergedFrom"] = src_info["displayName"]
        return summary

    def build_snapshot(self) -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn:
            trainer_rows = conn.execute(
                "SELECT trainer_key FROM trainers ORDER BY last_seen DESC"
            ).fetchall()
            trainers: List[Dict[str, Any]] = [
                self._get_trainer_summary_locked(conn, r["trainer_key"])
                for r in trainer_rows
            ]
            recent_rows = conn.execute(
                """
                SELECT c.id, t.display_name, c.trainer_key, c.pokemon_id, c.pokemon_name,
                       c.bst, c.is_shiny, c.tier, c.gift_name, c.coins, c.platform, c.caught_at
                  FROM catches c
                  JOIN trainers t ON t.trainer_key = c.trainer_key
                 ORDER BY c.id DESC
                 LIMIT 25
                """
            ).fetchall()
            recent_catches = [
                {
                    "catchId": r["id"],
                    "trainerKey": r["trainer_key"],
                    "displayName": r["display_name"],
                    "pokemonId": r["pokemon_id"],
                    "name": r["pokemon_name"],
                    "bst": r["bst"],
                    "isShiny": bool(r["is_shiny"]),
                    "tier": r["tier"],
                    "gift": r["gift_name"],
                    "coins": r["coins"],
                    "platform": r["platform"],
                    "caughtAt": r["caught_at"],
                }
                for r in recent_rows
            ]
            totals = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM trainers) AS trainer_count,
                    (SELECT COUNT(*) FROM catches) AS total_catches,
                    (SELECT COUNT(DISTINCT pokemon_id) FROM pokedex_entries) AS community_dex,
                    (SELECT COALESCE(SUM(is_shiny), 0) FROM catches) AS total_shinies,
                    (SELECT MAX(caught_at) FROM catches) AS latest_catch_at
                """
            ).fetchone()

        return {
            "version": 1,
            "updatedAt": totals["latest_catch_at"] or "",
            "dexTotal": DEX_TOTAL,
            "teamSize": TEAM_SIZE,
            "stats": {
                "trainers": int(totals["trainer_count"]),
                "totalCatches": int(totals["total_catches"]),
                "communityDex": int(totals["community_dex"]),
                "totalShinies": int(totals["total_shinies"]),
            },
            "recentCatches": recent_catches,
            "trainers": trainers,
        }

    def export_snapshot(self, path: Path) -> Dict[str, Any]:
        snap = self.build_snapshot()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps(snap, indent=2, ensure_ascii=False) + "\n"
        if path.is_file():
            try:
                if path.read_text(encoding="utf-8") == body:
                    return snap
            except Exception:
                pass
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(path)
        return snap

    def _rebuild_trainer_aggregates_locked(self, conn: sqlite3.Connection, trainer_key: str) -> None:
        conn.execute("DELETE FROM pokedex_entries WHERE trainer_key = ?", (trainer_key,))
        rows = conn.execute(
            """
            SELECT pokemon_id, pokemon_name, bst,
                   COUNT(*) AS catch_count,
                   SUM(is_shiny) AS shiny_count,
                   MIN(caught_at) AS first_caught,
                   MAX(caught_at) AS last_caught
              FROM catches
             WHERE trainer_key = ?
             GROUP BY pokemon_id
            """,
            (trainer_key,),
        ).fetchall()
        for r in rows:
            conn.execute(
                """
                INSERT INTO pokedex_entries (trainer_key, pokemon_id, pokemon_name, bst,
                                             catch_count, shiny_count, first_caught_at, last_caught_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trainer_key,
                    r["pokemon_id"],
                    r["pokemon_name"],
                    r["bst"],
                    r["catch_count"],
                    r["shiny_count"],
                    r["first_caught"],
                    r["last_caught"],
                ),
            )
        agg = conn.execute(
            """
            SELECT COUNT(*) AS c, COALESCE(SUM(coins), 0) AS coins,
                   MIN(caught_at) AS first_s, MAX(caught_at) AS last_s
              FROM catches
             WHERE trainer_key = ?
            """,
            (trainer_key,),
        ).fetchone()
        if int(agg["c"]) == 0:
            conn.execute("DELETE FROM trainers WHERE trainer_key = ?", (trainer_key,))
        else:
            conn.execute(
                """
                UPDATE trainers
                   SET total_catches = ?, total_coins = ?, first_seen = ?, last_seen = ?
                 WHERE trainer_key = ?
                """,
                (agg["c"], agg["coins"], agg["first_s"], agg["last_s"], trainer_key),
            )

    def delete_catch(self, catch_id: int) -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT trainer_key FROM catches WHERE id = ?", (int(catch_id),)).fetchone()
            if row is None:
                return {"ok": False, "error": "Catch not found"}
            trainer_key = row["trainer_key"]
            conn.execute("DELETE FROM catches WHERE id = ?", (int(catch_id),))
            self._rebuild_trainer_aggregates_locked(conn, trainer_key)
            summary = self._get_trainer_summary_locked(conn, trainer_key)
        if self.snapshot_path is not None:
            self.export_snapshot(self.snapshot_path)
        summary["ok"] = True
        summary["deletedCatchId"] = int(catch_id)
        return summary

    def set_catch_shiny(self, catch_id: int, is_shiny: bool) -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT trainer_key FROM catches WHERE id = ?", (int(catch_id),)).fetchone()
            if row is None:
                return {"ok": False, "error": "Catch not found"}
            trainer_key = row["trainer_key"]
            conn.execute(
                "UPDATE catches SET is_shiny = ? WHERE id = ?",
                (1 if is_shiny else 0, int(catch_id)),
            )
            self._rebuild_trainer_aggregates_locked(conn, trainer_key)
            summary = self._get_trainer_summary_locked(conn, trainer_key)
        if self.snapshot_path is not None:
            self.export_snapshot(self.snapshot_path)
        summary["ok"] = True
        summary["catchId"] = int(catch_id)
        summary["isShiny"] = bool(is_shiny)
        return summary


def publish_snapshot_to_git(repo_root: Path, snapshot_path: Path) -> Dict[str, Any]:
    """Commit & push pokedex-web/pokedex-snapshot.json if a Git remote is configured."""
    rel = str(snapshot_path.resolve().relative_to(repo_root.resolve())).replace("\\", "/")
    run_kw: Dict[str, Any] = {"capture_output": True, "text": True, "check": False}
    if _NO_WINDOW:
        run_kw["creationflags"] = _NO_WINDOW

    remotes = subprocess.run(["git", "-C", str(repo_root), "remote"], **run_kw)
    if remotes.returncode != 0 or not remotes.stdout.strip():
        return {"pushed": False, "reason": "No Git remote configured yet (snapshot exported locally)."}

    subprocess.run(["git", "-C", str(repo_root), "add", rel], **run_kw)
    diff = subprocess.run(["git", "-C", str(repo_root), "diff", "--cached", "--quiet", "--", rel], **run_kw)
    if diff.returncode == 0:
        return {"pushed": False, "reason": "No new catches since last publish."}

    commit = subprocess.run(
        ["git", "-C", str(repo_root), "commit", "-m", f"Update Pokedex snapshot ({utc_now_iso()})", "--", rel],
        **run_kw,
    )
    if commit.returncode != 0:
        return {"pushed": False, "reason": f"git commit failed: {commit.stderr.strip()}"}

    push = subprocess.run(["git", "-C", str(repo_root), "push"], **run_kw)
    if push.returncode != 0:
        return {"pushed": False, "reason": f"git push failed: {push.stderr.strip()}"}
    return {"pushed": True, "reason": "Published snapshot to GitHub Pages."}


def make_handler(db: PokedexDB, web_dir: Path, snapshot_path: Path, alert_queue: Optional[ManualAlertQueue] = None):
    alerts_q = alert_queue or ManualAlertQueue()
    MIME_TYPES = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".ico": "image/x-icon",
    }

    class PokedexRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            # Keep terminal quiet and tidy
            ts = datetime.now().strftime("%H:%M:%S")
            print(f"[{ts}] [DEX] {self.address_string()} {fmt % args}")

        def _send_cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Cache-Control", "no-store")

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_text(self, status: int, text: str) -> None:
            raw = text.encode("utf-8")
            self.send_response(status)
            self._send_cors()
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self._send_cors()
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)

            if route == "/api/health":
                snap = db.build_snapshot()
                self._send_json(200, {"ok": True, "stats": snap["stats"], "updatedAt": snap["updatedAt"]})
                return

            if route == "/api/snapshot":
                self._send_json(200, db.build_snapshot())
                return

            if route == "/api/manual-alerts":
                if qs.get("init", [""])[0] in ("1", "true"):
                    self._send_json(200, {"ok": True, "seq": alerts_q.current_seq(), "alerts": []})
                    return
                try:
                    since_seq = int(qs.get("since", ["0"])[0])
                except ValueError:
                    since_seq = 0
                res = alerts_q.since(since_seq)
                self._send_json(200, {"ok": True, **res})
                return

            if route in ("/admin", "/admin/"):
                if not DEFAULT_ADMIN_HTML.is_file():
                    self._send_json(404, {"ok": False, "error": "Admin panel not found"})
                    return
                data = DEFAULT_ADMIN_HTML.read_bytes()
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            if route.startswith("/api/trainer/"):
                name = unquote(route[len("/api/trainer/"):]).strip("/")
                if not name:
                    self._send_json(400, {"ok": False, "error": "Missing trainer name"})
                    return
                info = db.get_trainer(name)
                if qs.get("format", [""])[0].lower() == "chat":
                    if not info.get("found") or not info.get("team"):
                        self._send_text(200, f"@{name} hasn't caught any Pokemon yet! Send a gift to start your team.")
                        return
                    mons = ", ".join(
                        ("★" if m["isShiny"] else "") + m["name"]
                        for m in info["team"]
                    )
                    shiny_part = f" | Shinies: {info['shinyCount']}" if info["shinyCount"] > 0 else ""
                    self._send_text(
                        200,
                        f"@{info['displayName']}'s Team (BST {info['teamBst']}): {mons} "
                        f"| Dex: {info['dexCount']}/{info['dexTotal']}{shiny_part}",
                    )
                    return
                self._send_json(200, info)
                return

            # Serve static Pokédex web viewer from pokedex-web/
            rel_path = "index.html" if route in ("", "/") else route.lstrip("/")
            if ".." in Path(rel_path).parts:
                self._send_json(403, {"ok": False, "error": "Forbidden"})
                return
            target = (web_dir / rel_path).resolve()
            try:
                target.relative_to(web_dir.resolve())
            except ValueError:
                self._send_json(403, {"ok": False, "error": "Forbidden"})
                return
            if not target.is_file():
                self._send_json(404, {"ok": False, "error": "Not found"})
                return

            data = target.read_bytes()
            ctype = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path

            length = int(self.headers.get("Content-Length") or 0)
            body_bytes = self.rfile.read(min(length, 65536)) if length > 0 else b"{}"
            try:
                body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            except Exception:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return

            if route == "/api/catch":
                try:
                    pokemon_id = int(body.get("pokemonId") or 0)
                    bst = int(body.get("bst") or 0)
                    pokemon_name = str(body.get("pokemonName") or body.get("name") or "").strip()
                    user = str(body.get("user") or body.get("username") or "").strip()
                    if not user or pokemon_id < 1 or pokemon_id > DEX_TOTAL or not pokemon_name:
                        self._send_json(400, {"ok": False, "error": "Missing user, pokemonId (1-386), or pokemonName"})
                        return
                    result = db.record_catch(
                        user=user,
                        user_id=body.get("userId"),
                        handle=body.get("handle") or body.get("uniqueId") or body.get("login"),
                        platform=str(body.get("platform") or "tiktok"),
                        pokemon_id=pokemon_id,
                        pokemon_name=pokemon_name,
                        bst=bst,
                        is_shiny=bool(body.get("isShiny")),
                        tier=str(body.get("tier") or "common"),
                        gift=str(body.get("gift") or "Gift"),
                        coins=int(body.get("coins") or 1),
                        event_id=body.get("eventId"),
                    )
                    if not result.get("duplicate"):
                        latest_catch_id = (
                            result["team"][0]["catchId"]
                            if result.get("team")
                            else None
                        )
                        _notify_melody_async(
                            {
                                "catchId": latest_catch_id,
                                "eventId": body.get("eventId"),
                                "user": result.get("displayName") or user,
                                "platform": str(body.get("platform") or "tiktok"),
                                "pokemonId": pokemon_id,
                                "pokemonName": pokemon_name,
                                "bst": bst,
                                "isShiny": bool(body.get("isShiny")),
                                "tier": str(body.get("tier") or "common"),
                                "gift": str(body.get("gift") or "Gift"),
                                "coins": int(body.get("coins") or 1),
                                "isNewDex": bool(result.get("isNewDex")),
                                "isNewShiny": bool(result.get("isNewShiny")),
                                "dexCount": result.get("dexCount"),
                                "dexTotal": result.get("dexTotal"),
                                "teamBst": result.get("teamBst"),
                                "shinyCount": result.get("shinyCount"),
                            }
                        )
                    self._send_json(200, result)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/manual-roll":
                try:
                    user = str(body.get("user") or body.get("username") or "").strip()
                    if not user:
                        self._send_json(400, {"ok": False, "error": "Viewer name is required"})
                        return
                    amount_usd = body.get("amountUsd")
                    if amount_usd is not None and amount_usd != "":
                        amount_usd = float(amount_usd)
                    else:
                        amount_usd = None
                    coins_raw = body.get("coins")
                    coins_val = int(coins_raw) if (coins_raw is not None and str(coins_raw).strip() != "") else None
                    source = str(body.get("source") or "Direct Tip").strip() or "Direct Tip"
                    tier_override = str(body.get("tier") or "").strip() or None
                    force_shiny = bool(body.get("forceShiny"))
                    trigger_alert = body.get("triggerAlert", True) is not False
                    publish_now = bool(body.get("publishNow"))

                    rolled = roll_pokemon_for_donation(
                        amount_usd=amount_usd,
                        coins=coins_val,
                        tier_override=tier_override,
                        force_shiny=force_shiny,
                    )
                    if amount_usd is not None and amount_usd > 0:
                        amt_label = f"${int(amount_usd)}" if float(amount_usd).is_integer() else f"${amount_usd:.2f}"
                        gift_label = f"{source} {amt_label}"
                    else:
                        amt_label = None
                        gift_label = source

                    event_id = f"manual-{uuid.uuid4().hex[:12]}"
                    result = db.record_catch(
                        user=user,
                        platform=source.lower().replace(" ", ""),
                        pokemon_id=rolled["pokemonId"],
                        pokemon_name=rolled["pokemonName"],
                        bst=rolled["bst"],
                        is_shiny=rolled["isShiny"],
                        tier=rolled["tier"],
                        gift=gift_label,
                        coins=rolled["coins"],
                        event_id=event_id,
                    )
                    latest_catch_id = result["team"][0]["catchId"] if result.get("team") else None

                    _notify_melody_async(
                        {
                            "catchId": latest_catch_id,
                            "eventId": event_id,
                            "user": result.get("displayName") or user,
                            "platform": source.lower().replace(" ", ""),
                            "pokemonId": rolled["pokemonId"],
                            "pokemonName": rolled["pokemonName"],
                            "bst": rolled["bst"],
                            "isShiny": rolled["isShiny"],
                            "tier": rolled["tier"],
                            "gift": gift_label,
                            "coins": rolled["coins"],
                            "isNewDex": bool(result.get("isNewDex")),
                            "isNewShiny": bool(result.get("isNewShiny")),
                            "dexCount": result.get("dexCount"),
                            "dexTotal": result.get("dexTotal"),
                            "teamBst": result.get("teamBst"),
                            "shinyCount": result.get("shinyCount"),
                        }
                    )

                    alert_seq = None
                    if trigger_alert:
                        alert_seq = alerts_q.push(
                            {
                                "eventId": event_id,
                                "user": result.get("displayName") or user,
                                "platform": source.lower().replace(" ", ""),
                                "source": source,
                                "amountLabel": amt_label or gift_label,
                                "gift": gift_label,
                                "coins": rolled["coins"],
                                "pokemon": {
                                    "id": rolled["pokemonId"],
                                    "name": rolled["pokemonName"],
                                    "bst": rolled["bst"],
                                },
                                "isShiny": rolled["isShiny"],
                                "tier": rolled["tier"],
                                "summary": {
                                    "ok": True,
                                    "isNewDex": bool(result.get("isNewDex")),
                                    "isNewShiny": bool(result.get("isNewShiny")),
                                    "dexCount": result.get("dexCount"),
                                    "dexTotal": result.get("dexTotal"),
                                    "teamBst": result.get("teamBst"),
                                    "team": result.get("team") or [],
                                },
                            }
                        )

                    pub_res = None
                    if publish_now:
                        pub_res = publish_snapshot_to_git(REPO_ROOT, snapshot_path)

                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "catchId": latest_catch_id,
                            "rolled": rolled,
                            "giftLabel": gift_label,
                            "alertSeq": alert_seq,
                            "published": pub_res,
                            "trainer": result,
                        },
                    )
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/catch/undo":
                try:
                    cid = int(body.get("catchId") or 0)
                    res = db.delete_catch(cid)
                    self._send_json(200 if res.get("ok") else 404, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/catch/shiny":
                try:
                    cid = int(body.get("catchId") or 0)
                    res = db.set_catch_shiny(cid, bool(body.get("isShiny")))
                    self._send_json(200 if res.get("ok") else 404, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/trainers/merge":
                try:
                    src = str(body.get("source") or "").strip()
                    dst = str(body.get("target") or "").strip()
                    if not src or not dst:
                        self._send_json(400, {"ok": False, "error": "Both source and target trainers are required"})
                        return
                    res = db.merge_trainers(src, dst)
                    self._send_json(200 if res.get("ok") else 400, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/trainers/alias":
                try:
                    trainer = str(body.get("trainer") or "").strip()
                    alias = str(body.get("alias") or "").strip()
                    if not trainer or not alias:
                        self._send_json(400, {"ok": False, "error": "Both trainer and alias are required"})
                        return
                    res = db.add_alias(trainer, alias)
                    self._send_json(200 if res.get("ok") else 400, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if route == "/api/publish":
                db.export_snapshot(snapshot_path)
                res = publish_snapshot_to_git(REPO_ROOT, snapshot_path)
                self._send_json(200, {"ok": True, **res})
                return

            self._send_json(404, {"ok": False, "error": "Unknown endpoint"})

    return PokedexRequestHandler


def start_auto_publisher(db: PokedexDB, snapshot_path: Path, interval_minutes: float, stop_evt: threading.Event) -> None:
    if interval_minutes <= 0:
        return

    def _loop() -> None:
        while not stop_evt.wait(interval_minutes * 60.0):
            try:
                db.export_snapshot(snapshot_path)
                res = publish_snapshot_to_git(REPO_ROOT, snapshot_path)
                if res.get("pushed"):
                    print(f"[DEX] Auto-published Pokedex snapshot to GitHub Pages.")
            except Exception as exc:
                print(f"[DEX] Auto-publish warning: {exc}")

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


def main() -> int:
    parser = argparse.ArgumentParser(description="Local SQLite Viewer Pokemon Team & Pokedex server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--web-dir", type=Path, default=DEFAULT_WEB_DIR)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument(
        "--auto-push-minutes",
        type=float,
        default=0.0,
        help="Automatically commit & push pokedex-snapshot.json to GitHub Pages every N minutes (0 = off).",
    )
    parser.add_argument("--export-only", action="store_true", help="Export pokedex-snapshot.json and exit.")
    parser.add_argument("--publish-now", action="store_true", help="Export & git push snapshot and exit.")
    parser.add_argument("--stop", action="store_true", help="Do a final GitHub Pages publish, then stop the running background server.")
    parser.add_argument("--log-file", type=Path, default=None, help="Redirect stdout/stderr to a log file (for pythonw background mode).")
    parser.add_argument("--pid-file", type=Path, default=None, help="Write server PID to this file while running.")
    args = parser.parse_args()

    log_handle = None
    if args.log_file is not None:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        log_handle = open(args.log_file, "a", encoding="utf-8", buffering=1)
        sys.stdout = log_handle
        sys.stderr = log_handle
    elif sys.stdout is None or sys.stderr is None:
        devnull = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = devnull
        if sys.stderr is None:
            sys.stderr = devnull

    db = PokedexDB(args.db, args.snapshot)
    snap = db.export_snapshot(args.snapshot)

    if args.export_only:
        print(f"Exported snapshot ({snap['stats']['trainers']} trainers, {snap['stats']['totalCatches']} catches) -> {args.snapshot}")
        return 0

    if args.publish_now:
        res = publish_snapshot_to_git(REPO_ROOT, args.snapshot)
        print(res.get("reason", res))
        return 0

    if args.stop:
        res = publish_snapshot_to_git(REPO_ROOT, args.snapshot)
        print(f"[DEX] Final publish on stop: {res.get('reason', res)}")
        pid_path = args.pid_file or (REPO_ROOT / "data" / "pokedex_server.pid")
        stopped = False
        if pid_path.is_file():
            try:
                pid_str = pid_path.read_text(encoding="utf-8").strip()
                if pid_str.isdigit() and int(pid_str) != os.getpid():
                    run_kw: Dict[str, Any] = {"capture_output": True, "text": True, "check": False}
                    if _NO_WINDOW:
                        run_kw["creationflags"] = _NO_WINDOW
                    subprocess.run(["taskkill", "/PID", pid_str, "/F"], **run_kw)
                    stopped = True
            except Exception as exc:
                print(f"[DEX] Stop warning: {exc}")
            try:
                pid_path.unlink(missing_ok=True)
            except Exception:
                pass
        print(f"[DEX] Background server stopped={stopped}")
        if log_handle:
            log_handle.close()
        return 0

    if args.pid_file is not None:
        args.pid_file.parent.mkdir(parents=True, exist_ok=True)
        args.pid_file.write_text(str(os.getpid()), encoding="utf-8")

    stop_evt = threading.Event()
    start_auto_publisher(db, args.snapshot, args.auto_push_minutes, stop_evt)

    try:
        server = ThreadingHTTPServer((args.host, args.port), make_handler(db, args.web_dir, args.snapshot))
    except OSError as exc:
        print(f"[DEX] Port {args.port} already in use ({exc}); exiting.")
        if log_handle:
            log_handle.close()
        return 0

    print(f"[DEX] Viewer Pokedex Server running at http://{args.host}:{args.port}/ (pid={os.getpid()})")
    print(f"[DEX] SQLite DB : {args.db} ({snap['stats']['trainers']} trainers, {snap['stats']['totalCatches']} catches)")
    print(f"[DEX] Snapshot  : {args.snapshot}")
    if args.auto_push_minutes > 0:
        print(f"[DEX] Auto-push : every {args.auto_push_minutes:g} min")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[DEX] Shutting down...")
    finally:
        stop_evt.set()
        server.server_close()
        if args.pid_file is not None:
            try:
                args.pid_file.unlink(missing_ok=True)
            except Exception:
                pass
        if log_handle:
            log_handle.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
