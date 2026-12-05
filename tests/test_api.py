import base64

import psycopg

from conftest import match

JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 64


def rows(db_url, sql, params=()):
    with psycopg.connect(db_url) as conn:
        return conn.execute(sql, params).fetchall()


def test_form_and_health_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "scouting-form" in r.text
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/docs").status_code == 404           # no Swagger on the internet
    assert client.get("/api/config").json() == {"event_key": "2026test", "code_required": False}


def test_match_saved_with_event_and_normalised_name(client, db_url):
    r = client.post("/api/match", json=match(scouter_name="  Ada   Lovelace "))
    assert r.status_code == 200, r.text
    (row,) = rows(db_url, "SELECT event_key, scouter_name, max_tower_level, preferred_traversal FROM match_scouting")
    assert row == ("2026test", "ada lovelace", "Level 2", "Neither")


def test_blank_dropdowns_become_defaults(client, db_url):
    r = client.post("/api/match", json=match(preferred_traversal="", shooter_cadence="", max_tower_level=""))
    assert r.status_code == 200, r.text
    assert rows(db_url, "SELECT preferred_traversal, shooter_cadence, max_tower_level FROM match_scouting") == [
        ("Neither", "N/A", "None")]


def test_match_traversal_is_its_own_field(client, db_url):
    """Regression: pit and match both used DOM id preferred_traversal, so match rows got the pit value."""
    client.post("/api/match", json=match(preferred_traversal="Trench"))
    assert rows(db_url, "SELECT preferred_traversal FROM match_scouting") == [("Trench",)]


def test_two_scouters_same_robot_both_kept_resubmit_replaces(client, db_url):
    client.post("/api/match", json=match(scouter_name="ada", teleop_fuel_active_hub=10))
    client.post("/api/match", json=match(scouter_name="bob", teleop_fuel_active_hub=30))
    client.post("/api/match", json=match(scouter_name="ada", teleop_fuel_active_hub=12))
    got = rows(db_url, "SELECT scouter_name, teleop_fuel_active_hub FROM match_scouting ORDER BY scouter_name")
    assert got == [("ada", 12), ("bob", 30)]


def test_invalid_values_rejected(client):
    assert client.post("/api/match", json=match(alliance="Green")).status_code == 422
    assert client.post("/api/match", json=match(pre_loaded_fuel=9)).status_code == 422
    assert client.post("/api/match", json=match(teleop_fuel_active_hub=-1)).status_code == 422
    assert client.post("/api/match", json=match(scouter_name="   ")).status_code == 422
    assert client.post("/api/match", json=match(surprise="field")).status_code == 422
    # A pit payload sent to the match endpoint is rejected, not silently reinterpreted.
    assert client.post("/api/match", json={"pre_team_number": 1, "pre_scouter_name": "x"}).status_code == 422


def test_pit_saved_and_resubmit_keeps_photo(client, db_url):
    photo = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    pit = {"pre_team_number": 7652, "pre_scouter_name": "Cy", "drive_system": "Swerve",
           "pre_preferred_traversal": "Bump", "fuel_capacity": "", "expected_energized_rp": True,
           "robot_photo_pre": photo}
    assert client.post("/api/pit", json=pit).status_code == 200
    pit.pop("robot_photo_pre")
    pit["drive_system"] = "Tank"
    assert client.post("/api/pit", json=pit).status_code == 200
    (row,) = rows(db_url, "SELECT drive_system, preferred_traversal, fuel_capacity, expected_energized_rp, "
                          "robot_photo FROM pit_scouting")
    assert row[:4] == ("Tank", "Bump", 0, 1)
    assert bytes(row[4]) == JPEG


def test_photo_checks(client):
    bad = base64.b64encode(b"<svg onload=alert(1)>").decode()
    assert client.post("/api/match", json=match(robot_photo_match=bad)).status_code == 422
    assert client.post("/api/match", json=match(robot_photo_match="not base64!!")).status_code == 422
    big = base64.b64encode(JPEG + b"\0" * (2 * 1024 * 1024)).decode()
    assert client.post("/api/match", json=match(robot_photo_match=big)).status_code == 413


def test_body_limit(client):
    r = client.post("/api/match", content=b"x" * (3 * 1024 * 1024 + 1), headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_scout_code(client, monkeypatch):
    monkeypatch.setenv("SCOUT_CODE", "rebuilt")
    assert client.get("/api/config").json()["code_required"] is True
    assert client.post("/api/match", json=match()).status_code == 401
    assert client.post("/api/match", json=match(), headers={"X-Scout-Code": "wrong"}).status_code == 401
    assert client.post("/api/check-code", headers={"X-Scout-Code": "rebuilt"}).status_code == 200
    assert client.post("/api/match", json=match(), headers={"X-Scout-Code": "rebuilt"}).status_code == 200


def test_frontend_config_matches_api_models():
    """Every form field id is unique and accepted by the endpoint for its tab."""
    import re
    from pathlib import Path
    import app as api
    src = (Path(__file__).parent.parent / "frontend" / "config.js").read_text()
    ids = re.findall(r'id: "([a-z0-9_]+)"', src)
    field_ids = [i for i in ids if not i.startswith("tab_")]
    assert len(field_ids) == len(set(field_ids)), "duplicate field ids in config.js"
    accepted = set(api.MatchScouting.model_fields) | set(api.PitScouting.model_fields)
    assert set(field_ids) <= accepted, set(field_ids) - accepted
