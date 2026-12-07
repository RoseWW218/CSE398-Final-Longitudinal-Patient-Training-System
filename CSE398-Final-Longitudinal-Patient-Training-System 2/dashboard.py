"""Long-term training progress dashboard.

Renders per-patient charts of overall counselor score and the three
simulated patient state dimensions over time. Continuous sessions and
reset attempts are plotted in visually distinct ways:

  - Overall score: a connected line through continuous sessions only;
    reset attempts are drawn as diamond scatter points, never joined to
    the line.
  - Per-dimension state: one connected line per dimension through the
    initial snapshot and the continuous ending snapshots only; reset
    attempts are drawn as open diamond markers at their ending value,
    with no line segments joining them. This prevents the chart from
    implying that a patient's state moved continuously between a reset
    attempt and a later continuous session.

Depends on plotly for multi-series line charts; falls back to
``st.line_chart`` if plotly is unavailable in the environment.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from sessions import list_sessions, get_session, SESSION_TYPE_RESET, SESSION_TYPE_CONTINUOUS
from states import list_snapshots_for_patient

try:
    import plotly.graph_objects as go

    HAS_PLOTLY = True
except ImportError:  # pragma: no cover - environment fallback
    HAS_PLOTLY = False


def render_dashboard(username, patient):
    st.header(f"Training Dashboard — {patient['name']}")
    st.caption(
        "Communication scores and simulated patient states over time. "
        "Continuous sessions are joined by a line to show the main "
        "training trajectory; reset attempts are plotted as individual "
        "points that branch from the saved initial state and do not "
        "feed back into the main line."
    )

    sessions = list_sessions(username, patient["id"])
    snapshots = list_snapshots_for_patient(username, patient["id"])

    if not sessions:
        st.info(
            "No completed sessions yet. Start a session and generate "
            "feedback to populate the dashboard."
        )
        return

    scored_df = _build_scores_frame(sessions)
    state_frames = _build_state_frames(sessions, snapshots)

    _render_score_chart(scored_df)
    st.divider()
    _render_state_chart(*state_frames)
    st.divider()
    _render_session_table(sessions, username)


def _build_scores_frame(sessions):
    rows = []
    for record in reversed(sessions):  # oldest → newest for the chart
        rows.append(
            {
                "session_id": record["id"],
                "created_at": record["created_at"],
                "overall_score": record.get("overall_score"),
                "session_type": record.get("session_type") or SESSION_TYPE_CONTINUOUS,
            }
        )
    return pd.DataFrame(rows)


def _build_state_frames(sessions, snapshots):
    """Return (continuous_df, reset_df) for the state chart.

    The continuous frame starts with the OLDEST initial snapshot
    (so the x-axis begins at the true baseline) and then adds the
    ending snapshot of each continuous session in session order. The
    reset frame carries one row per reset attempt with its ending
    snapshot; no line will ever join two rows in it.
    """
    snapshot_by_id = {s["id"]: s for s in snapshots}

    # Earliest initial snapshot anchors the baseline on the x-axis.
    initials = [s for s in snapshots if s["is_initial"]]
    oldest_initial = min(initials, key=lambda s: s["id"]) if initials else None

    continuous_rows = []
    if oldest_initial is not None:
        continuous_rows.append(
            {
                "label": "Initial",
                "order": 0,
                "anxiety": oldest_initial["anxiety"],
                "trust": oldest_initial["trust"],
                "willingness": oldest_initial["willingness"],
            }
        )

    reset_rows = []
    order = 1
    for record in reversed(sessions):  # oldest → newest by session id
        ending = snapshot_by_id.get(record.get("ending_state_id"))
        if ending is None:
            continue

        session_type = record.get("session_type") or SESSION_TYPE_CONTINUOUS
        row = {
            "label": f"#{record['id']}",
            "order": order,
            "anxiety": ending["anxiety"],
            "trust": ending["trust"],
            "willingness": ending["willingness"],
        }

        if session_type == SESSION_TYPE_RESET:
            reset_rows.append(row)
        else:
            continuous_rows.append(row)

        order += 1

    return pd.DataFrame(continuous_rows), pd.DataFrame(reset_rows)


def _render_score_chart(df):
    st.subheader("Overall Counselor Score")

    scored = df[df["overall_score"].notna()].copy()
    if scored.empty:
        st.info(
            "No sessions have a numeric overall score yet. "
            "Generate feedback for a saved session to add one."
        )
        return

    scored["label"] = scored["session_id"].apply(lambda sid: f"#{sid}")

    if HAS_PLOTLY:
        fig = go.Figure()

        continuous = scored[scored["session_type"] == SESSION_TYPE_CONTINUOUS]
        reset = scored[scored["session_type"] == SESSION_TYPE_RESET]

        if not continuous.empty:
            fig.add_trace(
                go.Scatter(
                    x=continuous["label"],
                    y=continuous["overall_score"],
                    mode="lines+markers",
                    name="Continuous",
                    line={"color": "#2563eb", "width": 2},
                    marker={"size": 10},
                )
            )

        if not reset.empty:
            fig.add_trace(
                go.Scatter(
                    x=reset["label"],
                    y=reset["overall_score"],
                    mode="markers",
                    name="Reset attempt",
                    marker={
                        "color": "#f97316",
                        "size": 12,
                        "symbol": "diamond",
                    },
                )
            )

        fig.update_layout(
            yaxis={"range": [1, 5], "title": "Overall score (1–5)"},
            xaxis={"title": "Session"},
            height=360,
            margin={"l": 40, "r": 20, "t": 20, "b": 40},
            legend={"orientation": "h", "y": -0.2},
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.line_chart(
            scored.set_index("label")[["overall_score"]],
        )


def _render_state_chart(continuous_df, reset_df):
    st.subheader("Simulated Patient State Over Time")

    if continuous_df.empty and reset_df.empty:
        st.info("No state snapshots recorded yet.")
        return

    if HAS_PLOTLY:
        fig = go.Figure()

        colors = {
            "anxiety": "#dc2626",
            "trust": "#16a34a",
            "willingness": "#2563eb",
        }

        # Continuous lines ---------------------------------------------
        if not continuous_df.empty:
            for dim in ("anxiety", "trust", "willingness"):
                fig.add_trace(
                    go.Scatter(
                        x=continuous_df["label"],
                        y=continuous_df[dim],
                        mode="lines+markers",
                        name=f"{dim.capitalize()} (continuous)",
                        line={"color": colors[dim], "width": 2},
                        marker={"size": 8},
                    )
                )

        # Reset-attempt scatter ----------------------------------------
        if not reset_df.empty:
            for dim in ("anxiety", "trust", "willingness"):
                fig.add_trace(
                    go.Scatter(
                        x=reset_df["label"],
                        y=reset_df[dim],
                        mode="markers",
                        name=f"{dim.capitalize()} (reset)",
                        marker={
                            "color": colors[dim],
                            "size": 11,
                            "symbol": "diamond-open",
                            "line": {"color": colors[dim], "width": 2},
                        },
                    )
                )

        fig.update_layout(
            yaxis={"range": [0, 10.5], "title": "State value (0–10)"},
            xaxis={"title": "Session"},
            height=380,
            margin={"l": 40, "r": 20, "t": 20, "b": 40},
            legend={"orientation": "h", "y": -0.25},
        )
        st.plotly_chart(fig, use_container_width=True)

    else:
        # Fallback: show the continuous track only; reset attempts
        # would otherwise be joined by st.line_chart.
        if not continuous_df.empty:
            st.line_chart(
                continuous_df.set_index("label")[["anxiety", "trust", "willingness"]],
            )
        if not reset_df.empty:
            st.caption("Reset attempts (not connected to the continuous track):")
            st.dataframe(
                reset_df[["label", "anxiety", "trust", "willingness"]],
                use_container_width=True,
                hide_index=True,
            )


def _render_session_table(sessions, username):
    st.subheader("Session History")

    rows = []
    for record in sessions:
        type_label = (
            "Reset attempt"
            if (record.get("session_type") or "") == SESSION_TYPE_RESET
            else "Continuous"
        )
        rows.append(
            {
                "ID": record["id"],
                "Type": type_label,
                "Created (UTC)": record["created_at"],
                "Overall": (
                    "N/A"
                    if record.get("overall_score") is None
                    else f"{record['overall_score']} / 5"
                ),
                "Has summary": "✓" if (record.get("summary") or "").strip() else "—",
                "Has feedback": "✓" if (record.get("feedback") or "").strip() else "—",
            }
        )

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    session_ids = [record["id"] for record in sessions]
    if not session_ids:
        return

    selected_id = st.selectbox(
        "Open a session to review summary and feedback",
        session_ids,
        format_func=lambda sid: f"Session #{sid}",
        key="dashboard_session_pick",
    )

    saved = get_session(username, selected_id)
    if saved is None:
        return

    summary_tab, feedback_tab, transcript_tab = st.tabs(
        ["Summary", "Feedback", "Transcript"]
    )

    with summary_tab:
        if saved.get("summary"):
            st.markdown(saved["summary"])
        else:
            st.info("No summary generated for this session.")

    with feedback_tab:
        if saved.get("feedback"):
            st.markdown(saved["feedback"])
        else:
            st.info("No feedback generated for this session.")

    with transcript_tab:
        for message in saved["messages"]:
            role = "Counselor" if message["role"] == "user" else "Patient"
            st.markdown(f"**{role}:** {message['content']}")
