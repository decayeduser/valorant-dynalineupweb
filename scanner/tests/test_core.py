"""Automated unit & integration tests for ValoLineup AI v3 backend."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanner.app import create_app
from scanner.config import REPO_ROOT, Settings
from scanner.db import Database, compute_lineup_quality_score
from scanner.frame_extractor import enforce_clips_storage_budget
from scanner.minimap_localizer import HAS_CV2, MapRegistry, localize_from_minimap_crops
from scanner.models import ExtractedLineup, PinCalibrationResult
from scanner.pipeline import fuse_pin_coordinates, is_video_outdated_for_map
from scanner.yt_fetcher import _parse_vtt_compact, extract_youtube_id, is_playlist_url


def test_youtube_url_parsing() -> None:
    assert extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://youtu.be/abcDEF123_-?si=xyz") == "abcDEF123_-"
    assert extract_youtube_id("https://www.youtube.com/shorts/a1B2c3D4e5F") == "a1B2c3D4e5F"
    assert extract_youtube_id("https://www.youtube.com/embed/a1B2c3D4e5F?start=10") == "a1B2c3D4e5F"
    assert extract_youtube_id("https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert is_playlist_url("https://www.youtube.com/playlist?list=PL123456") is True
    assert is_playlist_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123") is False


def test_vtt_parser_compacts_duplicates() -> None:
    raw = """WEBVTT
Kind: captions
Language: en

00:00:05.000 --> 00:00:07.000
Stand in <c>A Lobby</c> corner

00:00:07.000 --> 00:00:09.000
Stand in A Lobby corner

00:01:02.500 --> 00:01:05.000
Two bounces full charge
"""
    parsed = _parse_vtt_compact(raw)
    assert "[0:05] Stand in A Lobby corner" in parsed
    assert parsed.count("Stand in A Lobby corner") == 1
    assert "[1:02] Two bounces full charge" in parsed


def test_map_registry_callouts_reworks_and_grid(tmp_path: Path) -> None:
    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    assert "ascent" in reg.valid_slugs()
    assert "corrode" in reg.valid_slugs()
    assert len(reg.valid_slugs()) >= 12

    # Freshness gate checks against map rework dates
    old, rw = is_video_outdated_for_map(reg, "breeze", "20230510")
    assert old is True and rw == "20240430"
    fresh, _ = is_video_outdated_for_map(reg, "breeze", "20250815")
    assert fresh is False

    xy = reg.lookup_callout_xy("ascent", "A Lobby")
    assert xy is not None
    assert 5.0 <= xy[0] <= 95.0 and 5.0 <= xy[1] <= 95.0

    grid = reg.get_annotated_map_image("ascent")
    assert grid is not None and grid.exists() and grid.stat().st_size > 20_000


@pytest.mark.skipif(not HAS_CV2, reason="opencv-python-headless not installed")
def test_opencv_minimap_localizer_synthetic_crop(tmp_path: Path) -> None:
    import cv2
    import numpy as np
    from PIL import Image

    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    with Image.open(REPO_ROOT / "maps" / "ascent.png") as raw:
        rgba = np.array(raw.convert("RGBA").resize((512, 512)))
    canvas = np.full((512, 512, 3), 24, dtype=np.uint8)
    alpha = rgba[:, :, 3] > 96
    canvas[alpha] = (155, 160, 165)
    rot90 = cv2.rotate(canvas, cv2.ROTATE_90_CLOCKWISE)
    orig_x, orig_y = 0.58, 0.22
    rx, ry = int((1.0 - orig_y) * 512), int(orig_x * 512)
    cv2.circle(rot90, (rx, ry), 5, (0, 240, 255), -1)

    crop = np.full((320, 320, 3), 18, dtype=np.uint8)
    mm = cv2.resize(rot90, (260, 260))
    crop[18:278, 12:272] = mm
    crop_path = tmp_path / "stand_mm.jpg"
    cv2.imwrite(str(crop_path), crop)

    res = localize_from_minimap_crops(reg, "ascent", crop_path, min_score=0.25)
    assert res.origin_xy is not None
    assert res.origin_score >= 0.35
    assert abs(res.origin_xy[0] - orig_x * 100.0) < 12.0
    assert abs(res.origin_xy[1] - orig_y * 100.0) < 12.0


def test_pin_fusion_rejects_outlier_cv_match(tmp_path: Path) -> None:
    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    lu = ExtractedLineup(
        title="A Lobby to A Site Gen",
        map_slug="ascent",
        agent="sova",
        ability="recon_bolt",
        side="attack",
        charges=2,
        bounces=1,
        throw_type="standing",
        clip_start_sec=0,
        stand_sec=2,
        aim_sec=5,
        release_sec=6,
        land_sec=10,
        clip_end_sec=12,
        origin_callout="A Lobby",
        target_callout="A Site",
        desc="Stand corner, 2 bars 1 bounce.",
        confidence=0.9,
    )
    pass2 = PinCalibrationResult(
        origin_x=60.0,
        origin_y=26.0,
        target_x=31.0,
        target_y=16.0,
        origin_confidence=0.88,
        target_confidence=0.86,
        minimap_visible=True,
        reasoning="Aligned to A Lobby and A Site grid.",
    )
    ox_y, tx_y, method, _, _ = fuse_pin_coordinates(
        registry=reg,
        map_slug="ascent",
        lineup=lu,
        cv_origin=(90.0, 90.0),
        cv_origin_score=0.41,
        cv_target=None,
        cv_target_score=0.0,
        pass2=pass2,
        cv_min_score=0.34,
    )
    assert method == "gemini_grid"
    assert abs(ox_y[0] - 60.0) <= 6.0 and abs(ox_y[1] - 26.0) <= 6.0


def test_cross_video_dedup_and_quality_comparison(tmp_path: Path) -> None:
    db = Database(tmp_path / "dedup.db", tmp_path / "frames", tmp_path / "clips")
    older = db.upsert_lineup(
        {
            "id": "ascent-sova-vidold-1",
            "video_id": "vidold11111",
            "title": "Old A Lobby Recon",
            "agent": "sova",
            "map": "ascent",
            "ability": "recon_bolt",
            "target": [30.0, 18.0],
            "origin": [61.0, 27.0],
            "origin_callout": "A Lobby",
            "target_callout": "A Site",
            "vid": "https://www.youtube.com/watch?v=vidold11111",
            "video_upload_date": "20230501",
            "pin_method": "callout_fallback",
            "confidence": 0.72,
        }
    )
    # Candidate from a DIFFERENT video with nearby origin & target must match!
    dup = db.find_cross_video_duplicate(
        map_slug="ascent",
        agent="sova",
        ability="recon_bolt",
        origin_xy=(62.5, 28.2),
        target_xy=(31.2, 19.0),
        origin_callout="A Lobby",
        target_callout="A Site",
    )
    assert dup is not None and dup["id"] == older["id"]

    # Different ability (shock dart) at same spot must NOT collide with recon bolt
    no_dup = db.find_cross_video_duplicate(
        map_slug="ascent",
        agent="sova",
        ability="shock_dart",
        origin_xy=(62.5, 28.2),
        target_xy=(31.2, 19.0),
    )
    assert no_dup is None

    # Newer + CV-snapped + clipped version beats older callout estimate
    newer_candidate = {
        "verified": False,
        "pin_method": "cv_snapped",
        "cv_score": 0.72,
        "has_clip": True,
        "has_aim_frame": True,
        "confidence": 0.90,
        "video_upload_date": "20260301",
    }
    assert compute_lineup_quality_score(newer_candidate) > compute_lineup_quality_score(older)


def test_clips_storage_budget_prunes_oldest(tmp_path: Path) -> None:
    cdir = tmp_path / "clips"
    cdir.mkdir()
    for i in range(3):
        p = cdir / f"c{i}.mp4"
        p.write_bytes(b"0" * (600 * 1024))  # 0.6 MB each -> 1.8 MB total
    removed = enforce_clips_storage_budget(cdir, max_mb=1)
    assert removed >= 1
    assert len(list(cdir.glob("*.mp4"))) <= 2


def test_api_admin_gates_and_crud(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_token="test-secret-token",
        gemini_api_key="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        # Scanner telemetry endpoints must be gated from public visitors
        assert client.get("/api/stats").status_code == 401
        assert client.get("/api/jobs").status_code == 401
        assert client.get("/api/videos").status_code == 401

        headers = {"X-Admin-Token": "test-secret-token"}
        assert client.get("/api/stats", headers=headers).status_code == 200

        created = client.post(
            "/api/lineups",
            headers=headers,
            json={
                "title": "A Lobby God Recon",
                "map": "ascent",
                "agent": "sova",
                "ability": "recon_bolt",
                "side": "attack",
                "charges": 2,
                "bounces": 1,
                "target": [30.5, 18.2],
                "origin": [60.1, 26.4],
                "origin_callout": "A Lobby",
                "target_callout": "A Site",
                "vid": "https://youtu.be/dQw4w9WgXcQ",
                "clip_start_sec": 14,
                "clip_end_sec": 29,
                "desc": "Aim between belltower arch and cloud.",
            },
        )
        assert created.status_code == 200
        lid = created.json()["id"]

        patched = client.patch(
            f"/api/lineups/{lid}",
            headers=headers,
            json={"target": [32.0, 19.5], "origin": [58.5, 25.0], "charges": 3, "verified": True},
        )
        assert patched.status_code == 200
        assert patched.json()["target"] == [32.0, 19.5]
        assert patched.json()["origin"] == [58.5, 25.0]
        assert patched.json()["pin_method"] == "manual"

        assert client.delete(f"/api/lineups/{lid}", headers=headers).status_code == 200
        assert client.get("/api/lineups").json()["count"] == 0
