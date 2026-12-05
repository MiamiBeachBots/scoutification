#!/usr/bin/env python3
"""
FRC Scouting Dashboard (2026 game: REBUILT).
Pick list, team analysis, match predictor, match preview, raw data and scouter assignments.

Configuration (environment):
  PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE   (or DATABASE_URL)
  EVENT_KEY     default event shown (e.g. 2026flwp)
  TBA_API_KEY   The Blue Alliance read key, for Match Preview (optional)
  FRC_YEAR      season used for Statbotics EPA lookups (default 2026)

This dashboard has NO login of its own. Only expose it on the LAN or behind Cloudflare Access.
"""

from __future__ import annotations

import html
import os

import altair as alt
import pandas as pd
import psycopg
import requests
import streamlit as st

YEAR = int(os.getenv("FRC_YEAR", "2026"))
TOWER_POINTS = "CASE max_tower_level WHEN 'Level 3' THEN 3 WHEN 'Level 2' THEN 2 WHEN 'Level 1' THEN 1 ELSE 0 END"

# Per-team aggregates. Rows are first averaged per (team, match) so a robot watched by
# two scouters still counts as one match, then averaged per team.
TEAM_STATS_SQL = f"""
WITH per_match AS (
    SELECT team_number, match_number,
           AVG(auto_fuel_active_hub)::float                          AS auto_fuel,
           AVG(auto_tower_level1::int)::float                        AS auto_tower,
           AVG(teleop_fuel_active_hub)::float                        AS teleop_active,
           AVG(teleop_fuel_inactive_hub)::float                      AS teleop_inactive,
           AVG({TOWER_POINTS})::float                                AS tower,
           AVG(minor_fouls + major_fouls * 3)::float                 AS foul_points,
           AVG(energized_rp::int)::float                             AS energized,
           AVG(supercharged_rp::int)::float                          AS supercharged,
           AVG(traversal_rp::int)::float                             AS traversal
    FROM match_scouting
    WHERE event_key = %s
    GROUP BY team_number, match_number
)
SELECT team_number,
       COUNT(*)                         AS "Matches_Played",
       AVG(auto_fuel)                   AS "Avg_Auto_Fuel",
       AVG(auto_tower)                  AS "Auto_Tower_Rate",
       AVG(teleop_active)               AS "Avg_Teleop_Active",
       AVG(teleop_inactive)             AS "Avg_Teleop_Inactive",
       AVG(auto_fuel + teleop_active)   AS "Avg_Total_Active_Hub",
       AVG(tower)                       AS "Avg_Tower_Level",
       AVG(foul_points)                 AS "Avg_Foul_Points",
       AVG(energized)                   AS "Energized_Rate",
       AVG(supercharged)                AS "Supercharged_Rate",
       AVG(traversal)                   AS "Traversal_Rate"
FROM per_match
GROUP BY team_number
ORDER BY team_number
"""


class ScoutingDashboard:
    def __init__(self, conninfo: str | None = None, event_key: str | None = None):
        self.conninfo = conninfo if conninfo is not None else os.getenv("DATABASE_URL", "")
        self.event_key = event_key or os.getenv("EVENT_KEY", "").strip().lower() or "unset"

    # ── Database helpers ─────────────────────────────────────────

    def query(self, sql: str, params=()) -> pd.DataFrame:
        try:
            with psycopg.connect(self.conninfo) as conn:
                cur = conn.execute(sql, params)
                cols = [d.name for d in cur.description]
                return pd.DataFrame(cur.fetchall(), columns=cols)
        except psycopg.errors.UndefinedTable:
            return pd.DataFrame()   # API has not created the schema yet
        except psycopg.Error as e:
            st.error(f"Database error: {e}")
            return pd.DataFrame()

    def execute(self, sql: str, params=()) -> None:
        with psycopg.connect(self.conninfo) as conn:
            conn.execute(sql, params)

    def events(self) -> list[str]:
        df = self.query("SELECT event_key FROM match_scouting UNION SELECT event_key FROM pit_scouting")
        found = set(df["event_key"]) if not df.empty else set()
        return sorted(found | {self.event_key}, reverse=True)

    # ── Loaders ──────────────────────────────────────────────────

    def load_data(self) -> pd.DataFrame:
        return self.query(TEAM_STATS_SQL, (self.event_key,))

    def load_raw_data(self) -> pd.DataFrame:
        df = self.query("SELECT * FROM match_scouting WHERE event_key = %s ORDER BY match_number, team_number",
                        (self.event_key,))
        if not df.empty:
            df["has_photo"] = df["robot_photo"].notna()
            df = df.drop(columns=["robot_photo"])
        return df

    def load_team_match_data(self, team_number: int) -> pd.DataFrame:
        return self.query(f"""
            SELECT match_number, scouter_name,
                   auto_fuel_active_hub, teleop_fuel_active_hub, teleop_fuel_inactive_hub,
                   auto_fuel_active_hub + teleop_fuel_active_hub AS total_active_hub,
                   {TOWER_POINTS} AS tower_level_num,
                   minor_fouls, major_fouls, shooter_cadence, shooter_accuracy,
                   defensive_phase_summary, general_notes
            FROM match_scouting
            WHERE event_key = %s AND team_number = %s
            ORDER BY match_number, created_at
        """, (self.event_key, int(team_number)))

    def load_pre_scouting_data(self) -> pd.DataFrame:
        return self.query("SELECT * FROM pit_scouting WHERE event_key = %s", (self.event_key,))

    # ── Pick list ────────────────────────────────────────────────

    def pick_list_formulation_tab(self):
        st.header("Pick List Formulation")
        st.markdown("Weighted team rankings for alliance selection.")

        df = self.load_data()
        if df.empty:
            st.warning("No match scouting data for this event yet.")
            return

        st.sidebar.header("Scoring weights")
        auto_w = st.sidebar.slider("Auto FUEL", 0.0, 5.0, 1.5, 0.1)
        teleop_w = st.sidebar.slider("Teleop Active HUB", 0.0, 5.0, 2.0, 0.1)
        tower_w = st.sidebar.slider("Tower Level", 0.0, 5.0, 1.5, 0.1)
        foul_w = st.sidebar.slider("Foul Penalty (neg)", 0.0, 3.0, 1.0, 0.1)

        df["Weighted_Score"] = (df["Avg_Auto_Fuel"] * auto_w + df["Avg_Teleop_Active"] * teleop_w
                                + df["Avg_Tower_Level"] * tower_w - df["Avg_Foul_Points"] * foul_w)
        df = df.sort_values("Weighted_Score", ascending=False).reset_index(drop=True)
        df.insert(0, "Rank", df.index + 1)

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Teams Scouted", len(df))
        c2.metric("Energized RP% (avg)", f"{df['Energized_Rate'].mean() * 100:.0f}%")
        c3.metric("Supercharged RP% (avg)", f"{df['Supercharged_Rate'].mean() * 100:.0f}%")
        c4.metric("Traversal RP% (avg)", f"{df['Traversal_Rate'].mean() * 100:.0f}%")

        st.markdown("---")
        st.subheader("Team Rankings")
        dnp = st.multiselect("Do Not Pick", df["team_number"].tolist(),
                             key=f"dnp_{self.event_key}", help="Struck from the export below")
        view = df.assign(DNP=df["team_number"].isin(dnp))[
            ["Rank", "DNP", "team_number", "Avg_Auto_Fuel", "Avg_Teleop_Active", "Avg_Tower_Level",
             "Avg_Foul_Points", "Weighted_Score", "Matches_Played"]]
        st.dataframe(view, hide_index=True, width="stretch", column_config={
            "team_number": st.column_config.NumberColumn("Team", format="%d"),
            "Avg_Auto_Fuel": st.column_config.NumberColumn("Avg Auto", format="%.1f"),
            "Avg_Teleop_Active": st.column_config.NumberColumn("Avg Teleop Active", format="%.1f"),
            "Avg_Tower_Level": st.column_config.NumberColumn("Avg Tower", format="%.2f"),
            "Avg_Foul_Points": st.column_config.NumberColumn("Fouls (pts)", format="%.1f"),
            "Weighted_Score": st.column_config.NumberColumn("Score", format="%.2f"),
            "Matches_Played": st.column_config.NumberColumn("Matches", format="%d"),
        })

        export = df[~df["team_number"].isin(dnp)]
        st.download_button("Download pick list CSV (without DNP)", export.to_csv(index=False),
                           f"pick_list_{self.event_key}.csv", "text/csv")

    # ── Team analysis ────────────────────────────────────────────

    def team_analysis_tab(self):
        st.header("Team Analysis")
        df = self.load_data()
        if df.empty:
            st.warning("No match scouting data for this event yet.")
            return

        team = st.selectbox("Team", sorted(df["team_number"].tolist()), key="analysis_team")
        stats = df[df["team_number"] == team].iloc[0]
        info = statbotics_team(int(team), YEAR)

        st.subheader(f"Team {int(team)}")
        st.markdown(f"**{info['name']}** · {info['location']} · **{YEAR} EPA:** {info['epa']} · "
                    f"**World rank:** {info['rank']}")
        st.markdown(f"**Matches scouted:** {int(stats['Matches_Played'])}")
        st.markdown("---")

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Avg Auto FUEL", f"{stats['Avg_Auto_Fuel']:.1f}")
        c2.metric("Avg Teleop Active", f"{stats['Avg_Teleop_Active']:.1f}")
        c3.metric("Avg Tower Level", f"{stats['Avg_Tower_Level']:.2f}")
        c4.metric("Auto Tower Rate", f"{stats['Auto_Tower_Rate'] * 100:.0f}%")
        c5, c6, c7, c8 = st.columns(4)
        c5.metric("Avg Teleop Inactive", f"{stats['Avg_Teleop_Inactive']:.1f}")
        c6.metric("Energized RP%", f"{stats['Energized_Rate'] * 100:.0f}%")
        c7.metric("Supercharged RP%", f"{stats['Supercharged_Rate'] * 100:.0f}%")
        c8.metric("Traversal RP%", f"{stats['Traversal_Rate'] * 100:.0f}%")
        st.markdown("---")

        pit_df = self.load_pre_scouting_data()
        pit = pit_df[pit_df["team_number"] == team].iloc[0] if not pit_df.empty and team in pit_df["team_number"].values else None
        match_data = self.load_team_match_data(team)

        st.subheader("Hardware & Strategy (pit report and latest match)")
        p1, p2, p3 = st.columns(3)
        if pit is not None:
            p1.metric("Drive System", pit["drive_system"] or "N/A")
            p2.metric("Has Turret", pit["has_turret"] or "N/A")
            p3.metric("FUEL Capacity", int(pit["fuel_capacity"] or 0))
        else:
            p1.info("No pit report for this team yet.")
        if not match_data.empty:
            latest = match_data.iloc[-1]
            p4, p5, p6 = st.columns(3)
            p4.metric("Shooter Cadence (latest)", latest["shooter_cadence"])
            p5.metric("Shooter Accuracy (latest)", latest["shooter_accuracy"])
            p6.metric("Defense (latest)", latest["defensive_phase_summary"])

        if pit is not None and pit["robot_photo"] is not None:
            st.image(bytes(pit["robot_photo"]), caption=f"Team {team} (pit photo)", width="stretch")

        if match_data.empty:
            return
        st.subheader("FUEL scored per match")
        melted = match_data[["match_number", "auto_fuel_active_hub", "teleop_fuel_active_hub",
                             "teleop_fuel_inactive_hub"]].melt(id_vars="match_number", var_name="Period",
                                                               value_name="FUEL")
        melted["Period"] = melted["Period"].map({
            "auto_fuel_active_hub": "Auto (Active HUB)",
            "teleop_fuel_active_hub": "Teleop (Active HUB)",
            "teleop_fuel_inactive_hub": "Teleop (Inactive HUB)",
        })
        st.altair_chart(alt.Chart(melted).mark_line(point=True).encode(
            x=alt.X("match_number:Q", title="Match"), y=alt.Y("FUEL:Q", title="FUEL scored"),
            color="Period:N", tooltip=["match_number", "Period", "FUEL"],
        ).properties(height=350).interactive(), width="stretch")

        st.subheader("TOWER level per match")
        st.altair_chart(alt.Chart(match_data).mark_bar().encode(
            x=alt.X("match_number:O", title="Match"),
            y=alt.Y("tower_level_num:Q", title="Tower level", scale=alt.Scale(domain=[0, 3])),
            tooltip=["match_number", "tower_level_num", "scouter_name"],
        ).properties(height=200), width="stretch")

        notes = match_data[match_data["general_notes"].str.len() > 0]
        if not notes.empty:
            st.subheader("Scouter notes")
            st.dataframe(notes[["match_number", "scouter_name", "general_notes"]], hide_index=True, width="stretch")

    # ── Match predictor ──────────────────────────────────────────

    def match_predictor_tab(self):
        st.header("Match Predictor")
        st.markdown("Rough estimate from scouted averages. Small samples: treat it as a hint, not a forecast.")
        df = self.load_data()
        if df.empty:
            st.warning("No match scouting data for this event yet.")
            return
        teams = sorted(df["team_number"].tolist())
        if len(teams) < 6:
            st.warning(f"Need at least 6 scouted teams; have {len(teams)}.")
            return

        col1, col2 = st.columns(2)
        red = col1.multiselect("Red alliance", teams, max_selections=3, key="red")
        blue = col2.multiselect("Blue alliance", [t for t in teams if t not in red], max_selections=3, key="blue")
        if len(red) != 3 or len(blue) != 3:
            if red or blue:
                st.info("Pick exactly 3 teams per alliance.")
            return

        r, b = alliance_estimate(df, red), alliance_estimate(df, blue)
        st.markdown("---")
        for col, name, teams_, est in ((col1, "Red", red, r), (col2, "Blue", blue, b)):
            with col:
                st.subheader(name)
                for t in teams_:
                    row = df[df["team_number"] == t].iloc[0]
                    st.markdown(f"**{int(t)}:** Active HUB avg {row['Avg_Total_Active_Hub']:.1f}, "
                                f"Tower {row['Avg_Tower_Level']:.1f}, {int(row['Matches_Played'])} matches")
                st.metric("Estimated score", f"{est['score']:.1f}")
                st.metric("Active HUB FUEL", f"{est['hub']:.0f}")
                st.markdown(f"ENERGIZED RP likely: **{'Yes' if est['hub'] >= 100 else 'No'}** · "
                            f"SUPERCHARGED RP likely: **{'Yes' if est['hub'] >= 360 else 'No'}**")

        st.markdown("---")
        winner = "Red" if r["score"] > b["score"] else "Blue" if b["score"] > r["score"] else "Tie"
        st.subheader(f"Favoured: {winner}" if winner != "Tie" else "Too close to call")
        total = r["score"] + b["score"]
        r_pct = r["score"] / total * 100 if total > 0 else 50
        share = pd.DataFrame({"Alliance": ["Red", "Blue"], "Share": [r_pct, 100 - r_pct]})
        st.caption("Share of total estimated points. This is not a win probability.")
        st.altair_chart(alt.Chart(share).mark_bar().encode(
            x=alt.X("Share:Q", scale=alt.Scale(domain=[0, 100]), title="Share of estimated points (%)"),
            y=alt.Y("Alliance:N", title=""),
            color=alt.Color("Alliance:N", scale=alt.Scale(domain=["Red", "Blue"], range=["#ff4444", "#4477ff"]), legend=None),
            tooltip=["Alliance", alt.Tooltip("Share:Q", format=".1f")],
        ).properties(height=150), width="stretch")

    # ── Raw data ─────────────────────────────────────────────────

    def raw_data_tab(self):
        st.header("Raw Data")
        df = self.load_raw_data()
        pit = self.load_pre_scouting_data()
        if df.empty and pit.empty:
            st.warning("Nothing stored for this event yet.")
            return
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Match records", len(df))
        c2.metric("Teams", df["team_number"].nunique() if not df.empty else 0)
        c3.metric("Matches", df["match_number"].nunique() if not df.empty else 0)
        c4.metric("Pit reports", len(pit))
        if not df.empty:
            st.subheader("Match scouting")
            st.download_button("Download match CSV", df.to_csv(index=False),
                               f"match_scouting_{self.event_key}.csv", "text/csv")
            st.dataframe(df, width="stretch", hide_index=True)
        if not pit.empty:
            st.subheader("Pit scouting")
            pit = pit.assign(has_photo=pit["robot_photo"].notna()).drop(columns=["robot_photo"])
            st.download_button("Download pit CSV", pit.to_csv(index=False),
                               f"pit_scouting_{self.event_key}.csv", "text/csv")
            st.dataframe(pit, width="stretch", hide_index=True)

    # ── Match preview (TBA + Statbotics) ─────────────────────────

    def match_preview_tab(self):
        st.header("Match Preview & Strategy")
        st.markdown("Loads a qualification match from The Blue Alliance and shows EPA next to our scouting.")
        c1, c2 = st.columns(2)
        tba_event = c1.text_input("TBA event key", value=self.event_key, key="preview_event")
        match_num = c2.number_input("Qual match number", min_value=1, value=1, key="preview_match")

        if st.button("Load from TBA", type="primary"):
            red, blue, msg = tba_match(tba_event.strip().lower(), int(match_num), os.getenv("TBA_API_KEY", ""))
            st.session_state.preview = {"red": red, "blue": blue, "msg": msg}

        state = st.session_state.get("preview")
        if state is None:
            return
        if state["msg"]:
            st.warning(state["msg"])
        red, blue = state["red"], state["blue"]
        if not red or not blue:
            st.info("Enter the teams by hand instead.")
            m = st.columns(6)
            red = [m[i].number_input(f"Red {i + 1}", min_value=1, value=1, key=f"r{i}") for i in range(3)]
            blue = [m[i + 3].number_input(f"Blue {i + 1}", min_value=1, value=1, key=f"b{i}") for i in range(3)]
        else:
            st.success(f"Loaded match {int(match_num)} from TBA")
        self._render_match_preview([int(t) for t in red], [int(t) for t in blue])

    def _render_match_preview(self, red_teams, blue_teams):
        st.markdown("---")
        df, pit_df = self.load_data(), self.load_pre_scouting_data()
        col1, col2 = st.columns(2)
        for col, label, teams, bg, edge in ((col1, "RED ALLIANCE", red_teams, "#4a1212", "#ff4444"),
                                            (col2, "BLUE ALLIANCE", blue_teams, "#121a4a", "#4477ff")):
            with col:
                st.markdown(f"**{label}**")
                for t in teams:
                    st.markdown(
                        f"<div style='background:{bg};padding:12px;border-radius:8px;border-left:6px solid {edge};"
                        f"color:white;margin-bottom:12px'>{self._html_card(t, df, pit_df)}</div>",
                        unsafe_allow_html=True)

    def _html_card(self, t: int, df: pd.DataFrame, pit_df: pd.DataFrame) -> str:
        """Every value that came from a scouter or an API is escaped before going into HTML."""
        epa = statbotics_team(t, YEAR)["epa"]
        if epa == "N/A":
            prev = statbotics_team(t, YEAR - 1)["epa"]
            epa = f"{prev} ({YEAR - 1})" if prev != "N/A" else "N/A"
        scout = df[df["team_number"] == t].iloc[0] if not df.empty and t in df["team_number"].values else None
        pit = pit_df[pit_df["team_number"] == t].iloc[0] if not pit_df.empty and t in pit_df["team_number"].values else None
        e = html.escape
        drive = e(pit["drive_system"] or "Not scouted") if pit is not None else "Not scouted"
        trench = e(pit["can_traverse_trench"] or "Not scouted") if pit is not None else "Not scouted"
        hub = f"{scout['Avg_Total_Active_Hub']:.1f}" if scout is not None else "?"
        twr = f"{scout['Avg_Tower_Level']:.1f}" if scout is not None else "?"
        note = "" if scout is not None else "<br><i style='font-size:.8em'>No match data collected yet.</i>"
        return (f"<b style='font-size:1.3em'>Team {int(t)}</b> <span style='float:right;color:#aaa'>EPA: {e(str(epa))}</span>"
                f"<br><br><b>Avg scored:</b> {hub} HUB | Tower lvl {twr}<br><b>Drive:</b> {drive} | "
                f"<b>Under trench:</b> {trench}{note}")

    # ── Assignments ──────────────────────────────────────────────

    def assignments_tab(self):
        st.header("Assignments")
        st.markdown("Assign robots to scouters for this event and track who has submitted.")
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Add scouter")
            new = st.text_input("Scouter name", max_chars=50)
            if st.button("Add scouter", type="primary") and new.strip():
                name = " ".join(new.split()).lower()
                self.execute("INSERT INTO scouters (name) VALUES (%s) ON CONFLICT DO NOTHING", (name,))
                st.success(f"Added {name}")

        with col2:
            st.subheader("Assign robot")
            scouters = self.query("SELECT name FROM scouters ORDER BY name")
            if scouters.empty:
                st.info("Add a scouter first.")
            else:
                who = st.selectbox("Scouter", scouters["name"].tolist())
                a, b = st.columns(2)
                match = a.number_input("Match", min_value=1, value=1)
                team = b.number_input("Team", min_value=1, value=1)
                if st.button("Assign"):
                    self.execute("""
                        INSERT INTO scouter_assignments (event_key, scouter_name, match_number, team_number)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (event_key, match_number, team_number) DO UPDATE SET scouter_name = EXCLUDED.scouter_name
                    """, (self.event_key, who, int(match), int(team)))
                    st.success(f"Match {int(match)}, team {int(team)} → {who}")

        st.markdown("---")
        st.subheader("Progress")
        a_df = self.query("""
            SELECT a.scouter_name, a.match_number, a.team_number,
                   CASE WHEN EXISTS (SELECT 1 FROM match_scouting s
                                     WHERE s.event_key = a.event_key AND s.match_number = a.match_number
                                       AND s.team_number = a.team_number AND s.scouter_name = a.scouter_name)
                        THEN 'Done' ELSE 'Pending' END AS status
            FROM scouter_assignments a
            WHERE a.event_key = %s
            ORDER BY a.match_number, a.team_number
        """, (self.event_key,))
        if a_df.empty:
            st.info("No assignments for this event yet.")
            return
        st.dataframe(a_df, width="stretch", hide_index=True)
        done = (a_df.assign(done=a_df["status"] == "Done").groupby("scouter_name")["done"].mean() * 100).round(1)
        st.write("**Completion rate**")
        st.dataframe(done.rename("Completion %").reset_index().rename(columns={"scouter_name": "Scouter"}),
                     width="stretch", hide_index=True)


# ── Pure helpers (unit-tested) ───────────────────────────────────

def alliance_estimate(df: pd.DataFrame, teams) -> dict:
    rows = df[df["team_number"].isin(teams)]
    hub = rows["Avg_Total_Active_Hub"].sum()
    tower = rows["Avg_Tower_Level"].sum()
    fouls = rows["Avg_Foul_Points"].sum()
    # Rough REBUILT scoring: active-hub FUEL + tower contribution - foul points given away
    return {"score": hub + tower * 15 - fouls, "hub": hub, "tower": tower, "fouls": fouls}


@st.cache_data(ttl=3600, show_spinner=False)
def statbotics_team(team: int, year: int) -> dict:
    out = {"name": "Unknown team", "location": "Unknown location", "epa": "N/A", "rank": "N/A"}
    try:
        res = requests.get(f"https://api.statbotics.io/v3/team_year/{int(team)}/{int(year)}", timeout=3)
        if res.status_code != 200:
            return out
        data = res.json()
        out["name"] = data.get("name") or out["name"]
        out["location"] = ", ".join(p for p in (data.get("state"), data.get("country")) if p) or out["location"]
        epa = (data.get("epa") or {}).get("total_points", {}).get("mean") or 0
        if epa > 0:
            out["epa"] = round(epa, 1)
        rank = (data.get("epa") or {}).get("ranks", {}).get("total", {}).get("rank") or 0
        if rank > 0:
            out["rank"] = f"#{rank}"
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return out


@st.cache_data(ttl=120, show_spinner=False)
def tba_match(event: str, match_num: int, api_key: str):
    """Returns (red_teams, blue_teams, message). Empty lists mean 'enter them by hand'."""
    if not api_key:
        return [], [], "TBA_API_KEY is not set on the server, so the schedule cannot be loaded."
    try:
        resp = requests.get(f"https://www.thebluealliance.com/api/v3/match/{event}_qm{match_num}",
                            headers={"X-TBA-Auth-Key": api_key}, timeout=5)
    except requests.RequestException as e:
        return [], [], f"Could not reach TBA: {e}"
    if resp.status_code == 200:
        a = resp.json()["alliances"]
        teams = lambda side: [int(k.removeprefix("frc")) for k in a[side]["team_keys"]]
        return teams("red"), teams("blue"), ""
    if resp.status_code == 401:
        return [], [], "TBA rejected the API key (401)."
    if resp.status_code == 404:
        return [], [], f"TBA has no match {match_num} for {event}; the schedule may not be published yet."
    return [], [], f"TBA request failed ({resp.status_code})."


def main():
    st.set_page_config(page_title="FRC Scouting Dashboard", layout="wide", initial_sidebar_state="expanded")
    st.title("FRC Scouting Dashboard")

    base = ScoutingDashboard()
    events = base.events()
    event = st.sidebar.selectbox("Event", events, index=events.index(base.event_key))
    dash = ScoutingDashboard(event_key=event)
    st.sidebar.markdown("---")
    st.sidebar.markdown("Made by Thalia")

    tabs = st.tabs(["Pick List", "Team Analysis", "Match Predictor", "Match Preview", "Raw Data", "Assignments"])
    with tabs[0]: dash.pick_list_formulation_tab()
    with tabs[1]: dash.team_analysis_tab()
    with tabs[2]: dash.match_predictor_tab()
    with tabs[3]: dash.match_preview_tab()
    with tabs[4]: dash.raw_data_tab()
    with tabs[5]: dash.assignments_tab()


if __name__ == "__main__":
    main()
