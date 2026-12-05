# ValoLineup AI — Automated YouTube Lineup Scanner & Interactive Map

Built on top of [`sladee7766/PL`](https://github.com/sladee7766/PL)'s dark-and-gold interactive pin dashboard, powered by a **two-pass Gemini Vision + OpenCV minimap snap** Python pipeline running on Raspberry Pi 5.

## What It Does
- **Scans YouTube Sova (or any agent) lineup videos** — paste a single video, Short, playlist, channel URL, or auto-discover random fresh guides via `yt-dlp ytsearch`.
- **Two-pass hybrid localization:**
  1. **Gemini Pass 1 (`gemini-flash-latest`):** Watches the YouTube video + audio commentary natively (with timestamped contact-sheet fallback), extracting every distinct lineup's timestamps (`stand`, `aim`, `release`, `land`, `clip_start`, `clip_end`), map, agent, ability, side, Sova charge bars (`0–3`), bounces (`0–2`), throw technique, callouts, and concise instructions.
  2. **OpenCV Minimap Snap + Gemini Pass 2 Gridded Map Calibration:** Extracts `Stand / Aim / Land` `.webp` screenshots via `ffmpeg`, crops the top-left in-game minimap, runs multi-scale/multi-rotation OpenCV edge matching against Riot's official `1024×1024` unrotated minimaps (handling both *Fixed* and *Rotate* minimap modes + electric-blue Recon Bolt ping rings), cross-checks Sova's bow HUD, and refines coordinates against a labeled `0..100` official callout grid with outlier rejection.
- **Auto-publishes straight to the live map** on all **13 official Valorant competitive maps** (`Ascent`, `Bind`, `Breeze`, `Haven`, `Icebox`, `Lotus`, `Pearl`, `Split`, `Sunset`, `Fracture`, `Abyss`, `Corrode`, `Summit`).
- **Interactive viewer (`lineup.html`):**
  - Green **shooting spot (`origin`)** pins ↔ Gold **landing spot (`target`)** pins with animated directional SVG arrows & bounce midpoint labels.
  - `Lands → Shoot`, `Shoot → Lands`, and `All Arrows` modes + Side & Ability filters.
  - 4-tab media viewer (`Clip` at exact `?start=&end=`, `1. Stand`, `2. Aim` with fullscreen crosshair zoom lightbox, `3. Land`).
  - Live **draggable Pin Editor** (`✎ Edit Pins` or `Ctrl+Shift+D`) to nudge AI pins or verify/delete lineups.

## Quick Setup (Raspberry Pi 5 / Local Linux)

```bash
python3 -m venv scanner/.venv
scanner/.venv/bin/pip install -r scanner/requirements.txt
cp scanner/.env.example .env
# Edit .env and set GEMINI_API_KEY (free tier at https://aistudio.google.com/apikey) and ADMIN_TOKEN
chmod 600 .env

# Run the FastAPI worker on :8091
scanner/.venv/bin/uvicorn scanner.app:app --host 127.0.0.1 --port 8091
```

### CLI Usage

```bash
# Scan a single video or playlist
scanner/.venv/bin/python -m scanner.cli scan "https://www.youtube.com/watch?v=..." --agent sova

# Discover & scan 3 unseen random Sova Ascent videos
scanner/.venv/bin/python -m scanner.cli discover "valorant sova ascent recon lineups" --count 3

# Export static snapshot to lineups.js
scanner/.venv/bin/python -m scanner.cli export-js --out lineups.js
```

### Refreshing Official Maps & Callouts

```bash
python3 scripts/sync_valorant_maps.py --refresh-icons
```

## Live Deployment
- **Static Frontend (GitHub Pages):** https://decayeduser.github.io/valorant-dynalineupweb/
- **Pi 5 Worker API (Tailscale Funnel `:8443`):** https://dull-1.tailed6f04.ts.net:8443
