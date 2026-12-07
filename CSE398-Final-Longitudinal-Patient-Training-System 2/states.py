"""Patient state snapshots and bounded update rules.

A "state snapshot" records a patient's dimensions (anxiety / trust /
willingness) at one point in training time, together with the cumulative
important disclosures and unresolved concerns surfaced up to that point.

Every snapshot is immutable once stored. Sessions reference the specific
snapshot they started from and the specific snapshot they produced, so a
historical session's baseline never changes even if the user later edits
the patient's current initial state.

Lifecycle:

  - When a patient is created, one snapshot is stored with
    ``is_initial = 1`` and ``origin = 'initial'``. This is the baseline
    reset will rewind to.

  - If the user edits the saved initial state, a NEW ``is_initial = 1``
    snapshot is appended (never a mutation). ``get_initial_snapshot``
    returns the most recent one, but old sessions keep referencing the
    exact snapshot they actually ran against, so Compare and the
    dashboard stay honest.

  - After each session that produces feedback, a non-initial snapshot is
    appended with ``origin`` set to ``continuous`` or ``reset_attempt``.
    Sessions link both their starting and ending snapshot ids so order
    is recoverable regardless of when feedback was backfilled.
"""

import json
import sqlite3

from auth import connect_db


STATE_MIN = 0.0
STATE_MAX = 10.0
# The proposal calls for "bounded update rules will prevent abrupt changes".
# A per-dimension delta of 1.5 on a 0-10 scale keeps progress gradual: a
# patient cannot swing from "very anxious" to "calm" in one session.
MAX_DELTA_PER_SESSION = 1.5


def initialize_states():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS patient_state_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                session_id INTEGER,
                anxiety REAL NOT NULL,
                trust REAL NOT NULL,
                willingness REAL NOT NULL,
                disclosures_json TEXT NOT NULL DEFAULT '[]',
                unresolved_json TEXT NOT NULL DEFAULT '[]',
                evidence_json TEXT NOT NULL DEFAULT '{}',
                is_initial INTEGER NOT NULL DEFAULT 0,
                origin TEXT NOT NULL DEFAULT 'continuous',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (patient_id) REFERENCES patients(id)
            )
        """)

        # Migrate databases created by the earlier version of this module
        # (before evidence was persisted alongside each snapshot).
        columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(patient_state_snapshots)")
        }
        if "evidence_json" not in columns:
            conn.execute(
                "ALTER TABLE patient_state_snapshots "
                "ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '{}'"
            )


def _clamp(value):
    return max(STATE_MIN, min(STATE_MAX, float(value)))


def apply_bounded_delta(previous_value, delta):
    """Clamp the per-session change and clamp the resulting value."""
    capped = max(-MAX_DELTA_PER_SESSION, min(MAX_DELTA_PER_SESSION, float(delta)))
    return _clamp(previous_value + capped)


def create_initial_snapshot(username, patient):
    """Create the first baseline snapshot for a newly created patient.

    Called once from the patient creation flow. Reset rewinds to the
    LATEST is_initial snapshot (see set_new_initial_snapshot below).
    """
    initialize_states()

    with connect_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO patient_state_snapshots
                (username, patient_id, session_id,
                 anxiety, trust, willingness,
                 disclosures_json, unresolved_json, evidence_json,
                 is_initial, origin)
            VALUES (?, ?, NULL, ?, ?, ?, '[]', '[]', '{}', 1, 'initial')
            """,
            (
                username,
                patient["id"],
                _clamp(patient["initial_anxiety"]),
                _clamp(patient["initial_trust"]),
                _clamp(patient["initial_willingness"]),
            ),
        )
        return cursor.lastrowid


def set_new_initial_snapshot(username, patient):
    """Append a NEW initial snapshot (does not overwrite the previous one).

    Historical sessions keep pointing to whichever baseline they actually
    ran against, which keeps Compare and the dashboard honest. Future
    resets pick up this new baseline because ``get_initial_snapshot``
    returns the most recent is_initial snapshot.
    """
    initialize_states()

    with connect_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO patient_state_snapshots
                (username, patient_id, session_id,
                 anxiety, trust, willingness,
                 disclosures_json, unresolved_json, evidence_json,
                 is_initial, origin)
            VALUES (?, ?, NULL, ?, ?, ?, '[]', '[]', '{}', 1, 'initial')
            """,
            (
                username,
                patient["id"],
                _clamp(patient["initial_anxiety"]),
                _clamp(patient["initial_trust"]),
                _clamp(patient["initial_willingness"]),
            ),
        )
        return cursor.lastrowid


# Backwards-compatible alias for callers that still reference the older
# "rebuild" name. New code should call ``set_new_initial_snapshot``.
rebuild_initial_snapshot = set_new_initial_snapshot


def get_initial_snapshot(username, patient_id):
    """Return the CURRENT initial snapshot (the one Reset uses).

    Historical initial snapshots are preserved; callers who want a
    specific one by id should use ``get_snapshot(id)`` directly.
    """
    initialize_states()

    with connect_db() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM patient_state_snapshots
            WHERE username = ? AND patient_id = ? AND is_initial = 1
            ORDER BY id DESC
            LIMIT 1
            """,
            (username, patient_id),
        ).fetchone()

    if row is not None:
        return _row_to_dict(row)

    # Backfill for patients that existed before this feature.
    from patients import get_patient

    patient = get_patient(username, patient_id)
    if patient is None:
        return None

    create_initial_snapshot(username, patient)
    return get_initial_snapshot(username, patient_id)


def get_latest_continuous_snapshot(username, patient_id):
    """Return the ending snapshot of the most recent CONTINUOUS session.

    Ordering goes by ``sessions.id DESC`` rather than
    ``patient_state_snapshots.id DESC``, so if a user later backfills
    feedback for an older session, the snapshot it produces does not
    masquerade as the current state. Falls back to the current initial
    snapshot when no continuous session has a stored ending yet.
    """
    initialize_states()

    with connect_db() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT snap.*
            FROM sessions AS s
            JOIN patient_state_snapshots AS snap
              ON snap.id = s.ending_state_id
            WHERE s.username = ?
              AND s.patient_id = ?
              AND s.session_type = 'continuous'
              AND s.ending_state_id IS NOT NULL
            ORDER BY s.id DESC
            LIMIT 1
            """,
            (username, patient_id),
        ).fetchone()

    if row is not None:
        return _row_to_dict(row)

    return get_initial_snapshot(username, patient_id)


def get_snapshot(username, snapshot_id):
    if snapshot_id is None:
        return None

    initialize_states()

    with connect_db() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT * FROM patient_state_snapshots
            WHERE username = ? AND id = ?
            """,
            (username, snapshot_id),
        ).fetchone()

    return _row_to_dict(row) if row is not None else None


def create_session_snapshot(
    username,
    patient_id,
    session_id,
    previous_snapshot,
    deltas,
    new_disclosures,
    new_unresolved,
    origin,
    evidence=None,
):
    """Build and persist the snapshot that reflects the end of a session.

    - ``deltas`` is a dict with keys anxiety / trust / willingness; each
      value is clamped to ±MAX_DELTA_PER_SESSION and the resulting state
      is clamped to [0, 10].
    - Disclosures are accumulated across sessions. Unresolved concerns
      are replaced with whatever the LLM reports is still open so items
      the counselor has resolved drop off.
    - ``origin`` is 'continuous' or 'reset_attempt' and governs whether
      this snapshot extends the main trajectory or branches from the
      initial state.
    - ``evidence`` is the per-dimension free-text justification the model
      produced; stored so the user can audit why a score moved.
    """
    initialize_states()

    previous_disclosures = previous_snapshot.get("disclosures", []) if previous_snapshot else []
    merged_disclosures = _merge_disclosures(previous_disclosures, new_disclosures or [])

    new_anxiety = apply_bounded_delta(
        previous_snapshot["anxiety"] if previous_snapshot else 5.0,
        deltas.get("anxiety", 0.0),
    )
    new_trust = apply_bounded_delta(
        previous_snapshot["trust"] if previous_snapshot else 3.0,
        deltas.get("trust", 0.0),
    )
    new_willingness = apply_bounded_delta(
        previous_snapshot["willingness"] if previous_snapshot else 3.0,
        deltas.get("willingness", 0.0),
    )

    with connect_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO patient_state_snapshots
                (username, patient_id, session_id,
                 anxiety, trust, willingness,
                 disclosures_json, unresolved_json, evidence_json,
                 is_initial, origin)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                username,
                patient_id,
                session_id,
                new_anxiety,
                new_trust,
                new_willingness,
                json.dumps(merged_disclosures, ensure_ascii=False),
                json.dumps(list(new_unresolved or []), ensure_ascii=False),
                json.dumps(evidence or {}, ensure_ascii=False),
                origin,
            ),
        )
        return cursor.lastrowid


def list_snapshots_for_patient(username, patient_id):
    initialize_states()

    with connect_db() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT * FROM patient_state_snapshots
            WHERE username = ? AND patient_id = ?
            ORDER BY id ASC
            """,
            (username, patient_id),
        ).fetchall()

    return [_row_to_dict(row) for row in rows]


def _merge_disclosures(existing, new_items):
    """Append new disclosures without introducing duplicates.

    Comparison is case-insensitive and ignores leading/trailing
    whitespace so the LLM re-stating a known fact does not grow the
    list indefinitely.
    """
    seen = {item.strip().lower() for item in existing}
    merged = list(existing)

    for item in new_items:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            merged.append(item.strip())

    # Cap the size so the memory injected into prompts stays bounded.
    return merged[-30:]


def _row_to_dict(row):
    data = dict(row)
    data["disclosures"] = json.loads(data.pop("disclosures_json") or "[]")
    data["unresolved"] = json.loads(data.pop("unresolved_json") or "[]")
    data["evidence"] = json.loads(data.pop("evidence_json") or "{}")
    return data
