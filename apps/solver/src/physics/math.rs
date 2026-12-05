use crate::models::Vec3;

#[inline]
pub fn add(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

#[inline]
pub fn sub(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
pub fn scale(a: Vec3, s: f64) -> Vec3 {
    [a[0] * s, a[1] * s, a[2] * s]
}

#[inline]
pub fn dot(a: Vec3, b: Vec3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
pub fn cross(a: Vec3, b: Vec3) -> Vec3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

#[inline]
pub fn len_sq(a: Vec3) -> f64 {
    dot(a, a)
}

#[inline]
pub fn len(a: Vec3) -> f64 {
    len_sq(a).sqrt()
}

#[inline]
pub fn dist(a: Vec3, b: Vec3) -> f64 {
    len(sub(a, b))
}

#[inline]
pub fn normalize(a: Vec3) -> Vec3 {
    let l = len(a);
    if l < 1e-12 {
        [0.0, 0.0, -1.0]
    } else {
        scale(a, 1.0 / l)
    }
}

/// Canonical right-handed Y-up angle convention shared with Three.js frontend:
///   yaw = 0°   -> (0, 0, -1) (North / -Z)
///   yaw = 90°  -> (+1, 0, 0) (East / +X)
///   pitch > 0° -> looking up (+Y)
#[inline]
pub fn dir_from_angles_rad(yaw: f64, pitch: f64) -> Vec3 {
    let cp = pitch.cos();
    [cp * yaw.sin(), pitch.sin(), -cp * yaw.cos()]
}

#[inline]
pub fn dir_from_angles_deg(yaw_deg: f64, pitch_deg: f64) -> Vec3 {
    dir_from_angles_rad(
        yaw_deg.to_radians(),
        pitch_deg.clamp(-89.5, 89.5).to_radians(),
    )
}

/// Returns `(yaw_deg in [0, 360), pitch_deg in [-89.5, 89.5])`.
#[allow(dead_code)]
#[inline]
pub fn angles_deg_from_dir(dir: Vec3) -> (f64, f64) {
    let d = normalize(dir);
    let pitch = d[1].clamp(-1.0, 1.0).asin().to_degrees().clamp(-89.5, 89.5);
    let mut yaw = d[0].atan2(-d[2]).to_degrees();
    if yaw < 0.0 {
        yaw += 360.0;
    }
    if yaw >= 360.0 {
        yaw -= 360.0;
    }
    (yaw, pitch)
}

/// Shortest signed angular delta in degrees within `[-180, 180]`.
#[inline]
pub fn angle_diff_deg(a: f64, b: f64) -> f64 {
    let mut d = (a - b) % 360.0;
    if d > 180.0 {
        d -= 360.0;
    }
    if d < -180.0 {
        d += 360.0;
    }
    d
}

/// Reflect a point across a plane passing through `plane_point` with unit normal `n`.
#[inline]
pub fn reflect_point_plane(p: Vec3, plane_point: Vec3, n: Vec3) -> Vec3 {
    let signed_d = dot(sub(p, plane_point), n);
    sub(p, scale(n, 2.0 * signed_d))
}

/// Reflect velocity `v` across outward unit normal `n` with normal restitution and tangential friction.
#[inline]
pub fn reflect_velocity(v: Vec3, n: Vec3, restitution: f64, friction: f64) -> Vec3 {
    let vn = dot(v, n);
    let v_normal = scale(n, vn);
    let v_tangent = sub(v, v_normal);
    add(
        scale(v_tangent, (1.0 - friction).clamp(0.0, 1.0)),
        scale(v_normal, -restitution.clamp(0.0, 1.0)),
    )
}

/// Closed-form zero-drag ballistic solver for `start -> target` given `speed` and positive `gravity`.
/// Returns up to 2 solutions `(yaw_rad, pitch_rad, flight_time, is_high_arc)`.
pub fn solve_ballistic_direct_exact(
    start: Vec3,
    target: Vec3,
    speed: f64,
    gravity: f64,
) -> Vec<(f64, f64, f64, bool)> {
    let dx = target[0] - start[0];
    let dy = target[1] - start[1];
    let dz = target[2] - start[2];
    let horiz = (dx * dx + dz * dz).sqrt();
    let yaw = dx.atan2(-dz);

    if horiz < 1e-4 {
        // Straight vertical shot
        if dy >= 0.0 {
            let max_h = speed * speed / (2.0 * gravity);
            if dy <= max_h {
                let disc = (speed * speed - 2.0 * gravity * dy).max(0.0).sqrt();
                let t1 = (speed - disc) / gravity;
                let t2 = (speed + disc) / gravity;
                return vec![
                    (0.0, 89.4_f64.to_radians(), t1.max(0.01), false),
                    (0.0, 89.4_f64.to_radians(), t2.max(0.01), true),
                ];
            }
            return vec![];
        } else {
            let t = ((-speed) + (speed * speed - 2.0 * gravity * dy).sqrt()) / gravity;
            return vec![(0.0, -89.4_f64.to_radians(), t.max(0.01), false)];
        }
    }

    let v2 = speed * speed;
    let v4 = v2 * v2;
    let disc = v4 - gravity * (gravity * horiz * horiz + 2.0 * dy * v2);
    if disc < 0.0 {
        return vec![];
    }

    let root = disc.sqrt();
    let denom = gravity * horiz;
    let tan_low = (v2 - root) / denom;
    let tan_high = (v2 + root) / denom;

    let mut out = Vec::with_capacity(2);
    for (tan_p, is_high) in [(tan_low, false), (tan_high, true)] {
        let pitch = tan_p.atan();
        if pitch.abs() > 89.4_f64.to_radians() {
            continue;
        }
        let cos_p = pitch.cos();
        if cos_p < 1e-4 {
            continue;
        }
        let t = horiz / (speed * cos_p);
        if t.is_finite() && t > 0.0 {
            out.push((yaw, pitch, t, is_high));
        }
    }
    if out.len() == 2 && (out[0].1 - out[1].1).abs() < 1e-4 {
        out.pop();
    }
    out
}

/// Theoretical max horizontal range for zero-drag projectile starting at `dy` below (`dy > 0`) or above target.
pub fn theoretical_max_range(speed: f64, gravity: f64, dy: f64, jump_vz: f64, run_vfwd: f64) -> f64 {
    let eff_speed = speed + run_vfwd.max(0.0) + jump_vz.max(0.0) * 0.72;
    let v2 = eff_speed * eff_speed;
    let term = v2 - 2.0 * gravity * dy;
    if term <= 0.0 {
        return 0.0;
    }
    (eff_speed * term.sqrt()) / gravity
}

#[inline]
pub fn round4(v: f64) -> f64 {
    (v * 10_000.0).round() / 10_000.0
}
