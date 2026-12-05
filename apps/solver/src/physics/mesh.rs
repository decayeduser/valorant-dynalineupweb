use anyhow::{anyhow, Context, Result};
use parry3d::math::{Point, Real, Vector};
use parry3d::na::Matrix4;
use parry3d::query::{Ray, RayCast};
use parry3d::shape::{FeatureId, TriMesh};
use std::collections::HashMap;
use std::path::Path;

use crate::models::Vec3;
use crate::physics::math;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SurfaceKind {
    Solid,
    PlayableFloor,
    Skybox,
    Ignore,
}

impl SurfaceKind {
    pub fn from_name(name: &str) -> Option<Self> {
        let upper = name.to_ascii_uppercase();
        if upper.starts_with("COL_SKYBOX") || upper.contains("SKYBOX") {
            Some(SurfaceKind::Skybox)
        } else if upper.starts_with("COL_IGNORE") || upper.starts_with("COL_PENETRABLE") {
            Some(SurfaceKind::Ignore)
        } else if upper.starts_with("COL_PLAYABLE") {
            Some(SurfaceKind::PlayableFloor)
        } else if upper.starts_with("COL_SOLID") {
            Some(SurfaceKind::Solid)
        } else {
            None
        }
    }
}

/// Merged coplanar solid surface patch used to seed 1- and 2-bounce reflection paths quickly.
#[derive(Debug, Clone)]
pub struct BouncePlane {
    pub id: usize,
    pub normal: Vec3,
    pub point: Vec3,
    pub u_axis: Vec3,
    pub v_axis: Vec3,
    pub u_min: f64,
    pub u_max: f64,
    pub v_min: f64,
    pub v_max: f64,
    pub area: f64,
    pub aabb_min: Vec3,
    pub aabb_max: Vec3,
}

impl BouncePlane {
    #[inline]
    pub fn signed_distance(&self, p: Vec3) -> f64 {
        math::dot(math::sub(p, self.point), self.normal)
    }

    #[inline]
    pub fn contains_projected(&self, p: Vec3, margin: f64) -> bool {
        let rel = math::sub(p, self.point);
        let u = math::dot(rel, self.u_axis);
        let v = math::dot(rel, self.v_axis);
        u >= self.u_min - margin
            && u <= self.u_max + margin
            && v >= self.v_min - margin
            && v <= self.v_max + margin
    }

    #[inline]
    pub fn min_dist_to_point(&self, p: Vec3) -> f64 {
        let cx = p[0].clamp(self.aabb_min[0], self.aabb_max[0]);
        let cy = p[1].clamp(self.aabb_min[1], self.aabb_max[1]);
        let cz = p[2].clamp(self.aabb_min[2], self.aabb_max[2]);
        math::dist(p, [cx, cy, cz])
    }
}

#[allow(dead_code)]
#[derive(Debug, Clone, Copy)]
pub struct RayHit {
    pub toi: f64,
    pub point: Vec3,
    pub normal: Vec3,
    pub kind: SurfaceKind,
    pub triangle_idx: usize,
}

#[allow(dead_code)]
pub struct MapCollision {
    pub slug: String,
    pub trimesh: TriMesh,
    pub tri_kinds: Vec<SurfaceKind>,
    pub bounce_planes: Vec<BouncePlane>,
    pub bounds_min: Vec3,
    pub bounds_max: Vec3,
    pub ignored_triangle_count: usize,
}

impl MapCollision {
    pub fn triangle_count(&self) -> usize {
        self.tri_kinds.len()
    }

    pub fn load_glb(slug: impl Into<String>, path: &Path) -> Result<Self> {
        let slug = slug.into();
        let (doc, buffers, _) =
            gltf::import(path).with_context(|| format!("failed to parse GLB {}", path.display()))?;

        let mut raw_tris: Vec<([Vec3; 3], SurfaceKind)> = Vec::new();
        let mut ignored_count = 0usize;

        let identity = Matrix4::<f32>::identity();
        if let Some(scene) = doc.default_scene().or_else(|| doc.scenes().next()) {
            for node in scene.nodes() {
                collect_node_tris(
                    &node,
                    &identity,
                    &buffers,
                    &mut raw_tris,
                    &mut ignored_count,
                );
            }
        } else {
            for node in doc.nodes() {
                collect_node_tris(
                    &node,
                    &identity,
                    &buffers,
                    &mut raw_tris,
                    &mut ignored_count,
                );
            }
        }

        Self::from_triangles(slug, raw_tris, ignored_count)
    }

    pub fn from_triangles(
        slug: impl Into<String>,
        raw_tris: Vec<([Vec3; 3], SurfaceKind)>,
        ignored_triangle_count: usize,
    ) -> Result<Self> {
        if raw_tris.is_empty() {
            return Err(anyhow!("collision mesh contains zero solid triangles"));
        }

        let mut vertices: Vec<Point<Real>> = Vec::with_capacity(raw_tris.len() * 3);
        let mut indices: Vec<[u32; 3]> = Vec::with_capacity(raw_tris.len());
        let mut tri_kinds: Vec<SurfaceKind> = Vec::with_capacity(raw_tris.len());
        let mut bmin = [f64::INFINITY; 3];
        let mut bmax = [f64::NEG_INFINITY; 3];

        let mut valid_tris_for_planes: Vec<([Vec3; 3], Vec3, f64)> = Vec::new();

        for (tri, kind) in raw_tris {
            if kind == SurfaceKind::Ignore {
                continue;
            }
            let e1 = math::sub(tri[1], tri[0]);
            let e2 = math::sub(tri[2], tri[0]);
            let cr = math::cross(e1, e2);
            let area = 0.5 * math::len(cr);
            if !area.is_finite() || area < 1e-6 {
                continue;
            }
            let n = math::scale(cr, 1.0 / (2.0 * area));

            let base = vertices.len() as u32;
            for p in tri {
                for axis in 0..3 {
                    bmin[axis] = bmin[axis].min(p[axis]);
                    bmax[axis] = bmax[axis].max(p[axis]);
                }
                vertices.push(Point::new(p[0] as f32, p[1] as f32, p[2] as f32));
            }
            indices.push([base, base + 1, base + 2]);
            tri_kinds.push(kind);

            if kind == SurfaceKind::Solid || kind == SurfaceKind::PlayableFloor {
                // Skip downward-facing floor undersides far below playspace
                if n[1] > -0.95 || tri[0][1] > 0.2 {
                    valid_tris_for_planes.push((tri, n, area));
                }
            }
        }

        if indices.is_empty() {
            return Err(anyhow!("all collision triangles were degenerate or ignored"));
        }

        let trimesh = TriMesh::new(vertices, indices);
        let bounce_planes = build_bounce_planes(&valid_tris_for_planes);

        Ok(Self {
            slug: slug.into(),
            trimesh,
            tri_kinds,
            bounce_planes,
            bounds_min: bmin,
            bounds_max: bmax,
            ignored_triangle_count,
        })
    }

    /// Cast a ray segment `[origin, origin + dir * max_dist]` (`dir` must be normalized).
    pub fn cast_ray(&self, origin: Vec3, dir: Vec3, max_dist: f64) -> Option<RayHit> {
        let ray = Ray::new(
            Point::new(origin[0] as f32, origin[1] as f32, origin[2] as f32),
            Vector::new(dir[0] as f32, dir[1] as f32, dir[2] as f32),
        );
        let hit = self
            .trimesh
            .cast_local_ray_and_get_normal(&ray, max_dist as f32, false)?;
        let num_tris = self.tri_kinds.len();
        let tri_idx = match hit.feature {
            FeatureId::Face(i) => (i as usize) % num_tris,
            _ => 0,
        };
        let toi = hit.time_of_impact as f64;
        let point = math::add(origin, math::scale(dir, toi));
        let mut normal = math::normalize([
            hit.normal.x as f64,
            hit.normal.y as f64,
            hit.normal.z as f64,
        ]);
        // Always orient normal opposite incoming ray direction for clean specular reflection
        if math::dot(normal, dir) > 0.0 {
            normal = math::scale(normal, -1.0);
        }
        Some(RayHit {
            toi,
            point,
            normal,
            kind: self.tri_kinds[tri_idx],
            triangle_idx: tri_idx,
        })
    }

    /// Checks line-of-sight clearance between `a` and `b` ignoring small epsilon endpoints.
    pub fn has_line_of_sight(&self, a: Vec3, b: Vec3) -> bool {
        let delta = math::sub(b, a);
        let d = math::len(delta);
        if d < 1e-4 {
            return true;
        }
        let dir = math::scale(delta, 1.0 / d);
        let eps = 0.03_f64.min(d * 0.25);
        self.cast_ray(math::add(a, math::scale(dir, eps)), dir, (d - 2.0 * eps).max(0.0))
            .is_none()
    }
}

fn collect_node_tris(
    node: &gltf::Node,
    parent_transform: &Matrix4<f32>,
    buffers: &[gltf::buffer::Data],
    out: &mut Vec<([Vec3; 3], SurfaceKind)>,
    ignored_count: &mut usize,
) {
    let m_cols = node.transform().matrix();
    let local = Matrix4::from_columns(&[
        m_cols[0].into(),
        m_cols[1].into(),
        m_cols[2].into(),
        m_cols[3].into(),
    ]);
    let world = parent_transform * local;
    let node_kind = node.name().and_then(SurfaceKind::from_name);

    if let Some(mesh) = node.mesh() {
        let mesh_kind = mesh.name().and_then(SurfaceKind::from_name);
        for prim in mesh.primitives() {
            if prim.mode() != gltf::mesh::Mode::Triangles {
                continue;
            }
            let mat_kind = prim.material().name().and_then(SurfaceKind::from_name);
            let kind = mat_kind
                .or(node_kind)
                .or(mesh_kind)
                .unwrap_or(SurfaceKind::Solid);

            let reader = prim.reader(|buffer| Some(&buffers[buffer.index()]));
            let Some(positions_iter) = reader.read_positions() else {
                continue;
            };
            let positions: Vec<Vec3> = positions_iter
                .map(|p| {
                    let wp = world.transform_point(&Point::new(p[0], p[1], p[2]));
                    [wp.x as f64, wp.y as f64, wp.z as f64]
                })
                .collect();

            if let Some(indices_iter) = reader.read_indices() {
                let idx: Vec<usize> = indices_iter.into_u32().map(|i| i as usize).collect();
                for chunk in idx.chunks_exact(3) {
                    if kind == SurfaceKind::Ignore {
                        *ignored_count += 1;
                    } else if chunk[0] < positions.len()
                        && chunk[1] < positions.len()
                        && chunk[2] < positions.len()
                    {
                        out.push(([positions[chunk[0]], positions[chunk[1]], positions[chunk[2]]], kind));
                    }
                }
            } else {
                for chunk in positions.chunks_exact(3) {
                    if kind == SurfaceKind::Ignore {
                        *ignored_count += 1;
                    } else {
                        out.push(([chunk[0], chunk[1], chunk[2]], kind));
                    }
                }
            }
        }
    }

    for child in node.children() {
        collect_node_tris(&child, &world, buffers, out, ignored_count);
    }
}

/// Group coplanar triangles into compact axis-aligned 2D bounded patches on their shared plane.
/// Splits disconnected clusters far apart on the same infinite plane so distant walls don't merge.
fn build_bounce_planes(tris: &[([Vec3; 3], Vec3, f64)]) -> Vec<BouncePlane> {
    // Quantize (nx, ny, nz, d) to group coplanar triangles cleanly
    let mut buckets: HashMap<(i32, i32, i32, i32), Vec<usize>> = HashMap::new();
    for (idx, (tri, n, _area)) in tris.iter().enumerate() {
        let d = math::dot(*n, tri[0]);
        let key = (
            (n[0] * 100.0).round() as i32,
            (n[1] * 100.0).round() as i32,
            (n[2] * 100.0).round() as i32,
            (d * 20.0).round() as i32, // 5 cm plane tolerance
        );
        buckets.entry(key).or_default().push(idx);
    }

    let mut planes = Vec::new();
    for tri_indices in buckets.into_values() {
        // Compute representative normal & tangent basis
        let mut n_sum = [0.0; 3];
        for &i in &tri_indices {
            n_sum = math::add(n_sum, math::scale(tris[i].1, tris[i].2));
        }
        let n = math::normalize(n_sum);
        let ref_up = if n[1].abs() < 0.9 {
            [0.0, 1.0, 0.0]
        } else {
            [1.0, 0.0, 0.0]
        };
        let u_axis = math::normalize(math::cross(ref_up, n));
        let v_axis = math::cross(n, u_axis);

        // Simple spatial union-find splitting clusters separated by > 0.35 m on the plane
        let m = tri_indices.len();
        let aabbs: Vec<(Vec3, Vec3)> = tri_indices
            .iter()
            .map(|&i| {
                let t = tris[i].0;
                let mut mn = [f64::INFINITY; 3];
                let mut mx = [f64::NEG_INFINITY; 3];
                for p in t {
                    for k in 0..3 {
                        mn[k] = mn[k].min(p[k]);
                        mx[k] = mx[k].max(p[k]);
                    }
                }
                (mn, mx)
            })
            .collect();

        let mut visited = vec![false; m];
        for seed in 0..m {
            if visited[seed] {
                continue;
            }
            visited[seed] = true;
            let mut stack = vec![seed];
            let mut cluster = vec![tri_indices[seed]];
            while let Some(cur) = stack.pop() {
                let (mn_a, mx_a) = aabbs[cur];
                for nxt in 0..m {
                    if visited[nxt] {
                        continue;
                    }
                    let (mn_b, mx_b) = aabbs[nxt];
                    let pad = 0.25;
                    let overlaps = mn_a[0] - pad <= mx_b[0]
                        && mx_a[0] + pad >= mn_b[0]
                        && mn_a[1] - pad <= mx_b[1]
                        && mx_a[1] + pad >= mn_b[1]
                        && mn_a[2] - pad <= mx_b[2]
                        && mx_a[2] + pad >= mn_b[2];
                    if overlaps {
                        visited[nxt] = true;
                        stack.push(nxt);
                        cluster.push(tri_indices[nxt]);
                    }
                }
            }

            let mut total_area = 0.0;
            let mut weighted_center = [0.0; 3];
            let mut aabb_min = [f64::INFINITY; 3];
            let mut aabb_max = [f64::NEG_INFINITY; 3];

            for &ti in &cluster {
                let (t, _, area) = tris[ti];
                let c = math::scale(math::add(math::add(t[0], t[1]), t[2]), 1.0 / 3.0);
                weighted_center = math::add(weighted_center, math::scale(c, area));
                total_area += area;
                for p in t {
                    for k in 0..3 {
                        aabb_min[k] = aabb_min[k].min(p[k]);
                        aabb_max[k] = aabb_max[k].max(p[k]);
                    }
                }
            }

            // Skip tiny micro-slivers < 0.35 m^2 as bounce candidates
            if total_area < 0.35 {
                continue;
            }

            let point = math::scale(weighted_center, 1.0 / total_area);
            let mut u_min = f64::INFINITY;
            let mut u_max = f64::NEG_INFINITY;
            let mut v_min = f64::INFINITY;
            let mut v_max = f64::NEG_INFINITY;
            for &ti in &cluster {
                for p in tris[ti].0 {
                    let rel = math::sub(p, point);
                    let u = math::dot(rel, u_axis);
                    let v = math::dot(rel, v_axis);
                    u_min = u_min.min(u);
                    u_max = u_max.max(u);
                    v_min = v_min.min(v);
                    v_max = v_max.max(v);
                }
            }

            let id = planes.len();
            planes.push(BouncePlane {
                id,
                normal: n,
                point,
                u_axis,
                v_axis,
                u_min,
                u_max,
                v_min,
                v_max,
                area: total_area,
                aabb_min,
                aabb_max,
            });
        }
    }

    // Prefer larger architectural planes first for fast search pruning
    planes.sort_by(|a, b| b.area.total_cmp(&a.area));
    for (idx, p) in planes.iter_mut().enumerate() {
        p.id = idx;
    }
    planes
}
