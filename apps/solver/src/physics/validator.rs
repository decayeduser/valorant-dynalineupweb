use anyhow::{bail, Context, Result};
use std::fs;
use std::path::Path;

use crate::models::{MapManifestFile, StandingSpot};
use crate::physics::mesh::{MapCollision, SurfaceKind};

const MAX_RECOMMENDED_VISUAL_TRIS: usize = 60_000;
const MAX_RECOMMENDED_COLLISION_TRIS: usize = 25_000;

/// Validates a map bundle directory against the canonical DValoLineup asset contract.
pub fn validate_map_dir(dir: &Path) -> Result<()> {
    let manifest_path = dir.join("manifest.json");
    let manifest_raw = fs::read_to_string(&manifest_path)
        .with_context(|| format!("missing {}", manifest_path.display()))?;
    let manifest: MapManifestFile = serde_json::from_str(&manifest_raw)
        .with_context(|| format!("invalid JSON in {}", manifest_path.display()))?;

    let visual_path = dir.join("visual.glb");
    let collision_path = dir.join(&manifest.collision_glb_file);
    let spots_path = dir.join("spots.json");

    if !visual_path.exists() {
        bail!("missing visual mesh: {}", visual_path.display());
    }
    if !collision_path.exists() {
        bail!("missing collision mesh: {}", collision_path.display());
    }

    // Validate visual.glb loads cleanly and inspect triangle budget
    let (vdoc, vbufs, _) = gltf::import(&visual_path)
        .with_context(|| format!("failed to parse {}", visual_path.display()))?;
    let mut vis_tris = 0usize;
    for mesh in vdoc.meshes() {
        for prim in mesh.primitives() {
            let reader = prim.reader(|b| Some(&vbufs[b.index()]));
            if let Some(indices) = reader.read_indices() {
                vis_tris += indices.into_u32().count() / 3;
            } else if let Some(pos) = reader.read_positions() {
                vis_tris += pos.count() / 3;
            }
        }
    }

    // Validate collision.glb via MapCollision loader
    let col = MapCollision::load_glb(&manifest.slug, &collision_path)?;
    let mut solid_count = 0usize;
    let mut playable_count = 0usize;
    let mut skybox_count = 0usize;
    for k in &col.tri_kinds {
        match k {
            SurfaceKind::Solid => solid_count += 1,
            SurfaceKind::PlayableFloor => playable_count += 1,
            SurfaceKind::Skybox => skybox_count += 1,
            SurfaceKind::Ignore => {}
        }
    }

    println!("Map bundle OK: {} ({})", manifest.name, manifest.slug);
    println!("  visual.glb:    {vis_tris} triangles");
    println!(
        "  collision.glb: {} active triangles (solid={solid_count}, playable={playable_count}, skybox={skybox_count}, ignored={})",
        col.triangle_count(),
        col.ignored_triangle_count
    );
    println!("  bounce planes: {} merged coplanar patches", col.bounce_planes.len());
    println!(
        "  bounds:        min=[{:.2}, {:.2}, {:.2}] max=[{:.2}, {:.2}, {:.2}]",
        col.bounds_min[0],
        col.bounds_min[1],
        col.bounds_min[2],
        col.bounds_max[0],
        col.bounds_max[1],
        col.bounds_max[2]
    );

    if vis_tris > MAX_RECOMMENDED_VISUAL_TRIS {
        println!("  [WARN] visual.glb exceeds recommended low-poly budget ({MAX_RECOMMENDED_VISUAL_TRIS} tris)");
    }
    if col.triangle_count() > MAX_RECOMMENDED_COLLISION_TRIS {
        println!("  [WARN] collision.glb exceeds recommended physics budget ({MAX_RECOMMENDED_COLLISION_TRIS} tris)");
    }
    if skybox_count == 0 {
        println!("  [WARN] no COL_SKYBOX triangles found — unrealistically high arcs will not be clipped");
    }
    if playable_count == 0 {
        println!("  [WARN] no COL_PLAYABLE triangles found");
    }

    if spots_path.exists() {
        let spots: Vec<StandingSpot> = serde_json::from_str(&fs::read_to_string(&spots_path)?)
            .with_context(|| format!("invalid JSON in {}", spots_path.display()))?;
        let mut oob = 0usize;
        for s in &spots {
            if !manifest.bounds.contains_with_margin(s.position, 0.5) {
                println!("  [ERROR] standing spot '{}' is outside manifest bounds", s.slug);
                oob += 1;
            }
            let eye = s.eye_position(crate::models::ThrowType::Standing);
            // Verify ground exists directly beneath spot
            if col.cast_ray([s.position[0], s.position[1] + 0.5, s.position[2]], [0.0, -1.0, 0.0], 1.5).is_none() {
                println!("  [WARN] standing spot '{}' has no collision floor within 1.0 m below", s.slug);
            }
            if !col.has_line_of_sight([s.position[0], s.position[1] + 0.15, s.position[2]], eye) {
                println!("  [WARN] standing spot '{}' intersects geometry between feet and eye height", s.slug);
            }
        }
        println!("  spots.json:    {} standing anchors validated", spots.len());
        if oob > 0 {
            bail!("{oob} standing spots outside manifest bounds");
        }
    }

    Ok(())
}
