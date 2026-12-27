# Automated School Timetable Generator

A cloud-ready **Python + Streamlit** web application powered by **Google OR-Tools (CP-SAT)** that generates conflict-free school timetables enforcing hard institutional constraints and optimizing soft pedagogical preferences.

## Live Demo

- **Streamlit Community Cloud**: `[Add your deployed Streamlit Community Cloud URL here]`

## Key Features

- **Dual-Mode Home Screen**:
  1. **Create Timetable & Save Data** — full 7-tab CP-SAT timetable generator with **password-encrypted single-file save (`.ttenc`)**, **printable landscape PDF**, multi-sheet **Excel (`.xlsx`)**, and **CSV** exports.
  2. **Timetable Management** — unlock your `.ttenc` file for full daily school operations:
     - **Leave Substitution**: mark absent teachers and auto-assign **fair, subject-independent substitutes** using the **General Daily Max** guard + historical fairness ledger.
     - **Fairness Ledger**: tracks logged substitutions across the month/term inside the `.ttenc` archive with a chart, undo/clear controls, CSV export, and updated `.ttenc` re-export.
     - **Free Teachers & Lab Matrix**: bird's-eye `Day × Period` grid of free faculty (color-coded by headroom) plus Lab/Venue occupancy & clash detection.
     - **Messages & Display Board**: copy-ready **WhatsApp / Email** notices (group summary & per teacher with one-click share links) and a dark-mode **Staffroom Digital Notice Board**.
- **Colorful Subject-Themed UI** — vibrant gradients with subtle inline SVG illustrations from Maths, Physics, Chemistry, Biology, Computer Science, Geography, Literature, and Music/Art.
- **Pre-loaded realistic school dataset** — click **Generate Timetable** immediately on first launch (includes `Rajendra Dhal | PGT Maths | XIIA, XIA, XA, XB` and full faculty with Theory + Lab rows).
- **Tabbed Workflow UI**:
  1. **Schedule Setup** — choose working days (Mon–Fri, Mon–Sat, or custom), period count (6–10), custom start/end timings, Recess/Break slots, and Class-Section list.
  2. **Teachers & Weekly Targets** — simplified workflow with **CSV upload** (plus a one-click **`Load Test CSV (14 Classes, 30 Rows)`** button using `sample_school_teachers.csv`), clean `A. Faculty & Subject Setup` (no daily cap guessing!), `B. Weekly Target Classes` matrix (supports Theory + Lab rows per teacher), and **`C. Auto-Computed Daily Class Distribution`** placed after Section B (`28 ÷ 6 = 4.67 → 4+4+5+5+5+5`). An optional collapsed expander lets you manually override daily caps only for exceptions.
  3. **Combined & Split Rules** — two dedicated sub-tabs:
     - **Combined Sections & Merged Splits**: combine 2+ sections (e.g., `XIIA, XIIB` or `XA, XB`) with **2, 3, or more parallel subjects/teachers** (e.g., **`Maths / Hindi / Odia`**) or merge subjects inside one section (`XIIA` Maths / CS) in **Fixed** or **Auto** mode. Every participating class displays the exact same slash-separated label (`Maths / Hindi / Odia`) in HTML grids, Excel, and CSV exports.
     - **Split-Teacher Subject Rotation**: assign one unified subject (e.g., **`Science`** or **`Social Science / SST`**) whose teacher rotates by day of week (e.g., Mon–Tue Biology, Wed–Thu Physics, Fri–Sat Chemistry; Mon–Tue History, Wed–Thu Geography, Fri–Sat Economics).
  4. **Constraints & Solve** — tune soft-constraint weights, configure time-of-day rules (avoid heavy subjects in last period, keep Games/PT out of Period 1 and peak noon), set solver timeout, and generate with live capacity diagnostics.
  5. **Class Timetables** — color-coded `Day × Period` grids showing Subject, Teacher, Timings, distinct **Combined / Merged** split cards, and Recess blocks.
  6. **Teacher Timetables** — `Day × Period` grids showing Class-Section (e.g. `XA+XB` for combined periods), Subject, cap mode, and **daily load check** (`assigned / max cap`).
  7. **Diagnostics & Export** — solver status (`OPTIMAL` / `FEASIBLE` / `INFEASIBLE`), solve time, objective score, soft-constraint violation breakdown, root-cause infeasibility explanations, and **Excel (`.xlsx`, multi-sheet) & CSV** downloads.

## Project Structure

```text
school-timetable-generator/
├── app.py                       # Streamlit app (Create mode, exports & routing)
├── management_ui.py             # Colorful subject SVG theme, Landing screen & Substitution UI
├── storage.py                   # Encrypted `.ttenc` save/load, PDF generator & substitution engine
├── solver.py                    # Google OR-Tools CP-SAT engine (hard/soft constraints & auto split)
├── sample_school_teachers.csv   # 14-class, 30-row test dataset
├── requirements.txt             # Python dependencies
└── README.md                    # Documentation & deployment guide
```

## Constraints Modeled

### Hard Constraints
- One teacher/subject per class-section per period; no teacher double-booked across classes at the same time.
- Recess/break periods remain blocked (`RECESS`) globally for all classes.
- Strict respect for every teacher's per-day maximum period cap.
- Teachers only teach their assigned class-sections.
- Exact weekly target classes satisfied per `(teacher, class-section)`.

### Soft Constraints (Weighted CP-SAT Objective)
- **No consecutive same-subject periods** in the same class-section (strongly penalized when adjacent without a recess break).
- **Time-window preferences** per subject category: avoid heavy subjects in the last period; keep Activity/Games/PT out of Period 1 and peak noon slots.
- **Even weekly subject distribution** across school days for each class-section.
- **Teacher fatigue guard** (optional): soft penalty for exceeding *N* consecutive teaching periods without a free slot or recess.

## Local Setup & Run

```bash
# 1. Create and activate a virtual environment (Python 3.10–3.13 recommended)
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Launch the Streamlit app
streamlit run app.py
```

## Deploying to Streamlit Community Cloud

1. Push this directory (`app.py`, `solver.py`, `requirements.txt`, `README.md`) to a GitHub repository.
2. Go to [share.streamlit.io](https://share.streamlit.io), select the repository, branch, and set **Main file path** to `app.py`.
3. Click **Deploy**, then paste your live URL into the **Live Demo** section above.
