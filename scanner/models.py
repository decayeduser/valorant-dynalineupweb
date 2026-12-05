"""Pydantic models for multi-provider structured AI output and FastAPI endpoints."""

from __future__ import annotations

import re
from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field

MMSS_RE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2}(?:\.\d+)?)\s*$")


def parse_timestamp_to_sec(val: Union[str, int, float, None]) -> float:
    """
    Robustly converts 'MM:SS', 'H:MM:SS', or numeric seconds to float seconds.
    Using explicit 'MM:SS' strings in the AI schema eliminates the classic LLM bug
    where '2:05' gets emitted as numeric 205.0 instead of 125.0.
    """
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return max(0.0, float(val))
    s = str(val).strip()
    if not s:
        return 0.0
    m = MMSS_RE.match(s)
    if m:
        hh = int(m.group(1) or 0)
        mm = int(m.group(2))
        ss = float(m.group(3))
        return round(hh * 3600.0 + mm * 60.0 + ss, 2)
    # Handle "125s" or plain numeric string
    clean = s.lower().rstrip("s").strip()
    try:
        return max(0.0, float(clean))
    except ValueError:
        return 0.0


class ExtractedLineup(BaseModel):
    title: str = Field(
        description="Short clear title, e.g. 'A Lobby to A Site Gen (God Recon)' (max 70 chars)."
    )
    map_slug: str = Field(
        description=(
            "Lowercase official Valorant map slug: ascent, bind, breeze, fracture, haven, "
            "icebox, lotus, pearl, split, sunset, abyss, corrode, summit. Use 'unknown' if unclear."
        )
    )
    agent: str = Field(
        default="sova",
        description="Lowercase Valorant agent slug (e.g. 'sova', 'viper', 'brimstone', 'fade', 'kayo', 'killjoy', 'gekko', 'cypher', 'deadlock', 'vyse', 'tejo').",
    )
    ability: Literal[
        "recon_bolt",
        "shock_dart",
        "double_shock",
        "incendiary",
        "snake_bite",
        "poison_cloud",
        "haunt",
        "seize",
        "frag_ment",
        "zero_point",
        "nanoswarm",
        "cyber_cage",
        "gravnet",
        "mosh_pit",
        "other",
    ] = Field(description="Exact ability used in this lineup.")
    side: Literal["attack", "defense", "both"] = Field(
        description="Whether this lineup is primarily for attackers, defenders, or both."
    )
    charges: Optional[int] = Field(
        default=None,
        ge=0,
        le=3,
        description="Sova bow charge bars (0=tap/instant, 1=one bar, 2=two bars, 3=full bar). Null if unclear.",
    )
    bounces: Optional[int] = Field(
        default=None,
        ge=0,
        le=2,
        description="Number of bounces shown on HUD or spoken (0, 1, or 2). Null if unclear.",
    )
    throw_type: Literal[
        "standing", "jump", "running", "walking", "crouch", "double_tap"
    ] = Field(default="standing", description="Player movement/release technique.")

    # Explicit MM:SS strings match YouTube's player clock directly and prevent MMSS-as-integer bugs!
    clip_start_time: str = Field(
        description="Exact YouTube clock timestamp 'MM:SS' (e.g. '02:05') where this lineup starts."
    )
    stand_time: str = Field(
        description="Exact 'MM:SS' frame clearly showing the standing corner/spot and top-left minimap."
    )
    aim_time: str = Field(
        description="Exact 'MM:SS' frame right before firing showing crosshair & HUD alignment."
    )
    release_time: str = Field(
        description="Exact 'MM:SS' moment when the projectile is fired."
    )
    land_time: str = Field(
        description="Exact 'MM:SS' frame showing where the projectile lands/scans (or creator flying there in Ghost mode)."
    )
    clip_end_time: str = Field(
        description="Exact 'MM:SS' timestamp where this lineup demo ends."
    )

    origin_callout: str = Field(
        description="Specific official callout where the player stands to shoot, e.g. 'A Lobby', 'B Main', 'Mid Top'."
    )
    target_callout: str = Field(
        description="Specific official callout where the projectile lands, e.g. 'A Site Generator', 'B Site Back Wall'."
    )
    origin_hint_x: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    origin_hint_y: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    target_hint_x: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    target_hint_y: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    desc: str = Field(
        description="Concise actionable instructions (1-3 sentences): standing landmark, exact crosshair/HUD cue, charge/bounce/throw."
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="0.0-1.0 confidence that this is a genuine, reproducible lineup with clear aim & landing.",
    )

    @property
    def clip_start_sec(self) -> float:
        return parse_timestamp_to_sec(self.clip_start_time)

    @property
    def stand_sec(self) -> float:
        return parse_timestamp_to_sec(self.stand_time)

    @property
    def aim_sec(self) -> float:
        return parse_timestamp_to_sec(self.aim_time)

    @property
    def release_sec(self) -> float:
        return parse_timestamp_to_sec(self.release_time)

    @property
    def land_sec(self) -> float:
        return parse_timestamp_to_sec(self.land_time)

    @property
    def clip_end_sec(self) -> float:
        return parse_timestamp_to_sec(self.clip_end_time)


class VideoScanResult(BaseModel):
    is_valorant_lineup_video: bool = Field(
        description="True if the video contains at least one reproducible Valorant utility lineup."
    )
    primary_map: str = Field(default="unknown")
    primary_agent: str = Field(default="sova")
    summary: str = Field(default="")
    lineups: List[ExtractedLineup] = Field(default_factory=list)


class PinCalibrationResult(BaseModel):
    origin_x: float = Field(ge=0.0, le=100.0)
    origin_y: float = Field(ge=0.0, le=100.0)
    target_x: float = Field(ge=0.0, le=100.0)
    target_y: float = Field(ge=0.0, le=100.0)
    origin_confidence: float = Field(ge=0.0, le=1.0)
    target_confidence: float = Field(ge=0.0, le=1.0)
    minimap_visible: bool = Field(default=False)
    detected_charges: Optional[int] = Field(default=None, ge=0, le=3)
    detected_bounces: Optional[int] = Field(default=None, ge=0, le=2)
    reasoning: str = Field(default="")


class ScanUrlRequest(BaseModel):
    url: str = Field(min_length=8)
    agent_focus: str = Field(default="sova")
    map_hint: Optional[str] = Field(default=None)
    force: bool = Field(default=False)
    max_playlist_items: int = Field(default=5, ge=1, le=20)


class DiscoverRequest(BaseModel):
    query: str = Field(default="valorant sova ascent recon lineups 2025 2026", min_length=3, max_length=160)
    count: int = Field(default=3, ge=1, le=10)
    agent_focus: str = Field(default="sova")
    map_hint: Optional[str] = Field(default=None)


class LineupPatchRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=140)
    map: Optional[str] = None
    agent: Optional[str] = None
    ability: Optional[str] = None
    side: Optional[Literal["attack", "defense", "both"]] = None
    target: Optional[List[float]] = Field(default=None, min_length=2, max_length=2)
    origin: Optional[List[float]] = Field(default=None, min_length=2, max_length=2)
    origin_callout: Optional[str] = None
    target_callout: Optional[str] = None
    charges: Optional[int] = Field(default=None, ge=0, le=3)
    bounces: Optional[int] = Field(default=None, ge=0, le=2)
    throw_type: Optional[str] = None
    clip_start_sec: Optional[float] = Field(default=None, ge=0.0)
    clip_end_sec: Optional[float] = Field(default=None, ge=0.0)
    desc: Optional[str] = None
    status: Optional[Literal["published", "hidden", "needs_review"]] = None
    verified: Optional[bool] = None


class CreateManualLineupRequest(BaseModel):
    title: str = Field(min_length=2, max_length=140)
    map: str
    agent: str = "sova"
    ability: str = "recon_bolt"
    side: Literal["attack", "defense", "both"] = "attack"
    target: List[float] = Field(min_length=2, max_length=2)
    origin: List[float] = Field(min_length=2, max_length=2)
    origin_callout: str = ""
    target_callout: str = ""
    charges: Optional[int] = Field(default=None, ge=0, le=3)
    bounces: Optional[int] = Field(default=None, ge=0, le=2)
    throw_type: str = "standing"
    vid: str
    clip_start_sec: float = Field(default=0.0, ge=0.0)
    clip_end_sec: Optional[float] = Field(default=None, ge=0.0)
    desc: str = ""
    channel: str = "Community"


class SettingsUpdateRequest(BaseModel):
    auto_scan_enabled: Optional[bool] = None
    auto_scan_interval_hours: Optional[int] = Field(default=None, ge=1, le=168)
    auto_scan_videos_per_run: Optional[int] = Field(default=None, ge=1, le=8)
    auto_scan_agent: Optional[str] = None
    auto_scan_queries: Optional[List[str]] = None
    gemini_api_key: Optional[str] = None
    gemini_model: Optional[str] = None
    gemini_fallback_model: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openrouter_model: Optional[str] = None
    groq_api_key: Optional[str] = None
    groq_model: Optional[str] = None
    ai_provider_order: Optional[List[str]] = None
    enforce_rework_freshness: Optional[bool] = None
    enable_clip_chopping: Optional[bool] = None
