mod cache;
mod config;
mod metrics;
mod models;
mod physics;
mod rate_limit;
mod routes;
mod store;

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use std::collections::HashMap;
use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::{Arc, RwLock};
use tracing::info;
use tracing_subscriber::EnvFilter;

use crate::cache::SolverCache;
use crate::config::AppConfig;
use crate::metrics::SolverMetrics;
use crate::physics::mesh::MapCollision;
use crate::physics::validator::validate_map_dir;
use crate::routes::{build_router, AppState};
use crate::store::{read_seed_bundle, AppStore, MemoryStore, PgStore};

#[derive(Parser)]
#[command(name = "solver", version, about = "DValoLineup Rust 3D projectile solver server & map validator")]
struct Cli {
    #[command(subcommand)]
    command: Option<Commands>,
}

#[derive(Subcommand)]
enum Commands {
    /// Start the Axum HTTP physics solver server
    Serve,
    /// Validate a map bundle directory (visual.glb, collision.glb, manifest.json, spots.json)
    ValidateMap {
        /// Path to the map bundle directory (e.g. assets/maps/ascent)
        dir: PathBuf,
    },
}

#[tokio::main]
async fn main() -> Result<()> {
    let cli = Cli::parse();
    match cli.command.unwrap_or(Commands::Serve) {
        Commands::ValidateMap { dir } => validate_map_dir(&dir),
        Commands::Serve => run_server().await,
    }
}

async fn run_server() -> Result<()> {
    let cfg = AppConfig::from_env();

    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| EnvFilter::new("dvalolineup_solver=info,tower_http=info")),
        )
        .init();

    if cfg.rayon_threads > 0 {
        let _ = rayon::ThreadPoolBuilder::new()
            .num_threads(cfg.rayon_threads)
            .build_global();
    }

    let assets_dir = cfg
        .assets_dir
        .canonicalize()
        .unwrap_or_else(|_| cfg.assets_dir.clone());
    info!("Loading map bundles & agent seeds from {}", assets_dir.display());

    let (map_seeds, agents) = read_seed_bundle(&assets_dir)?;

    let mut collisions = HashMap::new();
    for seed in &map_seeds {
        let col_path = assets_dir
            .join("maps")
            .join(&seed.manifest.slug)
            .join(&seed.manifest.collision_glb_file);
        let col = MapCollision::load_glb(&seed.manifest.slug, &col_path)
            .with_context(|| format!("loading collision mesh for '{}'", seed.manifest.slug))?;
        info!(
            map = %seed.manifest.slug,
            triangles = col.triangle_count(),
            bounce_planes = col.bounce_planes.len(),
            spots = seed.spots.len(),
            "Loaded collision mesh into parry3d QBvh"
        );
        collisions.insert(seed.manifest.slug.clone(), Arc::new(col));
    }

    let store: Arc<dyn AppStore> = if let Some(ref db_url) = cfg.database_url {
        info!("Connecting to PostgreSQL backend...");
        Arc::new(PgStore::connect_and_seed(db_url, &map_seeds, &agents).await?)
    } else {
        info!("DATABASE_URL not set — running with seeded in-memory JSON store");
        Arc::new(MemoryStore::from_seed(map_seeds, agents))
    };

    let cache = Arc::new(SolverCache::new(cfg.cache_max_entries, cfg.cache_ttl_secs));
    let metrics = Arc::new(SolverMetrics::default());

    let addr: SocketAddr = format!("{}:{}", cfg.host, cfg.port)
        .parse()
        .context("invalid HOST:PORT bind address")?;

    let state = AppState {
        config: cfg,
        store,
        collisions: Arc::new(RwLock::new(collisions)),
        cache,
        metrics,
        assets_dir,
    };

    let app = build_router(state);
    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .with_context(|| format!("failed binding to {addr}"))?;

    info!("DValoLineup Rust solver listening on http://{addr}");
    axum::serve(
        listener,
        app.into_make_service_with_connect_info::<SocketAddr>(),
    )
    .await?;

    Ok(())
}
