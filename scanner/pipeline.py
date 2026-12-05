"""
End-to-end YouTube lineup scanning pipeline:
  1. Fetch video metadata, chapters & subtitles via yt-dlp
  2. Pass 1: Gemini video understanding (native YouTube URL, contact-sheet fallback)
  3. Bounded <=720p download -> ffmpeg Stand / Aim / Land .webp + top-left minimap crops
  4. Hybrid pin localization: OpenCV minimap edge snap + Gemini Pass 2 annotated grid + callout guard
  5. OpenCV Sova bow HUD cross-check for charges & bounces
  6. Deduplicate & auto-publish straight to SQLite (cleaning up all temporary video files)
"""

from __future__ import annotations

import logging
import math
import re
import secrets
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .config import Settings, VALID_AGENTS
from .db import Database
from .frame_extractor import build_contact_sheets, extract_lineup_frames
from .gemini_analyzer import GeminiAnalyzer
from .hud_reader import read_sova_bow_hud
from .minimap_localizer import MapRegistry, localize_from_minimap_crops
from .models import ExtractedLineup, PinCalibrationResult
from .yt_fetcher import (
    download_video_for_frames,
    extract_youtube_id,
    fetch_video_metadata,
)

logger = logging.getLogger(__name__)
ProgressCb = Callable[[str, int, str], None]


@dataclass
class ScanSummary:
    video_id: str
    video_title: str
    skipped: bool = False
    lineups_added: int = 0
    lineup_ids: List[str] = field(default_factory=list)
    note: str = ""


def _dist(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _normalize_agent(raw: str) -> str:
    clean = re.sub(r"[^a-z]", "", (raw or "").lower())
    if clean in {"kayo", "kay0"}:
        return "kayo"
    if clean in VALID_AGENTS:
        return clean
    return "sova"


def _make_lineup_id(map_slug: str, agent: str, video_id: str, idx: int) -> str:
    short_vid = re.sub(r"[^A-Za-z0-9]", "", video_id).lower()[:7] or secrets.token_hex(3)
    return f"{map_slug}-{agent}-{short_vid}-{idx + 1}"


def fuse_pin_coordinates(
    *,
    registry: MapRegistry,
    map_slug: str,
    lineup: ExtractedLineup,
    cv_origin: Optional[Tuple[float, float]],
    cv_origin_score: float,
    cv_target: Optional[Tuple[float, float]],
    cv_target_score: float,
    pass2: Optional[PinCalibrationResult],
    cv_min_score: float,
) -> Tuple[Tuple[float, float], Tuple[float, float], str, float, str]:
    """
    Combines OpenCV minimap matching, Gemini Pass 2 annotated-grid reading, Pass 1 hints,
    and official valorant-api.com callout anchors into final [origin_xy, target_xy, method, cv_score, reasoning].
    """
    origin_anchor = registry.lookup_callout_xy(map_slug, lineup.origin_callout)
    target_anchor = registry.lookup_callout_xy(map_slug, lineup.target_callout)

    g_origin: Optional[Tuple[float, float]] = None
    g_target: Optional[Tuple[float, float]] = None
    reason_parts: List[str] = []

    if pass2 is not None:
        if pass2.origin_confidence >= 0.35:
            g_origin = registry.snap_to_playable(map_slug, pass2.origin_x, pass2.origin_y, max_radius_pct=4.5)
        if pass2.target_confidence >= 0.35:
            g_target = registry.snap_to_playable(map_slug, pass2.target_x, pass2.target_y, max_radius_pct=4.5)
        if pass2.reasoning:
            reason_parts.append(pass2.reasoning.strip())

    # ── Origin pin fusion ─────────────────────────────────────────────────────
    origin_method = "callout_fallback"
    origin_xy: Optional[Tuple[float, float]] = None
    if cv_origin is not None and cv_origin_score >= cv_min_score:
        # Guard against a false-positive OpenCV edge match on the opposite side of the map
        consistent_with_gemini = g_origin is None or _dist(cv_origin, g_origin) <= 22.0
        consistent_with_callout = origin_anchor is None or _dist(cv_origin, origin_anchor) <= 28.0
        if consistent_with_gemini and (consistent_with_callout or cv_origin_score >= 0.54):
            origin_xy = cv_origin
            origin_method = "cv_snapped"
            reason_parts.append(f"Origin OpenCV-snapped (score={cv_origin_score:.2f}).")

    if origin_xy is None and g_origin is not None:
        origin_xy = g_origin
        origin_method = "gemini_grid"
    elif origin_xy is None and lineup.origin_hint_x is not None and lineup.origin_hint_y is not None:
        hint = registry.snap_to_playable(map_slug, lineup.origin_hint_x, lineup.origin_hint_y, max_radius_pct=5.0)
        if origin_anchor is None or _dist(hint, origin_anchor) <= 26.0:
            origin_xy = hint
            origin_method = "gemini_hint"
    if origin_xy is None:
        origin_xy = origin_anchor or registry.snap_to_playable(map_slug, 50.0, 62.0, max_radius_pct=20.0)
        origin_method = "callout_fallback"

    # ── Target pin fusion ─────────────────────────────────────────────────────
    target_method = "callout_fallback"
    target_xy: Optional[Tuple[float, float]] = None
    if cv_target is not None and cv_target_score >= cv_min_score:
        consistent_with_gemini = g_target is None or _dist(cv_target, g_target) <= 20.0
        consistent_with_callout = target_anchor is None or _dist(cv_target, target_anchor) <= 26.0
        if consistent_with_gemini and consistent_with_callout:
            target_xy = cv_target
            target_method = "cv_snapped"
            reason_parts.append(f"Target OpenCV recon-ping snapped (score={cv_target_score:.2f}).")

    if target_xy is None and g_target is not None:
        target_xy = g_target
        target_method = "gemini_grid"
    elif target_xy is None and lineup.target_hint_x is not None and lineup.target_hint_y is not None:
        hint_t = registry.snap_to_playable(map_slug, lineup.target_hint_x, lineup.target_hint_y, max_radius_pct=5.0)
        if target_anchor is None or _dist(hint_t, target_anchor) <= 26.0:
            target_xy = hint_t
            target_method = "gemini_hint"
    if target_xy is None:
        target_xy = target_anchor or registry.snap_to_playable(map_slug, 50.0, 34.0, max_radius_pct=20.0)
        target_method = "callout_fallback"

    # Prevent degenerate identical origin & target pins (offset slightly along playable floor)
    if _dist(origin_xy, target_xy) < 1.2:
        tx = min(95.0, target_xy[0] + 3.0)
        target_xy = registry.snap_to_playable(map_slug, tx, target_xy[1], max_radius_pct=6.0)

    if origin_method == "cv_snapped" or target_method == "cv_snapped":
        overall_method = "cv_snapped"
    elif "gemini_grid" in {origin_method, target_method}:
        overall_method = "gemini_grid"
    elif "gemini_hint" in {origin_method, target_method}:
        overall_method = "gemini_hint"
    else:
        overall_method = "callout_fallback"

    best_cv = round(max(cv_origin_score, cv_target_score), 3)
    return origin_xy, target_xy, overall_method, best_cv, " ".join(reason_parts)[:360]


def scan_single_video(
    *,
    url: str,
    settings: Settings,
    db: Database,
    registry: MapRegistry,
    agent_focus: str = "sova",
    map_hint: Optional[str] = None,
    force: bool = False,
    on_progress: Optional[ProgressCb] = None,
) -> ScanSummary:
    """Runs the complete scan + frame extraction + OpenCV/Gemini localization pipeline."""

    def report(stage: str, pct: int, msg: str) -> None:
        logger.info("[%d%%] %s — %s", pct, stage, msg)
        if on_progress:
            on_progress(stage, pct, msg)

    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add your free Google AI Studio key in AI Scanner Settings (or .env)."
        )

    settings.ensure_dirs()
    vid_guess = extract_youtube_id(url)
    if vid_guess and not force and db.is_video_scanned(vid_guess):
        return ScanSummary(
            video_id=vid_guess,
            video_title=vid_guess,
            skipped=True,
            note="Already scanned (enable Force Re-scan to scan again).",
        )

    report("Fetching YouTube metadata", 8, f"Reading info, chapters & captions for {url}")
    meta = fetch_video_metadata(
        settings.yt_dlp_bin,
        url,
        tmp_dir=settings.tmp_dir,
        include_subtitles=True,
    )
    if not force and db.is_video_scanned(meta.video_id):
        return ScanSummary(
            video_id=meta.video_id,
            video_title=meta.title,
            skipped=True,
            note="Already scanned previously.",
        )
    if meta.is_live:
        raise RuntimeError("Cannot scan an active livestream.")
    if meta.duration_sec > settings.max_video_duration_sec:
        raise RuntimeError(
            f"Video is {meta.duration_sec // 60}m long (max allowed is {settings.max_video_duration_sec // 60}m)."
        )

    analyzer = GeminiAnalyzer(settings.gemini_api_key, settings.gemini_model)
    work_dir = settings.tmp_dir / f"work_{meta.video_id}_{secrets.token_hex(3)}"
    work_dir.mkdir(parents=True, exist_ok=True)
    video_file: Optional[Path] = None

    try:
        # ── Pass 1: Gemini Video Scan ─────────────────────────────────────────
        report(
            "AI scanning YouTube video",
            22,
            f"Pass 1 ({analyzer.model}): scanning '{meta.title[:60]}' ({meta.duration_sec}s)...",
        )
        try:
            scan_res = analyzer.scan_youtube_video(
                meta=meta,
                registry=registry,
                agent_focus=agent_focus,
                map_hint=map_hint,
            )
        except Exception as direct_exc:
            err_s = str(direct_exc)
            err_up = err_s.upper()
            # If a pinned model was deprecated (404 NOT_FOUND), auto-retry once with gemini-flash-latest
            if ("404" in err_up or "NOT_FOUND" in err_up) and analyzer.model != "gemini-flash-latest":
                report(
                    "Switching to gemini-flash-latest",
                    25,
                    f"Model '{analyzer.model}' returned 404; retrying Pass 1 with 'gemini-flash-latest'...",
                )
                analyzer.model = "gemini-flash-latest"
                try:
                    scan_res = analyzer.scan_youtube_video(
                        meta=meta,
                        registry=registry,
                        agent_focus=agent_focus,
                        map_hint=map_hint,
                    )
                except Exception as retry_exc:
                    direct_exc = retry_exc
                    err_s = str(retry_exc)
                    err_up = err_s.upper()
                else:
                    direct_exc = None  # type: ignore[assignment]

            if direct_exc is not None:
                # Never waste bandwidth downloading a 720p video on auth, quota, or missing-model errors
                if any(k in err_up for k in ("401", "403", "API_KEY_INVALID", "PERMISSION_DENIED", "429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")):
                    raise RuntimeError(f"Gemini API error ({analyzer.model}): {err_s[:320]}") from direct_exc

                report(
                    "Downloading video (fallback)",
                    30,
                    f"Direct YouTube URI failed ({err_s[:90]}); downloading <=720p for contact-sheet scan...",
                )
                video_file = download_video_for_frames(
                    settings.yt_dlp_bin,
                    meta.url,
                    meta.video_id,
                    work_dir,
                    max_mb=settings.max_download_mb,
                )
                sheets = build_contact_sheets(
                    settings.ffmpeg_bin,
                    video_file,
                    meta.duration_sec,
                    work_dir,
                )
                if not sheets:
                    raise RuntimeError(f"Both direct scan and frame fallback failed: {direct_exc}") from direct_exc
                report("AI scanning contact sheets", 42, f"Analyzing {len(sheets)} timestamped contact sheets...")
                scan_res = analyzer.scan_youtube_video(
                    meta=meta,
                    registry=registry,
                    agent_focus=agent_focus,
                    map_hint=map_hint,
                    fallback_sheets=sheets,
                )

        primary_map = registry.normalize_map_slug(scan_res.primary_map) or registry.normalize_map_slug(map_hint)
        # Filter viable lineups
        focus_clean = (agent_focus or "sova").strip().lower()
        candidates: List[Tuple[ExtractedLineup, str, str]] = []
        for lu in scan_res.lineups:
            if lu.confidence < settings.min_lineup_confidence:
                continue
            mslug = registry.normalize_map_slug(lu.map_slug) or primary_map
            if not mslug:
                # Try inferring map name from video title
                mslug = registry.normalize_map_slug(meta.title)
            if not mslug:
                continue
            ag = _normalize_agent(lu.agent)
            if focus_clean != "auto" and ag != focus_clean:
                continue
            candidates.append((lu, mslug, ag))

        if not scan_res.is_valorant_lineup_video or not candidates:
            db.upsert_video(
                {
                    "video_id": meta.video_id,
                    "url": meta.url,
                    "title": meta.title,
                    "channel": meta.channel,
                    "channel_url": meta.channel_url,
                    "duration_sec": meta.duration_sec,
                    "upload_date": meta.upload_date,
                    "thumbnail": meta.thumbnail,
                    "primary_map": primary_map or "unknown",
                    "primary_agent": _normalize_agent(scan_res.primary_agent),
                    "summary": scan_res.summary,
                    "status": "no_lineups",
                    "lineups_found": 0,
                }
            )
            report("Finished (no matching lineups)", 100, f"No qualifying {focus_clean} lineups detected.")
            return ScanSummary(
                video_id=meta.video_id,
                video_title=meta.title,
                lineups_added=0,
                note=scan_res.summary or "No qualifying lineups detected.",
            )

        # If force re-scan, wipe old lineups for this video first to keep clean IDs & frames
        if force:
            db.delete_video(meta.video_id, delete_lineups=True)

        # ── Step 3: Download video once for crisp keyframes + OpenCV minimap ──
        if video_file is None:
            report(
                "Downloading video for frames",
                48,
                f"Found {len(candidates)} lineup(s)! Fetching <=720p stream for Stand/Aim/Land crops & OpenCV...",
            )
            try:
                video_file = download_video_for_frames(
                    settings.yt_dlp_bin,
                    meta.url,
                    meta.video_id,
                    work_dir,
                    max_mb=settings.max_download_mb,
                )
            except Exception as dl_exc:
                logger.warning("Video download skipped (%s); continuing with grid/callout pins.", dl_exc)
                report(
                    "Frame download skipped",
                    56,
                    f"Could not download video ({str(dl_exc)[:80]}); using Gemini/callout pins & YouTube clip embed.",
                )

        # ── Step 4 & 5: Extract frames, OpenCV minimap snap, Gemini Pass 2 ───
        added_ids: List[str] = []
        total = len(candidates)
        for idx, (lu, mslug, ag) in enumerate(candidates):
            pct = 58 + int(((idx + 1) / max(1, total)) * 38)
            report(
                f"Localizing lineup {idx + 1}/{total}",
                min(96, pct),
                f"[{mslug.upper()} · {ag.upper()}] {lu.title[:55]}",
            )

            # Skip near-duplicate timestamps inside the same video
            if not force and db.find_duplicate_lineup(meta.video_id, lu.aim_sec, window_sec=3.0):
                continue

            lid = _make_lineup_id(mslug, ag, meta.video_id, idx)
            frames = None
            if video_file is not None and video_file.exists():
                frames = extract_lineup_frames(
                    settings.ffmpeg_bin,
                    video_file,
                    lid,
                    lu.stand_sec,
                    lu.aim_sec,
                    lu.land_sec,
                    meta.duration_sec,
                    settings.frames_dir,
                    work_dir,
                )

            cv_origin = None
            cv_origin_score = 0.0
            cv_target = None
            cv_target_score = 0.0
            if settings.enable_cv_minimap and frames is not None and frames.stand_minimap_jpg:
                cv_res = localize_from_minimap_crops(
                    registry,
                    mslug,
                    frames.stand_minimap_jpg,
                    frames.land_minimap_jpg,
                    min_score=settings.cv_snap_min_score,
                )
                cv_origin = cv_res.origin_xy
                cv_origin_score = cv_res.origin_score
                cv_target = cv_res.target_xy
                cv_target_score = cv_res.target_score

            # Cross-check Sova bow HUD charges & bounces
            charges = lu.charges
            bounces = lu.bounces
            if ag == "sova" and frames is not None and frames.aim_full_jpg:
                hud = read_sova_bow_hud(frames.aim_full_jpg)
                if charges is None and hud.charges is not None:
                    charges = hud.charges
                if bounces is None and hud.bounces is not None:
                    bounces = hud.bounces

            # Pass 2 Gemini annotated-grid localization (handles rotated minimaps & hidden minimaps!)
            pass2: Optional[PinCalibrationResult] = None
            if settings.enable_gemini_pass2_pin and (frames is not None or lu.origin_hint_x is None):
                pass2 = analyzer.calibrate_pins_with_grid(
                    map_slug=mslug,
                    lineup=lu,
                    registry=registry,
                    stand_frame=frames.stand_full_jpg if frames else None,
                    stand_minimap=frames.stand_minimap_jpg if frames else None,
                    aim_frame=frames.aim_full_jpg if frames else None,
                    land_frame=frames.land_full_jpg if frames else None,
                    land_minimap=frames.land_minimap_jpg if frames else None,
                )
                if pass2 is not None and ag == "sova":
                    if charges is None and pass2.detected_charges is not None:
                        charges = pass2.detected_charges
                    if bounces is None and pass2.detected_bounces is not None:
                        bounces = pass2.detected_bounces

            origin_xy, target_xy, pin_method, cv_score, reasoning = fuse_pin_coordinates(
                registry=registry,
                map_slug=mslug,
                lineup=lu,
                cv_origin=cv_origin,
                cv_origin_score=cv_origin_score,
                cv_target=cv_target,
                cv_target_score=cv_target_score,
                pass2=pass2,
                cv_min_score=settings.cv_snap_min_score,
            )

            dur_f = float(meta.duration_sec) if meta.duration_sec > 0 else 1e6
            clip_start = max(0.0, min(lu.clip_start_sec, dur_f))
            clip_end = max(clip_start + 3.0, min(lu.clip_end_sec, dur_f))

            db.upsert_lineup(
                {
                    "id": lid,
                    "video_id": meta.video_id,
                    "title": lu.title.strip()[:120],
                    "agent": ag,
                    "map": mslug,
                    "ability": lu.ability,
                    "side": lu.side,
                    "image": f"map_backgrounds/{mslug}.jpg",
                    "target": [target_xy[0], target_xy[1]],
                    "origin": [origin_xy[0], origin_xy[1]],
                    "origin_callout": lu.origin_callout.strip()[:60],
                    "target_callout": lu.target_callout.strip()[:60],
                    "charges": charges,
                    "bounces": bounces,
                    "throw_type": lu.throw_type,
                    "desc": lu.desc.strip()[:600],
                    "vid": meta.url,
                    "channel": meta.channel[:80],
                    "clip_start_sec": clip_start,
                    "clip_end_sec": clip_end if clip_end < dur_f else None,
                    "stand_sec": max(0.0, min(lu.stand_sec, dur_f)),
                    "aim_sec": max(0.0, min(lu.aim_sec, dur_f)),
                    "land_sec": max(0.0, min(lu.land_sec, dur_f)),
                    "has_stand_frame": bool(frames and frames.stand_webp),
                    "has_aim_frame": bool(frames and frames.aim_webp),
                    "has_land_frame": bool(frames and frames.land_webp),
                    "confidence": lu.confidence,
                    "pin_method": pin_method,
                    "cv_score": cv_score,
                    "pin_reasoning": reasoning,
                    "verified": False,
                    "status": "published",  # Auto-publish directly onto the live map!
                }
            )
            added_ids.append(lid)

        db.upsert_video(
            {
                "video_id": meta.video_id,
                "url": meta.url,
                "title": meta.title,
                "channel": meta.channel,
                "channel_url": meta.channel_url,
                "duration_sec": meta.duration_sec,
                "upload_date": meta.upload_date,
                "thumbnail": meta.thumbnail,
                "primary_map": primary_map or (candidates[0][1] if candidates else "unknown"),
                "primary_agent": _normalize_agent(scan_res.primary_agent),
                "summary": scan_res.summary,
                "status": "scanned",
                "lineups_found": len(added_ids),
            }
        )
        report("Published", 100, f"Published {len(added_ids)} lineup(s) live to the map!")
        return ScanSummary(
            video_id=meta.video_id,
            video_title=meta.title,
            lineups_added=len(added_ids),
            lineup_ids=added_ids,
            note=scan_res.summary,
        )
    finally:
        # Always remove temporary video & unoptimized JPEG crops to protect Pi SD card
        shutil.rmtree(work_dir, ignore_errors=True)
