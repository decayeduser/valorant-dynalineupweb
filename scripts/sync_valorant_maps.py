#!/usr/bin/env python3
"""
Syncs official competitive Valorant map minimaps (maps/<slug>.png),
missing splash backgrounds (map_backgrounds/<slug>.jpg), and calibrated
callout coordinate metadata (scanner/data/maps_meta.json) from valorant-api.com.

All minimaps are stored in canonical unrotated Riot displayIcon space (1024x1024)
matching sladee7766/PL's percentage coordinate system:
    x_pct = (loc.y * xMultiplier + xScalarToAdd) * 100
    y_pct = (loc.x * yMultiplier + yScalarToAdd) * 100
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
MAPS_DIR = ROOT / "maps"
BG_DIR = ROOT / "map_backgrounds"
META_OUT = ROOT / "scanner" / "data" / "maps_meta.json"
CACHE_JSON = Path(
    "/home/dull/.gemini/antigravity/brain/0b9c3b83-51aa-4963-afe3-cb3d01a02ac2/scratch/vapi_maps.json"
)

# Canonical 5v5 competitive/standard maps (exclude TDM / Range maps)
EXCLUDED_SLUGS = {"the range", "district", "kasbah", "drift", "piazza", "glitch"}


def fetch_maps_payload() -> List[Dict[str, Any]]:
    if CACHE_JSON.exists():
        data = json.loads(CACHE_JSON.read_text(encoding="utf-8"))
        return data.get("data", [])
    resp = requests.get("https://valorant-api.com/v1/maps", timeout=20)
    resp.raise_for_status()
    return resp.json().get("data", [])


def download_bytes(url: str) -> bytes:
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.content


def main() -> None:
    MAPS_DIR.mkdir(parents=True, exist_ok=True)
    BG_DIR.mkdir(parents=True, exist_ok=True)
    META_OUT.parent.mkdir(parents=True, exist_ok=True)

    refresh_icons = "--refresh-icons" in sys.argv
    raw_maps = fetch_maps_payload()

    meta_maps: Dict[str, Any] = {}
    for m in raw_maps:
        name = (m.get("displayName") or "").strip()
        slug = name.lower().replace(" ", "_")
        if not name or slug in EXCLUDED_SLUGS:
            continue
        xm = float(m.get("xMultiplier") or 0.0)
        ym = float(m.get("yMultiplier") or 0.0)
        xs = float(m.get("xScalarToAdd") or 0.0)
        ys = float(m.get("yScalarToAdd") or 0.0)
        icon_url = m.get("displayIcon")
        callouts_raw = m.get("callouts") or []
        if xm == 0.0 or ym == 0.0 or not icon_url or not callouts_raw:
            continue

        icon_path = MAPS_DIR / f"{slug}.png"
        if refresh_icons or not icon_path.exists():
            print(f"Downloading minimap: {slug} -> {icon_path.name}")
            raw_png = download_bytes(icon_url)
            im = Image.open(io.BytesIO(raw_png)).convert("RGBA")
            im.save(icon_path, format="PNG", optimize=True)

        bg_path = BG_DIR / f"{slug}.jpg"
        splash_url = m.get("splash") or m.get("stylizedBackgroundImage")
        if not bg_path.exists() and splash_url:
            print(f"Downloading splash:  {slug} -> {bg_path.name}")
            raw_bg = download_bytes(splash_url)
            im_bg = Image.open(io.BytesIO(raw_bg)).convert("RGB")
            im_bg.thumbnail((1280, 720), Image.Resampling.LANCZOS)
            im_bg.save(bg_path, format="JPEG", quality=82, optimize=True)

        # Compute exact % coordinates in unrotated Riot displayIcon space
        im_check = Image.open(icon_path).convert("RGBA")
        w, h = im_check.size
        pix = im_check.load()

        callouts = []
        hits = 0
        for c in callouts_raw:
            loc = c.get("location") or {}
            u = float(loc.get("y", 0.0)) * xm + xs
            v = float(loc.get("x", 0.0)) * ym + ys
            x_pct = round(max(1.0, min(99.0, u * 100.0)), 2)
            y_pct = round(max(1.0, min(99.0, v * 100.0)), 2)
            px = min(w - 1, max(0, int(u * w)))
            py = min(h - 1, max(0, int(v * h)))
            on_playable = pix[px, py][3] >= 100
            if on_playable:
                hits += 1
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
                    "on_playable": on_playable,
                }
            )

        print(f"  {slug:10s}: {w}x{h}, {len(callouts)} callouts ({hits}/{len(callouts)} on playable mask)")
        meta_maps[slug] = {
            "slug": slug,
            "name": name,
            "uuid": m.get("uuid"),
            "sites": m.get("tacticalDescription") or "A/B Sites",
            "minimap": f"maps/{slug}.png",
            "background": f"map_backgrounds/{slug}.jpg",
            "width": w,
            "height": h,
            "xMultiplier": xm,
            "yMultiplier": ym,
            "xScalarToAdd": xs,
            "yScalarToAdd": ys,
            "callouts": sorted(callouts, key=lambda item: item["label"]),
        }

    ordered = {k: meta_maps[k] for k in sorted(meta_maps.keys())}
    META_OUT.write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    print(f"Wrote {len(ordered)} maps to {META_OUT}")


if __name__ == "__main__":
    main()
