"""Streamlit web application for Automated School Timetable Generation (OR-Tools CP-SAT)."""

from __future__ import annotations

import html
import io
import os
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from solver import (
    ALL_WEEKDAYS,
    SUBJECT_CATEGORIES,
    Assignment,
    CombinedBlock,
    CombinedTrack,
    PeriodSlot,
    PersonProfile,
    SolverWeights,
    SplitSubjectRule,
    SubjectRotationEntry,
    Teacher,
    TimeWindowRule,
    TimetableInput,
    TimetableResult,
    analyze_feasibility,
    compute_even_daily_targets,
    format_daily_split,
    get_adjacent_teaching_pairs,
    get_teaching_periods,
    group_teachers_by_person,
    person_key_for,
    solve_timetable,
)

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd
import streamlit as st

from management_ui import (
    inject_colorful_theme,
    render_landing_screen,
    render_management_mode,
)
from storage import build_timetable_pdf_bytes, encrypt_timetable_bundle

# ---------------------------------------------------------------------------
# Page Config & Visual Theme
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="School Timetable Generator · CP-SAT",
    page_icon="🗓️",
    layout="wide",
    initial_sidebar_state="expanded",
)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
TEST_CSV_PATH = os.path.join(APP_DIR, "sample_school_teachers.csv")

CATEGORY_STYLES: Dict[str, Dict[str, str]] = {
    "Heavy": {"bg": "#EEF2FF", "border": "#6366F1", "text": "#312E81", "hex": "EEF2FF"},
    "Standard": {"bg": "#F0FDFA", "border": "#14B8A6", "text": "#134E4A", "hex": "F0FDFA"},
    "Language": {"bg": "#FFFBEB", "border": "#F59E0B", "text": "#78350F", "hex": "FFFBEB"},
    "Lab": {"bg": "#F5F3FF", "border": "#8B5CF6", "text": "#4C1D95", "hex": "F5F3FF"},
    "Activity/Games": {"bg": "#ECFDF5", "border": "#10B981", "text": "#064E3B", "hex": "ECFDF5"},
}
COMBINED_STYLE = {"bg": "#FFF1F2", "border": "#E11D48", "text": "#881337", "hex": "FFE4E6"}
ROTATION_STYLE = {"bg": "#F0F9FF", "border": "#0284C7", "text": "#0C4A6E", "hex": "E0F2FE"}

st.markdown(
    """
<style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2.5rem; max-width: 1480px; }
    .hero-banner {
        background: linear-gradient(120deg, #1E293B 0%, #334155 55%, #3730A3 100%);
        color: #FFFFFF; padding: 1.35rem 1.75rem; border-radius: 14px;
        margin-bottom: 1.1rem; box-shadow: 0 8px 24px rgba(15, 23, 42, 0.14);
    }
    .hero-banner h1 { margin: 0 0 0.25rem 0; font-size: 1.72rem; font-weight: 700; color: #FFFFFF; }
    .hero-banner p { margin: 0; font-size: 0.93rem; color: #CBD5E1; }
    .kpi-card {
        background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 11px;
        padding: 0.78rem 1rem; box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04); margin-bottom: 0.45rem;
    }
    .kpi-label { font-size: 0.73rem; font-weight: 600; color: #64748B; text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-value { font-size: 1.28rem; font-weight: 700; color: #0F172A; margin-top: 0.12rem; line-height: 1.2; }
    .kpi-sub { font-size: 0.74rem; color: #64748B; margin-top: 0.15rem; }
    .status-pill { display: inline-block; padding: 0.22rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700; letter-spacing: 0.03em; }
    .pill-optimal { background: #DCFCE7; color: #166534; border: 1px solid #86EFAC; }
    .pill-feasible { background: #DBEAFE; color: #1E40AF; border: 1px solid #93C5FD; }
    .pill-infeasible { background: #FEE2E2; color: #991B1B; border: 1px solid #FCA5A5; }
    .pill-idle { background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; }
    .tt-wrap { overflow-x: auto; border-radius: 12px; border: 1px solid #CBD5E1; box-shadow: 0 3px 12px rgba(15,23,42,0.05); background: #FFFFFF; margin: 0.6rem 0 1.2rem 0; }
    table.tt-grid { width: 100%; border-collapse: collapse; font-size: 0.81rem; min-width: 780px; }
    table.tt-grid th { background: #1E293B; color: #F8FAFC; padding: 0.56rem 0.44rem; text-align: center; font-weight: 600; border-right: 1px solid #334155; vertical-align: middle; }
    table.tt-grid th.recess-hdr { background: #475569; color: #F1F5F9; font-style: italic; }
    table.tt-grid th .hdr-time { display: block; font-size: 0.68rem; font-weight: 400; color: #CBD5E1; margin-top: 2px; }
    table.tt-grid td { border: 1px solid #E2E8F0; padding: 0.44rem 0.4rem; text-align: center; vertical-align: middle; min-width: 102px; }
    table.tt-grid td.day-col { background: #F8FAFC; font-weight: 700; color: #1E293B; min-width: 66px; white-space: nowrap; }
    table.tt-grid td.recess-cell { background: repeating-linear-gradient(-45deg, #F1F5F9, #F1F5F9 6px, #E2E8F0 6px, #E2E8F0 12px); color: #475569; font-weight: 700; font-size: 0.72rem; letter-spacing: 0.08em; min-width: 72px; }
    table.tt-grid td.free-cell { background: #FAFAFA; color: #94A3B8; font-size: 0.76rem; font-style: italic; }
    table.tt-grid td.load-col { background: #F8FAFC; font-weight: 700; white-space: nowrap; min-width: 82px; }
    .cell-card { border-radius: 7px; padding: 0.34rem 0.36rem; text-align: left; border-left: 3.5px solid #6366F1; line-height: 1.24; }
    .cell-card-comb { border-radius: 7px; padding: 0.32rem 0.38rem; text-align: left; border: 1px dashed #E11D48; border-left: 4px solid #E11D48; background: #FFF1F2; color: #881337; line-height: 1.22; }
    .cell-card-rot { border-radius: 7px; padding: 0.32rem 0.38rem; text-align: left; border: 1px solid #BAE6FD; border-left: 4px solid #0284C7; background: #F0F9FF; color: #0C4A6E; line-height: 1.22; }
    .rot-badge { display: inline-block; background: #0284C7; color: #FFFFFF; font-size: 0.59rem; font-weight: 700; letter-spacing: 0.05em; padding: 1px 5px; border-radius: 4px; margin-bottom: 2px; text-transform: uppercase; }
    .comb-badge { display: inline-block; background: #E11D48; color: #FFFFFF; font-size: 0.60rem; font-weight: 700; letter-spacing: 0.05em; padding: 1px 5px; border-radius: 4px; margin-bottom: 3px; text-transform: uppercase; }
    .cell-main { font-weight: 700; font-size: 0.79rem; margin-bottom: 1px; }
    .cell-sub { font-size: 0.69rem; opacity: 0.87; }
    .comb-line { font-size: 0.72rem; margin-top: 2px; border-top: 1px dotted #FDA4AF; padding-top: 2px; }
    .comb-line:first-of-type { border-top: none; padding-top: 0; margin-top: 0; }
    .legend-row { display: flex; flex-wrap: wrap; gap: 0.42rem; margin: 0.35rem 0 0.65rem 0; }
    .legend-chip { font-size: 0.72rem; font-weight: 600; padding: 0.18rem 0.52rem; border-radius: 6px; border-left: 3.5px solid; }
    div[data-testid="stTabs"] button[role="tab"] { font-weight: 600; font-size: 0.87rem; padding: 0.52rem 0.82rem; }
</style>
""",
    unsafe_allow_html=True,
)
inject_colorful_theme()


# ---------------------------------------------------------------------------
# Helpers & Sample Data
# ---------------------------------------------------------------------------

def _target_row_key(name: str, subject: str) -> str:
    return f"{person_key_for(name)}||{subject.strip().lower()}"


def _safe_str(val: object, default: str = "") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    s = str(val).strip()
    return s if s and s.lower() not in ("nan", "none") else default


def _safe_int(val: object, default: int = 0) -> int:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return max(0, int(round(float(val))))
    except (ValueError, TypeError):
        return default


def _parse_list(raw: object) -> List[str]:
    text = _safe_str(raw)
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"[,;/\n]+", text) if p.strip()]
    return list(dict.fromkeys(parts))


def default_periods_df(num_teaching: int = 7) -> pd.DataFrame:
    if num_teaching == 8:
        return pd.DataFrame(
            [
                {"Period": "P1", "Start Time": "08:00", "End Time": "08:40", "Recess": False},
                {"Period": "P2", "Start Time": "08:40", "End Time": "09:20", "Recess": False},
                {"Period": "P3", "Start Time": "09:20", "End Time": "10:00", "Recess": False},
                {"Period": "P4", "Start Time": "10:00", "End Time": "10:40", "Recess": False},
                {"Period": "RECESS", "Start Time": "10:40", "End Time": "11:05", "Recess": True},
                {"Period": "P5", "Start Time": "11:05", "End Time": "11:45", "Recess": False},
                {"Period": "P6", "Start Time": "11:45", "End Time": "12:25", "Recess": False},
                {"Period": "P7", "Start Time": "12:25", "End Time": "13:05", "Recess": False},
                {"Period": "P8", "Start Time": "13:05", "End Time": "13:45", "Recess": False},
            ]
        )
    return pd.DataFrame(
        [
            {"Period": "P1", "Start Time": "08:00", "End Time": "08:40", "Recess": False},
            {"Period": "P2", "Start Time": "08:40", "End Time": "09:20", "Recess": False},
            {"Period": "P3", "Start Time": "09:20", "End Time": "10:00", "Recess": False},
            {"Period": "P4", "Start Time": "10:00", "End Time": "10:40", "Recess": False},
            {"Period": "RECESS", "Start Time": "10:40", "End Time": "11:05", "Recess": True},
            {"Period": "P5", "Start Time": "11:05", "End Time": "11:45", "Recess": False},
            {"Period": "P6", "Start Time": "11:45", "End Time": "12:25", "Recess": False},
            {"Period": "P7", "Start Time": "12:25", "End Time": "13:05", "Recess": False},
        ]
    )


def default_classes() -> List[str]:
    return ["XIIA", "XIA", "XA", "XB"]


def default_teachers_df() -> pd.DataFrame:
    """Compact default faculty & subject rows (daily caps auto-computed by default!)."""
    rows = [
        ("Rajendra Dhal", "PGT", "Mathematics", "Heavy", "XIIA, XIA, XA, XB"),
        ("Anita Sharma", "PGT", "Physics", "Heavy", "XIIA, XIA"),
        ("Anita Sharma", "PGT", "Physics Lab", "Lab", "XIIA, XIA"),
        ("Rajesh Nair", "PGT", "Chemistry", "Heavy", "XIIA, XIA"),
        ("Rajesh Nair", "PGT", "Chemistry Lab", "Lab", "XIIA, XIA"),
        ("Meera Iyer", "PGT", "Computer Science", "Lab", "XIIA, XIA"),
        ("Kavita Menon", "PGT", "English", "Language", "XIIA, XIA"),
        ("Neha Kulkarni", "PGT", "Biology", "Standard", "XIIA, XIA"),
        ("Priya Verma", "TGT", "Geography", "Standard", "XA, XB"),
        ("Deepak Joshi", "TGT", "History", "Standard", "XA, XB"),
        ("Smita Roy", "TGT", "Economics", "Standard", "XA, XB"),
        ("Suresh Patel", "TGT", "English", "Language", "XA, XB"),
        ("Sunita Rao", "TGT", "Hindi", "Language", "XA, XB"),
        ("Vikram Singh", "TGT", "Computer Applications", "Lab", "XA, XB"),
        ("Arjun Chatterjee", "TGT", "Physical Education", "Activity/Games", "XIIA, XIA, XA, XB"),
        ("Rekha Das", "TGT", "Art & Library", "Activity/Games", "XIIA, XIA, XA, XB"),
        ("Manoj Tiwari", "PRT", "Value Ed & Club", "Standard", "XIIA, XIA, XA, XB"),
    ]
    return pd.DataFrame(
        [
            {
                "Teacher Name": n,
                "Designation": d,
                "Subject": s,
                "Category": c,
                "Assigned Classes": a,
            }
            for n, d, s, c, a in rows
        ]
    )


def default_targets_map() -> Dict[str, Dict[str, int]]:
    raw = {
        ("Rajendra Dhal", "Mathematics"): {"XIIA": 4, "XIA": 5, "XA": 5, "XB": 4},
        ("Anita Sharma", "Physics"): {"XIIA": 4, "XIA": 4},
        ("Anita Sharma", "Physics Lab"): {"XIIA": 2, "XIA": 2},
        ("Rajesh Nair", "Chemistry"): {"XIIA": 4, "XIA": 4},
        ("Rajesh Nair", "Chemistry Lab"): {"XIIA": 2, "XIA": 2},
        ("Meera Iyer", "Computer Science"): {"XIIA": 5, "XIA": 6},
        ("Kavita Menon", "English"): {"XIIA": 5, "XIA": 5},
        ("Neha Kulkarni", "Biology"): {"XIIA": 6, "XIA": 6},
        ("Priya Verma", "Geography"): {},
        ("Deepak Joshi", "History"): {},
        ("Smita Roy", "Economics"): {},
        ("Suresh Patel", "English"): {"XA": 4, "XB": 4},
        ("Sunita Rao", "Hindi"): {"XA": 4, "XB": 4},
        ("Vikram Singh", "Computer Applications"): {"XA": 5, "XB": 5},
        ("Arjun Chatterjee", "Physical Education"): {"XIIA": 3, "XIA": 3, "XA": 4, "XB": 4},
        ("Rekha Das", "Art & Library"): {"XIIA": 3, "XIA": 3, "XA": 3, "XB": 4},
        ("Manoj Tiwari", "Value Ed & Club"): {"XIIA": 3, "XIA": 2, "XA": 3, "XB": 3},
    }
    return {_target_row_key(name, subj): dict(vals) for (name, subj), vals in raw.items()}


def default_combined_blocks() -> List[Dict[str, object]]:
    t1 = [
        {"Teacher Name": "Sunita Rao", "Subject Label": "Hindi", "Category": "Language"},
        {"Teacher Name": "Suresh Patel", "Subject Label": "English", "Category": "Language"},
    ]
    t2 = [
        {"Teacher Name": "Rajendra Dhal", "Subject Label": "Mathematics", "Category": "Heavy"},
        {"Teacher Name": "Meera Iyer", "Subject Label": "Computer Science", "Category": "Lab"},
    ]
    return [
        {
            "id": "CB1", "name": "XA+XB Language Split", "classes": ["XA", "XB"],
            "slot_mode": "Fixed", "fixed_slots": [("Wed", 3), ("Fri", 3)],
            "weekly_periods": 2, "enabled": True,
            "tracks": t1, "tracks_src": pd.DataFrame(t1), "tracks_ver": 0,
        },
        {
            "id": "CB2", "name": "XIIA Maths / CS Split", "classes": ["XIIA"],
            "slot_mode": "Fixed", "fixed_slots": [("Thu", 2)],
            "weekly_periods": 1, "enabled": True,
            "tracks": t2, "tracks_src": pd.DataFrame(t2), "tracks_ver": 0,
        },
    ]


def default_rotation_rules() -> List[Dict[str, object]]:
    e1 = [
        {"Days": "Mon, Tue", "Teacher Name": "Neha Kulkarni", "Branch / Label": "Biology", "Periods/Day": 1},
        {"Days": "Wed, Thu", "Teacher Name": "Anita Sharma", "Branch / Label": "Physics", "Periods/Day": 1},
        {"Days": "Fri, Sat", "Teacher Name": "Rajesh Nair", "Branch / Label": "Chemistry", "Periods/Day": 1},
    ]
    e2 = [
        {"Days": "Mon, Tue", "Teacher Name": "Deepak Joshi", "Branch / Label": "History", "Periods/Day": 1},
        {"Days": "Wed, Thu", "Teacher Name": "Priya Verma", "Branch / Label": "Geography", "Periods/Day": 1},
        {"Days": "Fri, Sat", "Teacher Name": "Smita Roy", "Branch / Label": "Economics", "Periods/Day": 1},
    ]
    return [
        {
            "id": "ROT1", "subject_name": "Science", "subject_category": "Heavy",
            "classes": ["XA", "XB"], "enabled": True,
            "entries": e1, "entries_src": pd.DataFrame(e1), "entries_ver": 0,
        },
        {
            "id": "ROT2", "subject_name": "Social Science", "subject_category": "Standard",
            "classes": ["XA", "XB"], "enabled": True,
            "entries": e2, "entries_src": pd.DataFrame(e2), "entries_ver": 0,
        },
    ]


def parse_teachers_csv_to_state(df_raw: pd.DataFrame) -> Tuple[List[str], pd.DataFrame, Dict[str, Dict[str, int]], List[str]]:
    """Parse uploaded/sample CSV (`Teacher Name, Subject, Category, Assigned, <Classes...>`) safely.

    Auto-syncs `Assigned Classes` with any class column having target > 0 and
    returns (classes, teachers_df, targets_map, notes).
    """
    df = df_raw.copy()
    df.columns = [str(c).strip() for c in df.columns]
    meta_cols = {"Teacher Name", "Subject", "Category", "Assigned", "Assigned Classes", "Designation"}
    class_cols = [c for c in df.columns if c not in meta_cols and c]

    t_rows = []
    targets_map: Dict[str, Dict[str, int]] = {}
    notes: List[str] = []

    for _, r in df.iterrows():
        name = _safe_str(r.get("Teacher Name"))
        subj = _safe_str(r.get("Subject"))
        if not name:
            continue
        cat = _safe_str(r.get("Category"), "Standard")
        if cat not in SUBJECT_CATEGORIES:
            cat = "Standard"
        desig = _safe_str(r.get("Designation"), "PGT" if any(x in name for x in ()) else "TGT")
        assigned_raw = _parse_list(r.get("Assigned") if "Assigned" in df.columns else r.get("Assigned Classes"))
        nonzero_cls = [c for c in class_cols if _safe_int(r.get(c, 0)) > 0]
        # Merge Assigned with nonzero so CSV targets are never silently dropped!
        merged_assigned = list(dict.fromkeys([c for c in class_cols if c in set(assigned_raw) | set(nonzero_cls)]))
        missing_in_assigned = sorted(set(nonzero_cls) - set(assigned_raw))
        if missing_in_assigned:
            notes.append(f"Auto-added {', '.join(missing_in_assigned)} to Assigned for {name} ({subj}) because weekly target > 0.")

        t_rows.append(
            {
                "Teacher Name": name,
                "Designation": desig,
                "Subject": subj or "General",
                "Category": cat,
                "Assigned Classes": ", ".join(merged_assigned),
            }
        )
        rkey = _target_row_key(name, subj or "General")
        targets_map[rkey] = {c: _safe_int(r.get(c, 0)) for c in class_cols}

    return class_cols, pd.DataFrame(t_rows), targets_map, notes


def load_csv_into_session(df_raw: pd.DataFrame, teaching_periods: Optional[int] = None) -> List[str]:
    classes, t_df, targets_map, notes = parse_teachers_csv_to_state(df_raw)
    if not classes or t_df.empty:
        return ["CSV must contain 'Teacher Name', 'Subject', and at least one class column."]

    if teaching_periods is not None:
        p_df = default_periods_df(teaching_periods)
        st.session_state.periods_df = p_df.copy()
        st.session_state.periods_src = p_df.copy()
        st.session_state.periods_ver += 1

    st.session_state.classes = list(classes)
    st.session_state.cls_src = pd.DataFrame({"Class-Section": classes})
    st.session_state.cls_ver += 1

    st.session_state.teachers_df = t_df.copy()
    st.session_state.teachers_src = t_df.copy()
    st.session_state.teachers_ver += 1

    st.session_state.targets_map = targets_map
    st.session_state.manual_overrides = {}
    st.session_state.override_ver += 1
    st.session_state.matrix_struct_sig = None
    st.session_state.matrix_ver += 1

    # Clear combined/rotation rules when loading a different class schema so old rules don't clash
    st.session_state.combined_blocks = []
    st.session_state.rotation_rules = []
    st.session_state.last_result = None
    st.session_state.last_input = None
    return notes


def build_current_teachers_csv() -> str:
    classes = list(st.session_state.classes)
    t_df = st.session_state.teachers_df
    tmap = st.session_state.targets_map
    rows = []
    for r in t_df.to_dict("records"):
        name = _safe_str(r.get("Teacher Name"))
        subj = _safe_str(r.get("Subject"))
        if not name:
            continue
        rkey = _target_row_key(name, subj)
        tg = tmap.get(rkey, {})
        row: Dict[str, object] = {
            "Teacher Name": name,
            "Subject": subj,
            "Category": _safe_str(r.get("Category"), "Standard"),
            "Assigned": _safe_str(r.get("Assigned Classes")),
        }
        for c in classes:
            row[c] = _safe_int(tg.get(c, 0))
        rows.append(row)
    return pd.DataFrame(rows).to_csv(index=False)


def init_state(force: bool = False) -> None:
    if force or "initialized" not in st.session_state:
        st.session_state.initialized = True
        if "app_mode" not in st.session_state:
            st.session_state.app_mode = None  # Landing screen: Create vs Management
        st.session_state.school_name = st.session_state.get("school_name", "School Timetable")
        st.session_state.ttenc_save_pwd = st.session_state.get("ttenc_save_pwd", "")
        if "mgmt_input" not in st.session_state:
            st.session_state.mgmt_input = None
            st.session_state.mgmt_result = None
            st.session_state.mgmt_meta = {}
            st.session_state.mgmt_subs = {}
        st.session_state.days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

        p_df = default_periods_df(7)
        st.session_state.periods_df = p_df.copy()
        st.session_state.periods_src = p_df.copy()
        st.session_state.periods_ver = st.session_state.get("periods_ver", 0) + 1

        cls_list = default_classes()
        st.session_state.classes = list(cls_list)
        st.session_state.cls_src = pd.DataFrame({"Class-Section": cls_list})
        st.session_state.cls_ver = st.session_state.get("cls_ver", 0) + 1

        t_df = default_teachers_df()
        st.session_state.teachers_df = t_df.copy()
        st.session_state.teachers_src = t_df.copy()
        st.session_state.teachers_ver = st.session_state.get("teachers_ver", 0) + 1

        st.session_state.targets_map = default_targets_map()
        st.session_state.matrix_struct_sig = None
        st.session_state.matrix_src = pd.DataFrame()
        st.session_state.matrix_ver = st.session_state.get("matrix_ver", 0) + 1

        # Optional per-teacher manual daily cap override (empty => everyone auto-balances!)
        st.session_state.manual_overrides = {}
        st.session_state.override_ver = st.session_state.get("override_ver", 0) + 1
        st.session_state.override_sig = None
        st.session_state.override_src = pd.DataFrame()

        st.session_state.combined_blocks = default_combined_blocks()
        st.session_state.next_cb_num = 3
        st.session_state.rotation_rules = default_rotation_rules()
        st.session_state.next_rot_num = 3
        st.session_state.csv_import_notes = []

        st.session_state.avoid_first = ["Activity/Games"]
        st.session_state.avoid_last = ["Heavy"]
        st.session_state.avoid_noon = ["Activity/Games"]
        st.session_state.peak_noon_indices = [7]
        st.session_state.prefer_before_recess = ["Heavy"]
        st.session_state.prefer_after_recess = ["Lab"]
        st.session_state.same_period_categories = ["Heavy", "Standard", "Language"]
        st.session_state.same_period_min_days = 3
        st.session_state.same_period_max_days = 5
        st.session_state.w_consec = 100
        st.session_state.w_balance = 35
        st.session_state.w_last = 30
        st.session_state.w_first = 30
        st.session_state.w_noon = 25
        st.session_state.w_before_recess = 40
        st.session_state.w_after_recess = 45
        st.session_state.w_same_period = 60
        st.session_state.w_fatigue = 5
        st.session_state.max_consec_teacher = 3
        st.session_state.timeout_sec = 15
        st.session_state.random_seed = 42
        st.session_state.last_result = None
        st.session_state.last_input = None


init_state()


# ---------------------------------------------------------------------------
# Model Builders
# ---------------------------------------------------------------------------

def _rebuild_periods_df(existing: pd.DataFrame, target_count: int) -> pd.DataFrame:
    rows = existing.to_dict("records")
    if target_count <= len(rows):
        out = rows[:target_count]
    else:
        out = list(rows)
        last_end = _safe_str(out[-1].get("End Time"), "13:00") if out else "08:00"
        try:
            cur_dt = datetime.strptime(last_end, "%H:%M")
        except ValueError:
            cur_dt = datetime.strptime("13:00", "%H:%M")
        while len(out) < target_count:
            nxt_dt = cur_dt + timedelta(minutes=40)
            out.append({"Period": f"P{len(out) + 1}", "Start Time": cur_dt.strftime("%H:%M"), "End Time": nxt_dt.strftime("%H:%M"), "Recess": False})
            cur_dt = nxt_dt
    return pd.DataFrame(out)


def _build_period_slots(df: pd.DataFrame) -> List[PeriodSlot]:
    slots: List[PeriodSlot] = []
    teach_num = 1
    for i, row in enumerate(df.to_dict("records"), start=1):
        is_recess = bool(row.get("Recess", False)) if not pd.isna(row.get("Recess", False)) else False
        raw_label = _safe_str(row.get("Period"))
        if is_recess:
            label = raw_label or "RECESS"
        else:
            label = raw_label if (raw_label and raw_label.upper() != "RECESS") else f"P{teach_num}"
            teach_num += 1
        slots.append(PeriodSlot(i, label, _safe_str(row.get("Start Time"), "08:00"), _safe_str(row.get("End Time"), "08:40"), is_recess))
    return slots


def _build_teachers_from_state() -> List[Teacher]:
    teachers: List[Teacher] = []
    df = st.session_state.teachers_df
    targets_map = st.session_state.targets_map
    overrides = st.session_state.manual_overrides
    for idx, row in enumerate(df.to_dict("records")):
        name = _safe_str(row.get("Teacher Name"))
        if not name:
            continue
        subj = _safe_str(row.get("Subject"), "General")
        desig = _safe_str(row.get("Designation"), "TGT")
        cat = _safe_str(row.get("Category"), "Standard")
        if cat not in SUBJECT_CATEGORIES:
            cat = "Standard"
        assigned = _parse_list(row.get("Assigned Classes"))
        pk = person_key_for(name)
        ov = overrides.get(pk, {})
        manual_on = bool(ov.get("manual", False))
        same_cap = bool(ov.get("same_cap", False))
        all_day_max = _safe_int(ov.get("all_day_max"), 4)
        max_per_day = {
            d: (all_day_max if same_cap else _safe_int(ov.get(f"Max {d}"), 4))
            for d in ALL_WEEKDAYS
        }
        rkey = _target_row_key(name, subj)
        t_targets = targets_map.get(rkey, {})
        weekly_targets = {c: _safe_int(t_targets.get(c, 0)) for c in assigned}
        slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{name}_{subj}").strip("_")
        teachers.append(
            Teacher(
                id=f"T{idx + 1:02d}_{slug}",
                name=name,
                designation=desig,
                subject=subj,
                subject_category=cat,
                assigned_classes=assigned,
                max_per_day=max_per_day,
                weekly_targets=weekly_targets,
                same_cap_all_days=same_cap,
                fixed_daily_cap=all_day_max,
                manual_cap_override=manual_on,
            )
        )
    return teachers


def _build_combined_blocks_from_state(teachers: List[Teacher]) -> List[CombinedBlock]:
    p_by_key = {pr.person_key: pr for pr in group_teachers_by_person(teachers)}
    blocks: List[CombinedBlock] = []
    for raw in st.session_state.combined_blocks:
        tracks: List[CombinedTrack] = []
        for tr in raw.get("tracks", []):
            t_name = _safe_str(tr.get("Teacher Name"))
            if not t_name:
                continue
            pr = p_by_key.get(person_key_for(t_name))
            subj_label = _safe_str(tr.get("Subject Label"), pr.primary_teacher.subject if pr else "Combined")
            cat = _safe_str(tr.get("Category"), pr.primary_teacher.subject_category if pr else "Standard")
            if cat not in SUBJECT_CATEGORIES:
                cat = "Standard"
            tracks.append(CombinedTrack(pr.primary_teacher.id if pr else f"MISSING_{t_name}", pr.name if pr else t_name, pr.designation if pr else "", subj_label, cat))
        fixed_slots = [(str(d), int(p_idx)) for d, p_idx in raw.get("fixed_slots", [])]
        blocks.append(CombinedBlock(str(raw.get("id", "CB")), _safe_str(raw.get("name"), "Combined Block"), list(raw.get("classes", [])), tracks, str(raw.get("slot_mode", "Fixed")), fixed_slots, _safe_int(raw.get("weekly_periods"), 1), bool(raw.get("enabled", True))))
    return blocks


def _build_rotation_rules_from_state(teachers: List[Teacher]) -> List[SplitSubjectRule]:
    p_by_key = {pr.person_key: pr for pr in group_teachers_by_person(teachers)}
    rules: List[SplitSubjectRule] = []
    for raw in st.session_state.rotation_rules:
        entries: List[SubjectRotationEntry] = []
        for e in raw.get("entries", []):
            t_name = _safe_str(e.get("Teacher Name"))
            days_list = _parse_list(e.get("Days"))
            if not t_name and not days_list:
                continue
            pr = p_by_key.get(person_key_for(t_name))
            entries.append(SubjectRotationEntry(days_list, pr.primary_teacher.id if pr else f"MISSING_{t_name}", pr.name if pr else t_name, pr.designation if pr else "", _safe_str(e.get("Branch / Label")), _safe_int(e.get("Periods/Day"), 1)))
        cat = _safe_str(raw.get("subject_category"), "Standard")
        if cat not in SUBJECT_CATEGORIES:
            cat = "Standard"
        rules.append(SplitSubjectRule(str(raw.get("id", "ROT")), _safe_str(raw.get("subject_name"), "Split Subject"), cat, list(raw.get("classes", [])), entries, bool(raw.get("enabled", True))))
    return rules


def _combined_counts(blocks: List[CombinedBlock]) -> Tuple[Dict[str, int], Dict[str, int]]:
    cls_cnt: Dict[str, int] = {}
    p_cnt: Dict[str, int] = {}
    for b in blocks:
        if not b.enabled:
            continue
        cnt = b.period_count
        for c in dict.fromkeys(b.classes):
            cls_cnt[c] = cls_cnt.get(c, 0) + cnt
        for pk in {tr.person_key for tr in b.tracks}:
            p_cnt[pk] = p_cnt.get(pk, 0) + cnt
    return cls_cnt, p_cnt


def _rotation_counts(rules: List[SplitSubjectRule], active_days: List[str]) -> Tuple[Dict[str, int], Dict[str, int]]:
    day_set = set(active_days)
    cls_cnt: Dict[str, int] = {}
    p_cnt: Dict[str, int] = {}
    for r in rules:
        if not r.enabled:
            continue
        r_classes = list(dict.fromkeys(r.classes))
        for e in r.entries:
            ppd = max(0, int(e.periods_per_day))
            n_days = len(set(e.days) & day_set)
            if ppd == 0 or n_days == 0:
                continue
            for c in r_classes:
                cls_cnt[c] = cls_cnt.get(c, 0) + ppd * n_days
                p_cnt[e.person_key] = p_cnt.get(e.person_key, 0) + ppd * n_days
    return cls_cnt, p_cnt


def _build_timetable_input() -> TimetableInput:
    days = list(st.session_state.days)
    periods = _build_period_slots(st.session_state.periods_df)
    classes = [c.strip() for c in st.session_state.classes if c.strip()]
    teachers = _build_teachers_from_state()
    combined_blocks = _build_combined_blocks_from_state(teachers)
    rotation_rules = _build_rotation_rules_from_state(teachers)
    teaching_indices = {p.index for p in get_teaching_periods(periods)}
    peak_noon = [i for i in st.session_state.peak_noon_indices if i in teaching_indices]
    time_rules = TimeWindowRule(
        avoid_first_period=list(st.session_state.avoid_first),
        avoid_last_period=list(st.session_state.avoid_last),
        avoid_peak_noon_periods=list(st.session_state.avoid_noon),
        peak_noon_period_indices=peak_noon,
        prefer_before_recess=list(st.session_state.get("prefer_before_recess", ["Heavy"])),
        prefer_after_recess=list(st.session_state.get("prefer_after_recess", ["Lab"])),
        same_period_categories=list(st.session_state.get("same_period_categories", ["Heavy", "Standard", "Language"])),
        same_period_min_days=int(st.session_state.get("same_period_min_days", 3)),
        same_period_max_days=int(st.session_state.get("same_period_max_days", 5)),
    )
    weights = SolverWeights(
        consecutive_same_subject=int(st.session_state.w_consec),
        avoid_last_period=int(st.session_state.w_last),
        avoid_first_period=int(st.session_state.w_first),
        avoid_peak_noon=int(st.session_state.w_noon),
        prefer_before_recess=int(st.session_state.get("w_before_recess", 40)),
        prefer_after_recess=int(st.session_state.get("w_after_recess", 45)),
        same_period_consistency=int(st.session_state.get("w_same_period", 60)),
        daily_balance=int(st.session_state.w_balance),
        teacher_fatigue=int(st.session_state.w_fatigue),
    )
    return TimetableInput(days, periods, classes, teachers, combined_blocks, rotation_rules, time_rules, weights, float(st.session_state.timeout_sec), int(st.session_state.max_consec_teacher), int(st.session_state.random_seed))


def _run_solver() -> None:
    inp = _build_timetable_input()
    with st.spinner("Running Google OR-Tools CP-SAT solver..."):
        result = solve_timetable(inp)
    st.session_state.last_input = inp
    st.session_state.last_result = result


def _status_badge_html(status: Optional[str]) -> str:
    if not status:
        return '<span class="status-pill pill-idle">READY TO GENERATE</span>'
    if status == "OPTIMAL":
        return '<span class="status-pill pill-optimal">OPTIMAL</span>'
    if status == "FEASIBLE":
        return '<span class="status-pill pill-feasible">FEASIBLE</span>'
    return f'<span class="status-pill pill-infeasible">{html.escape(status)}</span>'


def _render_legend_html() -> str:
    chips = [
        f'<span class="legend-chip" style="background:{s["bg"]};border-left-color:{s["border"]};color:{s["text"]};">{html.escape(c)}</span>'
        for c, s in CATEGORY_STYLES.items()
    ]
    chips.append(f'<span class="legend-chip" style="background:{COMBINED_STYLE["bg"]};border-left-color:{COMBINED_STYLE["border"]};color:{COMBINED_STYLE["text"]};">Combined / Merged</span>')
    chips.append(f'<span class="legend-chip" style="background:{ROTATION_STYLE["bg"]};border-left-color:{ROTATION_STYLE["border"]};color:{ROTATION_STYLE["text"]};">Split-Teacher Rotation</span>')
    chips.append('<span class="legend-chip" style="background:#E2E8F0;border-left-color:#64748B;color:#334155;">RECESS</span>')
    return f'<div class="legend-row">{"".join(chips)}</div>'


def _kpi_card(label: str, value: str, sub: str = "") -> str:
    sub_html = f'<div class="kpi-sub">{html.escape(sub)}</div>' if sub else ""
    return f'<div class="kpi-card"><div class="kpi-label">{html.escape(label)}</div><div class="kpi-value">{html.escape(value)}</div>{sub_html}</div>'


def _get_person_day_load(result: TimetableResult, profile: PersonProfile, day: str) -> int:
    if result.person_daily_loads and profile.person_key in result.person_daily_loads:
        return result.person_daily_loads[profile.person_key].get(day, 0)
    return result.teacher_daily_loads.get(profile.primary_teacher.id, {}).get(day, 0)


def _get_person_day_cap(result: TimetableResult, profile: PersonProfile, day: str, slots_per_day: int) -> int:
    if result.person_effective_caps and profile.person_key in result.person_effective_caps:
        return result.person_effective_caps[profile.person_key].get(day, slots_per_day)
    return profile.effective_day_cap(day, slots_per_day)


# ---------------------------------------------------------------------------
# HTML Timetable Renderers
# ---------------------------------------------------------------------------

def _render_class_grid_html(inp: TimetableInput, result: TimetableResult, class_name: str, orientation: str = "Day × Period") -> str:
    slot_map: Dict[Tuple[str, int], List[Assignment]] = {}
    for a in result.assignments:
        if a.class_name == class_name:
            slot_map.setdefault((a.day, a.period_index), []).append(a)

    def _cell_html(day: str, p: PeriodSlot) -> str:
        if p.is_recess:
            return '<td class="recess-cell">RECESS</td>'
        items = slot_map.get((day, p.index), [])
        if not items:
            return '<td class="free-cell">FREE</td>'
        if len(items) == 1 and not items[0].is_combined:
            a = items[0]
            if a.is_rotation:
                badge = a.rotation_sub_label or "ROTATION"
                return f'<td><div class="cell-card-rot"><span class="rot-badge">{html.escape(badge)}</span><div class="cell-main">{html.escape(a.subject)}</div><div class="cell-sub">{html.escape(a.teacher_name)}</div></div></td>'
            st_cfg = CATEGORY_STYLES.get(a.subject_category, CATEGORY_STYLES["Standard"])
            return f'<td><div class="cell-card" style="background:{st_cfg["bg"]};border-left-color:{st_cfg["border"]};color:{st_cfg["text"]};"><div class="cell-main">{html.escape(a.subject)}</div><div class="cell-sub">{html.escape(a.teacher_name)}</div></div></td>'
        shared = items[0].combined_classes or [class_name]
        badge_txt = f'COMBINED · {"+".join(shared)}' if len(shared) > 1 else "MERGED SPLIT"
        subj_joined = " / ".join(dict.fromkeys(a.subject for a in items))
        teachers_joined = " · ".join(dict.fromkeys(a.teacher_name for a in items))
        return (
            f'<td><div class="cell-card-comb">'
            f'<span class="comb-badge">{html.escape(badge_txt)}</span>'
            f'<div class="cell-main">{html.escape(subj_joined)}</div>'
            f'<div class="cell-sub">{html.escape(teachers_joined)}</div>'
            f'</div></td>'
        )

    parts = ['<div class="tt-wrap"><table class="tt-grid"><thead><tr>']
    if orientation == "Day × Period":
        parts.append("<th>Day</th>")
        for p in inp.periods:
            cls_hdr = ' class="recess-hdr"' if p.is_recess else ""
            parts.append(f'<th{cls_hdr}>{html.escape(p.label)}<span class="hdr-time">{html.escape(p.time_range)}</span></th>')
        parts.append("</tr></thead><tbody>")
        for d in inp.days:
            parts.append(f'<tr><td class="day-col">{html.escape(d)}</td>')
            for p in inp.periods:
                parts.append(_cell_html(d, p))
            parts.append("</tr>")
    else:
        parts.append("<th>Period / Time</th>")
        for d in inp.days:
            parts.append(f"<th>{html.escape(d)}</th>")
        parts.append("</tr></thead><tbody>")
        for p in inp.periods:
            ls = ' style="background:#E2E8F0;color:#475569;font-style:italic;"' if p.is_recess else ""
            parts.append(f'<tr><td class="day-col"{ls}>{html.escape(p.label)}<div style="font-size:0.68rem;font-weight:400;color:#64748B;">{html.escape(p.time_range)}</div></td>')
            for d in inp.days:
                parts.append(_cell_html(d, p))
            parts.append("</tr>")
    parts.append("</tbody></table></div>")
    return "".join(parts)


def _render_person_grid_html(inp: TimetableInput, result: TimetableResult, profile: PersonProfile) -> str:
    slot_map: Dict[Tuple[str, int], List[Assignment]] = {}
    for a in result.assignments:
        if a.person_key == profile.person_key:
            slot_map.setdefault((a.day, a.period_index), []).append(a)
    slots_per_day = len(get_teaching_periods(inp.periods))
    parts = ['<div class="tt-wrap"><table class="tt-grid"><thead><tr><th>Day</th>']
    for p in inp.periods:
        cls_hdr = ' class="recess-hdr"' if p.is_recess else ""
        parts.append(f'<th{cls_hdr}>{html.escape(p.label)}<span class="hdr-time">{html.escape(p.time_range)}</span></th>')
    parts.append("<th>Daily Load</th></tr></thead><tbody>")

    for d in inp.days:
        parts.append(f'<tr><td class="day-col">{html.escape(d)}</td>')
        for p in inp.periods:
            if p.is_recess:
                parts.append('<td class="recess-cell">RECESS</td>')
            else:
                items = slot_map.get((d, p.index), [])
                if not items:
                    parts.append('<td class="free-cell">—</td>')
                elif items[0].is_combined:
                    a = items[0]
                    cls_label = "+".join(dict.fromkeys(a.combined_classes or [x.class_name for x in items]))
                    tag = "COMBINED" if len(a.combined_classes) > 1 else "MERGED"
                    parts.append(f'<td><div class="cell-card-comb"><span class="comb-badge">{tag}</span><div class="cell-main">{html.escape(cls_label)}</div><div class="cell-sub">{html.escape(a.subject)}</div></div></td>')
                elif items[0].is_rotation:
                    a = items[0]
                    badge = a.rotation_sub_label or "ROTATION"
                    parts.append(f'<td><div class="cell-card-rot"><span class="rot-badge">{html.escape(badge)}</span><div class="cell-main">{html.escape(a.class_name)}</div><div class="cell-sub">{html.escape(a.subject)}</div></div></td>')
                else:
                    a = items[0]
                    st_cfg = CATEGORY_STYLES.get(a.subject_category, CATEGORY_STYLES["Standard"])
                    parts.append(f'<td><div class="cell-card" style="background:{st_cfg["bg"]};border-left-color:{st_cfg["border"]};color:{st_cfg["text"]};"><div class="cell-main">{html.escape(a.class_name)}</div><div class="cell-sub">{html.escape(a.subject)}</div></div></td>')
        assigned_load = _get_person_day_load(result, profile, d)
        cap = _get_person_day_cap(result, profile, d, slots_per_day)
        ok = assigned_load <= cap
        color = "#166534" if ok else "#991B1B"
        bg = "#DCFCE7" if assigned_load == cap else ("#F0FDF4" if ok else "#FEE2E2")
        parts.append(f'<td class="load-col" style="background:{bg};color:{color};">{assigned_load} / {cap} <span style="font-size:0.68rem;">{"OK" if ok else "OVER"}</span></td></tr>')
    parts.append("</tbody></table></div>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Export Builders (CSV & Multi-Sheet Excel)
# ---------------------------------------------------------------------------

def _safe_sheet_name(raw: str, used: set[str]) -> str:
    cleaned = re.sub(r"[:\\/?*\[\]]+", " ", raw).strip() or "Sheet"
    base = cleaned[:28]
    candidate, n = base, 2
    while candidate.lower() in used:
        suffix = f"_{n}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        n += 1
    used.add(candidate.lower())
    return candidate


def _style_sheet_grid(ws, title: str, subtitle: str, header_row: int, last_col: int, last_row: int) -> None:
    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    tcell = ws.cell(row=1, column=1, value=title)
    tcell.font = Font(bold=True, size=14, color="FFFFFF")
    tcell.fill = PatternFill("solid", fgColor="1E293B")
    tcell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=last_col)
    scell = ws.cell(row=2, column=1, value=subtitle)
    scell.font = Font(italic=True, size=10, color="475569")
    scell.fill = PatternFill("solid", fgColor="F1F5F9")
    scell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 20
    for col in range(1, last_col + 1):
        hcell = ws.cell(row=header_row, column=col)
        hcell.font = Font(bold=True, size=10, color="FFFFFF")
        hcell.fill = PatternFill("solid", fgColor="64748B" if (hcell.value and "RECESS" in str(hcell.value).upper()) else "334155")
        hcell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        hcell.border = border
    ws.row_dimensions[header_row].height = 30
    for r in range(header_row + 1, last_row + 1):
        ws.row_dimensions[r].height = 46
        for c in range(1, last_col + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if c == 1:
                cell.font = Font(bold=True, color="1E293B")
                cell.fill = PatternFill("solid", fgColor="F8FAFC")
    ws.column_dimensions["A"].width = 14
    for c in range(2, last_col + 1):
        ws.column_dimensions[get_column_letter(c)].width = 23
    ws.freeze_panes = ws.cell(row=header_row + 1, column=2)


def _write_class_sheet(ws, inp: TimetableInput, result: TimetableResult, cls: str) -> None:
    slot_map: Dict[Tuple[str, int], List[Assignment]] = {}
    for a in result.assignments:
        if a.class_name == cls:
            slot_map.setdefault((a.day, a.period_index), []).append(a)
    header_row = 4
    ws.cell(row=header_row, column=1, value="Day")
    for idx, p in enumerate(inp.periods, start=2):
        ws.cell(row=header_row, column=idx, value=f"{p.label}\n{p.time_range}")
    for r_off, d in enumerate(inp.days, start=1):
        r = header_row + r_off
        ws.cell(row=r, column=1, value=d)
        for c_off, p in enumerate(inp.periods, start=2):
            cell = ws.cell(row=r, column=c_off)
            if p.is_recess:
                cell.value = "RECESS"
                cell.fill = PatternFill("solid", fgColor="E2E8F0")
                cell.font = Font(bold=True, italic=True, color="475569")
            else:
                items = slot_map.get((d, p.index), [])
                if not items:
                    cell.value = "FREE"
                    cell.fill = PatternFill("solid", fgColor="FAFAFA")
                    cell.font = Font(italic=True, color="94A3B8")
                elif len(items) == 1 and not items[0].is_combined:
                    a = items[0]
                    if a.is_rotation:
                        sub_txt = f" [{a.rotation_sub_label}]" if a.rotation_sub_label else " [Rotation]"
                        cell.value = f"{a.subject}{sub_txt}\n({a.teacher_name})"
                        cell.fill = PatternFill("solid", fgColor=ROTATION_STYLE["hex"])
                        cell.font = Font(size=9, bold=True, color="0C4A6E")
                    else:
                        cell.value = f"{a.subject}\n({a.teacher_name})"
                        cell.fill = PatternFill("solid", fgColor=CATEGORY_STYLES.get(a.subject_category, CATEGORY_STYLES["Standard"])["hex"])
                        cell.font = Font(size=9, color="0F172A")
                else:
                    shared = "+".join(items[0].combined_classes or [cls])
                    tag = f"COMBINED: {shared}" if len(items[0].combined_classes) > 1 else "MERGED"
                    subj_joined = " / ".join(dict.fromkeys(a.subject for a in items))
                    teachers_joined = " / ".join(dict.fromkeys(a.teacher_name for a in items))
                    cell.value = f"{subj_joined}\n({tag})\n{teachers_joined}"
                    cell.fill = PatternFill("solid", fgColor=COMBINED_STYLE["hex"])
                    cell.font = Font(size=8.5, bold=True, color="881337")
    _style_sheet_grid(ws, f"Class Timetable — {cls}", f"Status: {result.status} | Generated with Google OR-Tools CP-SAT", header_row, 1 + len(inp.periods), header_row + len(inp.days))


def _write_person_sheet(ws, inp: TimetableInput, result: TimetableResult, profile: PersonProfile) -> None:
    slot_map: Dict[Tuple[str, int], List[Assignment]] = {}
    for a in result.assignments:
        if a.person_key == profile.person_key:
            slot_map.setdefault((a.day, a.period_index), []).append(a)
    slots_per_day = len(get_teaching_periods(inp.periods))
    header_row = 4
    ws.cell(row=header_row, column=1, value="Day")
    for idx, p in enumerate(inp.periods, start=2):
        ws.cell(row=header_row, column=idx, value=f"{p.label}\n{p.time_range}")
    load_col = 2 + len(inp.periods)
    ws.cell(row=header_row, column=load_col, value="Load /\nMax Cap")
    for r_off, d in enumerate(inp.days, start=1):
        r = header_row + r_off
        ws.cell(row=r, column=1, value=d)
        for c_off, p in enumerate(inp.periods, start=2):
            cell = ws.cell(row=r, column=c_off)
            if p.is_recess:
                cell.value = "RECESS"
                cell.fill = PatternFill("solid", fgColor="E2E8F0")
                cell.font = Font(bold=True, italic=True, color="475569")
            else:
                items = slot_map.get((d, p.index), [])
                if not items:
                    cell.value = "—"
                    cell.font = Font(color="94A3B8")
                elif items[0].is_combined:
                    a = items[0]
                    cls_lbl = "+".join(dict.fromkeys(a.combined_classes or [x.class_name for x in items]))
                    cell.value = f"{cls_lbl} [{'Combined' if len(a.combined_classes) > 1 else 'Merged'}]\n{a.subject}"
                    cell.fill = PatternFill("solid", fgColor=COMBINED_STYLE["hex"])
                    cell.font = Font(size=8.5, bold=True, color="881337")
                elif items[0].is_rotation:
                    a = items[0]
                    sub_txt = f" ({a.rotation_sub_label})" if a.rotation_sub_label else ""
                    cell.value = f"{a.class_name}\n{a.subject}{sub_txt}"
                    cell.fill = PatternFill("solid", fgColor=ROTATION_STYLE["hex"])
                    cell.font = Font(size=9, bold=True, color="0C4A6E")
                else:
                    a = items[0]
                    cell.value = f"{a.class_name}\n{a.subject}"
                    cell.fill = PatternFill("solid", fgColor=CATEGORY_STYLES.get(a.subject_category, CATEGORY_STYLES["Standard"])["hex"])
                    cell.font = Font(size=9, color="0F172A")
        assigned = _get_person_day_load(result, profile, d)
        cap = _get_person_day_cap(result, profile, d, slots_per_day)
        lcell = ws.cell(row=r, column=load_col, value=f"{assigned} / {cap}")
        lcell.font = Font(bold=True, color="166534" if assigned <= cap else "991B1B")
        lcell.fill = PatternFill("solid", fgColor="DCFCE7" if assigned <= cap else "FEE2E2")
    split = result.person_target_splits.get(profile.person_key, [])
    mode_lbl = f"Auto ({format_daily_split(split)})" if profile.uses_auto_balance else "Manual override"
    tot_w = sum(_get_person_day_load(result, profile, d) for d in inp.days)
    _style_sheet_grid(ws, f"Teacher Timetable — {profile.name} ({profile.designation})", f"Subject(s): {', '.join(profile.subjects)} | Distribution: {mode_lbl} | Weekly Load: {tot_w} periods", header_row, load_col, header_row + len(inp.days))
    ws.column_dimensions[get_column_letter(load_col)].width = 13


def build_class_excel_bytes(inp: TimetableInput, result: TimetableResult) -> bytes:
    wb = openpyxl.Workbook()
    used: set[str] = set()
    ws_sum = wb.active
    ws_sum.title = _safe_sheet_name("Class Summary", used)
    rows = [{"Class": c, **{d: result.class_daily_loads.get(c, {}).get(d, 0) for d in inp.days}, "Total Assigned": sum(result.class_daily_loads.get(c, {}).values()), "Free Slots": result.unfilled_class_slots.get(c, 0)} for c in inp.classes]
    df_sum = pd.DataFrame(rows)
    for ci, col in enumerate(df_sum.columns, start=1):
        cell = ws_sum.cell(row=1, column=ci, value=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E293B")
        ws_sum.column_dimensions[get_column_letter(ci)].width = max(14, len(col) + 4)
    for ri, row in enumerate(df_sum.itertuples(index=False), start=2):
        for ci, val in enumerate(row, start=1):
            ws_sum.cell(row=ri, column=ci, value=val)
    for cls in inp.classes:
        _write_class_sheet(wb.create_sheet(_safe_sheet_name(f"Class {cls}", used)), inp, result, cls)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_teacher_excel_bytes(inp: TimetableInput, result: TimetableResult) -> bytes:
    wb = openpyxl.Workbook()
    used: set[str] = set()
    slots_per_day = len(get_teaching_periods(inp.periods))
    profiles = group_teachers_by_person(inp.teachers)
    ws_sum = wb.active
    ws_sum.title = _safe_sheet_name("Faculty Load Summary", used)
    rows = []
    for pr in profiles:
        split = result.person_target_splits.get(pr.person_key, [])
        tot_a = sum(_get_person_day_load(result, pr, d) for d in inp.days)
        row = {"Teacher": pr.name, "Subject(s)": ", ".join(pr.subjects), "Mode": "Auto" if pr.uses_auto_balance else "Manual", "Auto Split": format_daily_split(split)}
        for d in inp.days:
            row[d] = _get_person_day_load(result, pr, d)
        row["Total"] = tot_a
        rows.append(row)
    df_sum = pd.DataFrame(rows)
    for ci, col in enumerate(df_sum.columns, start=1):
        cell = ws_sum.cell(row=1, column=ci, value=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E293B")
        ws_sum.column_dimensions[get_column_letter(ci)].width = max(13, len(col) + 4)
    for ri, row in enumerate(df_sum.itertuples(index=False), start=2):
        for ci, val in enumerate(row, start=1):
            ws_sum.cell(row=ri, column=ci, value=val)
    for pr in profiles:
        _write_person_sheet(wb.create_sheet(_safe_sheet_name(pr.name, used)), inp, result, pr)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_combined_excel_bytes(inp: TimetableInput, result: TimetableResult) -> bytes:
    wb = openpyxl.Workbook()
    used: set[str] = set()
    profiles = group_teachers_by_person(inp.teachers)
    ws_master = wb.active
    ws_master.title = _safe_sheet_name("Master Schedule", used)
    df_flat = build_flat_assignments_df(inp, result)
    for ci, col in enumerate(df_flat.columns, start=1):
        cell = ws_master.cell(row=1, column=ci, value=col)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E293B")
        ws_master.column_dimensions[get_column_letter(ci)].width = max(14, len(col) + 4)
    for ri, row in enumerate(df_flat.itertuples(index=False), start=2):
        for ci, val in enumerate(row, start=1):
            ws_master.cell(row=ri, column=ci, value=val)
    for cls in inp.classes:
        _write_class_sheet(wb.create_sheet(_safe_sheet_name(f"C_{cls}", used)), inp, result, cls)
    for pr in profiles:
        _write_person_sheet(wb.create_sheet(_safe_sheet_name(f"T_{pr.name}", used)), inp, result, pr)
    ws_diag = wb.create_sheet(_safe_sheet_name("Diagnostics", used))
    diag_rows = [("Solver Status", result.status), ("Solve Time (s)", result.solve_time), ("Objective Penalty", result.objective_value if result.objective_value is not None else "N/A"), ("Best Bound", result.best_bound if result.best_bound is not None else "N/A"), ("Total Assignment Entries", len(result.assignments))]
    for k, v in result.violation_counts.items():
        diag_rows.append((f"Violations — {k}", v))
    ws_diag.cell(row=1, column=1, value="Metric").font = Font(bold=True)
    ws_diag.cell(row=1, column=2, value="Value").font = Font(bold=True)
    for i, (m, val) in enumerate(diag_rows, start=2):
        ws_diag.cell(row=i, column=1, value=m)
        ws_diag.cell(row=i, column=2, value=val)
    ws_diag.column_dimensions["A"].width = 40
    ws_diag.column_dimensions["B"].width = 24
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_flat_assignments_df(inp: TimetableInput, result: TimetableResult) -> pd.DataFrame:
    slot_map: Dict[Tuple[str, str, int], List[Assignment]] = {}
    for a in result.assignments:
        slot_map.setdefault((a.class_name, a.day, a.period_index), []).append(a)
    rows = []
    for cls in inp.classes:
        for d in inp.days:
            for p in inp.periods:
                if p.is_recess:
                    rows.append({"Class": cls, "Day": d, "Period": p.label, "Time": p.time_range, "Subject": "RECESS", "Category": "RECESS", "Teacher": "", "Combined": "No", "Rotation Branch": "", "Block Name": ""})
                else:
                    items = slot_map.get((cls, d, p.index), [])
                    if not items:
                        rows.append({"Class": cls, "Day": d, "Period": p.label, "Time": p.time_range, "Subject": "FREE", "Category": "FREE", "Teacher": "", "Combined": "No", "Rotation Branch": "", "Block Name": ""})
                    else:
                        is_c = any(a.is_combined for a in items)
                        rot_lbl = (items[0].rotation_sub_label or "") if items[0].is_rotation else ""
                        subj_csv = " / ".join(dict.fromkeys(a.subject for a in items))
                        t_csv = " / ".join(dict.fromkeys(a.teacher_name for a in items))
                        rows.append({"Class": cls, "Day": d, "Period": p.label, "Time": p.time_range, "Subject": subj_csv, "Category": "Combined" if is_c else items[0].subject_category, "Teacher": t_csv, "Combined": "Yes" if is_c else "No", "Rotation Branch": rot_lbl, "Block Name": (items[0].combined_block_name or "") if is_c else ""})
    return pd.DataFrame(rows)


def build_teacher_csv_df(inp: TimetableInput, result: TimetableResult) -> pd.DataFrame:
    slot_map: Dict[Tuple[str, str, int], List[Assignment]] = {}
    for a in result.assignments:
        slot_map.setdefault((a.person_key, a.day, a.period_index), []).append(a)
    slots_per_day = len(get_teaching_periods(inp.periods))
    rows = []
    for pr in group_teachers_by_person(inp.teachers):
        for d in inp.days:
            cap = _get_person_day_cap(result, pr, d, slots_per_day)
            assigned = _get_person_day_load(result, pr, d)
            for p in inp.periods:
                if p.is_recess:
                    cls_val, subj_val, comb_val, rot_val = "RECESS", "RECESS", "No", ""
                else:
                    items = slot_map.get((pr.person_key, d, p.index), [])
                    if not items:
                        cls_val, subj_val, comb_val, rot_val = "FREE", "", "No", ""
                    elif items[0].is_combined:
                        a = items[0]
                        cls_val, subj_val, comb_val, rot_val = "+".join(dict.fromkeys(a.combined_classes or [x.class_name for x in items])), a.subject, "Yes", ""
                    else:
                        cls_val, subj_val, comb_val = items[0].class_name, items[0].subject, "No"
                        rot_val = (items[0].rotation_sub_label or "") if items[0].is_rotation else ""
                rows.append({"Teacher": pr.name, "Designation": pr.designation, "Day": d, "Period": p.label, "Time": p.time_range, "Class": cls_val, "Subject": subj_val, "Combined": comb_val, "Rotation Branch": rot_val, "Day Assigned": assigned, "Day Max Cap": cap})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Dual-Mode Router (Landing Screen / Timetable Management / Create Timetable)
# ---------------------------------------------------------------------------

if st.session_state.app_mode is None:
    render_landing_screen()
    st.stop()

if st.session_state.app_mode == "manage":
    render_management_mode(
        _render_class_grid_html,
        _render_person_grid_html,
        _render_legend_html,
        _kpi_card,
    )
    st.stop()


# ---------------------------------------------------------------------------
# Hero Header (Option 1: Create Timetable & Save Data)
# ---------------------------------------------------------------------------

st.markdown(
    """
<div class="hero-banner">
    <h1>Automated School Timetable Generator</h1>
    <p>Enter weekly targets once — the solver automatically distributes every teacher's daily classes evenly on an average basis (e.g., 28/wk ÷ 6 days → 4+4+5+5+5+5).</p>
</div>
""",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# 7-Tab Workflow
# ---------------------------------------------------------------------------

(
    tab_setup,
    tab_teachers,
    tab_combined,
    tab_solve,
    tab_class_view,
    tab_teacher_view,
    tab_diag,
) = st.tabs(
    [
        "📅 1. Setup",
        "👩‍🏫 2. Teachers & Weekly Targets",
        "🔀 3. Combined & Split Rules",
        "⚙️ 4. Constraints & Solve",
        "🏫 5. Class Timetables",
        "👨‍🏫 6. Teacher Timetables",
        "📊 7. Diagnostics & Export",
    ]
)

# ======================== TAB 1: SCHEDULE SETUP ============================
with tab_setup:
    st.subheader("School Days, Daily Periods & Class-Sections")
    col_days, col_cls = st.columns([1.2, 1.0], gap="large")

    with col_days:
        st.markdown("#### 1. Working Days")
        p_col1, p_col2, p_col3 = st.columns(3)
        if p_col1.button("Mon–Fri (5 days)", width="stretch"):
            st.session_state.days = ["Mon", "Tue", "Wed", "Thu", "Fri"]
            st.rerun()
        if p_col2.button("Mon–Sat (6 days)", width="stretch"):
            st.session_state.days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
            st.rerun()
        if p_col3.button("All 7 Days", width="stretch"):
            st.session_state.days = list(ALL_WEEKDAYS)
            st.rerun()

        day_cols = st.columns(len(ALL_WEEKDAYS))
        selected_days = []
        for i, d in enumerate(ALL_WEEKDAYS):
            if day_cols[i].checkbox(d, value=(d in st.session_state.days), key=f"chk_day_{d}"):
                selected_days.append(d)
        if selected_days != st.session_state.days:
            st.session_state.days = selected_days
            st.rerun()

    with col_cls:
        st.markdown("#### 2. Classes & Sections")
        st.caption("Edit, add, or delete class-sections — saves immediately on first edit.")
        edited_cls = st.data_editor(
            st.session_state.cls_src,
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            key=f"cls_ed_{st.session_state.cls_ver}",
        )
        st.session_state.classes = list(dict.fromkeys(_safe_str(v) for v in edited_cls["Class-Section"].tolist() if _safe_str(v)))

        with st.expander("Bulk edit classes (comma-separated)"):
            bulk_text = st.text_input("Class list", value=", ".join(st.session_state.classes), key=f"bulk_cls_{st.session_state.cls_ver}")
            if st.button("Apply bulk class list"):
                parsed = _parse_list(bulk_text)
                if parsed:
                    st.session_state.classes = parsed
                    st.session_state.cls_src = pd.DataFrame({"Class-Section": parsed})
                    st.session_state.cls_ver += 1
                    st.rerun()

    st.markdown("---")
    st.markdown("#### 3. Daily Periods, Timings & Recess Blocks")
    ctrl_col, info_col = st.columns([1.0, 2.2])
    with ctrl_col:
        target_p_count = st.number_input("Total daily slots (including Recess)", 6, 12, len(st.session_state.periods_src), step=1)
        if int(target_p_count) != len(st.session_state.periods_src):
            rebuilt = _rebuild_periods_df(st.session_state.periods_df, int(target_p_count))
            st.session_state.periods_src = rebuilt.copy()
            st.session_state.periods_df = rebuilt.copy()
            st.session_state.periods_ver += 1
            st.rerun()

    edited_periods = st.data_editor(
        st.session_state.periods_src,
        width="stretch",
        hide_index=True,
        column_config={
            "Period": st.column_config.TextColumn("Label", required=True),
            "Start Time": st.column_config.TextColumn("Start Time (HH:MM)", required=True),
            "End Time": st.column_config.TextColumn("End Time (HH:MM)", required=True),
            "Recess": st.column_config.CheckboxColumn("Recess / Break?"),
        },
        key=f"periods_ed_{st.session_state.periods_ver}",
    )
    st.session_state.periods_df = edited_periods.copy()
    with info_col:
        tp_now = get_teaching_periods(_build_period_slots(st.session_state.periods_df))
        rec_count = len(st.session_state.periods_df) - len(tp_now)
        st.info(f"**{len(tp_now)} teaching period(s)** + **{rec_count} RECESS block(s)** per day → **{len(tp_now) * len(st.session_state.days)} teaching slots/week** per class-section.")


# ======================== TAB 2: TEACHERS & TARGETS ========================
with tab_teachers:
    active_days = list(st.session_state.days)
    active_classes = list(st.session_state.classes)
    slots_per_day_now = len(get_teaching_periods(_build_period_slots(st.session_state.periods_df)))

    st.subheader("Teachers, Weekly Class Targets & Auto Daily Distribution")

    # CSV Upload & 1-Click Test Dataset Loader
    imp1, imp2, imp3 = st.columns([1.6, 1.1, 1.0])
    with imp1:
        uploaded_csv = st.file_uploader(
            "Import Teachers CSV (`Teacher Name, Subject, Category, Assigned, <Class1>, ...`)",
            type=["csv"],
            key="csv_uploader",
        )
        if uploaded_csv is not None and st.button("📥 Load Uploaded CSV", width="stretch"):
            try:
                df_up = pd.read_csv(uploaded_csv)
                st.session_state.csv_import_notes = load_csv_into_session(df_up)
                st.rerun()
            except Exception as exc:
                st.error(f"Could not read CSV: {exc}")
    with imp2:
        st.write("")
        st.write("")
        if os.path.exists(TEST_CSV_PATH) and st.button("🧪 Load Test CSV (14 Classes, 30 Rows)", width="stretch"):
            df_test = pd.read_csv(TEST_CSV_PATH)
            st.session_state.csv_import_notes = load_csv_into_session(df_test, teaching_periods=8)
            st.rerun()
    with imp3:
        st.write("")
        st.write("")
        st.download_button(
            "📄 Export Teachers CSV",
            data=build_current_teachers_csv().encode("utf-8"),
            file_name="school_teachers.csv",
            mime="text/csv",
            width="stretch",
        )

    if st.session_state.csv_import_notes:
        with st.expander(f"ℹ️ CSV Import Notes ({len(st.session_state.csv_import_notes)})", expanded=True):
            for note in st.session_state.csv_import_notes:
                st.caption(f"• {note}")

    st.markdown("---")

    # -------- STEP A: Clean Faculty & Subject List (NO per-day caps!) --------
    st.markdown("#### A. Faculty & Subject Setup")
    st.caption(
        "Just enter **Teacher Name**, **Subject**, **Category**, and **Assigned Classes** — no need to guess daily caps! "
        "For **2+ subjects / Theory + Lab**, add another row with the **same `Teacher Name`**."
    )

    t_cfg = {
        "Teacher Name": st.column_config.TextColumn("Teacher Name", width="medium", required=True),
        "Designation": st.column_config.SelectboxColumn("Desig.", options=["PGT", "TGT", "PRT", "Guest", "Lab Asst"], width="small"),
        "Subject": st.column_config.TextColumn("Subject", width="medium", required=True),
        "Category": st.column_config.SelectboxColumn("Category", options=SUBJECT_CATEGORIES, width="small"),
        "Assigned Classes": st.column_config.TextColumn("Assigned Classes (comma-sep)", width="large", help=f"Valid: {', '.join(active_classes)}"),
    }
    edited_tdf = st.data_editor(
        st.session_state.teachers_src,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config=t_cfg,
        key=f"teachers_ed_{st.session_state.teachers_ver}",
    )
    live_t_rows = []
    for r in edited_tdf.to_dict("records"):
        name = _safe_str(r.get("Teacher Name"))
        subj = _safe_str(r.get("Subject"))
        if not name and not subj:
            continue
        live_t_rows.append(
            {
                "Teacher Name": name,
                "Designation": _safe_str(r.get("Designation"), "TGT"),
                "Subject": subj or "General",
                "Category": _safe_str(r.get("Category"), "Standard"),
                "Assigned Classes": _safe_str(r.get("Assigned Classes")),
            }
        )
    st.session_state.teachers_df = pd.DataFrame(live_t_rows) if live_t_rows else pd.DataFrame(columns=list(st.session_state.teachers_src.columns))

    with st.expander("➕ Quick Tool: Add Lab / 2nd Subject for an Existing Teacher"):
        uniq_names = list(dict.fromkeys(_safe_str(r.get("Teacher Name")) for r in live_t_rows if _safe_str(r.get("Teacher Name"))))
        f1, f2, f3, f4, f5 = st.columns([1.1, 1.1, 0.8, 1.4, 0.8])
        pick_t = f1.selectbox("Teacher", options=uniq_names or [""], key="add2_teacher")
        new_subj = f2.text_input("Subject / Lab Name", placeholder="e.g., Physics Lab", key="add2_subj")
        new_cat = f3.selectbox("Category", options=SUBJECT_CATEGORIES, index=3, key="add2_cat")
        new_cls = f4.text_input("Assigned Classes", value=", ".join(active_classes[:2]), key="add2_cls")
        f5.write("")
        f5.write("")
        if f5.button("➕ Add Row", width="stretch"):
            if pick_t and new_subj.strip():
                primary = next((r for r in live_t_rows if r["Teacher Name"] == pick_t), {})
                new_row = {
                    "Teacher Name": pick_t,
                    "Designation": primary.get("Designation", "PGT"),
                    "Subject": new_subj.strip(),
                    "Category": new_cat,
                    "Assigned Classes": new_cls.strip(),
                }
                updated_df = pd.concat([st.session_state.teachers_df, pd.DataFrame([new_row])], ignore_index=True)
                st.session_state.teachers_df = updated_df
                st.session_state.teachers_src = updated_df.copy()
                st.session_state.teachers_ver += 1
                st.session_state.targets_map[_target_row_key(pick_t, new_subj.strip())] = {c: 2 for c in _parse_list(new_cls)}
                st.rerun()

    # -------- STEP B: Weekly Target Classes Matrix (Solo Periods) --------
    st.markdown("---")
    st.markdown("#### B. Weekly Target Classes per Class-Section (Solo Periods)")
    st.caption("Set weekly classes per class-section (matches your CSV format). Every cell saves immediately on first edit!")

    tmp_teachers = _build_teachers_from_state()
    struct_sig = (
        tuple(active_classes),
        tuple((t.name, t.subject, tuple(c for c in active_classes if c in t.assigned_classes)) for t in tmp_teachers),
    )
    if struct_sig != st.session_state.matrix_struct_sig:
        m_rows = []
        for t in tmp_teachers:
            rkey = _target_row_key(t.name, t.subject)
            t_tgt = st.session_state.targets_map.get(rkey, {})
            assigned_set = set(t.assigned_classes)
            row_d: Dict[str, object] = {
                "Teacher Name": t.name,
                "Subject": t.subject,
                "Category": t.subject_category,
                "Assigned": ", ".join(c for c in active_classes if c in assigned_set),
            }
            for cls in active_classes:
                row_d[cls] = _safe_int(t_tgt.get(cls, 0)) if cls in assigned_set else 0
            m_rows.append(row_d)
        st.session_state.matrix_src = pd.DataFrame(m_rows)
        st.session_state.matrix_struct_sig = struct_sig
        st.session_state.matrix_ver += 1

    if not st.session_state.matrix_src.empty and active_classes:
        m_cfg = {
            "Teacher Name": st.column_config.TextColumn("Teacher Name", disabled=True, width="medium"),
            "Subject": st.column_config.TextColumn("Subject", disabled=True, width="medium"),
            "Category": st.column_config.TextColumn("Category", disabled=True, width="small"),
            "Assigned": st.column_config.TextColumn("Assigned", disabled=True, width="medium"),
        }
        for cls in active_classes:
            m_cfg[cls] = st.column_config.NumberColumn(cls, min_value=0, max_value=30, step=1, width="small")

        edited_matrix = st.data_editor(
            st.session_state.matrix_src,
            width="stretch",
            hide_index=True,
            column_config=m_cfg,
            key=f"targets_mx_{st.session_state.matrix_ver}",
        )
        updated_tmap = dict(st.session_state.targets_map)
        for r in edited_matrix.to_dict("records"):
            name = _safe_str(r.get("Teacher Name"))
            subj = _safe_str(r.get("Subject"))
            if not name:
                continue
            allowed = set(_parse_list(r.get("Assigned")))
            rkey = _target_row_key(name, subj)
            prev_m = dict(updated_tmap.get(rkey, {}))
            for cls in active_classes:
                prev_m[cls] = _safe_int(r.get(cls), 0) if cls in allowed else 0
            updated_tmap[rkey] = prev_m
        st.session_state.targets_map = updated_tmap

        # -------- STEP C: AUTO-COMPUTED Daily Distribution (AFTER B!) --------
        st.markdown("---")
        st.markdown("#### C. Auto-Computed Daily Class Distribution (Average Basis)")
        st.caption(
            f"Automatically calculated from **Section B + Combined + Rotation ÷ {len(active_days)} working days**. "
            "For example, `28 ÷ 6 = 4.67` → **`4+4+5+5+5+5`** (2 days with 4 classes, 4 days with 5 classes)."
        )

        live_teachers_now = _build_teachers_from_state()
        live_profiles_now = group_teachers_by_person(live_teachers_now)
        cls_comb, p_comb = _combined_counts(_build_combined_blocks_from_state(live_teachers_now))
        cls_rot, p_rot = _rotation_counts(_build_rotation_rules_from_state(live_teachers_now), active_days)

        auto_rows = []
        num_d = max(1, len(active_days))
        for pr in live_profiles_now:
            solo_tot = sum(live_teachers_now[i].total_target for i in pr.teacher_indices)
            c_tot = p_comb.get(pr.person_key, 0)
            r_tot = p_rot.get(pr.person_key, 0)
            grand = solo_tot + c_tot + r_tot
            dist = compute_even_daily_targets(grand, num_d)
            lo_v, hi_v = (min(dist), max(dist)) if dist else (0, 0)
            avg_v = grand / num_d
            if pr.uses_auto_balance:
                status = "OK" if hi_v <= slots_per_day_now else f"OVER (needs {hi_v}/day)"
                mode_str = "Auto"
            else:
                man_cap = pr.total_capacity(active_days, slots_per_day_now)
                status = "OK" if grand <= man_cap else f"OVER (+{grand - man_cap})"
                mode_str = "Manual"
            auto_rows.append(
                {
                    "Teacher": pr.name,
                    "Subject(s)": ", ".join(pr.subjects),
                    "Solo": solo_tot,
                    "Combined": c_tot,
                    "Rotation": r_tot,
                    "Total / Wk": grand,
                    "Avg / Day": round(avg_v, 2),
                    "Auto Daily Split": format_daily_split(dist),
                    "Min–Max": f"{lo_v}–{hi_v}" if lo_v != hi_v else str(lo_v),
                    "Mode": mode_str,
                    "Status": status,
                }
            )
        st.dataframe(pd.DataFrame(auto_rows), width="stretch", hide_index=True)

        # Optional Manual Override (collapsed by default!)
        with st.expander("⚙️ Optional: Override Daily Max Caps Manually (Only for Exceptions)"):
            st.caption("Leave **`Override?`** unchecked to keep automatic average distribution. Check it only for teachers who need specific per-day limits (e.g., Mon=4, Sat=2).")
            ov_sig = (tuple(active_days), tuple(pr.person_key for pr in live_profiles_now))
            if ov_sig != st.session_state.override_sig:
                ov_rows = []
                ov_map = st.session_state.manual_overrides
                for pr in live_profiles_now:
                    cur = ov_map.get(pr.person_key, {})
                    row_ov: Dict[str, object] = {
                        "Teacher Name": pr.name,
                        "Override?": bool(cur.get("manual", False)),
                        "Same/Day?": bool(cur.get("same_cap", False)),
                        "All-Day Max": _safe_int(cur.get("all_day_max"), 4),
                    }
                    for d in active_days:
                        row_ov[f"Max {d}"] = _safe_int(cur.get(f"Max {d}"), 4)
                    ov_rows.append(row_ov)
                st.session_state.override_src = pd.DataFrame(ov_rows)
                st.session_state.override_sig = ov_sig
                st.session_state.override_ver += 1

            ov_cfg = {
                "Teacher Name": st.column_config.TextColumn("Teacher Name", disabled=True, width="medium"),
                "Override?": st.column_config.CheckboxColumn("Override?", width="small"),
                "Same/Day?": st.column_config.CheckboxColumn("Same/Day?", width="small"),
                "All-Day Max": st.column_config.NumberColumn("All-Day Max", min_value=0, max_value=12, step=1, width="small"),
            }
            for d in active_days:
                ov_cfg[f"Max {d}"] = st.column_config.NumberColumn(f"Max {d}", min_value=0, max_value=12, step=1, width="small")

            edited_ov = st.data_editor(
                st.session_state.override_src,
                width="stretch",
                hide_index=True,
                column_config=ov_cfg,
                key=f"ov_ed_{st.session_state.override_ver}",
            )
            new_ov_map = dict(st.session_state.manual_overrides)
            for r in edited_ov.to_dict("records"):
                pk = person_key_for(_safe_str(r.get("Teacher Name")))
                if not pk:
                    continue
                prev = dict(new_ov_map.get(pk, {}))
                prev["manual"] = bool(r.get("Override?", False)) if not pd.isna(r.get("Override?", False)) else False
                prev["same_cap"] = bool(r.get("Same/Day?", False)) if not pd.isna(r.get("Same/Day?", False)) else False
                prev["all_day_max"] = _safe_int(r.get("All-Day Max"), 4)
                for d in active_days:
                    prev[f"Max {d}"] = _safe_int(r.get(f"Max {d}"), 4)
                new_ov_map[pk] = prev
            st.session_state.manual_overrides = new_ov_map

        # -------- STEP D: Class-Section Weekly Slot Coverage --------
        st.markdown("#### D. Class-Section Weekly Slot Coverage")
        cap_week = len(active_days) * slots_per_day_now
        per_row = min(7, max(4, min(len(active_classes), 7)))
        card_cols = st.columns(per_row)
        for i, cls in enumerate(active_classes):
            solo_c = sum(_safe_int(t.weekly_targets.get(cls, 0)) for t in live_teachers_now if cls in t.assigned_classes)
            comb_c = cls_comb.get(cls, 0)
            rot_c = cls_rot.get(cls, 0)
            tot_c = solo_c + comb_c + rot_c
            parts_lbl = [f"{solo_c} solo"] + ([f"{comb_c} comb"] if comb_c else []) + ([f"{rot_c} rot"] if rot_c else [])
            s_lbl = " + ".join(parts_lbl)
            sub = f"{s_lbl} · Full" if tot_c == cap_week else (f"{s_lbl} · {cap_week - tot_c} free" if tot_c < cap_week else f"{s_lbl} · OVER by {tot_c - cap_week}!")
            with card_cols[i % per_row]:
                st.markdown(_kpi_card(f"{cls}", f"{tot_c} / {cap_week}", sub), unsafe_allow_html=True)
    else:
        st.info("Add at least one teacher and one class-section (or load the Test CSV above).")


# ======================== TAB 3: COMBINED & SPLIT RULES ====================
with tab_combined:
    st.subheader("Special School Rules: Combined Classes & Split-Teacher Rotation")
    sub_comb, sub_rot = st.tabs(["🔀 Combined Sections & Merged Splits", "🔁 Split-Teacher Rotation (Science / SST)"])

    avail_classes = list(st.session_state.classes)
    avail_teachers_cb = _build_teachers_from_state()
    avail_profiles = group_teachers_by_person(avail_teachers_cb)
    unique_teacher_names = [pr.name for pr in avail_profiles]
    profile_by_name = {pr.name: pr for pr in avail_profiles}
    active_days_cb = list(st.session_state.days)
    teach_periods_cb = get_teaching_periods(_build_period_slots(st.session_state.periods_df))

    with sub_comb:
        st.markdown(
            "Combine **2+ sections** (e.g., `XIIA, XIIB`) with **2, 3, or more parallel teachers/subjects** "
            "(e.g., **`Maths / Hindi / Odia`**) at the same period so students split by preference. "
            "Every participating class displays the exact same slash-separated label (e.g., **`Maths / Hindi / Odia`**) in the final timetable!"
        )
        slot_label_to_tuple = {f"{d} · {p.label} ({p.time_range})": (d, p.index) for d in active_days_cb for p in teach_periods_cb}
        slot_tuple_to_label = {v: k for k, v in slot_label_to_tuple.items()}

        a1, a2, a3 = st.columns([1.2, 1.45, 1.25])
        with a1:
            if st.button("➕ 2-Subject Split (XA+XB)", width="stretch"):
                nid = f"CB{st.session_state.next_cb_num}"
                st.session_state.next_cb_num += 1
                t1 = unique_teacher_names[0] if unique_teacher_names else ""
                t2 = unique_teacher_names[1] if len(unique_teacher_names) > 1 else t1
                tracks = [{"Teacher Name": t1, "Subject Label": "Language A", "Category": "Language"}, {"Teacher Name": t2, "Subject Label": "Language B", "Category": "Language"}]
                st.session_state.combined_blocks.append({"id": nid, "name": f"Combined Block {nid}", "classes": avail_classes[-2:] if len(avail_classes) >= 2 else avail_classes[:1], "slot_mode": "Fixed", "fixed_slots": [(active_days_cb[0], teach_periods_cb[0].index)] if (active_days_cb and teach_periods_cb) else [], "weekly_periods": 1, "enabled": True, "tracks": tracks, "tracks_src": pd.DataFrame(tracks), "tracks_ver": 0})
                st.rerun()
        with a2:
            if st.button("➕ 3+ Subject Split (XIIA+XIIB · Maths/Hindi/Odia)", width="stretch"):
                nid = f"CB{st.session_state.next_cb_num}"
                st.session_state.next_cb_num += 1
                dt = unique_teacher_names + ["", "", ""]
                # Try smart defaults matching XIIA/XIIB & Maths/Hindi/Odia if present
                def_cls = [c for c in ("XIIA", "XIIB") if c in avail_classes]
                if len(def_cls) < 2:
                    def_cls = avail_classes[:2] if len(avail_classes) >= 2 else avail_classes[:1]
                t_maths = next((n for n in unique_teacher_names if "rajendra" in n.lower()), dt[0])
                t_hindi = next((n for n in unique_teacher_names if "ramesh" in n.lower() or "sunita" in n.lower()), dt[1])
                t_odia = next((n for n in unique_teacher_names if "om praka" in n.lower() or "purna" in n.lower() or "kavita" in n.lower()), dt[2])
                tracks = [
                    {"Teacher Name": t_maths, "Subject Label": "Maths", "Category": "Heavy"},
                    {"Teacher Name": t_hindi, "Subject Label": "Hindi", "Category": "Language"},
                    {"Teacher Name": t_odia, "Subject Label": "Odia", "Category": "Language"},
                ]
                st.session_state.combined_blocks.append(
                    {
                        "id": nid,
                        "name": f"{'+'.join(def_cls)} Preference Split (Maths / Hindi / Odia)",
                        "classes": def_cls,
                        "slot_mode": "Auto",
                        "fixed_slots": [],
                        "weekly_periods": 2,
                        "enabled": True,
                        "tracks": tracks,
                        "tracks_src": pd.DataFrame(tracks),
                        "tracks_ver": 0,
                    }
                )
                st.rerun()
        with a3:
            if st.button("➕ Same-Class Split (Maths / CS)", width="stretch"):
                nid = f"CB{st.session_state.next_cb_num}"
                st.session_state.next_cb_num += 1
                t1 = unique_teacher_names[0] if unique_teacher_names else ""
                t2 = unique_teacher_names[1] if len(unique_teacher_names) > 1 else t1
                tracks = [{"Teacher Name": t1, "Subject Label": "Maths", "Category": "Heavy"}, {"Teacher Name": t2, "Subject Label": "Computer Science", "Category": "Lab"}]
                st.session_state.combined_blocks.append({"id": nid, "name": f"Subject Split {nid}", "classes": avail_classes[:1], "slot_mode": "Auto", "fixed_slots": [], "weekly_periods": 1, "enabled": True, "tracks": tracks, "tracks_src": pd.DataFrame(tracks), "tracks_ver": 0})
                st.rerun()

        st.markdown("---")
        if not st.session_state.combined_blocks:
            st.info("No combined or merged blocks configured.")
        else:
            del_idx: Optional[int] = None
            for idx, blk in enumerate(st.session_state.combined_blocks):
                b_id = blk["id"]
                if "tracks_src" not in blk:
                    blk["tracks_src"] = pd.DataFrame(blk.get("tracks", []))
                    blk["tracks_ver"] = 0
                p_cnt = len(blk.get("fixed_slots", [])) if blk.get("slot_mode") == "Fixed" else int(blk.get("weekly_periods", 1))
                subj_preview = " / ".join(_safe_str(tr.get("Subject Label")) for tr in blk.get("tracks", []) if _safe_str(tr.get("Subject Label"))) or "—"
                exp_t = f"{'🟢' if blk.get('enabled', True) else '⚪'} {blk.get('name', b_id)}  |  {'+'.join(blk.get('classes', [])) or '—'}  |  {subj_preview}  ({blk.get('slot_mode', 'Fixed')} · {p_cnt}/wk)"
                with st.expander(exp_t, expanded=True):
                    h1, h2, h3 = st.columns([0.55, 2.0, 0.75])
                    blk["enabled"] = h1.checkbox("Enabled", value=bool(blk.get("enabled", True)), key=f"cb_en_{b_id}")
                    blk["name"] = h2.text_input("Block Name", value=str(blk.get("name", b_id)), key=f"cb_name_{b_id}")
                    h3.write(""); h3.write("")
                    if h3.button("🗑️ Delete", key=f"cb_del_{b_id}", width="stretch"):
                        del_idx = idx
                    c1, c2 = st.columns([1.15, 1.35], gap="large")
                    with c1:
                        blk["classes"] = st.multiselect("Participating Class-Sections", avail_classes, [c for c in blk.get("classes", []) if c in avail_classes], key=f"cb_cls_{b_id}")
                        blk["slot_mode"] = st.radio("Scheduling Mode", ["Fixed", "Auto"], 0 if blk.get("slot_mode", "Fixed") == "Fixed" else 1, horizontal=True, key=f"cb_mode_{b_id}")
                        if blk["slot_mode"] == "Fixed":
                            cur_l = [slot_tuple_to_label[(d, int(pi))] for d, pi in blk.get("fixed_slots", []) if (d, int(pi)) in slot_tuple_to_label]
                            picked = st.multiselect("Fixed Day · Period Slot(s)", list(slot_label_to_tuple.keys()), cur_l, key=f"cb_slots_{b_id}")
                            blk["fixed_slots"] = [slot_label_to_tuple[l] for l in picked]
                        else:
                            blk["weekly_periods"] = int(st.number_input("Weekly Periods (Auto)", 1, 15, max(1, int(blk.get("weekly_periods", 1))), key=f"cb_wk_{b_id}"))
                    with c2:
                        st.markdown("**Parallel Subject / Teacher Tracks**")
                        ed_tr = st.data_editor(
                            blk["tracks_src"], num_rows="dynamic", width="stretch", hide_index=True,
                            column_config={
                                "Teacher Name": st.column_config.SelectboxColumn("Teacher", options=unique_teacher_names, width="medium", required=True),
                                "Subject Label": st.column_config.TextColumn("Subject Label", width="medium", required=True),
                                "Category": st.column_config.SelectboxColumn("Category", options=SUBJECT_CATEGORIES, width="small"),
                            },
                            key=f"cb_tracks_{b_id}_{blk.get('tracks_ver', 0)}",
                        )
                        blk["tracks"] = [
                            {"Teacher Name": _safe_str(tr.get("Teacher Name")), "Subject Label": _safe_str(tr.get("Subject Label"), "Combined"), "Category": _safe_str(tr.get("Category"), "Standard")}
                            for tr in ed_tr.to_dict("records")
                            if _safe_str(tr.get("Teacher Name")) or _safe_str(tr.get("Subject Label"))
                        ]
            if del_idx is not None:
                st.session_state.combined_blocks.pop(del_idx)
                st.rerun()

    with sub_rot:
        st.markdown("Configure a **unified subject** (e.g., **`Science`** or **`Social Science / SST`**) whose teacher rotates by day of the week.")
        ra1, ra2, ra3 = st.columns([1.3, 1.3, 1.2])
        with ra1:
            if st.button("➕ Add Science Rotation (Bio / Phy / Chem)", width="stretch"):
                rid = f"ROT{st.session_state.next_rot_num}"; st.session_state.next_rot_num += 1
                dt = unique_teacher_names + ["", "", ""]
                ent = [{"Days": "Mon, Tue", "Teacher Name": dt[0], "Branch / Label": "Biology", "Periods/Day": 1}, {"Days": "Wed, Thu", "Teacher Name": dt[1], "Branch / Label": "Physics", "Periods/Day": 1}, {"Days": "Fri, Sat", "Teacher Name": dt[2], "Branch / Label": "Chemistry", "Periods/Day": 1}]
                st.session_state.rotation_rules.append({"id": rid, "subject_name": "Science", "subject_category": "Heavy", "classes": avail_classes[-2:] if len(avail_classes) >= 2 else avail_classes[:1], "enabled": True, "entries": ent, "entries_src": pd.DataFrame(ent), "entries_ver": 0})
                st.rerun()
        with ra2:
            if st.button("➕ Add SST Rotation (Hist / Geo / Eco)", width="stretch"):
                rid = f"ROT{st.session_state.next_rot_num}"; st.session_state.next_rot_num += 1
                dt = unique_teacher_names + ["", "", ""]
                ent = [{"Days": "Mon, Tue", "Teacher Name": dt[0], "Branch / Label": "History", "Periods/Day": 1}, {"Days": "Wed, Thu", "Teacher Name": dt[1], "Branch / Label": "Geography", "Periods/Day": 1}, {"Days": "Fri, Sat", "Teacher Name": dt[2], "Branch / Label": "Economics", "Periods/Day": 1}]
                st.session_state.rotation_rules.append({"id": rid, "subject_name": "Social Science", "subject_category": "Standard", "classes": avail_classes[-2:] if len(avail_classes) >= 2 else avail_classes[:1], "enabled": True, "entries": ent, "entries_src": pd.DataFrame(ent), "entries_ver": 0})
                st.rerun()
        with ra3:
            if st.button("➕ Add Custom Rotation Rule", width="stretch"):
                rid = f"ROT{st.session_state.next_rot_num}"; st.session_state.next_rot_num += 1
                ent = [{"Days": ", ".join(active_days_cb[:2]) or "Mon, Tue", "Teacher Name": unique_teacher_names[0] if unique_teacher_names else "", "Branch / Label": "Part A", "Periods/Day": 1}]
                st.session_state.rotation_rules.append({"id": rid, "subject_name": f"Subject {rid}", "subject_category": "Standard", "classes": avail_classes[:1], "enabled": True, "entries": ent, "entries_src": pd.DataFrame(ent), "entries_ver": 0})
                st.rerun()

        st.markdown("---")
        if not st.session_state.rotation_rules:
            st.info("No split-teacher rotation rules configured.")
        else:
            rdel: Optional[int] = None
            for idx, rrule in enumerate(st.session_state.rotation_rules):
                rid = rrule["id"]
                if "entries_src" not in rrule:
                    rrule["entries_src"] = pd.DataFrame(rrule.get("entries", []))
                    rrule["entries_ver"] = 0
                with st.expander(f"{'🟢' if rrule.get('enabled', True) else '⚪'} {rrule.get('subject_name', rid)}  |  {', '.join(rrule.get('classes', [])) or '—'}", expanded=True):
                    rh1, rh2, rh3, rh4 = st.columns([0.55, 1.35, 0.95, 0.65])
                    rrule["enabled"] = rh1.checkbox("Enabled", value=bool(rrule.get("enabled", True)), key=f"rot_en_{rid}")
                    rrule["subject_name"] = rh2.text_input("Unified Subject Name", value=str(rrule.get("subject_name", "Science")), key=f"rot_name_{rid}")
                    cc = rrule.get("subject_category", "Standard")
                    rrule["subject_category"] = rh3.selectbox("Category", SUBJECT_CATEGORIES, SUBJECT_CATEGORIES.index(cc) if cc in SUBJECT_CATEGORIES else 1, key=f"rot_cat_{rid}")
                    rh4.write(""); rh4.write("")
                    if rh4.button("🗑️ Delete", key=f"rot_del_{rid}", width="stretch"):
                        rdel = idx
                    rrule["classes"] = st.multiselect("Apply to Class-Sections", avail_classes, [c for c in rrule.get("classes", []) if c in avail_classes], key=f"rot_cls_{rid}")
                    ed_ent = st.data_editor(
                        rrule["entries_src"], num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={
                            "Days": st.column_config.TextColumn("Day(s) (comma-sep)", width="medium", required=True),
                            "Teacher Name": st.column_config.SelectboxColumn("Teacher", options=unique_teacher_names, width="medium", required=True),
                            "Branch / Label": st.column_config.TextColumn("Branch / Sub-Label", width="medium"),
                            "Periods/Day": st.column_config.NumberColumn("Periods/Day", min_value=1, max_value=4, step=1, width="small"),
                        },
                        key=f"rot_ent_{rid}_{rrule.get('entries_ver', 0)}",
                    )
                    rrule["entries"] = [
                        {"Days": _safe_str(er.get("Days")), "Teacher Name": _safe_str(er.get("Teacher Name")), "Branch / Label": _safe_str(er.get("Branch / Label")), "Periods/Day": _safe_int(er.get("Periods/Day"), 1)}
                        for er in ed_ent.to_dict("records")
                        if _safe_str(er.get("Days")) or _safe_str(er.get("Teacher Name"))
                    ]
            if rdel is not None:
                st.session_state.rotation_rules.pop(rdel)
                st.rerun()


# ======================== TAB 4: CONSTRAINTS & SOLVE =======================
with tab_solve:
    live_inp = _build_timetable_input()
    live_teaching = get_teaching_periods(live_inp.periods)
    live_issues = analyze_feasibility(live_inp)
    live_errors = [x for x in live_issues if x.level == "ERROR"]
    live_infos = [x for x in live_issues if x.level in ("WARNING", "INFO")]

    st.subheader("Constraint Configuration & Solver Controls")
    hc_col, sc_col = st.columns([1.0, 1.35], gap="large")
    with hc_col:
        st.markdown("#### Hard Constraints (Always Enforced)")
        st.markdown(
            """
- **Auto Even Daily Distribution:** Each teacher's weekly total is automatically split evenly (`floor` & `ceil`, e.g., `28/6 → 4+4+5+5+5+5`) unless manually overridden.
- **No Class Conflicts:** One lesson (or one combined block) per class per period.
- **No Teacher Double-Booking:** Linked across all subjects taught by the same person (Theory + Lab + Combined + Rotation).
- **Global Recess Protection:** Recess/break slots remain `RECESS` everywhere.
- **Combined / Merged Blocks & Split-Teacher Rotation:** Enforced strictly as configured in Tab 3.
"""
        )
        st.markdown("#### Pre-Solve Feasibility Check")
        if live_errors:
            for err in live_errors:
                st.error(f"**{err.title}** — {err.detail}")
        else:
            st.success("All deterministic hard-constraint capacity checks passed!")
        for info in live_infos:
            st.warning(f"**{info.title}** — {info.detail}") if info.level == "WARNING" else st.info(f"**{info.title}** — {info.detail}")

    with sc_col:
        st.markdown("#### Time-of-Day Preference Rules (Soft)")
        period_options = {f"{p.label} ({p.time_range})": p.index for p in live_teaching}
        inv_po = {v: k for k, v in period_options.items()}
        r1, r2 = st.columns(2)
        with r1:
            st.session_state.avoid_first = st.multiselect("Avoid **Period 1**", SUBJECT_CATEGORIES, [c for c in st.session_state.avoid_first if c in SUBJECT_CATEGORIES])
            st.session_state.avoid_last = st.multiselect("Avoid **Last Period**", SUBJECT_CATEGORIES, [c for c in st.session_state.avoid_last if c in SUBJECT_CATEGORIES])
        with r2:
            st.session_state.avoid_noon = st.multiselect("Avoid **Peak Noon**", SUBJECT_CATEGORIES, [c for c in st.session_state.avoid_noon if c in SUBJECT_CATEGORIES])
            picked_noon = st.multiselect("Which periods count as **Peak Noon**?", list(period_options.keys()), [inv_po[i] for i in st.session_state.peak_noon_indices if i in inv_po])
            st.session_state.peak_noon_indices = [period_options[l] for l in picked_noon]

        st.markdown("#### Recess Placement Preferences (Soft)")
        rc1, rc2 = st.columns(2)
        with rc1:
            st.session_state.prefer_before_recess = st.multiselect(
                "Keep **Before Recess**",
                SUBJECT_CATEGORIES,
                [c for c in st.session_state.get("prefer_before_recess", ["Heavy"]) if c in SUBJECT_CATEGORIES],
                help="e.g., Heavy subjects like Maths/Physics before the recess break.",
            )
        with rc2:
            st.session_state.prefer_after_recess = st.multiselect(
                "Keep **After Recess**",
                SUBJECT_CATEGORIES,
                [c for c in st.session_state.get("prefer_after_recess", ["Lab"]) if c in SUBJECT_CATEGORIES],
                help="e.g., Lab periods scheduled after the recess break.",
            )

        st.markdown("#### Same-Period Weekly Rhythm (Custom Min / Max Days)")
        st.caption("Keeps a subject anchored to the **same period** across the week (e.g., Maths in Period 1 for **at least 3** and **at most 5** days: Mon, Tue, Thu, Fri).")
        sp1, sp2, sp3 = st.columns([0.85, 0.85, 1.5])
        max_day_opt = max(1, len(live_inp.days))
        with sp1:
            st.session_state.same_period_min_days = int(
                st.number_input("At least (days)", min_value=1, max_value=max_day_opt, value=min(int(st.session_state.get("same_period_min_days", 3)), max_day_opt), step=1)
            )
        with sp2:
            st.session_state.same_period_max_days = int(
                st.number_input("At most (days)", min_value=1, max_value=max_day_opt, value=min(int(st.session_state.get("same_period_max_days", 5)), max_day_opt), step=1)
            )
        with sp3:
            st.session_state.same_period_categories = st.multiselect(
                "Apply rhythm to categories",
                SUBJECT_CATEGORIES,
                [c for c in st.session_state.get("same_period_categories", ["Heavy", "Standard", "Language"]) if c in SUBJECT_CATEGORIES],
            )
        if st.session_state.same_period_min_days > st.session_state.same_period_max_days:
            st.warning("`At least` is greater than `At most` — solver will automatically swap them to stay consistent.")

        st.markdown("#### Soft-Constraint Penalty Weights")
        w1, w2, w3 = st.columns(3)
        with w1:
            st.session_state.w_consec = st.slider("No Back-to-Back Same Subject", 0, 200, int(st.session_state.w_consec), 5)
            st.session_state.w_same_period = st.slider("Same-Period Weekly Rhythm", 0, 200, int(st.session_state.get("w_same_period", 60)), 5)
            st.session_state.w_balance = st.slider("Even Weekly Distribution", 0, 150, int(st.session_state.w_balance), 5)
        with w2:
            st.session_state.w_before_recess = st.slider("Keep Before Recess (Heavy)", 0, 150, int(st.session_state.get("w_before_recess", 40)), 5)
            st.session_state.w_after_recess = st.slider("Keep After Recess (Lab)", 0, 150, int(st.session_state.get("w_after_recess", 45)), 5)
            st.session_state.w_last = st.slider("Avoid Last Period", 0, 100, int(st.session_state.w_last), 5)
        with w3:
            st.session_state.w_first = st.slider("Avoid Period 1", 0, 100, int(st.session_state.w_first), 5)
            st.session_state.w_noon = st.slider("Avoid Peak Noon", 0, 100, int(st.session_state.w_noon), 5)
            st.session_state.w_fatigue = st.slider("Teacher Fatigue (>N consec)", 0, 50, int(st.session_state.w_fatigue), 1)

        s1, s2, s3 = st.columns([1.2, 1.0, 1.2])
        st.session_state.max_consec_teacher = s1.number_input("Max consecutive periods / teacher", 2, 8, int(st.session_state.max_consec_teacher))
        st.session_state.random_seed = s2.number_input("Random seed", 0, 99999, int(st.session_state.random_seed))
        s3.write(""); s3.write("")
        if s3.button("🚀 Generate Timetable", type="primary", width="stretch", key="btn_gen_tab4"):
            _run_solver(); st.rerun()

    last_res: Optional[TimetableResult] = st.session_state.last_result
    if last_res:
        st.markdown("---")
        badge = _status_badge_html(last_res.status)
        if last_res.is_solved:
            st.markdown(f"Latest Run: {badge} · Time: **{last_res.solve_time:.2f}s** · Penalty: **{int(last_res.objective_value or 0)}** · Soft Violations: **{sum(last_res.violation_counts.values())}**", unsafe_allow_html=True)
        else:
            st.markdown(f"Latest Run: {badge} · Time: **{last_res.solve_time:.2f}s**", unsafe_allow_html=True)
            for reason in last_res.infeasibility_reasons:
                st.error(reason)


# ======================== TAB 5: CLASS TIMETABLES ==========================
with tab_class_view:
    res, solved_inp = st.session_state.last_result, st.session_state.last_input
    if not res or not res.is_solved or not solved_inp:
        st.info("No solved timetable yet.")
        if st.button("⚡ Generate Timetable Now", type="primary", key="btn_gen_tab5"):
            _run_solver(); st.rerun()
    else:
        st.subheader("Class-wise Timetable View")
        c1, c2, c3 = st.columns([1.4, 1.0, 1.2])
        chosen_cls = c1.selectbox("Select Class-Section", ["View All Classes"] + solved_inp.classes, index=1 if solved_inp.classes else 0)
        orientation = c2.radio("Grid Layout", ["Day × Period", "Period × Day"], horizontal=True)
        c3.markdown("**Legend**"); c3.markdown(_render_legend_html(), unsafe_allow_html=True)
        for cls in (solved_inp.classes if chosen_cls == "View All Classes" else [chosen_cls]):
            st.markdown(f"#### Class **{html.escape(cls)}** <span style='font-size:0.85rem;color:#CBD5E1;font-weight:400;'>({sum(res.class_daily_loads.get(cls, {}).values())} scheduled · {res.unfilled_class_slots.get(cls, 0)} free)</span>", unsafe_allow_html=True)
            st.markdown(_render_class_grid_html(solved_inp, res, cls, orientation), unsafe_allow_html=True)
            if chosen_cls != "View All Classes":
                # Show each subject's recurring same-period rhythm!
                cls_items = [a for a in res.assignments if a.class_name == cls]
                rhythm_rows = []
                for subj in sorted({a.subject for a in cls_items}):
                    s_items = [a for a in cls_items if a.subject == subj]
                    p_map: Dict[str, List[str]] = {}
                    for a in s_items:
                        p_map.setdefault(a.period_label, []).append(a.day)
                    best_p, best_ds = max(p_map.items(), key=lambda kv: len(kv[1]))
                    rhythm_rows.append(
                        {
                            "Subject": subj,
                            "Weekly Periods": len(s_items),
                            "Primary Recurring Slot": f"{best_p} ({len(best_ds)} day{'s' if len(best_ds)!=1 else ''})",
                            "Days in That Slot": ", ".join(dict.fromkeys(best_ds)),
                            "All Slots Used": ", ".join(f"{k}×{len(v)}" for k, v in sorted(p_map.items())),
                        }
                    )
                with st.expander(f"📊 Same-Period Slot Rhythm Audit — Class {cls}", expanded=True):
                    st.dataframe(pd.DataFrame(rhythm_rows), width="stretch", hide_index=True)


# ======================== TAB 6: TEACHER TIMETABLES ========================
with tab_teacher_view:
    res, solved_inp = st.session_state.last_result, st.session_state.last_input
    if not res or not res.is_solved or not solved_inp:
        st.info("No solved timetable yet.")
        if st.button("⚡ Generate Timetable Now", type="primary", key="btn_gen_tab6"):
            _run_solver(); st.rerun()
    else:
        st.subheader("Teacher-wise Timetable View (Auto Even Split + Theory/Lab/Rotation)")
        solved_profiles = group_teachers_by_person(solved_inp.teachers)
        p_names = [pr.name for pr in solved_profiles]
        p_map = {pr.name: pr for pr in solved_profiles}
        default_idx = (p_names.index("Rajendra Dhal") + 1) if "Rajendra Dhal" in p_names else 1
        chosen_t = st.selectbox("Select Teacher", ["View All Teachers"] + p_names, index=default_idx if p_names else 0)
        st.markdown(_render_legend_html(), unsafe_allow_html=True)

        slots_per_day_s = len(get_teaching_periods(solved_inp.periods))
        for pr in (solved_profiles if chosen_t == "View All Teachers" else [p_map[chosen_t]]):
            tot_a = sum(_get_person_day_load(res, pr, d) for d in solved_inp.days)
            split = res.person_target_splits.get(pr.person_key, [])
            mode_note = f"Auto split: {format_daily_split(split)}" if pr.uses_auto_balance else "Manual override"
            st.markdown(f"#### {html.escape(pr.name)} <span style='font-size:0.86rem;color:#64748B;font-weight:400;'>· {html.escape(', '.join(pr.subjects))} · {html.escape(mode_note)} · Total: <b>{tot_a}/wk</b></span>", unsafe_allow_html=True)
            st.markdown(_render_person_grid_html(solved_inp, res, pr), unsafe_allow_html=True)

        st.markdown("---")
        st.markdown("#### All-Faculty Daily Load Summary")
        audit_rows = []
        for pr in solved_profiles:
            split = res.person_target_splits.get(pr.person_key, [])
            row: Dict[str, object] = {"Teacher": pr.name, "Subject(s)": ", ".join(pr.subjects), "Mode": "Auto" if pr.uses_auto_balance else "Manual", "Target Split": format_daily_split(split)}
            for d in solved_inp.days:
                row[d] = f"{_get_person_day_load(res, pr, d)} / {_get_person_day_cap(res, pr, d, slots_per_day_s)}"
            row["Weekly Total"] = sum(_get_person_day_load(res, pr, d) for d in solved_inp.days)
            audit_rows.append(row)
        st.dataframe(pd.DataFrame(audit_rows), width="stretch", hide_index=True)


# ======================== TAB 7: DIAGNOSTICS & EXPORT ======================
with tab_diag:
    res, solved_inp = st.session_state.last_result, st.session_state.last_input
    st.subheader("Solver Diagnostics, Constraint Audit & Exports")
    if not res:
        st.info("Run the solver to view diagnostics and download Excel/CSV files.")
        if st.button("⚡ Generate Timetable Now", type="primary", key="btn_gen_tab7"):
            _run_solver(); st.rerun()
    else:
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.markdown(f'<div class="kpi-card"><div class="kpi-label">Solver Status</div><div style="margin-top:0.35rem;">{_status_badge_html(res.status)}</div></div>', unsafe_allow_html=True)
        k2.markdown(_kpi_card("Solve Time", f"{res.solve_time:.2f} s", "CP-SAT wall time"), unsafe_allow_html=True)
        k3.markdown(_kpi_card("Objective Penalty", f"{int(res.objective_value)}" if res.objective_value is not None else "—", f"Bound: {int(res.best_bound)}" if res.best_bound is not None else ""), unsafe_allow_html=True)
        k4.markdown(_kpi_card("Class Slots Filled", str(sum(sum(v.values()) for v in res.class_daily_loads.values())), f"{len(solved_inp.classes)} class(es)" if solved_inp else ""), unsafe_allow_html=True)
        k5.markdown(_kpi_card("Soft Violations", str(sum(res.violation_counts.values())), "0 = ideal" if res.is_solved else "Infeasible"), unsafe_allow_html=True)

        if not res.is_solved:
            st.markdown("---")
            st.error("### Why the timetable is infeasible / unsolved")
            for idx, reason in enumerate(res.infeasibility_reasons, start=1):
                st.markdown(f"{idx}. **{reason}**")
        else:
            st.markdown("---")
            st.markdown("#### Soft-Constraint Breakdown")
            v_cols = st.columns(3)
            for idx, (lbl, cnt) in enumerate(res.violation_counts.items()):
                v_cols[idx % 3].markdown(_kpi_card(lbl, str(cnt), "Perfect!" if cnt == 0 else f"{cnt} violation(s)"), unsafe_allow_html=True)
            if not res.violations:
                st.success("🎉 **Zero soft-constraint violations!**")
            else:
                st.dataframe(pd.DataFrame([{"Category": v.category, "Severity": v.severity, "Penalty": v.penalty, "Details": v.message} for v in res.violations]), width="stretch", hide_index=True)

            st.markdown("---")
            st.markdown("#### 🔐 Save Encrypted File (`.ttenc`) & Printable PDF")
            st.caption("Save a single password-encrypted `.ttenc` file to reopen anytime in **Option 2: Timetable Management**, plus a print-ready landscape PDF.")
            sc1, sc2, sc3 = st.columns([1.2, 1.2, 1.1])
            with sc1:
                st.session_state.school_name = st.text_input("School / Institution Name", value=str(st.session_state.get("school_name", "School Timetable")), key="save_school_name")
            with sc2:
                st.session_state.ttenc_save_pwd = st.text_input("Encryption Password (required for `.ttenc`)", value=str(st.session_state.get("ttenc_save_pwd", "")), type="password", placeholder="e.g., School@2026", key="save_ttenc_pwd")
            with sc3:
                st.write(""); st.write("")
                if st.button("→ Open in Management Mode", width="stretch"):
                    st.session_state.mgmt_input = solved_inp
                    st.session_state.mgmt_result = res
                    st.session_state.mgmt_meta = {"school_name": st.session_state.school_name, "saved_at": "Current session"}
                    st.session_state.mgmt_subs = {}
                    st.session_state.mgmt_sub_log = list(st.session_state.get("mgmt_sub_log", []))
                    st.session_state.mgmt_file_pwd = str(st.session_state.get("ttenc_save_pwd", "")).strip()
                    st.session_state.app_mode = "manage"
                    st.rerun()

            ep1, ep2 = st.columns(2)
            with ep1:
                pdf_all = build_timetable_pdf_bytes(solved_inp, res, school_name=st.session_state.school_name)
                st.download_button(
                    "🖨️ Download Printable Timetable (.pdf)",
                    data=pdf_all,
                    file_name="school_timetable.pdf",
                    mime="application/pdf",
                    type="primary",
                    width="stretch",
                )
            with ep2:
                save_pwd = str(st.session_state.get("ttenc_save_pwd", "")).strip()
                if save_pwd:
                    enc_bytes = encrypt_timetable_bundle(solved_inp, res, save_pwd, school_name=st.session_state.school_name)
                    st.download_button(
                        "🔐 Download Encrypted Timetable (.ttenc)",
                        data=enc_bytes,
                        file_name="school_timetable.ttenc",
                        mime="application/octet-stream",
                        width="stretch",
                    )
                else:
                    st.info("Enter an **Encryption Password** above to enable the `.ttenc` download.")

            st.markdown("---")
            st.markdown("#### Export Timetables (Excel & CSV)")
            d1, d2, d3 = st.columns(3)
            with d1:
                st.download_button("📥 Class Timetables (.xlsx)", build_class_excel_bytes(solved_inp, res), "class_timetables.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
                st.download_button("📄 Class Timetables (.csv)", build_flat_assignments_df(solved_inp, res).to_csv(index=False).encode("utf-8"), "class_timetables.csv", "text/csv", width="stretch")
            with d2:
                st.download_button("📥 Teacher Timetables (.xlsx)", build_teacher_excel_bytes(solved_inp, res), "teacher_timetables.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
                st.download_button("📄 Teacher Timetables (.csv)", build_teacher_csv_df(solved_inp, res).to_csv(index=False).encode("utf-8"), "teacher_timetables.csv", "text/csv", width="stretch")
            with d3:
                st.download_button("📦 Complete Master Workbook (.xlsx)", build_combined_excel_bytes(solved_inp, res), "school_timetable_complete.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary", width="stretch")


# ---------------------------------------------------------------------------
# Sidebar (after tabs so KPIs update instantly on first edit!)
# ---------------------------------------------------------------------------

current_inp = _build_timetable_input()
current_teaching = get_teaching_periods(current_inp.periods)
total_school_slots = len(current_inp.days) * len(current_teaching) * len(current_inp.classes)
sb_c_comb, _ = _combined_counts(current_inp.combined_blocks)
sb_c_rot, _ = _rotation_counts(current_inp.rotation_rules, current_inp.days)
total_class_demand = sum(sum(_safe_int(t.weekly_targets.get(c, 0)) for t in current_inp.teachers if c in t.assigned_classes) + sb_c_comb.get(c, 0) + sb_c_rot.get(c, 0) for c in current_inp.classes)
sb_profiles = group_teachers_by_person(current_inp.teachers)
pre_errors = [i for i in analyze_feasibility(current_inp) if i.level == "ERROR"]

with st.sidebar:
    st.markdown("### 🗓️ Timetable Creator")
    if st.button("← Home (Switch Mode)", width="stretch", key="creator_home_btn"):
        st.session_state.app_mode = None
        st.rerun()
    st.caption("Google OR-Tools **CP-SAT** · Auto Even Split")
    st.markdown("---")
    st.metric("Working Days", f"{len(current_inp.days)} days", ", ".join(current_inp.days))
    st.metric("Faculty", f"{len(sb_profiles)} teachers", f"{len(current_inp.teachers)} subject rows")
    st.metric("Teaching Periods / Day", f"{len(current_teaching)} periods", f"{len(current_inp.periods) - len(current_teaching)} recess")
    delta_txt = "Balanced" if total_class_demand == total_school_slots else (f"{total_school_slots - total_class_demand} free" if total_class_demand < total_school_slots else f"{total_class_demand - total_school_slots} overloaded!")
    st.metric("Class Slots Filled", f"{total_class_demand} / {total_school_slots}", delta_txt, delta_color="inverse" if total_class_demand > total_school_slots else "normal")
    st.markdown("---")
    st.session_state.timeout_sec = st.slider("Solve timeout (sec)", 1, 120, int(st.session_state.timeout_sec))
    if st.button("⚡ Generate Timetable", type="primary", width="stretch"):
        _run_solver(); st.rerun()
    if os.path.exists(TEST_CSV_PATH) and st.button("🧪 Load Test CSV (14 Classes)", width="stretch"):
        load_csv_into_session(pd.read_csv(TEST_CSV_PATH), teaching_periods=8); st.rerun()
    if st.button("↺ Reset to 4-Class Sample", width="stretch"):
        init_state(force=True); st.rerun()
    st.markdown("---")
    sb_res = st.session_state.last_result
    st.markdown("**Solver Status**")
    st.markdown(_status_badge_html(sb_res.status if sb_res else None), unsafe_allow_html=True)
    if sb_res:
        st.caption(f"Time: `{sb_res.solve_time:.2f}s`" + (f" · Penalty: `{int(sb_res.objective_value)}`" if sb_res.objective_value is not None else ""))
    elif pre_errors:
        st.error(f"{len(pre_errors)} input error(s) — see Tab 4 or Tab 7.")
    else:
        st.success("Pre-checks passed! Ready to solve.")
    st.markdown("---")
    st.caption("**Subject Categories**")
    st.markdown(_render_legend_html(), unsafe_allow_html=True)
