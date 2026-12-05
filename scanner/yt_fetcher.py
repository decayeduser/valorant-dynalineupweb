"""YouTube metadata, chapters, subtitle extraction, discovery, and bounded download via yt-dlp."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse


YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
VTT_TS_RE = re.compile(r"^\d{2}:\d{2}:\d{2}\.\d{3}\s+-->\s+\d{2}:\d{2}:\d{2}\.\d{3}")
TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class VideoMeta:
    video_id: str
    url: str
    title: str
    channel: str
    channel_url: str = ""
    duration_sec: int = 0
    upload_date: str = ""
    thumbnail: str = ""
    description: str = ""
    chapters: List[Dict[str, Any]] = field(default_factory=list)
    transcript_excerpt: str = ""
    is_live: bool = False
    is_short: bool = False


def extract_youtube_id(url: str) -> Optional[str]:
    """Parses watch?v=, youtu.be/, shorts/, embed/, and live/ YouTube URLs."""
    if not url:
        return None
    raw = url.strip()
    if YOUTUBE_ID_RE.match(raw):
        return raw
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host not in {"youtube.com", "youtu.be", "youtube-nocookie.com"}:
        return None
    if host == "youtu.be":
        cand = parsed.path.strip("/").split("/")[0]
        return cand if YOUTUBE_ID_RE.match(cand) else None
    qs = parse_qs(parsed.query)
    if "v" in qs and qs["v"]:
        cand = qs["v"][0]
        if YOUTUBE_ID_RE.match(cand):
            return cand
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live", "v"}:
        cand = parts[1]
        if YOUTUBE_ID_RE.match(cand):
            return cand
    return None


def is_playlist_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    qs = parse_qs(parsed.query)
    if "/playlist" in parsed.path and "list" in qs:
        return True
    # Only treat as playlist if there is no explicit single video ID
    return "list" in qs and extract_youtube_id(url) is None


def canonical_watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _run_ytdlp(yt_dlp_bin: str, args: List[str], timeout: int = 90) -> subprocess.CompletedProcess[str]:
    cmd = [yt_dlp_bin, "--no-warnings", "--no-color", *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def expand_playlist_urls(yt_dlp_bin: str, url: str, limit: int = 5) -> List[str]:
    """Expands a YouTube playlist or channel /videos URL into individual watch URLs."""
    proc = _run_ytdlp(
        yt_dlp_bin,
        ["--flat-playlist", "--dump-single-json", "--playlist-end", str(limit), url],
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp playlist expansion failed: {proc.stderr.strip()[:300]}")
    payload = json.loads(proc.stdout)
    entries = payload.get("entries") or []
    out: List[str] = []
    for entry in entries:
        vid = entry.get("id")
        if vid and YOUTUBE_ID_RE.match(str(vid)):
            out.append(canonical_watch_url(str(vid)))
        elif entry.get("url"):
            parsed_id = extract_youtube_id(str(entry["url"]))
            if parsed_id:
                out.append(canonical_watch_url(parsed_id))
        if len(out) >= limit:
            break
    return out


def discover_videos(
    yt_dlp_bin: str,
    query: str,
    search_pool: int = 12,
    max_duration_sec: int = 1500,
) -> List[Dict[str, Any]]:
    """Searches YouTube via yt-dlp ytsearch and returns candidate video summaries."""
    spec = f"ytsearch{max(1, min(search_pool, 30))}:{query.strip()}"
    proc = _run_ytdlp(yt_dlp_bin, ["--flat-playlist", "--dump-single-json", spec], timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp search failed: {proc.stderr.strip()[:300]}")
    payload = json.loads(proc.stdout)
    results: List[Dict[str, Any]] = []
    for entry in payload.get("entries") or []:
        vid = str(entry.get("id") or "")
        if not YOUTUBE_ID_RE.match(vid):
            continue
        dur = int(entry.get("duration") or 0)
        live_status = str(entry.get("live_status") or "")
        if live_status in {"is_live", "is_upcoming"}:
            continue
        if dur > 0 and dur > max_duration_sec:
            continue
        if dur > 0 and dur < 10:
            continue
        results.append(
            {
                "video_id": vid,
                "url": canonical_watch_url(vid),
                "title": str(entry.get("title") or "Untitled"),
                "channel": str(entry.get("channel") or entry.get("uploader") or "Unknown"),
                "duration_sec": dur,
            }
        )
    return results


def fetch_video_metadata(
    yt_dlp_bin: str,
    url: str,
    tmp_dir: Optional[Path] = None,
    include_subtitles: bool = True,
) -> VideoMeta:
    """Fetches full video metadata, chapters, and best-effort auto-caption transcript."""
    proc = _run_ytdlp(yt_dlp_bin, ["--dump-single-json", "--no-download", url], timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"yt-dlp metadata failed: {proc.stderr.strip()[:400]}")
    info = json.loads(proc.stdout)
    vid = str(info.get("id") or extract_youtube_id(url) or "")
    if not vid:
        raise ValueError(f"Could not determine YouTube video ID for {url}")
    chapters = [
        {
            "start_sec": round(float(c.get("start_time") or 0.0), 1),
            "end_sec": round(float(c.get("end_time") or 0.0), 1),
            "title": str(c.get("title") or "").strip(),
        }
        for c in (info.get("chapters") or [])
    ]
    is_short = "/shorts/" in url.lower() or (
        int(info.get("duration") or 0) <= 65
        and int(info.get("height") or 0) > int(info.get("width") or 0)
    )
    meta = VideoMeta(
        video_id=vid,
        url=canonical_watch_url(vid),
        title=str(info.get("title") or "Untitled"),
        channel=str(info.get("channel") or info.get("uploader") or "Unknown"),
        channel_url=str(info.get("channel_url") or info.get("uploader_url") or ""),
        duration_sec=int(info.get("duration") or 0),
        upload_date=str(info.get("upload_date") or ""),
        thumbnail=str(info.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"),
        description=str(info.get("description") or "")[:3000],
        chapters=chapters,
        is_live=bool(info.get("is_live")),
        is_short=is_short,
    )

    if include_subtitles and tmp_dir is not None:
        meta.transcript_excerpt = fetch_subtitles_excerpt(yt_dlp_bin, meta.url, vid, tmp_dir)
    return meta


def fetch_subtitles_excerpt(
    yt_dlp_bin: str,
    url: str,
    video_id: str,
    tmp_dir: Path,
    max_chars: int = 4500,
) -> str:
    """Best-effort downloads English/Turkish captions as compact timestamped lines."""
    sub_dir = tmp_dir / f"subs_{video_id}"
    sub_dir.mkdir(parents=True, exist_ok=True)
    try:
        _run_ytdlp(
            yt_dlp_bin,
            [
                "--skip-download",
                "--write-sub",
                "--write-auto-sub",
                "--sub-lang",
                "en,en-US,en-GB,tr",
                "--sub-format",
                "vtt",
                "-o",
                str(sub_dir / "%(id)s.%(ext)s"),
                url,
            ],
            timeout=35,
        )
        vtt_files = sorted(sub_dir.glob("*.vtt"))
        if not vtt_files:
            return ""
        text = vtt_files[0].read_text(encoding="utf-8", errors="ignore")
        return _parse_vtt_compact(text, max_chars=max_chars)
    except Exception:
        return ""
    finally:
        shutil.rmtree(sub_dir, ignore_errors=True)


def _parse_vtt_compact(raw_vtt: str, max_chars: int = 4500) -> str:
    lines_out: List[str] = []
    cur_ts = ""
    last_clean = ""
    total = 0
    for ln in raw_vtt.splitlines():
        s = ln.strip()
        if not s or s.startswith("WEBVTT") or s.startswith("Kind:") or s.startswith("Language:"):
            continue
        if VTT_TS_RE.match(s):
            hh, mm, rest = s.split("-->")[0].strip().split(":")
            sec = int(hh) * 3600 + int(mm) * 60 + int(float(rest))
            cur_ts = f"{sec // 60}:{sec % 60:02d}"
            continue
        clean = TAG_RE.sub("", s).replace("&nbsp;", " ").strip()
        if not clean or clean == last_clean or clean.isdigit():
            continue
        last_clean = clean
        entry = f"[{cur_ts}] {clean}" if cur_ts else clean
        if total + len(entry) + 1 > max_chars:
            break
        lines_out.append(entry)
        total += len(entry) + 1
    return "\n".join(lines_out)


def download_video_for_frames(
    yt_dlp_bin: str,
    url: str,
    video_id: str,
    tmp_dir: Path,
    max_mb: int = 320,
    max_height: int = 720,
) -> Path:
    """
    Downloads a bounded <=720p video stream (video-only or muxed mp4/webm) to extract
    crisp stand/aim/land keyframes & run OpenCV minimap matching. Caller removes the file.
    """
    out_tpl = str(tmp_dir / f"vid_{video_id}.%(ext)s")
    fmt = (
        f"best[height<={max_height}][ext=mp4]/"
        f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/"
        f"best[height<={max_height}]/"
        f"bestvideo[height<={max_height}]/best"
    )
    proc = _run_ytdlp(
        yt_dlp_bin,
        [
            "-f",
            fmt,
            "--max-filesize",
            f"{max_mb}M",
            "--no-playlist",
            "--no-part",
            "-o",
            out_tpl,
            url,
        ],
        timeout=300,
    )
    matches = sorted(
        [p for p in tmp_dir.glob(f"vid_{video_id}.*") if p.is_file() and p.stat().st_size > 10_000],
        key=lambda p: p.stat().st_size,
        reverse=True,
    )
    if not matches:
        err = proc.stderr.strip()[:400] if proc.stderr else "no output file produced"
        raise RuntimeError(f"Video download failed or exceeded {max_mb}MB cap: {err}")
    return matches[0]
