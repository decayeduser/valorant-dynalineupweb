"""
Standalone CLI for scanning YouTube videos or exporting static lineups.js.

Examples:
  python3 -m scanner.cli scan "https://www.youtube.com/watch?v=..." --agent sova
  python3 -m scanner.cli discover "valorant sova ascent recon lineups" --count 3
  python3 -m scanner.cli export-js --out lineups.js
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .config import Settings
from .db import Database
from .minimap_localizer import MapRegistry
from .pipeline import scan_single_video
from .yt_fetcher import discover_videos, expand_playlist_urls, is_playlist_url


def main() -> None:
    parser = argparse.ArgumentParser(description="ValoLineup AI YouTube Scanner CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan a YouTube video, Short, or playlist URL")
    p_scan.add_argument("url", help="YouTube URL")
    p_scan.add_argument("--agent", default="sova", help="Agent focus ('sova' or 'auto')")
    p_scan.add_argument("--map", dest="map_hint", default=None, help="Optional map slug hint")
    p_scan.add_argument("--force", action="store_true", help="Re-scan even if already scanned")
    p_scan.add_argument("--max-items", type=int, default=5, help="Max playlist items")

    p_disc = sub.add_parser("discover", help="Search YouTube for random lineup videos and scan them")
    p_disc.add_argument("query", help="Search query, e.g. 'valorant sova ascent recon lineups'")
    p_disc.add_argument("--count", type=int, default=3, help="Number of new videos to scan")
    p_disc.add_argument("--agent", default="sova", help="Agent focus ('sova' or 'auto')")
    p_disc.add_argument("--map", dest="map_hint", default=None, help="Optional map slug hint")

    p_exp = sub.add_parser("export-js", help="Export published SQLite lineups to static lineups.js")
    p_exp.add_argument("--out", default="lineups.js", help="Output JS file path")
    p_exp.add_argument("--base-url", default="", help="Public API base URL for frame .webp thumbnails")

    sub.add_parser("stats", help="Show SQLite lineup counts")

    args = parser.parse_args()
    settings = Settings()
    settings.ensure_dirs()
    db = Database(settings.db_path, settings.frames_dir)
    registry = MapRegistry(settings.maps_dir, settings.maps_meta_path, settings.annotated_maps_dir)

    if args.cmd == "stats":
        print(db.get_stats())
        return

    if args.cmd == "export-js":
        out_path = Path(args.out)
        js = db.export_lineups_js(public_base_url=args.base_url or settings.public_base_url)
        out_path.write_text(js, encoding="utf-8")
        print(f"Exported to {out_path} ({len(js)} bytes)")
        return

    if args.cmd == "scan":
        urls = (
            expand_playlist_urls(settings.yt_dlp_bin, args.url, limit=args.max_items)
            if is_playlist_url(args.url)
            else [args.url]
        )
        for u in urls:
            res = scan_single_video(
                url=u,
                settings=settings,
                db=db,
                registry=registry,
                agent_focus=args.agent,
                map_hint=args.map_hint,
                force=args.force,
                on_progress=lambda st, p, m: print(f"  [{p:3d}%] {st}: {m}"),
            )
            print(f"=> {res.video_title}: added={res.lineups_added} skipped={res.skipped} ids={res.lineup_ids}")
        return

    if args.cmd == "discover":
        cands = discover_videos(
            settings.yt_dlp_bin,
            args.query,
            search_pool=max(12, args.count * 4),
            max_duration_sec=settings.max_video_duration_sec,
        )
        scanned = 0
        for c in cands:
            if db.is_video_scanned(c["video_id"]):
                continue
            print(f"\nScanning [{c['channel']}] {c['title']} ({c['duration_sec']}s)...")
            res = scan_single_video(
                url=c["url"],
                settings=settings,
                db=db,
                registry=registry,
                agent_focus=args.agent,
                map_hint=args.map_hint,
                on_progress=lambda st, p, m: print(f"  [{p:3d}%] {st}: {m}"),
            )
            print(f"=> added={res.lineups_added} ids={res.lineup_ids}")
            scanned += 1
            if scanned >= args.count:
                break
        print(f"\nDone: scanned {scanned} new video(s).")


if __name__ == "__main__":
    main()
