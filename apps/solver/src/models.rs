use serde::{Deserialize, Serialize};
use std::collections::HashMap;

pub type Vec3 = [f64; 3];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Side {
    Attack,
    Defense,
    Both,
}

impl Side {
    pub fn as_str(&self) -> &'static str {
        match self {
            Side::Attack => "attack",
            Side::Defense => "defense",
            Side::Both => "both",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "attack" => Side::Attack,
            "defense" => Side::Defense,
            _ => Side::Both,
        }
    }

    pub fn matches_filter(&self, filter: Option<Side>) -> bool {
        match filter {
            None | Some(Side::Both) => true,
            Some(f) => *self == Side::Both || *self == f,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PhysicsModel {
    ParabolicDetonate,
    MultiChargeBounce,
    TimeCappedDrop,
}

impl PhysicsModel {
    pub fn as_str(&self) -> &'static str {
        match self {
            PhysicsModel::ParabolicDetonate => "parabolic_detonate",
            PhysicsModel::MultiChargeBounce => "multi_charge_bounce",
            PhysicsModel::TimeCappedDrop => "time_capped_drop",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "multi_charge_bounce" => PhysicsModel::MultiChargeBounce,
            "time_capped_drop" => PhysicsModel::TimeCappedDrop,
            _ => PhysicsModel::ParabolicDetonate,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CalibrationStatus {
    Estimated,
    Calibrated,
}

impl CalibrationStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            CalibrationStatus::Estimated => "estimated",
            CalibrationStatus::Calibrated => "calibrated",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "calibrated" => CalibrationStatus::Calibrated,
            _ => CalibrationStatus::Estimated,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ThrowType {
    Standing,
    Crouch,
    Jump,
    Run,
}

impl ThrowType {
    pub fn as_str(&self) -> &'static str {
        match self {
            ThrowType::Standing => "standing",
            ThrowType::Crouch => "crouch",
            ThrowType::Jump => "jump",
            ThrowType::Run => "run",
        }
    }

    pub fn from_db(s: &str) -> Self {
        match s {
            "crouch" => ThrowType::Crouch,
            "jump" => ThrowType::Jump,
            "run" => ThrowType::Run,
            _ => ThrowType::Standing,
        }
    }

    pub fn simplicity_rank(&self) -> u8 {
        match self {
            ThrowType::Standing => 0,
            ThrowType::Crouch => 1,
            ThrowType::Jump => 2,
            ThrowType::Run => 3,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ForgivenessTier {
    Forgiving,
    Medium,
    Tight,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ArcKind {
    Low,
    High,
    Bank,
    Drop,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BlockReason {
    OutOfRange,
    BlockedBySkybox,
    BlockedByGeometry,
    NoValidBouncePlane,
    Timeout,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MinimapTransform {
    pub min_x: f64,
    pub max_x: f64,
    pub min_z: f64,
    pub max_z: f64,
    pub width: f64,
    pub height: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapBounds {
    pub min: Vec3,
    pub max: Vec3,
}

impl MapBounds {
    pub fn contains_with_margin(&self, p: Vec3, margin: f64) -> bool {
        p[0].is_finite()
            && p[1].is_finite()
            && p[2].is_finite()
            && p[0] >= self.min[0] - margin
            && p[0] <= self.max[0] + margin
            && p[1] >= self.min[1] - margin
            && p[1] <= self.max[1] + margin
            && p[2] >= self.min[2] - margin
            && p[2] <= self.max[2] + margin
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapCallout {
    pub region: String,
    pub super_region: String,
    pub position: Vec3,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapManifestFile {
    pub slug: String,
    pub name: String,
    #[serde(default)]
    pub subtitle: String,
    #[serde(default = "default_version")]
    pub version: String,
    pub visual_glb_url: String,
    #[serde(default = "default_collision_file")]
    pub collision_glb_file: String,
    pub minimap_url: String,
    #[serde(default)]
    pub splash_url: Option<String>,
    #[serde(default)]
    pub list_icon_url: Option<String>,
    pub minimap_transform: MinimapTransform,
    pub bounds: MapBounds,
    #[serde(default = "default_eye_stand")]
    pub default_eye_height_stand: f64,
    #[serde(default = "default_eye_crouch")]
    pub default_eye_height_crouch: f64,
    #[serde(default = "default_true")]
    pub is_published: bool,
    #[serde(default)]
    pub callouts: Vec<MapCallout>,
}

fn default_version() -> String {
    "1.0.0".to_string()
}

fn default_collision_file() -> String {
    "collision.glb".to_string()
}

pub fn default_eye_stand() -> f64 {
    1.50
}

pub fn default_eye_crouch() -> f64 {
    1.05
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapSummary {
    pub slug: String,
    pub name: String,
    pub subtitle: String,
    pub version: String,
    pub visual_glb_url: String,
    pub minimap_url: String,
    #[serde(default)]
    pub splash_url: Option<String>,
    #[serde(default)]
    pub list_icon_url: Option<String>,
    pub minimap_transform: MinimapTransform,
    pub bounds: MapBounds,
    pub default_eye_height_stand: f64,
    pub default_eye_height_crouch: f64,
    pub spot_count: usize,
    pub is_published: bool,
    #[serde(default)]
    pub callouts: Vec<MapCallout>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StandingSpot {
    pub id: String,
    pub map_slug: String,
    pub slug: String,
    pub label: String,
    pub zone: String,
    pub side: Side,
    pub position: Vec3,
    #[serde(default = "default_eye_stand")]
    pub eye_height_stand: f64,
    #[serde(default = "default_eye_crouch")]
    pub eye_height_crouch: f64,
    #[serde(default = "default_true")]
    pub supports_jump: bool,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub ref_image_url: Option<String>,
    #[serde(default)]
    pub panorama_url: Option<String>,
    #[serde(default)]
    pub panorama_yaw_offset_deg: f64,
}

impl StandingSpot {
    pub fn eye_position(&self, throw_type: ThrowType) -> Vec3 {
        let h = match throw_type {
            ThrowType::Crouch => self.eye_height_crouch,
            _ => self.eye_height_stand,
        };
        [self.position[0], self.position[1] + h, self.position[2]]
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapDetail {
    pub map: MapSummary,
    pub standing_spots: Vec<StandingSpot>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AbilityPhysicsConfig {
    pub charge_speeds: Vec<f64>,
    pub gravity: f64,
    pub linear_drag: f64,
    pub max_bounces: u8,
    pub restitution: f64,
    pub bounce_friction: f64,
    pub floor_detonate_min_ny: f64,
    pub projectile_radius: f64,
    pub max_flight_time: f64,
    pub throw_offset_forward: f64,
    pub throw_offset_up: f64,
    pub jump_throw_vz: f64,
    pub run_throw_v_fwd: f64,
    pub effect_radius: f64,
    pub color_hex: String,
}

impl AbilityPhysicsConfig {
    pub fn validate(&self) -> Result<(), String> {
        if self.charge_speeds.is_empty() || self.charge_speeds.len() > 6 {
            return Err("charge_speeds must have 1..=6 entries".into());
        }
        if self
            .charge_speeds
            .iter()
            .any(|s| !s.is_finite() || *s <= 1.0 || *s > 120.0)
        {
            return Err("charge_speeds values must be in (1, 120] m/s".into());
        }
        if !self.gravity.is_finite() || self.gravity <= 0.1 || self.gravity > 100.0 {
            return Err("gravity must be in (0.1, 100] m/s^2".into());
        }
        if !self.linear_drag.is_finite() || self.linear_drag < 0.0 || self.linear_drag > 5.0 {
            return Err("linear_drag must be in [0, 5]".into());
        }
        if self.max_bounces > 3 {
            return Err("max_bounces must be <= 3".into());
        }
        if !self.restitution.is_finite() || !(0.0..=1.0).contains(&self.restitution) {
            return Err("restitution must be in [0, 1]".into());
        }
        if !self.bounce_friction.is_finite() || !(0.0..=1.0).contains(&self.bounce_friction) {
            return Err("bounce_friction must be in [0, 1]".into());
        }
        if !self.max_flight_time.is_finite()
            || self.max_flight_time <= 0.1
            || self.max_flight_time > 30.0
        {
            return Err("max_flight_time must be in (0.1, 30] s".into());
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Ability {
    pub id: String,
    pub agent_slug: String,
    pub slug: String,
    pub name: String,
    pub slot: String,
    pub tier: u8,
    pub description: String,
    #[serde(default)]
    pub icon_url: Option<String>,
    pub physics_model: PhysicsModel,
    pub config: AbilityPhysicsConfig,
    pub calibration_status: CalibrationStatus,
    pub patch_version: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AgentWithAbilities {
    pub slug: String,
    pub name: String,
    pub role: String,
    pub accent_color: String,
    #[serde(default)]
    pub icon_url: Option<String>,
    #[serde(default)]
    pub role_icon_url: Option<String>,
    pub abilities: Vec<Ability>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BounceEvent {
    pub position: Vec3,
    pub normal: Vec3,
    pub time: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LineupSolution {
    pub id: String,
    pub standing_spot_id: String,
    pub standing_spot_label: String,
    pub eye_position: Vec3,
    pub yaw_deg: f64,
    pub pitch_deg: f64,
    pub aim_dir: Vec3,
    pub charge_level: usize,
    pub charge_bars: usize,
    pub bounces: u8,
    pub throw_type: ThrowType,
    pub arc_kind: ArcKind,
    pub flight_time: f64,
    pub distance_m: f64,
    pub landing_position: Vec3,
    pub error_m: f64,
    pub forgiveness_score: f64,
    pub max_drift_m: f64,
    pub forgiveness_tier: ForgivenessTier,
    pub bounce_events: Vec<BounceEvent>,
    pub trajectory: Vec<Vec3>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SolveFilters {
    #[serde(default)]
    pub side: Option<Side>,
    #[serde(default)]
    pub max_bounces: Option<u8>,
    #[serde(default = "default_true")]
    pub allow_jump: bool,
    #[serde(default)]
    pub allow_crouch: bool,
    #[serde(default)]
    pub allow_run: bool,
    #[serde(default)]
    pub include_two_bounce: bool,
    #[serde(default)]
    pub charge_levels: Option<Vec<usize>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SolveTargetRequest {
    pub map_slug: String,
    pub ability_id: String,
    pub target: Vec3,
    #[serde(default)]
    pub filters: SolveFilters,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpotSolveSummary {
    pub standing_spot_id: String,
    pub valid: bool,
    pub solution_count: usize,
    pub min_bounces: Option<u8>,
    pub best_solution: Option<LineupSolution>,
    pub block_reason: Option<BlockReason>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SolveTargetResponse {
    pub map_slug: String,
    pub ability_id: String,
    pub target: Vec3,
    pub cached: bool,
    pub solve_ms: f64,
    pub valid_spot_count: usize,
    pub total_spot_count: usize,
    pub spots: Vec<SpotSolveSummary>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SolveSpotRequest {
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub target: Vec3,
    #[serde(default)]
    pub filters: SolveFilters,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SolveSpotResponse {
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub target: Vec3,
    pub cached: bool,
    pub solve_ms: f64,
    pub solutions: Vec<LineupSolution>,
    pub block_reason: Option<BlockReason>,
    pub block_detail: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SimulateRequest {
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub yaw_deg: f64,
    pub pitch_deg: f64,
    #[serde(default)]
    pub charge_level: usize,
    #[serde(default)]
    pub desired_bounces: u8,
    #[serde(default = "default_throw_standing")]
    pub throw_type: ThrowType,
    #[serde(default)]
    pub reference_target: Option<Vec3>,
}

fn default_throw_standing() -> ThrowType {
    ThrowType::Standing
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SimulateResponse {
    pub eye_position: Vec3,
    pub aim_dir: Vec3,
    pub hit_skybox: bool,
    pub timed_out: bool,
    pub landing_position: Vec3,
    pub flight_time: f64,
    pub bounces_used: u8,
    pub error_to_target_m: Option<f64>,
    pub bounce_events: Vec<BounceEvent>,
    pub trajectory: Vec<Vec3>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CreateSavedLineupRequest {
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub target: Vec3,
    pub solution: LineupSolution,
    #[serde(default)]
    pub label: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SavedLineup {
    pub short_code: String,
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub target: Vec3,
    pub solution: LineupSolution,
    pub label: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpsertStandingSpotRequest {
    pub id: Option<String>,
    pub map_slug: String,
    pub slug: String,
    pub label: String,
    pub zone: String,
    pub side: Side,
    pub position: Vec3,
    #[serde(default = "default_eye_stand")]
    pub eye_height_stand: f64,
    #[serde(default = "default_eye_crouch")]
    pub eye_height_crouch: f64,
    #[serde(default = "default_true")]
    pub supports_jump: bool,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub ref_image_url: Option<String>,
    #[serde(default)]
    pub panorama_url: Option<String>,
    #[serde(default)]
    pub panorama_yaw_offset_deg: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateAbilityConfigRequest {
    pub config: AbilityPhysicsConfig,
    pub calibration_status: Option<CalibrationStatus>,
    pub patch_version: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CalibrationSample {
    pub id: String,
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    pub charge_level: usize,
    pub bounces: u8,
    pub throw_type: ThrowType,
    pub yaw_deg: f64,
    pub pitch_deg: f64,
    pub actual_landing: Vec3,
    pub notes: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CreateCalibrationSampleRequest {
    pub map_slug: String,
    pub ability_id: String,
    pub standing_spot_id: String,
    #[serde(default)]
    pub charge_level: usize,
    #[serde(default)]
    pub bounces: u8,
    #[serde(default = "default_throw_standing")]
    pub throw_type: ThrowType,
    pub yaw_deg: f64,
    pub pitch_deg: f64,
    pub actual_landing: Vec3,
    #[serde(default)]
    pub notes: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CalibrationFitRequest {
    pub ability_id: String,
    #[serde(default)]
    pub apply: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CalibrationFitResult {
    pub ability_id: String,
    pub sample_count: usize,
    pub rmse_before_m: f64,
    pub rmse_after_m: f64,
    pub speed_scale: f64,
    pub fitted_config: AbilityPhysicsConfig,
    pub applied: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapReloadResponse {
    pub reloaded_maps: Vec<String>,
    pub triangle_counts: HashMap<String, usize>,
    pub plane_counts: HashMap<String, usize>,
}
