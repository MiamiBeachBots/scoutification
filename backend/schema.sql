-- FRC Scouting System, PostgreSQL schema (2026 game: REBUILT)
-- Applied by the API on startup. Every statement is idempotent.

-- One row per scouter, per robot, per match. Two scouters watching the same robot
-- both get stored; the dashboard averages them per match before averaging per team.
CREATE TABLE IF NOT EXISTS match_scouting (
    id               BIGSERIAL PRIMARY KEY,
    event_key        TEXT        NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    client_timestamp TEXT,

    match_number  INTEGER NOT NULL CHECK (match_number BETWEEN 1 AND 999),
    team_number   INTEGER NOT NULL CHECK (team_number BETWEEN 1 AND 99999),
    alliance      TEXT    NOT NULL CHECK (alliance IN ('Red', 'Blue')),
    scouter_name  TEXT    NOT NULL,

    pre_loaded_fuel INTEGER NOT NULL DEFAULT 0 CHECK (pre_loaded_fuel BETWEEN 0 AND 8),

    auto_fuel_active_hub INTEGER NOT NULL DEFAULT 0 CHECK (auto_fuel_active_hub >= 0),
    auto_tower_level1    BOOLEAN NOT NULL DEFAULT FALSE,

    teleop_fuel_active_hub   INTEGER NOT NULL DEFAULT 0 CHECK (teleop_fuel_active_hub >= 0),
    teleop_fuel_inactive_hub INTEGER NOT NULL DEFAULT 0 CHECK (teleop_fuel_inactive_hub >= 0),
    fuel_collection_source   TEXT    NOT NULL DEFAULT ''
        CHECK (fuel_collection_source IN ('Depot', 'Neutral Zone', 'Outpost', '')),

    preferred_traversal     TEXT NOT NULL DEFAULT 'Neither',
    shooter_cadence         TEXT NOT NULL DEFAULT 'N/A',
    shooter_accuracy        TEXT NOT NULL DEFAULT 'N/A',
    defensive_phase_summary TEXT NOT NULL DEFAULT 'No Defense Played',

    max_tower_level TEXT    NOT NULL DEFAULT 'None'
        CHECK (max_tower_level IN ('None', 'Level 1', 'Level 2', 'Level 3')),
    minor_fouls     INTEGER NOT NULL DEFAULT 0 CHECK (minor_fouls >= 0),
    major_fouls     INTEGER NOT NULL DEFAULT 0 CHECK (major_fouls >= 0),

    energized_rp    BOOLEAN NOT NULL DEFAULT FALSE,
    supercharged_rp BOOLEAN NOT NULL DEFAULT FALSE,
    traversal_rp    BOOLEAN NOT NULL DEFAULT FALSE,

    general_notes TEXT  NOT NULL DEFAULT '',
    robot_photo   BYTEA,

    UNIQUE (event_key, match_number, team_number, scouter_name)
);

CREATE INDEX IF NOT EXISTS match_scouting_event_team  ON match_scouting (event_key, team_number);
CREATE INDEX IF NOT EXISTS match_scouting_event_match ON match_scouting (event_key, match_number);

-- One pit report per team per event; resubmitting replaces it.
CREATE TABLE IF NOT EXISTS pit_scouting (
    id               BIGSERIAL PRIMARY KEY,
    event_key        TEXT        NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    client_timestamp TEXT,

    team_number  INTEGER NOT NULL CHECK (team_number BETWEEN 1 AND 99999),
    scouter_name TEXT    NOT NULL,

    drive_system             TEXT    NOT NULL DEFAULT '',
    has_turret               TEXT    NOT NULL DEFAULT '',
    can_traverse_trench      TEXT    NOT NULL DEFAULT '',
    preferred_traversal      TEXT    NOT NULL DEFAULT '',
    fuel_capacity            INTEGER NOT NULL DEFAULT 0,
    turret_fuel_shot_at_once INTEGER NOT NULL DEFAULT 0,

    expected_auto_fuel         INTEGER NOT NULL DEFAULT 0,
    expected_auto_tower_level1 INTEGER NOT NULL DEFAULT 0,
    expected_teleop_active     INTEGER NOT NULL DEFAULT 0,
    expected_teleop_inactive   INTEGER NOT NULL DEFAULT 0,
    expected_max_tower         TEXT    NOT NULL DEFAULT 'None',
    expected_minor_fouls       INTEGER NOT NULL DEFAULT 0,
    expected_major_fouls       INTEGER NOT NULL DEFAULT 0,
    expected_energized_rp      INTEGER NOT NULL DEFAULT 0,
    expected_supercharged_rp   INTEGER NOT NULL DEFAULT 0,
    expected_traversal_rp      INTEGER NOT NULL DEFAULT 0,
    expected_shooter_accuracy  TEXT    NOT NULL DEFAULT 'N/A',

    robot_photo BYTEA,

    UNIQUE (event_key, team_number)
);

CREATE TABLE IF NOT EXISTS scouters (
    name TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS scouter_assignments (
    id           BIGSERIAL PRIMARY KEY,
    event_key    TEXT    NOT NULL,
    scouter_name TEXT    NOT NULL REFERENCES scouters (name) ON DELETE CASCADE,
    match_number INTEGER NOT NULL,
    team_number  INTEGER NOT NULL,
    UNIQUE (event_key, match_number, team_number)
);
