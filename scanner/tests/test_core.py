"""Automated unit & integration tests for ValoLineup AI v3.1 (MM:SS + Multi-Frame CV + Ghost Mode)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanner.app import create_app
from scanner.config import REPO_ROOT, Settings
from scanner.db import Database, compute_lineup_quality_score
from scanner.frame_extractor import crop_minimap_region, enforce_clips_storage_budget
from scanner.minimap_localizer import HAS_CV2, MapRegistry, localize_from_minimap_crops
from scanner.models import ExtractedLineup, PinCalibrationResult, parse_timestamp_to_sec
from scanner.pipeline import fuse_pin_coordinates, is_video_outdated_for_map
from scanner.yt_fetcher import _parse_vtt_compact, extract_youtube_id, is_playlist_url


def test_mmss_timestamp_parsing() -> None:
    assert parse_timestamp_to_sec("00:42") == 42.0
    assert parse_timestamp_to_sec("01:59") == 119.0
    assert parse_timestamp_to_sec("02:05") == 125.0
    assert parse_timestamp_to_sec("05:14") == 314.0
    assert parse_timestamp_to_sec("1:02:10") == 3730.0
    assert parse_timestamp_to_sec(125.5) == 125.5


def test_youtube_url_parsing() -> None:
    assert extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://youtu.be/abcDEF123_-?si=xyz") == "abcDEF123_-"
    assert extract_youtube_id("https://www.youtube.com/shorts/a1B2c3D4e5F") == "a1B2c3D4e5F"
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


def test_map_registry_callouts_reworks_and_zoomed_grid(tmp_path: Path) -> None:
    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    assert "ascent" in reg.valid_slugs()
    assert "corrode" in reg.valid_slugs()

    old, rw = is_video_outdated_for_map(reg, "breeze", "20230510")
    assert old is True and rw == "20240430"
    fresh, _ = is_video_outdated_for_map(reg, "breeze", "20250815")
    assert fresh is False

    xy = reg.lookup_callout_xy("ascent", "A Lobby")
    assert xy is not None
    grid = reg.get_annotated_map_image("ascent")
    assert grid is not None and grid.exists() and grid.stat().st_size > 20_000

    zgrid = reg.render_zoomed_grid_image("ascent", xy, tmp_path / "zoom.png")
    assert zgrid is not None and zgrid.exists() and zgrid.stat().st_size > 10_000


@pytest.mark.skipif(not HAS_CV2, reason="opencv-python-headless not installed")
def test_opencv_white_player_dot_and_ghost_mode_landing(tmp_path: Path) -> None:
    import cv2
    import numpy as np
    from PIL import Image

    reg = MapRegistry(REPO_ROOT / "maps", REPO_ROOT / "scanner" / "data" / "maps_meta.json", tmp_path)
    with Image.open(REPO_ROOT / "maps" / "ascent.png") as raw:
        rgba = np.array(raw.convert("RGBA").resize((512, 512)))
    base = np.full((512, 512, 3), 24, dtype=np.uint8)
    base[rgba[:, :, 3] > 96] = (145, 148, 150)

    def make_crop(u: float, v: float, fname: str) -> Path:
        rot90 = cv2.rotate(base.copy(), cv2.ROTATE_90_CLOCKWISE)
        rx, ry = int((1.0 - v) * 512), int(u * 512)
        # Simulate Valorant default Custom-Game BRIGHT WHITE player dot + faint white vision cone
        cv2.circle(rot90, (rx, ry - 10), 16, (195, 195, 195), -1)
        cv2.circle(rot90, (rx, ry), 6, (255, 255, 255), -1)
        crop = np.full((320, 320, 3), 20, dtype=np.uint8)
        crop[18:278, 12:272] = cv2.resize(rot90, (260, 260))
        p = tmp_path / fname
        cv2.imwrite(str(p), crop)
        return p

    # Stand at A Lobby (~0.62, 0.25), then Ghost-mode fly to A Site (~0.32, 0.16)
    s1 = make_crop(0.62, 0.25, "s1.jpg")
    s2 = make_crop(0.62, 0.25, "s2.jpg")
    l1 = make_crop(0.32, 0.16, "l1.jpg")
    l2 = make_crop(0.32, 0.16, "l2.jpg")

    res = localize_from_minimap_crops(
        reg, "ascent", s1, l1, min_score=0.25, stand_burst=[s1, s2], land_burst=[l1, l2]
    )
    assert res.origin_xy is not None and res.frames_agreed >= 2
    assert abs(res.origin_xy[0] - 62.0) < 10.0 and abs(res.origin_xy[1] - 25.0) < 10.0
    assert res.target_xy is not None and res.target_method == "ghost_flyover"
    assert abs(res.target_xy[0] - 32.0) < 10.0 and abs(res.target_xy[1] - 16.0) < 10.0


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
        clip_start_time="00:10",
        stand_time="00:12",
        aim_time="00:15",
        release_time="00:16",
        land_time="00:20",
        clip_end_time="00:22",
        origin_callout="A Lobby",
        target_callout="A Site",
        desc="Stand corner, 2 bars 1 bounce.",
        confidence=0.9,
    )
    assert lu.aim_sec == 15.0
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
        (cdir / f"c{i}.mp4").write_bytes(b"0" * (600 * 1024))
    removed = enforce_clips_storage_budget(cdir, max_mb=1)
    assert removed >= 1


def test_api_admin_gates_crud_and_calibration_log(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_token="test-secret-token", gemini_api_key="")
    app = create_app(cfg)
    with TestClient(app) as client:
        assert client.get("/api/stats").status_code == 401
        headers = {"X-Admin-Token": "test-secret-token"}
        created = client.post(
            "/api/lineups",
            headers=headers,
            json={
                "title": "A Lobby God Recon",
                "map": "ascent",
                "agent": "sova",
                "target": [30.5, 18.2],
                "origin": [60.1, 26.4],
                "vid": "https://youtu.be/dQw4w9WgXcQ",
            },
        )
        assert created.status_code == 200
        lid = created.json()["id"]
        patched = client.patch(
            f"/api/lineups/{lid}",
            headers=headers,
            json={"target": [32.0, 19.5], "origin": [58.5, 25.0], "verified": True},
        )
        assert patched.status_code == 200
        cal_file = cfg.data_dir / "calibration_samples.jsonl"
        assert cal_file.exists() and lid in cal_file.read_text(encoding="utf-8")
