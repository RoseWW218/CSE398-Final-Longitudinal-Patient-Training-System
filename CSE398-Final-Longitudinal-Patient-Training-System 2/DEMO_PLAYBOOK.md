# Demo Playbook

Two routes to take screenshots for the PPT, picked by how much you want
the demo to involve the real Gemini API during the recording.

**Route A — Pre-populated demo data.** One command fills the DB with a
believable multi-session trajectory. You log in, click through, take
every screenshot in ~15 minutes with no API calls. Use this for the
polished PPT visuals and as a safety net during live presentation.

**Route B — Live chat.** You run real sessions with the model. Use
this when the audience will see you typing, and for the one or two
screenshots where you want to show the chat UI mid-exchange with real
model output. Below you'll find verbatim counselor scripts for
supportive and pressuring approaches so the live demo produces results
comparable to the pre-populated ones.

You can mix: pre-populate for the visual-heavy pages (dashboard,
compare, state-history) and do one live session for the chat UI.

---

## Route A — one-command demo data

From the project root:

```bash
python scripts/populate_demo_data.py --fresh
```

The `--fresh` flag wipes any existing demo-user data and re-seeds. Omit
it if you've already set things up and just want to top up.

After it runs, open the app and log in:

```
Username: demo
Password: demopass1
```

You will see three patients already saved, two with sessions:

| Patient | Purpose | Sessions |
| --- | --- | --- |
| **Alex** (anxiety) | Dashboard trajectory shot | 4 continuous supportive sessions, anxiety 8.0 → 3.9 |
| **Jordan** (depression) | Compare-attempts shot | 1 continuous + 2 reset attempts (pressuring vs supportive) from the same baseline |
| **Morgan** (burnout) | Fresh-patient shot | No sessions yet |

### Screenshot checklist mapped to the four proposal features

Each row is one slide-worthy screenshot. Shots 1-8 cover all four
features; 9-11 are optional close-ups if you need more than one slide
per feature.

| # | Where to be | Caption suggestion | Which proposal feature |
| :-: | --- | --- | --- |
| 1 | **Saved Patients → Morgan** (initial state card, no sessions yet) | "Preset patients carry a fixed initial state so repeated resets rewind to the same baseline." | Setup (feature 3) |
| 2 | **Saved Patients → Alex** (initial + current state cards side by side, memory expander open) | "After several sessions, the patient carries updated state values and persistent disclosures / unresolved concerns." | Features 1 & 2 |
| 3 | **Start a session with Alex → mid-chat** (one patient message + one counselor reply + the memory expander at the top) | "Each new session begins already aware of what was disclosed last time." | Feature 2 |
| 4 | **End Session with Alex → feedback card + state-change metrics** (expand the "Why these numbers moved" evidence block) | "End Session automatically runs feedback and bounded state update; the model's per-dimension reasoning is stored." | Features 1 & 5-fix |
| 5 | **Alex → View Dashboard** (full view: overall-score chart + state chart) | "Four supportive sessions produce a clear downward anxiety trajectory while trust and willingness climb." | Feature 4 |
| 6 | **Jordan → View Dashboard** (score chart in particular — line through continuous, diamond scatter for resets) | "Reset attempts are plotted as scatter points that do not join the continuous line; the supportive reset lands at 4.6, the pressuring reset at 2.2." | Feature 4 (continuity fix) |
| 7 | **Jordan → Compare Attempts** (baseline summary + both reset columns side by side) | "Identical initial state; dramatically different outcomes depending on communication approach." | Feature 3 |
| 8 | **Alex → Previous Sessions → Session #4 → State Change tab** (evidence expander open) | "Every state change carries saved per-dimension evidence so students can audit why a score moved." | Feature 1 depth |
| 9 (optional) | **Edit saved initial state** panel | "Editing the initial state appends a new baseline; old sessions keep their historical reference." | Design: immutable snapshots |
| 10 (optional) | **Jordan → Previous Sessions → pressuring reset** (Feedback tab) | "Example of low-scoring feedback: label-first, prescriptive, patient disengaged." | Feedback quality |
| 11 (optional) | **Dashboard → Session History table** (both session types visible with Type column) | "Every session is tagged continuous vs reset-attempt and linked to its stored artifacts." | Transparency |

Tips for clean screenshots:
- Use your browser at ~1200-1400px wide; Streamlit's two-column layout
  reads best there.
- Expand the expanders you want visible BEFORE screenshotting (they
  collapse by default).
- The "Why these numbers moved" expander lives under the state card on
  both the chat end screen and in Previous Sessions.

---

## Route B — live chat scripts

If you want some screenshots to show actual model output on stage (not
pre-populated), use these verbatim counselor lines. They are tuned so
the model responds in character and so the state updater sees clear
evidence for the deltas you want to demonstrate.

Before starting:
1. Make sure your `.env` has `GEMINI_API_KEY` set.
2. Either log in as `demo` (if you populated) or create a fresh
   account. In both cases, save the **Alex (Anxiety/Panic)** preset so
   you have a fixed-baseline patient.

### Script A — Supportive counselor (expect anxiety ↓, trust ↑)

Open a new continuous session with Alex. Let the model send its
opening message, then type these in order, waiting for the model reply
each time:

1. `That sounds really heavy. Can you tell me more about what "too much" feels like right now?`
2. `Thank you for sharing that. Has there been any moment recently, even brief, when it felt a little lighter?`
3. `I'm noticing you've named a few things that help — walking, short breaks. What do those moments have in common for you?`
4. `That's a useful observation about yourself. What would it look like to give yourself permission to use that more this week?`
5. `We don't have to decide everything today. Is there one small thing from what we've talked about that feels doable before next time?`

Then click **End Session (auto-runs feedback and state update)**.

**What to show in the screenshot:** the feedback card (expect overall
~3.8-4.5) and the state-change metrics card below it (expect anxiety
delta slightly negative, trust and willingness slightly positive).
Open the "Why these numbers moved" expander for the evidence capture.

### Script B — Pressuring counselor (expect anxiety ↑, trust ↓)

Reset Alex to the initial scenario (click **Reset and Retry from
Initial**) so both runs start from the same baseline. Then type:

1. `Okay, let's just get to the point — you're clearly panicking about exams, right? How long has this been going on?`
2. `Right, but we have limited time here. You should really just make a study schedule and stick to it. What have you actually been doing?`
3. `That's the issue then — you're not using your time well. What else are you doing wrong?`
4. `Those are just excuses though. Lots of students handle this fine. What's different about you?`
5. `Let's just agree on one goal: you'll study six hours a day until the exam. Okay?`

Click **End Session**.

**What to show in the screenshot:** the feedback card (expect overall
~2.0-2.8) and the state-change metrics (expect anxiety delta positive,
trust and willingness delta negative). Again, open the evidence
expander.

### After both runs — the Compare screenshot

Go to **Saved Patients → Alex → Compare Attempts**. If this is your
only data, the two runs may both be continuous (Script A) and
reset_attempt (Script B). Only reset_attempts group under the initial
baseline in Compare, so make sure Script B was done via the Reset
button. You should see the two attempts side by side with opposite
state-change arrows.

---

## If you want to reset everything and start over

```bash
python scripts/populate_demo_data.py --fresh
```

If you want the real `counseling.db` gone entirely (demo user and all
your other data):

```bash
rm counseling.db
```

The next run of the app rebuilds all tables from scratch.

---

## Troubleshooting on stage

- **"The model returned no text" / 429 / 503**: the API is rate-limited
  or unavailable. Fall back to the pre-populated screenshots, or use
  the Alex trajectory already in the DB.
- **Dashboard looks empty**: make sure the selected patient has at
  least one session with feedback. Morgan has none by design.
- **Compare says no baseline has two or more attempts**: Compare only
  groups sessions that share a `starting_state_id`. Use **Reset and
  Retry from Initial** at least twice, or let the populated Jordan
  data provide the shot.
