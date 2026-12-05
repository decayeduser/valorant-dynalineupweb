"""
Lightweight OpenCV Sova bow HUD helper.
Reads approximate charge bar fill (0..3) and lit bounce diamonds (0..2) from a standard
16:9 Valorant aim-frame as a secondary cross-check alongside Gemini's vision+audio reading.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:
    import cv2
    import numpy as np

    HAS_CV2 = True
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore
    np = None  # type: ignore
    HAS_CV2 = False


@dataclass
class SovaHudReading:
    charges: Optional[int] = None
    bounces: Optional[int] = None
    confidence: float = 0.0


def read_sova_bow_hud(aim_frame_path: Optional[Path]) -> SovaHudReading:
    """
    Inspects the canonical 16:9 bottom-center area where Sova's bow displays:
      - Horizontal charge bar (`x: 44.5%..55.5%`, `y: 59.5%..62.5%`) split into 3 cyan/white segments
      - Two bounce diamond indicators (`x: 47.0%..53.0%`, `y: 63.0%..66.5%`)
    Returns nulls whenever confidence is low so Gemini's reading is preserved.
    """
    if not HAS_CV2 or aim_frame_path is None or not aim_frame_path.exists():
        return SovaHudReading()

    bgr = cv2.imread(str(aim_frame_path))
    if bgr is None or bgr.size == 0:
        return SovaHudReading()

    h, w = bgr.shape[:2]
    aspect = w / float(max(1, h))
    if aspect < 1.55 or w < 640:
        return SovaHudReading()

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    # Sova's lit charge bars glow bright cyan-white (high value, low-to-medium cyan saturation)
    lit_cyan = cv2.inRange(hsv, np.array([82, 40, 210]), np.array([112, 255, 255]))
    lit_white = cv2.inRange(hsv, np.array([0, 0, 238]), np.array([180, 42, 255]))
    lit = cv2.bitwise_or(lit_cyan, lit_white)

    # Check 3 charge bar segments right below the curved bow indicator
    by0, by1 = int(h * 0.585), int(h * 0.625)
    bx0, bx1 = int(w * 0.445), int(w * 0.555)
    bar_roi = lit[by0:by1, bx0:bx1]
    seg_w = max(1, bar_roi.shape[1] // 3)
    fills = [
        float((bar_roi[:, i * seg_w : (i + 1) * seg_w] > 0).mean())
        for i in range(3)
    ]

    # Reject completely blown-out bright sky background
    sky_check = lit[int(h * 0.53) : int(h * 0.57), bx0:bx1]
    if float((sky_check > 0).mean()) > 0.45:
        return SovaHudReading()

    charges: Optional[int] = None
    conf = 0.0
    if fills[0] > 0.14 and fills[0] < 0.72:
        if fills[2] > 0.14:
            charges = 3
        elif fills[1] > 0.14:
            charges = 2
        else:
            charges = 1
        conf = 0.55

    # Check 2 bounce diamonds just below charge bar
    dy0, dy1 = int(h * 0.630), int(h * 0.668)
    left_d = lit[dy0:dy1, int(w * 0.472) : int(w * 0.499)]
    right_d = lit[dy0:dy1, int(w * 0.501) : int(w * 0.528)]
    lf = float((left_d > 0).mean())
    rf = float((right_d > 0).mean())
    bounces: Optional[int] = None
    if 0.0 <= lf < 0.55 and 0.0 <= rf < 0.55 and conf > 0.0:
        bounces = int(lf > 0.11) + int(rf > 0.11)

    return SovaHudReading(charges=charges, bounces=bounces, confidence=conf)
