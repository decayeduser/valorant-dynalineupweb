use axum::extract::{Path, Query, State};
use axum::http::{HeaderMap, HeaderValue, Method, StatusCode};
use axum::middleware;
use axum::response::{IntoResponse, Response};
use axum::routing::{delete, get, post, put};
use axum::{Json, Router};
use serde::Deserialize;
use serde_json::json;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::Ordering;
use std::sync::{Arc, RwLock};
use std::time::{Duration, Instant};
use tower_http::compression::CompressionLayer;
use tower_http::cors::{Any, CorsLayer};
use tower_http::limit::RequestBodyLimitLayer;
use tower_http::services::ServeDir;
use tower_http::trace::TraceLayer;

use crate::cache::{filter_signature, quantize, SolverCache, SpotCacheKey, TargetCacheKey};
use crate::config::AppConfig;
use crate::metrics::SolverMetrics;
use crate::models::{
    CalibrationFitRequest, CalibrationFitResult, CalibrationStatus, CreateCalibrationSampleRequest,
    CreateSavedLineupRequest, MapReloadResponse, SimulateRequest, SimulateResponse,
    SolveSpotRequest, SolveSpotResponse, SolveTargetRequest, SolveTargetResponse,
    UpdateAbilityConfigRequest, UpsertStandingSpotRequest,
};
use crate::physics::integrator::{simulate_projectile, SimParams};
use crate::physics::math;
use crate::physics::mesh::MapCollision;
use crate::physics::solver::{fit_calibration_config, solve_for_spot, solve_for_target};
use crate::rate_limit::{rate_limit_middleware, IpRateLimiter};
use crate::store::{read_seed_bundle, AppStore};

#[derive(Clone)]
pub struct AppState {
    pub config: AppConfig,
    pub store: Arc<dyn AppStore>,
    pub collisions: Arc<RwLock<HashMap<String, Arc<MapCollision>>>>,
    pub cache: Arc<SolverCache>,
    pub metrics: Arc<SolverMetrics>,
    pub assets_dir: PathBuf,
}

pub struct ApiError {
    status: StatusCode,
    code: &'static str,
    message: String,
}

impl ApiError {
    fn bad_request(msg: impl Into<String>) -> Self {
        Self { status: StatusCode::BAD_REQUEST, code: "bad_request", message: msg.into() }
    }
    fn not_found(msg: impl Into<String>) -> Self {
        Self { status: StatusCode::NOT_FOUND, code: "not_found", message: msg.into() }
    }
    fn unauthorized() -> Self {
        Self {
            status: StatusCode::UNAUTHORIZED,
            code: "unauthorized",
            message: "Valid Bearer ADMIN_TOKEN is required.".into(),
        }
    }
    fn internal(msg: impl Into<String>) -> Self {
        Self { status: StatusCode::INTERNAL_SERVER_ERROR, code: "internal_error", message: msg.into() }
    }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (
            self.status,
            Json(json!({ "error": self.code, "message": self.message })),
        )
            .into_response()
    }
}

fn require_admin(headers: &HeaderMap, expected_token: &str) -> Result<(), ApiError> {
    let auth = headers
        .get("authorization")
        .and_then(|v| v.to_str().ok())
        .unwrap_or("");
    let provided = auth.strip_prefix("Bearer ").unwrap_or("");
    // Constant-time length + byte comparison
    if provided.is_empty() || provided.len() != expected_token.len() {
        return Err(ApiError::unauthorized());
    }
    let diff = provided
        .bytes()
        .zip(expected_token.bytes())
        .fold(0u8, |acc, (a, b)| acc | (a ^ b));
    if diff != 0 {
        return Err(ApiError::unauthorized());
    }
    Ok(())
}

pub fn build_router(state: AppState) -> Router {
    let limiter = IpRateLimiter::new(state.config.rate_limit_rps, state.config.rate_limit_burst);

    let cors = if state.config.cors_origin.trim() == "*" {
        CorsLayer::new()
            .allow_origin(Any)
            .allow_methods([Method::GET, Method::POST, Method::PUT, Method::DELETE, Method::OPTIONS])
            .allow_headers(Any)
    } else {
        let origins: Vec<HeaderValue> = state
            .config
            .cors_origin
            .split(',')
            .filter_map(|s| HeaderValue::from_str(s.trim()).ok())
            .collect();
        CorsLayer::new()
            .allow_origin(origins)
            .allow_methods([Method::GET, Method::POST, Method::PUT, Method::DELETE, Method::OPTIONS])
            .allow_headers(Any)
    };

    let maps_static = ServeDir::new(state.assets_dir.join("maps"));

    Router::new()
        .route("/healthz", get(healthz))
        .route("/metrics", get(metrics_handler))
        // Public catalog & physics API
        .route("/api/v1/maps", get(list_maps))
        .route("/api/v1/maps/:slug", get(get_map))
        .route("/api/v1/agents", get(list_agents))
        .route("/api/v1/solve/target", post(solve_target_handler))
        .route("/api/v1/solve/spot", post(solve_spot_handler))
        .route("/api/v1/simulate", post(simulate_handler))
        .route("/api/v1/lineups", post(create_saved_lineup))
        .route("/api/v1/lineups/:code", get(get_saved_lineup))
        // Admin & calibration API (Bearer token protected)
        .route("/api/v1/admin/verify", get(admin_verify))
        .route("/api/v1/admin/spots", post(admin_upsert_spot))
        .route("/api/v1/admin/spots/:id", delete(admin_delete_spot))
        .route("/api/v1/admin/abilities/:id", put(admin_update_ability))
        .route("/api/v1/admin/calibration/samples", get(admin_list_samples).post(admin_create_sample))
        .route("/api/v1/admin/calibration/samples/:id", delete(admin_delete_sample))
        .route("/api/v1/admin/calibration/fit", post(admin_fit_calibration))
        .route("/api/v1/admin/maps/reload", post(admin_reload_maps))
        // Serve map GLBs and minimaps directly
        .nest_service("/assets/maps", maps_static)
        .with_state(state)
        .layer(middleware::from_fn_with_state(limiter, rate_limit_middleware))
        .layer(RequestBodyLimitLayer::new(512 * 1024))
        .layer(CompressionLayer::new())
        .layer(cors)
        .layer(TraceLayer::new_for_http())
}

async fn healthz(State(state): State<AppState>) -> impl IntoResponse {
    let loaded_maps: Vec<String> = state
        .collisions
        .read()
        .unwrap()
        .keys()
        .cloned()
        .collect();
    Json(json!({
        "status": "ok",
        "store": state.store.backend_name(),
        "loaded_maps": loaded_maps,
        "cache_entries": state.cache.entry_count(),
    }))
}

async fn metrics_handler(State(state): State<AppState>) -> impl IntoResponse {
    let loaded = state.collisions.read().unwrap().len();
    let body = state
        .metrics
        .render_prometheus(state.cache.entry_count(), loaded);
    (
        StatusCode::OK,
        [("content-type", "text/plain; version=0.0.4; charset=utf-8")],
        body,
    )
}

async fn list_maps(State(state): State<AppState>) -> Result<impl IntoResponse, ApiError> {
    let maps = state
        .store
        .list_maps()
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    Ok(Json(maps))
}

async fn get_map(
    State(state): State<AppState>,
    Path(slug): Path<String>,
) -> Result<impl IntoResponse, ApiError> {
    let detail = state
        .store
        .get_map_detail(&slug)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("map '{slug}' not found")))?;
    Ok(Json(detail))
}

async fn list_agents(State(state): State<AppState>) -> Result<impl IntoResponse, ApiError> {
    let agents = state
        .store
        .list_agents()
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    Ok(Json(agents))
}

async fn solve_target_handler(
    State(state): State<AppState>,
    Json(req): Json<SolveTargetRequest>,
) -> Result<Json<SolveTargetResponse>, ApiError> {
    state.metrics.solve_target_total.fetch_add(1, Ordering::Relaxed);
    let t0 = Instant::now();

    let map_detail = state
        .store
        .get_map_detail(&req.map_slug)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("map '{}' not found", req.map_slug)))?;

    if !map_detail.map.bounds.contains_with_margin(req.target, 1.0) {
        return Err(ApiError::bad_request(
            "target coordinate lies outside valid map bounds",
        ));
    }

    let ability = state
        .store
        .get_ability(&req.ability_id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("ability '{}' not found", req.ability_id)))?;

    let collision = state
        .collisions
        .read()
        .unwrap()
        .get(&req.map_slug)
        .cloned()
        .ok_or_else(|| {
            ApiError::internal(format!("collision mesh not loaded for '{}'", req.map_slug))
        })?;

    let (qx, qy, qz) = quantize(req.target);
    let cache_key = TargetCacheKey {
        map_slug: req.map_slug.clone(),
        ability_id: req.ability_id.clone(),
        qx,
        qy,
        qz,
        filter_sig: filter_signature(&req.filters),
    };

    if let Some(mut hit) = state.cache.get_target(&cache_key).await {
        state
            .metrics
            .solve_target_cache_hits
            .fetch_add(1, Ordering::Relaxed);
        hit.cached = true;
        hit.target = req.target;
        hit.solve_ms = (t0.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
        return Ok(Json(hit));
    }

    let spots = map_detail.standing_spots;
    let filters = req.filters.clone();
    let target = req.target;
    let timeout = Duration::from_millis(state.config.solver_timeout_ms.max(80));

    let summaries = tokio::task::spawn_blocking(move || {
        solve_for_target(&collision, &spots, &ability, target, &filters, timeout)
    })
    .await
    .map_err(|e| {
        state.metrics.solve_errors_total.fetch_add(1, Ordering::Relaxed);
        ApiError::internal(format!("solver worker panicked: {e}"))
    })?;

    let elapsed = t0.elapsed();
    state
        .metrics
        .solve_duration_us_sum
        .fetch_add(elapsed.as_micros() as u64, Ordering::Relaxed);

    let valid_spot_count = summaries.iter().filter(|s| s.valid).count();
    let total_spot_count = summaries.len();
    let resp = SolveTargetResponse {
        map_slug: req.map_slug,
        ability_id: req.ability_id,
        target: req.target,
        cached: false,
        solve_ms: (elapsed.as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
        valid_spot_count,
        total_spot_count,
        spots: summaries,
    };

    state.cache.insert_target(cache_key, resp.clone()).await;
    Ok(Json(resp))
}

async fn solve_spot_handler(
    State(state): State<AppState>,
    Json(req): Json<SolveSpotRequest>,
) -> Result<Json<SolveSpotResponse>, ApiError> {
    state.metrics.solve_spot_total.fetch_add(1, Ordering::Relaxed);
    let t0 = Instant::now();

    let map_detail = state
        .store
        .get_map_detail(&req.map_slug)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("map '{}' not found", req.map_slug)))?;

    if !map_detail.map.bounds.contains_with_margin(req.target, 1.0) {
        return Err(ApiError::bad_request(
            "target coordinate lies outside valid map bounds",
        ));
    }

    let spot = map_detail
        .standing_spots
        .into_iter()
        .find(|s| s.id == req.standing_spot_id)
        .ok_or_else(|| {
            ApiError::not_found(format!(
                "standing spot '{}' not found on map '{}'",
                req.standing_spot_id, req.map_slug
            ))
        })?;

    let ability = state
        .store
        .get_ability(&req.ability_id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("ability '{}' not found", req.ability_id)))?;

    let collision = state
        .collisions
        .read()
        .unwrap()
        .get(&req.map_slug)
        .cloned()
        .ok_or_else(|| {
            ApiError::internal(format!("collision mesh not loaded for '{}'", req.map_slug))
        })?;

    let (qx, qy, qz) = quantize(req.target);
    let cache_key = SpotCacheKey {
        map_slug: req.map_slug.clone(),
        ability_id: req.ability_id.clone(),
        spot_id: req.standing_spot_id.clone(),
        qx,
        qy,
        qz,
        filter_sig: filter_signature(&req.filters),
    };

    if let Some(mut hit) = state.cache.get_spot(&cache_key).await {
        state
            .metrics
            .solve_spot_cache_hits
            .fetch_add(1, Ordering::Relaxed);
        hit.cached = true;
        hit.target = req.target;
        hit.solve_ms = (t0.elapsed().as_secs_f64() * 1000.0 * 100.0).round() / 100.0;
        return Ok(Json(hit));
    }

    let filters = req.filters.clone();
    let target = req.target;
    // Allow extra budget for single-spot on-demand 2-bounce calculation
    let budget_ms = if filters.include_two_bounce {
        (state.config.solver_timeout_ms * 2).min(900)
    } else {
        state.config.solver_timeout_ms.max(80)
    };
    let deadline = Instant::now() + Duration::from_millis(budget_ms);

    let outcome = tokio::task::spawn_blocking(move || {
        solve_for_spot(&collision, &spot, &ability, target, &filters, deadline)
    })
    .await
    .map_err(|e| {
        state.metrics.solve_errors_total.fetch_add(1, Ordering::Relaxed);
        ApiError::internal(format!("solver worker panicked: {e}"))
    })?;

    let elapsed = t0.elapsed();
    state
        .metrics
        .solve_duration_us_sum
        .fetch_add(elapsed.as_micros() as u64, Ordering::Relaxed);

    let resp = SolveSpotResponse {
        map_slug: req.map_slug,
        ability_id: req.ability_id,
        standing_spot_id: req.standing_spot_id,
        target: req.target,
        cached: false,
        solve_ms: (elapsed.as_secs_f64() * 1000.0 * 100.0).round() / 100.0,
        solutions: outcome.solutions,
        block_reason: outcome.block_reason,
        block_detail: outcome.block_detail,
    };

    state.cache.insert_spot(cache_key, resp.clone()).await;
    Ok(Json(resp))
}

async fn simulate_handler(
    State(state): State<AppState>,
    Json(req): Json<SimulateRequest>,
) -> Result<Json<SimulateResponse>, ApiError> {
    state.metrics.simulate_total.fetch_add(1, Ordering::Relaxed);

    if !req.yaw_deg.is_finite() || !req.pitch_deg.is_finite() {
        return Err(ApiError::bad_request("yaw_deg and pitch_deg must be finite"));
    }

    let spot = state
        .store
        .get_standing_spot(&req.standing_spot_id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| {
            ApiError::not_found(format!("standing spot '{}' not found", req.standing_spot_id))
        })?;

    let ability = state
        .store
        .get_ability(&req.ability_id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("ability '{}' not found", req.ability_id)))?;

    let collision = state
        .collisions
        .read()
        .unwrap()
        .get(&req.map_slug)
        .cloned()
        .ok_or_else(|| {
            ApiError::not_found(format!("collision mesh not loaded for '{}'", req.map_slug))
        })?;

    let eye = spot.eye_position(req.throw_type);
    let sim = simulate_projectile(
        &collision,
        ability.physics_model,
        &ability.config,
        &SimParams {
            eye_position: eye,
            yaw_deg: req.yaw_deg,
            pitch_deg: req.pitch_deg.clamp(-89.5, 89.5),
            charge_level: req.charge_level,
            desired_bounces: req.desired_bounces,
            throw_type: req.throw_type,
            record_trajectory: true,
        },
    );

    let error_to_target_m = req
        .reference_target
        .map(|t| (math::dist(sim.landing_position, t) * 1000.0).round() / 1000.0);

    Ok(Json(SimulateResponse {
        eye_position: sim.eye_position,
        aim_dir: sim.aim_dir,
        hit_skybox: sim.hit_skybox,
        timed_out: sim.timed_out,
        landing_position: sim.landing_position,
        flight_time: (sim.flight_time * 1000.0).round() / 1000.0,
        bounces_used: sim.bounces_used,
        error_to_target_m,
        bounce_events: sim.bounce_events,
        trajectory: sim.trajectory,
    }))
}

async fn create_saved_lineup(
    State(state): State<AppState>,
    Json(req): Json<CreateSavedLineupRequest>,
) -> Result<(StatusCode, Json<crate::models::SavedLineup>), ApiError> {
    if req.label.len() > 140 {
        return Err(ApiError::bad_request("label must be <= 140 characters"));
    }
    let saved = state
        .store
        .create_saved_lineup(req)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    Ok((StatusCode::CREATED, Json(saved)))
}

async fn get_saved_lineup(
    State(state): State<AppState>,
    Path(code): Path<String>,
) -> Result<Json<crate::models::SavedLineup>, ApiError> {
    let saved = state
        .store
        .get_saved_lineup(&code)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("saved lineup '{code}' not found")))?;
    Ok(Json(saved))
}

// ── Admin & Calibration Routes ────────────────────────────────────────────────

async fn admin_verify(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<impl IntoResponse, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    Ok(Json(json!({ "ok": true, "store": state.store.backend_name() })))
}

async fn admin_upsert_spot(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<UpsertStandingSpotRequest>,
) -> Result<Json<crate::models::StandingSpot>, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    if req.label.trim().is_empty() || req.slug.trim().is_empty() {
        return Err(ApiError::bad_request("label and slug are required"));
    }
    if req.position.iter().any(|v| !v.is_finite()) {
        return Err(ApiError::bad_request("position must contain finite numbers"));
    }
    let spot = state
        .store
        .upsert_standing_spot(req)
        .await
        .map_err(|e| ApiError::bad_request(e.to_string()))?;
    state.cache.invalidate_all();
    Ok(Json(spot))
}

async fn admin_delete_spot(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<impl IntoResponse, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    let deleted = state
        .store
        .delete_standing_spot(&id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    if !deleted {
        return Err(ApiError::not_found(format!("spot '{id}' not found")));
    }
    state.cache.invalidate_all();
    Ok(Json(json!({ "deleted": true, "id": id })))
}

async fn admin_update_ability(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<String>,
    Json(req): Json<UpdateAbilityConfigRequest>,
) -> Result<Json<crate::models::Ability>, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    req.config.validate().map_err(ApiError::bad_request)?;
    let updated = state
        .store
        .update_ability_config(&id, req)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("ability '{id}' not found")))?;
    state.cache.invalidate_all();
    Ok(Json(updated))
}

#[derive(Deserialize)]
struct SampleQuery {
    ability_id: Option<String>,
}

async fn admin_list_samples(
    State(state): State<AppState>,
    headers: HeaderMap,
    Query(q): Query<SampleQuery>,
) -> Result<impl IntoResponse, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    let samples = state
        .store
        .list_calibration_samples(q.ability_id.as_deref())
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    Ok(Json(samples))
}

async fn admin_create_sample(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<CreateCalibrationSampleRequest>,
) -> Result<(StatusCode, Json<crate::models::CalibrationSample>), ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    if !req.yaw_deg.is_finite()
        || !req.pitch_deg.is_finite()
        || req.actual_landing.iter().any(|v| !v.is_finite())
    {
        return Err(ApiError::bad_request("angles and actual_landing must be finite"));
    }
    let created = state
        .store
        .create_calibration_sample(req)
        .await
        .map_err(|e| ApiError::bad_request(e.to_string()))?;
    Ok((StatusCode::CREATED, Json(created)))
}

async fn admin_delete_sample(
    State(state): State<AppState>,
    headers: HeaderMap,
    Path(id): Path<String>,
) -> Result<impl IntoResponse, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    let deleted = state
        .store
        .delete_calibration_sample(&id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;
    if !deleted {
        return Err(ApiError::not_found(format!("sample '{id}' not found")));
    }
    Ok(Json(json!({ "deleted": true, "id": id })))
}

async fn admin_fit_calibration(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(req): Json<CalibrationFitRequest>,
) -> Result<Json<CalibrationFitResult>, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    let ability = state
        .store
        .get_ability(&req.ability_id)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?
        .ok_or_else(|| ApiError::not_found(format!("ability '{}' not found", req.ability_id)))?;

    let samples = state
        .store
        .list_calibration_samples(Some(&req.ability_id))
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;

    if samples.is_empty() {
        return Err(ApiError::bad_request(
            "record at least 1 calibration sample before running the auto-fitter",
        ));
    }

    let mut paired = Vec::with_capacity(samples.len());
    for s in samples {
        if let Some(spot) = state
            .store
            .get_standing_spot(&s.standing_spot_id)
            .await
            .map_err(|e| ApiError::internal(e.to_string()))?
        {
            paired.push((s, spot));
        }
    }
    if paired.is_empty() {
        return Err(ApiError::bad_request(
            "none of the calibration samples reference an existing standing spot",
        ));
    }

    let sample_count = paired.len();
    let cols_snapshot: HashMap<String, Arc<MapCollision>> =
        state.collisions.read().unwrap().clone();
    let ability_clone = ability.clone();

    let (rmse_before_m, rmse_after_m, speed_scale, fitted_config) =
        tokio::task::spawn_blocking(move || {
            fit_calibration_config(&ability_clone, &paired, |slug| {
                cols_snapshot.get(slug).cloned()
            })
        })
        .await
        .map_err(|e| ApiError::internal(format!("fitter task error: {e}")))?;

    if req.apply {
        state
            .store
            .update_ability_config(
                &req.ability_id,
                UpdateAbilityConfigRequest {
                    config: fitted_config.clone(),
                    calibration_status: Some(CalibrationStatus::Calibrated),
                    patch_version: None,
                },
            )
            .await
            .map_err(|e| ApiError::internal(e.to_string()))?;
        state.cache.invalidate_all();
    }

    Ok(Json(CalibrationFitResult {
        ability_id: req.ability_id,
        sample_count,
        rmse_before_m,
        rmse_after_m,
        speed_scale,
        fitted_config,
        applied: req.apply,
    }))
}

async fn admin_reload_maps(
    State(state): State<AppState>,
    headers: HeaderMap,
) -> Result<Json<MapReloadResponse>, ApiError> {
    require_admin(&headers, &state.config.admin_token)?;
    let (map_seeds, _) =
        read_seed_bundle(&state.assets_dir).map_err(|e| ApiError::internal(e.to_string()))?;

    let mut new_cols = HashMap::new();
    let mut triangle_counts = HashMap::new();
    let mut plane_counts = HashMap::new();
    let mut reloaded_maps = Vec::new();

    for seed in &map_seeds {
        let col_path = state
            .assets_dir
            .join("maps")
            .join(&seed.manifest.slug)
            .join(&seed.manifest.collision_glb_file);
        let col = MapCollision::load_glb(&seed.manifest.slug, &col_path)
            .map_err(|e| ApiError::internal(e.to_string()))?;
        triangle_counts.insert(seed.manifest.slug.clone(), col.triangle_count());
        plane_counts.insert(seed.manifest.slug.clone(), col.bounce_planes.len());
        reloaded_maps.push(seed.manifest.slug.clone());
        new_cols.insert(seed.manifest.slug.clone(), Arc::new(col));
    }

    state
        .store
        .sync_maps_from_disk(&map_seeds)
        .await
        .map_err(|e| ApiError::internal(e.to_string()))?;

    *state.collisions.write().unwrap() = new_cols;
    state.cache.invalidate_all();

    Ok(Json(MapReloadResponse {
        reloaded_maps,
        triangle_counts,
        plane_counts,
    }))
}
