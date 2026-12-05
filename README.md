# DValoLineup — 3D Valorant Lineup Calculator

A dynamic, public-ready 3D Valorant projectile lineup calculator featuring **stylized low-poly `.glb` map blockouts**, **predefined (forced) standing spots**, **click-anywhere target points**, a **Rust (`axum` + `parry3d`) inverse physics solver**, and a **Next.js + Three.js (`@react-three/fiber`)** viewer with a **103° horizontal FOV first-person aim camera**.

## Features

- **Dual Interaction Flows**
  - **Target-first:** Click any point on the 3D map (or synced 2D minimap) to evaluate every predefined standing spot and highlight valid 0-, 1-, and 2-bounce trajectories.
  - **Stand-first:** Lock a predefined standing anchor first, then click any landing point to inspect all arcs (including on-demand 2-bounce Sova bank shots) or see why a shot is blocked (`out_of_range`, `blocked_by_skybox`, `blocked_by_geometry`).
- **Rust Inverse Physics Solver (`apps/solver`)**
  - `parry3d` QBvh triangle mesh raycasting with merged coplanar bounce polygons.
  - **0-bounce** closed-form + iterative drag/offset refinement, **1-bounce** plane-reflection solver, and **2-bounce** pruned double-reflection solver (Sova).
  - **Forgiveness rating** via `±0.2°` angular perturbation sampling (`Forgiving` / `Medium` / `Tight`).
  - Spatial grid LRU caching (`moka`, `0.15 m` quantization), per-IP token-bucket rate limiting, bounded `rayon` parallelism, and hard per-request deadlines.
  - Works with **PostgreSQL (`sqlx`)** when `DATABASE_URL` is set, or seamlessly runs standalone via the seeded in-memory JSON store.
- **First-Person Aim View (103° FOV)**
  - Snaps a calibrated camera to the standing spot's eye height aligned to the solved `(yaw, pitch)` with Valorant's 16:9 `103°` horizontal FOV (`vfov ≈ 70.53°`), crosshair overlay, Sova charge/bounce HUD cues, and live `±1.5°` micro-adjust sliders (`/api/v1/simulate`).
- **Admin & Calibration Lab (`/admin`)**
  - Click-to-place 3D standing-spot editor, live physics profile editor, in-game calibration sample logger with Rust RMSE parameter auto-fitting, and zero-downtime map hot-reload.
- **Swappable Map Asset Contract**
  - Replace or add maps under `assets/maps/<slug>/` with paired `visual.glb`, `collision.glb` (`COL_SOLID`, `COL_PLAYABLE`, `COL_SKYBOX`, `COL_IGNORE`), `manifest.json`, `spots.json`, and `minimap.svg`/`png`. Validate bundles with `solver validate-map`.

## Repository Layout

```text
dvalolineup/
├── apps/
│   ├── web/               # Next.js (App Router) + React Three Fiber + Tailwind CSS
│   └── solver/            # Rust Axum API + parry3d physics engine + map validator CLI
├── packages/
│   └── api-types/         # Shared TypeScript contract mirroring Rust solver structs
├── assets/
│   ├── maps/ascent/       # Starter stylized low-poly Ascent A-site blockout bundle
│   └── seed/agents.json   # Data-driven calculable agent & ability physics profiles
├── db/migrations/         # PostgreSQL schema & seed migrations
├── scripts/               # Reproducible procedural blockout .glb generator
└── docker-compose.yml     # Local/VPS stack (Postgres + Redis + Rust solver + Next.js)
```

## Quick Start (Local Development)

### Prerequisites
- **Rust** (`rustup` / `cargo`, edition 2021)
- **Node.js 22+** & **pnpm** (`corepack enable`)
- **Python 3.10+** (only needed to re-generate the starter `.glb` blockout)
- **Docker** *(optional — required only for containerized stack or local PostgreSQL)*

### 1. Run with Docker Compose (full stack + PostgreSQL)
```bash
cp .env.example .env
docker compose up --build
```
- Web app: `http://localhost:3000`
- Admin & Calibration Lab: `http://localhost:3000/admin` (default dev token: `dev-admin-token-change-me`)
- Rust solver API: `http://localhost:8080/healthz`

### 2. Run directly (standalone in-memory mode, no DB needed)
```bash
# Terminal 1 — Rust physics solver
cd apps/solver
ASSETS_DIR=../../assets ADMIN_TOKEN=dev-admin-token-change-me cargo run -- serve

# Terminal 2 — Next.js frontend
pnpm install
pnpm dev:web
```

### 3. Deploy: GitHub Pages (Web) + Raspberry Pi 5 (Rust Solver)
1. **On your Raspberry Pi 5** (runs only `solver` + `postgres` with CPU/RAM caps so other services stay responsive):
   ```bash
   cp .env.example .env
   # Set a strong ADMIN_TOKEN, SOLVER_PORT (e.g. 8091), and CORS_ORIGIN=https://<your-github-username>.github.io
   docker compose -f docker-compose.pi.yml up -d --build
   ```
   Expose `http://127.0.0.1:8091` over **HTTPS** via Cloudflare Tunnel (`cloudflared`) or your existing Caddy/Nginx reverse proxy (e.g. `https://api.yourdomain.com`).
2. **On GitHub Pages:**
   - Enable **Settings → Pages → Source: GitHub Actions**.
   - Add repository variable **Settings → Secrets and variables → Actions → Variables → `NEXT_PUBLIC_SOLVER_URL`** set to your Pi's HTTPS endpoint (`https://api.yourdomain.com`).
   - Push to `main` — `.github/workflows/deploy-pages.yml` auto-detects your repo's `basePath` (even if you rename the repo or attach a custom domain later) and serves `.glb` map models directly from GitHub Pages' CDN.

### 4. Validate Map Assets & Run Solver Tests
```bash
cargo test --manifest-path apps/solver/Cargo.toml
cargo run --manifest-path apps/solver/Cargo.toml -- validate-map assets/maps/ascent
```

## Plugging In Real Low-Poly `.glb` Maps

1. Export from Blender using **glTF 2.0 Binary (`.glb`), right-handed Y-up, 1 unit = 1 meter**.
2. Create `assets/maps/<slug>/`:
   - `visual.glb` — stylized low-poly mesh with clear skyline landmarks (roof edges, towers, boxes).
   - `collision.glb` — clean collision mesh with node/material prefixes:
     - `COL_SOLID_*` (walls, roofs, crates)
     - `COL_PLAYABLE_*` (walkable floors & plant surfaces)
     - `COL_SKYBOX_*` (invisible ceiling / clip boundaries)
     - `COL_IGNORE_*` (decorative non-blocking props)
   - `manifest.json` — map bounds, `minimap_transform`, and default eye heights.
   - `spots.json` — predefined standing anchors (also editable inside `/admin`).
   - `minimap.svg` or `minimap.png`.
3. Validate with `solver validate-map assets/maps/<slug>` and hit **Reload Maps** in `/admin`.

## Legal Disclaimer

DValoLineup is an unofficial fan-made utility project created in accordance with Riot Games' "Legal Jibber Jabber" policy. It is **not** endorsed by, affiliated with, or sponsored by Riot Games. VALORANT and Riot Games are trademarks or registered trademarks of Riot Games, Inc. Do not upload raw proprietary assets extracted from the VALORANT game client to public deployments.
