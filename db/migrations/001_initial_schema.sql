-- DValoLineup PostgreSQL schema
-- Applied automatically by Postgres docker-entrypoint-initdb.d or SQLx runtime bootstrap.

CREATE TABLE IF NOT EXISTS maps (
    slug                      TEXT PRIMARY KEY,
    name                      TEXT NOT NULL,
    subtitle                  TEXT NOT NULL DEFAULT '',
    version                   TEXT NOT NULL DEFAULT '1.0.0',
    visual_glb_url            TEXT NOT NULL,
    collision_glb_key         TEXT NOT NULL,
    minimap_url               TEXT NOT NULL,
    minimap_transform_json    JSONB NOT NULL,
    bounds_json               JSONB NOT NULL,
    default_eye_height_stand  DOUBLE PRECISION NOT NULL DEFAULT 1.50,
    default_eye_height_crouch DOUBLE PRECISION NOT NULL DEFAULT 1.05,
    is_published              BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS standing_spots (
    id                TEXT PRIMARY KEY,
    map_slug          TEXT NOT NULL REFERENCES maps(slug) ON DELETE CASCADE,
    slug              TEXT NOT NULL,
    label             TEXT NOT NULL,
    zone              TEXT NOT NULL,
    side              TEXT NOT NULL CHECK (side IN ('attack', 'defense', 'both')),
    pos_x             DOUBLE PRECISION NOT NULL,
    pos_y             DOUBLE PRECISION NOT NULL,
    pos_z             DOUBLE PRECISION NOT NULL,
    eye_height_stand  DOUBLE PRECISION NOT NULL DEFAULT 1.50,
    eye_height_crouch DOUBLE PRECISION NOT NULL DEFAULT 1.05,
    supports_jump     BOOLEAN NOT NULL DEFAULT TRUE,
    notes             TEXT NOT NULL DEFAULT '',
    ref_image_url     TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (map_slug, slug)
);

CREATE INDEX IF NOT EXISTS idx_standing_spots_map ON standing_spots(map_slug);

CREATE TABLE IF NOT EXISTS agents (
    slug          TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    role          TEXT NOT NULL,
    accent_color  TEXT NOT NULL,
    sort_order    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS abilities (
    id                 TEXT PRIMARY KEY,
    agent_slug         TEXT NOT NULL REFERENCES agents(slug) ON DELETE CASCADE,
    slug               TEXT NOT NULL,
    name               TEXT NOT NULL,
    slot               TEXT NOT NULL,
    tier               SMALLINT NOT NULL CHECK (tier IN (1, 2, 3)),
    description        TEXT NOT NULL DEFAULT '',
    physics_model      TEXT NOT NULL CHECK (physics_model IN ('parabolic_detonate', 'multi_charge_bounce', 'time_capped_drop')),
    config_json        JSONB NOT NULL,
    calibration_status TEXT NOT NULL DEFAULT 'estimated' CHECK (calibration_status IN ('estimated', 'calibrated')),
    patch_version      TEXT NOT NULL DEFAULT '9.10',
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (agent_slug, slug)
);

CREATE INDEX IF NOT EXISTS idx_abilities_agent ON abilities(agent_slug);

CREATE TABLE IF NOT EXISTS calibration_samples (
    id               TEXT PRIMARY KEY,
    map_slug         TEXT NOT NULL REFERENCES maps(slug) ON DELETE CASCADE,
    ability_id       TEXT NOT NULL REFERENCES abilities(id) ON DELETE CASCADE,
    standing_spot_id TEXT NOT NULL REFERENCES standing_spots(id) ON DELETE CASCADE,
    charge_level     INTEGER NOT NULL DEFAULT 0,
    bounces          INTEGER NOT NULL DEFAULT 0,
    throw_type       TEXT NOT NULL CHECK (throw_type IN ('standing', 'crouch', 'jump', 'run')),
    yaw_deg          DOUBLE PRECISION NOT NULL,
    pitch_deg        DOUBLE PRECISION NOT NULL,
    actual_land_x    DOUBLE PRECISION NOT NULL,
    actual_land_y    DOUBLE PRECISION NOT NULL,
    actual_land_z    DOUBLE PRECISION NOT NULL,
    notes            TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_calibration_samples_ability ON calibration_samples(ability_id);

CREATE TABLE IF NOT EXISTS saved_lineups (
    short_code       TEXT PRIMARY KEY,
    map_slug         TEXT NOT NULL REFERENCES maps(slug) ON DELETE CASCADE,
    ability_id       TEXT NOT NULL REFERENCES abilities(id) ON DELETE CASCADE,
    standing_spot_id TEXT NOT NULL REFERENCES standing_spots(id) ON DELETE CASCADE,
    target_x         DOUBLE PRECISION NOT NULL,
    target_y         DOUBLE PRECISION NOT NULL,
    target_z         DOUBLE PRECISION NOT NULL,
    solution_json    JSONB NOT NULL,
    label            TEXT NOT NULL DEFAULT '',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_lineups_map ON saved_lineups(map_slug);
