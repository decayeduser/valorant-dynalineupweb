use rayon::prelude::*;
use std::time::{Duration, Instant};

use crate::models::{
    Ability, AbilityPhysicsConfig, ArcKind, BlockReason, CalibrationSample, ForgivenessTier,
    LineupSolution, PhysicsModel, SolveFilters, SpotSolveSummary, StandingSpot, ThrowType, Vec3,
};
use crate::physics::integrator::{simulate_projectile, SimParams};
use crate::physics::math;
use crate::physics::mesh::{BouncePlane, MapCollision};

const TOLERANCE_DIRECT_M: f64 = 0.24;
const TOLERANCE_ONE_BOUNCE_M: f64 = 0.28;
const TOLERANCE_TWO_BOUNCE_M: f64 = 0.34;
const PERTURB_DEG: f64 = 0.20;
const MAX_SOLUTIONS_PER_SPOT: usize = 12;

#[derive(Debug, Clone)]
pub struct SpotSolveOutcome {
    pub solutions: Vec<LineupSolution>,
    pub block_reason: Option<BlockReason>,
    pub block_detail: Option<String>,
}

/// Solves lineups from ALL matching predefined standing spots to a single target point in parallel.
pub fn solve_for_target(
    collision: &MapCollision,
    spots: &[StandingSpot],
    ability: &Ability,
    target: Vec3,
    filters: &SolveFilters,
    timeout: Duration,
) -> Vec<SpotSolveSummary> {
    let deadline = Instant::now() + timeout;
    let filtered: Vec<&StandingSpot> = spots
        .iter()
        .filter(|s| s.side.matches_filter(filters.side))
        .collect();

    // In target-first sweeps across every spot, cap expensive 2-bounce search unless explicitly enabled
    let mut sweep_filters = filters.clone();
    if !filters.include_two_bounce {
        if let Some(mb) = sweep_filters.max_bounces {
            sweep_filters.max_bounces = Some(mb.min(1));
        }
    }

    let mut summaries: Vec<SpotSolveSummary> = filtered
        .par_iter()
        .map(|spot| {
            let outcome =
                solve_for_spot_inner(collision, spot, ability, target, &sweep_filters, deadline, true);
            let min_bounces = outcome.solutions.iter().map(|s| s.bounces).min();
            let best_solution = outcome.solutions.first().cloned();
            SpotSolveSummary {
                standing_spot_id: spot.id.clone(),
                valid: !outcome.solutions.is_empty(),
                solution_count: outcome.solutions.len(),
                min_bounces,
                best_solution,
                block_reason: outcome.block_reason,
            }
        })
        .collect();

    summaries.sort_by(|a, b| {
        b.valid
            .cmp(&a.valid)
            .then_with(|| a.min_bounces.unwrap_or(99).cmp(&b.min_bounces.unwrap_or(99)))
            .then_with(|| {
                let fa = a.best_solution.as_ref().map(|s| s.forgiveness_score).unwrap_or(-1.0);
                let fb = b.best_solution.as_ref().map(|s| s.forgiveness_score).unwrap_or(-1.0);
                fb.total_cmp(&fa)
            })
    });
    summaries
}

/// Solves all valid trajectories from ONE standing spot to a clicked target point.
pub fn solve_for_spot(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    filters: &SolveFilters,
    deadline: Instant,
) -> SpotSolveOutcome {
    solve_for_spot_inner(collision, spot, ability, target, filters, deadline, false)
}

fn solve_for_spot_inner(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    filters: &SolveFilters,
    deadline: Instant,
    fast_sweep: bool,
) -> SpotSolveOutcome {
    if Instant::now() >= deadline {
        return SpotSolveOutcome {
            solutions: vec![],
            block_reason: Some(BlockReason::Timeout),
            block_detail: Some("Solver deadline reached before evaluating this standing spot.".into()),
        };
    }

    let cfg = &ability.config;
    let model = ability.physics_model;

    let mut max_bounces = cfg.max_bounces;
    if let Some(filter_mb) = filters.max_bounces {
        max_bounces = max_bounces.min(filter_mb);
    }
    if max_bounces >= 2 && !filters.include_two_bounce {
        max_bounces = 1;
    }

    let charge_indices: Vec<usize> = match &filters.charge_levels {
        Some(list) if !list.is_empty() => list
            .iter()
            .copied()
            .filter(|&c| c < cfg.charge_speeds.len())
            .collect(),
        _ => (0..cfg.charge_speeds.len()).collect(),
    };

    let mut throw_types = vec![ThrowType::Standing];
    if filters.allow_crouch {
        throw_types.push(ThrowType::Crouch);
    }
    if filters.allow_jump && spot.supports_jump {
        throw_types.push(ThrowType::Jump);
    }
    if filters.allow_run {
        throw_types.push(ThrowType::Run);
    }

    let mut raw_solutions: Vec<LineupSolution> = Vec::new();
    let mut saw_skybox = false;
    let mut saw_geometry = false;
    let mut saw_in_range = false;
    let mut saw_bounce_plane = false;
    let mut timed_out = false;

    for &throw_type in &throw_types {
        let eye = spot.eye_position(throw_type);
        let horiz_dist = ((target[0] - eye[0]).powi(2) + (target[2] - eye[2]).powi(2)).sqrt();
        let dy = target[1] - eye[1];
        let jvz = if throw_type == ThrowType::Jump { cfg.jump_throw_vz } else { 0.0 };
        let rvf = if throw_type == ThrowType::Run { cfg.run_throw_v_fwd } else { 0.0 };

        for &charge in &charge_indices {
            if Instant::now() >= deadline {
                timed_out = true;
                break;
            }
            let speed = cfg.charge_speeds[charge];
            let max_range = math::theoretical_max_range(speed, cfg.gravity, dy, jvz, rvf);
            let time_range = if model == PhysicsModel::TimeCappedDrop {
                (speed + rvf) * cfg.max_flight_time
            } else {
                f64::INFINITY
            };
            if horiz_dist > max_range.min(time_range) + 1.0 {
                continue;
            }
            saw_in_range = true;

            // ── 1. 0-Bounce Direct Solver ──────────────────────────────────
            solve_direct_candidates(
                collision,
                spot,
                ability,
                target,
                eye,
                charge,
                throw_type,
                &mut raw_solutions,
                &mut saw_skybox,
                &mut saw_geometry,
            );

            // ── 2. Time-Capped Drop Vertical Solver (Phoenix / Fade) ──────
            if model == PhysicsModel::TimeCappedDrop {
                solve_drop_candidates(
                    collision,
                    spot,
                    ability,
                    target,
                    eye,
                    charge,
                    throw_type,
                    &mut raw_solutions,
                    &mut saw_skybox,
                    &mut saw_geometry,
                );
            }

            // ── 3. 1-Bounce Plane-Reflection Solver ────────────────────────
            let skip_bounce_in_sweep = fast_sweep
                && (throw_type != ThrowType::Standing
                    || raw_solutions.iter().any(|s| s.bounces == 0));
            if max_bounces >= 1 && !skip_bounce_in_sweep && Instant::now() < deadline {
                let found_plane = solve_one_bounce_candidates(
                    collision,
                    spot,
                    ability,
                    target,
                    eye,
                    charge,
                    throw_type,
                    max_range.min(time_range),
                    deadline,
                    fast_sweep,
                    &mut raw_solutions,
                    &mut saw_skybox,
                    &mut saw_geometry,
                );
                if found_plane {
                    saw_bounce_plane = true;
                }
            }

            // ── 4. 2-Bounce Pruned Reflection Solver (Sova) ───────────────
            if max_bounces >= 2
                && model == PhysicsModel::MultiChargeBounce
                && matches!(throw_type, ThrowType::Standing | ThrowType::Crouch)
                && Instant::now() < deadline
            {
                solve_two_bounce_candidates(
                    collision,
                    spot,
                    ability,
                    target,
                    eye,
                    charge,
                    throw_type,
                    max_range,
                    deadline,
                    &mut raw_solutions,
                    &mut saw_skybox,
                    &mut saw_geometry,
                );
            }
        }
    }

    let solutions = deduplicate_and_rank(raw_solutions, MAX_SOLUTIONS_PER_SPOT);

    if solutions.is_empty() {
        let (reason, detail) = if timed_out && !saw_skybox && !saw_geometry {
            (
                BlockReason::Timeout,
                "Solver timed out before finding a clear trajectory; try disabling 2-bounce or picking a closer spot.".into(),
            )
        } else if !saw_in_range {
            (
                BlockReason::OutOfRange,
                "Target is beyond this ability's maximum ballistic range from this standing spot (try enabling Jump or Run throw).".into(),
            )
        } else if saw_skybox && !saw_geometry {
            (
                BlockReason::BlockedBySkybox,
                "High trajectories clipped the map's invisible skybox ceiling.".into(),
            )
        } else if saw_geometry {
            let extra = if saw_skybox {
                " Low arcs hit walls/roofs and high arcs hit the invisible skybox ceiling."
            } else {
                " Walls, doorways, or roof overhangs obstruct all candidate arcs from this spot."
            };
            (BlockReason::BlockedByGeometry, format!("No unobstructed trajectory found.{extra}"))
        } else if max_bounces >= 1 && !saw_bounce_plane {
            (
                BlockReason::NoValidBouncePlane,
                "No facing bounce wall lies within range of both the standing spot and target.".into(),
            )
        } else {
            (
                BlockReason::BlockedByGeometry,
                "No trajectory landed within tolerance from this standing spot.".into(),
            )
        };
        SpotSolveOutcome {
            solutions,
            block_reason: Some(reason),
            block_detail: Some(detail),
        }
    } else {
        SpotSolveOutcome {
            solutions,
            block_reason: None,
            block_detail: None,
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn solve_direct_candidates(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    eye: Vec3,
    charge: usize,
    throw_type: ThrowType,
    out: &mut Vec<LineupSolution>,
    saw_skybox: &mut bool,
    saw_geometry: &mut bool,
) {
    let cfg = &ability.config;
    let speed = cfg.charge_speeds[charge];
    let eff_speed = match throw_type {
        ThrowType::Run => speed + cfg.run_throw_v_fwd,
        ThrowType::Jump => speed + cfg.jump_throw_vz * 0.45,
        _ => speed,
    };

    let seeds = math::solve_ballistic_direct_exact(eye, target, eff_speed, cfg.gravity);
    for (yaw_rad, pitch_rad, _t_est, is_high) in seeds {
        let mut yaw0 = yaw_rad.to_degrees();
        if yaw0 < 0.0 {
            yaw0 += 360.0;
        }
        let mut pitch0 = pitch_rad.to_degrees();
        if throw_type == ThrowType::Jump {
            // Adjust initial pitch downward to compensate for upward jump velocity boost
            let vy_target = eff_speed * pitch_rad.sin() - cfg.jump_throw_vz;
            let vh_target = eff_speed * pitch_rad.cos();
            pitch0 = vy_target.atan2(vh_target.max(0.1)).to_degrees().clamp(-85.0, 88.5);
        }

        let seed_sim = simulate_projectile(
            collision,
            ability.physics_model,
            cfg,
            &SimParams {
                eye_position: eye,
                yaw_deg: yaw0,
                pitch_deg: pitch0,
                charge_level: charge,
                desired_bounces: 0,
                throw_type,
                record_trajectory: false,
            },
        );
        if seed_sim.hit_skybox && matches!(throw_type, ThrowType::Standing | ThrowType::Crouch) {
            *saw_skybox = true;
            continue;
        }

        let (best_yaw, best_pitch, sim) = refine_angles(
            collision,
            ability.physics_model,
            cfg,
            eye,
            target,
            yaw0,
            pitch0,
            charge,
            0,
            throw_type,
            0.0,
            if cfg.linear_drag > 0.0 || throw_type != ThrowType::Standing { 26 } else { 14 },
            if throw_type == ThrowType::Jump { 3.5 } else { 1.4 },
        );

        if sim.hit_skybox {
            *saw_skybox = true;
            continue;
        }
        let err = math::dist(sim.landing_position, target);
        if !sim.timed_out && sim.bounces_used == 0 && err <= TOLERANCE_DIRECT_M {
            let arc_kind = if is_high { ArcKind::High } else { ArcKind::Low };
            out.push(build_solution(
                collision,
                spot,
                ability,
                target,
                best_yaw,
                best_pitch,
                charge,
                0,
                throw_type,
                arc_kind,
            ));
        } else {
            *saw_geometry = true;
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn solve_drop_candidates(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    eye: Vec3,
    charge: usize,
    throw_type: ThrowType,
    out: &mut Vec<LineupSolution>,
    saw_skybox: &mut bool,
    saw_geometry: &mut bool,
) {
    let cfg = &ability.config;
    let speed = cfg.charge_speeds[charge];
    let run_boost = if throw_type == ThrowType::Run { cfg.run_throw_v_fwd } else { 0.0 };
    let dx = target[0] - eye[0];
    let dz = target[2] - eye[2];
    let horiz = (dx * dx + dz * dz).sqrt();
    let mut yaw0 = dx.atan2(-dz).to_degrees();
    if yaw0 < 0.0 {
        yaw0 += 360.0;
    }

    let req_vh = (horiz / cfg.max_flight_time) - run_boost;
    if req_vh <= 0.1 || req_vh >= speed {
        return;
    }
    let pitch_abs = (req_vh / speed).clamp(-1.0, 1.0).acos().to_degrees();

    for sign in [1.0_f64, -1.0_f64] {
        let pitch0 = (sign * pitch_abs).clamp(-85.0, 88.5);
        let (best_yaw, best_pitch, sim) = refine_angles(
            collision,
            ability.physics_model,
            cfg,
            eye,
            target,
            yaw0,
            pitch0,
            charge,
            0,
            throw_type,
            0.0,
            22,
            2.2,
        );
        if sim.hit_skybox {
            *saw_skybox = true;
            continue;
        }
        let err = math::dist(sim.landing_position, target);
        if sim.dropped_by_fuse && !sim.timed_out && sim.bounces_used == 0 && err <= TOLERANCE_DIRECT_M + 0.08 {
            out.push(build_solution(
                collision,
                spot,
                ability,
                target,
                best_yaw,
                best_pitch,
                charge,
                0,
                throw_type,
                ArcKind::Drop,
            ));
        } else if err > TOLERANCE_DIRECT_M + 0.08 {
            *saw_geometry = true;
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn solve_one_bounce_candidates(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    eye: Vec3,
    charge: usize,
    throw_type: ThrowType,
    max_range: f64,
    deadline: Instant,
    fast_sweep: bool,
    out: &mut Vec<LineupSolution>,
    saw_skybox: &mut bool,
    saw_geometry: &mut bool,
) -> bool {
    let cfg = &ability.config;
    let speed = cfg.charge_speeds[charge];
    let eff_speed = match throw_type {
        ThrowType::Run => speed + cfg.run_throw_v_fwd,
        _ => speed,
    };

    let mut any_plane = false;
    let restitution = cfg.restitution.max(0.2);
    let min_area = if fast_sweep { 2.4 } else { 0.45 };

    let mut candidates: Vec<(&BouncePlane, f64, f64)> = collision
        .bounce_planes
        .iter()
        .filter_map(|plane| {
            if plane.area < min_area {
                return None;
            }
            if ability.physics_model != PhysicsModel::MultiChargeBounce
                && plane.normal[1] >= cfg.floor_detonate_min_ny
            {
                return None;
            }
            let d_eye = plane.signed_distance(eye);
            let d_tgt = plane.signed_distance(target);
            if d_eye <= 0.12 || d_tgt <= 0.12 {
                return None;
            }
            let lb_dist = plane.min_dist_to_point(eye) + plane.min_dist_to_point(target);
            if lb_dist > max_range * 1.10 {
                return None;
            }
            Some((plane, d_tgt, lb_dist))
        })
        .collect();

    if !candidates.is_empty() {
        any_plane = true;
    }
    candidates.sort_by(|a, b| a.2.total_cmp(&b.2));
    if fast_sweep {
        candidates.truncate(26);
    } else {
        candidates.truncate(72);
    }

    let max_hits = if fast_sweep { 1 } else { 4 };
    let mut hits_found = 0usize;

    for (plane, d_tgt, _lb_dist) in candidates {
        if Instant::now() >= deadline || hits_found >= max_hits {
            break;
        }

        // Exact elastic mirror + inelastic restitution-scaled mirror seed
        let mirror_elastic = math::reflect_point_plane(target, plane.point, plane.normal);
        let mirror_seeds: Vec<Vec3> = if restitution < 0.88 && !fast_sweep {
            let scaled_d = d_tgt / restitution;
            let mirror_inelastic = math::sub(target, math::scale(plane.normal, d_tgt + scaled_d));
            vec![mirror_inelastic, mirror_elastic]
        } else if restitution < 0.88 {
            let scaled_d = d_tgt / restitution;
            vec![math::sub(target, math::scale(plane.normal, d_tgt + scaled_d))]
        } else {
            vec![mirror_elastic]
        };

        for mirrored_target in mirror_seeds {
            let seeds = math::solve_ballistic_direct_exact(eye, mirrored_target, eff_speed, cfg.gravity);
            for (yaw_rad, pitch_rad, _t_est, is_high) in seeds {
                if is_high && (fast_sweep || ability.physics_model != PhysicsModel::MultiChargeBounce) {
                    continue;
                }
                if !rough_parabola_crosses_plane(eye, yaw_rad, pitch_rad, eff_speed, cfg.gravity, plane, 2.5) {
                    continue;
                }

                let mut yaw0 = yaw_rad.to_degrees();
                if yaw0 < 0.0 {
                    yaw0 += 360.0;
                }
                let mut pitch0 = pitch_rad.to_degrees();
                if throw_type == ThrowType::Jump {
                    let vy = eff_speed * pitch_rad.sin() - cfg.jump_throw_vz;
                    let vh = eff_speed * pitch_rad.cos();
                    pitch0 = vy.atan2(vh.max(0.1)).to_degrees().clamp(-85.0, 88.5);
                }

                let (best_yaw, best_pitch, sim) = refine_angles(
                    collision,
                    ability.physics_model,
                    cfg,
                    eye,
                    target,
                    yaw0,
                    pitch0,
                    charge,
                    1,
                    throw_type,
                    6.0,
                    if fast_sweep { 15 } else { 24 },
                    if restitution < 0.88 { 3.2 } else { 1.8 },
                );

                if sim.hit_skybox {
                    *saw_skybox = true;
                    continue;
                }
                let err = math::dist(sim.landing_position, target);
                if !sim.timed_out && sim.bounces_used == 1 && err <= TOLERANCE_ONE_BOUNCE_M {
                    out.push(build_solution(
                        collision,
                        spot,
                        ability,
                        target,
                        best_yaw,
                        best_pitch,
                        charge,
                        1,
                        throw_type,
                        ArcKind::Bank,
                    ));
                    hits_found += 1;
                    break;
                } else {
                    *saw_geometry = true;
                }
            }
        }
    }

    any_plane
}

#[allow(clippy::too_many_arguments)]
fn solve_two_bounce_candidates(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    eye: Vec3,
    charge: usize,
    throw_type: ThrowType,
    max_range: f64,
    deadline: Instant,
    out: &mut Vec<LineupSolution>,
    saw_skybox: &mut bool,
    saw_geometry: &mut bool,
) {
    let cfg = &ability.config;
    let speed = cfg.charge_speeds[charge];
    let top_k = 18usize;

    let mut near_eye: Vec<(&BouncePlane, f64)> = collision
        .bounce_planes
        .iter()
        .filter(|p| p.area >= 1.5 && p.signed_distance(eye) > 0.15)
        .map(|p| (p, p.min_dist_to_point(eye)))
        .filter(|(_, d)| *d < max_range * 0.8)
        .collect();
    near_eye.sort_by(|a, b| a.1.total_cmp(&b.1));
    near_eye.truncate(top_k);

    let mut near_tgt: Vec<(&BouncePlane, f64)> = collision
        .bounce_planes
        .iter()
        .filter(|p| p.area >= 1.5 && p.signed_distance(target) > 0.15)
        .map(|p| (p, p.min_dist_to_point(target)))
        .filter(|(_, d)| *d < max_range * 0.8)
        .collect();
    near_tgt.sort_by(|a, b| a.1.total_cmp(&b.1));
    near_tgt.truncate(top_k);

    let mut found_two = 0usize;
    for &(p1, d1) in &near_eye {
        if Instant::now() >= deadline || found_two >= 4 {
            break;
        }
        for &(p2, d2) in &near_tgt {
            if Instant::now() >= deadline || found_two >= 4 {
                break;
            }
            if p1.id == p2.id {
                continue;
            }
            // Reject parallel same-facing planes that can't face each other
            if p1.signed_distance(p2.point) <= -0.1 && p2.signed_distance(p1.point) <= -0.1 {
                continue;
            }
            let d12 = p1.min_dist_to_point(p2.point);
            if d1 + d12 + d2 > max_range * 1.1 {
                continue;
            }

            let t_m2 = math::reflect_point_plane(target, p2.point, p2.normal);
            let t_m12 = math::reflect_point_plane(t_m2, p1.point, p1.normal);
            let seeds = math::solve_ballistic_direct_exact(eye, t_m12, speed, cfg.gravity);

            for (yaw_rad, pitch_rad, _t_est, is_high) in seeds {
                if is_high {
                    continue;
                }
                if !rough_parabola_crosses_plane(eye, yaw_rad, pitch_rad, speed, cfg.gravity, p1, 2.0) {
                    continue;
                }
                let mut yaw0 = yaw_rad.to_degrees();
                if yaw0 < 0.0 {
                    yaw0 += 360.0;
                }
                let pitch0 = pitch_rad.to_degrees();

                let (best_yaw, best_pitch, sim) = refine_angles(
                    collision,
                    ability.physics_model,
                    cfg,
                    eye,
                    target,
                    yaw0,
                    pitch0,
                    charge,
                    2,
                    throw_type,
                    8.0,
                    30,
                    2.0,
                );
                if sim.hit_skybox {
                    *saw_skybox = true;
                    continue;
                }
                let err = math::dist(sim.landing_position, target);
                if !sim.timed_out && sim.bounces_used == 2 && err <= TOLERANCE_TWO_BOUNCE_M {
                    out.push(build_solution(
                        collision,
                        spot,
                        ability,
                        target,
                        best_yaw,
                        best_pitch,
                        charge,
                        2,
                        throw_type,
                        ArcKind::Bank,
                    ));
                    found_two += 1;
                } else {
                    *saw_geometry = true;
                }
            }
        }
    }
}

/// Fast analytic check testing whether the unoccluded parabola passes through a bounce plane's padded 2D bounds.
fn rough_parabola_crosses_plane(
    start: Vec3,
    yaw_rad: f64,
    pitch_rad: f64,
    speed: f64,
    gravity: f64,
    plane: &BouncePlane,
    margin: f64,
) -> bool {
    let dir = math::dir_from_angles_rad(yaw_rad, pitch_rad);
    let vel = math::scale(dir, speed);
    // Solve (start + vel*t - 0.5*g*t^2*ey - plane.point) · n = 0
    let a = -0.5 * gravity * plane.normal[1];
    let b = math::dot(vel, plane.normal);
    let c = math::dot(math::sub(start, plane.point), plane.normal);

    let mut roots = Vec::with_capacity(2);
    if a.abs() < 1e-6 {
        if b.abs() > 1e-6 {
            let t = -c / b;
            if t > 0.02 && t < 12.0 {
                roots.push(t);
            }
        }
    } else {
        let disc = b * b - 4.0 * a * c;
        if disc >= 0.0 {
            let r = disc.sqrt();
            for t in [(-b - r) / (2.0 * a), (-b + r) / (2.0 * a)] {
                if t > 0.02 && t < 12.0 {
                    roots.push(t);
                }
            }
        }
    }

    for t in roots {
        let p = [
            start[0] + vel[0] * t,
            start[1] + vel[1] * t - 0.5 * gravity * t * t,
            start[2] + vel[2] * t,
        ];
        // Must cross from front to back
        let v_at_t = [vel[0], vel[1] - gravity * t, vel[2]];
        if math::dot(v_at_t, plane.normal) < 0.0 && plane.contains_projected(p, margin) {
            return true;
        }
    }
    false
}

/// Compact 2D Nelder-Mead optimizer over `(yaw_deg, pitch_deg)` using the real forward integrator.
#[allow(clippy::too_many_arguments)]
fn refine_angles(
    collision: &MapCollision,
    model: PhysicsModel,
    config: &AbilityPhysicsConfig,
    eye: Vec3,
    target: Vec3,
    yaw0: f64,
    pitch0: f64,
    charge_level: usize,
    desired_bounces: u8,
    throw_type: ThrowType,
    wrong_bounce_penalty: f64,
    max_iters: usize,
    initial_step_deg: f64,
) -> (f64, f64, crate::physics::integrator::SimResult) {
    let eval = |y: f64, p: f64| -> (f64, crate::physics::integrator::SimResult) {
        let clamped_p = p.clamp(-89.4, 89.4);
        let sim = simulate_projectile(
            collision,
            model,
            config,
            &SimParams {
                eye_position: eye,
                yaw_deg: y,
                pitch_deg: clamped_p,
                charge_level,
                desired_bounces,
                throw_type,
                record_trajectory: false,
            },
        );
        let mut cost = math::dist(sim.landing_position, target);
        if sim.hit_skybox {
            cost += 120.0;
        }
        if sim.timed_out {
            cost += 80.0;
        }
        if sim.bounces_used != desired_bounces {
            cost += wrong_bounce_penalty * (sim.bounces_used as f64 - desired_bounces as f64).abs();
        }
        (cost, sim)
    };

    let (c0, s0) = eval(yaw0, pitch0);
    if c0 <= 0.04 {
        return (normalize_yaw(yaw0), pitch0.clamp(-89.4, 89.4), s0);
    }

    let mut simplex = [
        (yaw0, pitch0, c0, s0),
        {
            let (c, s) = eval(yaw0 + initial_step_deg, pitch0);
            (yaw0 + initial_step_deg, pitch0, c, s)
        },
        {
            let (c, s) = eval(yaw0, (pitch0 + initial_step_deg).clamp(-89.4, 89.4));
            (yaw0, (pitch0 + initial_step_deg).clamp(-89.4, 89.4), c, s)
        },
    ];

    for _ in 0..max_iters {
        simplex.sort_by(|a, b| a.2.total_cmp(&b.2));
        if simplex[0].2 <= 0.035 {
            break;
        }
        let spread = (simplex[0].0 - simplex[2].0).abs() + (simplex[0].1 - simplex[2].1).abs();
        if spread < 1e-4 {
            break;
        }

        let cy = 0.5 * (simplex[0].0 + simplex[1].0);
        let cp = 0.5 * (simplex[0].1 + simplex[1].1);

        // Reflection
        let ry = cy + (cy - simplex[2].0);
        let rp = (cp + (cp - simplex[2].1)).clamp(-89.4, 89.4);
        let (rc, rs) = eval(ry, rp);

        if rc < simplex[0].2 {
            // Expansion
            let ey = cy + 2.0 * (ry - cy);
            let ep = (cp + 2.0 * (rp - cp)).clamp(-89.4, 89.4);
            let (ec, es) = eval(ey, ep);
            if ec < rc {
                simplex[2] = (ey, ep, ec, es);
            } else {
                simplex[2] = (ry, rp, rc, rs);
            }
        } else if rc < simplex[1].2 {
            simplex[2] = (ry, rp, rc, rs);
        } else {
            // Contraction
            let (ky, kp) = if rc < simplex[2].2 {
                (cy + 0.5 * (ry - cy), (cp + 0.5 * (rp - cp)).clamp(-89.4, 89.4))
            } else {
                (
                    cy + 0.5 * (simplex[2].0 - cy),
                    (cp + 0.5 * (simplex[2].1 - cp)).clamp(-89.4, 89.4),
                )
            };
            let (kc, ks) = eval(ky, kp);
            if kc < simplex[2].2.min(rc) {
                simplex[2] = (ky, kp, kc, ks);
            } else {
                // Shrink toward best vertex
                let by = simplex[0].0;
                let bp = simplex[0].1;
                for i in 1..=2 {
                    let ny = by + 0.5 * (simplex[i].0 - by);
                    let np = (bp + 0.5 * (simplex[i].1 - bp)).clamp(-89.4, 89.4);
                    let (nc, ns) = eval(ny, np);
                    simplex[i] = (ny, np, nc, ns);
                }
            }
        }
    }

    simplex.sort_by(|a, b| a.2.total_cmp(&b.2));
    let best = simplex.into_iter().next().unwrap();
    (normalize_yaw(best.0), best.1.clamp(-89.4, 89.4), best.3)
}

#[allow(clippy::too_many_arguments)]
fn build_solution(
    collision: &MapCollision,
    spot: &StandingSpot,
    ability: &Ability,
    target: Vec3,
    yaw_deg: f64,
    pitch_deg: f64,
    charge_level: usize,
    bounces: u8,
    throw_type: ThrowType,
    arc_kind: ArcKind,
) -> LineupSolution {
    let eye = spot.eye_position(throw_type);
    let sim = simulate_projectile(
        collision,
        ability.physics_model,
        &ability.config,
        &SimParams {
            eye_position: eye,
            yaw_deg,
            pitch_deg,
            charge_level,
            desired_bounces: bounces,
            throw_type,
            record_trajectory: true,
        },
    );

    let (forgiveness_score, max_drift_m, forgiveness_tier) = evaluate_forgiveness(
        collision,
        ability,
        eye,
        target,
        yaw_deg,
        pitch_deg,
        charge_level,
        bounces,
        throw_type,
    );

    let err = math::dist(sim.landing_position, target);
    let dist_m = math::dist(spot.position, target);
    let yaw_r = math::round4(normalize_yaw(yaw_deg));
    let pitch_r = math::round4(pitch_deg);
    let id = format!(
        "{}-c{}-b{}-{}-{:.0}-{:.0}",
        spot.slug,
        charge_level,
        bounces,
        throw_type.as_str(),
        yaw_r * 10.0,
        (pitch_r + 90.0) * 10.0
    );

    LineupSolution {
        id,
        standing_spot_id: spot.id.clone(),
        standing_spot_label: spot.label.clone(),
        eye_position: eye,
        yaw_deg: yaw_r,
        pitch_deg: pitch_r,
        aim_dir: sim.aim_dir,
        charge_level,
        charge_bars: ability.config.charge_speeds.len().saturating_sub(1),
        bounces: sim.bounces_used,
        throw_type,
        arc_kind,
        flight_time: (sim.flight_time * 1000.0).round() / 1000.0,
        distance_m: (dist_m * 100.0).round() / 100.0,
        landing_position: sim.landing_position,
        error_m: (err * 1000.0).round() / 1000.0,
        forgiveness_score: (forgiveness_score * 100.0).round() / 100.0,
        max_drift_m: (max_drift_m * 100.0).round() / 100.0,
        forgiveness_tier,
        bounce_events: sim.bounce_events,
        trajectory: sim.trajectory,
    }
}

/// Perturbs aim by ±0.20° across 8 compass points to flag unforgiving pixel-tight obstacle grazes.
#[allow(clippy::too_many_arguments)]
fn evaluate_forgiveness(
    collision: &MapCollision,
    ability: &Ability,
    eye: Vec3,
    target: Vec3,
    yaw_deg: f64,
    pitch_deg: f64,
    charge_level: usize,
    bounces: u8,
    throw_type: ThrowType,
) -> (f64, f64, ForgivenessTier) {
    let diag = PERTURB_DEG * std::f64::consts::FRAC_1_SQRT_2;
    let offsets = [
        (PERTURB_DEG, 0.0),
        (-PERTURB_DEG, 0.0),
        (0.0, PERTURB_DEG),
        (0.0, -PERTURB_DEG),
        (diag, diag),
        (diag, -diag),
        (-diag, diag),
        (-diag, -diag),
    ];

    let mut passed = 0usize;
    let mut max_drift = 0.0_f64;
    let mut sum_drift = 0.0_f64;

    for (dy, dp) in offsets {
        let s = simulate_projectile(
            collision,
            ability.physics_model,
            &ability.config,
            &SimParams {
                eye_position: eye,
                yaw_deg: yaw_deg + dy,
                pitch_deg: (pitch_deg + dp).clamp(-89.4, 89.4),
                charge_level,
                desired_bounces: bounces,
                throw_type,
                record_trajectory: false,
            },
        );
        let drift = if s.hit_skybox || s.timed_out {
            15.0
        } else {
            math::dist(s.landing_position, target)
        };
        max_drift = max_drift.max(drift);
        sum_drift += drift.min(10.0);
        if !s.hit_skybox && !s.timed_out && drift <= 1.35 {
            passed += 1;
        }
    }

    let pass_rate = passed as f64 / offsets.len() as f64;
    let avg_drift = sum_drift / offsets.len() as f64;
    let score = (pass_rate * 0.65 + (1.0 - (avg_drift / 2.6).min(1.0)) * 0.35).clamp(0.0, 1.0);
    let tier = if passed >= 7 && max_drift <= 1.4 {
        ForgivenessTier::Forgiving
    } else if passed >= 4 && max_drift <= 3.5 {
        ForgivenessTier::Medium
    } else {
        ForgivenessTier::Tight
    };
    (score, max_drift, tier)
}

fn deduplicate_and_rank(mut solutions: Vec<LineupSolution>, limit: usize) -> Vec<LineupSolution> {
    solutions.sort_by(|a, b| {
        a.bounces
            .cmp(&b.bounces)
            .then_with(|| a.throw_type.simplicity_rank().cmp(&b.throw_type.simplicity_rank()))
            .then_with(|| b.forgiveness_score.total_cmp(&a.forgiveness_score))
            .then_with(|| a.flight_time.total_cmp(&b.flight_time))
            .then_with(|| a.error_m.total_cmp(&b.error_m))
    });

    let mut unique: Vec<LineupSolution> = Vec::with_capacity(limit);
    for cand in solutions {
        let is_dup = unique.iter().any(|u| {
            u.standing_spot_id == cand.standing_spot_id
                && u.charge_level == cand.charge_level
                && u.bounces == cand.bounces
                && u.throw_type == cand.throw_type
                && math::angle_diff_deg(u.yaw_deg, cand.yaw_deg).abs() < 1.1
                && (u.pitch_deg - cand.pitch_deg).abs() < 1.1
        });
        if !is_dup {
            unique.push(cand);
            if unique.len() >= limit {
                break;
            }
        }
    }
    unique
}

#[inline]
fn normalize_yaw(yaw_deg: f64) -> f64 {
    let mut y = yaw_deg % 360.0;
    if y < 0.0 {
        y += 360.0;
    }
    y
}

/// Multi-scale coordinate-descent fitter tuning `(speed_scale, gravity, linear_drag)`
/// against recorded real in-game calibration throws to minimize landing RMSE (meters).
pub fn fit_calibration_config<F>(
    ability: &Ability,
    samples: &[(CalibrationSample, StandingSpot)],
    get_collision: F,
) -> (f64, f64, f64, AbilityPhysicsConfig)
where
    F: Fn(&str) -> Option<std::sync::Arc<MapCollision>>,
{
    let base = &ability.config;
    let rmse_for = |speed_scale: f64, gravity: f64, drag: f64| -> f64 {
        let mut cfg = base.clone();
        for s in &mut cfg.charge_speeds {
            *s *= speed_scale;
        }
        cfg.gravity = gravity;
        cfg.linear_drag = drag;

        let mut sum_sq = 0.0;
        let mut count = 0usize;
        for (sample, spot) in samples {
            let Some(col) = get_collision(&sample.map_slug) else {
                continue;
            };
            let eye = spot.eye_position(sample.throw_type);
            let sim = simulate_projectile(
                &col,
                ability.physics_model,
                &cfg,
                &SimParams {
                    eye_position: eye,
                    yaw_deg: sample.yaw_deg,
                    pitch_deg: sample.pitch_deg,
                    charge_level: sample.charge_level,
                    desired_bounces: sample.bounces,
                    throw_type: sample.throw_type,
                    record_trajectory: false,
                },
            );
            let d = math::dist(sim.landing_position, sample.actual_landing);
            sum_sq += d * d;
            count += 1;
        }
        if count == 0 {
            0.0
        } else {
            (sum_sq / count as f64).sqrt()
        }
    };

    let rmse_before = rmse_for(1.0, base.gravity, base.linear_drag);
    let mut best_scale = 1.0_f64;
    let mut best_g = base.gravity;
    let mut best_drag = base.linear_drag;
    let mut best_rmse = rmse_before;

    let mut step_s = 0.08_f64;
    let mut step_g = 1.2_f64;
    let mut step_d = 0.04_f64;

    for _round in 0..8 {
        let mut improved = true;
        while improved {
            improved = false;
            for delta in [-step_s, step_s] {
                let ns = (best_scale + delta).clamp(0.60, 1.50);
                let r = rmse_for(ns, best_g, best_drag);
                if r + 1e-4 < best_rmse {
                    best_rmse = r;
                    best_scale = ns;
                    improved = true;
                }
            }
            for delta in [-step_g, step_g] {
                let ng = (best_g + delta).clamp(4.0, 40.0);
                let r = rmse_for(best_scale, ng, best_drag);
                if r + 1e-4 < best_rmse {
                    best_rmse = r;
                    best_g = ng;
                    improved = true;
                }
            }
            for delta in [-step_d, step_d] {
                let nd = (best_drag + delta).clamp(0.0, 0.8);
                let r = rmse_for(best_scale, best_g, nd);
                if r + 1e-4 < best_rmse {
                    best_rmse = r;
                    best_drag = nd;
                    improved = true;
                }
            }
        }
        step_s *= 0.5;
        step_g *= 0.5;
        step_d *= 0.5;
    }

    let mut fitted = base.clone();
    for s in &mut fitted.charge_speeds {
        *s = math::round4(*s * best_scale);
    }
    fitted.gravity = math::round4(best_g);
    fitted.linear_drag = math::round4(best_drag);

    (
        math::round4(rmse_before),
        math::round4(best_rmse),
        math::round4(best_scale),
        fitted,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{CalibrationStatus, Side};
    use crate::physics::mesh::SurfaceKind;

    fn add_quad(
        tris: &mut Vec<([Vec3; 3], SurfaceKind)>,
        v0: Vec3,
        v1: Vec3,
        v2: Vec3,
        v3: Vec3,
        kind: SurfaceKind,
    ) {
        tris.push(([v0, v1, v2], kind));
        tris.push(([v0, v2, v3], kind));
    }

    fn make_arena_with_wall_and_skybox(skybox_y: f64) -> MapCollision {
        let mut tris = Vec::new();
        // Flat floor y = 0, x in [-30, 30], z in [-30, 30], normal +Y
        add_quad(
            &mut tris,
            [-30.0, 0.0, 30.0],
            [30.0, 0.0, 30.0],
            [30.0, 0.0, -30.0],
            [-30.0, 0.0, -30.0],
            SurfaceKind::PlayableFloor,
        );
        // Tall North wall at z = -10 facing +Z (south)
        add_quad(
            &mut tris,
            [-15.0, 0.0, -10.0],
            [15.0, 0.0, -10.0],
            [15.0, 12.0, -10.0],
            [-15.0, 12.0, -10.0],
            SurfaceKind::Solid,
        );
        // Tall East wall at x = 10 facing -X (west) for 2-bounce corner bank
        add_quad(
            &mut tris,
            [10.0, 0.0, -12.0],
            [10.0, 0.0, 12.0],
            [10.0, 12.0, 12.0],
            [10.0, 12.0, -12.0],
            SurfaceKind::Solid,
        );
        // Divider wall blocking direct sight from (-6, 0, 6) to (6, 0, 6)
        add_quad(
            &mut tris,
            [0.0, 0.0, 2.0],
            [0.0, 0.0, 12.0],
            [0.0, 8.0, 12.0],
            [0.0, 8.0, 2.0],
            SurfaceKind::Solid,
        );
        // Skybox ceiling facing -Y
        add_quad(
            &mut tris,
            [-30.0, skybox_y, -30.0],
            [30.0, skybox_y, -30.0],
            [30.0, skybox_y, 30.0],
            [-30.0, skybox_y, 30.0],
            SurfaceKind::Skybox,
        );
        MapCollision::from_triangles("test-arena", tris, 0).expect("valid arena mesh")
    }

    fn sova_recon() -> Ability {
        Ability {
            id: "sova-recon-bolt".into(),
            agent_slug: "sova".into(),
            slug: "recon-bolt".into(),
            name: "Recon Bolt".into(),
            slot: "E".into(),
            tier: 2,
            description: String::new(),
            icon_url: None,
            physics_model: PhysicsModel::MultiChargeBounce,
            calibration_status: CalibrationStatus::Estimated,
            patch_version: "9.10".into(),
            config: AbilityPhysicsConfig {
                charge_speeds: [16.0, 24.0, 32.0].into(),
                gravity: 14.0,
                linear_drag: 0.0,
                max_bounces: 2,
                restitution: 0.98,
                bounce_friction: 0.0,
                floor_detonate_min_ny: 1.1,
                projectile_radius: 0.03,
                max_flight_time: 10.0,
                throw_offset_forward: 0.0,
                throw_offset_up: 0.0,
                jump_throw_vz: 4.2,
                run_throw_v_fwd: 2.4,
                effect_radius: 6.0,
                color_hex: "#38bdf8".into(),
            },
        }
    }

    fn viper_molly() -> Ability {
        Ability {
            id: "viper-snake-bite".into(),
            agent_slug: "viper".into(),
            slug: "snake-bite".into(),
            name: "Snake Bite".into(),
            slot: "C".into(),
            tier: 1,
            description: String::new(),
            icon_url: None,
            physics_model: PhysicsModel::ParabolicDetonate,
            calibration_status: CalibrationStatus::Estimated,
            patch_version: "9.10".into(),
            config: AbilityPhysicsConfig {
                charge_speeds: [24.0].into(),
                gravity: 14.0,
                linear_drag: 0.0,
                max_bounces: 1,
                restitution: 0.6,
                bounce_friction: 0.1,
                floor_detonate_min_ny: 0.65,
                projectile_radius: 0.06,
                max_flight_time: 10.0,
                throw_offset_forward: 0.3,
                throw_offset_up: 0.0,
                jump_throw_vz: 4.5,
                run_throw_v_fwd: 2.5,
                effect_radius: 4.5,
                color_hex: "#22c55e".into(),
            },
        }
    }

    fn phoenix_molly() -> Ability {
        Ability {
            id: "phoenix-hot-hands".into(),
            agent_slug: "phoenix".into(),
            slug: "hot-hands".into(),
            name: "Hot Hands".into(),
            slot: "E".into(),
            tier: 3,
            description: String::new(),
            icon_url: None,
            physics_model: PhysicsModel::TimeCappedDrop,
            calibration_status: CalibrationStatus::Estimated,
            patch_version: "9.10".into(),
            config: AbilityPhysicsConfig {
                charge_speeds: [22.0].into(),
                gravity: 12.0,
                linear_drag: 0.0,
                max_bounces: 0,
                restitution: 0.5,
                bounce_friction: 0.1,
                floor_detonate_min_ny: 0.65,
                projectile_radius: 0.06,
                max_flight_time: 1.4,
                throw_offset_forward: 0.2,
                throw_offset_up: 0.0,
                jump_throw_vz: 4.0,
                run_throw_v_fwd: 2.0,
                effect_radius: 4.0,
                color_hex: "#fb7185".into(),
            },
        }
    }

    fn make_spot(pos: Vec3) -> StandingSpot {
        StandingSpot {
            id: "spot-1".into(),
            map_slug: "test-arena".into(),
            slug: "spot-1".into(),
            label: "Spot 1".into(),
            zone: "Test".into(),
            side: Side::Attack,
            position: pos,
            eye_height_stand: 1.5,
            eye_height_crouch: 1.0,
            supports_jump: true,
            notes: String::new(),
            ref_image_url: None,
            panorama_url: None,
            panorama_yaw_offset_deg: 0.0,
        }
    }

    #[test]
    fn angle_round_trip_matches_threejs_convention() {
        let north = math::dir_from_angles_deg(0.0, 0.0);
        assert!((north[2] + 1.0).abs() < 1e-9);
        let east = math::dir_from_angles_deg(90.0, 0.0);
        assert!((east[0] - 1.0).abs() < 1e-9);
        let (y, p) = math::angles_deg_from_dir(math::dir_from_angles_deg(217.3, 34.8));
        assert!((y - 217.3).abs() < 1e-6);
        assert!((p - 34.8).abs() < 1e-6);
    }

    #[test]
    fn solves_direct_viper_molly_within_tolerance() {
        let col = make_arena_with_wall_and_skybox(30.0);
        let spot = make_spot([-12.0, 0.0, 0.0]);
        let target = [4.0, 0.0, -4.0];
        let ability = viper_molly();
        let outcome = solve_for_spot(
            &col,
            &spot,
            &ability,
            target,
            &SolveFilters {
                max_bounces: Some(0),
                ..Default::default()
            },
            Instant::now() + Duration::from_secs(2),
        );
        assert!(!outcome.solutions.is_empty(), "expected direct molly solutions");
        assert!(outcome.solutions[0].error_m <= 0.15, "err={}", outcome.solutions[0].error_m);
        assert_eq!(outcome.solutions[0].bounces, 0);
    }

    #[test]
    fn solves_one_bounce_sova_around_divider_wall() {
        let col = make_arena_with_wall_and_skybox(9.0);
        // Divider wall spans z=2..12 at x=0, height 8m; skybox at 9m blocks going over!
        let spot = make_spot([-5.0, 0.0, 6.0]);
        let target = [5.0, 0.0, 6.0];
        let ability = sova_recon();
        let outcome = solve_for_spot(
            &col,
            &spot,
            &ability,
            target,
            &SolveFilters {
                max_bounces: Some(1),
                allow_jump: false,
                ..Default::default()
            },
            Instant::now() + Duration::from_secs(2),
        );
        let bank = outcome.solutions.iter().find(|s| s.bounces == 1);
        assert!(bank.is_some(), "expected 1-bounce bank off north wall z=-10");
        assert!(bank.unwrap().error_m <= 0.20);
    }

    #[test]
    fn skybox_blocks_impossible_high_arc() {
        let col = make_arena_with_wall_and_skybox(2.4);
        // Unobstructed corridor west of x=10 wall and north of z=2..12 divider
        let spot = make_spot([-22.0, 0.0, -5.0]);
        let target = [6.0, 0.0, -5.0];
        let ability = viper_molly();
        let outcome = solve_for_spot(
            &col,
            &spot,
            &ability,
            target,
            &SolveFilters {
                max_bounces: Some(0),
                allow_jump: false,
                ..Default::default()
            },
            Instant::now() + Duration::from_secs(2),
        );
        assert!(outcome.solutions.is_empty());
        assert_eq!(outcome.block_reason, Some(BlockReason::BlockedBySkybox));
    }

    #[test]
    fn solves_phoenix_time_capped_vertical_drop() {
        let col = make_arena_with_wall_and_skybox(28.0);
        let spot = make_spot([-5.0, 0.0, 6.0]);
        let target = [5.0, 0.0, 6.0]; // across 8m tall divider wall!
        let ability = phoenix_molly();
        let outcome = solve_for_spot(
            &col,
            &spot,
            &ability,
            target,
            &SolveFilters {
                max_bounces: Some(0),
                allow_jump: false,
                ..Default::default()
            },
            Instant::now() + Duration::from_secs(2),
        );
        let drop_sol = outcome.solutions.iter().find(|s| s.arc_kind == ArcKind::Drop);
        assert!(drop_sol.is_some(), "expected Phoenix vertical fuse-drop over 8m wall");
        assert!(drop_sol.unwrap().error_m <= 0.25);
    }

    #[test]
    fn solves_two_bounce_sova_corner_shot() {
        let col = make_arena_with_wall_and_skybox(30.0);
        let spot = make_spot([-6.0, 0.0, 2.0]);
        let target = [2.0, 0.0, 5.0];
        let ability = sova_recon();
        let outcome = solve_for_spot(
            &col,
            &spot,
            &ability,
            target,
            &SolveFilters {
                max_bounces: Some(2),
                include_two_bounce: true,
                allow_jump: false,
                charge_levels: Some(vec![2]),
                ..Default::default()
            },
            Instant::now() + Duration::from_secs(3),
        );
        let two = outcome.solutions.iter().find(|s| s.bounces == 2);
        assert!(two.is_some(), "expected 2-bounce north+east wall bank shot");
        assert!(two.unwrap().error_m <= 0.30);
    }

    #[test]
    fn calibration_fitter_recovers_perturbed_gravity_and_speed() {
        let col = std::sync::Arc::new(make_arena_with_wall_and_skybox(40.0));
        // Open unobstructed floor shooting west (-X, yaw ~ 270°) from (8, 0, -4)
        let spot = make_spot([8.0, 0.0, -4.0]);
        let mut true_ability = viper_molly();
        true_ability.config.charge_speeds = vec![21.0];
        true_ability.config.gravity = 16.5;

        let mut samples = Vec::new();
        for (yaw, pitch) in [(270.0, 18.0), (266.0, 32.0), (274.0, 52.0), (268.0, 62.0)] {
            let sim = simulate_projectile(
                &col,
                true_ability.physics_model,
                &true_ability.config,
                &SimParams {
                    eye_position: spot.eye_position(ThrowType::Standing),
                    yaw_deg: yaw,
                    pitch_deg: pitch,
                    charge_level: 0,
                    desired_bounces: 0,
                    throw_type: ThrowType::Standing,
                    record_trajectory: false,
                },
            );
            assert!(!sim.timed_out && !sim.hit_skybox, "sample must land inside arena floor");
            samples.push((
                CalibrationSample {
                    id: format!("s-{yaw}-{pitch}"),
                    map_slug: "test-arena".into(),
                    ability_id: true_ability.id.clone(),
                    standing_spot_id: spot.id.clone(),
                    charge_level: 0,
                    bounces: 0,
                    throw_type: ThrowType::Standing,
                    yaw_deg: yaw,
                    pitch_deg: pitch,
                    actual_landing: sim.landing_position,
                    notes: String::new(),
                    created_at: String::new(),
                },
                spot.clone(),
            ));
        }

        let estimated = viper_molly(); // 24.0 m/s, 14.0 g
        let (before, after, _scale, _fitted) =
            fit_calibration_config(&estimated, &samples, |_| Some(col.clone()));
        assert!(
            after < before * 0.15 && after < 0.35,
            "expected tight RMSE recovery: before={before}, after={after}"
        );
    }

    #[test]
    fn bounced_projectile_hitting_max_flight_time_never_hangs() {
        let col = make_arena_with_wall_and_skybox(500.0);
        let mut ab = sova_recon();
        ab.config.max_flight_time = 2.0 + 3e-9; // deliberately misaligned with 1/120 s step
        ab.config.charge_speeds = vec![80.0];
        let sim = simulate_projectile(
            &col,
            ab.physics_model,
            &ab.config,
            &SimParams {
                eye_position: [0.0, 1.5, -9.2],
                yaw_deg: 0.0,
                pitch_deg: 78.0,
                charge_level: 0,
                desired_bounces: 1,
                throw_type: ThrowType::Standing,
                record_trajectory: false,
            },
        );
        assert!(sim.timed_out && !sim.hit_skybox);
        assert!(sim.bounces_used == 1);
    }
}
