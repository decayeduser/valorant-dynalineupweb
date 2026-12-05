"""SQLite persistence layer (WAL mode) for videos, lineups, scan jobs, and settings."""

from __future__ import annotations

import json
import secrets
import shutil
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DEFAULT_DISCOVER_QUERIES


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL DEFAULT '',
    channel_url TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    upload_date TEXT NOT NULL DEFAULT '',
    thumbnail TEXT NOT NULL DEFAULT '',
    primary_map TEXT NOT NULL DEFAULT 'unknown',
    primary_agent TEXT NOT NULL DEFAULT 'sova',
    summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'scanned',
    lineups_found INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    scanned_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lineups (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    agent TEXT NOT NULL,
    map TEXT NOT NULL,
    ability TEXT NOT NULL DEFAULT 'recon_bolt',
    side TEXT NOT NULL DEFAULT 'attack',
    image TEXT NOT NULL,
    target_x REAL NOT NULL,
    target_y REAL NOT NULL,
    origin_x REAL NOT NULL,
    origin_y REAL NOT NULL,
    origin_callout TEXT NOT NULL DEFAULT '',
    target_callout TEXT NOT NULL DEFAULT '',
    charges INTEGER,
    bounces INTEGER,
    throw_type TEXT NOT NULL DEFAULT 'standing',
    desc TEXT NOT NULL DEFAULT '',
    vid TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    clip_start_sec REAL NOT NULL DEFAULT 0.0,
    clip_end_sec REAL,
    stand_sec REAL NOT NULL DEFAULT 0.0,
    aim_sec REAL NOT NULL DEFAULT 0.0,
    land_sec REAL NOT NULL DEFAULT 0.0,
    has_stand_frame INTEGER NOT NULL DEFAULT 0,
    has_aim_frame INTEGER NOT NULL DEFAULT 0,
    has_land_frame INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0.7,
    pin_method TEXT NOT NULL DEFAULT 'gemini_grid',
    cv_score REAL NOT NULL DEFAULT 0.0,
    pin_reasoning TEXT NOT NULL DEFAULT '',
    verified INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'published',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lineups_map_agent ON lineups(map, agent, status);
CREATE INDEX IF NOT EXISTS idx_lineups_video ON lineups(video_id);
CREATE INDEX IF NOT EXISTS idx_lineups_created ON lineups(created_at DESC);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'url',
    source TEXT NOT NULL,
    agent_focus TEXT NOT NULL DEFAULT 'sova',
    map_hint TEXT,
    force INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT 'Queued',
    progress_pct INTEGER NOT NULL DEFAULT 0,
    video_id TEXT NOT NULL DEFAULT '',
    video_title TEXT NOT NULL DEFAULT '',
    lineups_added INTEGER NOT NULL DEFAULT 0,
    lineup_ids_json TEXT NOT NULL DEFAULT '[]',
    log_json TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""

DEFAULT_SETTINGS: Dict[str, Any] = {
    "auto_scan_enabled": False,
    "auto_scan_interval_hours": 12,
    "auto_scan_videos_per_run": 2,
    "auto_scan_agent": "sova",
    "auto_scan_queries": DEFAULT_DISCOVER_QUERIES,
    "auto_scan_last_run": None,
    "auto_scan_query_index": 0,
}


class Database:
    def __init__(self, db_path: Path, frames_dir: Path) -> None:
        self.db_path = db_path
        self.frames_dir = frames_dir
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=20.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            for key, val in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value_json) VALUES (?, ?)",
                    (key, json.dumps(val)),
                )
            conn.commit()

    def recover_interrupted_jobs(self) -> int:
        """Marks any leftover 'running' jobs as failed (call ONLY on worker startup)."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='failed', stage='Interrupted by restart', "
                "error='Service restarted while job was running', updated_at=?, finished_at=? "
                "WHERE status='running'",
                (utc_now_iso(), utc_now_iso()),
            )
            conn.commit()
            return cur.rowcount

    # ── Settings ──────────────────────────────────────────────────────────────

    def get_settings(self) -> Dict[str, Any]:
        out = dict(DEFAULT_SETTINGS)
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            for r in rows:
                try:
                    out[r["key"]] = json.loads(r["value_json"])
                except json.JSONDecodeError:
                    pass
        return out

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            for k, v in updates.items():
                if k in DEFAULT_SETTINGS:
                    conn.execute(
                        "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                        (k, json.dumps(v)),
                    )
            conn.commit()
        return self.get_settings()

    # ── Videos ────────────────────────────────────────────────────────────────

    def is_video_scanned(self, video_id: str) -> bool:
        if not video_id:
            return False
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT status FROM videos WHERE video_id=? AND status IN ('scanned', 'no_lineups')",
                (video_id,),
            ).fetchone()
            return row is not None

    def upsert_video(self, data: Dict[str, Any]) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO videos (
                    video_id, url, title, channel, channel_url, duration_sec,
                    upload_date, thumbnail, primary_map, primary_agent, summary,
                    status, lineups_found, error, scanned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_id) DO UPDATE SET
                    url=excluded.url,
                    title=excluded.title,
                    channel=excluded.channel,
                    channel_url=excluded.channel_url,
                    duration_sec=excluded.duration_sec,
                    upload_date=excluded.upload_date,
                    thumbnail=excluded.thumbnail,
                    primary_map=excluded.primary_map,
                    primary_agent=excluded.primary_agent,
                    summary=excluded.summary,
                    status=excluded.status,
                    lineups_found=excluded.lineups_found,
                    error=excluded.error,
                    scanned_at=excluded.scanned_at
                """,
                (
                    data["video_id"],
                    data["url"],
                    data.get("title", ""),
                    data.get("channel", ""),
                    data.get("channel_url", ""),
                    int(data.get("duration_sec", 0)),
                    data.get("upload_date", ""),
                    data.get("thumbnail", ""),
                    data.get("primary_map", "unknown"),
                    data.get("primary_agent", "sova"),
                    data.get("summary", ""),
                    data.get("status", "scanned"),
                    int(data.get("lineups_found", 0)),
                    data.get("error", ""),
                    now,
                ),
            )
            conn.commit()

    def list_videos(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM videos ORDER BY scanned_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_video(self, video_id: str, delete_lineups: bool = True) -> int:
        deleted_lineups = 0
        with self._lock, self._connect() as conn:
            if delete_lineups:
                lrows = conn.execute(
                    "SELECT id FROM lineups WHERE video_id=?", (video_id,)
                ).fetchall()
                for lr in lrows:
                    shutil.rmtree(self.frames_dir / lr["id"], ignore_errors=True)
                cur = conn.execute("DELETE FROM lineups WHERE video_id=?", (video_id,))
                deleted_lineups = cur.rowcount
            conn.execute("DELETE FROM videos WHERE video_id=?", (video_id,))
            conn.commit()
        return deleted_lineups

    # ── Lineups ───────────────────────────────────────────────────────────────

    @staticmethod
    def _row_to_lineup(r: sqlite3.Row) -> Dict[str, Any]:
        lid = r["id"]
        frames: Dict[str, Optional[str]] = {
            "stand": f"/frames/{lid}/stand.webp" if r["has_stand_frame"] else None,
            "aim": f"/frames/{lid}/aim.webp" if r["has_aim_frame"] else None,
            "land": f"/frames/{lid}/land.webp" if r["has_land_frame"] else None,
        }
        return {
            "id": lid,
            "video_id": r["video_id"],
            "title": r["title"],
            "agent": r["agent"],
            "map": r["map"],
            "ability": r["ability"],
            "side": r["side"],
            "image": r["image"],
            "target": [round(float(r["target_x"]), 2), round(float(r["target_y"]), 2)],
            "origin": [round(float(r["origin_x"]), 2), round(float(r["origin_y"]), 2)],
            "origin_callout": r["origin_callout"],
            "target_callout": r["target_callout"],
            "charges": r["charges"],
            "bounces": r["bounces"],
            "throw_type": r["throw_type"],
            "desc": r["desc"],
            "vid": r["vid"],
            "channel": r["channel"],
            "clip_start_sec": round(float(r["clip_start_sec"]), 1),
            "clip_end_sec": round(float(r["clip_end_sec"]), 1) if r["clip_end_sec"] is not None else None,
            "stand_sec": round(float(r["stand_sec"]), 1),
            "aim_sec": round(float(r["aim_sec"]), 1),
            "land_sec": round(float(r["land_sec"]), 1),
            "frames": frames,
            "confidence": round(float(r["confidence"]), 3),
            "pin_method": r["pin_method"],
            "cv_score": round(float(r["cv_score"]), 3),
            "pin_reasoning": r["pin_reasoning"],
            "verified": bool(r["verified"]),
            "status": r["status"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }

    def find_duplicate_lineup(self, video_id: str, aim_sec: float, window_sec: float = 3.5) -> Optional[str]:
        if not video_id:
            return None
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id FROM lineups WHERE video_id=? AND ABS(aim_sec - ?) <= ? LIMIT 1",
                (video_id, float(aim_sec), float(window_sec)),
            ).fetchone()
            return str(row["id"]) if row else None

    def upsert_lineup(self, data: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now_iso()
        lid = data["id"]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lineups (
                    id, video_id, title, agent, map, ability, side, image,
                    target_x, target_y, origin_x, origin_y, origin_callout, target_callout,
                    charges, bounces, throw_type, desc, vid, channel,
                    clip_start_sec, clip_end_sec, stand_sec, aim_sec, land_sec,
                    has_stand_frame, has_aim_frame, has_land_frame,
                    confidence, pin_method, cv_score, pin_reasoning,
                    verified, status, created_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?
                )
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    agent=excluded.agent,
                    map=excluded.map,
                    ability=excluded.ability,
                    side=excluded.side,
                    image=excluded.image,
                    target_x=excluded.target_x,
                    target_y=excluded.target_y,
                    origin_x=excluded.origin_x,
                    origin_y=excluded.origin_y,
                    origin_callout=excluded.origin_callout,
                    target_callout=excluded.target_callout,
                    charges=excluded.charges,
                    bounces=excluded.bounces,
                    throw_type=excluded.throw_type,
                    desc=excluded.desc,
                    vid=excluded.vid,
                    channel=excluded.channel,
                    clip_start_sec=excluded.clip_start_sec,
                    clip_end_sec=excluded.clip_end_sec,
                    stand_sec=excluded.stand_sec,
                    aim_sec=excluded.aim_sec,
                    land_sec=excluded.land_sec,
                    has_stand_frame=excluded.has_stand_frame,
                    has_aim_frame=excluded.has_aim_frame,
                    has_land_frame=excluded.has_land_frame,
                    confidence=excluded.confidence,
                    pin_method=excluded.pin_method,
                    cv_score=excluded.cv_score,
                    pin_reasoning=excluded.pin_reasoning,
                    verified=excluded.verified,
                    status=excluded.status,
                    updated_at=excluded.updated_at
                """,
                (
                    lid,
                    data.get("video_id", ""),
                    data["title"],
                    data["agent"],
                    data["map"],
                    data.get("ability", "recon_bolt"),
                    data.get("side", "attack"),
                    data.get("image", f"map_backgrounds/{data['map']}.jpg"),
                    float(data["target"][0]),
                    float(data["target"][1]),
                    float(data["origin"][0]),
                    float(data["origin"][1]),
                    data.get("origin_callout", ""),
                    data.get("target_callout", ""),
                    data.get("charges"),
                    data.get("bounces"),
                    data.get("throw_type", "standing"),
                    data.get("desc", ""),
                    data["vid"],
                    data.get("channel", ""),
                    float(data.get("clip_start_sec", 0.0)),
                    float(data["clip_end_sec"]) if data.get("clip_end_sec") is not None else None,
                    float(data.get("stand_sec", 0.0)),
                    float(data.get("aim_sec", 0.0)),
                    float(data.get("land_sec", 0.0)),
                    int(bool(data.get("has_stand_frame"))),
                    int(bool(data.get("has_aim_frame"))),
                    int(bool(data.get("has_land_frame"))),
                    float(data.get("confidence", 0.7)),
                    data.get("pin_method", "gemini_grid"),
                    float(data.get("cv_score", 0.0)),
                    data.get("pin_reasoning", ""),
                    int(bool(data.get("verified", False))),
                    data.get("status", "published"),
                    data.get("created_at", now),
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM lineups WHERE id=?", (lid,)).fetchone()
            return self._row_to_lineup(row)

    def get_lineup(self, lineup_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM lineups WHERE id=?", (lineup_id,)).fetchone()
            return self._row_to_lineup(row) if row else None

    def list_lineups(
        self,
        map_slug: Optional[str] = None,
        agent: Optional[str] = None,
        ability: Optional[str] = None,
        side: Optional[str] = None,
        query: Optional[str] = None,
        status: Optional[str] = "published",
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if status and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if map_slug:
            clauses.append("map = ?")
            params.append(map_slug.lower())
        if agent:
            clauses.append("agent = ?")
            params.append(agent.lower())
        if ability:
            clauses.append("ability = ?")
            params.append(ability.lower())
        if side and side != "all":
            clauses.append("(side = ? OR side = 'both')")
            params.append(side.lower())
        if query:
            like = f"%{query.strip().lower()}%"
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(desc) LIKE ? OR LOWER(origin_callout) LIKE ? "
                "OR LOWER(target_callout) LIKE ? OR LOWER(map) LIKE ? OR LOWER(agent) LIKE ? "
                "OR LOWER(channel) LIKE ?)"
            )
            params.extend([like] * 7)

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = f"SELECT * FROM lineups {where} ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(limit, 2000)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_lineup(r) for r in rows]

    def patch_lineup(self, lineup_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        col_map = {
            "title": "title",
            "map": "map",
            "agent": "agent",
            "ability": "ability",
            "side": "side",
            "origin_callout": "origin_callout",
            "target_callout": "target_callout",
            "charges": "charges",
            "bounces": "bounces",
            "throw_type": "throw_type",
            "clip_start_sec": "clip_start_sec",
            "clip_end_sec": "clip_end_sec",
            "desc": "desc",
            "status": "status",
        }
        sets: List[str] = []
        params: List[Any] = []
        for k, col in col_map.items():
            if k in patch and patch[k] is not None:
                val = patch[k].lower() if k in {"map", "agent", "ability", "side"} else patch[k]
                sets.append(f"{col} = ?")
                params.append(val)
        if "map" in patch and patch["map"]:
            sets.append("image = ?")
            params.append(f"map_backgrounds/{patch['map'].lower()}.jpg")
        if "target" in patch and patch["target"] is not None:
            sets.append("target_x = ?")
            sets.append("target_y = ?")
            params.extend([max(0.0, min(100.0, float(patch["target"][0]))), max(0.0, min(100.0, float(patch["target"][1])))])
            sets.append("pin_method = ?")
            params.append("manual")
        if "origin" in patch and patch["origin"] is not None:
            sets.append("origin_x = ?")
            sets.append("origin_y = ?")
            params.extend([max(0.0, min(100.0, float(patch["origin"][0]))), max(0.0, min(100.0, float(patch["origin"][1])))])
            if "pin_method = ?" not in sets:
                sets.append("pin_method = ?")
                params.append("manual")
        if "verified" in patch and patch["verified"] is not None:
            sets.append("verified = ?")
            params.append(int(bool(patch["verified"])))
        if not sets:
            return self.get_lineup(lineup_id)
        sets.append("updated_at = ?")
        params.append(utc_now_iso())
        params.append(lineup_id)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"UPDATE lineups SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM lineups WHERE id=?", (lineup_id,)).fetchone()
            return self._row_to_lineup(row)

    def delete_lineup(self, lineup_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM lineups WHERE id=?", (lineup_id,))
            conn.commit()
            if cur.rowcount > 0:
                shutil.rmtree(self.frames_dir / lineup_id, ignore_errors=True)
                return True
            return False

    def get_stats(self) -> Dict[str, Any]:
        with self._lock, self._connect() as conn:
            total_lineups = int(
                conn.execute("SELECT COUNT(*) FROM lineups WHERE status='published'").fetchone()[0]
            )
            verified_count = int(
                conn.execute("SELECT COUNT(*) FROM lineups WHERE status='published' AND verified=1").fetchone()[0]
            )
            cv_snapped = int(
                conn.execute("SELECT COUNT(*) FROM lineups WHERE status='published' AND pin_method='cv_snapped'").fetchone()[0]
            )
            total_videos = int(conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0])
            active_jobs = int(
                conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
            )
            by_map = {
                r["map"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT map, COUNT(*) AS cnt FROM lineups WHERE status='published' GROUP BY map"
                ).fetchall()
            }
            by_agent = {
                r["agent"]: int(r["cnt"])
                for r in conn.execute(
                    "SELECT agent, COUNT(*) AS cnt FROM lineups WHERE status='published' GROUP BY agent"
                ).fetchall()
            }
            return {
                "total_lineups": total_lineups,
                "verified_lineups": verified_count,
                "cv_snapped_lineups": cv_snapped,
                "total_videos": total_videos,
                "active_jobs": active_jobs,
                "by_map": by_map,
                "by_agent": by_agent,
            }

    def export_lineups_js(self, public_base_url: str = "") -> str:
        items = self.list_lineups(status="published", limit=2000)
        if public_base_url:
            base = public_base_url.rstrip("/")
            for item in items:
                frames = item.get("frames") or {}
                item["frames"] = {
                    k: (f"{base}{v}" if v and v.startswith("/") else v)
                    for k, v in frames.items()
                }
        header = (
            "// Auto-generated snapshot from ValoLineup AI Scanner\n"
            f"// Exported at {utc_now_iso()} ({len(items)} lineups)\n\n"
        )
        return header + "window.lineupsData = " + json.dumps(items, indent=2) + ";\nconst lineupsData = window.lineupsData;\n"

    # ── Jobs ──────────────────────────────────────────────────────────────────

    @staticmethod
    def _row_to_job(r: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": r["id"],
            "kind": r["kind"],
            "source": r["source"],
            "agent_focus": r["agent_focus"],
            "map_hint": r["map_hint"],
            "force": bool(r["force"]),
            "status": r["status"],
            "stage": r["stage"],
            "progress_pct": int(r["progress_pct"]),
            "video_id": r["video_id"],
            "video_title": r["video_title"],
            "lineups_added": int(r["lineups_added"]),
            "lineup_ids": json.loads(r["lineup_ids_json"] or "[]"),
            "logs": json.loads(r["log_json"] or "[]"),
            "error": r["error"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "finished_at": r["finished_at"],
        }

    def create_job(
        self,
        source: str,
        kind: str = "url",
        agent_focus: str = "sova",
        map_hint: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        jid = f"job_{secrets.token_hex(6)}"
        now = utc_now_iso()
        init_log = [f"[{now[11:19]}] Queued {kind}: {source}"]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, kind, source, agent_focus, map_hint, force,
                    status, stage, progress_pct, log_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', 'Queued', 0, ?, ?, ?)
                """,
                (jid, kind, source, agent_focus, map_hint, int(bool(force)), json.dumps(init_log), now, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            return self._row_to_job(row)

    def update_job(
        self,
        job_id: str,
        *,
        status: Optional[str] = None,
        stage: Optional[str] = None,
        progress_pct: Optional[int] = None,
        video_id: Optional[str] = None,
        video_title: Optional[str] = None,
        lineups_added: Optional[int] = None,
        lineup_ids: Optional[List[str]] = None,
        error: Optional[str] = None,
        log_msg: Optional[str] = None,
        finished: bool = False,
    ) -> None:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            sets = ["updated_at = ?"]
            params: List[Any] = [now]
            if status is not None:
                sets.append("status = ?")
                params.append(status)
            if stage is not None:
                sets.append("stage = ?")
                params.append(stage)
            if progress_pct is not None:
                sets.append("progress_pct = ?")
                params.append(max(0, min(100, int(progress_pct))))
            if video_id is not None:
                sets.append("video_id = ?")
                params.append(video_id)
            if video_title is not None:
                sets.append("video_title = ?")
                params.append(video_title)
            if lineups_added is not None:
                sets.append("lineups_added = ?")
                params.append(int(lineups_added))
            if lineup_ids is not None:
                sets.append("lineup_ids_json = ?")
                params.append(json.dumps(lineup_ids))
            if error is not None:
                sets.append("error = ?")
                params.append(error[:600])
            if log_msg is not None:
                cur_row = conn.execute("SELECT log_json FROM jobs WHERE id=?", (job_id,)).fetchone()
                logs = json.loads(cur_row["log_json"]) if cur_row else []
                logs.append(f"[{now[11:19]}] {log_msg}")
                sets.append("log_json = ?")
                params.append(json.dumps(logs[-40:]))
            if finished:
                sets.append("finished_at = ?")
                params.append(now)
            params.append(job_id)
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", params)
            conn.commit()

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def list_jobs(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def claim_next_queued_job(self) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            now = utc_now_iso()
            conn.execute(
                "UPDATE jobs SET status='running', stage='Starting...', progress_pct=3, updated_at=? WHERE id=?",
                (now, row["id"]),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
            return self._row_to_job(updated)
