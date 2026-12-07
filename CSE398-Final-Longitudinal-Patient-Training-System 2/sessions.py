import json
import sqlite3

from auth import DB_PATH


SESSION_TYPE_CONTINUOUS = "continuous"
SESSION_TYPE_RESET = "reset_attempt"


def connect_db():
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_sessions():
    with connect_db() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                patient_id INTEGER NOT NULL,
                messages_json TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                feedback TEXT NOT NULL DEFAULT '',
                scores_json TEXT NOT NULL DEFAULT '',
                overall_score REAL,
                session_type TEXT NOT NULL DEFAULT 'continuous',
                starting_state_id INTEGER,
                ending_state_id INTEGER,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migrate databases created by the earlier version.
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(sessions)")
        }

        migrations = [
            ("scores_json", "TEXT NOT NULL DEFAULT ''"),
            ("overall_score", "REAL"),
            ("session_type", "TEXT NOT NULL DEFAULT 'continuous'"),
            ("starting_state_id", "INTEGER"),
            ("ending_state_id", "INTEGER"),
        ]

        for column, column_type in migrations:
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE sessions ADD COLUMN {column} {column_type}"
                )


def save_session(
    username,
    patient_id,
    messages,
    summary="",
    feedback="",
    session_type=SESSION_TYPE_CONTINUOUS,
    starting_state_id=None,
):
    initialize_sessions()

    with connect_db() as connection:
        patient = connection.execute(
            "SELECT id FROM patients WHERE id = ? AND username = ?",
            (patient_id, username),
        ).fetchone()

        if patient is None:
            raise ValueError("Patient not found for this account.")

        cursor = connection.execute("""
            INSERT INTO sessions
                (username, patient_id, messages_json, summary, feedback,
                 session_type, starting_state_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            username,
            patient_id,
            json.dumps(messages, ensure_ascii=False),
            summary,
            feedback,
            session_type,
            starting_state_id,
        ))

        return cursor.lastrowid


def update_session_feedback(
    username,
    session_id,
    feedback,
    scores=None,
    overall_score=None,
):
    """Store the Markdown feedback along with its structured scores.

    ``scores`` is the per-dimension dict with ``null`` entries for N/A.
    ``overall_score`` is computed in Python from the non-null values and
    may itself be ``None`` if no dimension received a numeric score.
    """
    initialize_sessions()

    with connect_db() as connection:
        connection.execute("""
            UPDATE sessions
            SET feedback = ?,
                scores_json = ?,
                overall_score = ?
            WHERE id = ? AND username = ?
        """, (
            feedback,
            json.dumps(scores, ensure_ascii=False) if scores is not None else "",
            overall_score,
            session_id,
            username,
        ))


def update_session_summary(username, session_id, summary):
    initialize_sessions()

    with connect_db() as connection:
        connection.execute(
            """
            UPDATE sessions
            SET summary = ?
            WHERE id = ? AND username = ?
            """,
            (summary, session_id, username),
        )


def update_session_ending_state(username, session_id, ending_state_id):
    initialize_sessions()

    with connect_db() as connection:
        connection.execute(
            """
            UPDATE sessions
            SET ending_state_id = ?
            WHERE id = ? AND username = ?
            """,
            (ending_state_id, session_id, username),
        )


def list_sessions(username, patient_id):
    initialize_sessions()

    with connect_db() as connection:
        rows = connection.execute("""
            SELECT id, patient_id, summary, feedback,
                   scores_json, overall_score,
                   session_type, starting_state_id, ending_state_id,
                   created_at
            FROM sessions
            WHERE username = ? AND patient_id = ?
            ORDER BY id DESC
        """, (username, patient_id)).fetchall()

        return [_hydrate(row) for row in rows]


def get_session(username, session_id):
    initialize_sessions()

    with connect_db() as connection:
        row = connection.execute("""
            SELECT *
            FROM sessions
            WHERE id = ? AND username = ?
        """, (session_id, username)).fetchone()

    if row is None:
        return None

    session = _hydrate(row)
    session["messages"] = json.loads(session.pop("messages_json"))
    return session


def latest_continuous_session(username, patient_id):
    """Most recent session on the continuous track, if any."""
    initialize_sessions()

    with connect_db() as connection:
        row = connection.execute("""
            SELECT id, created_at, summary, overall_score
            FROM sessions
            WHERE username = ? AND patient_id = ?
              AND session_type = 'continuous'
            ORDER BY id DESC
            LIMIT 1
        """, (username, patient_id)).fetchone()

    return dict(row) if row is not None else None


def _hydrate(row):
    record = dict(row)
    scores_json = record.get("scores_json", "")

    if scores_json:
        try:
            record["scores"] = json.loads(scores_json)
        except json.JSONDecodeError:
            record["scores"] = None
    else:
        record["scores"] = None

    return record
