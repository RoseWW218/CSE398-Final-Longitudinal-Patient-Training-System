# Longitudinal Simulated Patient Training System

An extension of the Lab 3B Mental Health Training App. The original app
supports patient creation, chat sessions with LLM-simulated patients,
and automatic summaries and feedback. This version turns separate
sessions into a continuous training experience: patients remember what
was discussed, their state evolves in response to the counselor's
communication style, and progress can be tracked across many sessions.

## New features

1. **Dynamic patient state updates.** Every session with feedback
   produces a bounded change (±1.5 max per dimension, clamped to
   `[0, 10]`) in `anxiety`, `trust`, and `willingness`. A high
   counselor score does not automatically guarantee improvement —
   pressuring or dismissive moves can keep a patient anxious even when
   the dimensions scored well.

2. **Cross-session memory and state continuity.** New disclosures and
   unresolved concerns are extracted after each session and injected
   into the patient's prompt next time, so the simulated patient feels
   like the same person the counselor met before.

3. **Initial-state reset and retry comparison.** Each patient carries a
   fixed initial state (preset patients) or a slider-set initial state
   (custom patients). A **Reset and Retry from Initial** button starts
   a fresh attempt from that baseline without destroying the current
   continuous state. The **Compare Attempts** page shows attempts from
   the same baseline side by side, with scores, state deltas, and
   summaries.

4. **Long-term training progress dashboard.** Per patient: a line chart
   of overall counselor score over sessions (continuous vs. reset
   plotted distinctly), a line chart of the three state dimensions over
   time, and a session table that drills into summary, feedback, and
   transcript.

## Project layout

```
app.py              Streamlit UI + routing between home / patients /
                    chat / dashboard / compare pages.
auth.py             Login / register with PBKDF2 password hashing.
patients.py         Preset + custom patient CRUD, initial-state columns.
sessions.py         Session CRUD with session_type, scores, overall,
                    starting/ending state snapshot linkage.
states.py           New module: patient state snapshots and bounded
                    update rules.
llm.py              Patient roleplay, session summary, structured
                    feedback (Markdown + JSON scores), state update
                    extraction, optional LLM initial-state suggestion.
dashboard.py        Progress dashboard (Plotly, falls back to
                    st.line_chart if plotly is not installed).
comparison.py       Reset-attempt side-by-side comparison view.
```

## Data model

New rows added by this version:

- `patients.initial_anxiety`, `initial_trust`, `initial_willingness` —
  the baseline a reset rewinds to.
- `patient_state_snapshots` — one row per baseline, one per
  completed session; records `anxiety`, `trust`, `willingness`,
  `disclosures_json`, `unresolved_json`, `origin`
  (`initial` / `continuous` / `reset_attempt`).
- `sessions.scores_json`, `overall_score` — structured feedback with
  `null` for N/A dimensions and a Python-computed overall.
- `sessions.session_type` — `continuous` or `reset_attempt`.
- `sessions.starting_state_id`, `sessions.ending_state_id` — foreign
  keys into `patient_state_snapshots`.

All migrations are `ALTER TABLE ... ADD COLUMN` so existing databases
from the Lab 3B version carry over without data loss.

## Running the app

1. Create a virtual environment and install the dependencies:

   ```bash
   python -m venv .venv
   source .venv/bin/activate      # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Create a `.env` file beside `app.py` with your Gemini key:

   ```
   GEMINI_API_KEY=your_key_here
   ```

3. Run Streamlit:

   ```bash
   streamlit run app.py
   ```

4. Register an account, create or save a preset patient, and begin a
   session. After your first session with feedback, the current state
   will update; from then on, **Continue Session** picks up the
   evolving state, and **Reset and Retry from Initial** forks a fresh
   attempt from the baseline.

## Design decisions worth knowing

**Snapshots are immutable.** Every write to `patient_state_snapshots`
appends a new row. Editing the saved initial state creates a NEW
`is_initial = 1` snapshot; prior sessions keep referring to whichever
baseline they actually ran against, so the Compare page and dashboard
do not get rewritten under them.

**"Current state" is resolved via session order, not snapshot order.**
`get_latest_continuous_snapshot` joins `sessions` and takes the most
recent continuous session (by `sessions.id DESC`) that has a stored
`ending_state_id`. Backfilling feedback on an older session later does
not cause "current" to rewind to that older ending.

**End Session auto-runs feedback and state update** as a single flow,
so forgetting to click a second button cannot leave the next session
starting from a stale state. If either step fails, dedicated retry
buttons appear (one for feedback-plus-state together, one for
state-update-only, to avoid re-billing feedback when only the state
step crashed).

**Reset attempts never join the continuous line.** The state chart
plots the continuous track as a connected line through the initial
snapshot and continuous endings, while reset attempts appear as open
diamond scatter points in the same color per dimension — present on the
chart but visibly disjoint.

**The model's reasoning for every state change is stored.** The
`evidence_json` column on `patient_state_snapshots` holds the
per-dimension justification the model produced. The chat end-of-session
card and the State Change tab in Previous Sessions both surface it so
you can audit why a score moved.

## Demo and screenshots

For Demo recording / PPT screenshots, two routes are supported:

- **Pre-populated**: `python scripts/populate_demo_data.py --fresh`
  seeds a `demo` user (password `demopass1`) with three patients and a
  believable multi-session trajectory so every chart and comparison
  view has data to screenshot. No API calls are made by this script.
- **Live**: real counselor-scripted Gemini sessions. Verbatim
  counselor lines for supportive and pressuring runs on the same
  patient are in `DEMO_PLAYBOOK.md`, along with a screenshot checklist
  mapped to the four proposal features.

See `DEMO_PLAYBOOK.md` for the full protocol.

## Evaluation

The proposal calls for scripted multi-session conversations to check
state persistence, memory consistency, reset accuracy, and chart
correctness. See `scripts/eval_scripted_sessions.py` for a dry-run
sanity check that exercises the DB schema, the bounded update rules,
score normalization, and the design decisions above — 28 checks total,
no API credentials needed.

What the eval does **not** cover is left to Demo-time validation:
how supportive vs. pressuring dialogue actually shifts the model's
state deltas, and the visual correctness of the Plotly charts.

Patient state changes represent training scenarios rather than measured
clinical outcomes. All feedback is AI-generated educational feedback on
fictional practice sessions, not a clinical assessment.
