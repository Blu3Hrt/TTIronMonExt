#!/usr/bin/env python3
"""Extract Gen 1-3 Pokemon (National Dex #1-#386) with exact BSTs from IronMon Tracker's PokemonData.lua.

Generates:
  - overlay/pokemon-bst.js : window.POKEMON_BST_DATA = [ { id, name, bst }, ... ]
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LUA_DATA = Path(r"D:\Emulation\IronMon\Lua\ironmon_tracker\data\PokemonData.lua")
DEFAULT_OUT = REPO_ROOT / "overlay" / "pokemon-bst.js"


def parse_internal_to_nat(text: str) -> Dict[int, int]:
    m = re.search(r"local\s+idInternalToNat\s*=\s*\{(.*?)\n\}", text, re.S)
    if not m:
        raise RuntimeError("Could not find idInternalToNat table in PokemonData.lua")
    mapping: Dict[int, int] = {}
    for k, v in re.findall(r"\[(\d+)\]\s*=\s*(\d+)", m.group(1)):
        mapping[int(k)] = int(v)
    return mapping


def parse_pokemon_table(text: str) -> List[dict]:
    id_map = parse_internal_to_nat(text)

    start = text.find("PokemonData.Pokemon = {")
    if start < 0:
        raise RuntimeError("Could not find PokemonData.Pokemon table")
    sub = text[start:]

    # Match each top-level entry block inside PokemonData.Pokemon = { ... }
    # Entries appear in 1-based internal index order (1..411).
    entry_re = re.compile(
        r"^\t\{\s*\r?\n(.*?)^\t\},?",
        re.M | re.S,
    )
    name_re = re.compile(r'name\s*=\s*"([^"]+)"')
    bst_re = re.compile(r"\bbst\s*=\s*(\d+)")

    mons: List[dict] = []
    seen_nat = set()
    internal_idx = 0
    for m in entry_re.finditer(sub):
        internal_idx += 1
        block = m.group(1)
        nm = name_re.search(block)
        bm = bst_re.search(block)
        if not nm or not bm:
            continue
        name = nm.group(1).strip()
        bst = int(bm.group(1))
        # Skip Gen 3 placeholder "?" entries (internal 252..276) or zero-BST dummies
        if not name or name == "?" or name.lower() == "none" or bst <= 0:
            continue
        nat_id = id_map.get(internal_idx, internal_idx)
        if nat_id < 1 or nat_id > 386 or nat_id in seen_nat:
            continue
        seen_nat.add(nat_id)
        mons.append({"id": nat_id, "name": name, "bst": bst})
        if internal_idx >= 415:
            break

    mons.sort(key=lambda x: x["id"])
    return mons


def main() -> int:
    text = DEFAULT_LUA_DATA.read_text(encoding="utf-8", errors="replace")
    mons = parse_pokemon_table(text)
    if len(mons) != 386:
        raise RuntimeError(f"Expected 386 Gen 1-3 Pokemon, parsed {len(mons)}")

    DEFAULT_OUT.parent.mkdir(parents=True, exist_ok=True)
    # Compact 1-line-per-Pokemon JS for readability and small size
    lines = [
        "// Auto-generated from IronMon Tracker PokemonData.lua (Gen 1-3, #1-#386).",
        "window.POKEMON_BST_DATA = [",
    ]
    for i, m in enumerate(mons):
        comma = "," if i < len(mons) - 1 else ""
        lines.append(f"  {json.dumps(m, ensure_ascii=False)}{comma}")
    lines.append("];\n")

    tmp = DEFAULT_OUT.with_suffix(".js.tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    tmp.replace(DEFAULT_OUT)

    tiers = [
        ("Common    (180-310)", 180, 310),
        ("Uncommon  (311-425)", 311, 425),
        ("Rare      (426-525)", 426, 525),
        ("Epic      (526-599)", 526, 599),
        ("Legendary (600-720)", 600, 720),
    ]
    print(f"Wrote {len(mons)} Pokemon -> {DEFAULT_OUT}")
    for label, lo, hi in tiers:
        pool = [p for p in mons if lo <= p["bst"] <= hi]
        sample = ", ".join(f"{p['name']}({p['bst']})" for p in pool[:5])
        print(f"  {label}: {len(pool):3d} mons | e.g. {sample}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
