use moka::future::Cache;
use std::time::Duration;

use crate::models::{SolveFilters, SolveSpotResponse, SolveTargetResponse, Vec3};

/// Quantization grid resolution (meters) for spatial trajectory caching.
const GRID_STEP_M: f64 = 0.15;

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct TargetCacheKey {
    pub map_slug: String,
    pub ability_id: String,
    pub qx: i32,
    pub qy: i32,
    pub qz: i32,
    pub filter_sig: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct SpotCacheKey {
    pub map_slug: String,
    pub ability_id: String,
    pub spot_id: String,
    pub qx: i32,
    pub qy: i32,
    pub qz: i32,
    pub filter_sig: String,
}

pub struct SolverCache {
    target_cache: Cache<TargetCacheKey, SolveTargetResponse>,
    spot_cache: Cache<SpotCacheKey, SolveSpotResponse>,
}

impl SolverCache {
    pub fn new(max_entries: u64, ttl_secs: u64) -> Self {
        let ttl = Duration::from_secs(ttl_secs.max(10));
        let half = (max_entries / 2).max(256);
        Self {
            target_cache: Cache::builder().max_capacity(half).time_to_live(ttl).build(),
            spot_cache: Cache::builder().max_capacity(half).time_to_live(ttl).build(),
        }
    }

    pub async fn get_target(&self, key: &TargetCacheKey) -> Option<SolveTargetResponse> {
        self.target_cache.get(key).await
    }

    pub async fn insert_target(&self, key: TargetCacheKey, val: SolveTargetResponse) {
        self.target_cache.insert(key, val).await;
    }

    pub async fn get_spot(&self, key: &SpotCacheKey) -> Option<SolveSpotResponse> {
        self.spot_cache.get(key).await
    }

    pub async fn insert_spot(&self, key: SpotCacheKey, val: SolveSpotResponse) {
        self.spot_cache.insert(key, val).await;
    }

    pub fn invalidate_all(&self) {
        self.target_cache.invalidate_all();
        self.spot_cache.invalidate_all();
    }

    pub fn entry_count(&self) -> u64 {
        self.target_cache.entry_count() + self.spot_cache.entry_count()
    }
}

pub fn quantize(v: Vec3) -> (i32, i32, i32) {
    (
        (v[0] / GRID_STEP_M).round() as i32,
        (v[1] / GRID_STEP_M).round() as i32,
        (v[2] / GRID_STEP_M).round() as i32,
    )
}

pub fn filter_signature(f: &SolveFilters) -> String {
    let mut charges = f.charge_levels.clone().unwrap_or_default();
    charges.sort_unstable();
    charges.dedup();
    format!(
        "{:?}|{:?}|{}|{}|{}|{}|{:?}",
        f.side,
        f.max_bounces,
        f.allow_jump as u8,
        f.allow_crouch as u8,
        f.allow_run as u8,
        f.include_two_bounce as u8,
        charges
    )
}
