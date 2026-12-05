#!/usr/bin/env python3
"""
Syncs latest live-patch Valorant assets directly from valorant-api.com:
  1. Competitive 5v5 maps:
       - maps/<slug>.png             (1024x1024 official unrotated displayIcon)
       - map_backgrounds/<slug>.jpg  (1280x720 crisp official splash art)
       - scanner/data/maps_meta.json (callout coords + latest major rework dates)
       - maps_meta.js                (frontend map metadata for cards & pickers)
  2. Uniform official lineup-capable agent portraits:
       - agents/<slug>.png           (256x256 uniform official displayIcon)
       - agents_meta.js              (frontend agent metadata grouped by role)
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, List

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MAPS_DIR = ROOT / "maps"
BG_DIR = ROOT / "map_backgrounds"
AGENTS_DIR = ROOT / "agents"
META_JSON = ROOT / "scanner" / "data" / "maps_meta.json"
MAPS_JS = ROOT / "maps_meta.js"
AGENTS_JS = ROOT / "agents_meta.js"

EXCLUDED_MAPS = {"the range", "district", "kasbah", "drift", "piazza", "glitch", "skirmish"}

# Latest major map geometry/rework dates (YYYYMMDD) used by the AI freshness gate
# so pre-rework lineups (e.g. old Breeze halls/mid, old Sunset B main, old Pearl B) are skipped.
MAP_REWORK_DATES: Dict[str, str] = {
    "ascent": "20230101",
    "bind": "20230425",
    "breeze": "20240430",
    "fracture": "20230101",
    "haven": "20240611",
    "icebox": "20240109",
    "lotus": "20240109",
    "pearl": "20241015",
    "split": "20230110",
    "sunset": "20240924",
    "abyss": "20240611",
    "corrode": "20250625",
    "summit": "20250101",
}

# Agents with real projectile / utility lineups (ordered by lineup popularity, Sova first)
LINEUP_AGENTS_ORDER = [
    "sova",
    "viper",
    "brimstone",
    "kayo",
    "fade",
    "killjoy",
    "gekko",
    "cypher",
    "deadlock",
    "vyse",
    "tejo",
    "sage",
    "phoenix",
    "breach",
]


def download_bytes(url: str) -> bytes:
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.content


def sync_maps() -> None:
    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    BG_DIR.mkdir(parents=True, exist_ok=True)
    META_JSON.parent.mkdir(parents=True, exist_ok=True)

    resp = requests.get("https://valorant-api.com/v1/maps", timeout=25)
    resp.raise_for_status()
    raw_maps = resp.json().get("data", [])

    meta_maps: Dict[str, Any] = {}
    frontend_maps: List[Dict[str, Any]] = []

    for m in raw_maps:
        name = (m.get("displayName") or "").strip()
        slug = name.lower().replace(" ", "_")
        if not name or slug in EXCLUDED_MAPS:
            continue
        xm = float(m.get("xMultiplier") or 0.0)
        ym = float(m.get("yMultiplier") or 0.0)
        xs = float(m.get("xScalarToAdd") or 0.0)
        ys = float(m.get("yScalarToAdd") or 0.0)
        icon_url = m.get("displayIcon")
        callouts_raw = m.get("callouts") or []
        if xm == 0.0 or ym == 0.0 or not icon_url or not callouts_raw:
            continue

        # Always refresh official displayIcon for latest Riot map rework geometry
        icon_path = MAPS_DIR / f"{slug}.png"
        im = Image.open(io.BytesIO(download_bytes(icon_url))).convert("RGBA")
        im.save(icon_path, format="PNG", optimize=True)

        # Always refresh official high-res splash art for uniform card aesthetics
        bg_path = BG_DIR / f"{slug}.jpg"
        splash_url = m.get("splash") or m.get("stylizedBackgroundImage")
        if splash_url:
            im_bg = Image.open(io.BytesIO(download_bytes(splash_url))).convert("RGB")
            im_bg.thumbnail((1280, 720), Image.Resampling.LANCZOS)
            im_bg.save(bg_path, format="JPEG", quality=84, optimize=True)

        w, h = im.size
        pix = im.load()
        callouts = []
        for c in callouts_raw:
            loc = c.get("location") or {}
            u = float(loc.get("y", 0.0)) * xm + xs
            v = float(loc.get("x", 0.0)) * ym + ys
            x_pct = round(max(1.0, min(99.0, u * 100.0)), 2)
            y_pct = round(max(1.0, min(99.0, v * 100.0)), 2)
            px = min(w - 1, max(0, int(u * w)))
            py = min(h - 1, max(0, int(v * h)))
            super_reg = (c.get("superRegionName") or "").strip()
            reg = (c.get("regionName") or "").strip()
            label = f"{super_reg} {reg}".strip() if super_reg and super_reg.lower() not in reg.lower() else reg
            callouts.append(
                {
                    "label": label,
                    "super_region": super_reg,
                    "region": reg,
                    "x": x_pct,
                    "y": y_pct,
                    "on_playable": pix[px, py][3] >= 100,
                }
            )

        rework_date = MAP_REWORK_DATES.get(slug, "20240101")
        meta_maps[slug] = {
            "slug": slug,
            "name": name,
            "uuid": m.get("uuid"),
            "sites": m.get("tacticalDescription") or "A/B Sites",
            "coordinates": m.get("coordinates") or "",
            "minimap": f"maps/{slug}.png",
            "background": f"map_backgrounds/{slug}.jpg",
            "rework_date": rework_date,
            "width": w,
            "height": h,
            "xMultiplier": xm,
            "yMultiplier": ym,
            "xScalarToAdd": xs,
            "yScalarToAdd": ys,
            "callouts": sorted(callouts, key=lambda item: item["label"]),
        }
        frontend_maps.append(
            {
                "slug": slug,
                "name": name,
                "sites": m.get("tacticalDescription") or "A/B Sites",
                "rework_date": rework_date,
                "minimap": f"maps/{slug}.png",
                "background": f"map_backgrounds/{slug}.jpg",
            }
        )
        print(f"  [MAP] {slug:10s} ({w}x{h}, {len(callouts)} callouts, rework>={rework_date})")

    ordered_meta = {k: meta_maps[k] for k in sorted(meta_maps.keys())}
    META_JSON.write_text(json.dumps(ordered_meta, indent=2), encoding="utf-8")

    # Sort frontend maps with Ascent first, then alphabetical
    frontend_maps.sort(key=lambda x: (0 if x["slug"] == "ascent" else 1, x["name"]))
    MAPS_JS.write_text(
        "// Auto-synced official Valorant competitive maps (valorant-api.com)\n"
        f"window.VALO_MAPS = {json.dumps(frontend_maps, indent=2)};\n",
        encoding="utf-8",
    )
    print(f"Synced {len(ordered_meta)} official maps.")


def sync_agents() -> None:
    AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    resp = requests.get("https://valorant-api.com/v1/agents?isPlayableCharacter=true", timeout=25)
    resp.raise_for_status()
    raw_agents = resp.json().get("data", [])

    by_slug: Dict[str, Dict[str, Any]] = {}
    for a in raw_agents:
        name = (a.get("displayName") or "").strip()
        slug = name.lower().replace("/", "").replace(" ", "")
        if slug not in LINEUP_AGENTS_ORDER:
            continue
        icon_url = a.get("displayIcon")
        if not icon_url:
            continue
        out_png = AGENTS_DIR / f"{slug}.png"
        im = Image.open(io.BytesIO(download_bytes(icon_url))).convert("RGBA")
        im.thumbnail((256, 256), Image.Resampling.LANCZOS)
        im.save(out_png, format="PNG", optimize=True)

        role = (a.get("role") or {}).get("displayName") or "Initiator"
        by_slug[slug] = {
            "slug": slug,
            "name": name,
            "role": role,
            "icon": f"agents/{slug}.png",
        }
        print(f"  [AGENT] {slug:10s} ({name} · {role})")

    ordered = [by_slug[s] for s in LINEUP_AGENTS_ORDER if s in by_slug]
    # Remove any legacy/non-canonical PNGs (like miks.png / veto.png if not official)
    keep_files = {f"{item['slug']}.png" for item in ordered}
    for p in AGENTS_DIR.glob("*.png"):
        if p.name not in keep_files:
            p.unlink(missing_ok=True)

    AGENTS_JS.write_text(
        "// Auto-synced official Valorant lineup agents (valorant-api.com)\n"
        f"window.VALO_AGENTS = {json.dumps(ordered, indent=2)};\n",
        encoding="utf-8",
    )
    print(f"Synced {len(ordered)} official agents.")


if __name__ == "__main__":
    sync_maps()
    sync_agents()
