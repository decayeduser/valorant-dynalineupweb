export type Vec3 = [number, number, number];

export type Side = "attack" | "defense" | "both";

export type PhysicsModel =
  | "parabolic_detonate"
  | "multi_charge_bounce"
  | "time_capped_drop";

export type CalibrationStatus = "estimated" | "calibrated";

export type ThrowType = "standing" | "crouch" | "jump" | "run";

export type ForgivenessTier = "forgiving" | "medium" | "tight";

export type ArcKind = "low" | "high" | "bank" | "drop";

export type BlockReason =
  | "out_of_range"
  | "blocked_by_skybox"
  | "blocked_by_geometry"
  | "no_valid_bounce_plane"
  | "timeout";

export interface MinimapTransform {
  min_x: number;
  max_x: number;
  min_z: number;
  max_z: number;
  width: number;
  height: number;
}

export interface MapBounds {
  min: Vec3;
  max: Vec3;
}

export interface MapCallout {
  region: string;
  super_region: string;
  position: Vec3;
}

export interface MapSummary {
  slug: string;
  name: string;
  subtitle: string;
  version: string;
  visual_glb_url: string;
  minimap_url: string;
  splash_url?: string | null;
  list_icon_url?: string | null;
  minimap_transform: MinimapTransform;
  bounds: MapBounds;
  default_eye_height_stand: number;
  default_eye_height_crouch: number;
  spot_count: number;
  is_published: boolean;
  callouts?: MapCallout[];
}

export interface StandingSpot {
  id: string;
  map_slug: string;
  slug: string;
  label: string;
  zone: string;
  side: Side;
  position: Vec3;
  eye_height_stand: number;
  eye_height_crouch: number;
  supports_jump: boolean;
  notes: string;
  ref_image_url?: string | null;
  /** Optional stitched 360° equirectangular Custom-Game panorama image URL. */
  panorama_url?: string | null;
  /** Compass yaw calibration offset (degrees) aligning panorama North to world -Z. */
  panorama_yaw_offset_deg?: number;
}

export interface MapDetail {
  map: MapSummary;
  standing_spots: StandingSpot[];
}

export interface AbilityPhysicsConfig {
  /** Launch speeds in m/s indexed by charge level (index 0 = tap / single speed). */
  charge_speeds: number[];
  /** Positive downward acceleration magnitude in m/s^2. */
  gravity: number;
  /** Linear air drag coefficient (1/s). 0 = vacuum parabola. */
  linear_drag: number;
  /** Maximum specular wall/floor bounces allowed. */
  max_bounces: number;
  /** Normal velocity coefficient of restitution (0..=1). */
  restitution: number;
  /** Tangential velocity damping per bounce (0..=1). */
  bounce_friction: number;
  /** Minimum surface normal.y to immediately detonate/stick for parabolic_detonate. */
  floor_detonate_min_ny: number;
  /** Approximate projectile collision radius (meters). */
  projectile_radius: number;
  /** Hard air time cap in seconds; triggers vertical drop for time_capped_drop. */
  max_flight_time: number;
  /** Forward spawn offset from eye along look direction (meters). */
  throw_offset_forward: number;
  /** Vertical spawn offset from eye (meters). */
  throw_offset_up: number;
  /** Upward velocity boost applied on jump throws (m/s). */
  jump_throw_vz: number;
  /** Forward horizontal velocity boost applied on run throws (m/s). */
  run_throw_v_fwd: number;
  /** Effective blast/reveal radius for 3D ground ring preview (meters). */
  effect_radius: number;
  /** Hex accent color used for trajectory rendering. */
  color_hex: string;
}

export interface Ability {
  id: string;
  agent_slug: string;
  slug: string;
  name: string;
  slot: string;
  tier: 1 | 2 | 3;
  description: string;
  icon_url?: string | null;
  physics_model: PhysicsModel;
  config: AbilityPhysicsConfig;
  calibration_status: CalibrationStatus;
  patch_version: string;
}

export interface AgentWithAbilities {
  slug: string;
  name: string;
  role: string;
  accent_color: string;
  icon_url?: string | null;
  role_icon_url?: string | null;
  abilities: Ability[];
}

export interface BounceEvent {
  position: Vec3;
  normal: Vec3;
  time: number;
}

export interface LineupSolution {
  id: string;
  standing_spot_id: string;
  standing_spot_label: string;
  eye_position: Vec3;
  /** Compass yaw in degrees [0, 360). 0 = -Z (North), 90 = +X (East). */
  yaw_deg: number;
  /** Pitch in degrees [-89.5, 89.5]. Positive = looking up. */
  pitch_deg: number;
  /** Normalized launch direction vector matching (yaw_deg, pitch_deg). */
  aim_dir: Vec3;
  charge_level: number;
  charge_bars: number;
  bounces: number;
  throw_type: ThrowType;
  arc_kind: ArcKind;
  flight_time: number;
  distance_m: number;
  landing_position: Vec3;
  error_m: number;
  forgiveness_score: number;
  max_drift_m: number;
  forgiveness_tier: ForgivenessTier;
  bounce_events: BounceEvent[];
  trajectory: Vec3[];
}

export interface SolveFilters {
  side?: Side | null;
  max_bounces?: number | null;
  allow_jump?: boolean;
  allow_crouch?: boolean;
  allow_run?: boolean;
  include_two_bounce?: boolean;
  charge_levels?: number[] | null;
}

export interface SolveTargetRequest {
  map_slug: string;
  ability_id: string;
  target: Vec3;
  filters?: SolveFilters;
}

export interface SpotSolveSummary {
  standing_spot_id: string;
  valid: boolean;
  solution_count: number;
  min_bounces: number | null;
  best_solution: LineupSolution | null;
  block_reason: BlockReason | null;
}

export interface SolveTargetResponse {
  map_slug: string;
  ability_id: string;
  target: Vec3;
  cached: boolean;
  solve_ms: number;
  valid_spot_count: number;
  total_spot_count: number;
  spots: SpotSolveSummary[];
}

export interface SolveSpotRequest {
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  target: Vec3;
  filters?: SolveFilters;
}

export interface SolveSpotResponse {
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  target: Vec3;
  cached: boolean;
  solve_ms: number;
  solutions: LineupSolution[];
  block_reason: BlockReason | null;
  block_detail: string | null;
}

export interface SimulateRequest {
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  yaw_deg: number;
  pitch_deg: number;
  charge_level: number;
  desired_bounces: number;
  throw_type: ThrowType;
  reference_target?: Vec3 | null;
}

export interface SimulateResponse {
  eye_position: Vec3;
  aim_dir: Vec3;
  hit_skybox: boolean;
  timed_out: boolean;
  landing_position: Vec3;
  flight_time: number;
  bounces_used: number;
  error_to_target_m: number | null;
  bounce_events: BounceEvent[];
  trajectory: Vec3[];
}

export interface CreateSavedLineupRequest {
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  target: Vec3;
  solution: LineupSolution;
  label?: string;
}

export interface SavedLineup {
  short_code: string;
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  target: Vec3;
  solution: LineupSolution;
  label: string;
  created_at: string;
}

export interface UpsertStandingSpotRequest {
  id?: string;
  map_slug: string;
  slug: string;
  label: string;
  zone: string;
  side: Side;
  position: Vec3;
  eye_height_stand?: number;
  eye_height_crouch?: number;
  supports_jump?: boolean;
  notes?: string;
  ref_image_url?: string | null;
  panorama_url?: string | null;
  panorama_yaw_offset_deg?: number;
}

export interface UpdateAbilityConfigRequest {
  config: AbilityPhysicsConfig;
  calibration_status?: CalibrationStatus;
  patch_version?: string;
}

export interface CalibrationSample {
  id: string;
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  charge_level: number;
  bounces: number;
  throw_type: ThrowType;
  yaw_deg: number;
  pitch_deg: number;
  actual_landing: Vec3;
  notes: string;
  created_at: string;
}

export interface CreateCalibrationSampleRequest {
  map_slug: string;
  ability_id: string;
  standing_spot_id: string;
  charge_level: number;
  bounces: number;
  throw_type: ThrowType;
  yaw_deg: number;
  pitch_deg: number;
  actual_landing: Vec3;
  notes?: string;
}

export interface CalibrationFitRequest {
  ability_id: string;
  apply: boolean;
}

export interface CalibrationFitResult {
  ability_id: string;
  sample_count: number;
  rmse_before_m: number;
  rmse_after_m: number;
  speed_scale: number;
  fitted_config: AbilityPhysicsConfig;
  applied: boolean;
}

export interface MapReloadResponse {
  reloaded_maps: string[];
  triangle_counts: Record<string, number>;
  plane_counts: Record<string, number>;
}
