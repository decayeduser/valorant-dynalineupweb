"""FastAPI backend, background scan queue worker, and optional auto-discovery scheduler."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .config import DEFAULT_DISCOVER_QUERIES, Settings, VALID_AGENTS
from .db import Database, utc_now_iso
from .minimap_localizer import HAS_CV2, MapRegistry
from .models import (
    CreateManualLineupRequest,
    DiscoverRequest,
    LineupPatchRequest,
    ScanUrlRequest,
    SettingsUpdateRequest,
)
from .pipeline import scan_single_video
from .yt_fetcher import (
    canonical_watch_url,
    discover_videos,
    expand_playlist_urls,
    extract_youtube_id,
    is_playlist_url,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("valolineup.api")


def create_app(custom_settings: Optional[Settings] = None) -> FastAPI:
    settings = custom_settings or Settings()
    settings.ensure_dirs()
    db = Database(settings.db_path, settings.frames_dir)
    registry = MapRegistry(settings.maps_dir, settings.maps_meta_path, settings.annotated_maps_dir)

    stop_event = asyncio.Event()
    wake_event = asyncio.Event()

    async def worker_loop() -> None:
        logger.info("Background scan worker started (opencv=%s).", HAS_CV2)
        while not stop_event.is_set():
            job = db.claim_next_queued_job()
            if job is None:
                wake_event.clear()
                try:
                    await asyncio.wait_for(wake_event.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    pass
                continue

            jid = job["id"]
            try:
                def on_progress(stage: str, pct: int, msg: str) -> None:
                    db.update_job(jid, stage=stage, progress_pct=pct, log_msg=msg)

                summary = await asyncio.to_thread(
                    scan_single_video,
                    url=job["source"],
                    settings=settings,
                    db=db,
                    registry=registry,
                    agent_focus=job["agent_focus"],
                    map_hint=job["map_hint"],
                    force=job["force"],
                    on_progress=on_progress,
                )
                status = "skipped" if summary.skipped else "completed"
                stage = summary.note if summary.skipped else f"Published {summary.lineups_added} lineup(s)"
                db.update_job(
                    jid,
                    status=status,
                    stage=stage[:120],
                    progress_pct=100,
                    video_id=summary.video_id,
                    video_title=summary.video_title,
                    lineups_added=summary.lineups_added,
                    lineup_ids=summary.lineup_ids,
                    log_msg=f"Done ({status}): {summary.lineups_added} added. {summary.note[:140]}",
                    finished=True,
                )
            except Exception as exc:
                logger.exception("Scan job %s failed", jid)
                db.update_job(
                    jid,
                    status="failed",
                    stage="Failed",
                    error=str(exc),
                    log_msg=f"ERROR: {str(exc)[:260]}",
                    finished=True,
                )

    async def scheduler_loop() -> None:
        """Optional low-overhead auto-discovery loop (disabled by default until enabled in UI)."""
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=120.0)
                break
            except asyncio.TimeoutError:
                pass

            if not settings.gemini_api_key:
                continue
            cfg = db.get_settings()
            if not cfg.get("auto_scan_enabled"):
                continue
            interval_h = max(1, int(cfg.get("auto_scan_interval_hours", 12)))
            last_raw = cfg.get("auto_scan_last_run")
            due = True
            if last_raw:
                try:
                    last_dt = datetime.fromisoformat(last_raw.replace("Z", "+00:00"))
                    elapsed_h = (datetime.now(timezone.utc) - last_dt).total_seconds() / 3600.0
                    due = elapsed_h >= interval_h
                except ValueError:
                    due = True
            if not due:
                continue

            queries = cfg.get("auto_scan_queries") or DEFAULT_DISCOVER_QUERIES
            q_idx = int(cfg.get("auto_scan_query_index", 0)) % len(queries)
            query = queries[q_idx]
            count = max(1, min(8, int(cfg.get("auto_scan_videos_per_run", 2))))
            agent = str(cfg.get("auto_scan_agent", "sova"))
            logger.info("Scheduled auto-discover running query='%s' (count=%d)", query, count)
            try:
                cands = await asyncio.to_thread(
                    discover_videos,
                    settings.yt_dlp_bin,
                    query,
                    max(10, count * 4),
                    settings.max_video_duration_sec,
                )
                queued = 0
                for c in cands:
                    if not db.is_video_scanned(c["video_id"]):
                        db.create_job(c["url"], kind="auto_discover", agent_focus=agent)
                        queued += 1
                        if queued >= count:
                            break
                if queued > 0:
                    wake_event.set()
                db.update_settings(
                    {
                        "auto_scan_last_run": utc_now_iso(),
                        "auto_scan_query_index": (q_idx + 1) % len(queries),
                    }
                )
            except Exception as exc:
                logger.warning("Scheduled auto-discover error: %s", exc)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        db.recover_interrupted_jobs()
        w_task = asyncio.create_task(worker_loop())
        s_task = asyncio.create_task(scheduler_loop())
        try:
            yield
        finally:
            stop_event.set()
            wake_event.set()
            w_task.cancel()
            s_task.cancel()
            await asyncio.gather(w_task, s_task, return_exceptions=True)

    app = FastAPI(
        title="ValoLineup AI Scanner API",
        version="2.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Admin-Token"],
    )

    # Serve captured Stand / Aim / Land .webp keyframe thumbnails
    app.mount("/frames", StaticFiles(directory=str(settings.frames_dir)), name="frames")

    def require_admin(x_admin_token: Optional[str] = Header(default=None)) -> None:
        if not settings.admin_token:
            raise HTTPException(
                status_code=503,
                detail="ADMIN_TOKEN is not configured on the server.",
            )
        if not x_admin_token or not hmac.compare_digest(x_admin_token.strip(), settings.admin_token):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Token.")

    # ── Public Read Endpoints ─────────────────────────────────────────────────

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "service": "valolineup-ai",
            "version": "2.0.0",
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
            "opencv_enabled": bool(HAS_CV2 and settings.enable_cv_minimap),
            "maps_loaded": len(registry.maps),
        }

    @app.get("/api/stats")
    def api_stats() -> Dict[str, Any]:
        st = db.get_stats()
        cfg = db.get_settings()
        return {
            **st,
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
            "opencv_enabled": bool(HAS_CV2 and settings.enable_cv_minimap),
            "auto_scan_enabled": bool(cfg.get("auto_scan_enabled")),
            "auto_scan_interval_hours": int(cfg.get("auto_scan_interval_hours", 12)),
            "auto_scan_last_run": cfg.get("auto_scan_last_run"),
        }

    @app.get("/api/maps")
    def api_maps() -> Dict[str, Any]:
        stats = db.get_stats()["by_map"]
        items = []
        for slug, info in registry.maps.items():
            items.append(
                {
                    "slug": slug,
                    "name": info["name"],
                    "sites": info.get("sites", "A/B Sites"),
                    "minimap": info["minimap"],
                    "background": info["background"],
                    "callouts": info.get("callouts", []),
                    "lineup_count": stats.get(slug, 0),
                }
            )
        return {"maps": items}

    @app.get("/api/lineups")
    def api_list_lineups(
        map: Optional[str] = Query(default=None),
        agent: Optional[str] = Query(default=None),
        ability: Optional[str] = Query(default=None),
        side: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None),
        status: str = Query(default="published"),
        limit: int = Query(default=500, ge=1, le=2000),
    ) -> Dict[str, Any]:
        items = db.list_lineups(
            map_slug=map,
            agent=agent,
            ability=ability,
            side=side,
            query=q,
            status=status,
            limit=limit,
        )
        return {"count": len(items), "lineups": items}

    @app.get("/api/lineups.js")
    def api_lineups_js() -> Response:
        js = db.export_lineups_js(public_base_url=settings.public_base_url)
        return Response(
            content=js,
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/lineups/{lineup_id}")
    def api_get_lineup(lineup_id: str) -> Dict[str, Any]:
        item = db.get_lineup(lineup_id)
        if not item:
            raise HTTPException(status_code=404, detail="Lineup not found.")
        return item

    @app.get("/api/videos")
    def api_list_videos(limit: int = Query(default=50, ge=1, le=200)) -> Dict[str, Any]:
        items = db.list_videos(limit=limit)
        return {"count": len(items), "videos": items}

    @app.get("/api/jobs")
    def api_list_jobs(limit: int = Query(default=30, ge=1, le=100)) -> Dict[str, Any]:
        items = db.list_jobs(limit=limit)
        return {"count": len(items), "jobs": items}

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str) -> Dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    # ── Admin-Protected Endpoints ─────────────────────────────────────────────

    @app.post("/api/auth/verify", dependencies=[Depends(require_admin)])
    def api_verify_auth() -> Dict[str, Any]:
        return {"ok": True}

    @app.post("/api/scan/url", dependencies=[Depends(require_admin)])
    async def api_scan_url(req: ScanUrlRequest) -> Dict[str, Any]:
        url = req.url.strip()
        agent = req.agent_focus.strip().lower()
        if agent != "auto" and agent not in VALID_AGENTS:
            raise HTTPException(status_code=400, detail=f"Unsupported agent '{agent}'.")
        map_hint = registry.normalize_map_slug(req.map_hint) if req.map_hint else None

        urls_to_queue: List[str] = []
        if is_playlist_url(url) or "/@" in url or "/channel/" in url:
            try:
                urls_to_queue = await asyncio.to_thread(
                    expand_playlist_urls, settings.yt_dlp_bin, url, req.max_playlist_items
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            vid = extract_youtube_id(url)
            if not vid:
                raise HTTPException(
                    status_code=400,
                    detail="Please provide a valid YouTube video, Shorts, playlist, or channel URL.",
                )
            urls_to_queue = [canonical_watch_url(vid)]

        jobs = []
        for target_url in urls_to_queue:
            vid = extract_youtube_id(target_url)
            if vid and not req.force and db.is_video_scanned(vid):
                continue
            j = db.create_job(
                target_url,
                kind="playlist" if len(urls_to_queue) > 1 else "url",
                agent_focus=agent,
                map_hint=map_hint,
                force=req.force,
            )
            jobs.append(j)

        if jobs:
            wake_event.set()
        return {
            "queued": len(jobs),
            "skipped_already_scanned": len(urls_to_queue) - len(jobs),
            "gemini_configured": bool(settings.gemini_api_key),
            "jobs": jobs,
        }

    @app.post("/api/scan/discover", dependencies=[Depends(require_admin)])
    async def api_scan_discover(req: DiscoverRequest) -> Dict[str, Any]:
        agent = req.agent_focus.strip().lower()
        if agent != "auto" and agent not in VALID_AGENTS:
            raise HTTPException(status_code=400, detail=f"Unsupported agent '{agent}'.")
        map_hint = registry.normalize_map_slug(req.map_hint) if req.map_hint else None

        try:
            candidates = await asyncio.to_thread(
                discover_videos,
                settings.yt_dlp_bin,
                req.query,
                max(12, req.count * 4),
                settings.max_video_duration_sec,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"YouTube search failed: {exc}") from exc

        jobs = []
        for c in candidates:
            if db.is_video_scanned(c["video_id"]):
                continue
            j = db.create_job(
                c["url"],
                kind="discover",
                agent_focus=agent,
                map_hint=map_hint,
                force=False,
            )
            db.update_job(j["id"], video_id=c["video_id"], video_title=c["title"])
            jobs.append(db.get_job(j["id"]))
            if len(jobs) >= req.count:
                break

        if jobs:
            wake_event.set()
        return {
            "query": req.query,
            "candidates_found": len(candidates),
            "queued": len(jobs),
            "gemini_configured": bool(settings.gemini_api_key),
            "jobs": jobs,
        }

    @app.post("/api/lineups", dependencies=[Depends(require_admin)])
    def api_create_lineup(req: CreateManualLineupRequest) -> Dict[str, Any]:
        mslug = registry.normalize_map_slug(req.map)
        if not mslug:
            raise HTTPException(status_code=400, detail=f"Unknown map '{req.map}'.")
        vid_id = extract_youtube_id(req.vid) or ""
        lid = f"{mslug}-{req.agent.lower()}-m{secrets.token_hex(3)}"
        saved = db.upsert_lineup(
            {
                "id": lid,
                "video_id": vid_id,
                "title": req.title.strip(),
                "agent": req.agent.strip().lower(),
                "map": mslug,
                "ability": req.ability.strip().lower(),
                "side": req.side,
                "image": f"map_backgrounds/{mslug}.jpg",
                "target": [float(req.target[0]), float(req.target[1])],
                "origin": [float(req.origin[0]), float(req.origin[1])],
                "origin_callout": req.origin_callout.strip(),
                "target_callout": req.target_callout.strip(),
                "charges": req.charges,
                "bounces": req.bounces,
                "throw_type": req.throw_type,
                "desc": req.desc.strip(),
                "vid": canonical_watch_url(vid_id) if vid_id else req.vid.strip(),
                "channel": req.channel.strip(),
                "clip_start_sec": req.clip_start_sec,
                "clip_end_sec": req.clip_end_sec,
                "confidence": 1.0,
                "pin_method": "manual",
                "verified": True,
                "status": "published",
            }
        )
        return saved

    @app.patch("/api/lineups/{lineup_id}", dependencies=[Depends(require_admin)])
    def api_patch_lineup(lineup_id: str, req: LineupPatchRequest) -> Dict[str, Any]:
        patch = req.model_dump(exclude_unset=True)
        if "map" in patch and patch["map"]:
            mslug = registry.normalize_map_slug(patch["map"])
            if not mslug:
                raise HTTPException(status_code=400, detail=f"Unknown map '{patch['map']}'.")
            patch["map"] = mslug
        updated = db.patch_lineup(lineup_id, patch)
        if not updated:
            raise HTTPException(status_code=404, detail="Lineup not found.")
        return updated

    @app.delete("/api/lineups/{lineup_id}", dependencies=[Depends(require_admin)])
    def api_delete_lineup(lineup_id: str) -> Dict[str, Any]:
        ok = db.delete_lineup(lineup_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Lineup not found.")
        return {"deleted": True, "id": lineup_id}

    @app.delete("/api/videos/{video_id}", dependencies=[Depends(require_admin)])
    def api_delete_video(
        video_id: str, delete_lineups: bool = Query(default=True)
    ) -> Dict[str, Any]:
        removed = db.delete_video(video_id, delete_lineups=delete_lineups)
        return {"deleted": True, "video_id": video_id, "lineups_deleted": removed}

    @app.get("/api/models", dependencies=[Depends(require_admin)])
    async def api_list_models() -> Dict[str, Any]:
        """Lists live generateContent-capable Gemini models available for the configured API key."""
        fallback = [
            "gemini-flash-latest",
            "gemini-flash-lite-latest",
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemini-pro-latest",
        ]
        if not settings.gemini_api_key:
            return {"current": settings.gemini_model, "models": fallback, "live": False}
        try:
            from google import genai

            def _fetch() -> List[str]:
                client = genai.Client(api_key=settings.gemini_api_key)
                skip = ("-tts", "-image", "transcribe", "nano-banana", "embedding", "aqa", "2.0-flash", "2.5-flash", "2.5-pro")
                found: List[str] = []
                for m in client.models.list():
                    name = (m.name or "").removeprefix("models/")
                    actions = m.supported_actions or []
                    if not name.startswith("gemini-") or "generateContent" not in actions:
                        continue
                    if any(s in name for s in skip):
                        continue
                    found.append(name)
                return found

            live_models = await asyncio.to_thread(_fetch)
            preferred = [m for m in ("gemini-flash-latest", "gemini-flash-lite-latest", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-pro-latest") if m in live_models]
            rest = [m for m in live_models if m not in preferred]
            return {"current": settings.gemini_model, "models": preferred + rest or fallback, "live": True}
        except Exception as exc:
            logger.warning("Failed listing live Gemini models: %s", exc)
            return {"current": settings.gemini_model, "models": fallback, "live": False}

    @app.get("/api/settings", dependencies=[Depends(require_admin)])
    def api_get_settings() -> Dict[str, Any]:
        cfg = db.get_settings()
        return {
            **cfg,
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
            "opencv_enabled": bool(HAS_CV2 and settings.enable_cv_minimap),
        }

    @app.put("/api/settings", dependencies=[Depends(require_admin)])
    def api_put_settings(req: SettingsUpdateRequest) -> Dict[str, Any]:
        data = req.model_dump(exclude_unset=True)
        # Handle write-only secrets strictly in memory + chmod 600 .env (never in DB response)
        if "gemini_api_key" in data and data["gemini_api_key"] is not None:
            new_key = data.pop("gemini_api_key").strip()
            settings.gemini_api_key = new_key
            settings.persist_env_key("GEMINI_API_KEY", new_key)
        if "gemini_model" in data and data["gemini_model"]:
            new_model = data.pop("gemini_model").strip()
            settings.gemini_model = new_model
            settings.persist_env_key("GEMINI_MODEL", new_model)
        if "auto_scan_queries" in data and data["auto_scan_queries"] is not None:
            cleaned = [q.strip() for q in data["auto_scan_queries"] if q.strip()]
            data["auto_scan_queries"] = cleaned or DEFAULT_DISCOVER_QUERIES
        cfg = db.update_settings(data)
        return {
            **cfg,
            "gemini_configured": bool(settings.gemini_api_key),
            "gemini_model": settings.gemini_model,
            "opencv_enabled": bool(HAS_CV2 and settings.enable_cv_minimap),
        }

    return app


app = create_app()
