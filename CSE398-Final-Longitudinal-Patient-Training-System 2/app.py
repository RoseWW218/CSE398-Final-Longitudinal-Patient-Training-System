"""Longitudinal Simulated Patient Training System.

Extends the Lab 3B Mental Health Training App with four new features
from the class proposal:

1. Dynamic patient state updates (anxiety / trust / willingness) with
   bounded per-session changes.
2. Cross-session memory: disclosures and unresolved concerns persist
   and are injected into the next session's patient prompt.
3. Initial-state reset and retry comparison: users can start a fresh
   attempt from the saved initial scenario and compare attempts.
4. Long-term training progress dashboard with per-dimension trend
   charts.
"""

import streamlit as st

from llm import (
    patient_reply,
    session_feedback,
    session_summary,
    update_patient_state,
    suggest_initial_state,
)
from auth import require_login
from patients import (
    PRESET_PATIENTS,
    DEFAULT_INITIAL_STATE,
    create_patient,
    get_patient,
    list_patients,
    update_initial_state,
)
from sessions import (
    save_session,
    update_session_feedback,
    list_sessions,
    get_session,
    update_session_summary,
    update_session_ending_state,
    latest_continuous_session,
    SESSION_TYPE_CONTINUOUS,
    SESSION_TYPE_RESET,
)
from states import (
    create_initial_snapshot,
    get_initial_snapshot,
    get_latest_continuous_snapshot,
    get_snapshot,
    create_session_snapshot,
    set_new_initial_snapshot,
)
from dashboard import render_dashboard
from comparison import render_comparison


st.set_page_config(
    page_title="Counseling Training App",
    page_icon="💬",
    layout="wide",
)

st.title("Counseling Training App")
st.write(
    "Practice counseling skills through repeated sessions "
    "with simulated patients that remember how you spoke to them."
)
st.caption("For educational practice only. All patient profiles are fictional.")

username = require_login()


# ---------------------------------------------------------------------------
# Session-state defaults
# ---------------------------------------------------------------------------

if "page" not in st.session_state:
    st.session_state.page = "home"

st.session_state.setdefault("active_patient_id", None)
st.session_state.setdefault("messages", [])
st.session_state.setdefault("session_ended", False)
st.session_state.setdefault("saved_session_id", None)
st.session_state.setdefault("feedback", None)
st.session_state.setdefault("starting_state_id", None)
st.session_state.setdefault("active_session_type", SESSION_TYPE_CONTINUOUS)
st.session_state.setdefault("ending_snapshot", None)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def show_profile(patient):
    st.subheader(patient["name"])

    col1, col2, col3 = st.columns(3)
    col1.write(f"**Gender:** {patient['gender']}")
    col2.write(f"**Age group:** {patient['age_group']}")
    col3.write(f"**Ethnicity:** {patient['ethnicity']}")

    st.write("**Main concern:**", patient["concern"])
    st.write("**Background:**", patient["background"])
    st.write("**Communication style:**", patient["communication_style"])
    st.write("**Key symptoms:**", patient["key_symptoms"])


def show_state_card(snapshot, title="Current State"):
    """Render the three state values as metrics."""
    st.markdown(f"**{title}**")
    col1, col2, col3 = st.columns(3)
    col1.metric("Anxiety (0–10)", f"{snapshot['anxiety']:.1f}")
    col2.metric("Trust (0–10)", f"{snapshot['trust']:.1f}")
    col3.metric("Willingness (0–10)", f"{snapshot['willingness']:.1f}")


def show_memory_card(snapshot, expanded=False):
    """Render disclosures and unresolved concerns from a snapshot."""
    disclosures = snapshot.get("disclosures", [])
    unresolved = snapshot.get("unresolved", [])

    if not disclosures and not unresolved:
        return

    with st.expander("Cross-session memory carried into this session", expanded=expanded):
        if disclosures:
            st.markdown("**Important disclosures so far:**")
            for item in disclosures:
                st.markdown(f"- {item}")
        if unresolved:
            st.markdown("**Unresolved concerns:**")
            for item in unresolved:
                st.markdown(f"- {item}")


def initial_state_sliders(prefix, defaults):
    """Three sliders on the 0-10 scale used anywhere initial state is set."""
    col1, col2, col3 = st.columns(3)
    anxiety = col1.slider(
        "Initial anxiety",
        0.0,
        10.0,
        float(defaults.get("initial_anxiety", 5.0)),
        0.5,
        key=f"{prefix}_initial_anxiety",
        help="How anxious the patient feels at the first session (0 = very calm, 10 = highly anxious).",
    )
    trust = col2.slider(
        "Initial trust in counselor",
        0.0,
        10.0,
        float(defaults.get("initial_trust", 3.0)),
        0.5,
        key=f"{prefix}_initial_trust",
        help="How much the patient trusts the counselor to begin with (0 = very guarded, 10 = very trusting).",
    )
    willingness = col3.slider(
        "Initial willingness to communicate",
        0.0,
        10.0,
        float(defaults.get("initial_willingness", 3.0)),
        0.5,
        key=f"{prefix}_initial_willingness",
        help="How openly the patient shares to begin with (0 = very reluctant, 10 = very open).",
    )
    return anxiety, trust, willingness


def explain_exception(prefix, exc):
    """Map common API errors to friendly messages, log the raw exception."""
    error_code = getattr(exc, "code", None)
    if str(error_code) == "429":
        st.error(
            f"{prefix}: the model's API quota or rate limit has been "
            "reached. Please try again later."
        )
    elif str(error_code) == "503":
        st.error(
            f"{prefix}: the model is temporarily unavailable. "
            "Please try again later."
        )
    else:
        st.error(
            f"{prefix} failed: {type(exc).__name__}. "
            "See terminal for details."
        )
    print(f"{prefix} failed:", type(exc).__name__, str(exc))


def navigate(page, **extra):
    st.session_state.page = page
    for key, value in extra.items():
        st.session_state[key] = value
    st.rerun()


def reset_chat_state():
    st.session_state.messages = []
    st.session_state.session_ended = False
    st.session_state.saved_session_id = None
    st.session_state.feedback = None
    st.session_state.starting_state_id = None
    st.session_state.ending_snapshot = None


def _render_saved_session(username, patient, record):
    """Render the tabbed view of one archived session.

    Called from the "Previous Sessions" expander in the Saved Patients
    tab. Defined here (above the routing block) so the elif for the
    "patients" page can call it at runtime.
    """
    saved = get_session(username, record["id"])
    if saved is None:
        st.info("Session record not available.")
        return

    record_tab, summary_tab, feedback_tab, state_tab = st.tabs(
        ["Conversation Record", "Summary", "Feedback", "State Change"]
    )

    with record_tab:
        for message in saved["messages"]:
            role = "Counselor" if message["role"] == "user" else "Patient"
            st.markdown(f"**{role}:** {message['content']}")

    with summary_tab:
        if saved.get("summary"):
            st.markdown(saved["summary"])
        else:
            if st.button(
                "Generate Summary for This Session",
                key=f"saved_summary_{saved['id']}",
            ):
                try:
                    with st.spinner("Preparing your session summary..."):
                        summary = session_summary(patient, saved["messages"])
                    update_session_summary(
                        username=username,
                        session_id=saved["id"],
                        summary=summary,
                    )
                    st.rerun()
                except Exception as exc:
                    explain_exception("Summary generation", exc)

    with feedback_tab:
        if saved.get("feedback"):
            st.markdown(saved["feedback"])
            if saved.get("overall_score") is not None:
                st.caption(
                    f"Overall score stored for this session: "
                    f"{saved['overall_score']} / 5"
                )

            # Independent retry entry for the state step.
            if saved.get("ending_state_id") is None:
                st.warning(
                    "Feedback is saved but the patient state update was "
                    "not completed for this session."
                )
                if st.button(
                    "Retry state update",
                    key=f"saved_retry_state_{saved['id']}",
                ):
                    try:
                        starting_snapshot = get_snapshot(
                            username, saved.get("starting_state_id")
                        )
                        if starting_snapshot is None:
                            starting_snapshot = get_initial_snapshot(
                                username, patient["id"]
                            )

                        # Re-run the feedback call so the state model
                        # has the structured scores to reason about;
                        # we do not re-persist the feedback itself.
                        feedback_for_state = {
                            "scores": saved.get("scores") or {},
                            "overview": "",
                        }
                        run_state_update_only(
                            patient=patient,
                            messages=saved["messages"],
                            session_id=saved["id"],
                            starting_snapshot=starting_snapshot,
                            session_type=saved.get("session_type") or SESSION_TYPE_CONTINUOUS,
                            feedback=feedback_for_state,
                        )
                        st.rerun()
                    except Exception as exc:
                        explain_exception("Patient state update", exc)
        elif any(m["role"] == "user" for m in saved["messages"]):
            if st.button(
                "Generate Feedback for This Session",
                key=f"saved_feedback_{saved['id']}",
            ):
                try:
                    starting_snapshot = get_snapshot(
                        username, saved.get("starting_state_id")
                    )
                    if starting_snapshot is None:
                        # Session from before this feature shipped — use
                        # the current initial snapshot so the state update
                        # still has a baseline to reason about.
                        starting_snapshot = get_initial_snapshot(
                            username, patient["id"]
                        )

                    run_feedback_and_state_update(
                        patient=patient,
                        messages=saved["messages"],
                        session_id=saved["id"],
                        starting_snapshot=starting_snapshot,
                        session_type=saved.get("session_type") or SESSION_TYPE_CONTINUOUS,
                    )
                    st.rerun()
                except Exception as exc:
                    explain_exception("Feedback generation", exc)
        else:
            st.info("No counselor responses in this session; no feedback to generate.")

    with state_tab:
        starting = get_snapshot(username, saved.get("starting_state_id"))
        ending = get_snapshot(username, saved.get("ending_state_id"))

        if starting is None and ending is None:
            st.info(
                "No state snapshots recorded for this session "
                "(it may predate the state-tracking feature)."
            )
        else:
            col1, col2 = st.columns(2)
            with col1:
                if starting is not None:
                    show_state_card(starting, title="Starting state")
            with col2:
                if ending is not None:
                    show_state_card(ending, title="Ending state")

            if ending is not None and ending.get("unresolved"):
                st.markdown("**Still unresolved after this session:**")
                for item in ending["unresolved"]:
                    st.markdown(f"- {item}")

            if ending is not None:
                render_state_evidence(ending)


def run_feedback_only(*, patient, messages, session_id):
    """Generate feedback and persist it. Returns feedback dict.

    Separated from state update so the state step can be retried
    independently when it fails on its own.
    """
    with st.spinner("Preparing your feedback report..."):
        feedback = session_feedback(patient, messages)

    update_session_feedback(
        username=username,
        session_id=session_id,
        feedback=feedback["markdown"],
        scores=feedback["scores"],
        overall_score=feedback["overall_score"],
    )
    return feedback


def run_state_update_only(
    *,
    patient,
    messages,
    session_id,
    starting_snapshot,
    session_type,
    feedback,
    existing_ending_state_id=None,
):
    """Infer the state change and persist a new ending snapshot.

    Idempotent: if ``existing_ending_state_id`` is supplied the caller
    has already decided that a prior snapshot should be replaced, so the
    new snapshot takes over the session's ending_state_id. Otherwise a
    fresh snapshot is appended and linked.

    Returns the new ending snapshot (dict) or None on failure. The
    caller handles messaging on exceptions via ``explain_exception``.
    """
    with st.spinner("Updating patient state..."):
        state_update = update_patient_state(
            patient=patient,
            previous_state=starting_snapshot,
            messages=messages,
            feedback=feedback,
        )

    ending_snapshot_id = create_session_snapshot(
        username=username,
        patient_id=patient["id"],
        session_id=session_id,
        previous_snapshot=starting_snapshot,
        deltas=state_update["deltas"],
        new_disclosures=state_update["new_disclosures"],
        new_unresolved=state_update["unresolved_concerns"],
        origin=session_type,
        evidence=state_update["evidence"],
    )
    update_session_ending_state(
        username=username,
        session_id=session_id,
        ending_state_id=ending_snapshot_id,
    )
    return get_snapshot(username, ending_snapshot_id)


def run_feedback_and_state_update(
    *,
    patient,
    messages,
    session_id,
    starting_snapshot,
    session_type,
):
    """Generate feedback, persist it, update patient state. Returns feedback dict.

    Thin wrapper around the two split-out functions above; kept because
    both the chat end-of-session flow and the "Generate Feedback" button
    in Previous Sessions want both steps in one go.
    """
    feedback = run_feedback_only(
        patient=patient, messages=messages, session_id=session_id
    )

    try:
        st.session_state.ending_snapshot = run_state_update_only(
            patient=patient,
            messages=messages,
            session_id=session_id,
            starting_snapshot=starting_snapshot,
            session_type=session_type,
            feedback=feedback,
        )
    except Exception as exc:
        explain_exception("Patient state update", exc)
        st.session_state.ending_snapshot = None
        st.warning(
            "Feedback was saved, but the patient state could not be "
            "updated this time. Use the **Retry state update** button "
            "in Previous Sessions when ready."
        )

    return feedback


def render_state_evidence(snapshot):
    """Shared widget for displaying the per-dimension justification."""
    evidence = snapshot.get("evidence") or {}
    if not any((evidence.get(k) or "").strip() for k in ("anxiety", "trust", "willingness")):
        return

    with st.expander("Why these numbers moved (model's reasoning)"):
        for dim_key, dim_label in (
            ("anxiety", "Anxiety"),
            ("trust", "Trust"),
            ("willingness", "Willingness"),
        ):
            note = (evidence.get(dim_key) or "").strip()
            if note:
                st.markdown(f"- **{dim_label}:** {note}")


# ---------------------------------------------------------------------------
# HOME
# ---------------------------------------------------------------------------

if st.session_state.page == "home":
    st.subheader(f"Welcome, {username}")

    col1, col2 = st.columns(2)

    with col1:
        if st.button("Real Patients", use_container_width=True):
            st.info("The real-patient section is not configured yet.")

    with col2:
        if st.button("Simulated Patients", use_container_width=True):
            navigate("patients")


# ---------------------------------------------------------------------------
# PATIENTS: preset / create / saved
# ---------------------------------------------------------------------------

elif st.session_state.page == "patients":
    if st.button("← Back to Home"):
        navigate("home")

    st.header("Simulated Patients")

    notice = st.session_state.pop("patient_notice", None)
    if notice:
        st.success(notice)

    preset_tab, custom_tab, existing_tab = st.tabs(
        ["Preset Patients", "Create a Patient", "Saved Patients"]
    )

    # --- Preset ----------------------------------------------------------
    with preset_tab:
        st.write(
            "Choose a fictional patient adapted from the assignment examples. "
            "Preset patients carry a fixed initial state so repeated resets "
            "always rewind to the same baseline."
        )

        selected_preset = st.selectbox(
            "Patient persona",
            list(PRESET_PATIENTS),
        )

        profile = PRESET_PATIENTS[selected_preset]
        show_profile(profile)

        st.markdown("**Fixed initial state for this preset:**")
        col1, col2, col3 = st.columns(3)
        col1.metric("Anxiety", f"{profile['initial_anxiety']:.1f}")
        col2.metric("Trust", f"{profile['initial_trust']:.1f}")
        col3.metric("Willingness", f"{profile['initial_willingness']:.1f}")
        st.caption(
            "These values are intentionally fixed so classmates can "
            "compare their attempts starting from identical conditions."
        )

        if st.button("Save This Patient", key="save_preset"):
            new_id = create_patient(username=username, **profile)
            patient = get_patient(username, new_id)
            create_initial_snapshot(username, patient)
            st.session_state.patient_notice = (
                f"{profile['name']} saved. Open the Saved Patients tab "
                "to begin a session."
            )
            st.rerun()

    # --- Custom ----------------------------------------------------------
    with custom_tab:
        st.write("Create your own fictional patient.")

        # The LLM-suggested values button runs OUTSIDE the form so the
        # suggestion populates the sliders below before the user submits.
        suggestion = st.session_state.get("suggested_initial_state")

        with st.form("create_patient_form"):
            name = st.text_input("Fictional name")

            col1, col2 = st.columns(2)

            with col1:
                gender = st.selectbox(
                    "Gender",
                    ["Female", "Male", "Non-binary", "Not specified"],
                )
                age_group = st.selectbox(
                    "Age group",
                    ["18–25", "26–35", "36–45", "46–60", "61+"],
                )

            with col2:
                ethnicity = st.text_input(
                    "Ethnicity",
                    value="Not specified",
                )
                concerns = st.multiselect(
                    "Mental health concerns",
                    [
                        "Academic stress",
                        "Parent-child relationship",
                        "Cultural adjustment",
                        "Anxiety",
                        "Low mood",
                        "Work-related burnout",
                        "Social isolation",
                        "Other",
                    ],
                )

            background = st.text_area(
                "Background",
                placeholder="Describe the fictional patient's situation.",
            )
            communication_style = st.text_area(
                "Communication style",
                placeholder="For example: quiet and hesitant to open up.",
            )
            key_symptoms = st.text_area(
                "Key symptoms",
                placeholder="For example: poor sleep and difficulty concentrating.",
            )

            st.markdown("**Initial patient state**")
            defaults = (
                {
                    "initial_anxiety": suggestion["anxiety"],
                    "initial_trust": suggestion["trust"],
                    "initial_willingness": suggestion["willingness"],
                }
                if suggestion
                else DEFAULT_INITIAL_STATE
            )
            anxiety, trust, willingness = initial_state_sliders(
                "custom", defaults
            )
            if suggestion and suggestion.get("rationale"):
                st.caption(f"Suggested from profile: {suggestion['rationale']}")

            submitted = st.form_submit_button("Save Patient")

        # Suggest button lives outside the form so Streamlit re-runs after
        # the suggestion arrives and feeds it into the sliders above.
        if st.button("Suggest initial state from profile (LLM)"):
            if not name.strip():
                st.warning("Enter a name and the key fields first, then try again.")
            else:
                try:
                    with st.spinner("Asking the model for a suggestion..."):
                        suggestion = suggest_initial_state(
                            {
                                "name": name.strip(),
                                "gender": gender,
                                "age_group": age_group,
                                "ethnicity": ethnicity.strip(),
                                "concerns": concerns,
                                "background": background.strip(),
                                "communication_style": communication_style.strip(),
                                "key_symptoms": key_symptoms.strip(),
                            }
                        )
                    st.session_state.suggested_initial_state = suggestion
                    st.rerun()
                except Exception as exc:
                    explain_exception("Initial-state suggestion", exc)

        if submitted:
            if not name.strip():
                st.error("Please enter a fictional name.")
            elif not concerns:
                st.error("Please select at least one concern.")
            elif not all(
                text.strip()
                for text in (background, communication_style, key_symptoms)
            ):
                st.error(
                    "Please complete the background, communication style, "
                    "and key symptoms."
                )
            else:
                new_id = create_patient(
                    username=username,
                    name=name.strip(),
                    gender=gender,
                    age_group=age_group,
                    ethnicity=ethnicity.strip() or "Not specified",
                    concern=", ".join(concerns),
                    background=background.strip(),
                    communication_style=communication_style.strip(),
                    key_symptoms=key_symptoms.strip(),
                    initial_anxiety=anxiety,
                    initial_trust=trust,
                    initial_willingness=willingness,
                )
                patient = get_patient(username, new_id)
                create_initial_snapshot(username, patient)
                st.session_state.pop("suggested_initial_state", None)
                st.session_state.patient_notice = (
                    f"{name.strip()} saved. Open the Saved Patients tab "
                    "to begin a session."
                )
                st.rerun()

    # --- Saved -----------------------------------------------------------
    with existing_tab:
        saved_patients = list_patients(username)

        if not saved_patients:
            st.info("No saved patients yet. Save a preset or create a patient first.")
        else:
            patient_lookup = {p["id"]: p for p in saved_patients}
            selected_id = st.selectbox(
                "Choose a saved patient",
                list(patient_lookup),
                format_func=lambda pid: (
                    f"{patient_lookup[pid]['name']} — "
                    f"{patient_lookup[pid]['concern']} "
                    f"(#{pid})"
                ),
            )

            patient = get_patient(username, selected_id)

            if patient:
                show_profile(patient)

                initial = get_initial_snapshot(username, patient["id"])
                current = get_latest_continuous_snapshot(username, patient["id"])

                state_col1, state_col2 = st.columns(2)
                with state_col1:
                    show_state_card(initial, title="Saved initial state")
                with state_col2:
                    show_state_card(current, title="Current continuous state")

                if current.get("disclosures") or current.get("unresolved"):
                    show_memory_card(current, expanded=False)

                # Action buttons -----------------------------------------
                action_col1, action_col2, action_col3, action_col4 = st.columns(4)

                with action_col1:
                    if st.button(
                        "Continue Session",
                        key="start_continuous",
                        use_container_width=True,
                        help="Start a new session that picks up from the current state.",
                    ):
                        reset_chat_state()
                        st.session_state.active_patient_id = patient["id"]
                        st.session_state.active_session_type = SESSION_TYPE_CONTINUOUS
                        st.session_state.starting_state_id = current["id"]
                        navigate("chat")

                with action_col2:
                    if st.button(
                        "Reset and Retry from Initial",
                        key="start_reset",
                        use_container_width=True,
                        help=(
                            "Start a new attempt from the saved initial state. "
                            "This does not erase the current continuous state."
                        ),
                    ):
                        reset_chat_state()
                        st.session_state.active_patient_id = patient["id"]
                        st.session_state.active_session_type = SESSION_TYPE_RESET
                        st.session_state.starting_state_id = initial["id"]
                        navigate("chat")

                with action_col3:
                    if st.button(
                        "View Dashboard",
                        key="open_dashboard",
                        use_container_width=True,
                    ):
                        st.session_state.active_patient_id = patient["id"]
                        navigate("dashboard")

                with action_col4:
                    if st.button(
                        "Compare Attempts",
                        key="open_compare",
                        use_container_width=True,
                    ):
                        st.session_state.active_patient_id = patient["id"]
                        navigate("compare")

                # Edit initial state -------------------------------------
                with st.expander("Edit saved initial state"):
                    st.caption(
                        "Changes apply to future resets only. Past attempts "
                        "keep the baseline they were run against."
                    )
                    with st.form(f"edit_initial_{patient['id']}"):
                        new_anxiety, new_trust, new_willingness = initial_state_sliders(
                            f"edit_{patient['id']}",
                            {
                                "initial_anxiety": patient["initial_anxiety"],
                                "initial_trust": patient["initial_trust"],
                                "initial_willingness": patient["initial_willingness"],
                            },
                        )
                        if st.form_submit_button("Save new initial state"):
                            update_initial_state(
                                username,
                                patient["id"],
                                new_anxiety,
                                new_trust,
                                new_willingness,
                            )
                            updated_patient = get_patient(username, patient["id"])
                            # Append a NEW initial snapshot. The previous
                            # one is preserved so historical reset
                            # attempts keep their original baseline on
                            # the Compare page and in the dashboard.
                            set_new_initial_snapshot(username, updated_patient)
                            st.success(
                                "Initial state updated. Future resets "
                                "will rewind to this new baseline; past "
                                "attempts keep theirs."
                            )
                            st.rerun()

                # Previous sessions (as before, plus state-aware fallback)
                previous_sessions = list_sessions(username, patient["id"])
                with st.expander("Previous Sessions"):
                    if not previous_sessions:
                        st.info("No saved sessions yet.")
                    else:
                        for record in previous_sessions:
                            type_label = (
                                "Reset attempt"
                                if record.get("session_type") == SESSION_TYPE_RESET
                                else "Continuous"
                            )
                            with st.expander(
                                f"Session #{record['id']} ({type_label}) — "
                                f"{record['created_at']} (UTC)"
                            ):
                                _render_saved_session(username, patient, record)


# ---------------------------------------------------------------------------
# CHAT: the counseling session itself
# ---------------------------------------------------------------------------

elif st.session_state.page == "chat":
    patient = get_patient(username, st.session_state.get("active_patient_id"))

    if not patient:
        st.error("Patient not found.")
        if st.button("Return to Patients"):
            navigate("patients")
        st.stop()

    session_type = st.session_state.active_session_type
    starting_snapshot = get_snapshot(username, st.session_state.starting_state_id)

    if starting_snapshot is None:
        # Fallback if, somehow, the snapshot id went stale.
        if session_type == SESSION_TYPE_RESET:
            starting_snapshot = get_initial_snapshot(username, patient["id"])
        else:
            starting_snapshot = get_latest_continuous_snapshot(username, patient["id"])
        st.session_state.starting_state_id = starting_snapshot["id"]

    header_bits = [f"Counseling Session — {patient['name']}"]
    header_bits.append(
        "Reset attempt (starts from initial state)"
        if session_type == SESSION_TYPE_RESET
        else "Continuous session"
    )
    st.header(header_bits[0])
    st.caption(header_bits[1])

    latest = latest_continuous_session(username, patient["id"])
    if latest and session_type == SESSION_TYPE_CONTINUOUS:
        with st.expander("Previous session summary", expanded=False):
            if latest.get("summary"):
                st.markdown(latest["summary"])
            else:
                st.info(
                    "The latest saved session does not have a summary yet. "
                    "You can generate one from Previous Sessions."
                )

    with st.expander("Patient profile"):
        show_profile(patient)

    show_state_card(starting_snapshot, title="State at start of this session")
    show_memory_card(starting_snapshot, expanded=False)

    st.caption("You are the counselor. The AI plays the fictional patient.")

    # Generate the patient's opening only when the conversation is empty.
    if not st.session_state.messages:
        try:
            with st.spinner("The patient is preparing their opening message..."):
                opening = patient_reply(patient, [], patient_state=starting_snapshot)

            st.session_state.messages = [
                {"role": "assistant", "content": opening}
            ]
            st.rerun()
        except Exception as exc:
            explain_exception("Patient opening", exc)
            if st.button("Retry Opening"):
                st.rerun()
            if st.button("Back to Patients", key="opening_back"):
                navigate("patients")
            st.stop()

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    if not st.session_state.session_ended:
        st.info(
            "**Ending the session will automatically generate feedback "
            "and update the patient's state.** Continue the conversation "
            "below, or click End Session when you're done."
        )
        if st.button("End Session (auto-runs feedback and state update)"):
            try:
                session_id = save_session(
                    username=username,
                    patient_id=patient["id"],
                    messages=st.session_state.messages,
                    session_type=session_type,
                    starting_state_id=starting_snapshot["id"],
                )
            except Exception as exc:
                st.error("Could not save the session. Please try again.")
                print("Session save failed:", type(exc).__name__, str(exc))
            else:
                st.session_state.saved_session_id = session_id
                st.session_state.session_ended = True

                # Only attempt feedback and state update when there is
                # something the counselor actually said to evaluate.
                has_counselor_message = any(
                    m["role"] == "user" for m in st.session_state.messages
                )
                if has_counselor_message:
                    try:
                        st.session_state.feedback = run_feedback_and_state_update(
                            patient=patient,
                            messages=st.session_state.messages,
                            session_id=session_id,
                            starting_snapshot=starting_snapshot,
                            session_type=session_type,
                        )
                    except Exception as exc:
                        explain_exception("Feedback generation", exc)
                        st.session_state.feedback = None
                st.rerun()

        counselor_message = st.chat_input("Respond as the counselor...")
        if counselor_message and counselor_message.strip():
            new_message = {"role": "user", "content": counselor_message.strip()}

            # Commit the new exchange only after a successful API response.
            pending_messages = st.session_state.messages + [new_message]
            try:
                with st.spinner("The patient is responding..."):
                    reply = patient_reply(
                        patient,
                        pending_messages,
                        patient_state=starting_snapshot,
                    )
                st.session_state.messages = pending_messages + [
                    {"role": "assistant", "content": reply}
                ]
                st.rerun()
            except Exception as exc:
                explain_exception("Patient reply", exc)
                st.info("Your unsent message: " + counselor_message.strip())

    else:
        st.success("Session ended.")

        has_counselor_message = any(
            message["role"] == "user" for message in st.session_state.messages
        )

        if not has_counselor_message:
            st.info(
                "No counselor responses were recorded, "
                "so this session cannot be evaluated."
            )

        elif not st.session_state.get("feedback"):
            # Feedback generation failed during End Session; let the
            # user retry without losing the saved transcript.
            st.warning(
                "The feedback step did not finish during End Session. "
                "You can retry below."
            )
            if st.button("Retry feedback and state update"):
                try:
                    session_id = st.session_state.get("saved_session_id")
                    if session_id is None:
                        session_id = save_session(
                            username=username,
                            patient_id=patient["id"],
                            messages=st.session_state.messages,
                            session_type=session_type,
                            starting_state_id=starting_snapshot["id"],
                        )
                        st.session_state.saved_session_id = session_id

                    st.session_state.feedback = run_feedback_and_state_update(
                        patient=patient,
                        messages=st.session_state.messages,
                        session_id=session_id,
                        starting_snapshot=starting_snapshot,
                        session_type=session_type,
                    )
                    st.rerun()
                except Exception as exc:
                    explain_exception("Feedback generation", exc)

        feedback = st.session_state.get("feedback")
        if feedback:
            st.subheader("Counseling Feedback")
            st.markdown(feedback["markdown"])

            st.download_button(
                "Download Feedback",
                data=feedback["markdown"],
                file_name=f"counseling_feedback_session_{st.session_state.saved_session_id}.md",
                mime="text/markdown",
            )

            ending = st.session_state.get("ending_snapshot")
            if ending is not None:
                st.subheader("Patient state change this session")

                col1, col2, col3 = st.columns(3)
                col1.metric(
                    "Anxiety",
                    f"{ending['anxiety']:.1f}",
                    delta=f"{ending['anxiety'] - starting_snapshot['anxiety']:+.1f}",
                    delta_color="inverse",
                )
                col2.metric(
                    "Trust",
                    f"{ending['trust']:.1f}",
                    delta=f"{ending['trust'] - starting_snapshot['trust']:+.1f}",
                )
                col3.metric(
                    "Willingness",
                    f"{ending['willingness']:.1f}",
                    delta=f"{ending['willingness'] - starting_snapshot['willingness']:+.1f}",
                )

                if session_type == SESSION_TYPE_RESET:
                    st.caption(
                        "This was a reset attempt. Its ending state does "
                        "not replace the current continuous state."
                    )
                else:
                    st.caption(
                        "This is now the current state for the next "
                        "continuous session with this patient."
                    )

                if ending.get("unresolved"):
                    st.markdown("**Still unresolved for next time:**")
                    for item in ending["unresolved"]:
                        st.markdown(f"- {item}")

                render_state_evidence(ending)
            else:
                # Feedback saved but state update failed. Offer a
                # dedicated retry that does NOT re-bill feedback.
                if st.button("Retry state update only"):
                    try:
                        st.session_state.ending_snapshot = run_state_update_only(
                            patient=patient,
                            messages=st.session_state.messages,
                            session_id=st.session_state.saved_session_id,
                            starting_snapshot=starting_snapshot,
                            session_type=session_type,
                            feedback=feedback,
                        )
                        st.rerun()
                    except Exception as exc:
                        explain_exception("Patient state update", exc)

        st.caption(
            "Your conversation has been saved. "
            "You can revisit it under Previous Sessions."
        )

        back_col1, back_col2 = st.columns(2)
        with back_col1:
            if st.button("Back to Patients", key="ended_back"):
                navigate("patients")
        with back_col2:
            if st.button("Open Dashboard", key="ended_dashboard"):
                navigate("dashboard")


# ---------------------------------------------------------------------------
# DASHBOARD
# ---------------------------------------------------------------------------

elif st.session_state.page == "dashboard":
    if st.button("← Back to Patients"):
        navigate("patients")

    patient = get_patient(username, st.session_state.get("active_patient_id"))
    if not patient:
        st.error("Patient not found.")
        if st.button("Choose a patient"):
            navigate("patients")
        st.stop()

    render_dashboard(username, patient)


# ---------------------------------------------------------------------------
# COMPARE
# ---------------------------------------------------------------------------

elif st.session_state.page == "compare":
    if st.button("← Back to Patients"):
        navigate("patients")

    patient = get_patient(username, st.session_state.get("active_patient_id"))
    if not patient:
        st.error("Patient not found.")
        if st.button("Choose a patient"):
            navigate("patients")
        st.stop()

    render_comparison(username, patient)


