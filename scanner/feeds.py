"""
Dynamic Valorant News & Curated Long-Form (Zero-Shorts) Video Feed fetcher with SQLite caching.
"""

from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List

import requests

from .db import Database
from .yt_fetcher import discover_videos

logger = logging.getLogger(__name__)

TAG_RE = re.compile(r"<[^>]+>")
IMG_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)

NEWS_FEEDS = [
    ("Patch & Meta", "VLR.gg", "https://www.vlr.gg/rss"),
    ("Valorant News", "Dot Esports", "https://dotesports.com/valorant/feed"),
    ("Patch Notes", "r/VALORANT", "https://www.reddit.com/r/VALORANT/search.rss?q=flair%3A%22News%22+OR+title%3A%22Patch+Notes%22&restrict_sr=1&sort=new&t=month"),
]

CURATED_VIDEO_QUERIES = [
    ("Sova Guides", "valorant sova lineups guide 2025 2026 -shorts"),
    ("Pro Analysis", "valorant vct pro sova gameplay analysis guide 2025 2026"),
    ("Utility Meta", "valorant best lineups guide patch 2025 2026 -shorts"),
]

SHORT_PATTERNS = ("#short", "#shorts", "/shorts/", "tiktok", "edit", "montage", "clutch #")


def _clean_text(raw: str, max_len: int = 220) -> str:
    txt = html.unescape(TAG_RE.sub(" ", raw or ""))
    txt = " ".join(txt.split())
    if len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def _parse_date_iso(raw: str) -> str:
    if not raw:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    s = raw.strip()
    try:
        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_rss_or_atom(xml_bytes: bytes, category: str, source: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    root = ET.fromstring(xml_bytes)

    # RSS 2.0 <item>
    for el in root.findall(".//item")[:10]:
        title = _clean_text(el.findtext("title") or "", 130)
        link = (el.findtext("link") or "").strip()
        desc = el.findtext("description") or ""
        pub = el.findtext("pubDate") or ""
        if not title or not link:
            continue
        image = ""
        for child in el:
            tag = child.tag.lower()
            if tag.endswith("content") or tag.endswith("thumbnail") or tag.endswith("enclosure"):
                u = child.attrib.get("url") or ""
                if u.startswith("http"):
                    image = u
                    break
        if not image:
            m = IMG_RE.search(desc)
            if m and m.group(1).startswith("http"):
                image = m.group(1)
        items.append(
            {
                "title": title,
                "summary": _clean_text(desc, 200) or f"Latest update from {source}.",
                "link": link,
                "image": image or "map_backgrounds/ascent.jpg",
                "category": "Patch Notes" if "patch" in title.lower() else category,
                "source": source,
                "date": _parse_date_iso(pub),
            }
        )

    # Atom <entry>
    if not items:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for el in root.findall(".//a:entry", ns)[:10]:
            title = _clean_text(el.findtext("a:title", "", ns), 130)
            link_el = el.find("a:link", ns)
            link = (link_el.attrib.get("href") if link_el is not None else "") or ""
            summary = el.findtext("a:content", "", ns) or el.findtext("a:summary", "", ns)
            pub = el.findtext("a:updated", "", ns) or el.findtext("a:published", "", ns)
            if not title or not link:
                continue
            m = IMG_RE.search(summary)
            image = m.group(1) if (m and m.group(1).startswith("http")) else "map_backgrounds/haven.jpg"
            items.append(
                {
                    "title": title,
                    "summary": _clean_text(summary, 200) or f"Latest discussion from {source}.",
                    "link": link,
                    "image": image,
                    "category": "Patch Notes" if "patch" in title.lower() else category,
                    "source": source,
                    "date": _parse_date_iso(pub),
                }
            )
    return items


def fetch_dynamic_news(db: Database, force_refresh: bool = False) -> List[Dict[str, Any]]:
    """Returns cached live Valorant news & patch updates (3-hour SQLite cache)."""
    if not force_refresh:
        cached = db.get_cache("dynamic_news", max_age_sec=10800)
        if cached:
            return cached

    collected: List[Dict[str, Any]] = []
    headers = {"User-Agent": "ValoLineupAI/2.1 (+https://decayeduser.github.io/valorant-dynalineupweb/)"}
    for category, source, url in NEWS_FEEDS:
        try:
            r = requests.get(url, headers=headers, timeout=12)
            if r.status_code == 200 and r.content:
                collected.extend(_parse_rss_or_atom(r.content, category, source))
        except Exception as exc:
            logger.debug("News feed %s skipped: %s", source, exc)

    # Deduplicate by link & sort newest first
    seen = set()
    unique: List[Dict[str, Any]] = []
    for item in sorted(collected, key=lambda x: x["date"], reverse=True):
        if item["link"] in seen:
            continue
        seen.add(item["link"])
        unique.append(item)
        if len(unique) >= 18:
            break

    if unique:
        db.set_cache("dynamic_news", unique)
        return unique

    # Graceful fallback if offline
    stale = db.get_cache("dynamic_news", max_age_sec=86400 * 30)
    return stale or []


def fetch_curated_videos(
    db: Database, yt_dlp_bin: str, force_refresh: bool = False
) -> List[Dict[str, Any]]:
    """
    Returns high-value LONG-FORM Valorant lineup & tactical analysis videos (>= 120s, ZERO Shorts),
    combining real scanned lineup guides from our DB + curated YouTube search results (cached 6h).
    """
    if not force_refresh:
        cached = db.get_cache("curated_videos", max_age_sec=21600)
        if cached:
            return cached

    out: List[Dict[str, Any]] = []
    seen = set()

    # 1. Include our own scanned long-form lineup source videos first (highest relevance!)
    for v in db.list_videos(limit=30):
        dur = int(v.get("duration_sec") or 0)
        if v.get("status") != "scanned" or v.get("lineups_found", 0) < 1 or dur < 90:
            continue
        vid = v["video_id"]
        if vid in seen:
            continue
        seen.add(vid)
        out.append(
            {
                "video_id": vid,
                "title": v["title"],
                "channel": v.get("channel") or "YouTube",
                "link": v["url"],
                "thumbnail": v.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                "duration_sec": dur,
                "tag": f"Indexed · {v.get('lineups_found', 0)} Lineups",
                "upload_date": v.get("upload_date") or "",
            }
        )

    # 2. Fetch curated long-form tactical guides via yt-dlp (strictly >= 120s, zero Shorts!)
    for tag, query in CURATED_VIDEO_QUERIES:
        try:
            cands = discover_videos(yt_dlp_bin, query, search_pool=8, max_duration_sec=2400)
            for c in cands:
                vid = c["video_id"]
                dur = int(c.get("duration_sec") or 0)
                title_l = c["title"].lower()
                if vid in seen or dur < 120:
                    continue
                if any(p in title_l for p in SHORT_PATTERNS):
                    continue
                seen.add(vid)
                out.append(
                    {
                        "video_id": vid,
                        "title": c["title"],
                        "channel": c["channel"],
                        "link": c["url"],
                        "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                        "duration_sec": dur,
                        "tag": tag,
                        "upload_date": "",
                    }
                )
        except Exception as exc:
            logger.debug("Curated video search '%s' failed: %s", tag, exc)

    out = out[:18]
    if out:
        db.set_cache("curated_videos", out)
    return out
