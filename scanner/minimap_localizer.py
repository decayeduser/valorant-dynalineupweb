"""
Hybrid Minimap Coordinate Localizer:
  1. Loads calibrated Riot valorant-api.com map metadata (scanner/data/maps_meta.json).
  2. Renders clean 1024x1024 annotated reference maps with a 0..100 coordinate grid
     and official callout pins for Gemini Pass 2 localization.
  3. Runs OpenCV multi-scale / multi-rotation edge matching against the top-left
     in-game minimap crop to snap player shooting position (origin) & Recon Bolt
     landing icon (target) directly into exact [x%, y%] on maps/<slug>.png.
  4. Provides fuzzy callout lookup + nearest-playable-pixel sanity snapping.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

try:
    import cv2
    import numpy as np

    HAS_CV2 = True
except ImportError:  # pragma: no cover - allows light local runs without opencv
    cv2 = None  # type: ignore
    np = None  # type: ignore
    HAS_CV2 = False


@dataclass
class CvMatchResult:
    origin_xy: Optional[Tuple[float, float]] = None
    origin_score: float = 0.0
    target_xy: Optional[Tuple[float, float]] = None
    target_score: float = 0.0
    mode: str = "none"  # "fixed" | "rotate" | "none"
    rotation_deg: float = 0.0


class MapRegistry:
    """Holds canonical Valorant map metadata, playable masks, and OpenCV edge templates."""

    def __init__(self, maps_dir: Path, meta_path: Path, annotated_dir: Path) -> None:
        self.maps_dir = maps_dir
        self.meta_path = meta_path
        self.annotated_dir = annotated_dir
        self.maps: Dict[str, Dict[str, Any]] = {}
        self._edge_cache: Dict[str, Any] = {}
        self._alpha_cache: Dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        if self.meta_path.exists():
            self.maps = json.loads(self.meta_path.read_text(encoding="utf-8"))
        else:
            self.maps = {}
        self._edge_cache.clear()
        self._alpha_cache.clear()

    def valid_slugs(self) -> List[str]:
        return sorted(self.maps.keys())

    def normalize_map_slug(self, raw: Optional[str]) -> Optional[str]:
        if not raw:
            return None
        key = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if key in self.maps:
            return key
        for slug, info in self.maps.items():
            if slug in key or info["name"].lower() in key:
                return slug
        return None

    def get_alpha_mask(self, slug: str, size: int = 512):
        cache_key = f"{slug}:{size}"
        if cache_key in self._alpha_cache:
            return self._alpha_cache[cache_key]
        path = self.maps_dir / f"{slug}.png"
        if not path.exists():
            return None
        with Image.open(path) as im:
            alpha = im.convert("RGBA").split()[3].resize((size, size), Image.Resampling.BILINEAR)
            if HAS_CV2:
                arr = (np.array(alpha) >= 96).astype(np.uint8) * 255
                self._alpha_cache[cache_key] = arr
                return arr
            self._alpha_cache[cache_key] = alpha
            return alpha

    def get_edge_map(self, slug: str, size: int = 512):
        if not HAS_CV2:
            return None
        cache_key = f"{slug}:{size}"
        if cache_key in self._edge_cache:
            return self._edge_cache[cache_key]
        mask = self.get_alpha_mask(slug, size=size)
        if mask is None:
            return None
        edges = cv2.Canny(mask, 80, 180)
        # Slightly blur edges so small resolution/aspect differences match smoothly
        blurred = cv2.GaussianBlur(edges.astype(np.float32), (5, 5), 1.1)
        m = float(blurred.max())
        if m > 1e-6:
            blurred /= m
        self._edge_cache[cache_key] = blurred
        return blurred

    def snap_to_playable(
        self, slug: str, x_pct: float, y_pct: float, max_radius_pct: float = 4.5
    ) -> Tuple[float, float]:
        """Nudges coordinates slightly onto the nearest opaque floor pixel if sitting just off a wall."""
        cx = max(2.0, min(98.0, float(x_pct)))
        cy = max(2.0, min(98.0, float(y_pct)))
        size = 256
        mask = self.get_alpha_mask(slug, size=size)
        if mask is None:
            return (round(cx, 2), round(cy, 2))
        px = min(size - 1, max(0, int(cx / 100.0 * size)))
        py = min(size - 1, max(0, int(cy / 100.0 * size)))

        def is_on(ix: int, iy: int) -> bool:
            if HAS_CV2:
                return bool(mask[iy, ix] > 0)
            return bool(mask.getpixel((ix, iy)) >= 96)

        if is_on(px, py):
            return (round(cx, 2), round(cy, 2))

        max_r = max(1, int(max_radius_pct / 100.0 * size))
        best: Optional[Tuple[int, int]] = None
        best_d2 = max_r * max_r + 1
        for dy in range(-max_r, max_r + 1):
            ny = py + dy
            if not (0 <= ny < size):
                continue
            for dx in range(-max_r, max_r + 1):
                nx = px + dx
                if not (0 <= nx < size):
                    continue
                d2 = dx * dx + dy * dy
                if d2 < best_d2 and is_on(nx, ny):
                    best_d2 = d2
                    best = (nx, ny)
        if best is not None:
            return (round(best[0] / size * 100.0, 2), round(best[1] / size * 100.0, 2))
        return (round(cx, 2), round(cy, 2))

    def lookup_callout_xy(self, slug: str, text: str) -> Optional[Tuple[float, float]]:
        """Fuzzy-matches a callout phrase (e.g. 'A Site Gen', 'B Main') to official [x%, y%]."""
        info = self.maps.get(slug)
        if not info or not text:
            return None
        query = text.strip().lower()
        # Strip common descriptive words that aren't official region names
        for noise in ("corner", "default", "plant", "wall", "boxes", "box", "back", "front", "god", "recon", "gen", "generator", "dice", "heaven"):
            if noise == "heaven" and "heaven" in query:
                query = query.replace("heaven", "rafters")
        best_score = 0.0
        best_xy: Optional[Tuple[float, float]] = None
        for c in info.get("callouts", []):
            label = c["label"].lower()
            region = c["region"].lower()
            super_reg = c["super_region"].lower()
            if label == query or (region and region == query):
                return self.snap_to_playable(slug, c["x"], c["y"], max_radius_pct=6.0)
            score = max(
                SequenceMatcher(None, query, label).ratio(),
                SequenceMatcher(None, query, region).ratio() * 0.9,
            )
            # Strong bonus if the super-region site letter ('a', 'b', 'c', 'mid') aligns
            tokens = set(query.split())
            if super_reg and super_reg.lower() in tokens:
                score += 0.25
            if region and region in query:
                score += 0.30
            if score > best_score:
                best_score = score
                best_xy = (float(c["x"]), float(c["y"]))
        if best_xy and best_score >= 0.42:
            return self.snap_to_playable(slug, best_xy[0], best_xy[1], max_radius_pct=6.5)
        return None

    def callout_prompt_table(self, slug: str) -> str:
        """Compact official callout table injected into Gemini prompts."""
        info = self.maps.get(slug)
        if not info:
            return ""
        rows = [
            f"- {c['label']}: ({c['x']:.1f}, {c['y']:.1f})"
            for c in info.get("callouts", [])
        ]
        return "\n".join(rows)

    def get_annotated_map_image(self, slug: str) -> Optional[Path]:
        """
        Generates & caches a 1024x1024 annotated reference PNG with:
          - Dark background for high contrast
          - Official minimap PNG
          - 0..100 coordinate grid every 10% (labeled along all edges)
          - Official callout gold dots & readable labels
        """
        src = self.maps_dir / f"{slug}.png"
        if not src.exists():
            return None
        self.annotated_dir.mkdir(parents=True, exist_ok=True)
        out = self.annotated_dir / f"{slug}_grid.png"
        if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
            return out

        size = 1024
        canvas = Image.new("RGBA", (size, size), (14, 15, 19, 255))
        with Image.open(src) as raw:
            minimap = raw.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            canvas.alpha_composite(minimap)

        overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # 5% minor grid + 10% major labeled grid
        for pct in range(5, 100, 5):
            pos = int(pct / 100.0 * size)
            is_major = pct % 10 == 0
            color = (212, 175, 55, 115) if is_major else (212, 175, 55, 38)
            draw.line([(pos, 0), (pos, size)], fill=color, width=1)
            draw.line([(0, pos), (size, pos)], fill=color, width=1)
            if is_major:
                # Top & bottom X labels
                draw.rectangle([pos - 12, 2, pos + 12, 16], fill=(0, 0, 0, 200))
                draw.text((pos - 9, 4), f"{pct}", fill=(255, 224, 102, 255))
                draw.rectangle([pos - 12, size - 16, pos + 12, size - 2], fill=(0, 0, 0, 200))
                draw.text((pos - 9, size - 14), f"{pct}", fill=(255, 224, 102, 255))
                # Left & right Y labels
                draw.rectangle([2, pos - 7, 24, pos + 7], fill=(0, 0, 0, 200))
                draw.text((5, pos - 5), f"{pct}", fill=(255, 224, 102, 255))
                draw.rectangle([size - 24, pos - 7, size - 2, pos + 7], fill=(0, 0, 0, 200))
                draw.text((size - 21, pos - 5), f"{pct}", fill=(255, 224, 102, 255))

        # Axis legend corner
        draw.rectangle([4, 20, 168, 38], fill=(0, 0, 0, 215))
        draw.text((8, 24), f"{slug.upper()}  X=left->right  Y=top->bot", fill=(255, 255, 255, 255))

        # Plot official callout pins
        info = self.maps.get(slug, {})
        for c in info.get("callouts", []):
            sx, sy = self.snap_to_playable(slug, c["x"], c["y"], max_radius_pct=4.5)
            px = int(sx / 100.0 * size)
            py = int(sy / 100.0 * size)
            draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(255, 70, 85, 240), outline=(255, 255, 255, 255))
            tag = c["label"]
            tw = len(tag) * 6 + 6
            tx = min(size - tw - 26, max(26, px + 6))
            ty = min(size - 32, max(20, py - 7))
            draw.rectangle([tx, ty, tx + tw, ty + 13], fill=(8, 10, 14, 195))
            draw.text((tx + 3, ty + 2), tag, fill=(130, 235, 255, 255))

        canvas.alpha_composite(overlay)
        canvas.convert("RGB").save(out, format="PNG", optimize=True)
        return out


def _detect_minimap_box(bgr_crop):
    """Finds the active square-ish minimap sub-region inside the top-left screenshot crop."""
    h, w = bgr_crop.shape[:2]
    # Remove very top 2% / left 1% HUD margin & keep square region where Valorant draws minimap
    side = min(w, h)
    # Valorant's default minimap box covers ~18-24% width / ~32-40% height, anchored near top-left
    x0 = int(w * 0.03)
    y0 = int(h * 0.05)
    x1 = min(w - 2, x0 + int(side * 0.88))
    y1 = min(h - 2, y0 + int(side * 0.88))
    if x1 - x0 < 64 or y1 - y0 < 64:
        return bgr_crop, (0, 0)
    return bgr_crop[y0:y1, x0:x1], (x0, y0)


def _extract_minimap_edges(bgr_patch):
    """Builds a normalized gradient-edge map tuned to Valorant's bright grey/blue minimap geometry."""
    gray = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0.7)
    edges = cv2.Canny(blur, 55, 145)
    # Suppress tiny outer circle vignette border while retaining square fixed-map edges
    eh, ew = edges.shape
    mask = np.zeros_like(edges)
    cv2.circle(mask, (ew // 2, eh // 2), int(min(ew, eh) * 0.48), 255, -1)
    edges = cv2.bitwise_and(edges, mask)
    soft = cv2.GaussianBlur(edges.astype(np.float32), (5, 5), 1.0)
    mx = float(soft.max())
    if mx > 1e-6:
        soft /= mx
    return soft


def _rotate_image_keep(img, angle_deg: float):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), angle_deg, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)


def _find_player_marker_in_patch(bgr_patch) -> Optional[Tuple[float, float]]:
    """
    Finds the local player icon on a fixed Valorant minimap (bright white-bordered yellow/teal arrow
    or bright white/green vision cone vertex). Returns normalized (u, v) in patch or None.
    """
    hsv = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2HSV)
    # Bright warm yellow/gold arrow (classic local player dot/chevron)
    yellow = cv2.inRange(hsv, np.array([18, 95, 190]), np.array([40, 255, 255]))
    # Teal/cyan-green player cone apex (alternate colorblind/teammate)
    teal = cv2.inRange(hsv, np.array([75, 110, 175]), np.array([102, 255, 255]))
    h, w = bgr_patch.shape[:2]
    ring = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(ring, (w // 2, h // 2), int(min(w, h) * 0.43), 255, -1)
    for cand in (yellow, teal):
        masked = cv2.bitwise_and(cand, ring)
        num, _, stats, centroids = cv2.connectedComponentsWithStats(masked, connectivity=8)
        best_area = 0
        best_c = None
        for i in range(1, num):
            area = int(stats[i, cv2.CC_STAT_AREA])
            if 6 <= area <= 180 and area > best_area:
                best_area = area
                best_c = centroids[i]
        if best_c is not None:
            return (float(best_c[0]), float(best_c[1]))
    return None


def _find_recon_ping_in_patch(bgr_patch) -> Optional[Tuple[float, float]]:
    """Detects Sova's glowing electric-blue Recon Bolt icon / pulse ring on the landing minimap."""
    hsv = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2HSV)
    blue = cv2.inRange(hsv, np.array([92, 130, 180]), np.array([118, 255, 255]))
    h, w = bgr_patch.shape[:2]
    ring = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(ring, (w // 2, h // 2), int(min(w, h) * 0.43), 255, -1)
    masked = cv2.bitwise_and(blue, ring)
    num, _, stats, centroids = cv2.connectedComponentsWithStats(masked, connectivity=8)
    best_score = 0.0
    best_c = None
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        bw = max(1, int(stats[i, cv2.CC_STAT_WIDTH]))
        bh = max(1, int(stats[i, cv2.CC_STAT_HEIGHT]))
        ratio = min(bw, bh) / float(max(bw, bh))
        if 10 <= area <= 500 and ratio >= 0.55:
            sc = area * ratio
            if sc > best_score:
                best_score = sc
                best_c = centroids[i]
    if best_c is not None:
        return (float(best_c[0]), float(best_c[1]))
    return None


def _match_patch_to_map(
    patch_edges,
    ref_edges,
    ref_size: int,
    angles: List[float],
    scales: List[float],
    pad: int = 44,
) -> Tuple[float, float, float, int, int, int]:
    """Returns (best_score, best_angle, best_scale, top_left_x, top_left_y, templ_side) in unpadded ref coords."""
    ph, pw = patch_edges.shape[:2]
    padded = cv2.copyMakeBorder(ref_edges, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0.0)
    padded_h, padded_w = padded.shape[:2]
    best_score = -1.0
    best_angle = 0.0
    best_scale = 1.0
    best_loc = (0, 0)
    best_side = ph

    # Work at 256px reference size (+zero padding so full-size fixed minimaps match cleanly!)
    for angle in angles:
        rot = _rotate_image_keep(patch_edges, angle) if abs(angle) > 1e-3 else patch_edges
        for scale in scales:
            tw = int(pw * scale)
            th = int(ph * scale)
            if tw < 24 or th < 24 or tw >= padded_w - 4 or th >= padded_h - 4:
                continue
            templ = cv2.resize(rot, (tw, th), interpolation=cv2.INTER_AREA)
            if float(templ.std()) < 0.03:
                continue
            res = cv2.matchTemplate(padded, templ, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val > best_score:
                best_score = float(max_val)
                best_angle = float(angle)
                best_scale = float(scale)
                best_loc = (max_loc[0] - pad, max_loc[1] - pad)
                best_side = tw
    return best_score, best_angle, best_scale, best_loc[0], best_loc[1], best_side


def _patch_point_to_map_pct(
    pt_xy: Tuple[float, float],
    patch_w: int,
    patch_h: int,
    angle_deg: float,
    scale: float,
    top_left_x: int,
    top_left_y: int,
    ref_size: int,
) -> Tuple[float, float]:
    """Maps a pixel (x, y) inside the unrotated minimap patch onto unrotated map [x%, y%]."""
    px, py = pt_xy
    cx, cy = patch_w * 0.5, patch_h * 0.5
    rad = math.radians(-angle_deg)
    dx, dy = px - cx, py - cy
    rx = dx * math.cos(rad) - dy * math.sin(rad) + cx
    ry = dx * math.sin(rad) + dy * math.cos(rad) + cy
    mx = top_left_x + rx * scale
    my = top_left_y + ry * scale
    return (
        round(max(1.0, min(99.0, mx / ref_size * 100.0)), 2),
        round(max(1.0, min(99.0, my / ref_size * 100.0)), 2),
    )


def localize_from_minimap_crops(
    registry: MapRegistry,
    map_slug: str,
    stand_minimap_path: Optional[Path],
    land_minimap_path: Optional[Path] = None,
    min_score: float = 0.34,
) -> CvMatchResult:
    """
    Runs fast OpenCV gradient matching on the player's top-left minimap crop.
    Handles both Fixed (0/90/180/270 deg) and Rotate (centered arrow) minimap settings.
    Returns empty result gracefully if OpenCV is missing or the minimap is hidden/blurred.
    """
    out = CvMatchResult()
    if not HAS_CV2 or stand_minimap_path is None or not stand_minimap_path.exists():
        return out

    ref_coarse_sz = 256
    ref_coarse = registry.get_edge_map(map_slug, size=ref_coarse_sz)
    if ref_coarse is None:
        return out

    bgr = cv2.imread(str(stand_minimap_path))
    if bgr is None or bgr.size == 0:
        return out

    patch, _ = _detect_minimap_box(bgr)
    ph, pw = patch.shape[:2]
    p_edges = _extract_minimap_edges(patch)
    # Require meaningful map edge density (rejects black screens / solid overlays / streamer cams)
    edge_density = float((p_edges > 0.25).mean())
    if edge_density < 0.015 or edge_density > 0.48:
        return out

    # Cover both zoomed-in player minimaps (~35% map span) and full fixed minimaps (~100-112% span)
    full_scale = ref_coarse_sz / float(max(pw, ph))
    fixed_scales = [full_scale * s for s in (0.45, 0.58, 0.72, 0.85, 0.96, 1.05, 1.14)]
    rot_scales = [full_scale * s for s in (0.32, 0.42, 0.54, 0.68, 0.82)]

    # 1. Try canonical Fixed orientations (90° increments: Attacker/Defender/Raw)
    f_score, f_ang, f_sc, f_x, f_y, _ = _match_patch_to_map(
        p_edges, ref_coarse, ref_coarse_sz, [0.0, 90.0, 180.0, 270.0], fixed_scales
    )

    # 2. Try coarse Rotate orientations every 15° (if fixed wasn't already very strong)
    r_score, r_ang, r_sc, r_x, r_y = -1.0, 0.0, 1.0, 0, 0
    if f_score < 0.56:
        coarse_angles = [float(a) for a in range(0, 360, 15)]
        r_score, r_ang, r_sc, r_x, r_y, _ = _match_patch_to_map(
            p_edges, ref_coarse, ref_coarse_sz, coarse_angles, rot_scales
        )
        if r_score > 0.26:
            fine_angles = [r_ang + d for d in (-9.0, -6.0, -3.0, 0.0, 3.0, 6.0, 9.0)]
            fine_scales = [r_sc * d for d in (0.92, 0.96, 1.0, 1.04, 1.08)]
            r_score, r_ang, r_sc, r_x, r_y, _ = _match_patch_to_map(
                p_edges, ref_coarse, ref_coarse_sz, fine_angles, fine_scales
            )

    if f_score >= r_score and f_score >= min_score:
        marker = _find_player_marker_in_patch(patch)
        if marker is not None:
            ox, oy = _patch_point_to_map_pct(
                marker, pw, ph, f_ang, f_sc, f_x, f_y, ref_coarse_sz
            )
            out.origin_xy = registry.snap_to_playable(map_slug, ox, oy, max_radius_pct=3.5)
            out.origin_score = round(f_score, 3)
            out.mode = "fixed"
            out.rotation_deg = f_ang
    elif r_score > f_score and r_score >= min_score:
        # In Valorant's Rotate/Keep-Player-Centered minimap mode, the local player arrow is centered
        ox, oy = _patch_point_to_map_pct(
            (pw * 0.5, ph * 0.5), pw, ph, r_ang, r_sc, r_x, r_y, ref_coarse_sz
        )
        out.origin_xy = registry.snap_to_playable(map_slug, ox, oy, max_radius_pct=3.5)
        out.origin_score = round(r_score, 3)
        out.mode = "rotate"
        out.rotation_deg = r_ang

    # 3. Try locating Sova's electric-blue Recon Bolt ping on the landing minimap crop
    if land_minimap_path is not None and land_minimap_path.exists():
        lbgr = cv2.imread(str(land_minimap_path))
        if lbgr is not None and lbgr.size > 0:
            lpatch, _ = _detect_minimap_box(lbgr)
            ping = _find_recon_ping_in_patch(lpatch)
            if ping is not None:
                lph, lpw = lpatch.shape[:2]
                if out.mode == "fixed" and out.origin_score >= min_score:
                    tx, ty = _patch_point_to_map_pct(
                        ping, lpw, lph, f_ang, f_sc, f_x, f_y, ref_coarse_sz
                    )
                    out.target_xy = registry.snap_to_playable(map_slug, tx, ty, max_radius_pct=4.0)
                    out.target_score = round(out.origin_score * 0.9, 3)
                else:
                    lp_edges = _extract_minimap_edges(lpatch)
                    ls, la, lsc, lx, ly, _ = _match_patch_to_map(
                        lp_edges, ref_coarse, ref_coarse_sz, [0.0, 90.0, 180.0, 270.0], fixed_scales
                    )
                    if ls >= min_score:
                        tx, ty = _patch_point_to_map_pct(
                            ping, lpw, lph, la, lsc, lx, ly, ref_coarse_sz
                        )
                        out.target_xy = registry.snap_to_playable(map_slug, tx, ty, max_radius_pct=4.0)
                        out.target_score = round(ls * 0.85, 3)

    return out
