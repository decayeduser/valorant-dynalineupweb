use anyhow::{anyhow, Context, Result};
use async_trait::async_trait;
use chrono::Utc;
use rand::distributions::Alphanumeric;
use rand::Rng;
use sqlx::postgres::PgPoolOptions;
use sqlx::types::Json;
use sqlx::{PgPool, Row};
use std::collections::HashMap;
use std::fs;
use std::path::Path;
use std::sync::RwLock;
use uuid::Uuid;

use crate::models::{
    Ability, AbilityPhysicsConfig, AgentWithAbilities, CalibrationSample, CalibrationStatus,
    CreateCalibrationSampleRequest, CreateSavedLineupRequest, LineupSolution, MapBounds,
    MapDetail, MapManifestFile, MapSummary, MinimapTransform, PhysicsModel, SavedLineup, Side,
    StandingSpot, ThrowType, UpdateAbilityConfigRequest, UpsertStandingSpotRequest,
};

const SCHEMA_SQL: &str = include_str!("../../../../db/migrations/001_initial_schema.sql");

#[derive(Debug, Clone)]
pub struct LoadedMapSeed {
    pub manifest: MapManifestFile,
    pub spots: Vec<StandingSpot>,
}

pub fn read_seed_bundle(assets_dir: &Path) -> Result<(Vec<LoadedMapSeed>, Vec<AgentWithAbilities>)> {
    let maps_root = assets_dir.join("maps");
    let mut map_seeds = Vec::new();
    if maps_root.exists() {
        for entry in fs::read_dir(&maps_root)
            .with_context(|| format!("failed reading maps directory {}", maps_root.display()))?
        {
            let entry = entry?;
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let manifest_path = path.join("manifest.json");
            if !manifest_path.exists() {
                continue;
            }
            let manifest: MapManifestFile = serde_json::from_str(
                &fs::read_to_string(&manifest_path)
                    .with_context(|| format!("reading {}", manifest_path.display()))?,
            )
            .with_context(|| format!("parsing {}", manifest_path.display()))?;

            let spots_path = path.join("spots.json");
            let spots: Vec<StandingSpot> = if spots_path.exists() {
                serde_json::from_str(&fs::read_to_string(&spots_path)?)
                    .with_context(|| format!("parsing {}", spots_path.display()))?
            } else {
                Vec::new()
            };
            map_seeds.push(LoadedMapSeed { manifest, spots });
        }
    }
    map_seeds.sort_by(|a, b| a.manifest.slug.cmp(&b.manifest.slug));

    let agents_path = assets_dir.join("seed").join("agents.json");
    let agents: Vec<AgentWithAbilities> = serde_json::from_str(
        &fs::read_to_string(&agents_path)
            .with_context(|| format!("reading {}", agents_path.display()))?,
    )
    .with_context(|| format!("parsing {}", agents_path.display()))?;

    Ok((map_seeds, agents))
}

fn gen_short_code() -> String {
    rand::thread_rng()
        .sample_iter(&Alphanumeric)
        .take(8)
        .map(char::from)
        .collect()
}

#[async_trait]
pub trait AppStore: Send + Sync {
    async fn list_maps(&self) -> Result<Vec<MapSummary>>;
    async fn get_map_detail(&self, slug: &str) -> Result<Option<MapDetail>>;
    async fn get_standing_spot(&self, id: &str) -> Result<Option<StandingSpot>>;
    async fn upsert_standing_spot(&self, req: UpsertStandingSpotRequest) -> Result<StandingSpot>;
    async fn delete_standing_spot(&self, id: &str) -> Result<bool>;

    async fn list_agents(&self) -> Result<Vec<AgentWithAbilities>>;
    async fn get_ability(&self, id: &str) -> Result<Option<Ability>>;
    async fn update_ability_config(
        &self,
        id: &str,
        req: UpdateAbilityConfigRequest,
    ) -> Result<Option<Ability>>;

    async fn create_saved_lineup(&self, req: CreateSavedLineupRequest) -> Result<SavedLineup>;
    async fn get_saved_lineup(&self, code: &str) -> Result<Option<SavedLineup>>;

    async fn list_calibration_samples(
        &self,
        ability_id: Option<&str>,
    ) -> Result<Vec<CalibrationSample>>;
    async fn create_calibration_sample(
        &self,
        req: CreateCalibrationSampleRequest,
    ) -> Result<CalibrationSample>;
    async fn delete_calibration_sample(&self, id: &str) -> Result<bool>;

    async fn sync_maps_from_disk(&self, seeds: &[LoadedMapSeed]) -> Result<()>;
    fn backend_name(&self) -> &'static str;
}

// ── In-Memory Seeded Store (zero-config standalone dev mode) ──────────────────

struct MemData {
    maps: HashMap<String, MapManifestFile>,
    spots: HashMap<String, StandingSpot>,
    agents: Vec<AgentWithAbilities>,
    saved_lineups: HashMap<String, SavedLineup>,
    calibration_samples: Vec<CalibrationSample>,
}

pub struct MemoryStore {
    inner: RwLock<MemData>,
}

impl MemoryStore {
    pub fn from_seed(map_seeds: Vec<LoadedMapSeed>, agents: Vec<AgentWithAbilities>) -> Self {
        let mut maps = HashMap::new();
        let mut spots = HashMap::new();
        for seed in map_seeds {
            maps.insert(seed.manifest.slug.clone(), seed.manifest);
            for s in seed.spots {
                spots.insert(s.id.clone(), s);
            }
        }
        Self {
            inner: RwLock::new(MemData {
                maps,
                spots,
                agents,
                saved_lineups: HashMap::new(),
                calibration_samples: Vec::new(),
            }),
        }
    }
}

fn manifest_to_summary(m: &MapManifestFile, spot_count: usize) -> MapSummary {
    MapSummary {
        slug: m.slug.clone(),
        name: m.name.clone(),
        subtitle: m.subtitle.clone(),
        version: m.version.clone(),
        visual_glb_url: m.visual_glb_url.clone(),
        minimap_url: m.minimap_url.clone(),
        splash_url: m.splash_url.clone(),
        list_icon_url: m.list_icon_url.clone(),
        minimap_transform: m.minimap_transform.clone(),
        bounds: m.bounds.clone(),
        default_eye_height_stand: m.default_eye_height_stand,
        default_eye_height_crouch: m.default_eye_height_crouch,
        spot_count,
        is_published: m.is_published,
        callouts: m.callouts.clone(),
    }
}

#[async_trait]
impl AppStore for MemoryStore {
    async fn list_maps(&self) -> Result<Vec<MapSummary>> {
        let guard = self.inner.read().unwrap();
        let mut out: Vec<MapSummary> = guard
            .maps
            .values()
            .filter(|m| m.is_published)
            .map(|m| {
                let cnt = guard
                    .spots
                    .values()
                    .filter(|s| s.map_slug == m.slug)
                    .count();
                manifest_to_summary(m, cnt)
            })
            .collect();
        out.sort_by(|a, b| a.slug.cmp(&b.slug));
        Ok(out)
    }

    async fn get_map_detail(&self, slug: &str) -> Result<Option<MapDetail>> {
        let guard = self.inner.read().unwrap();
        let Some(m) = guard.maps.get(slug) else {
            return Ok(None);
        };
        let mut spots: Vec<StandingSpot> = guard
            .spots
            .values()
            .filter(|s| s.map_slug == slug)
            .cloned()
            .collect();
        spots.sort_by(|a, b| a.zone.cmp(&b.zone).then_with(|| a.label.cmp(&b.label)));
        Ok(Some(MapDetail {
            map: manifest_to_summary(m, spots.len()),
            standing_spots: spots,
        }))
    }

    async fn get_standing_spot(&self, id: &str) -> Result<Option<StandingSpot>> {
        let guard = self.inner.read().unwrap();
        Ok(guard.spots.get(id).cloned())
    }

    async fn upsert_standing_spot(&self, req: UpsertStandingSpotRequest) -> Result<StandingSpot> {
        let mut guard = self.inner.write().unwrap();
        if !guard.maps.contains_key(&req.map_slug) {
            return Err(anyhow!("unknown map '{}'", req.map_slug));
        }
        let id = req
            .id
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("{}-{}", req.map_slug, req.slug));
        let spot = StandingSpot {
            id: id.clone(),
            map_slug: req.map_slug,
            slug: req.slug,
            label: req.label,
            zone: req.zone,
            side: req.side,
            position: req.position,
            eye_height_stand: req.eye_height_stand,
            eye_height_crouch: req.eye_height_crouch,
            supports_jump: req.supports_jump,
            notes: req.notes,
            ref_image_url: req.ref_image_url,
            panorama_url: req.panorama_url,
            panorama_yaw_offset_deg: req.panorama_yaw_offset_deg,
        };
        guard.spots.insert(id, spot.clone());
        Ok(spot)
    }

    async fn delete_standing_spot(&self, id: &str) -> Result<bool> {
        let mut guard = self.inner.write().unwrap();
        Ok(guard.spots.remove(id).is_some())
    }

    async fn list_agents(&self) -> Result<Vec<AgentWithAbilities>> {
        let guard = self.inner.read().unwrap();
        Ok(guard.agents.clone())
    }

    async fn get_ability(&self, id: &str) -> Result<Option<Ability>> {
        let guard = self.inner.read().unwrap();
        Ok(guard
            .agents
            .iter()
            .flat_map(|a| a.abilities.iter())
            .find(|ab| ab.id == id)
            .cloned())
    }

    async fn update_ability_config(
        &self,
        id: &str,
        req: UpdateAbilityConfigRequest,
    ) -> Result<Option<Ability>> {
        let mut guard = self.inner.write().unwrap();
        for agent in &mut guard.agents {
            for ab in &mut agent.abilities {
                if ab.id == id {
                    ab.config = req.config;
                    if let Some(st) = req.calibration_status {
                        ab.calibration_status = st;
                    }
                    if let Some(pv) = req.patch_version {
                        ab.patch_version = pv;
                    }
                    return Ok(Some(ab.clone()));
                }
            }
        }
        Ok(None)
    }

    async fn create_saved_lineup(&self, req: CreateSavedLineupRequest) -> Result<SavedLineup> {
        let mut guard = self.inner.write().unwrap();
        let mut code = gen_short_code();
        while guard.saved_lineups.contains_key(&code) {
            code = gen_short_code();
        }
        let item = SavedLineup {
            short_code: code.clone(),
            map_slug: req.map_slug,
            ability_id: req.ability_id,
            standing_spot_id: req.standing_spot_id,
            target: req.target,
            solution: req.solution,
            label: req.label,
            created_at: Utc::now().to_rfc3339(),
        };
        guard.saved_lineups.insert(code, item.clone());
        Ok(item)
    }

    async fn get_saved_lineup(&self, code: &str) -> Result<Option<SavedLineup>> {
        let guard = self.inner.read().unwrap();
        Ok(guard.saved_lineups.get(code).cloned())
    }

    async fn list_calibration_samples(
        &self,
        ability_id: Option<&str>,
    ) -> Result<Vec<CalibrationSample>> {
        let guard = self.inner.read().unwrap();
        Ok(guard
            .calibration_samples
            .iter()
            .filter(|s| ability_id.map(|id| s.ability_id == id).unwrap_or(true))
            .cloned()
            .collect())
    }

    async fn create_calibration_sample(
        &self,
        req: CreateCalibrationSampleRequest,
    ) -> Result<CalibrationSample> {
        let mut guard = self.inner.write().unwrap();
        let sample = CalibrationSample {
            id: Uuid::new_v4().to_string(),
            map_slug: req.map_slug,
            ability_id: req.ability_id,
            standing_spot_id: req.standing_spot_id,
            charge_level: req.charge_level,
            bounces: req.bounces,
            throw_type: req.throw_type,
            yaw_deg: req.yaw_deg,
            pitch_deg: req.pitch_deg,
            actual_landing: req.actual_landing,
            notes: req.notes,
            created_at: Utc::now().to_rfc3339(),
        };
        guard.calibration_samples.push(sample.clone());
        Ok(sample)
    }

    async fn delete_calibration_sample(&self, id: &str) -> Result<bool> {
        let mut guard = self.inner.write().unwrap();
        let before = guard.calibration_samples.len();
        guard.calibration_samples.retain(|s| s.id != id);
        Ok(guard.calibration_samples.len() != before)
    }

    async fn sync_maps_from_disk(&self, seeds: &[LoadedMapSeed]) -> Result<()> {
        let mut guard = self.inner.write().unwrap();
        for seed in seeds {
            guard
                .maps
                .insert(seed.manifest.slug.clone(), seed.manifest.clone());
            for s in &seed.spots {
                guard.spots.entry(s.id.clone()).or_insert_with(|| s.clone());
            }
        }
        Ok(())
    }

    fn backend_name(&self) -> &'static str {
        "memory"
    }
}

// ── PostgreSQL Store (SQLx runtime queries, production mode) ──────────────────

pub struct PgStore {
    pool: PgPool,
}

impl PgStore {
    pub async fn connect_and_seed(
        database_url: &str,
        map_seeds: &[LoadedMapSeed],
        agents: &[AgentWithAbilities],
    ) -> Result<Self> {
        let pool = PgPoolOptions::new()
            .max_connections(16)
            .connect(database_url)
            .await
            .context("failed connecting to PostgreSQL")?;

        sqlx::raw_sql(SCHEMA_SQL)
            .execute(&pool)
            .await
            .context("failed applying PostgreSQL schema")?;

        let store = Self { pool };
        store.sync_maps_from_disk(map_seeds).await?;
        store.seed_agents(agents).await?;
        Ok(store)
    }

    async fn seed_agents(&self, agents: &[AgentWithAbilities]) -> Result<()> {
        for (idx, agent) in agents.iter().enumerate() {
            sqlx::query(
                "INSERT INTO agents (slug, name, role, accent_color, sort_order)
                 VALUES ($1, $2, $3, $4, $5)
                 ON CONFLICT (slug) DO NOTHING",
            )
            .bind(&agent.slug)
            .bind(&agent.name)
            .bind(&agent.role)
            .bind(&agent.accent_color)
            .bind(idx as i32)
            .execute(&self.pool)
            .await?;

            for ab in &agent.abilities {
                sqlx::query(
                    "INSERT INTO abilities
                     (id, agent_slug, slug, name, slot, tier, description, physics_model, config_json, calibration_status, patch_version)
                     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                     ON CONFLICT (id) DO NOTHING",
                )
                .bind(&ab.id)
                .bind(&ab.agent_slug)
                .bind(&ab.slug)
                .bind(&ab.name)
                .bind(&ab.slot)
                .bind(ab.tier as i16)
                .bind(&ab.description)
                .bind(ab.physics_model.as_str())
                .bind(Json(&ab.config))
                .bind(ab.calibration_status.as_str())
                .bind(&ab.patch_version)
                .execute(&self.pool)
                .await?;
            }
        }
        Ok(())
    }
}

fn row_to_spot(row: &sqlx::postgres::PgRow) -> Result<StandingSpot> {
    let side_s: String = row.try_get("side")?;
    Ok(StandingSpot {
        id: row.try_get("id")?,
        map_slug: row.try_get("map_slug")?,
        slug: row.try_get("slug")?,
        label: row.try_get("label")?,
        zone: row.try_get("zone")?,
        side: Side::from_db(&side_s),
        position: [
            row.try_get("pos_x")?,
            row.try_get("pos_y")?,
            row.try_get("pos_z")?,
        ],
        eye_height_stand: row.try_get("eye_height_stand")?,
        eye_height_crouch: row.try_get("eye_height_crouch")?,
        supports_jump: row.try_get("supports_jump")?,
        notes: row.try_get("notes")?,
        ref_image_url: row.try_get("ref_image_url")?,
        panorama_url: None,
        panorama_yaw_offset_deg: 0.0,
    })
}

fn row_to_ability(row: &sqlx::postgres::PgRow) -> Result<Ability> {
    let model_s: String = row.try_get("physics_model")?;
    let status_s: String = row.try_get("calibration_status")?;
    let tier_i: i16 = row.try_get("tier")?;
    let cfg: Json<AbilityPhysicsConfig> = row.try_get("config_json")?;
    Ok(Ability {
        id: row.try_get("id")?,
        agent_slug: row.try_get("agent_slug")?,
        slug: row.try_get("slug")?,
        name: row.try_get("name")?,
        slot: row.try_get("slot")?,
        tier: tier_i as u8,
        description: row.try_get("description")?,
        icon_url: None,
        physics_model: PhysicsModel::from_db(&model_s),
        config: cfg.0,
        calibration_status: CalibrationStatus::from_db(&status_s),
        patch_version: row.try_get("patch_version")?,
    })
}

#[async_trait]
impl AppStore for PgStore {
    async fn list_maps(&self) -> Result<Vec<MapSummary>> {
        let rows = sqlx::query(
            "SELECT m.slug, m.name, m.subtitle, m.version, m.visual_glb_url, m.minimap_url,
                    m.minimap_transform_json, m.bounds_json, m.default_eye_height_stand,
                    m.default_eye_height_crouch, m.is_published,
                    COUNT(s.id) AS spot_count
             FROM maps m
             LEFT JOIN standing_spots s ON s.map_slug = m.slug
             WHERE m.is_published = TRUE
             GROUP BY m.slug
             ORDER BY m.slug ASC",
        )
        .fetch_all(&self.pool)
        .await?;

        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let mt: Json<MinimapTransform> = r.try_get("minimap_transform_json")?;
            let bounds: Json<MapBounds> = r.try_get("bounds_json")?;
            let cnt: i64 = r.try_get("spot_count")?;
            out.push(MapSummary {
                slug: r.try_get("slug")?,
                name: r.try_get("name")?,
                subtitle: r.try_get("subtitle")?,
                version: r.try_get("version")?,
                visual_glb_url: r.try_get("visual_glb_url")?,
                minimap_url: r.try_get("minimap_url")?,
                splash_url: None,
                list_icon_url: None,
                minimap_transform: mt.0,
                bounds: bounds.0,
                default_eye_height_stand: r.try_get("default_eye_height_stand")?,
                default_eye_height_crouch: r.try_get("default_eye_height_crouch")?,
                spot_count: cnt.max(0) as usize,
                is_published: r.try_get("is_published")?,
                callouts: Vec::new(),
            });
        }
        Ok(out)
    }

    async fn get_map_detail(&self, slug: &str) -> Result<Option<MapDetail>> {
        let Some(r) = sqlx::query(
            "SELECT slug, name, subtitle, version, visual_glb_url, minimap_url,
                    minimap_transform_json, bounds_json, default_eye_height_stand,
                    default_eye_height_crouch, is_published
             FROM maps WHERE slug = $1",
        )
        .bind(slug)
        .fetch_optional(&self.pool)
        .await?
        else {
            return Ok(None);
        };

        let spot_rows = sqlx::query(
            "SELECT id, map_slug, slug, label, zone, side, pos_x, pos_y, pos_z,
                    eye_height_stand, eye_height_crouch, supports_jump, notes, ref_image_url
             FROM standing_spots WHERE map_slug = $1 ORDER BY zone ASC, label ASC",
        )
        .bind(slug)
        .fetch_all(&self.pool)
        .await?;

        let mut spots = Vec::with_capacity(spot_rows.len());
        for sr in &spot_rows {
            spots.push(row_to_spot(sr)?);
        }

        let mt: Json<MinimapTransform> = r.try_get("minimap_transform_json")?;
        let bounds: Json<MapBounds> = r.try_get("bounds_json")?;
        Ok(Some(MapDetail {
            map: MapSummary {
                slug: r.try_get("slug")?,
                name: r.try_get("name")?,
                subtitle: r.try_get("subtitle")?,
                version: r.try_get("version")?,
                visual_glb_url: r.try_get("visual_glb_url")?,
                minimap_url: r.try_get("minimap_url")?,
                splash_url: None,
                list_icon_url: None,
                minimap_transform: mt.0,
                bounds: bounds.0,
                default_eye_height_stand: r.try_get("default_eye_height_stand")?,
                default_eye_height_crouch: r.try_get("default_eye_height_crouch")?,
                spot_count: spots.len(),
                is_published: r.try_get("is_published")?,
                callouts: Vec::new(),
            },
            standing_spots: spots,
        }))
    }

    async fn get_standing_spot(&self, id: &str) -> Result<Option<StandingSpot>> {
        let row = sqlx::query(
            "SELECT id, map_slug, slug, label, zone, side, pos_x, pos_y, pos_z,
                    eye_height_stand, eye_height_crouch, supports_jump, notes, ref_image_url
             FROM standing_spots WHERE id = $1",
        )
        .bind(id)
        .fetch_optional(&self.pool)
        .await?;
        row.as_ref().map(row_to_spot).transpose()
    }

    async fn upsert_standing_spot(&self, req: UpsertStandingSpotRequest) -> Result<StandingSpot> {
        let id = req
            .id
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("{}-{}", req.map_slug, req.slug));
        let row = sqlx::query(
            "INSERT INTO standing_spots
             (id, map_slug, slug, label, zone, side, pos_x, pos_y, pos_z,
              eye_height_stand, eye_height_crouch, supports_jump, notes, ref_image_url)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
             ON CONFLICT (id) DO UPDATE SET
               slug = EXCLUDED.slug,
               label = EXCLUDED.label,
               zone = EXCLUDED.zone,
               side = EXCLUDED.side,
               pos_x = EXCLUDED.pos_x,
               pos_y = EXCLUDED.pos_y,
               pos_z = EXCLUDED.pos_z,
               eye_height_stand = EXCLUDED.eye_height_stand,
               eye_height_crouch = EXCLUDED.eye_height_crouch,
               supports_jump = EXCLUDED.supports_jump,
               notes = EXCLUDED.notes,
               ref_image_url = EXCLUDED.ref_image_url
             RETURNING id, map_slug, slug, label, zone, side, pos_x, pos_y, pos_z,
                       eye_height_stand, eye_height_crouch, supports_jump, notes, ref_image_url",
        )
        .bind(&id)
        .bind(&req.map_slug)
        .bind(&req.slug)
        .bind(&req.label)
        .bind(&req.zone)
        .bind(req.side.as_str())
        .bind(req.position[0])
        .bind(req.position[1])
        .bind(req.position[2])
        .bind(req.eye_height_stand)
        .bind(req.eye_height_crouch)
        .bind(req.supports_jump)
        .bind(&req.notes)
        .bind(&req.ref_image_url)
        .fetch_one(&self.pool)
        .await?;
        row_to_spot(&row)
    }

    async fn delete_standing_spot(&self, id: &str) -> Result<bool> {
        let res = sqlx::query("DELETE FROM standing_spots WHERE id = $1")
            .bind(id)
            .execute(&self.pool)
            .await?;
        Ok(res.rows_affected() > 0)
    }

    async fn list_agents(&self) -> Result<Vec<AgentWithAbilities>> {
        let agent_rows = sqlx::query(
            "SELECT slug, name, role, accent_color FROM agents ORDER BY sort_order ASC, name ASC",
        )
        .fetch_all(&self.pool)
        .await?;

        let ability_rows = sqlx::query(
            "SELECT id, agent_slug, slug, name, slot, tier, description, physics_model,
                    config_json, calibration_status, patch_version
             FROM abilities ORDER BY agent_slug ASC, slot ASC, name ASC",
        )
        .fetch_all(&self.pool)
        .await?;

        let mut by_agent: HashMap<String, Vec<Ability>> = HashMap::new();
        for r in &ability_rows {
            let ab = row_to_ability(r)?;
            by_agent.entry(ab.agent_slug.clone()).or_default().push(ab);
        }

        let mut out = Vec::with_capacity(agent_rows.len());
        for r in agent_rows {
            let slug: String = r.try_get("slug")?;
            out.push(AgentWithAbilities {
                abilities: by_agent.remove(&slug).unwrap_or_default(),
                slug,
                name: r.try_get("name")?,
                role: r.try_get("role")?,
                accent_color: r.try_get("accent_color")?,
                icon_url: None,
                role_icon_url: None,
            });
        }
        Ok(out)
    }

    async fn get_ability(&self, id: &str) -> Result<Option<Ability>> {
        let row = sqlx::query(
            "SELECT id, agent_slug, slug, name, slot, tier, description, physics_model,
                    config_json, calibration_status, patch_version
             FROM abilities WHERE id = $1",
        )
        .bind(id)
        .fetch_optional(&self.pool)
        .await?;
        row.as_ref().map(row_to_ability).transpose()
    }

    async fn update_ability_config(
        &self,
        id: &str,
        req: UpdateAbilityConfigRequest,
    ) -> Result<Option<Ability>> {
        let row = sqlx::query(
            "UPDATE abilities SET
               config_json = $2,
               calibration_status = COALESCE($3, calibration_status),
               patch_version = COALESCE($4, patch_version),
               updated_at = NOW()
             WHERE id = $1
             RETURNING id, agent_slug, slug, name, slot, tier, description, physics_model,
                       config_json, calibration_status, patch_version",
        )
        .bind(id)
        .bind(Json(&req.config))
        .bind(req.calibration_status.map(|s| s.as_str().to_string()))
        .bind(req.patch_version)
        .fetch_optional(&self.pool)
        .await?;
        row.as_ref().map(row_to_ability).transpose()
    }

    async fn create_saved_lineup(&self, req: CreateSavedLineupRequest) -> Result<SavedLineup> {
        let code = gen_short_code();
        let row = sqlx::query(
            "INSERT INTO saved_lineups
             (short_code, map_slug, ability_id, standing_spot_id, target_x, target_y, target_z, solution_json, label)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
             RETURNING created_at",
        )
        .bind(&code)
        .bind(&req.map_slug)
        .bind(&req.ability_id)
        .bind(&req.standing_spot_id)
        .bind(req.target[0])
        .bind(req.target[1])
        .bind(req.target[2])
        .bind(Json(&req.solution))
        .bind(&req.label)
        .fetch_one(&self.pool)
        .await?;
        let ts: chrono::DateTime<Utc> = row.try_get("created_at")?;
        Ok(SavedLineup {
            short_code: code,
            map_slug: req.map_slug,
            ability_id: req.ability_id,
            standing_spot_id: req.standing_spot_id,
            target: req.target,
            solution: req.solution,
            label: req.label,
            created_at: ts.to_rfc3339(),
        })
    }

    async fn get_saved_lineup(&self, code: &str) -> Result<Option<SavedLineup>> {
        let Some(r) = sqlx::query(
            "SELECT short_code, map_slug, ability_id, standing_spot_id,
                    target_x, target_y, target_z, solution_json, label, created_at
             FROM saved_lineups WHERE short_code = $1",
        )
        .bind(code)
        .fetch_optional(&self.pool)
        .await?
        else {
            return Ok(None);
        };
        let sol: Json<LineupSolution> = r.try_get("solution_json")?;
        let ts: chrono::DateTime<Utc> = r.try_get("created_at")?;
        Ok(Some(SavedLineup {
            short_code: r.try_get("short_code")?,
            map_slug: r.try_get("map_slug")?,
            ability_id: r.try_get("ability_id")?,
            standing_spot_id: r.try_get("standing_spot_id")?,
            target: [
                r.try_get("target_x")?,
                r.try_get("target_y")?,
                r.try_get("target_z")?,
            ],
            solution: sol.0,
            label: r.try_get("label")?,
            created_at: ts.to_rfc3339(),
        }))
    }

    async fn list_calibration_samples(
        &self,
        ability_id: Option<&str>,
    ) -> Result<Vec<CalibrationSample>> {
        let rows = if let Some(aid) = ability_id {
            sqlx::query(
                "SELECT id, map_slug, ability_id, standing_spot_id, charge_level, bounces,
                        throw_type, yaw_deg, pitch_deg, actual_land_x, actual_land_y, actual_land_z,
                        notes, created_at
                 FROM calibration_samples WHERE ability_id = $1 ORDER BY created_at DESC",
            )
            .bind(aid)
            .fetch_all(&self.pool)
            .await?
        } else {
            sqlx::query(
                "SELECT id, map_slug, ability_id, standing_spot_id, charge_level, bounces,
                        throw_type, yaw_deg, pitch_deg, actual_land_x, actual_land_y, actual_land_z,
                        notes, created_at
                 FROM calibration_samples ORDER BY created_at DESC",
            )
            .fetch_all(&self.pool)
            .await?
        };

        let mut out = Vec::with_capacity(rows.len());
        for r in rows {
            let tt: String = r.try_get("throw_type")?;
            let cl: i32 = r.try_get("charge_level")?;
            let bn: i32 = r.try_get("bounces")?;
            let ts: chrono::DateTime<Utc> = r.try_get("created_at")?;
            out.push(CalibrationSample {
                id: r.try_get("id")?,
                map_slug: r.try_get("map_slug")?,
                ability_id: r.try_get("ability_id")?,
                standing_spot_id: r.try_get("standing_spot_id")?,
                charge_level: cl.max(0) as usize,
                bounces: bn.clamp(0, 3) as u8,
                throw_type: ThrowType::from_db(&tt),
                yaw_deg: r.try_get("yaw_deg")?,
                pitch_deg: r.try_get("pitch_deg")?,
                actual_landing: [
                    r.try_get("actual_land_x")?,
                    r.try_get("actual_land_y")?,
                    r.try_get("actual_land_z")?,
                ],
                notes: r.try_get("notes")?,
                created_at: ts.to_rfc3339(),
            });
        }
        Ok(out)
    }

    async fn create_calibration_sample(
        &self,
        req: CreateCalibrationSampleRequest,
    ) -> Result<CalibrationSample> {
        let id = Uuid::new_v4().to_string();
        let row = sqlx::query(
            "INSERT INTO calibration_samples
             (id, map_slug, ability_id, standing_spot_id, charge_level, bounces, throw_type,
              yaw_deg, pitch_deg, actual_land_x, actual_land_y, actual_land_z, notes)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13)
             RETURNING created_at",
        )
        .bind(&id)
        .bind(&req.map_slug)
        .bind(&req.ability_id)
        .bind(&req.standing_spot_id)
        .bind(req.charge_level as i32)
        .bind(req.bounces as i32)
        .bind(req.throw_type.as_str())
        .bind(req.yaw_deg)
        .bind(req.pitch_deg)
        .bind(req.actual_landing[0])
        .bind(req.actual_landing[1])
        .bind(req.actual_landing[2])
        .bind(&req.notes)
        .fetch_one(&self.pool)
        .await?;
        let ts: chrono::DateTime<Utc> = row.try_get("created_at")?;
        Ok(CalibrationSample {
            id,
            map_slug: req.map_slug,
            ability_id: req.ability_id,
            standing_spot_id: req.standing_spot_id,
            charge_level: req.charge_level,
            bounces: req.bounces,
            throw_type: req.throw_type,
            yaw_deg: req.yaw_deg,
            pitch_deg: req.pitch_deg,
            actual_landing: req.actual_landing,
            notes: req.notes,
            created_at: ts.to_rfc3339(),
        })
    }

    async fn delete_calibration_sample(&self, id: &str) -> Result<bool> {
        let res = sqlx::query("DELETE FROM calibration_samples WHERE id = $1")
            .bind(id)
            .execute(&self.pool)
            .await?;
        Ok(res.rows_affected() > 0)
    }

    async fn sync_maps_from_disk(&self, seeds: &[LoadedMapSeed]) -> Result<()> {
        for seed in seeds {
            let m = &seed.manifest;
            sqlx::query(
                "INSERT INTO maps
                 (slug, name, subtitle, version, visual_glb_url, collision_glb_key, minimap_url,
                  minimap_transform_json, bounds_json, default_eye_height_stand, default_eye_height_crouch, is_published)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                 ON CONFLICT (slug) DO UPDATE SET
                   name = EXCLUDED.name,
                   subtitle = EXCLUDED.subtitle,
                   version = EXCLUDED.version,
                   visual_glb_url = EXCLUDED.visual_glb_url,
                   collision_glb_key = EXCLUDED.collision_glb_key,
                   minimap_url = EXCLUDED.minimap_url,
                   minimap_transform_json = EXCLUDED.minimap_transform_json,
                   bounds_json = EXCLUDED.bounds_json,
                   updated_at = NOW()",
            )
            .bind(&m.slug)
            .bind(&m.name)
            .bind(&m.subtitle)
            .bind(&m.version)
            .bind(&m.visual_glb_url)
            .bind(&m.collision_glb_file)
            .bind(&m.minimap_url)
            .bind(Json(&m.minimap_transform))
            .bind(Json(&m.bounds))
            .bind(m.default_eye_height_stand)
            .bind(m.default_eye_height_crouch)
            .bind(m.is_published)
            .execute(&self.pool)
            .await?;

            for s in &seed.spots {
                sqlx::query(
                    "INSERT INTO standing_spots
                     (id, map_slug, slug, label, zone, side, pos_x, pos_y, pos_z,
                      eye_height_stand, eye_height_crouch, supports_jump, notes, ref_image_url)
                     VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
                     ON CONFLICT (id) DO NOTHING",
                )
                .bind(&s.id)
                .bind(&s.map_slug)
                .bind(&s.slug)
                .bind(&s.label)
                .bind(&s.zone)
                .bind(s.side.as_str())
                .bind(s.position[0])
                .bind(s.position[1])
                .bind(s.position[2])
                .bind(s.eye_height_stand)
                .bind(s.eye_height_crouch)
                .bind(s.supports_jump)
                .bind(&s.notes)
                .bind(&s.ref_image_url)
                .execute(&self.pool)
                .await?;
            }
        }
        Ok(())
    }

    fn backend_name(&self) -> &'static str {
        "postgres"
    }
}
