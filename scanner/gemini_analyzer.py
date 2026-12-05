"""
Two-pass Gemini Vision analyzer using the official google-genai SDK:
  - Pass 1: Scans full YouTube video natively via file_data (with automatic Files API /
            contact-sheet fallback) to extract every lineup, timestamps, callouts,
            charge bars, bounces, throw technique, and instructions.
  - Pass 2: Takes the annotated 1024x1024 gridded reference map (with official Riot callouts)
            + extracted stand/aim/land frames & minimap crops to pinpoint exact [x%, y%]
            shooting origin and landing target coordinates + verify HUD charges/bounces.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, List, Optional

from google import genai
from google.genai import types

from .minimap_localizer import MapRegistry
from .models import ExtractedLineup, PinCalibrationResult, VideoScanResult
from .yt_fetcher import VideoMeta

logger = logging.getLogger(__name__)


PASS1_SYSTEM_PROMPT = """You are an expert Valorant tactical analyst specializing in Sova and utility lineups.
Watch the entire video carefully (including audio commentary, on-screen text, HUD charge bars, bounce diamonds, and minimap).
Extract EVERY distinct, reproducible projectile lineup demonstrated in the video.

Rules:
1. Ignore intros, sponsors, channel plugs, kill montages without an aim setup, or generic tips.
2. For each lineup provide exact timestamps in seconds:
   - clip_start_sec: where demonstration starts (walking to standing spot)
   - stand_sec: clearest frame showing WHERE the player stands (and the top-left minimap)
   - aim_sec: clearest frame RIGHT BEFORE firing showing the exact crosshair / HUD landmark placement
   - release_sec: moment the dart/molly is fired
   - land_sec: clearest frame showing WHERE the dart lands/scans (or minimap ping)
   - clip_end_sec: end of this lineup demo (a couple seconds after landing)
3. Ensure clip_start_sec <= stand_sec <= aim_sec <= release_sec <= land_sec <= clip_end_sec when possible.
   (If the creator shows the landing spot BEFORE the setup, set land_sec to the actual landing frame and clip_start_sec..clip_end_sec spanning the full explanation.)
4. For Sova arrows read BOTH audio and bow HUD carefully:
   - charges: 0 (tap/no bar), 1 (1 bar), 2 (2 bars), 3 (full 3 bars)
   - bounces: 0, 1, or 2
   - ability: 'recon_bolt', 'shock_dart', or 'double_shock'
5. Always identify exact official Valorant map slug (ascent, bind, breeze, fracture, haven, icebox, lotus, pearl, split, sunset, abyss, corrode, summit) and specific official callouts for origin_callout and target_callout.
6. Write concise, helpful instructions in `desc` (1-3 sentences): standing corner, exact crosshair/HUD bar cue, charge/bounce/throw.
7. Set confidence in [0.0, 1.0]. Use >= 0.75 when map, standing spot, aim cue, and landing are all clearly shown.
"""


def _build_pass1_context(meta: VideoMeta, agent_focus: str, map_hint: Optional[str], valid_maps: List[str]) -> str:
    parts = [
        f"Video title: {meta.title}",
        f"Channel: {meta.channel}",
        f"Duration: {meta.duration_sec} seconds",
        f"Valid map slugs: {', '.join(valid_maps)}",
    ]
    if agent_focus and agent_focus.lower() != "auto":
        parts.append(
            f"Agent focus: prioritize '{agent_focus.lower()}' lineups (still label other agents accurately if shown)."
        )
    if map_hint:
        parts.append(f"User map hint: {map_hint.lower()} (override if the video clearly shows another map).")
    if meta.chapters:
        ch_lines = [f"  {c['start_sec']}s - {c['end_sec']}s: {c['title']}" for c in meta.chapters[:40]]
        parts.append("YouTube chapters:\n" + "\n".join(ch_lines))
    if meta.description:
        parts.append("Description excerpt:\n" + meta.description[:1200])
    if meta.transcript_excerpt:
        parts.append("Caption transcript excerpt:\n" + meta.transcript_excerpt[:2800])
    return "\n\n".join(parts)


class GeminiAnalyzer:
    def __init__(self, api_key: str, model: str = "gemini-flash-latest") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not configured.")
        self.model = model
        self.client = genai.Client(api_key=api_key)

    def scan_youtube_video(
        self,
        meta: VideoMeta,
        registry: MapRegistry,
        agent_focus: str = "sova",
        map_hint: Optional[str] = None,
        fallback_sheets: Optional[List[Path]] = None,
    ) -> VideoScanResult:
        """
        Pass 1: Attempts native YouTube URL video understanding first (lowest latency &
        includes full audio). Raises RuntimeError if direct YouTube scan fails and no
        contact sheets were supplied.
        """
        context_text = _build_pass1_context(meta, agent_focus, map_hint, registry.valid_slugs())

        if not fallback_sheets:
            contents = types.Content(
                parts=[
                    types.Part(file_data=types.FileData(file_uri=meta.url)),
                    types.Part(text=f"{PASS1_SYSTEM_PROMPT}\n\n{context_text}"),
                ]
            )
            resp = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=VideoScanResult,
                    temperature=0.15,
                ),
            )
            return self._parse_scan_response(resp)

        # Fallback: timestamped contact sheets + chapters + transcript
        parts: List[Any] = [
            types.Part(
                text=(
                    f"{PASS1_SYSTEM_PROMPT}\n\n"
                    "NOTE: Direct YouTube playback was unavailable; you are inspecting "
                    "timestamp-labeled frame contact sheets plus the video's chapters and captions.\n\n"
                    f"{context_text}"
                )
            )
        ]
        for sheet_path in fallback_sheets:
            parts.append(
                types.Part.from_bytes(
                    data=sheet_path.read_bytes(),
                    mime_type="image/jpeg",
                )
            )
        resp = self.client.models.generate_content(
            model=self.model,
            contents=types.Content(parts=parts),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=VideoScanResult,
                temperature=0.2,
            ),
        )
        return self._parse_scan_response(resp)

    def calibrate_pins_with_grid(
        self,
        map_slug: str,
        lineup: ExtractedLineup,
        registry: MapRegistry,
        stand_frame: Optional[Path] = None,
        stand_minimap: Optional[Path] = None,
        aim_frame: Optional[Path] = None,
        land_frame: Optional[Path] = None,
        land_minimap: Optional[Path] = None,
    ) -> Optional[PinCalibrationResult]:
        """
        Pass 2: Sends the 1024x1024 annotated reference map (0..100 grid + official Riot callouts)
        alongside actual extracted frames & minimap crops so Gemini outputs high-precision
        [origin_x, origin_y] and [target_x, target_y] coordinates.
        """
        grid_path = registry.get_annotated_map_image(map_slug)
        if grid_path is None or not grid_path.exists():
            return None

        callouts_txt = registry.callout_prompt_table(map_slug)
        prompt = f"""Pinpoint the exact 2D coordinates (0 to 100 scale, X=left->right, Y=top->bottom) on the FIRST image (the gridded official {map_slug.upper()} reference map).

IMPORTANT: The in-game top-left minimap inside Valorant screenshots may be ROTATED (90° CW/CCW, 180°, or player-centered) relative to the reference map! Always align landmarks, site boxes, and callouts to the FIRST gridded reference image!

Lineup context:
- Title: {lineup.title}
- Agent / Ability: {lineup.agent} / {lineup.ability} ({lineup.side})
- Origin callout (standing spot): {lineup.origin_callout}
- Target callout (landing spot): {lineup.target_callout}
- Description: {lineup.desc}

Official {map_slug.upper()} callout coordinates (X, Y) on the reference image:
{callouts_txt}

Read the yellow 10..90 grid numbers along the edges of Image 1 carefully!
- `origin_x, origin_y` MUST be where the player STANDS to shoot (look at the top-left minimap player arrow in the stand frame if visible, otherwise match the 3D corner/wall shown).
- `target_x, target_y` MUST be where the projectile LANDS/explodes/scans (look at the landing frame and landing minimap ping if visible).
- Also check the AIM frame HUD (if attached) to confirm Sova's `detected_charges` (0-3) and `detected_bounces` (0-2).
"""
        parts: List[Any] = [
            types.Part(text="IMAGE 1 — Gridded Reference Map (0..100 X/Y coordinate system):"),
            types.Part.from_bytes(data=grid_path.read_bytes(), mime_type="image/png"),
        ]
        attached = [
            ("STAND FRAME (full screen at standing spot):", stand_frame),
            ("STAND MINIMAP CROP (top-left corner):", stand_minimap),
            ("AIM FRAME (crosshair & bow HUD before firing):", aim_frame),
            ("LANDING FRAME (where dart lands/scans):", land_frame),
            ("LANDING MINIMAP CROP (top-left corner):", land_minimap),
        ]
        for label, path in attached:
            if path is not None and path.exists():
                parts.append(types.Part(text=label))
                parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg"))
        parts.append(types.Part(text=prompt))

        try:
            resp = self.client.models.generate_content(
                model=self.model,
                contents=types.Content(parts=parts),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=PinCalibrationResult,
                    temperature=0.1,
                ),
            )
            if resp.parsed is not None and isinstance(resp.parsed, PinCalibrationResult):
                return resp.parsed
            if resp.text:
                return PinCalibrationResult.model_validate(json.loads(resp.text))
        except Exception as exc:
            logger.warning("Gemini Pass 2 pin calibration failed: %s", exc)
        return None

    @staticmethod
    def _parse_scan_response(resp: Any) -> VideoScanResult:
        if getattr(resp, "parsed", None) is not None and isinstance(resp.parsed, VideoScanResult):
            return resp.parsed
        raw = getattr(resp, "text", None) or ""
        if not raw.strip():
            raise RuntimeError("Gemini returned an empty response for video scan.")
        return VideoScanResult.model_validate(json.loads(raw))
