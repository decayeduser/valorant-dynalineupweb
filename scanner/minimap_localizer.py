"""
Upgraded Pi 5 Computer-Vision Minimap Tracker + Annotated/Zoomed Map Renderer:
  1. Auto-isolates Valorant's neutral-gray minimap silhouette from 3D background walls.
  2. Detects the local player marker across ALL Valorant HUD modes:
       - Default Custom-Game BRIGHT WHITE ring/dot + white vision cone apex
       - Yellow/gold player chevron
       - Teal/cyan colorblind player arrow
  3. Runs multi-frame consensus voting across stand_sec burst frames (immune to single-frame blur).
  4. Detects landing target two ways:
       - Temporal bright-blue Recon Bolt pulse differencing across land_sec burst frames
       - Ghost-mode fly-over detection (if the player's own arrow moved >= 7% away by land_sec!)
  5. Renders BOTH 10%-grid full reference maps AND zoomed 30%x30% 2%-tick Pass-2 refinement maps.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

try:
    import cv2
    import numpy as np

    HAS_CV2 = True
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore
    np = None  # type: ignore
    HAS_CV2 = False


@dataclass
class CvMatchResult:
    origin_xy: Optional[Tuple[float, float]] = None
    origin_score: float = 0.0
    target_xy: Optional[Tuple[float, float]] = None
    target_score: float = 0.0
    target_method: str = "none"  # "recon_pulse" | "ghost_flyover" | "recon_ping" | "none"
    mode: str = "none"           # "fixed" | "rotate" | "none"
    rotation_deg: float = 0.0
    frames_agreed: int = 0


class MapRegistry:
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
        blurred = cv2.GaussianBlur(edges.astype(np.float32), (5, 5), 1.15)
        m = float(blurred.max())
        if m > 1e-6:
            blurred /= m
        self._edge_cache[cache_key] = blurred
        return blurred

    def snap_to_playable(
        self, slug: str, x_pct: float, y_pct: float, max_radius_pct: float = 4.5
    ) -> Tuple[float, float]:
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
        info = self.maps.get(slug)
        if not info or not text:
            return None
        query = text.strip().lower()
        if "heaven" in query:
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
        info = self.maps.get(slug)
        if not info:
            return ""
        return "\n".join(
            f"- {c['label']}: ({c['x']:.1f}, {c['y']:.1f})"
            for c in info.get("callouts", [])
        )

    def get_annotated_map_image(self, slug: str) -> Optional[Path]:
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

        for pct in range(5, 100, 5):
            pos = int(pct / 100.0 * size)
            is_major = pct % 10 == 0
            color = (212, 175, 55, 115) if is_major else (212, 175, 55, 38)
            draw.line([(pos, 0), (pos, size)], fill=color, width=1)
            draw.line([(0, pos), (size, pos)], fill=color, width=1)
            if is_major:
                draw.rectangle([pos - 12, 2, pos + 12, 16], fill=(0, 0, 0, 200))
                draw.text((pos - 9, 4), f"{pct}", fill=(255, 224, 102, 255))
                draw.rectangle([pos - 12, size - 16, pos + 12, size - 2], fill=(0, 0, 0, 200))
                draw.text((pos - 9, size - 14), f"{pct}", fill=(255, 224, 102, 255))
                draw.rectangle([2, pos - 7, 24, pos + 7], fill=(0, 0, 0, 200))
                draw.text((5, pos - 5), f"{pct}", fill=(255, 224, 102, 255))
                draw.rectangle([size - 24, pos - 7, size - 2, pos + 7], fill=(0, 0, 0, 200))
                draw.text((size - 21, pos - 5), f"{pct}", fill=(255, 224, 102, 255))

        draw.rectangle([4, 20, 176, 38], fill=(0, 0, 0, 215))
        draw.text((8, 24), f"{slug.upper()}  X=left->right  Y=top->bot", fill=(255, 255, 255, 255))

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

    def render_zoomed_grid_image(
        self,
        slug: str,
        center_xy: Tuple[float, float],
        out_path: Path,
        span_pct: float = 34.0,
    ) -> Optional[Path]:
        """
        Renders a zoomed 34% x 34% quadrant of maps/<slug>.png with crisp 2%-tick labeled grid lines
        for tight Pass-2 visual pin refinement when no minimap is visible.
        """
        src = self.maps_dir / f"{slug}.png"
        if not src.exists():
            return None
        half = span_pct * 0.5
        x0_pct = max(0.0, min(100.0 - span_pct, center_xy[0] - half))
        y0_pct = max(0.0, min(100.0 - span_pct, center_xy[1] - half))
        x1_pct = x0_pct + span_pct
        y1_pct = y0_pct + span_pct

        with Image.open(src) as raw:
            full = Image.new("RGBA", raw.size, (14, 15, 19, 255))
            full.alpha_composite(raw.convert("RGBA"))
            w, h = full.size
            crop = full.crop((
                int(x0_pct / 100.0 * w),
                int(y0_pct / 100.0 * h),
                int(x1_pct / 100.0 * w),
                int(y1_pct / 100.0 * h),
            )).resize((768, 768), Image.Resampling.LANCZOS)

        ov = Image.new("RGBA", (768, 768), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ov)
        start_x = int(math.ceil(x0_pct / 2.0) * 2)
        for gx in range(start_x, int(x1_pct) + 1, 2):
            px = int((gx - x0_pct) / span_pct * 768)
            major = gx % 4 == 0
            draw.line([(px, 0), (px, 768)], fill=(34, 211, 238, 130 if major else 48), width=1)
            if major:
                draw.rectangle([px - 11, 2, px + 11, 16], fill=(0, 0, 0, 210))
                draw.text((px - 8, 4), str(gx), fill=(125, 240, 255, 255))
        start_y = int(math.ceil(y0_pct / 2.0) * 2)
        for gy in range(start_y, int(y1_pct) + 1, 2):
            py = int((gy - y0_pct) / span_pct * 768)
            major = gy % 4 == 0
            draw.line([(0, py), (768, py)], fill=(34, 211, 238, 130 if major else 48), width=1)
            if major:
                draw.rectangle([2, py - 7, 24, py + 7], fill=(0, 0, 0, 210))
                draw.text((5, py - 5), str(gy), fill=(125, 240, 255, 255))

        crop.alpha_composite(ov)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        crop.convert("RGB").save(out_path, format="PNG", optimize=True)
        return out_path


# ── OpenCV Minimap Isolation & Multi-Frame Tracking ──────────────────────────

def _isolate_valorant_minimap_mask(bgr_crop):
    """
    Isolates Valorant's minimap geometry inside the top-left crop:
    Valorant renders playable floor as clean low-saturation neutral gray (S <= 42, V in 82..215)
    plus muted olive-yellow site boxes (H in 18..42, S <= 95, V in 95..215), bounded inside the
    circular minimap vignette. Suppresses saturated 3D world walls & sky!
    """
    h, w = bgr_crop.shape[:2]
    hsv = cv2.cvtColor(bgr_crop, cv2.COLOR_BGR2HSV)
    # Neutral gray walkable minimap floor
    gray_floor = cv2.inRange(hsv, np.array([0, 0, 82]), np.array([180, 46, 222]))
    # Yellow-green plant zone boxes (A / B / C site pads on minimap)
    site_pad = cv2.inRange(hsv, np.array([16, 18, 95]), np.array([50, 115, 220]))
    combined = cv2.bitwise_or(gray_floor, site_pad)

    # Clean tiny 1px noise while preserving corridor walls
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    clean = cv2.morphologyEx(combined, cv2.MORPH_OPEN, k)
    clean = cv2.morphologyEx(clean, cv2.MORPH_CLOSE, k)

    # Keep only the largest contiguous/nearby minimap cluster in the left-center of the crop
    num, labels, stats, centroids = cv2.connectedComponentsWithStats(clean, connectivity=8)
    if num <= 1:
        return clean, (0, 0, w, h)

    best_i = 0
    best_score = 0.0
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        bw = int(stats[i, cv2.CC_STAT_WIDTH])
        bh = int(stats[i, cv2.CC_STAT_HEIGHT])
        cx, cy = centroids[i]
        if area < 450 or bw < 35 or bh < 35:
            continue
        # Strongly favor clusters sitting in the classic minimap quadrant (left/center, not far-right wall)
        if cx > w * 0.78:
            continue
        fill_ratio = area / float(max(1, bw * bh))
        # Valorant minimaps have hollow rooms/corridors (fill ratio ~0.18..0.72, not solid walls >0.88)
        if fill_ratio > 0.88:
            continue
        sc = area * (1.2 if cx < w * 0.60 else 0.7)
        if sc > best_score:
            best_score = sc
            best_i = i

    if best_i == 0:
        return clean, (0, 0, w, h)

    x0 = int(stats[best_i, cv2.CC_STAT_LEFT])
    y0 = int(stats[best_i, cv2.CC_STAT_TOP])
    bw = int(stats[best_i, cv2.CC_STAT_WIDTH])
    bh = int(stats[best_i, cv2.CC_STAT_HEIGHT])
    pad = max(6, int(max(bw, bh) * 0.06))
    rx0 = max(0, x0 - pad)
    ry0 = max(0, y0 - pad)
    rx1 = min(w, x0 + bw + pad)
    ry1 = min(h, y0 + bh + pad)
    # Build square ROI around the detected minimap so rotations stay centered
    side = max(rx1 - rx0, ry1 - ry0)
    mx, my = (rx0 + rx1) // 2, (ry0 + ry1) // 2
    sx0 = max(0, mx - side // 2)
    sy0 = max(0, my - side // 2)
    sx1 = min(w, sx0 + side)
    sy1 = min(h, sy0 + side)
    if sx1 - sx0 < 48 or sy1 - sy0 < 48:
        return clean, (0, 0, w, h)

    roi_mask = np.zeros_like(clean)
    roi_mask[labels == best_i] = 255
    # Also include adjacent site pads / detached rooms within the bounding square
    sub = clean[sy0:sy1, sx0:sx1]
    return sub, (sx0, sy0, sx1, sy1)


def _edges_from_binary_and_gray(bgr_patch, floor_mask):
    """Blends binary floor-silhouette edges with crisp grayscale Canny edges for robust matching."""
    e_mask = cv2.Canny(floor_mask, 60, 160)
    gray = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2GRAY)
    e_gray = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0.7), 65, 165)
    # Restrict grayscale edges to near the detected floor silhouette so 3D walls outside never interfere!
    dil = cv2.dilate(floor_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    e_gray = cv2.bitwise_and(e_gray, dil)
    fused = cv2.addWeighted(e_mask, 0.65, e_gray, 0.35, 0.0)
    soft = cv2.GaussianBlur(fused.astype(np.float32), (5, 5), 1.05)
    mx = float(soft.max())
    if mx > 1e-6:
        soft /= mx
    return soft


def _rotate_image_keep(img, angle_deg: float):
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), angle_deg, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)


def _find_player_marker_in_patch(bgr_patch, floor_mask) -> Optional[Tuple[float, float]]:
    """
    Detects the local player position on Valorant's minimap across ALL common settings:
      1. Yellow/gold player chevron (fixed/teammate contrast)
      2. Teal/cyan colorblind player arrow
      3. Default Custom-Game BRIGHT WHITE ring/dot sitting inside the playable floor & vision cone!
    """
    hsv = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2HSV)
    dil_floor = cv2.dilate(floor_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))

    # 1 & 2: Yellow / Teal player icons
    yellow = cv2.inRange(hsv, np.array([18, 95, 190]), np.array([40, 255, 255]))
    teal = cv2.inRange(hsv, np.array([75, 110, 175]), np.array([102, 255, 255]))

    for cand in (yellow, teal):
        masked = cv2.bitwise_and(cand, dil_floor)
        num, _, stats, centroids = cv2.connectedComponentsWithStats(masked, connectivity=8)
        best_area = 0
        best_c = None
        for i in range(1, num):
            area = int(stats[i, cv2.CC_STAT_AREA])
            bw = max(1, int(stats[i, cv2.CC_STAT_WIDTH]))
            bh = max(1, int(stats[i, cv2.CC_STAT_HEIGHT]))
            if 6 <= area <= 190 and min(bw, bh) / float(max(bw, bh)) >= 0.45 and area > best_area:
                best_area = area
                best_c = centroids[i]
        if best_c is not None:
            return (float(best_c[0]), float(best_c[1]))

    # 3: Default BRIGHT WHITE local player ring + semi-transparent white vision cone!
    bright_white = cv2.inRange(hsv, np.array([0, 0, 222]), np.array([180, 48, 255]))
    cone_bright = cv2.inRange(hsv, np.array([0, 0, 175]), np.array([180, 45, 255]))
    # Exclude extreme outer border pixels where HUD lines/text could touch
    h, w = bgr_patch.shape[:2]
    inner = np.zeros((h, w), dtype=np.uint8)
    inner[4 : max(5, h - 4), 4 : max(5, w - 4)] = 255
    white_on_map = cv2.bitwise_and(bright_white, cv2.bitwise_and(dil_floor, inner))

    num, _, stats, centroids = cv2.connectedComponentsWithStats(white_on_map, connectivity=8)
    best_score = 0.0
    best_c = None
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        bw = max(1, int(stats[i, cv2.CC_STAT_WIDTH]))
        bh = max(1, int(stats[i, cv2.CC_STAT_HEIGHT]))
        aspect = min(bw, bh) / float(max(bw, bh))
        # Player ring/dot is compact & roughly circular (not a long straight wall highlight!)
        if not (5 <= area <= 220 and bw <= 22 and bh <= 22 and aspect >= 0.48):
            continue
        cx, cy = int(centroids[i][0]), int(centroids[i][1])
        # Bonus if surrounded by the semi-transparent white vision cone right next to the dot!
        r = 16
        cone_roi = cone_bright[max(0, cy - r) : min(h, cy + r), max(0, cx - r) : min(w, cx + r)]
        cone_density = float((cone_roi > 0).mean()) if cone_roi.size else 0.0
        sc = area * aspect * (1.0 + cone_density * 4.0)
        if sc > best_score:
            best_score = sc
            best_c = centroids[i]
    if best_c is not None:
        return (float(best_c[0]), float(best_c[1]))
    return None


def _find_recon_ping_in_patch(bgr_patch, floor_mask) -> Optional[Tuple[float, float]]:
    hsv = cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2HSV)
    blue = cv2.inRange(hsv, np.array([90, 125, 175]), np.array([120, 255, 255]))
    dil = cv2.dilate(floor_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    masked = cv2.bitwise_and(blue, dil)
    num, _, stats, centroids = cv2.connectedComponentsWithStats(masked, connectivity=8)
    best_score = 0.0
    best_c = None
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        bw = max(1, int(stats[i, cv2.CC_STAT_WIDTH]))
        bh = max(1, int(stats[i, cv2.CC_STAT_HEIGHT]))
        ratio = min(bw, bh) / float(max(bw, bh))
        if 8 <= area <= 600 and ratio >= 0.50:
            sc = area * ratio
            if sc > best_score:
                best_score = sc
                best_c = centroids[i]
    if best_c is not None:
        return (float(best_c[0]), float(best_c[1]))
    return None


def _find_temporal_recon_pulse(burst_patches: List[Any], floor_mask) -> Optional[Tuple[float, float]]:
    """
    Computes temporal blue/cyan brightness difference across land_sec burst frames to isolate
    Sova's pulsing Recon Bolt scan ring on the minimap.
    """
    if len(burst_patches) < 2:
        return None
    h, w = burst_patches[0].shape[:2]
    blue_maps = []
    for bp in burst_patches:
        if bp.shape[:2] != (h, w):
            bp = cv2.resize(bp, (w, h))
        hsv = cv2.cvtColor(bp, cv2.COLOR_BGR2HSV)
        b_mask = cv2.inRange(hsv, np.array([88, 100, 160]), np.array([122, 255, 255]))
        blue_maps.append(b_mask.astype(np.float32))
    stack = np.stack(blue_maps, axis=0)
    # Temporal variance highlights the pulsing scan wave while ignoring static blue HUD icons
    diff = (stack.max(axis=0) - stack.min(axis=0)).astype(np.uint8)
    dil = cv2.dilate(floor_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    diff = cv2.bitwise_and(diff, dil)
    num, _, stats, centroids = cv2.connectedComponentsWithStats(diff, connectivity=8)
    best_area = 0
    best_c = None
    for i in range(1, num):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if 12 <= area <= 1800 and area > best_area:
            best_area = area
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
    pad: int = 48,
) -> Tuple[float, float, float, int, int, int]:
    ph, pw = patch_edges.shape[:2]
    padded = cv2.copyMakeBorder(ref_edges, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0.0)
    padded_h, padded_w = padded.shape[:2]
    best_score = -1.0
    best_angle = 0.0
    best_scale = 1.0
    best_loc = (0, 0)
    best_side = ph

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


def _match_single_minimap_frame(
    registry: MapRegistry,
    map_slug: str,
    crop_path: Path,
    min_score: float,
) -> Optional[Dict[str, Any]]:
    ref_sz = 256
    ref_edges = registry.get_edge_map(map_slug, size=ref_sz)
    if ref_edges is None or not crop_path.exists():
        return None
    bgr = cv2.imread(str(crop_path))
    if bgr is None or bgr.size == 0:
        return None

    floor_mask, (sx0, sy0, sx1, sy1) = _isolate_valorant_minimap_mask(bgr)
    patch = bgr[sy0:sy1, sx0:sx1]
    ph, pw = patch.shape[:2]
    if ph < 40 or pw < 40:
        return None

    p_edges = _edges_from_binary_and_gray(patch, floor_mask)
    density = float((p_edges > 0.22).mean())
    if density < 0.012 or density > 0.52:
        return None

    # Since _isolate_valorant_minimap_mask tightly bounds the map itself, full-map scale is ~0.82..1.08
    full_scale = ref_sz / float(max(pw, ph))
    fixed_scales = [full_scale * s for s in (0.48, 0.62, 0.76, 0.86, 0.94, 1.02, 1.12)]
    rot_scales = [full_scale * s for s in (0.36, 0.48, 0.62, 0.76, 0.90)]

    f_score, f_ang, f_sc, f_x, f_y, _ = _match_patch_to_map(
        p_edges, ref_edges, ref_sz, [0.0, 90.0, 180.0, 270.0], fixed_scales
    )
    if f_score >= 0.30:
        # Fine scale polish around the winning fixed match
        polish_scales = [f_sc * d for d in (0.94, 0.97, 1.0, 1.03, 1.06)]
        f_score, f_ang, f_sc, f_x, f_y, _ = _match_patch_to_map(
            p_edges, ref_edges, ref_sz, [f_ang], polish_scales
        )

    r_score, r_ang, r_sc, r_x, r_y = -1.0, 0.0, 1.0, 0, 0
    if f_score < 0.50:
        r_score, r_ang, r_sc, r_x, r_y, _ = _match_patch_to_map(
            p_edges, ref_edges, ref_sz, [float(a) for a in range(0, 360, 15)], rot_scales
        )
        if r_score > 0.26:
            fine_ang = [r_ang + d for d in (-9.0, -6.0, -3.0, 0.0, 3.0, 6.0, 9.0)]
            fine_sc = [r_sc * d for d in (0.93, 0.97, 1.0, 1.03, 1.07)]
            r_score, r_ang, r_sc, r_x, r_y, _ = _match_patch_to_map(
                p_edges, ref_edges, ref_sz, fine_ang, fine_sc
            )

    if f_score >= r_score and f_score >= min_score:
        marker = _find_player_marker_in_patch(patch, floor_mask)
        player_xy = None
        if marker is not None:
            px, py = _patch_point_to_map_pct(marker, pw, ph, f_ang, f_sc, f_x, f_y, ref_sz)
            player_xy = registry.snap_to_playable(map_slug, px, py, max_radius_pct=3.5)
        return {
            "mode": "fixed",
            "score": f_score,
            "angle": f_ang,
            "scale": f_sc,
            "tx": f_x,
            "ty": f_y,
            "pw": pw,
            "ph": ph,
            "roi": (sx0, sy0, sx1, sy1),
            "patch": patch,
            "floor_mask": floor_mask,
            "player_xy": player_xy,
        }

    if r_score > f_score and r_score >= min_score:
        px, py = _patch_point_to_map_pct((pw * 0.5, ph * 0.5), pw, ph, r_ang, r_sc, r_x, r_y, ref_sz)
        player_xy = registry.snap_to_playable(map_slug, px, py, max_radius_pct=3.5)
        return {
            "mode": "rotate",
            "score": r_score,
            "angle": r_ang,
            "scale": r_sc,
            "tx": r_x,
            "ty": r_y,
            "pw": pw,
            "ph": ph,
            "roi": (sx0, sy0, sx1, sy1),
            "patch": patch,
            "floor_mask": floor_mask,
            "player_xy": player_xy,
        }
    return None


def _consensus_xy(points: List[Tuple[float, float, float]]) -> Tuple[Tuple[float, float], float, int]:
    """Weighted median consensus across multi-frame detections (rejects 1-frame outlier glitches)."""
    if len(points) == 1:
        return (points[0][0], points[0][1]), points[0][2], 1
    xs = sorted(p[0] for p in points)
    ys = sorted(p[1] for p in points)
    med_x = xs[len(xs) // 2]
    med_y = ys[len(ys) // 2]
    inliers = [p for p in points if math.hypot(p[0] - med_x, p[1] - med_y) <= 6.5]
    if not inliers:
        best = max(points, key=lambda p: p[2])
        return (best[0], best[1]), best[2], 1
    wsum = sum(p[2] for p in inliers)
    cx = sum(p[0] * p[2] for p in inliers) / max(1e-6, wsum)
    cy = sum(p[1] * p[2] for p in inliers) / max(1e-6, wsum)
    best_sc = max(p[2] for p in inliers)
    return (round(cx, 2), round(cy, 2)), round(best_sc, 3), len(inliers)


def localize_from_minimap_crops(
    registry: MapRegistry,
    map_slug: str,
    stand_minimap_path: Optional[Path],
    land_minimap_path: Optional[Path] = None,
    min_score: float = 0.34,
    stand_burst: Optional[Sequence[Path]] = None,
    land_burst: Optional[Sequence[Path]] = None,
) -> CvMatchResult:
    """
    Multi-frame OpenCV tracker:
      - Runs consensus matching over stand_burst to pinpoint exact shooting origin.
      - Runs BOTH temporal Recon Bolt pulse differencing AND Ghost-mode player-arrow flyover
        tracking over land_burst to pinpoint exact landing target.
    """
    out = CvMatchResult()
    if not HAS_CV2:
        return out

    stand_paths: List[Path] = list(stand_burst or [])
    if not stand_paths and stand_minimap_path:
        stand_paths = [stand_minimap_path]

    stand_pts: List[Tuple[float, float, float]] = []
    best_stand_fit: Optional[Dict[str, Any]] = None
    for p in stand_paths[:5]:
        fit = _match_single_minimap_frame(registry, map_slug, p, min_score=min_score)
        if fit is None:
            continue
        if best_stand_fit is None or fit["score"] > best_stand_fit["score"]:
            best_stand_fit = fit
        if fit["player_xy"] is not None:
            stand_pts.append((fit["player_xy"][0], fit["player_xy"][1], fit["score"]))

    if stand_pts:
        xy, sc, agreed = _consensus_xy(stand_pts)
        out.origin_xy = registry.snap_to_playable(map_slug, xy[0], xy[1], max_radius_pct=3.5)
        out.origin_score = sc
        out.frames_agreed = agreed
        if best_stand_fit:
            out.mode = best_stand_fit["mode"]
            out.rotation_deg = best_stand_fit["angle"]

    # ── Landing spot tracking (Pulse Diff + Recon Ping + Ghost-Mode Fly-Over) ──
    land_paths: List[Path] = list(land_burst or [])
    if not land_paths and land_minimap_path:
        land_paths = [land_minimap_path]
    if not land_paths:
        return out

    ref_sz = 256
    # 1. Temporal Recon Bolt pulse diff across land_burst using locked fixed transform
    if best_stand_fit and best_stand_fit["mode"] == "fixed":
        sx0, sy0, sx1, sy1 = best_stand_fit["roi"]
        patches = []
        for lp in land_paths:
            img = cv2.imread(str(lp))
            if img is not None and img.shape[0] >= sy1 and img.shape[1] >= sx1:
                patches.append(img[sy0:sy1, sx0:sx1])
        pulse = _find_temporal_recon_pulse(patches, best_stand_fit["floor_mask"])
        if pulse is not None:
            tx, ty = _patch_point_to_map_pct(
                pulse,
                best_stand_fit["pw"],
                best_stand_fit["ph"],
                best_stand_fit["angle"],
                best_stand_fit["scale"],
                best_stand_fit["tx"],
                best_stand_fit["ty"],
                ref_sz,
            )
            snapped = registry.snap_to_playable(map_slug, tx, ty, max_radius_pct=4.0)
            if out.origin_xy is None or math.hypot(snapped[0] - out.origin_xy[0], snapped[1] - out.origin_xy[1]) >= 4.0:
                out.target_xy = snapped
                out.target_score = round(best_stand_fit["score"] * 0.95, 3)
                out.target_method = "recon_pulse"
                return out

    # 2. Per-frame scan over land_burst for either static Recon Ping OR Ghost-mode fly-over arrow
    ping_pts: List[Tuple[float, float, float]] = []
    ghost_pts: List[Tuple[float, float, float]] = []
    for lp in land_paths[:5]:
        fit = _match_single_minimap_frame(registry, map_slug, lp, min_score=min_score)
        if fit is None:
            continue
        ping = _find_recon_ping_in_patch(fit["patch"], fit["floor_mask"])
        if ping is not None:
            tx, ty = _patch_point_to_map_pct(
                ping, fit["pw"], fit["ph"], fit["angle"], fit["scale"], fit["tx"], fit["ty"], ref_sz
            )
            snapped = registry.snap_to_playable(map_slug, tx, ty, max_radius_pct=4.0)
            if out.origin_xy is None or math.hypot(snapped[0] - out.origin_xy[0], snapped[1] - out.origin_xy[1]) >= 4.0:
                ping_pts.append((snapped[0], snapped[1], fit["score"] * 0.90))
        # Ghost-mode fly-over: creator flew from shooting spot straight to where the dart landed!
        if fit["player_xy"] is not None and out.origin_xy is not None:
            moved = math.hypot(fit["player_xy"][0] - out.origin_xy[0], fit["player_xy"][1] - out.origin_xy[1])
            if moved >= 7.5:
                ghost_pts.append((fit["player_xy"][0], fit["player_xy"][1], fit["score"] * 0.92))

    if ping_pts:
        xy, sc, _ = _consensus_xy(ping_pts)
        out.target_xy = xy
        out.target_score = sc
        out.target_method = "recon_ping"
    elif ghost_pts:
        xy, sc, _ = _consensus_xy(ghost_pts)
        out.target_xy = xy
        out.target_score = sc
        out.target_method = "ghost_flyover"

    return out
