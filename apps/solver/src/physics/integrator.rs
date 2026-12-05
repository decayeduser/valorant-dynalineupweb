use crate::models::{AbilityPhysicsConfig, BounceEvent, PhysicsModel, ThrowType, Vec3};
use crate::physics::math;
use crate::physics::mesh::{MapCollision, SurfaceKind};

pub const FIXED_DT: f64 = 1.0 / 120.0;
const SURFACE_PUSH_EPS: f64 = 0.015;
const MAX_SUB_BOUNCES_PER_STEP: usize = 4;
const MAX_SIM_STEPS: usize = 4096;
const DROP_MAX_EXTRA_TIME: f64 = 4.5;
const DROP_TERMINAL_VY: f64 = -16.0;

#[derive(Debug, Clone)]
pub struct SimParams {
    pub eye_position: Vec3,
    pub yaw_deg: f64,
    pub pitch_deg: f64,
    pub charge_level: usize,
    pub desired_bounces: u8,
    pub throw_type: ThrowType,
    pub record_trajectory: bool,
}

#[allow(dead_code)]
#[derive(Debug, Clone)]
pub struct SimResult {
    pub eye_position: Vec3,
    pub aim_dir: Vec3,
    pub spawn_position: Vec3,
    pub landing_position: Vec3,
    pub landing_normal: Vec3,
    pub flight_time: f64,
    pub bounces_used: u8,
    pub hit_skybox: bool,
    pub timed_out: bool,
    pub dropped_by_fuse: bool,
    pub bounce_events: Vec<BounceEvent>,
    pub trajectory: Vec<Vec3>,
}

/// Computes the exact launch origin (preventing wall clipping near tight doorframes)
/// and initial velocity vector for the given ability configuration and throw modifier.
pub fn compute_launch_state(
    collision: &MapCollision,
    config: &AbilityPhysicsConfig,
    eye_position: Vec3,
    yaw_deg: f64,
    pitch_deg: f64,
    charge_level: usize,
    throw_type: ThrowType,
) -> (Vec3, Vec3, Vec3) {
    let aim_dir = math::dir_from_angles_deg(yaw_deg, pitch_deg);
    let idx = charge_level.min(config.charge_speeds.len().saturating_sub(1));
    let speed = config.charge_speeds[idx];

    let desired_offset = [
        aim_dir[0] * config.throw_offset_forward,
        aim_dir[1] * config.throw_offset_forward + config.throw_offset_up,
        aim_dir[2] * config.throw_offset_forward,
    ];
    let offset_len = math::len(desired_offset);
    let spawn_position = if offset_len > 1e-4 {
        let off_dir = math::scale(desired_offset, 1.0 / offset_len);
        if let Some(hit) = collision.cast_ray(eye_position, off_dir, offset_len) {
            math::add(eye_position, math::scale(off_dir, (hit.toi * 0.8).max(0.0)))
        } else {
            math::add(eye_position, desired_offset)
        }
    } else {
        eye_position
    };

    let mut vel = math::scale(aim_dir, speed);
    match throw_type {
        ThrowType::Jump => {
            vel[1] += config.jump_throw_vz;
        }
        ThrowType::Run => {
            let horiz_len = (aim_dir[0] * aim_dir[0] + aim_dir[2] * aim_dir[2]).sqrt();
            if horiz_len > 1e-4 {
                vel[0] += (aim_dir[0] / horiz_len) * config.run_throw_v_fwd;
                vel[2] += (aim_dir[2] / horiz_len) * config.run_throw_v_fwd;
            }
        }
        ThrowType::Standing | ThrowType::Crouch => {}
    }

    (aim_dir, spawn_position, vel)
}

/// Single-source-of-truth fixed-timestep continuous raycast projectile forward integrator.
pub fn simulate_projectile(
    collision: &MapCollision,
    model: PhysicsModel,
    config: &AbilityPhysicsConfig,
    params: &SimParams,
) -> SimResult {
    let (aim_dir, mut pos, mut vel) = compute_launch_state(
        collision,
        config,
        params.eye_position,
        params.yaw_deg,
        params.pitch_deg,
        params.charge_level,
        params.throw_type,
    );

    let max_bounces = params.desired_bounces.min(config.max_bounces);
    let max_total_time = match model {
        PhysicsModel::TimeCappedDrop => config.max_flight_time + DROP_MAX_EXTRA_TIME,
        _ => config.max_flight_time,
    };

    let mut t = 0.0_f64;
    let mut bounces_used = 0_u8;
    let mut hit_skybox = false;
    let mut landed = false;
    let mut dropped_by_fuse = false;
    let mut landing_normal = [0.0, 1.0, 0.0];
    let mut bounce_events = Vec::with_capacity(max_bounces as usize);

    let mut trajectory = if params.record_trajectory {
        let mut v = Vec::with_capacity(96);
        v.push(pos);
        v
    } else {
        Vec::new()
    };
    let mut last_recorded_t = 0.0_f64;
    let mut last_recorded_pos = pos;

    let drag = config.linear_drag.max(0.0);
    let g = config.gravity;
    let mut steps = 0usize;

    while t + 1e-6 < max_total_time && steps < MAX_SIM_STEPS && !landed && !hit_skybox {
        steps += 1;
        let t_before = t;
        let mut remaining_dt = FIXED_DT.min(max_total_time - t);

        // Phoenix Hot Hands / Fade Haunt & Seize fuse-triggered vertical drop
        if model == PhysicsModel::TimeCappedDrop
            && !dropped_by_fuse
            && t + remaining_dt >= config.max_flight_time
        {
            let before_drop = (config.max_flight_time - t).max(0.0);
            if before_drop > 1e-6 {
                let stepped = step_segment(
                    collision,
                    model,
                    config,
                    max_bounces,
                    false,
                    before_drop,
                    &mut t,
                    &mut pos,
                    &mut vel,
                    &mut bounces_used,
                    &mut bounce_events,
                    &mut trajectory,
                    params.record_trajectory,
                    &mut hit_skybox,
                    &mut landed,
                    &mut landing_normal,
                );
                if stepped {
                    break;
                }
            }
            dropped_by_fuse = true;
            vel[0] = 0.0;
            vel[2] = 0.0;
            vel[1] = vel[1].min(DROP_TERMINAL_VY);
            if params.record_trajectory {
                trajectory.push(pos);
                last_recorded_t = t;
                last_recorded_pos = pos;
            }
            remaining_dt = (FIXED_DT - before_drop).max(0.0);
            if remaining_dt <= 1e-7 {
                continue;
            }
        }

        if drag > 0.0 && !dropped_by_fuse {
            let decay = (-drag * remaining_dt).exp();
            vel[0] *= decay;
            vel[2] *= decay;
            vel[1] = vel[1] * decay - (g / drag) * (1.0 - decay);
        } else {
            vel[1] -= g * remaining_dt;
            if dropped_by_fuse {
                vel[1] = vel[1].max(-32.0);
            }
        }

        let _ = step_segment(
            collision,
            model,
            config,
            max_bounces,
            dropped_by_fuse,
            remaining_dt,
            &mut t,
            &mut pos,
            &mut vel,
            &mut bounces_used,
            &mut bounce_events,
            &mut trajectory,
            params.record_trajectory,
            &mut hit_skybox,
            &mut landed,
            &mut landing_normal,
        );

        if !landed && !hit_skybox && t <= t_before + 1e-9 {
            t = t_before + remaining_dt.max(1e-6);
        }

        if params.record_trajectory
            && !landed
            && !hit_skybox
            && (t - last_recorded_t >= 0.045 || math::dist(pos, last_recorded_pos) >= 0.75)
        {
            trajectory.push(pos);
            last_recorded_t = t;
            last_recorded_pos = pos;
        }
    }

    if params.record_trajectory {
        if trajectory
            .last()
            .map(|p| math::dist(*p, pos) > 1e-3)
            .unwrap_or(true)
        {
            trajectory.push(pos);
        }
    }

    SimResult {
        eye_position: params.eye_position,
        aim_dir,
        spawn_position: if params.record_trajectory {
            trajectory.first().copied().unwrap_or(params.eye_position)
        } else {
            params.eye_position
        },
        landing_position: pos,
        landing_normal,
        flight_time: t,
        bounces_used,
        hit_skybox,
        timed_out: !landed && !hit_skybox,
        dropped_by_fuse,
        bounce_events,
        trajectory,
    }
}

#[allow(clippy::too_many_arguments)]
fn step_segment(
    collision: &MapCollision,
    model: PhysicsModel,
    config: &AbilityPhysicsConfig,
    max_bounces: u8,
    dropped_by_fuse: bool,
    dt: f64,
    t: &mut f64,
    pos: &mut Vec3,
    vel: &mut Vec3,
    bounces_used: &mut u8,
    bounce_events: &mut Vec<BounceEvent>,
    trajectory: &mut Vec<Vec3>,
    record_trajectory: bool,
    hit_skybox: &mut bool,
    landed: &mut bool,
    landing_normal: &mut Vec3,
) -> bool {
    let mut rem_dt = dt;
    for _ in 0..MAX_SUB_BOUNCES_PER_STEP {
        if rem_dt <= 1e-8 {
            *t += rem_dt;
            break;
        }
        let disp = math::scale(*vel, rem_dt);
        let seg_len = math::len(disp);
        if seg_len < 1e-8 {
            *t += rem_dt;
            break;
        }
        let dir = math::scale(disp, 1.0 / seg_len);
        let cast_dist = seg_len + config.projectile_radius.min(0.04) * 0.25;

        if let Some(hit) = collision.cast_ray(*pos, dir, cast_dist) {
            let clamped_toi = hit.toi.min(seg_len);
            let frac = (clamped_toi / seg_len).clamp(0.0, 1.0);
            *t += rem_dt * frac;
            rem_dt *= 1.0 - frac;

            if hit.kind == SurfaceKind::Skybox {
                *pos = hit.point;
                *landing_normal = hit.normal;
                *hit_skybox = true;
                return true;
            }

            let should_detonate = if dropped_by_fuse {
                true
            } else {
                match model {
                    PhysicsModel::MultiChargeBounce => *bounces_used >= max_bounces,
                    PhysicsModel::ParabolicDetonate | PhysicsModel::TimeCappedDrop => {
                        hit.normal[1] >= config.floor_detonate_min_ny || *bounces_used >= max_bounces
                    }
                }
            };

            if should_detonate {
                *pos = hit.point;
                *landing_normal = hit.normal;
                *landed = true;
                return true;
            }

            // Specular wall/floor bounce
            *bounces_used += 1;
            let impact_point = hit.point;
            bounce_events.push(BounceEvent {
                position: impact_point,
                normal: hit.normal,
                time: *t,
            });
            if record_trajectory {
                trajectory.push(impact_point);
            }
            *pos = math::add(impact_point, math::scale(hit.normal, SURFACE_PUSH_EPS));
            *vel = math::reflect_velocity(*vel, hit.normal, config.restitution, config.bounce_friction);

            if math::len_sq(*vel) < 0.04 {
                *pos = impact_point;
                *landing_normal = hit.normal;
                *landed = true;
                return true;
            }
        } else {
            *pos = math::add(*pos, disp);
            *t += rem_dt;
            break;
        }
    }
    false
}
