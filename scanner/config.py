"""Runtime configuration loaded from environment variables / scanner/.env."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
SCANNER_DIR = Path(__file__).resolve().parent

# Load .env from repo root or scanner/.env if present (never overwrite explicit env)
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
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-flash-latest").strip()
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
    max_video_duration_sec: int = field(
        default_factory=lambda: int(os.getenv("MAX_VIDEO_DURATION_SEC", "1500"))
    )
    max_download_mb: int = field(default_factory=lambda: int(os.getenv("MAX_DOWNLOAD_MB", "320")))
    min_lineup_confidence: float = field(
        default_factory=lambda: float(os.getenv("MIN_LINEUP_CONFIDENCE", "0.45"))
    )
    cv_snap_min_score: float = field(
        default_factory=lambda: float(os.getenv("CV_SNAP_MIN_SCORE", "0.34"))
    )
    enable_cv_minimap: bool = field(default_factory=lambda: _env_bool("ENABLE_CV_MINIMAP", True))
    enable_gemini_pass2_pin: bool = field(
        default_factory=lambda: _env_bool("ENABLE_GEMINI_PASS2_PIN", True)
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
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def maps_meta_path(self) -> Path:
        return SCANNER_DIR / "data" / "maps_meta.json"

    @property
    def annotated_maps_dir(self) -> Path:
        return self.data_dir / "annotated_maps"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.frames_dir.mkdir(parents=True, exist_ok=True)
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
    "miks",
    "veto",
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
    "valorant sova ascent recon lineups",
    "valorant sova haven recon lineups",
    "valorant sova bind recon lineups",
    "valorant sova icebox sova lineups",
    "valorant sova breeze recon dart lineups",
    "valorant sova lotus sova lineups",
    "valorant sova sunset recon lineups",
    "valorant sova abyss sova lineups",
    "valorant sova pearl recon lineups",
    "valorant sova shock dart lineups",
    "valorant sova corrode lineups",
]
