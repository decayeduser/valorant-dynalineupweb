"""Automated unit & integration tests for ValoLineup AI backend."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanner.app import create_app
from scanner.config import REPO_ROOT, Settings
from scanner.db import Database
from scanner.minimap_localizer import HAS_CV2, MapRegistry, localize_from_minimap_crops
from scanner.models import ExtractedLineup, PinCalibrationResult
from scanner.pipeline import fuse_pin_coordinates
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


def test_map_registry_callouts_and_annotated_grid(tmp_path: Path) -> None:
    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    assert "ascent" in reg.valid_slugs()
    assert "bind" in reg.valid_slugs()
    assert len(reg.valid_slugs()) >= 12
    assert reg.normalize_map_slug("Ascent") == "ascent"
    assert reg.normalize_map_slug("BEST SOVA BIND LINEUPS") == "bind"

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
    # Build a synthetic fixed-orientation minimap crop from ascent.png with a yellow player marker
    with Image.open(REPO_ROOT / "maps" / "ascent.png") as raw:
        rgba = np.array(raw.convert("RGBA").resize((512, 512)))
    canvas = np.full((512, 512, 3), 24, dtype=np.uint8)
    alpha = rgba[:, :, 3] > 96
    canvas[alpha] = (155, 160, 165)
    # Rotate 90° CW like Valorant's in-game Attacker-side fixed minimap, then crop full map box
    rot90 = cv2.rotate(canvas, cv2.ROTATE_90_CLOCKWISE)
    # Place bright yellow local player chevron at known location on playable floor (orig u=0.58, v=0.22 -> rot90 x=1-0.22, y=0.58)
    orig_x, orig_y = 0.58, 0.22
    rx, ry = int((1.0 - orig_y) * 512), int(orig_x * 512)
    cv2.circle(rot90, (rx, ry), 5, (0, 240, 255), -1)  # BGR bright yellow

    # Embed into a simulated top-left screenshot crop
    crop = np.full((320, 320, 3), 18, dtype=np.uint8)
    mm = cv2.resize(rot90, (260, 260))
    crop[18:278, 12:272] = mm
    crop_path = tmp_path / "stand_mm.jpg"
    cv2.imwrite(str(crop_path), crop)

    res = localize_from_minimap_crops(reg, "ascent", crop_path, min_score=0.25)
    assert res.origin_xy is not None
    assert res.origin_score >= 0.35
    # Verify recovery is reasonably close to synthetic ground truth (within 10% map span)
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
    # Feed a wildly wrong CV coordinate (90, 90) — fusion must reject it and keep Gemini Pass 2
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
    assert abs(tx_y[0] - 31.0) <= 6.0 and abs(tx_y[1] - 16.0) <= 6.0


def test_api_auth_and_lineup_crud(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_token="test-secret-token",
        gemini_api_key="",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"
        assert h.json()["gemini_configured"] is False

        # Unauthorized create fails
        bad = client.post(
            "/api/lineups",
            json={
                "title": "Test",
                "map": "ascent",
                "agent": "sova",
                "target": [30, 18],
                "origin": [60, 26],
                "vid": "https://youtu.be/dQw4w9WgXcQ",
            },
        )
        assert bad.status_code == 401

        # Authorized create, list, patch pin, export js, delete
        headers = {"X-Admin-Token": "test-secret-token"}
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

        listed = client.get("/api/lineups?map=ascent&agent=sova")
        assert listed.status_code == 200
        assert listed.json()["count"] == 1

        patched = client.patch(
            f"/api/lineups/{lid}",
            headers=headers,
            json={"target": [32.0, 19.5], "charges": 3, "verified": True},
        )
        assert patched.status_code == 200
        assert patched.json()["target"] == [32.0, 19.5]
        assert patched.json()["charges"] == 3
        assert patched.json()["pin_method"] == "manual"

        js_resp = client.get("/api/lineups.js")
        assert js_resp.status_code == 200
        assert "A Lobby God Recon" in js_resp.text

        deleted = client.delete(f"/api/lineups/{lid}", headers=headers)
        assert deleted.status_code == 200
        assert client.get("/api/lineups").json()["count"] == 0


def test_db_dedup_window(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db", tmp_path / "frames")
    db.upsert_lineup(
        {
            "id": "ascent-sova-vid1-1",
            "video_id": "abc12345678",
            "title": "Recon 1",
            "agent": "sova",
            "map": "ascent",
            "target": [30, 20],
            "origin": [60, 30],
            "vid": "https://www.youtube.com/watch?v=abc12345678",
            "aim_sec": 42.0,
        }
    )
    assert db.find_duplicate_lineup("abc12345678", 44.0, window_sec=3.0) == "ascent-sova-vid1-1"
    assert db.find_duplicate_lineup("abc12345678", 55.0, window_sec=3.0) is None
