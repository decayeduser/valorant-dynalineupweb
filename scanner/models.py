"""Pydantic models for Gemini structured output and FastAPI endpoints."""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


# ── Gemini Pass 1: Video Lineup Extraction Schema ─────────────────────────────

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
        description="Lowercase Valorant agent slug (e.g. 'sova', 'viper', 'brimstone', 'fade', 'kayo', 'killjoy', 'cypher', 'deadlock', 'vyse').",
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
        description="Sova bow charge bars (0=tap/instant, 1=one bar, 2=two bars, 3=full bar). Null if not Sova or not shown.",
    )
    bounces: Optional[int] = Field(
        default=None,
        ge=0,
        le=2,
        description="Number of bounces shown on HUD or spoken (0, 1, or 2). Null if not applicable/unclear.",
    )
    throw_type: Literal[
        "standing", "jump", "running", "walking", "crouch", "double_tap"
    ] = Field(default="standing", description="Player movement/release technique.")
    clip_start_sec: float = Field(ge=0.0, description="Timestamp in seconds where this lineup starts.")
    stand_sec: float = Field(
        ge=0.0,
        description="Best timestamp (seconds) clearly showing the standing corner/spot and minimap.",
    )
    aim_sec: float = Field(
        ge=0.0,
        description="Best timestamp (seconds) right before firing showing exact crosshair & HUD alignment.",
    )
    release_sec: float = Field(ge=0.0, description="Timestamp (seconds) when projectile is released.")
    land_sec: float = Field(
        ge=0.0,
        description="Best timestamp (seconds) showing where the projectile lands/scans (or minimap icon).",
    )
    clip_end_sec: float = Field(ge=0.0, description="Timestamp in seconds where this lineup ends.")
    origin_callout: str = Field(
        description="Specific official callout where the player stands to shoot, e.g. 'A Lobby', 'B Main', 'Mid Top'."
    )
    target_callout: str = Field(
        description="Specific official callout where the projectile lands, e.g. 'A Site Generator', 'B Site Back Wall', 'A Default'."
    )
    origin_hint_x: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Rough X percent (0-100) on Riot's unrotated displayIcon minimap if known.",
    )
    origin_hint_y: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Rough Y percent (0-100) on Riot's unrotated displayIcon minimap if known.",
    )
    target_hint_x: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Rough X percent (0-100) on Riot's unrotated displayIcon minimap if known.",
    )
    target_hint_y: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=100.0,
        description="Rough Y percent (0-100) on Riot's unrotated displayIcon minimap if known.",
    )
    desc: str = Field(
        description=(
            "Concise actionable instructions (1-3 sentences): standing landmark, exact crosshair/HUD "
            "alignment cue, and charge/bounce/throw release."
        )
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="0.0-1.0 confidence that this is a genuine, reproducible lineup with clear aim & landing.",
    )


class VideoScanResult(BaseModel):
    is_valorant_lineup_video: bool = Field(
        description="True if the video contains at least one reproducible Valorant utility lineup."
    )
    primary_map: str = Field(
        default="unknown",
        description="Primary map slug if the whole video covers one map, or 'mixed' / 'unknown'.",
    )
    primary_agent: str = Field(default="sova", description="Primary agent featured.")
    summary: str = Field(default="", description="Brief 1-sentence summary of the video.")
    lineups: List[ExtractedLineup] = Field(default_factory=list)


# ── Gemini Pass 2: Annotated Map Pin Localization Schema ──────────────────────

class PinCalibrationResult(BaseModel):
    origin_x: float = Field(ge=0.0, le=100.0, description="Exact standing X coordinate (0-100) on the gridded reference map.")
    origin_y: float = Field(ge=0.0, le=100.0, description="Exact standing Y coordinate (0-100) on the gridded reference map.")
    target_x: float = Field(ge=0.0, le=100.0, description="Exact landing X coordinate (0-100) on the gridded reference map.")
    target_y: float = Field(ge=0.0, le=100.0, description="Exact landing Y coordinate (0-100) on the gridded reference map.")
    origin_confidence: float = Field(ge=0.0, le=1.0, description="Confidence of standing coordinate.")
    target_confidence: float = Field(ge=0.0, le=1.0, description="Confidence of landing coordinate.")
    minimap_visible: bool = Field(default=False, description="Whether the in-game minimap was unblurred and readable.")
    detected_charges: Optional[int] = Field(default=None, ge=0, le=3, description="Charges visually confirmed from aim frame HUD if visible.")
    detected_bounces: Optional[int] = Field(default=None, ge=0, le=2, description="Bounces visually confirmed from aim frame HUD if visible.")
    reasoning: str = Field(default="", description="Short 1-sentence justification referencing grid coords and callouts.")


# ── FastAPI Request / Response Models ─────────────────────────────────────────

class ScanUrlRequest(BaseModel):
    url: str = Field(min_length=8, description="YouTube video, Shorts, or playlist URL.")
    agent_focus: str = Field(default="sova", description="Target agent ('sova' or 'auto' for any).")
    map_hint: Optional[str] = Field(default=None, description="Optional map slug hint.")
    force: bool = Field(default=False, description="Re-scan even if video_id was already scanned.")
    max_playlist_items: int = Field(default=5, ge=1, le=20)


class DiscoverRequest(BaseModel):
    query: str = Field(default="valorant sova ascent recon lineups", min_length=3, max_length=160)
    count: int = Field(default=3, ge=1, le=10, description="Number of new videos to queue.")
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
    gemini_api_key: Optional[str] = Field(default=None, description="Write-only Gemini API key.")
    gemini_model: Optional[str] = None
