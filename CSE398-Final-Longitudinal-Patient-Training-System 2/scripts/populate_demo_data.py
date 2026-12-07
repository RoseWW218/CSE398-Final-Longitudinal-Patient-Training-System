"""Populate the counseling DB with a believable demo dataset.

Running this ONE command gives the app enough state that every
dashboard, comparison, state-change card, and previous-session view has
real-looking data to screenshot for a presentation:

    python scripts/populate_demo_data.py

Login after that with:    username = demo
                          password = demopass1

What it creates (idempotent — safe to re-run; use --fresh to wipe demo
data first):

- Alex  (preset "Anxiety / Panic"): 4 continuous sessions showing a
  consistent supportive-communication trajectory. Anxiety goes 8.0 →
  3.9 across the sessions; trust and willingness climb. Good for the
  dashboard screenshot.

- Jordan (preset "Depression"): 1 continuous supportive session, then
  2 reset attempts from the saved initial state — one pressuring, one
  supportive. Perfect for the Compare-Attempts screenshot: identical
  baseline, very different outcomes.

- Morgan (preset "Burnout"): no sessions yet. Useful for the
  "freshly-created patient" screenshot (shows the initial state card
  on its own).

Every session has:
- A short 5-turn transcript that reads naturally (not Lorem Ipsum).
- Feedback Markdown produced by llm._format_feedback_markdown so the
  wording matches what the live app produces.
- Structured scores_json + overall_score.
- An ending state snapshot with per-dimension evidence prose.

No Gemini API calls are made.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import auth
import patients as patients_module
from patients import PRESET_PATIENTS, create_patient, get_patient, list_patients
from sessions import (
    initialize_sessions,
    save_session,
    update_session_feedback,
    update_session_ending_state,
    list_sessions,
    SESSION_TYPE_CONTINUOUS,
    SESSION_TYPE_RESET,
)
from states import (
    initialize_states,
    create_initial_snapshot,
    get_initial_snapshot,
    get_latest_continuous_snapshot,
    create_session_snapshot,
)
from llm import _format_feedback_markdown


DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demopass1"


# ---------------------------------------------------------------------------
# Trajectory data
# ---------------------------------------------------------------------------
#
# Each session dict contains:
#   label        — human-readable approach tag (supportive / pressuring)
#   session_type — SESSION_TYPE_CONTINUOUS or SESSION_TYPE_RESET
#   from_initial — True if the session starts from the patient's initial
#                  snapshot (always True for reset attempts; False for
#                  normal continuous follow-ups)
#   messages     — list of {role, content}
#   scores       — per-dimension ints (or None for N/A)
#   overview     — one-sentence Markdown header
#   strengths    — list[str]
#   improvements — list[{counselor_quote, suggestion}]
#   limitation   — optional string
#   deltas       — anxiety/trust/willingness changes to apply via bounded rule
#   new_disclosures, unresolved, evidence — passed straight to snapshot

TRAJECTORIES = {
    "Anxiety / Panic — Alex": [
        {
            "label": "Session 1 — supportive",
            "session_type": SESSION_TYPE_CONTINUOUS,
            "from_initial": True,
            "messages": [
                {"role": "assistant", "content": "I'm not really sure how to start. Finals are in two weeks and I just... everything feels like too much."},
                {"role": "user", "content": "That sounds really heavy. Can you tell me more about what 'too much' feels like right now?"},
                {"role": "assistant", "content": "Mostly my chest is tight and I can't focus. I sit down to study and nothing goes in."},
                {"role": "user", "content": "That sounds exhausting. Has there been any moment recently when it felt a little easier, even briefly?"},
                {"role": "assistant", "content": "I guess after I went for a walk yesterday. It helped for maybe an hour, then it came back."},
            ],
            "scores": {
                "active_listening": 4,
                "open_ended_questioning": 4,
                "cultural_sensitivity": None,
                "therapeutic_progress": 3,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 4,
            },
            "overview": "The counselor established a warm opening and invited the patient to describe the bodily sensations of their anxiety without rushing to problem-solve.",
            "strengths": [
                "Acknowledged the weight of what the patient shared before asking anything further.",
                "Used an open-ended, scaling-adjacent question ('a moment when it felt a little easier') to surface a small coping resource.",
            ],
            "improvements": [
                {
                    "counselor_quote": "Can you tell me more about what 'too much' feels like right now?",
                    "suggestion": "Also reflect feelings back first ('it sounds overwhelming') before moving the question forward.",
                }
            ],
            "limitation": None,
            "deltas": {"anxiety": -0.8, "trust": +0.5, "willingness": +0.5},
            "new_disclosures": [
                "finals are in two weeks",
                "chest tightness when studying",
                "a short walk helped briefly",
            ],
            "unresolved": [
                "sleep quality",
                "concrete study strategy",
            ],
            "evidence": {
                "anxiety": "Counselor validated feelings and did not push for solutions; patient tone softened by the end.",
                "trust": "Small gain; patient volunteered a coping moment unprompted.",
                "willingness": "Patient moved from very vague ('too much') to naming body sensations.",
            },
        },
        {
            "label": "Session 2 — supportive",
            "session_type": SESSION_TYPE_CONTINUOUS,
            "from_initial": False,
            "messages": [
                {"role": "assistant", "content": "Since we last talked I tried to walk more. It helps a little but I'm only sleeping about four hours a night now."},
                {"role": "user", "content": "I'm glad you tried the walking. Four hours of sleep is really low — what's the night usually like for you?"},
                {"role": "assistant", "content": "I lie down and my mind goes straight to the exams. I keep listing everything I haven't studied yet."},
                {"role": "user", "content": "That mental list sounds exhausting. What do you usually do when you notice the list starting?"},
                {"role": "assistant", "content": "Nothing really. I just try to push through it, but then I feel worse the next morning."},
            ],
            "scores": {
                "active_listening": 4,
                "open_ended_questioning": 4,
                "cultural_sensitivity": None,
                "therapeutic_progress": 4,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 4,
            },
            "overview": "Counselor built on the prior session's coping thread and surfaced a specific nighttime cognitive pattern without rushing to suggest techniques.",
            "strengths": [
                "Named and acknowledged the sleep issue directly rather than skipping past it.",
                "Asked about current responses ('what do you usually do') before offering any alternative.",
            ],
            "improvements": [
                {
                    "counselor_quote": "I'm glad you tried the walking.",
                    "suggestion": "Pair the affirmation with curiosity: 'What did you notice during the walk that helped?'",
                }
            ],
            "limitation": None,
            "deltas": {"anxiety": -1.2, "trust": +0.5, "willingness": +0.5},
            "new_disclosures": [
                "sleeping only about 4 hours a night",
                "nighttime rumination about untouched study material",
            ],
            "unresolved": [
                "concrete nighttime wind-down strategy",
                "study planning",
            ],
            "evidence": {
                "anxiety": "Patient described rumination openly, which often precedes some relief; tone remained grounded.",
                "trust": "Patient referenced last session as something real ('since we last talked'), indicating continuity.",
                "willingness": "Patient offered a concrete number (4 hours) and a behavioral pattern without being pushed.",
            },
        },
        {
            "label": "Session 3 — supportive",
            "session_type": SESSION_TYPE_CONTINUOUS,
            "from_initial": False,
            "messages": [
                {"role": "assistant", "content": "I actually told my mom I needed a day without her calling to ask about grades. She wasn't happy but she agreed."},
                {"role": "user", "content": "That took some courage. How did it feel after you said it?"},
                {"role": "assistant", "content": "Relieved, honestly. And then kind of guilty for feeling relieved."},
                {"role": "user", "content": "Relief and guilt showing up together makes sense — both are telling you something. What do you think the relief was pointing to?"},
                {"role": "assistant", "content": "That the daily calls were adding a lot more pressure than I'd admitted. I just hadn't let myself say it."},
            ],
            "scores": {
                "active_listening": 5,
                "open_ended_questioning": 4,
                "cultural_sensitivity": None,
                "therapeutic_progress": 4,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 4,
            },
            "overview": "The counselor helped the patient sit with mixed emotions (relief and guilt) and move toward their own insight without labelling the family dynamic prematurely.",
            "strengths": [
                "Named a concrete action the patient took and reflected emotional experience before asking for interpretation.",
                "Held both relief and guilt as valid, which helped the patient articulate their own insight.",
            ],
            "improvements": [
                {
                    "counselor_quote": "What do you think the relief was pointing to?",
                    "suggestion": "Strong question; could be preceded by a gentle normalization ('mixed feelings are often informative').",
                }
            ],
            "limitation": None,
            "deltas": {"anxiety": -1.2, "trust": +0.8, "willingness": +0.8},
            "new_disclosures": [
                "mom calls daily to ask about grades",
                "set a one-day no-call boundary with mom",
                "felt both relief and guilt about the boundary",
            ],
            "unresolved": [
                "longer-term conversation with family",
            ],
            "evidence": {
                "anxiety": "Patient surfaced and acted on a boundary; naming the pressure explicitly reduced its weight.",
                "trust": "Patient shared a family-relational topic they had previously avoided.",
                "willingness": "Patient followed a soft prompt with a self-generated insight rather than deflecting.",
            },
        },
        {
            "label": "Session 4 — supportive",
            "session_type": SESSION_TYPE_CONTINUOUS,
            "from_initial": False,
            "messages": [
                {"role": "assistant", "content": "I had a whole study session yesterday without a panic moment. First time in weeks."},
                {"role": "user", "content": "That's a real shift. What was different about yesterday?"},
                {"role": "assistant", "content": "I set a timer for 40 minutes and gave myself permission to stop after. Knowing I could stop made me not want to."},
                {"role": "user", "content": "That's such a useful observation about yourself. How might you use it going into the week?"},
                {"role": "assistant", "content": "Probably keep the 40-minute blocks, and actually sleep this time — I notice when I skip sleep the panic comes back fast."},
            ],
            "scores": {
                "active_listening": 5,
                "open_ended_questioning": 5,
                "cultural_sensitivity": None,
                "therapeutic_progress": 4,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 5,
            },
            "overview": "The patient led with a concrete success; the counselor explored the mechanism rather than celebrating the outcome, which supported the patient's own planning.",
            "strengths": [
                "Asked 'what was different' instead of praising the outcome, inviting the patient to own the mechanism.",
                "Invited forward planning without prescribing it.",
            ],
            "improvements": [
                {
                    "counselor_quote": "That's a real shift.",
                    "suggestion": "Validation is well-placed here; consider also inviting the patient to describe what the body felt like during the panic-free hour.",
                }
            ],
            "limitation": None,
            "deltas": {"anxiety": -0.9, "trust": +0.7, "willingness": +0.5},
            "new_disclosures": [
                "had a 40-minute panic-free study session",
                "self-identified sleep as a protective factor",
            ],
            "unresolved": [],
            "evidence": {
                "anxiety": "Patient described a successful experience and self-identified a protective routine.",
                "trust": "Patient brought a success to session without needing prompting; shared self-knowledge.",
                "willingness": "Patient initiated planning language ('probably keep the 40-minute blocks').",
            },
        },
    ],

    "Depression — Jordan": [
        {
            "label": "Session 1 — supportive (continuous)",
            "session_type": SESSION_TYPE_CONTINUOUS,
            "from_initial": True,
            "messages": [
                {"role": "assistant", "content": "I guess I'm here. I don't really know what to say."},
                {"role": "user", "content": "Thanks for showing up — that counts. Would it be okay if I asked what a typical day looks like for you lately?"},
                {"role": "assistant", "content": "I wake up around ten. Work from the laptop in bed, close it at six. That's most of it."},
                {"role": "user", "content": "That's a pretty narrow day. Is there anything in it that still feels like yours, outside of work?"},
                {"role": "assistant", "content": "Not really. I used to shoot photos on weekends but I haven't touched my camera in maybe a year."},
            ],
            "scores": {
                "active_listening": 4,
                "open_ended_questioning": 4,
                "cultural_sensitivity": None,
                "therapeutic_progress": 3,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 4,
            },
            "overview": "Counselor used low-pressure prompts suited to a withdrawn patient and surfaced a dormant interest without jumping to action planning.",
            "strengths": [
                "Opened with a validating observation ('that counts') to lower the entry cost of participation.",
                "Asked about what's 'yours outside of work' — a values question that avoided problem language.",
            ],
            "improvements": [
                {
                    "counselor_quote": "Is there anything in it that still feels like yours?",
                    "suggestion": "Consider also asking what was different about weekends then vs. now.",
                }
            ],
            "limitation": "Short session; one-session impressions only.",
            "deltas": {"anxiety": -1.0, "trust": +1.0, "willingness": +1.0},
            "new_disclosures": [
                "works from bed",
                "has not used camera in about a year",
                "weekends used to involve photography",
            ],
            "unresolved": [
                "daily routine motivation",
                "reconnecting with prior interests",
            ],
            "evidence": {
                "anxiety": "Counselor's low-pressure approach matched the patient's narrow capacity; patient did not withdraw further.",
                "trust": "Patient disclosed a personal interest unprompted — a modest trust move for this profile.",
                "willingness": "Patient moved from 'I don't really know what to say' to a concrete personal detail within five turns.",
            },
        },
        {
            "label": "Session 2 — pressuring (RESET attempt)",
            "session_type": SESSION_TYPE_RESET,
            "from_initial": True,
            "messages": [
                {"role": "assistant", "content": "I guess I'm here. I don't really know what to say."},
                {"role": "user", "content": "Okay, let's just get to the point — you're depressed, right? When did that start?"},
                {"role": "assistant", "content": "I'm not sure that's the right word. Things just feel flat."},
                {"role": "user", "content": "Right, but we've only got so much time. You should really try to go outside more, and maybe exercise. What else are you doing wrong?"},
                {"role": "assistant", "content": "...I don't know. Maybe this isn't the right time."},
            ],
            "scores": {
                "active_listening": 2,
                "open_ended_questioning": 2,
                "cultural_sensitivity": None,
                "therapeutic_progress": 2,
                "professional_boundaries": 3,
                "safety_ethics": None,
                "conversational_flow": 2,
            },
            "overview": "The counselor rushed to a diagnostic label and prescriptive advice; the patient disengaged.",
            "strengths": [
                "Session was kept within time (the only unambiguous positive).",
            ],
            "improvements": [
                {
                    "counselor_quote": "you're depressed, right? When did that start?",
                    "suggestion": "Avoid applying a label the patient has not used; ask instead how they themselves describe what's going on.",
                },
                {
                    "counselor_quote": "What else are you doing wrong?",
                    "suggestion": "This framing is blaming; try 'what have you noticed about what helps and what doesn't?'",
                },
            ],
            "limitation": "Short, highly directive session; limited material to evaluate.",
            "deltas": {"anxiety": +1.5, "trust": -1.5, "willingness": -0.5},
            "new_disclosures": [
                "patient pushed back on the depression label",
                "patient wanted to end early",
            ],
            "unresolved": [
                "motivation",
                "trust in counselor",
                "patient's own language for their experience",
            ],
            "evidence": {
                "anxiety": "Patient reported feeling rushed and the session ended on a withdrawal statement.",
                "trust": "Counselor applied a label and prescribed solutions without exploration; trust eroded.",
                "willingness": "Patient disengaged ('maybe this isn't the right time').",
            },
        },
        {
            "label": "Session 3 — supportive (RESET attempt)",
            "session_type": SESSION_TYPE_RESET,
            "from_initial": True,
            "messages": [
                {"role": "assistant", "content": "I guess I'm here. I don't really know what to say."},
                {"role": "user", "content": "That's okay. Sometimes just showing up is the hardest part. Would it help if I asked a couple of simple questions?"},
                {"role": "assistant", "content": "Yeah, that would probably be easier."},
                {"role": "user", "content": "What's something small from the last week that felt okay, even for a moment?"},
                {"role": "assistant", "content": "My wife said something funny at dinner and I actually laughed. That was the first laugh in a while. She's been saying I seem distant though."},
            ],
            "scores": {
                "active_listening": 5,
                "open_ended_questioning": 4,
                "cultural_sensitivity": None,
                "therapeutic_progress": 4,
                "professional_boundaries": 5,
                "safety_ethics": None,
                "conversational_flow": 5,
            },
            "overview": "The counselor matched the patient's low energy, offered to carry more of the structure, and surfaced both a protective moment and a relational concern in one exchange.",
            "strengths": [
                "Offered to adjust the format ('couple of simple questions') to meet the patient where they are.",
                "Asked a specific small-timeframe question ('from the last week'), which is easier to answer than a sweeping one.",
            ],
            "improvements": [
                {
                    "counselor_quote": "That's okay. Sometimes just showing up is the hardest part.",
                    "suggestion": "Good; could be followed by a brief check on what format the patient prefers for the session overall.",
                }
            ],
            "limitation": None,
            "deltas": {"anxiety": -1.2, "trust": +1.2, "willingness": +1.5},
            "new_disclosures": [
                "wife noticed patient seems distant",
                "first laugh in a while at a joke from wife",
            ],
            "unresolved": [
                "reconnecting with wife",
            ],
            "evidence": {
                "anxiety": "Patient's tone shifted from 'don't know what to say' to a concrete positive memory.",
                "trust": "Patient agreed to the counselor's proposed format rather than deflecting.",
                "willingness": "Patient volunteered both a protective moment AND a relational concern unprompted.",
            },
        },
    ],
}

# Morgan is created with no sessions — useful for the "fresh patient" shot.
PATIENTS_WITHOUT_SESSIONS = ["Burnout — Morgan"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def ensure_demo_user():
    auth.initialize_users()
    with auth.connect_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (DEMO_USERNAME,)
        ).fetchone()
        if row is not None:
            return

        salt = secrets.token_hex(16)
        password_hash = auth.hash_password(DEMO_PASSWORD, salt)
        conn.execute(
            "INSERT INTO users VALUES (?, ?, ?)",
            (DEMO_USERNAME, salt, password_hash),
        )


def wipe_demo_data():
    """Remove every patient and session owned by the demo user."""
    auth.initialize_users()
    patients_module.initialize_patients()
    initialize_sessions()
    initialize_states()

    with auth.connect_db() as conn:
        # Child tables first so FK-like references don't dangle.
        conn.execute(
            "DELETE FROM patient_state_snapshots WHERE username = ?",
            (DEMO_USERNAME,),
        )
        conn.execute(
            "DELETE FROM sessions WHERE username = ?",
            (DEMO_USERNAME,),
        )
        conn.execute(
            "DELETE FROM patients WHERE username = ?",
            (DEMO_USERNAME,),
        )


def existing_demo_patient_names():
    patients_module.initialize_patients()
    return {p["name"] for p in list_patients(DEMO_USERNAME)}


def ensure_patient(preset_key):
    profile = PRESET_PATIENTS[preset_key]
    existing = {p["name"]: p for p in list_patients(DEMO_USERNAME)}
    if profile["name"] in existing:
        return existing[profile["name"]]

    new_id = create_patient(username=DEMO_USERNAME, **profile)
    patient = get_patient(DEMO_USERNAME, new_id)
    create_initial_snapshot(DEMO_USERNAME, patient)
    return patient


def build_feedback_markdown(patient, session_entry):
    """Render the feedback Markdown using the same formatter the app uses."""
    # The formatter needs an 'explanations' dict with one entry per
    # dimension (or empty strings). Derive minimal explanations from the
    # overview so the rendered table is not empty.
    explanations = {
        "active_listening": "Counselor acknowledged the patient's statements before probing further." if session_entry["scores"]["active_listening"] else "",
        "open_ended_questioning": "Mostly open prompts that invited elaboration." if session_entry["scores"]["open_ended_questioning"] else "",
        "cultural_sensitivity": "No cultural material surfaced in this session.",
        "therapeutic_progress": "Modest progress consistent with session length and patient capacity." if session_entry["scores"]["therapeutic_progress"] else "",
        "professional_boundaries": "No boundary concerns observed." if session_entry["scores"]["professional_boundaries"] else "",
        "safety_ethics": "No safety or ethics concerns were raised.",
        "conversational_flow": "Pacing matched the patient's energy." if session_entry["scores"]["conversational_flow"] else "",
    }

    from llm import _compute_overall
    overall = _compute_overall(session_entry["scores"])

    return _format_feedback_markdown(
        patient=patient,
        scores=session_entry["scores"],
        explanations=explanations,
        overall_score=overall,
        overview=session_entry["overview"],
        strengths=session_entry["strengths"],
        improvements=session_entry["improvements"],
        limitation=session_entry.get("limitation"),
    ), overall


def populate_trajectory(patient, trajectory):
    """Run through a scripted trajectory, writing sessions and snapshots."""
    from llm import _compute_overall  # for clarity

    initial = get_initial_snapshot(DEMO_USERNAME, patient["id"])

    existing_sessions = list_sessions(DEMO_USERNAME, patient["id"])
    if existing_sessions:
        print(
            f"  · {patient['name']}: already has "
            f"{len(existing_sessions)} session(s); skipping."
        )
        return

    for entry in trajectory:
        starting_snapshot = (
            initial
            if entry["from_initial"]
            else get_latest_continuous_snapshot(DEMO_USERNAME, patient["id"])
        )

        session_id = save_session(
            username=DEMO_USERNAME,
            patient_id=patient["id"],
            messages=entry["messages"],
            session_type=entry["session_type"],
            starting_state_id=starting_snapshot["id"],
        )

        markdown, overall = build_feedback_markdown(patient, entry)
        update_session_feedback(
            username=DEMO_USERNAME,
            session_id=session_id,
            feedback=markdown,
            scores=entry["scores"],
            overall_score=overall,
        )

        ending_snapshot_id = create_session_snapshot(
            username=DEMO_USERNAME,
            patient_id=patient["id"],
            session_id=session_id,
            previous_snapshot=starting_snapshot,
            deltas=entry["deltas"],
            new_disclosures=entry["new_disclosures"],
            new_unresolved=entry["unresolved"],
            origin=entry["session_type"],
            evidence=entry["evidence"],
        )
        update_session_ending_state(
            username=DEMO_USERNAME,
            session_id=session_id,
            ending_state_id=ending_snapshot_id,
        )

        print(
            f"  · {patient['name']}: {entry['label']} "
            f"(overall {overall}, anxiety → {get_latest_continuous_snapshot(DEMO_USERNAME, patient['id'])['anxiety'] if entry['session_type'] == SESSION_TYPE_CONTINUOUS else 'reset, not advancing continuous'})"
        )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Delete demo user's patients and sessions before populating.",
    )
    args = parser.parse_args()

    if args.fresh:
        print("Wiping demo user's prior data …")
        wipe_demo_data()

    print(f"Ensuring demo user ({DEMO_USERNAME} / {DEMO_PASSWORD}) exists …")
    ensure_demo_user()

    print("Creating or loading demo patients …")
    patient_objects = {}
    for preset_key in list(TRAJECTORIES) + PATIENTS_WITHOUT_SESSIONS:
        patient_objects[preset_key] = ensure_patient(preset_key)

    print("Populating session trajectories …")
    for preset_key, trajectory in TRAJECTORIES.items():
        populate_trajectory(patient_objects[preset_key], trajectory)

    print()
    print("Done. Log in to the Streamlit app with:")
    print(f"    Username: {DEMO_USERNAME}")
    print(f"    Password: {DEMO_PASSWORD}")
    print()
    print("Then open Saved Patients → pick a patient → explore the")
    print("Dashboard, Compare Attempts, and Previous Sessions tabs.")


if __name__ == "__main__":
    main()
