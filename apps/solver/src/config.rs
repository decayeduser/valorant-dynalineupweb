use std::env;
use std::path::PathBuf;

#[derive(Debug, Clone)]
pub struct AppConfig {
    pub host: String,
    pub port: u16,
    pub assets_dir: PathBuf,
    pub database_url: Option<String>,
    pub admin_token: String,
    pub cors_origin: String,
    pub solver_timeout_ms: u64,
    pub rayon_threads: usize,
    pub cache_max_entries: u64,
    pub cache_ttl_secs: u64,
    pub rate_limit_rps: f64,
    pub rate_limit_burst: f64,
}

impl AppConfig {
    pub fn from_env() -> Self {
        let _ = dotenvy::dotenv();

        let host = env::var("HOST").unwrap_or_else(|_| "0.0.0.0".to_string());
        let port = env::var("PORT")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(8080);

        let assets_dir = env::var("ASSETS_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|_| {
                let candidate = PathBuf::from("assets");
                if candidate.exists() {
                    candidate
                } else {
                    PathBuf::from("../../assets")
                }
            });

        let database_url = env::var("DATABASE_URL")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty());

        let admin_token = env::var("ADMIN_TOKEN")
            .unwrap_or_else(|_| "dev-admin-token-change-me".to_string());

        let cors_origin = env::var("CORS_ORIGIN")
            .unwrap_or_else(|_| "http://localhost:3000".to_string());

        let solver_timeout_ms = env::var("SOLVER_TIMEOUT_MS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(350);

        let rayon_threads = env::var("RAYON_THREADS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(0);

        let cache_max_entries = env::var("CACHE_MAX_ENTRIES")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(20_000);

        let cache_ttl_secs = env::var("CACHE_TTL_SECS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(600);

        let rate_limit_rps = env::var("RATE_LIMIT_RPS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(15.0);

        let rate_limit_burst = env::var("RATE_LIMIT_BURST")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(40.0);

        Self {
            host,
            port,
            assets_dir,
            database_url,
            admin_token,
            cors_origin,
            solver_timeout_ms,
            rayon_threads,
            cache_max_entries,
            cache_ttl_secs,
            rate_limit_rps,
            rate_limit_burst,
        }
    }
}
