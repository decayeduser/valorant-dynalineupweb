"""
Upgraded YouTube Lineup Scanning Pipeline:
  1. yt-dlp metadata, chapters & captions
  2. Per-map Latest Rework Freshness Gate (blocks outdated pre-rework lineups!)
  3. Pass 1 via Multi-Provider Free/Cloud AI Router (Gemini -> OpenRouter -> Groq)
  4. Bounded <=720p download -> ffmpeg Stand/Aim/Land .webp + top-left minimap crops
  5. Hybrid OpenCV Minimap Snap + Pass 2 Gridded Map Calibration + Sova HUD cross-check
  6. Cross-Video Duplicate Comparison (keeps/upgrades the newer, higher-quality lineup!)
  7. ffmpeg Clip Chopper -> crisp looping 8-24s /clips/<id>.mp4 with SD-card storage cap
"""

from __future__ import annotations

import logging
import math
import re
import secrets
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .ai_router import MultiProviderRouter
from .config import Settings, VALID_AGENTS
from .db import Database, compute_lineup_quality_score
from .frame_extractor import (
    build_contact_sheets,
    chop_lineup_clip,
    enforce_clips_storage_budget,
    extract_lineup_frames,
)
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
    lineups_upgraded: int = 0
    lineups_deduped: int = 0
    lineups_outdated: int = 0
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


def is_video_outdated_for_map(registry: MapRegistry, map_slug: str, upload_date: str) -> Tuple[bool, str]:
    """
    Returns (is_outdated, rework_date_yyyymmdd).
    Compares YouTube upload_date (YYYYMMDD) against the map's latest major Riot rework date.
    """
    if not upload_date or len(upload_date) < 8 or not upload_date[:8].isdigit():
        return False, ""
    info = registry.maps.get(map_slug) or {}
    rework = str(info.get("rework_date") or "").strip()
    if len(rework) == 8 and rework.isdigit():
        return upload_date[:8] < rework, rework
    return False, ""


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

    # Origin pin fusion
    origin_method = "callout_fallback"
    origin_xy: Optional[Tuple[float, float]] = None
    if cv_origin is not None and cv_origin_score >= cv_min_score:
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

    # Target pin fusion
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

    if _dist(origin_xy, target_xy) < 1.5:
        tx = min(95.0, target_xy[0] + 3.2)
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
    def report(stage: str, pct: int, msg: str) -> None:
        logger.info("[%d%%] %s — %s", pct, stage, msg)
        if on_progress:
            on_progress(stage, pct, msg)

    router = MultiProviderRouter(settings)
    if not router.has_any_provider():
        raise RuntimeError(
            "No AI vision provider configured. Add GEMINI_API_KEY, OPENROUTER_API_KEY, or GROQ_API_KEY."
        )

    settings.ensure_dirs()
    runtime_cfg = db.get_settings()
    enforce_fresh = bool(runtime_cfg.get("enforce_rework_freshness", settings.enforce_rework_freshness))
    do_chop = bool(runtime_cfg.get("enable_clip_chopping", settings.enable_clip_chopping))

    vid_guess = extract_youtube_id(url)
    if vid_guess and not force and db.is_video_scanned(vid_guess):
        return ScanSummary(
            video_id=vid_guess,
            video_title=vid_guess,
            skipped=True,
            note="Already scanned (enable Force Re-scan to scan again).",
        )

    report("Fetching YouTube metadata", 8, f"Reading info, upload date, chapters & captions for {url}")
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

    # Pre-scan freshness gate if map is known from hint or title
    inferred_map = registry.normalize_map_slug(map_hint) or registry.normalize_map_slug(meta.title)
    if enforce_fresh and not force and inferred_map:
        outdated, rework_dt = is_video_outdated_for_map(registry, inferred_map, meta.upload_date)
        if outdated:
            note = f"Skipped outdated {inferred_map.upper()} video ({meta.upload_date} < rework {rework_dt})."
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
                    "primary_map": inferred_map,
                    "primary_agent": _normalize_agent(agent_focus),
                    "summary": note,
                    "status": "outdated",
                    "lineups_found": 0,
                }
            )
            report("Skipped (outdated map patch)", 100, note)
            return ScanSummary(
                video_id=meta.video_id,
                video_title=meta.title,
                skipped=True,
                note=note,
            )

    work_dir = settings.tmp_dir / f"work_{meta.video_id}_{secrets.token_hex(3)}"
    work_dir.mkdir(parents=True, exist_ok=True)
    video_file: Optional[Path] = None

    def ensure_video_downloaded() -> Path:
        nonlocal video_file
        if video_file is None:
            video_file = download_video_for_frames(
                settings.yt_dlp_bin,
                meta.url,
                meta.video_id,
                work_dir,
                max_mb=settings.max_download_mb,
            )
        return video_file

    def ensure_contact_sheets() -> List[Path]:
        vf = ensure_video_downloaded()
        return build_contact_sheets(settings.ffmpeg_bin, vf, meta.duration_sec, work_dir)

    try:
        report(
            "AI scanning YouTube video",
            22,
            f"Pass 1 scanning '{meta.title[:58]}' ({meta.duration_sec}s, uploaded {meta.upload_date or 'unknown'})...",
        )
        scan_res, provider_used = router.scan_video_pass1(
            meta=meta,
            registry=registry,
            agent_focus=agent_focus,
            map_hint=map_hint,
            ensure_contact_sheets=ensure_contact_sheets,
            on_note=lambda m: report("AI scanning YouTube video", 28, m),
        )

        primary_map = registry.normalize_map_slug(scan_res.primary_map) or inferred_map
        focus_clean = (agent_focus or "sova").strip().lower()
        candidates: List[Tuple[ExtractedLineup, str, str]] = []
        outdated_count = 0

        for lu in scan_res.lineups:
            if lu.confidence < settings.min_lineup_confidence:
                continue
            mslug = registry.normalize_map_slug(lu.map_slug) or primary_map
            if not mslug:
                continue
            ag = _normalize_agent(lu.agent)
            if focus_clean != "auto" and ag != focus_clean:
                continue
            if enforce_fresh and not force:
                is_old, _ = is_video_outdated_for_map(registry, mslug, meta.upload_date)
                if is_old:
                    outdated_count += 1
                    continue
            candidates.append((lu, mslug, ag))

        if not scan_res.is_valorant_lineup_video or not candidates:
            status_val = "outdated" if outdated_count > 0 else "no_lineups"
            note = (
                f"Skipped {outdated_count} pre-rework lineup(s)."
                if outdated_count > 0
                else (scan_res.summary or "No qualifying lineups detected.")
            )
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
                    "summary": note,
                    "status": status_val,
                    "lineups_found": 0,
                }
            )
            report("Finished (nothing to publish)", 100, note)
            return ScanSummary(
                video_id=meta.video_id,
                video_title=meta.title,
                lineups_outdated=outdated_count,
                note=note,
            )

        if force:
            db.delete_video(meta.video_id, delete_lineups=True)

        # Download <=720p stream once for keyframes, OpenCV minimap matching & ffmpeg clip chopping
        if video_file is None:
            report(
                "Downloading video for clips & OpenCV",
                44,
                f"Found {len(candidates)} candidate(s) via {provider_used}! Fetching <=720p stream...",
            )
            try:
                ensure_video_downloaded()
            except Exception as dl_exc:
                logger.warning("Video download skipped (%s); continuing without frames/clips.", dl_exc)
                report(
                    "Download skipped",
                    50,
                    f"Download failed ({str(dl_exc)[:70]}); publishing with AI grid pins.",
                )

        added_ids: List[str] = []
        upgraded = 0
        deduped = 0
        total = len(candidates)

        for idx, (lu, mslug, ag) in enumerate(candidates):
            pct = 52 + int(((idx + 1) / max(1, total)) * 44)
            report(
                f"Processing lineup {idx + 1}/{total}",
                min(96, pct),
                f"[{mslug.upper()} · {ag.upper()}] {lu.title[:52]}",
            )

            if not force and db.find_duplicate_lineup(meta.video_id, lu.aim_sec, window_sec=3.0):
                deduped += 1
                continue

            # Guard against hallucinated timestamps beyond video length
            if meta.duration_sec > 10 and lu.stand_sec >= meta.duration_sec - 1.0:
                continue

            temp_lid = _make_lineup_id(mslug, ag, meta.video_id, idx)
            frames = None
            if video_file is not None and video_file.exists():
                frames = extract_lineup_frames(
                    settings.ffmpeg_bin,
                    video_file,
                    temp_lid,
                    lu.stand_sec,
                    lu.aim_sec,
                    lu.land_sec,
                    meta.duration_sec,
                    settings.frames_dir,
                    work_dir,
                    with_bursts=settings.enable_cv_minimap,
                )

            cv_origin = None
            cv_origin_score = 0.0
            cv_target = None
            cv_target_score = 0.0
            cv_agreed = 0
            cv_target_method = "none"
            if settings.enable_cv_minimap and frames is not None and (frames.stand_burst_minimaps or frames.stand_minimap_jpg):
                cv_res = localize_from_minimap_crops(
                    registry,
                    mslug,
                    frames.stand_minimap_jpg,
                    frames.land_minimap_jpg,
                    min_score=settings.cv_snap_min_score,
                    stand_burst=frames.stand_burst_minimaps,
                    land_burst=frames.land_burst_minimaps,
                )
                cv_origin = cv_res.origin_xy
                cv_origin_score = cv_res.origin_score
                cv_target = cv_res.target_xy
                cv_target_score = cv_res.target_score
                cv_agreed = cv_res.frames_agreed
                cv_target_method = cv_res.target_method

            charges = lu.charges
            bounces = lu.bounces
            if ag == "sova" and frames is not None and frames.aim_full_jpg:
                hud = read_sova_bow_hud(frames.aim_full_jpg)
                if charges is None and hud.charges is not None:
                    charges = hud.charges
                if bounces is None and hud.bounces is not None:
                    bounces = hud.bounces

            # Skip Pass 2 API call if multi-frame OpenCV already locked BOTH origin & target with high consensus!
            cv_both_locked = (
                cv_origin is not None
                and cv_target is not None
                and cv_origin_score >= 0.46
                and cv_target_score >= 0.42
                and cv_agreed >= 2
            )
            pass2: Optional[PinCalibrationResult] = None
            if settings.enable_gemini_pass2_pin and not cv_both_locked and (frames is not None or lu.origin_hint_x is None):
                if idx > 0:
                    time.sleep(1.4)  # Gentle RPM pacing to avoid free-tier 429 dropoffs
                pass2 = router.calibrate_pins_pass2(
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
            if cv_target_method != "none" and cv_target is not None:
                reasoning = (f"[CV {cv_target_method}, {cv_agreed}f] " + reasoning).strip()[:360]

            dur_f = float(meta.duration_sec) if meta.duration_sec > 0 else 1e6
            clip_start = max(0.0, min(lu.clip_start_sec, dur_f))
            clip_end = max(clip_start + 3.0, min(lu.clip_end_sec, dur_f))

            candidate_record = {
                "id": temp_lid,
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
                "video_upload_date": meta.upload_date,
                "ai_provider": provider_used,
                "clip_start_sec": clip_start,
                "clip_end_sec": clip_end if clip_end < dur_f else None,
                "stand_sec": max(0.0, min(lu.stand_sec, dur_f)),
                "aim_sec": max(0.0, min(lu.aim_sec, dur_f)),
                "land_sec": max(0.0, min(lu.land_sec, dur_f)),
                "has_stand_frame": bool(frames and frames.stand_webp),
                "has_aim_frame": bool(frames and frames.aim_webp),
                "has_land_frame": bool(frames and frames.land_webp),
                "has_clip": bool(do_chop and video_file is not None and video_file.exists()),
                "confidence": lu.confidence,
                "pin_method": pin_method,
                "cv_score": cv_score,
                "pin_reasoning": reasoning,
                "verified": False,
                "status": "published",
            }

            # ── Cross-Video Duplicate Comparison ──────────────────────────────
            existing = db.find_cross_video_duplicate(
                map_slug=mslug,
                agent=ag,
                ability=lu.ability,
                origin_xy=origin_xy,
                target_xy=target_xy,
                origin_callout=lu.origin_callout,
                target_callout=lu.target_callout,
                origin_radius=settings.dedup_origin_radius_pct,
                target_radius=settings.dedup_target_radius_pct,
            )

            target_lid = temp_lid
            if existing is not None:
                old_score = compute_lineup_quality_score(existing)
                new_score = compute_lineup_quality_score(candidate_record)
                if new_score <= old_score + 0.15:
                    # Existing lineup is equal or better — skip duplicate & record alt source!
                    shutil.rmtree(settings.frames_dir / temp_lid, ignore_errors=True)
                    db.append_alt_source(
                        existing["id"],
                        {
                            "video_id": meta.video_id,
                            "url": meta.url,
                            "channel": meta.channel[:60],
                            "start_sec": round(clip_start, 1),
                        },
                    )
                    deduped += 1
                    report(
                        f"Deduplicated {idx + 1}/{total}",
                        min(96, pct),
                        f"Skipped duplicate of '{existing['title'][:45]}' (existing score {old_score:.2f} >= new {new_score:.2f}).",
                    )
                    continue

                # Incoming lineup is meaningfully newer/better -> upgrade existing ID cleanly!
                target_lid = existing["id"]
                candidate_record["id"] = target_lid
                candidate_record["created_at"] = existing["created_at"]
                prev_alts = list(existing.get("alt_sources") or [])
                if existing.get("video_id") and existing["video_id"] != meta.video_id:
                    prev_alts.append(
                        {
                            "video_id": existing["video_id"],
                            "url": existing["vid"],
                            "channel": existing.get("channel", ""),
                            "start_sec": existing.get("clip_start_sec", 0),
                        }
                    )
                candidate_record["alt_sources"] = prev_alts[-8:]
                if target_lid != temp_lid and (settings.frames_dir / temp_lid).exists():
                    shutil.rmtree(settings.frames_dir / target_lid, ignore_errors=True)
                    (settings.frames_dir / temp_lid).rename(settings.frames_dir / target_lid)
                upgraded += 1
                report(
                    f"Upgraded lineup {idx + 1}/{total}",
                    min(96, pct),
                    f"Upgraded '{existing['title'][:42]}' (score {old_score:.2f} -> {new_score:.2f}).",
                )

            # ── Chop Short Looping MP4 Clip via ffmpeg ────────────────────────
            has_clip = False
            if do_chop and video_file is not None and video_file.exists():
                clip_dest = settings.clips_dir / f"{target_lid}.mp4"
                chopped = chop_lineup_clip(
                    settings.ffmpeg_bin,
                    video_file,
                    clip_start,
                    clip_end,
                    clip_dest,
                    duration_sec=meta.duration_sec,
                    max_clip_duration=settings.max_clip_duration_sec,
                )
                has_clip = chopped is not None
            candidate_record["has_clip"] = has_clip

            db.upsert_lineup(candidate_record)
            added_ids.append(target_lid)

        if do_chop:
            enforce_clips_storage_budget(settings.clips_dir, max_mb=settings.max_clips_storage_mb)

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
        summary_note = (
            f"Published {len(added_ids) - upgraded} new, upgraded {upgraded}, "
            f"deduped {deduped} ({provider_used})."
        )
        report("Published", 100, summary_note)
        return ScanSummary(
            video_id=meta.video_id,
            video_title=meta.title,
            lineups_added=len(added_ids),
            lineups_upgraded=upgraded,
            lineups_deduped=deduped,
            lineups_outdated=outdated_count,
            lineup_ids=added_ids,
            note=summary_note,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
