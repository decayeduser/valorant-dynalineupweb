"""Runtime configuration loaded from environment variables / .env."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER_DIR = Path(__file__).resolve().parent

for candidate in (REPO_ROOT / ".env", SCANNER_DIR / ".env"):
    if candidate.exists():
        load_dotenv(candidate, override=False)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _default_yt_dlp() -> str:
    env_val = os.getenv("YT_DLP_BIN", "").strip()
    if env_val:
        return env_val
    for base in (Path(sys.executable).parent, Path(sys.prefix) / "bin"):
        cand = base / "yt-dlp"
        if cand.exists():
            return str(cand)
    return "yt-dlp"


@dataclass
class Settings:
    repo_root: Path = REPO_ROOT
    maps_dir: Path = REPO_ROOT / "maps"
    bg_dir: Path = REPO_ROOT / "map_backgrounds"
    data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("DATA_DIR", str(SCANNER_DIR / "data")))
    )

    # Multi-provider free/cloud vision keys & models
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-flash-latest").strip()
    )
    gemini_fallback_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite").strip()
    )
    openrouter_api_key: str = field(
        default_factory=lambda: os.getenv("OPENROUTER_API_KEY", "").strip()
    )
    openrouter_model: str = field(
        default_factory=lambda: os.getenv(
            "OPENROUTER_MODEL", "google/gemma-3-27b-it:free"
        ).strip()
    )
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", "").strip())
    groq_model: str = field(
        default_factory=lambda: os.getenv(
            "GROQ_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"
        ).strip()
    )
    ai_provider_order: List[str] = field(
        default_factory=lambda: [
            p.strip().lower()
            for p in os.getenv("AI_PROVIDER_ORDER", "gemini,openrouter,groq").split(",")
            if p.strip()
        ]
    )

    admin_token: str = field(default_factory=lambda: os.getenv("ADMIN_TOKEN", "").strip())
    cors_origins: List[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv(
                "CORS_ORIGINS",
                "https://decayeduser.github.io,http://localhost:8080,http://127.0.0.1:8080",
            ).split(",")
            if o.strip()
        ]
    )
    public_base_url: str = field(
        default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    )
    bind_host: str = field(default_factory=lambda: os.getenv("BIND_HOST", "127.0.0.1"))
    bind_port: int = field(default_factory=lambda: int(os.getenv("BIND_PORT", "8091")))

    # Pipeline limits & quality guards
    max_video_duration_sec: int = field(
        default_factory=lambda: int(os.getenv("MAX_VIDEO_DURATION_SEC", "1500"))
    )
    max_download_mb: int = field(default_factory=lambda: int(os.getenv("MAX_DOWNLOAD_MB", "320")))
    min_lineup_confidence: float = field(
        default_factory=lambda: float(os.getenv("MIN_LINEUP_CONFIDENCE", "0.50"))
    )
    cv_snap_min_score: float = field(
        default_factory=lambda: float(os.getenv("CV_SNAP_MIN_SCORE", "0.34"))
    )
    dedup_origin_radius_pct: float = field(
        default_factory=lambda: float(os.getenv("DEDUP_ORIGIN_RADIUS_PCT", "6.5"))
    )
    dedup_target_radius_pct: float = field(
        default_factory=lambda: float(os.getenv("DEDUP_TARGET_RADIUS_PCT", "6.5"))
    )
    enforce_rework_freshness: bool = field(
        default_factory=lambda: _env_bool("ENFORCE_REWORK_FRESHNESS", True)
    )
    enable_cv_minimap: bool = field(default_factory=lambda: _env_bool("ENABLE_CV_MINIMAP", True))
    enable_gemini_pass2_pin: bool = field(
        default_factory=lambda: _env_bool("ENABLE_GEMINI_PASS2_PIN", True)
    )
    enable_clip_chopping: bool = field(
        default_factory=lambda: _env_bool("ENABLE_CLIP_CHOPPING", True)
    )
    max_clip_duration_sec: float = field(
        default_factory=lambda: float(os.getenv("MAX_CLIP_DURATION_SEC", "24.0"))
    )
    max_clips_storage_mb: int = field(
        default_factory=lambda: int(os.getenv("MAX_CLIPS_STORAGE_MB", "900"))
    )
    yt_dlp_bin: str = field(default_factory=_default_yt_dlp)
    ffmpeg_bin: str = field(default_factory=lambda: os.getenv("FFMPEG_BIN", "ffmpeg"))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lineups.db"

    @property
    def frames_dir(self) -> Path:
        return self.data_dir / "frames"

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def maps_meta_path(self) -> Path:
        return SCANNER_DIR / "data" / "maps_meta.json"

    @property
    def annotated_maps_dir(self) -> Path:
        return self.data_dir / "annotated_maps"

    def configured_providers(self) -> List[str]:
        avail = []
        for p in self.ai_provider_order:
            if p == "gemini" and self.gemini_api_key:
                avail.append("gemini")
            elif p == "openrouter" and self.openrouter_api_key:
                avail.append("openrouter")
            elif p == "groq" and self.groq_api_key:
                avail.append("groq")
        return avail

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.annotated_maps_dir.mkdir(parents=True, exist_ok=True)

    def persist_env_key(self, key: str, value: str) -> None:
        """Safely updates a key inside repo_root/.env (chmod 600)."""
        env_path = self.repo_root / ".env"
        lines: List[str] = []
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()
        updated = False
        out: List[str] = []
        for ln in lines:
            if ln.startswith(f"{key}="):
                out.append(f"{key}={value}")
                updated = True
            else:
                out.append(ln)
        if not updated:
            out.append(f"{key}={value}")
        env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass


VALID_AGENTS = (
    "sova",
    "brimstone",
    "viper",
    "fade",
    "kayo",
    "killjoy",
    "cypher",
    "deadlock",
    "vyse",
    "gekko",
    "tejo",
    "sage",
    "phoenix",
    "breach",
)

VALID_ABILITIES = (
    "recon_bolt",
    "shock_dart",
    "double_shock",
    "incendiary",
    "snake_bite",
    "poison_cloud",
    "haunt",
    "seize",
    "frag_ment",
    "zero_point",
    "nanoswarm",
    "cyber_cage",
    "gravnet",
    "mosh_pit",
    "other",
)

DEFAULT_DISCOVER_QUERIES = [
    "valorant sova ascent recon lineups 2025 2026",
    "valorant sova haven recon lineups 2025 2026",
    "valorant sova bind recon lineups 2025 2026",
    "valorant sova icebox recon lineups 2025 2026",
    "valorant sova breeze recon lineups 2025 2026",
    "valorant sova lotus recon lineups 2025 2026",
    "valorant sova sunset recon lineups 2025 2026",
    "valorant sova abyss recon lineups 2025 2026",
    "valorant sova pearl recon lineups 2025 2026",
    "valorant sova corrode recon lineups 2025 2026",
    "valorant sova double shock dart lineups 2025 2026",
]
