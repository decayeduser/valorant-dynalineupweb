"""Fast ffmpeg keyframe extraction, multi-frame minimap burst capture, and looping MP4 clip chopping."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from PIL import Image

logger = logging.getLogger(__name__)


@dataclass
class ExtractedFrames:
    stand_webp: Optional[Path] = None
    aim_webp: Optional[Path] = None
    land_webp: Optional[Path] = None
    stand_full_jpg: Optional[Path] = None
    aim_full_jpg: Optional[Path] = None
    land_full_jpg: Optional[Path] = None
    stand_minimap_jpg: Optional[Path] = None
    land_minimap_jpg: Optional[Path] = None
    stand_burst_minimaps: List[Path] = field(default_factory=list)
    land_burst_minimaps: List[Path] = field(default_factory=list)


def extract_single_frame(
    ffmpeg_bin: str,
    video_path: Path,
    timestamp_sec: float,
    out_path: Path,
    max_width: int = 1280,
) -> bool:
    ts = max(0.0, float(timestamp_sec))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{ts:.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        f"scale='min({max_width},iw)':-2",
        "-q:v",
        "3",
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    return proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1000


def chop_lineup_clip(
    ffmpeg_bin: str,
    video_path: Path,
    start_sec: float,
    end_sec: float,
    dest_mp4: Path,
    duration_sec: int = 0,
    max_clip_duration: float = 24.0,
) -> Optional[Path]:
    start = max(0.0, float(start_sec) - 0.4)
    raw_end = float(end_sec) + 0.6 if end_sec > start + 2.0 else start + 12.0
    if duration_sec > 2:
        raw_end = min(raw_end, float(duration_sec))
    clip_dur = max(3.0, min(max_clip_duration, raw_end - start))
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)

    for with_audio in (True, False):
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start:.2f}",
            "-i",
            str(video_path),
            "-t",
            f"{clip_dur:.2f}",
            *([] if with_audio else ["-an"]),
            "-vf",
            "scale='min(1280,iw)':-2",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "27",
            "-pix_fmt",
            "yuv420p",
            *(["-c:a", "aac", "-b:a", "96k"] if with_audio else []),
            "-movflags",
            "+faststart",
            str(dest_mp4),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
            if proc.returncode == 0 and dest_mp4.exists() and dest_mp4.stat().st_size > 20_000:
                return dest_mp4
        except Exception as exc:
            logger.warning("Clip chopping attempt (audio=%s) failed: %s", with_audio, exc)
    dest_mp4.unlink(missing_ok=True)
    return None


def enforce_clips_storage_budget(clips_dir: Path, max_mb: int = 900) -> int:
    if not clips_dir.exists() or max_mb <= 0:
        return 0
    files = sorted(
        [p for p in clips_dir.glob("*.mp4") if p.is_file()],
        key=lambda p: p.stat().st_mtime,
    )
    total_bytes = sum(p.stat().st_size for p in files)
    limit_bytes = max_mb * 1024 * 1024
    removed = 0
    for p in files:
        if total_bytes <= limit_bytes:
            break
        sz = p.stat().st_size
        p.unlink(missing_ok=True)
        total_bytes -= sz
        removed += 1
    return removed


def save_webp_thumbnail(src_jpg: Path, dest_webp: Path, max_w: int = 960, quality: int = 82) -> Path:
    dest_webp.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src_jpg) as im:
        rgb = im.convert("RGB")
        if rgb.width > max_w:
            new_h = max(2, int(rgb.height * (max_w / rgb.width)))
            rgb = rgb.resize((max_w, new_h), Image.Resampling.LANCZOS)
        rgb.save(dest_webp, format="WEBP", quality=quality, method=4)
    return dest_webp


def crop_minimap_region(src_img: Path, dest_jpg: Path) -> Optional[Path]:
    """
    Tightly crops Valorant's top-left minimap region (calibrated against live 16:9 Valorant frames:
    the circular/square minimap lives inside x: 0.4%..22%, y: 2.2%..38.5%, avoiding the callout text
    at y<2% and avoiding 3D walls beyond x>22%).
    """
    with Image.open(src_img) as im:
        w, h = im.size
        if w < 240 or h < 180:
            return None
        aspect = w / float(h)
        if aspect >= 1.25:
            x0 = int(w * 0.004)
            y0 = int(h * 0.022)
            x1 = int(w * 0.220)
            y1 = int(h * 0.390)
        else:
            x0, y0 = 0, int(h * 0.02)
            x1, y1 = int(w * 0.55), int(h * 0.32)
        crop = im.convert("RGB").crop((x0, y0, max(x0 + 48, x1), max(y0 + 48, y1)))
        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        crop.save(dest_jpg, format="JPEG", quality=93)
        return dest_jpg


def _extract_minimap_burst(
    ffmpeg_bin: str,
    video_path: Path,
    center_sec: float,
    offsets: Sequence[float],
    clamp_max: float,
    tmp_dir: Path,
    prefix: str,
) -> List[Path]:
    """Extracts a tight burst of minimap crops around center_sec for multi-frame consensus & pulse diff."""
    out: List[Path] = []
    seen_ts = set()
    for i, off in enumerate(offsets):
        ts = round(min(clamp_max, max(0.0, center_sec + off)), 2)
        if ts in seen_ts:
            continue
        seen_ts.add(ts)
        full_p = tmp_dir / f"{prefix}_b{i}.jpg"
        if extract_single_frame(ffmpeg_bin, video_path, ts, full_p, max_width=1280):
            mm = crop_minimap_region(full_p, tmp_dir / f"{prefix}_b{i}_mm.jpg")
            full_p.unlink(missing_ok=True)
            if mm is not None:
                out.append(mm)
    return out


def extract_lineup_frames(
    ffmpeg_bin: str,
    video_path: Path,
    lineup_id: str,
    stand_sec: float,
    aim_sec: float,
    land_sec: float,
    duration_sec: int,
    frames_root: Path,
    work_dir: Path,
    with_bursts: bool = True,
) -> ExtractedFrames:
    out = ExtractedFrames()
    clamp_max = max(0.0, float(duration_sec) - 0.3) if duration_sec > 1 else 1e6

    lineup_pub_dir = frames_root / lineup_id
    lineup_pub_dir.mkdir(parents=True, exist_ok=True)
    tmp_sub = work_dir / f"f_{lineup_id}"
    tmp_sub.mkdir(parents=True, exist_ok=True)

    targets: Dict[str, float] = {
        "stand": min(max(0.0, stand_sec), clamp_max),
        "aim": min(max(0.0, aim_sec), clamp_max),
        "land": min(max(0.0, land_sec), clamp_max),
    }

    for key, ts in targets.items():
        jpg = tmp_sub / f"{key}.jpg"
        ok = extract_single_frame(ffmpeg_bin, video_path, ts, jpg, max_width=1280)
        if not ok and ts > 0.5:
            ok = extract_single_frame(ffmpeg_bin, video_path, max(0.0, ts - 0.5), jpg, max_width=1280)
        if not ok:
            continue
        webp = save_webp_thumbnail(jpg, lineup_pub_dir / f"{key}.webp")
        setattr(out, f"{key}_full_jpg", jpg)
        setattr(out, f"{key}_webp", webp)
        if key in {"stand", "land"}:
            mm = crop_minimap_region(jpg, tmp_sub / f"{key}_minimap.jpg")
            setattr(out, f"{key}_minimap_jpg", mm)

    if with_bursts:
        # Multi-frame bursts around stand_sec (consensus) & land_sec (pulse diff + Ghost-mode tracking)
        stand_burst = _extract_minimap_burst(
            ffmpeg_bin, video_path, targets["stand"], (-0.8, -0.35, 0.35, 0.8), clamp_max, tmp_sub, "stand"
        )
        if out.stand_minimap_jpg:
            stand_burst.insert(len(stand_burst) // 2, out.stand_minimap_jpg)
        out.stand_burst_minimaps = stand_burst

        land_burst = _extract_minimap_burst(
            ffmpeg_bin, video_path, targets["land"], (-1.4, -0.8, -0.35, 0.4, 0.9, 1.4), clamp_max, tmp_sub, "land"
        )
        if out.land_minimap_jpg:
            land_burst.insert(len(land_burst) // 2, out.land_minimap_jpg)
        out.land_burst_minimaps = land_burst

    return out


def build_contact_sheets(
    ffmpeg_bin: str,
    video_path: Path,
    duration_sec: int,
    work_dir: Path,
    max_sheets: int = 4,
    cols: int = 4,
    rows: int = 4,
) -> List[Path]:
    from PIL import ImageDraw

    total_slots = max_sheets * cols * rows
    dur = max(4.0, float(duration_sec or 60))
    step = max(1.5, dur / float(total_slots))
    timestamps = []
    t = 0.5
    while t < dur - 0.2 and len(timestamps) < total_slots:
        timestamps.append(t)
        t += step

    tile_w, tile_h = 320, 180
    tiles: List[tuple[float, Path]] = []
    sheet_tmp = work_dir / "sheets_raw"
    sheet_tmp.mkdir(parents=True, exist_ok=True)
    for idx, ts in enumerate(timestamps):
        p = sheet_tmp / f"t_{idx:03d}.jpg"
        if extract_single_frame(ffmpeg_bin, video_path, ts, p, max_width=tile_w):
            tiles.append((ts, p))

    sheets: List[Path] = []
    per_sheet = cols * rows
    for s_idx in range(0, len(tiles), per_sheet):
        chunk = tiles[s_idx : s_idx + per_sheet]
        canvas = Image.new("RGB", (cols * tile_w, rows * tile_h), (12, 12, 14))
        draw = ImageDraw.Draw(canvas)
        for i, (ts, p) in enumerate(chunk):
            r, c = divmod(i, cols)
            with Image.open(p) as im:
                rgb = im.convert("RGB").resize((tile_w, tile_h), Image.Resampling.BILINEAR)
                canvas.paste(rgb, (c * tile_w, r * tile_h))
            label = f"{int(ts) // 60:02d}:{int(ts) % 60:02d}"
            x0, y0 = c * tile_w + 4, r * tile_h + 4
            draw.rectangle([x0, y0, x0 + 54, y0 + 18], fill=(0, 0, 0))
            draw.text((x0 + 5, y0 + 3), label, fill=(255, 220, 80))
        out_p = work_dir / f"sheet_{len(sheets)}.jpg"
        canvas.save(out_p, format="JPEG", quality=82)
        sheets.append(out_p)
    return sheets
