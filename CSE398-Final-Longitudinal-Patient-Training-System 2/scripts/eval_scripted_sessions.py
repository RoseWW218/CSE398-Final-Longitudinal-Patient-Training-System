"""Scripted multi-session sanity check.

Runs against the app's own modules (no API key required) to confirm:

1. Initial state is created and reset always rewinds to it.
2. Bounded per-session changes clamp both the delta and the resulting
   value.
3. Continuous snapshots extend the main trajectory; reset attempts
   branch from the initial snapshot without polluting the continuous
   track.
4. Disclosures accumulate across sessions without duplicating identical
   items; unresolved concerns are replaced each session.
5. Structured scores with ``null`` for N/A compute the correct overall.

Run from the project root:

    python scripts/eval_scripted_sessions.py

Prints PASS/FAIL per check and exits non-zero on any failure.
"""

import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def main():
    # Point the app at a fresh, isolated DB so the eval does not touch
    # the real counseling.db.
    tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_db.close()
    os.environ["COUNSELING_DB"] = tmp_db.name

    # The app resolves DB_PATH at import time, so patch it before
    # importing the modules.
    import auth
    auth.DB_PATH = Path(tmp_db.name)

    from patients import create_patient, get_patient, update_initial_state
    from sessions import (
        save_session,
        update_session_feedback,
        update_session_ending_state,
        list_sessions,
        SESSION_TYPE_CONTINUOUS,
        SESSION_TYPE_RESET,
    )
    from states import (
        create_initial_snapshot,
        set_new_initial_snapshot,
        get_initial_snapshot,
        get_latest_continuous_snapshot,
        get_snapshot,
        create_session_snapshot,
        apply_bounded_delta,
        MAX_DELTA_PER_SESSION,
        list_snapshots_for_patient,
    )
    from llm import _normalize_scores, _compute_overall

    # Set up the users table (login is not used in eval).
    auth.initialize_users()

    with auth.connect_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users VALUES (?, ?, ?)",
            ("evaluser", "00" * 16, "x" * 64),
        )

    username = "evaluser"

    passed = 0
    failed = 0

    def check(label, condition, detail=""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"PASS  {label}")
        else:
            failed += 1
            print(f"FAIL  {label}  {detail}")

    # --- 1. Bounded update rules ----------------------------------------
    check(
        "delta +5 capped to MAX_DELTA_PER_SESSION",
        apply_bounded_delta(5.0, +5.0) == 5.0 + MAX_DELTA_PER_SESSION,
        detail=f"got {apply_bounded_delta(5.0, +5.0)}",
    )
    check(
        "delta -5 capped to -MAX_DELTA_PER_SESSION",
        apply_bounded_delta(5.0, -5.0) == 5.0 - MAX_DELTA_PER_SESSION,
    )
    check(
        "result clamped to 0 from below",
        apply_bounded_delta(0.5, -10.0) == 0.0,
    )
    check(
        "result clamped to 10 from above",
        apply_bounded_delta(9.5, +10.0) == 10.0,
    )

    # --- 2. Initial snapshot + reset rewinds -----------------------------
    patient_id = create_patient(
        username=username,
        name="EvalPatient",
        gender="Not specified",
        age_group="18–25",
        ethnicity="Not specified",
        concern="Anxiety",
        background="Fictional patient for eval.",
        communication_style="Hesitant.",
        key_symptoms="Trouble sleeping.",
        initial_anxiety=7.0,
        initial_trust=2.5,
        initial_willingness=3.0,
    )
    patient = get_patient(username, patient_id)
    create_initial_snapshot(username, patient)

    initial = get_initial_snapshot(username, patient_id)
    check(
        "initial snapshot has the configured anxiety",
        initial["anxiety"] == 7.0,
        detail=f"got {initial['anxiety']}",
    )
    check(
        "initial snapshot marked is_initial",
        initial["is_initial"] == 1,
    )

    # --- 3. A continuous session advances the trajectory ----------------
    continuous_id = save_session(
        username=username,
        patient_id=patient_id,
        messages=[
            {"role": "assistant", "content": "Hello."},
            {"role": "user", "content": "How are you feeling?"},
            {"role": "assistant", "content": "A bit nervous."},
        ],
        session_type=SESSION_TYPE_CONTINUOUS,
        starting_state_id=initial["id"],
    )
    ending1 = create_session_snapshot(
        username=username,
        patient_id=patient_id,
        session_id=continuous_id,
        previous_snapshot=initial,
        deltas={"anxiety": -1.0, "trust": +0.5, "willingness": +0.5},
        new_disclosures=["worried about exams"],
        new_unresolved=["sleep"],
        origin="continuous",
    )
    update_session_ending_state(
        username=username,
        session_id=continuous_id,
        ending_state_id=ending1,
    )

    latest = get_latest_continuous_snapshot(username, patient_id)
    check(
        "continuous snapshot advanced anxiety down by 1.0",
        latest["anxiety"] == 6.0,
        detail=f"got {latest['anxiety']}",
    )
    check(
        "continuous snapshot picks up new disclosures",
        "worried about exams" in latest["disclosures"],
    )
    check(
        "continuous snapshot picks up new unresolved concerns",
        "sleep" in latest["unresolved"],
    )

    # --- 4. A reset attempt branches from the initial, not from latest --
    reset_id = save_session(
        username=username,
        patient_id=patient_id,
        messages=[
            {"role": "assistant", "content": "Hi."},
            {"role": "user", "content": "Tell me about yourself."},
        ],
        session_type=SESSION_TYPE_RESET,
        starting_state_id=initial["id"],
    )
    ending2 = create_session_snapshot(
        username=username,
        patient_id=patient_id,
        session_id=reset_id,
        previous_snapshot=initial,  # reset attempts fork from initial
        deltas={"anxiety": +0.5, "trust": -0.5, "willingness": 0.0},
        new_disclosures=["worried about exams"],  # duplicate — should dedupe
        new_unresolved=["family pressure"],
        origin="reset_attempt",
    )
    update_session_ending_state(
        username=username,
        session_id=reset_id,
        ending_state_id=ending2,
    )

    latest_after_reset = get_latest_continuous_snapshot(username, patient_id)
    check(
        "reset attempt does NOT change the continuous track",
        latest_after_reset["id"] == ending1,
        detail=f"continuous latest id is now {latest_after_reset['id']}, expected {ending1}",
    )

    all_snapshots = list_snapshots_for_patient(username, patient_id)
    check(
        "there are 3 snapshots on record (initial + continuous + reset)",
        len(all_snapshots) == 3,
        detail=f"got {len(all_snapshots)}",
    )

    reset_snapshot = next(
        s for s in all_snapshots if s["id"] == ending2
    )
    check(
        "reset snapshot deduped the already-known disclosure",
        reset_snapshot["disclosures"].count("worried about exams") == 1,
    )

    # --- 5. Structured scores + Python-computed overall -----------------
    scores = _normalize_scores(
        {
            "active_listening": 4,
            "open_ended_questioning": 3,
            "cultural_sensitivity": None,
            "therapeutic_progress": 3,
            "professional_boundaries": 5,
            "safety_ethics": "N/A",   # legacy string must become null
            "conversational_flow": 4,
        }
    )
    check(
        "N/A values coerced to None",
        scores["cultural_sensitivity"] is None and scores["safety_ethics"] is None,
    )
    check(
        "numeric scores preserved",
        scores["active_listening"] == 4 and scores["professional_boundaries"] == 5,
    )
    overall = _compute_overall(scores)
    expected = round((4 + 3 + 3 + 5 + 4) / 5, 1)
    check(
        f"overall computed from non-null scores (expected {expected})",
        overall == expected,
        detail=f"got {overall}",
    )

    # Overall with all nulls should be None.
    all_null = _normalize_scores({k: None for k, _ in [
        ("active_listening", None),
        ("open_ended_questioning", None),
        ("cultural_sensitivity", None),
        ("therapeutic_progress", None),
        ("professional_boundaries", None),
        ("safety_ethics", None),
        ("conversational_flow", None),
    ]})
    check(
        "overall is None when every dimension is N/A",
        _compute_overall(all_null) is None,
    )

    # --- 6. Persistence through save_session -> list_sessions -----------
    sessions = list_sessions(username, patient_id)
    check(
        "both sessions are persisted and listed",
        len(sessions) == 2,
    )

    continuous_record = next(s for s in sessions if s["session_type"] == SESSION_TYPE_CONTINUOUS)
    reset_record = next(s for s in sessions if s["session_type"] == SESSION_TYPE_RESET)
    check(
        "continuous session's starting_state_id points to initial",
        continuous_record["starting_state_id"] == initial["id"],
    )
    check(
        "reset session's starting_state_id also points to initial",
        reset_record["starting_state_id"] == initial["id"],
    )

    # Write structured feedback and verify the hydrated row has them.
    update_session_feedback(
        username=username,
        session_id=continuous_id,
        feedback="# dummy markdown",
        scores=scores,
        overall_score=overall,
    )
    refreshed = {s["id"]: s for s in list_sessions(username, patient_id)}
    check(
        "stored overall_score matches computed overall",
        refreshed[continuous_id]["overall_score"] == overall,
    )
    check(
        "stored scores hydrate to a dict with the same N/A pattern",
        refreshed[continuous_id]["scores"]["cultural_sensitivity"] is None
        and refreshed[continuous_id]["scores"]["active_listening"] == 4,
    )

    # --- 7. Evidence is persisted (Fix #5) ------------------------------
    # Re-run the state update with evidence, verify it round-trips.
    evidence_session_id = save_session(
        username=username,
        patient_id=patient_id,
        messages=[
            {"role": "assistant", "content": "Hello again."},
            {"role": "user", "content": "How have things been?"},
        ],
        session_type=SESSION_TYPE_CONTINUOUS,
        starting_state_id=ending1,
    )
    latest_before = get_latest_continuous_snapshot(username, patient_id)
    evidence_snapshot_id = create_session_snapshot(
        username=username,
        patient_id=patient_id,
        session_id=evidence_session_id,
        previous_snapshot=latest_before,
        deltas={"anxiety": -0.5, "trust": +0.2, "willingness": +0.3},
        new_disclosures=["dad is also stressed at work"],
        new_unresolved=["sleep", "exam prep"],
        origin="continuous",
        evidence={
            "anxiety": "counselor validated feelings → patient softened tone",
            "trust": "small gains, patient still hedges",
            "willingness": "opened up about family only after direct question",
        },
    )
    update_session_ending_state(
        username=username,
        session_id=evidence_session_id,
        ending_state_id=evidence_snapshot_id,
    )

    stored = get_snapshot(username, evidence_snapshot_id)
    check(
        "evidence round-trips through create_session_snapshot + get_snapshot",
        stored["evidence"]["anxiety"].startswith("counselor validated"),
    )
    check(
        "evidence dict has all three dimension keys",
        set(stored["evidence"].keys()) >= {"anxiety", "trust", "willingness"},
    )

    # --- 8. Current state resolves via session order (Fix #2) ----------
    # Simulate: a brand-new continuous session is created LATER with no
    # ending snapshot yet (user hasn't generated feedback). Backfill
    # feedback on an OLDER session and confirm current state does not
    # become the backfilled snapshot (whose id is numerically largest).
    gap_session_id = save_session(
        username=username,
        patient_id=patient_id,
        messages=[{"role": "user", "content": "..."}],
        session_type=SESSION_TYPE_CONTINUOUS,
        starting_state_id=evidence_snapshot_id,
    )
    # No ending snapshot for gap_session_id yet (simulating "user left").
    # Now backfill a brand-new snapshot pretending it belongs to the
    # OLDEST continuous session (continuous_id).
    backfill_snapshot_id = create_session_snapshot(
        username=username,
        patient_id=patient_id,
        session_id=continuous_id,
        previous_snapshot=initial,
        deltas={"anxiety": -0.5, "trust": +0.1, "willingness": 0.0},
        new_disclosures=[],
        new_unresolved=[],
        origin="continuous",
    )
    # Intentionally do NOT update continuous_id's ending_state_id — that
    # column was already set in step 3. For this test we simulate the
    # real-world path: feedback-retry on an old session writes its
    # ending_state_id. Overwrite it here to mirror that flow.
    update_session_ending_state(
        username=username,
        session_id=continuous_id,
        ending_state_id=backfill_snapshot_id,
    )

    latest_after_backfill = get_latest_continuous_snapshot(username, patient_id)
    check(
        "backfill feedback on an older session does NOT rewind current state",
        latest_after_backfill["id"] == evidence_snapshot_id,
        detail=(
            f"expected current = {evidence_snapshot_id} (ending of session "
            f"{evidence_session_id}), got {latest_after_backfill['id']}"
        ),
    )

    # --- 9. Editing initial state creates a NEW snapshot (Fix #1) ------
    initials_before = [
        s for s in list_snapshots_for_patient(username, patient_id)
        if s["is_initial"]
    ]
    original_initial_id = initials_before[0]["id"]
    original_initial_anxiety = initials_before[0]["anxiety"]

    update_initial_state(
        username=username,
        patient_id=patient_id,
        initial_anxiety=4.0,
        initial_trust=5.0,
        initial_willingness=6.0,
    )
    updated_patient = get_patient(username, patient_id)
    set_new_initial_snapshot(username, updated_patient)

    initials_after = [
        s for s in list_snapshots_for_patient(username, patient_id)
        if s["is_initial"]
    ]
    check(
        "editing initial state appends a NEW initial snapshot",
        len(initials_after) == len(initials_before) + 1,
        detail=f"had {len(initials_before)} initials, now {len(initials_after)}",
    )

    original_still_there = get_snapshot(username, original_initial_id)
    check(
        "old initial snapshot values are preserved unchanged",
        original_still_there is not None
        and original_still_there["anxiety"] == original_initial_anxiety,
        detail=(
            f"original anxiety was {original_initial_anxiety}, "
            f"now {None if original_still_there is None else original_still_there['anxiety']}"
        ),
    )

    current_initial = get_initial_snapshot(username, patient_id)
    check(
        "get_initial_snapshot returns the NEW baseline (most recent)",
        current_initial["anxiety"] == 4.0 and current_initial["trust"] == 5.0,
        detail=f"got anxiety={current_initial['anxiety']}, trust={current_initial['trust']}",
    )
    check(
        "historical reset session still references its original baseline",
        get_snapshot(
            username,
            next(
                s["starting_state_id"]
                for s in list_sessions(username, patient_id)
                if s["session_type"] == SESSION_TYPE_RESET
            ),
        )["anxiety"] == original_initial_anxiety,
    )

    print()
    print(f"{passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    main()
