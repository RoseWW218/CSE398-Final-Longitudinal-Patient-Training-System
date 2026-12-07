"""Behavioral-signal evaluator for collaborative goal setting.

This script implements the signal-based layer of the evaluation
methodology described in Section 4.2 of the project report. It does
*not* try to automatically assign a 0/1/2 rubric score to a session;
that remains a human-review task (see FUTURE WORK below).

What this script DOES compute, from the already-stored snapshot
data in ``counseling.db``:

  1. Unresolved-concern count trend:
       For a given patient's continuous training history, how the
       number of items in ``unresolved_json`` changes session by
       session. A downward trend across sessions is a behavioral
       signal that the patient's open topics are being addressed
       collaboratively over time.

  2. Disclosure accumulation trend:
       How ``disclosures_json`` grows across sessions. Patient
       engagement (willingness to share facts, feelings, commitments)
       shows up as a non-trivial growth rate. A plateau can suggest
       stalled rapport.

Both metrics are derived from fields the application already writes
every time ``End Session`` is clicked; no new LLM call is required
and no transcript parsing is involved. They are meant as *reviewer
aids*, not as a stand-alone evaluation of collaborative goal setting.
The rubric in Section 4.2 of the report remains the primary
evaluation instrument.

FUTURE WORK (not implemented here):
  - Carry-forward detection. Determining whether an item from a
    previous session's unresolved list is actually re-engaged in
    the current session's transcript requires fuzzy semantic
    matching between the stored string and free conversational
    text (paraphrases, pronoun references, indirect allusions).
    An LLM-as-judge pass is the natural implementation; keeping it
    out of the same model that generated the dialogue would avoid
    self-evaluation bias.
  - Automated rubric scoring. Applying the 0/1/2 rubric
    programmatically would also require an LLM-as-judge pass with
    a separate prompt. Left as future work for the same reason.

Usage:
    python scripts/evaluate_goal_signals.py --patient Alex
    python scripts/evaluate_goal_signals.py --patient Jordan --user demo
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "counseling.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _load_continuous_snapshots(
    conn: sqlite3.Connection,
    patient_name: str,
    username: str,
) -> List[Dict[str, Any]]:
    """Return ending snapshots of continuous sessions for a patient, in session order."""
    rows = conn.execute(
        """
        SELECT s.id AS session_id,
               s.created_at,
               sn.disclosures_json,
               sn.unresolved_json
        FROM sessions s
        JOIN patients p ON p.id = s.patient_id
        JOIN patient_state_snapshots sn ON sn.id = s.ending_state_id
        WHERE p.name = ?
          AND p.username = ?
          AND s.session_type = 'continuous'
          AND s.ending_state_id IS NOT NULL
        ORDER BY s.id ASC
        """,
        (patient_name, username),
    ).fetchall()

    result = []
    for r in rows:
        result.append({
            "session_id": r["session_id"],
            "created_at": r["created_at"],
            "disclosures": json.loads(r["disclosures_json"] or "[]"),
            "unresolved": json.loads(r["unresolved_json"] or "[]"),
        })
    return result


def unresolved_count_trend(snapshots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per-session count of unresolved concerns at session end."""
    return [
        {"session_id": s["session_id"], "unresolved_count": len(s["unresolved"])}
        for s in snapshots
    ]


def disclosure_accumulation(snapshots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per-session cumulative count of accumulated disclosures.

    Since disclosures accumulate and are deduplicated (see
    ``states._merge_disclosures``), the stored list already represents
    the running total at session end.
    """
    return [
        {"session_id": s["session_id"], "cumulative_disclosures": len(s["disclosures"])}
        for s in snapshots
    ]


def summarize(patient_name: str, username: str) -> Optional[Dict[str, Any]]:
    """Compute both signal trends for a patient; returns None if no data."""
    if not DB_PATH.exists():
        print(f"error: {DB_PATH} not found. Run the app at least once, "
              f"or run scripts/populate_demo_data.py to create demo data.",
              file=sys.stderr)
        return None

    with _connect() as conn:
        snapshots = _load_continuous_snapshots(conn, patient_name, username)

    if not snapshots:
        print(f"No continuous ending snapshots found for patient "
              f"{patient_name!r} under user {username!r}.", file=sys.stderr)
        return None

    return {
        "patient": patient_name,
        "user": username,
        "n_sessions": len(snapshots),
        "unresolved_trend": unresolved_count_trend(snapshots),
        "disclosure_trend": disclosure_accumulation(snapshots),
    }


def _print_report(summary: Dict[str, Any]) -> None:
    print(f"Patient: {summary['patient']}  (user: {summary['user']})")
    print(f"Continuous sessions with ending snapshots: {summary['n_sessions']}")
    print()
    print("Session  |  Unresolved count  |  Cumulative disclosures")
    print("-" * 56)
    u = {x["session_id"]: x["unresolved_count"] for x in summary["unresolved_trend"]}
    d = {x["session_id"]: x["cumulative_disclosures"] for x in summary["disclosure_trend"]}
    for sid in sorted(u):
        print(f"  {sid:<6}      {u[sid]:<16}     {d[sid]}")
    print()
    print("Note: these are reviewer-aid signals, not stand-alone collaborative-")
    print("goal-setting scores. Apply the 0/1/2 rubric (see report Section 4.2)")
    print("to a per-session transcript review for the primary evaluation.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--patient", required=True,
                        help="patient name, e.g. Alex or Jordan")
    parser.add_argument("--user", default="demo",
                        help="application username that owns the patient (default: demo)")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of a printed table")
    args = parser.parse_args()

    summary = summarize(args.patient, args.user)
    if summary is None:
        return 1

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_report(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
