"""Tests run against a real PostgreSQL. Point TEST_DATABASE_URL at a throwaway database:
    podman run -d --rm -e POSTGRES_PASSWORD=test -e POSTGRES_USER=scout -e POSTGRES_DB=scout \
        -p 127.0.0.1:55432:5432 docker.io/library/postgres:17-alpine
    TEST_DATABASE_URL=postgresql://scout:test@127.0.0.1:55432/scout pytest
Every test starts from an empty schema. Never point this at real data."""
import os
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "dashboard")]

DB_URL = os.getenv("TEST_DATABASE_URL")
TABLES = "scouter_assignments, scouters, match_scouting, pit_scouting"


@pytest.fixture
def db_url(monkeypatch):
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute(f"DROP TABLE IF EXISTS {TABLES} CASCADE")
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.setenv("EVENT_KEY", "2026test")
    monkeypatch.setenv("SCOUT_CODE", "")
    return DB_URL


@pytest.fixture
def client(db_url):
    from fastapi.testclient import TestClient
    import app as api
    with TestClient(api.app) as c:
        yield c


def match(**over):
    data = {"match_number": 1, "team_number": 7652, "alliance": "Red", "scouter_name": "Ada",
            "auto_fuel_active_hub": 4, "teleop_fuel_active_hub": 20, "max_tower_level": "Level 2"}
    data.update(over)
    return data
