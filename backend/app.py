#!/usr/bin/env python3
"""
FRC Scouting API (2026 game: REBUILT).

Serves the scouting form (../frontend) and stores submissions in PostgreSQL.

Configuration (environment):
  PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE  standard libpq connection settings
  EVENT_KEY        TBA event key new submissions are filed under (e.g. 2026flwp)
  SCOUT_CODE       shared code scouters type once; empty = no code required (dev only)
  FRONTEND_DIR     directory holding index.html (default: ../frontend next to this file)
"""

from __future__ import annotations

import base64
import binascii
import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field, field_validator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("scout")

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "schema.sql"
FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR", HERE.parent / "frontend"))

MAX_BODY_BYTES = 3 * 1024 * 1024      # whole request
MAX_PHOTO_BYTES = 2 * 1024 * 1024     # decoded image
IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF")  # JPEG, PNG, WebP

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=()",
}


def event_key() -> str:
    return os.getenv("EVENT_KEY", "").strip().lower() or "unset"


# ─────────────────────────────────────────────────────────────────
# Models: field names match frontend/config.js
# ─────────────────────────────────────────────────────────────────

Name = Field(min_length=1, max_length=50)
Count = Field(default=0, ge=0, le=999)
Accuracy = Literal["High (>80%)", "Average (50-80%)", "Low (<50%)", "N/A"]
Traversal = Literal["Bump", "Trench", "Both", "Neither"]
Tower = Literal["None", "Level 1", "Level 2", "Level 3"]


def _blank_to_default(default):
    """Unselected dropdowns arrive as ''; store the column default instead."""
    def check(v):
        return default if v in ("", None) else v
    return check


class MatchScouting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: Optional[str] = Field(default=None, max_length=40)
    match_number: int = Field(ge=1, le=999)
    team_number: int = Field(ge=1, le=99999)
    alliance: Literal["Red", "Blue"]
    scouter_name: str = Name

    pre_loaded_fuel: int = Field(default=0, ge=0, le=8)
    auto_fuel_active_hub: int = Count
    auto_tower_level1: bool = False
    teleop_fuel_active_hub: int = Count
    teleop_fuel_inactive_hub: int = Count
    fuel_collection_source: Literal["Depot", "Neutral Zone", "Outpost", ""] = ""

    preferred_traversal: Traversal = "Neither"
    shooter_cadence: Literal["Fast (< 2 seconds)", "2 seconds to 5 seconds", "Slow (> 5 seconds)", "N/A"] = "N/A"
    shooter_accuracy: Accuracy = "N/A"
    defensive_phase_summary: Literal[
        "Heavy Man-to-Man Defense", "Zone Defense", "Counter-Defense / Evaded",
        "Pinned / Stuck", "No Defense Played",
    ] = "No Defense Played"

    max_tower_level: Tower = "None"
    minor_fouls: int = Field(default=0, ge=0, le=50)
    major_fouls: int = Field(default=0, ge=0, le=50)

    energized_rp: bool = False
    supercharged_rp: bool = False
    traversal_rp: bool = False

    general_notes: str = Field(default="", max_length=2000)
    robot_photo_match: Optional[str] = None

    _pt = field_validator("preferred_traversal", mode="before")(_blank_to_default("Neither"))
    _sc = field_validator("shooter_cadence", "shooter_accuracy", mode="before")(_blank_to_default("N/A"))
    _dp = field_validator("defensive_phase_summary", mode="before")(_blank_to_default("No Defense Played"))
    _mt = field_validator("max_tower_level", mode="before")(_blank_to_default("None"))

    @field_validator("scouter_name")
    @classmethod
    def normalise_name(cls, v: str) -> str:
        v = " ".join(v.split()).lower()
        if not v:
            raise ValueError("name is required")
        return v


class PitScouting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: Optional[str] = Field(default=None, max_length=40)
    pre_team_number: int = Field(ge=1, le=99999)
    pre_scouter_name: str = Name

    drive_system: Literal["Swerve", "Tank", "Mecanum", ""] = ""
    has_turret: Literal["Yes - 360°", "Yes - Limited Range", "No", ""] = ""
    can_traverse_trench: Literal["Yes", "No", ""] = ""
    pre_preferred_traversal: Literal["Bump", "Trench", "Both", "Neither", ""] = ""
    fuel_capacity: int = Count
    turret_fuel_shot_at_once: int = Count

    expected_auto_fuel: int = Count
    expected_auto_tower_level1: bool = False
    expected_teleop_active: int = Count
    expected_teleop_inactive: int = Count
    expected_max_tower: Tower = "None"
    expected_minor_fouls: int = Count
    expected_major_fouls: int = Count
    expected_energized_rp: bool = False
    expected_supercharged_rp: bool = False
    expected_traversal_rp: bool = False
    expected_shooter_accuracy: Accuracy = "N/A"

    robot_photo_pre: Optional[str] = None

    _mt = field_validator("expected_max_tower", mode="before")(_blank_to_default("None"))
    _sa = field_validator("expected_shooter_accuracy", mode="before")(_blank_to_default("N/A"))
    _num = field_validator(
        "fuel_capacity", "turret_fuel_shot_at_once", "expected_auto_fuel",
        "expected_teleop_active", "expected_teleop_inactive",
        "expected_minor_fouls", "expected_major_fouls", mode="before",
    )(_blank_to_default(0))

    @field_validator("pre_scouter_name")
    @classmethod
    def normalise_name(cls, v: str) -> str:
        return MatchScouting.normalise_name(v)


def decode_photo(value: Optional[str]) -> Optional[bytes]:
    """Accepts a data: URL or bare base64. Rejects anything that is not a small image."""
    if not value:
        return None
    payload = value.split(",", 1)[1] if value.startswith("data:") else value
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "Photo is not valid base64")
    if len(raw) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Photo is too large")
    if not raw.startswith(IMAGE_MAGIC):
        raise HTTPException(422, "Photo must be a JPEG, PNG or WebP image")
    return raw


# ─────────────────────────────────────────────────────────────────
# Database
# ─────────────────────────────────────────────────────────────────

def init_schema(pool: ConnectionPool) -> None:
    with pool.connection() as conn:
        # Serialise schema setup in case two API pods ever start at once.
        conn.execute("SELECT pg_advisory_xact_lock(7652)")
        conn.execute(SCHEMA_PATH.read_text())


MATCH_COLUMNS = [
    "pre_loaded_fuel", "auto_fuel_active_hub", "auto_tower_level1",
    "teleop_fuel_active_hub", "teleop_fuel_inactive_hub", "fuel_collection_source",
    "preferred_traversal", "shooter_cadence", "shooter_accuracy", "defensive_phase_summary",
    "max_tower_level", "minor_fouls", "major_fouls",
    "energized_rp", "supercharged_rp", "traversal_rp", "general_notes",
]

PIT_COLUMNS = [
    "drive_system", "has_turret", "can_traverse_trench", "preferred_traversal",
    "fuel_capacity", "turret_fuel_shot_at_once", "expected_auto_fuel",
    "expected_auto_tower_level1", "expected_teleop_active", "expected_teleop_inactive",
    "expected_max_tower", "expected_minor_fouls", "expected_major_fouls",
    "expected_energized_rp", "expected_supercharged_rp", "expected_traversal_rp",
    "expected_shooter_accuracy",
]


def upsert(conn, table: str, keys: dict, values: dict) -> None:
    """INSERT ... ON CONFLICT (keys) DO UPDATE. A resubmission replaces the earlier one.
    A NULL photo on resubmission keeps the photo already stored."""
    cols = list(keys) + list(values)
    updates = [f"{c} = EXCLUDED.{c}" for c in values if c != "robot_photo"]
    updates.append(f"robot_photo = COALESCE(EXCLUDED.robot_photo, {table}.robot_photo)")
    updates.append("updated_at = now()")
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {', '.join(updates)}"
    )
    conn.execute(sql, [*keys.values(), *values.values()])


# ─────────────────────────────────────────────────────────────────
# App
# ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = ConnectionPool(conninfo=os.getenv("DATABASE_URL", ""), min_size=1, max_size=8,
                          open=False, kwargs={"autocommit": True})
    pool.open(wait=True, timeout=30)
    init_schema(pool)
    app.state.pool = pool
    log.info("database ready, filing submissions under event %s", event_key())
    try:
        yield
    finally:
        pool.close()


app = FastAPI(title="FRC Scouting API", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def limits_and_headers(request: Request, call_next):
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
        return JSONResponse({"detail": "Request too large"}, status_code=413)
    if request.method == "POST" and length is None:
        return JSONResponse({"detail": "Content-Length required"}, status_code=411)
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.url.path in ("/", "/index.html", "/app.js", "/config.js", "/style.css"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def require_scout_code(x_scout_code: str = Header(default="")) -> None:
    expected = os.getenv("SCOUT_CODE", "")
    if expected and not hmac.compare_digest(x_scout_code.encode(), expected.encode()):
        raise HTTPException(401, "Wrong scout code")


@app.get("/healthz")
def healthz(request: Request):
    with request.app.state.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/config")
def get_config():
    return {"event_key": event_key(), "code_required": bool(os.getenv("SCOUT_CODE"))}


@app.post("/api/check-code", dependencies=[Depends(require_scout_code)])
def check_code():
    return {"status": "ok"}


@app.post("/api/match", dependencies=[Depends(require_scout_code)])
def submit_match(data: MatchScouting, request: Request):
    values = {c: getattr(data, c) for c in MATCH_COLUMNS}
    values["alliance"] = data.alliance
    values["client_timestamp"] = data.timestamp
    values["robot_photo"] = decode_photo(data.robot_photo_match)
    keys = {"event_key": event_key(), "match_number": data.match_number,
            "team_number": data.team_number, "scouter_name": data.scouter_name}
    with request.app.state.pool.connection() as conn:
        upsert(conn, "match_scouting", keys, values)
    log.info("match saved: event=%s match=%s team=%s", keys["event_key"], data.match_number, data.team_number)
    return {"status": "success",
            "message": f"Match {data.match_number}, team {data.team_number} saved"}


@app.post("/api/pit", dependencies=[Depends(require_scout_code)])
def submit_pit(data: PitScouting, request: Request):
    values = {c: getattr(data, c) for c in PIT_COLUMNS if c != "preferred_traversal"}
    values["preferred_traversal"] = data.pre_preferred_traversal
    for c in ("expected_auto_tower_level1", "expected_energized_rp",
              "expected_supercharged_rp", "expected_traversal_rp"):
        values[c] = int(values[c])
    values["scouter_name"] = data.pre_scouter_name
    values["client_timestamp"] = data.timestamp
    values["robot_photo"] = decode_photo(data.robot_photo_pre)
    keys = {"event_key": event_key(), "team_number": data.pre_team_number}
    with request.app.state.pool.connection() as conn:
        upsert(conn, "pit_scouting", keys, values)
    log.info("pit saved: event=%s team=%s", keys["event_key"], data.pre_team_number)
    return {"status": "success", "message": f"Pit report for team {data.pre_team_number} saved"}


# Static form last, so /api/* and /healthz win.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
