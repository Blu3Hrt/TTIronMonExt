#!/usr/bin/env python3
"""Sync the OBS TikTok Gift Menu overlay with local gift icons and IronMon Settings.ini.

Generates:
  - overlay/gift-index.js  : lookup map from normalized gift name -> filename in TTGifts/gifts/
  - overlay/menu-data.js   : active gift menu config (synced from Settings.ini + optional overrides)

Both files use plain global JS assignments (window.TIKTOK_GIFT_INDEX / window.TIKTOK_GIFT_MENU)
so the HTML overlay works directly in OBS Browser Source over file:/// with zero web server
and hot-reloads cleanly before every animation cycle.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GIFTS_DIR = REPO_ROOT / "TTGifts" / "gifts"
DEFAULT_SETTINGS_INI = Path(r"D:\Emulation\IronMon\Lua\Settings.ini")
DEFAULT_OVERLAY_DIR = REPO_ROOT / "overlay"
DEFAULT_OVERRIDES = DEFAULT_OVERLAY_DIR / "menu-overrides.json"

# Friendly reward metadata keyed by IronMon EventHandler reward key.
REWARD_CATALOG: Dict[str, Dict[str, str]] = {
    "CR_PickBallOnce": {
        "title": "Pick Starter Ball",
        "tag": "1 Run",
        "description": "Choose my starter ball for the next run",
        "accent": "cyan",
    },
    "CR_PickBallUntilOut": {
        "title": "Pick Starter Ball",
        "tag": "Until Lab Exit",
        "description": "Control my starter ball until we escape the lab!",
        "accent": "gold",
    },
    "CR_ChangeFavorite": {
        "title": "Change Favorite Pokémon",
        "tag": "Random Slot",
        "description": "Swap a Favorite Pokémon on screen",
        "accent": "pink",
    },
    "CR_ChangeFavoriteOne": {
        "title": "Favorite Pokémon #1",
        "tag": "Slot #1",
        "description": "Set Favorite Pokémon #1 on screen",
        "accent": "pink",
    },
    "CR_ChangeFavoriteTwo": {
        "title": "Favorite Pokémon #2",
        "tag": "Slot #2",
        "description": "Set Favorite Pokémon #2 on screen",
        "accent": "pink",
    },
    "CR_ChangeFavoriteThree": {
        "title": "Favorite Pokémon #3",
        "tag": "Slot #3",
        "description": "Set Favorite Pokémon #3 on screen",
        "accent": "pink",
    },
    "CR_ChangeTheme": {
        "title": "Change Tracker Theme",
        "tag": "Instant",
        "description": "Switch the tracker color theme",
        "accent": "cyan",
    },
    "CR_ChangeLanguage": {
        "title": "Change Language",
        "tag": "Instant",
        "description": "Switch the tracker display language",
        "accent": "cyan",
    },
    "CR_PokemonCryAlert": {
        "title": "Pokémon Cry Alert",
        "tag": "BST Scaled",
        "description": "Spawns a random Pokémon & cry scaled to your gift!",
        "accent": "cyan",
        "customIcon": "pokecry",
    },
}

DEFAULT_MAPPING_FALLBACK = (
    "Money Gun:CR_ChangeFavorite,"
    "Game Controller:CR_PickBallOnce,"
    "Boxing Gloves:CR_PickBallUntilOut"
)


def normalize_name(name: str) -> str:
    """Lowercase, normalize underscores/punctuation to single spaces."""
    s = re.sub(r"[_\-]+", " ", name.strip().lower())
    s = re.sub(r"[^a-z0-9\s]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def build_gift_index(gifts_dir: Path) -> Tuple[Dict[str, str], int]:
    """Scan TTGifts/gifts/*.webp and return normalized_name -> filename.

    Files are sorted ascending by filename (e.g., 0134_Boxing_Gloves.webp before
    0135_Boxing_Gloves.webp), so later/newer 3D-style icons naturally win ties.
    """
    index: Dict[str, str] = {}
    if not gifts_dir.is_dir():
        return index, 0

    files = sorted(
        (p for p in gifts_dir.iterdir() if p.is_file() and p.suffix.lower() in {".webp", ".png", ".gif", ".jpg"}),
        key=lambda p: p.name.lower(),
    )
    for p in files:
        stem = p.stem
        # Strip leading numeric prefix like "0956_"
        clean_stem = re.sub(r"^\d+_", "", stem)
        key = normalize_name(clean_stem)
        if key:
            index[key] = p.name
    return index, len(files)


def parse_settings_ini(ini_path: Path) -> Tuple[List[Tuple[str, str]], int]:
    """Read TikTokConnect_GiftMapping and TikTokConnect_PendingTimeout from Settings.ini."""
    mapping_raw = DEFAULT_MAPPING_FALLBACK
    timeout_sec = 90

    if ini_path.is_file():
        in_ext = False
        for line in ini_path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(";") or stripped.startswith("#"):
                continue
            if stripped.startswith("[") and stripped.endswith("]"):
                in_ext = stripped.lower() == "[extconfig]"
                continue
            if not in_ext or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k == "TikTokConnect_GiftMapping" and v:
                mapping_raw = v
            elif k == "TikTokConnect_PendingTimeout":
                try:
                    timeout_sec = int(float(v))
                except ValueError:
                    pass

    pairs: List[Tuple[str, str]] = []
    for entry in mapping_raw.split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        gift, reward = entry.split(":", 1)
        gift, reward = gift.strip(), reward.strip()
        if gift and reward:
            pairs.append((gift, reward))
    return pairs, timeout_sec


def load_overrides(path: Path) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def build_menu_payload(
    mappings: List[Tuple[str, str]],
    timeout_sec: int,
    overrides: dict,
    show_seconds: float,
    wait_seconds: float,
) -> dict:
    item_overrides: Dict[str, dict] = {
        normalize_name(k): v
        for k, v in (overrides.get("gifts") or {}).items()
        if isinstance(v, dict)
    }

    items = []
    for gift_name, reward_key in mappings:
        meta = REWARD_CATALOG.get(
            reward_key,
            {
                "title": reward_key.replace("CR_", "").replace("_", " "),
                "tag": "Reward",
                "description": "Triggers an IronMon Tracker reward",
                "command": "",
                "accent": "cyan",
            },
        )
        ov = item_overrides.get(normalize_name(gift_name), {})
        item = {
            "gift": gift_name,
            "rewardKey": reward_key,
            "title": ov.get("title", meta["title"]),
            "tag": ov.get("tag", meta["tag"]),
            "description": ov.get("description", meta["description"]),
            "accent": ov.get("accent", meta["accent"]),
        }
        if ov.get("image"):
            item["image"] = ov["image"]
        if ov.get("coins") is not None:
            item["coins"] = ov["coins"]
        items.append(item)

    # Append the universal Gift / Ko-fi BST-scaled Pokemon Cry Alert card unless disabled in overrides
    if overrides.get("includeCryAlert", True):
        cry_ov = item_overrides.get("any gift kofi", {}) or item_overrides.get("pokemon cry alert", {})
        cry_meta = REWARD_CATALOG["CR_PokemonCryAlert"]
        cry_item = {
            "gift": cry_ov.get("gift", "Any Gift / Bits / Ko-fi"),
            "rewardKey": "CR_PokemonCryAlert",
            "title": cry_ov.get("title", cry_meta["title"]),
            "tag": cry_ov.get("tag", cry_meta["tag"]),
            "description": cry_ov.get("description", cry_meta["description"]),
            "accent": cry_ov.get("accent", cry_meta["accent"]),
            "customIcon": cry_ov.get("customIcon", cry_meta["customIcon"]),
        }
        if cry_ov.get("image"):
            cry_item["image"] = cry_ov["image"]
        items.append(cry_item)

    timing = dict(overrides.get("timing") or {})
    timing.setdefault("showSeconds", show_seconds)
    timing.setdefault("waitSeconds", wait_seconds)
    timing.setdefault("staggerMs", 140)

    return {
        "title": overrides.get("title", "TikTok Gift Rewards"),
        "imageBase": overrides.get("imageBase", "../TTGifts/gifts/"),
        "timing": timing,
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": items,
    }


def write_js_global(path: Path, var_name: str, payload: object, header: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = f"// {header}\nwindow.{var_name} = {json.dumps(payload, indent=2, ensure_ascii=False)};\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync OBS TikTok Gift Menu overlay data and icon index.")
    parser.add_argument("--gifts-dir", type=Path, default=DEFAULT_GIFTS_DIR)
    parser.add_argument("--settings-ini", type=Path, default=DEFAULT_SETTINGS_INI)
    parser.add_argument("--overlay-dir", type=Path, default=DEFAULT_OVERLAY_DIR)
    parser.add_argument("--show", type=float, default=15.0, help="Seconds to display the menu (default: 15)")
    parser.add_argument("--wait", type=float, default=45.0, help="Seconds to wait hidden between cycles (default: 45)")
    args = parser.parse_args()

    gift_index, file_count = build_gift_index(args.gifts_dir)
    index_path = args.overlay_dir / "gift-index.js"
    write_js_global(
        index_path,
        "TIKTOK_GIFT_INDEX",
        gift_index,
        f"Auto-generated by tools/sync_overlay.py from {args.gifts_dir} ({file_count} files -> {len(gift_index)} unique names).",
    )

    mappings, timeout_sec = parse_settings_ini(args.settings_ini)
    overrides = load_overrides(args.overlay_dir / "menu-overrides.json")
    menu_payload = build_menu_payload(mappings, timeout_sec, overrides, args.show, args.wait)

    menu_path = args.overlay_dir / "menu-data.js"
    write_js_global(
        menu_path,
        "TIKTOK_GIFT_MENU",
        menu_payload,
        "Synced from Settings.ini (and auto-updated by TikTokConnect.lua when mappings change).",
    )

    print(f"Indexed {file_count} gift images ({len(gift_index)} unique names) -> {index_path}")
    print(f"Synced {len(menu_payload['items'])} mapped gifts -> {menu_path}")
    for item in menu_payload["items"]:
        img = item.get("image") or gift_index.get(normalize_name(item["gift"]), "<fallback>")
        print(f"  - {item['gift']} -> {item['title']} ({item['rewardKey']}) [icon: {img}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
