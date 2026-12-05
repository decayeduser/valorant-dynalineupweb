"""
Two-pass Gemini Vision analyzer (google-genai SDK):
  - Pass 1: Scans full YouTube video natively with strict 'MM:SS' clock timestamps (preventing
            MMSS-as-seconds drift on long videos), chapters, and captions.
  - Pass 2: Combines the 10%-grid full map + zoomed 34%x34% 2%-tick callout grids + extracted
            Stand/Aim/Land frames & minimap crops, with automatic 429 RPM backoff.
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
from pathlib import Path
from typing import Any, List, Optional

from google import genai
from google.genai import types

from .minimap_localizer import MapRegistry
from .models import ExtractedLineup, PinCalibrationResult, VideoScanResult
from .yt_fetcher import VideoMeta

logger = logging.getLogger(__name__)


PASS1_SYSTEM_PROMPT = """You are an expert Valorant tactical analyst specializing in Sova and utility lineups.
Watch the entire video carefully (including audio commentary, on-screen text, HUD charge bars, bounce diamonds, and the top-left minimap).
Extract EVERY distinct, reproducible projectile lineup demonstrated in the video.

CRITICAL TIMESTAMP RULE:
- ALL timestamp fields (`clip_start_time`, `stand_time`, `aim_time`, `release_time`, `land_time`, `clip_end_time`) MUST be formatted strictly as `"MM:SS"` matching the YouTube video clock (for example: `"00:42"`, `"01:59"`, `"02:05"`, `"05:14"`).
- NEVER write minutes+seconds as a raw number without a colon! Never exceed the video's actual duration!

Other rules:
1. Ignore intros, sponsors, channel plugs, and kill montages without an aim setup.
2. Timestamp meanings:
   - `clip_start_time`: where the demonstration begins (walking to standing spot)
   - `stand_time`: clearest frame showing WHERE the player stands (with the top-left minimap visible)
   - `aim_time`: clearest frame RIGHT BEFORE firing showing exact crosshair / HUD alignment
   - `release_time`: exact moment projectile is fired
   - `land_time`: clearest frame showing WHERE the projectile lands/scans (or where the creator flies in Ghost mode to inspect the landing!)
   - `clip_end_time`: end of this lineup demo (1-2 seconds after landing)
3. For Sova arrows read BOTH audio and bow HUD carefully:
   - `charges`: 0 (tap), 1 (1 bar), 2 (2 bars), 3 (full 3 bars)
   - `bounces`: 0, 1, or 2
   - `ability`: 'recon_bolt', 'shock_dart', or 'double_shock'
4. Always identify the exact official Valorant map slug and specific official callouts for `origin_callout` (check the callout text printed directly above the top-left minimap!) and `target_callout`.
5. Write concise, actionable instructions in `desc` (1-3 sentences): standing landmark, exact crosshair/HUD cue, charge/bounce/throw.
6. Set `confidence` in [0.0, 1.0]. Use >= 0.75 when map, standing spot, aim cue, and landing are all clearly shown.
"""


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(sec))
    return f"{s // 60:02d}:{s % 60:02d}"


def _build_pass1_context(meta: VideoMeta, agent_focus: str, map_hint: Optional[str], valid_maps: List[str]) -> str:
    parts = [
        f"Video title: {meta.title}",
        f"Channel: {meta.channel}",
        f"Total duration: {_fmt_mmss(meta.duration_sec)} ({meta.duration_sec}s — all MM:SS timestamps MUST be <= {_fmt_mmss(meta.duration_sec)})",
        f"Valid map slugs: {', '.join(valid_maps)}",
    ]
    if agent_focus and agent_focus.lower() != "auto":
        parts.append(f"Agent focus: prioritize '{agent_focus.lower()}' lineups (still label other agents accurately if shown).")
    if map_hint:
        parts.append(f"User map hint: {map_hint.lower()} (override if the video clearly shows another map).")
    if meta.chapters:
        ch_lines = [
            f"  {_fmt_mmss(c['start_sec'])} - {_fmt_mmss(c['end_sec'])}: {c['title']}"
            for c in meta.chapters[:40]
        ]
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
                    temperature=0.12,
                ),
            )
            return self._parse_scan_response(resp)

        parts: List[Any] = [
            types.Part(
                text=(
                    f"{PASS1_SYSTEM_PROMPT}\n\n"
                    "NOTE: Direct YouTube playback was unavailable; inspect the MM:SS-labeled contact sheets, "
                    "chapters, and captions below.\n\n"
                    f"{context_text}"
                )
            )
        ]
        for sheet_path in fallback_sheets:
            parts.append(types.Part.from_bytes(data=sheet_path.read_bytes(), mime_type="image/jpeg"))
        resp = self.client.models.generate_content(
            model=self.model,
            contents=types.Content(parts=parts),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=VideoScanResult,
                temperature=0.15,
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
        grid_path = registry.get_annotated_map_image(map_slug)
        if grid_path is None or not grid_path.exists():
            return None

        # Also build zoomed 34% x 34% (2%-tick) quadrant grids around predicted origin & target callouts!
        orig_anchor = registry.lookup_callout_xy(map_slug, lineup.origin_callout)
        targ_anchor = registry.lookup_callout_xy(map_slug, lineup.target_callout)

        callouts_txt = registry.callout_prompt_table(map_slug)
        prompt = f"""Pinpoint the exact 2D coordinates (0 to 100 scale, X=left->right, Y=top->bottom) on IMAGE 1 (the gridded official {map_slug.upper()} reference map) and verify precision using the zoomed 2%-tick quadrant grids!

IMPORTANT:
- The in-game top-left minimap inside Valorant frames may be ROTATED (90° CW/CCW, 180°, or player-centered) relative to Image 1! Always translate landmarks, site pads, and walls back into Image 1's unrotated coordinate system!
- If the STAND FRAME shows a bright white ring + white vision cone on the top-left minimap, that is the player's exact standing position (`origin_x`, `origin_y`).
- If the LANDING FRAME shows the player flew in Ghost mode to inspect the dart, the white ring on the landing minimap IS (`target_x`, `target_y`)!

Lineup context:
- Title: {lineup.title}
- Agent / Ability: {lineup.agent} / {lineup.ability} ({lineup.side})
- Origin callout: {lineup.origin_callout}
- Target callout: {lineup.target_callout}
- Description: {lineup.desc}

Official {map_slug.upper()} callout coordinates (X, Y) on Image 1:
{callouts_txt}
"""
        parts: List[Any] = [
            types.Part(text="IMAGE 1 — Full Gridded Reference Map (0..100 X/Y coordinate system):"),
            types.Part.from_bytes(data=grid_path.read_bytes(), mime_type="image/png"),
        ]

        with tempfile.TemporaryDirectory(prefix="zgrid_") as td:
            td_p = Path(td)
            if orig_anchor:
                z_orig = registry.render_zoomed_grid_image(map_slug, orig_anchor, td_p / "z_orig.png")
                if z_orig and z_orig.exists():
                    parts.append(types.Part(text=f"ZOOMED ORIGIN QUADRANT (2%-tick fine grid near {lineup.origin_callout}):"))
                    parts.append(types.Part.from_bytes(data=z_orig.read_bytes(), mime_type="image/png"))
            if targ_anchor:
                z_targ = registry.render_zoomed_grid_image(map_slug, targ_anchor, td_p / "z_targ.png")
                if z_targ and z_targ.exists():
                    parts.append(types.Part(text=f"ZOOMED TARGET QUADRANT (2%-tick fine grid near {lineup.target_callout}):"))
                    parts.append(types.Part.from_bytes(data=z_targ.read_bytes(), mime_type="image/png"))

            for label, path in (
                ("STAND FRAME (full screen at standing spot):", stand_frame),
                ("STAND MINIMAP CROP (top-left corner):", stand_minimap),
                ("AIM FRAME (crosshair & bow HUD before firing):", aim_frame),
                ("LANDING FRAME (where dart lands/scans):", land_frame),
                ("LANDING MINIMAP CROP (top-left corner):", land_minimap),
            ):
                if path is not None and path.exists():
                    parts.append(types.Part(text=label))
                    parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg"))
            parts.append(types.Part(text=prompt))

            # Retry once with gentle backoff on 429 RPM throttling
            for attempt in range(2):
                try:
                    resp = self.client.models.generate_content(
                        model=self.model,
                        contents=types.Content(parts=parts),
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=PinCalibrationResult,
                            temperature=0.08,
                        ),
                    )
                    if resp.parsed is not None and isinstance(resp.parsed, PinCalibrationResult):
                        return resp.parsed
                    if resp.text:
                        return PinCalibrationResult.model_validate(json.loads(resp.text))
                except Exception as exc:
                    if attempt == 0 and ("429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc).upper()):
                        logger.info("Pass 2 RPM throttle; backing off 4s before retry...")
                        time.sleep(4.0)
                        continue
                    logger.warning("Gemini Pass 2 pin calibration failed: %s", exc)
                    break
        return None

    @staticmethod
    def _parse_scan_response(resp: Any) -> VideoScanResult:
        if getattr(resp, "parsed", None) is not None and isinstance(resp.parsed, VideoScanResult):
            return resp.parsed
        raw = getattr(resp, "text", None) or ""
        if not raw.strip():
            raise RuntimeError("Gemini returned an empty response for video scan.")
        return VideoScanResult.model_validate(json.loads(raw))
