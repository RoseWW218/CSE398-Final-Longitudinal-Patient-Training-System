"""Side-by-side comparison of sessions that started from the same state.

The proposal calls for the app to "preserve both attempts and present
their feedback, scores, and patient reactions side by side" so students
can compare different communication approaches from the same starting
conditions.

Sessions are grouped by their ``starting_state_id`` (the state snapshot
they picked up from). The initial snapshot is almost always the most
interesting baseline to compare on, since reset attempts all fork from
it, but any snapshot shared by multiple sessions is comparable.
"""

from collections import defaultdict

import pandas as pd
import streamlit as st

from sessions import list_sessions, get_session, SESSION_TYPE_RESET
from states import get_snapshot, get_initial_snapshot


def render_comparison(username, patient):
    st.header(f"Reset Attempt Comparison — {patient['name']}")
    st.caption(
        "Compare counseling attempts that started from the same patient "
        "state. Reset attempts always fork from the saved initial state."
    )

    sessions = list_sessions(username, patient["id"])
    if not sessions:
        st.info("No completed sessions yet. Nothing to compare.")
        return

    # Group sessions by the state snapshot they picked up from. Sessions
    # from before this feature shipped have no starting_state_id; we
    # skip them for comparison, since we can't guarantee the baseline.
    groups = defaultdict(list)
    for record in sessions:
        sid = record.get("starting_state_id")
        if sid is not None:
            groups[sid].append(record)

    comparable_groups = {
        sid: records
        for sid, records in groups.items()
        if len(records) >= 2
    }

    if not comparable_groups:
        st.info(
            "No baseline has two or more attempts yet. "
            "Try the same patient again using "
            "**Reset and retry from initial** to create a second attempt."
        )

        # Show what's there anyway, so students know what exists.
        with st.expander("All recorded attempts"):
            for record in sessions:
                st.markdown(
                    f"- Session #{record['id']} "
                    f"({record.get('session_type') or 'continuous'}) — "
                    f"{record['created_at']} (UTC)"
                )
        return

    baseline_labels = {}
    for sid in comparable_groups:
        snapshot = get_snapshot(username, sid)
        if snapshot is None:
            baseline_labels[sid] = f"Snapshot #{sid}"
        elif snapshot.get("is_initial"):
            baseline_labels[sid] = f"Initial state (snapshot #{sid})"
        else:
            baseline_labels[sid] = (
                f"After session #{snapshot.get('session_id')} "
                f"(snapshot #{sid})"
            )

    selected_sid = st.selectbox(
        "Baseline to compare from",
        list(comparable_groups),
        format_func=lambda sid: baseline_labels[sid],
    )

    baseline = get_snapshot(username, selected_sid)
    if baseline is None:
        baseline = get_initial_snapshot(username, patient["id"])

    if baseline is not None:
        with st.expander("Baseline state", expanded=True):
            col1, col2, col3 = st.columns(3)
            col1.metric("Anxiety", f"{baseline['anxiety']:.1f}")
            col2.metric("Trust", f"{baseline['trust']:.1f}")
            col3.metric("Willingness", f"{baseline['willingness']:.1f}")

            if baseline["disclosures"]:
                st.markdown("**Previously disclosed:**")
                for item in baseline["disclosures"]:
                    st.markdown(f"- {item}")
            if baseline["unresolved"]:
                st.markdown("**Unresolved concerns:**")
                for item in baseline["unresolved"]:
                    st.markdown(f"- {item}")

    attempts = comparable_groups[selected_sid]
    _render_attempt_columns(username, attempts, baseline)


def _render_attempt_columns(username, attempts, baseline):
    st.subheader("Attempts")

    columns = st.columns(len(attempts))
    for column, record in zip(columns, attempts):
        session_detail = get_session(username, record["id"])
        if session_detail is None:
            continue

        with column:
            type_label = (
                "Reset attempt"
                if record.get("session_type") == SESSION_TYPE_RESET
                else "Continuous"
            )
            st.markdown(f"### Session #{record['id']}")
            st.caption(f"{type_label} · {record['created_at']} (UTC)")

            overall = record.get("overall_score")
            st.metric(
                "Overall",
                "N/A" if overall is None else f"{overall} / 5",
            )

            ending = (
                None
                if record.get("ending_state_id") is None
                else _delta_metrics(baseline, record, username)
            )
            if ending is not None:
                st.markdown("**State change from baseline:**")
                st.dataframe(ending, use_container_width=True, hide_index=True)

            scores = record.get("scores")
            if scores:
                st.markdown("**Dimension scores:**")
                rows = [
                    {
                        "Dimension": key.replace("_", " ").capitalize(),
                        "Score": "N/A" if value is None else f"{value}/5",
                    }
                    for key, value in scores.items()
                ]
                st.dataframe(
                    pd.DataFrame(rows),
                    use_container_width=True,
                    hide_index=True,
                )

            with st.expander("Summary"):
                if session_detail.get("summary"):
                    st.markdown(session_detail["summary"])
                else:
                    st.info("No summary.")

            with st.expander("Feedback"):
                if session_detail.get("feedback"):
                    st.markdown(session_detail["feedback"])
                else:
                    st.info("No feedback.")

            with st.expander("Transcript excerpt"):
                _render_transcript_excerpt(session_detail["messages"])


def _delta_metrics(baseline, record, username):
    ending = get_snapshot(username, record.get("ending_state_id"))
    if ending is None or baseline is None:
        return None

    def _arrow(delta):
        if delta > 0.05:
            return f"+{delta:.1f} ↑"
        if delta < -0.05:
            return f"{delta:.1f} ↓"
        return "±0.0"

    rows = []
    for dim in ("anxiety", "trust", "willingness"):
        rows.append(
            {
                "Dimension": dim.capitalize(),
                "Baseline": f"{baseline[dim]:.1f}",
                "Ending": f"{ending[dim]:.1f}",
                "Change": _arrow(ending[dim] - baseline[dim]),
            }
        )
    return pd.DataFrame(rows)


def _render_transcript_excerpt(messages, limit=6):
    if not messages:
        st.info("No messages.")
        return
    for message in messages[:limit]:
        role = "Counselor" if message["role"] == "user" else "Patient"
        snippet = message["content"]
        if len(snippet) > 220:
            snippet = snippet[:220].rstrip() + "…"
        st.markdown(f"**{role}:** {snippet}")

    if len(messages) > limit:
        st.caption(f"…and {len(messages) - limit} more message(s).")
