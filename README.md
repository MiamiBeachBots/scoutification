# FRC Scouting System

Match and pit scouting for FRC Team 7652 (Miami Beach Bots), 2026 game **REBUILT**.
Scouters fill in a form on their phones; it goes straight into a PostgreSQL database on the
team's server. The strategy team reads it in a Streamlit dashboard.

```
phone ──HTTPS──▶ scout-api (FastAPI: form + /api/match, /api/pit) ──▶ PostgreSQL ◀── scout-dashboard (Streamlit)
```

There are no QR codes, no middleman laptop and no offline scanner. If event Wi-Fi drops, the form keeps the
scouter's answers on the phone until **Submit** goes through. If the server is down for good, use the paper
sheets in `docs/`.

## Layout

| Path | What |
|---|---|
| `frontend/` | The form. `config.js` defines every field; `app.js` renders and submits it. |
| `backend/app.py` | API: serves `frontend/`, validates, stores in Postgres. `schema.sql` is applied on start-up. |
| `dashboard/dashboard.py` | Pick list, team analysis, predictor, TBA match preview, raw data/CSV, scouter assignments. |
| `tests/` | pytest against a real Postgres (API, aggregation, escaping, full dashboard smoke run). |
| `deploy/sync-to-infra.sh` | Copies the source into the homelab GitOps repo. See [DEPLOY.md](DEPLOY.md). |
| `docs/` | Scouter instructions and paper fallback sheets. |

## How data is stored

- **Match:** one row per *scouter* per robot per match per event. Two scouters on the same robot are both kept;
  the dashboard averages them per match, so that match still counts once. Resubmitting replaces your own row.
- **Pit:** one report per team per event; resubmitting replaces it (a resubmit without a photo keeps the old photo).
- Every row carries the `event_key` it was submitted under (`EVENT_KEY` on the server), and the dashboard
  filters by event.

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `PGHOST` `PGUSER` `PGPASSWORD` `PGDATABASE` (or `DATABASE_URL`) | both | Postgres connection |
| `EVENT_KEY` | both | TBA event key for new submissions / default dashboard view, e.g. `2026flwp` |
| `SCOUT_CODE` | API | Shared code scouters enter once per phone. Empty = no code (local dev only) |
| `TBA_API_KEY` | dashboard | The Blue Alliance read key for Match Preview (optional) |
| `FRC_YEAR` | dashboard | Season for Statbotics EPA lookups (default 2026) |

The dashboard has **no login**. Keep it on the LAN, or put it behind Cloudflare Access before exposing it.

## Local development

```sh
docker compose up          # form: http://localhost:8000   dashboard: http://localhost:8501
```

Tests need a throwaway Postgres:

```sh
podman run -d --rm --name scout-testdb -e POSTGRES_USER=scout -e POSTGRES_PASSWORD=test -e POSTGRES_DB=scout \
  -p 127.0.0.1:55432:5432 docker.io/library/postgres:17-alpine
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r backend/requirements.txt && pip install --require-hashes -r dashboard/requirements.txt
pip install pytest httpx
TEST_DATABASE_URL=postgresql://scout:test@127.0.0.1:55432/scout pytest
```

Dependencies are hash-locked. To update them, edit `requirements.in` and re-lock:

```sh
cd backend   # or dashboard
uv pip compile --upgrade --generate-hashes --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
  requirements.in -o requirements.txt
```

## New season

At kickoff, rewrite the fields in `frontend/config.js` **and** the matching models and columns in
`backend/app.py` and `backend/schema.sql`, then the dashboard queries. `tests/test_api.py::test_frontend_config_matches_api_models`
fails if the form and the API disagree.
