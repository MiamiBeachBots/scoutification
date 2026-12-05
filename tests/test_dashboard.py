import pandas as pd
import pytest

from conftest import match


@pytest.fixture
def seeded(client):
    for team, alliance in ((1, "Red"), (2, "Red"), (3, "Red"), (4, "Blue"), (5, "Blue"), (6, "Blue")):
        client.post("/api/match", json=match(team_number=team, alliance=alliance, teleop_fuel_active_hub=team * 10))
    # Team 1 watched by two scouters in match 1, and once more in match 2.
    client.post("/api/match", json=match(team_number=1, scouter_name="second", teleop_fuel_active_hub=30))
    client.post("/api/match", json=match(match_number=2, team_number=1, teleop_fuel_active_hub=40))
    client.post("/api/pit", json={"pre_team_number": 1, "pre_scouter_name": "x",
                                  "can_traverse_trench": "Yes", "drive_system": "Swerve"})
    return client


def dash():
    from dashboard import ScoutingDashboard
    return ScoutingDashboard()


def test_team_stats_average_per_match_before_per_team(seeded):
    df = dash().load_data()
    t1 = df[df["team_number"] == 1].iloc[0]
    assert t1["Matches_Played"] == 2                 # not 3: two scouters on one match = one match
    assert t1["Avg_Teleop_Active"] == pytest.approx(((10 + 30) / 2 + 40) / 2)
    assert t1["Avg_Tower_Level"] == pytest.approx(2.0)


def test_event_isolation(seeded):
    from dashboard import ScoutingDashboard
    assert ScoutingDashboard(event_key="2026other").load_data().empty
    assert "2026test" in dash().events()


def test_raw_data_has_no_photo_bytes(seeded):
    df = dash().load_raw_data()
    assert "robot_photo" not in df.columns and "has_photo" in df.columns


def test_alliance_estimate():
    from dashboard import alliance_estimate
    df = pd.DataFrame({"team_number": [1, 2], "Avg_Total_Active_Hub": [10.0, 20.0],
                       "Avg_Tower_Level": [1.0, 2.0], "Avg_Foul_Points": [1.0, 0.0]})
    est = alliance_estimate(df, [1, 2])
    assert est["score"] == pytest.approx(30 + 3 * 15 - 1)


def test_html_card_escapes_scouted_text(seeded, db_url, monkeypatch):
    import psycopg
    import dashboard
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("UPDATE pit_scouting SET drive_system = '<img src=x onerror=alert(1)>'")
    monkeypatch.setattr(dashboard, "statbotics_team", lambda t, y: {"epa": "<b>9</b>"})
    d = dash()
    card = d._html_card(1, d.load_data(), d.load_pre_scouting_data())
    assert "<img" not in card and "&lt;img" in card and "&lt;b&gt;9" in card


def test_tba_without_key_falls_back():
    from dashboard import tba_match
    red, blue, msg = tba_match.__wrapped__("2026test", 1, "")
    assert red == [] and blue == [] and "TBA_API_KEY" in msg


def test_every_tab_renders(seeded, monkeypatch):
    """Smoke-run the whole Streamlit app with external HTTP blocked."""
    import requests
    from streamlit.testing.v1 import AppTest

    def no_network(*a, **k):
        raise requests.ConnectionError("blocked in tests")
    monkeypatch.setattr(requests, "get", no_network)

    from pathlib import Path
    at = AppTest.from_file(str(Path(__file__).parent.parent / "dashboard" / "dashboard.py"), default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    assert any("Pick List" in t.label for t in at.tabs)
    assert len(at.dataframe) >= 1
