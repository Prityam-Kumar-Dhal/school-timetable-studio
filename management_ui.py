"""Colorful subject-themed UI styling, dual-mode landing screen, and Timetable Management view."""

from __future__ import annotations

import datetime
import html
import urllib.parse
from typing import Callable, Dict, List, Optional

import pandas as pd
import streamlit as st

from solver import (
    TimetableInput,
    TimetableResult,
    format_daily_split,
    get_teaching_periods,
    group_teachers_by_person,
    person_key_for,
)
from storage import (
    auto_assign_substitutions,
    build_substitution_pdf_bytes,
    build_timetable_pdf_bytes,
    compute_substitution_history_counts,
    decrypt_timetable_bundle,
    encrypt_timetable_bundle,
    find_substitute_candidates,
    get_absent_slots_for_day,
    get_person_normal_loads,
)


def _floating_educational_icons_html() -> str:
    """Fixed non-interactive layer of glowing floating educational SVG icons."""
    items = [
        # (left%, top%, size_px, duration_s, delay_s, anim_name, inner_svg)
        (4, 10, 68, 16, 0, "floatA", '<g stroke="#818CF8" stroke-width="2.2" fill="none"><ellipse cx="30" cy="30" rx="24" ry="9" transform="rotate(28 30 30)"/><ellipse cx="30" cy="30" rx="24" ry="9" transform="rotate(-28 30 30)"/><ellipse cx="30" cy="30" rx="24" ry="9" transform="rotate(90 30 30)"/><circle cx="30" cy="30" r="3.6" fill="#A5B4FC"/></g>'),
        (16, 28, 56, 20, -3, "floatB", '<text x="10" y="45" font-family="Georgia,serif" font-size="44" font-weight="bold" fill="#C084FC">π</text>'),
        (88, 12, 66, 18, -2, "floatC", '<g stroke="#F472B6" stroke-width="2.3" fill="none" stroke-linecap="round"><path d="M24,10 L36,10 M26,10 L26,24 L12,48 Q10,52 16,52 L44,52 Q50,52 48,48 L34,24 L34,10"/><path d="M18,38 Q30,33 42,38" stroke="#F9A8D4"/><circle cx="26" cy="45" r="2.2" fill="#F472B6"/><circle cx="35" cy="43" r="1.8" fill="#F472B6"/><circle cx="30" cy="4" r="2.2"/></g>'),
        (74, 22, 62, 19, -5, "floatA", '<g stroke="#FBBF24" stroke-width="2.2" fill="none" stroke-linecap="round"><path d="M30,18 Q17,12 6,19 L6,44 Q17,38 30,44 Q43,38 54,44 L54,19 Q43,12 30,18 Z"/><line x1="30" y1="18" x2="30" y2="44"/><path d="M12,26 L24,28 M12,33 L24,35 M36,28 L48,26 M36,35 L48,33" stroke-width="1.5"/></g>'),
        (91, 44, 62, 22, -1, "floatB", '<g stroke="#34D399" stroke-width="2.3" fill="none" stroke-linecap="round"><path d="M18,8 C42,20 18,32 42,44 C26,52 34,56 18,56"/><path d="M42,8 C18,20 42,32 18,44 C34,52 26,56 42,56" stroke="#6EE7B7"/><line x1="22" y1="15" x2="38" y2="15"/><line x1="23" y1="26" x2="37" y2="26"/><line x1="23" y1="37" x2="37" y2="37"/></g>'),
        (7, 52, 64, 17, -4, "floatC", '<text x="4" y="37" font-family="monospace" font-size="30" font-weight="bold" fill="#38BDF8">{ }</text><text x="8" y="52" font-family="monospace" font-size="11" fill="#7DD3FC">0101</text>'),
        (82, 68, 60, 21, -6, "floatA", '<g stroke="#2DD4BF" stroke-width="2.2" fill="none"><circle cx="30" cy="30" r="22"/><ellipse cx="30" cy="30" rx="10" ry="22"/><line x1="8" y1="30" x2="52" y2="30"/><path d="M11,20 Q30,25 49,20 M11,40 Q30,35 49,40" stroke-width="1.5"/></g>'),
        (12, 78, 58, 15, -2, "floatB", '<g stroke="#FB923C" stroke-width="2.3" fill="none" stroke-linejoin="round"><polygon points="10,48 50,48 10,12"/><polyline points="10,39 19,39 19,48"/><path d="M26,48 A14,14 0 0,0 20,36" stroke-width="1.6"/></g>'),
        (46, 8, 62, 23, -7, "floatC", '<g stroke="#A78BFA" stroke-width="2.2" fill="none" stroke-linejoin="round"><polygon points="30,8 50,19 50,41 30,52 10,41 10,19"/><circle cx="30" cy="30" r="10"/></g>'),
        (34, 84, 56, 18, -3, "floatA", '<g stroke="#FB7185" fill="#FB7185" stroke-width="2.2"><circle cx="19" cy="43" r="6"/><circle cx="43" cy="37" r="6"/><line x1="25" y1="43" x2="25" y2="14" fill="none"/><line x1="49" y1="37" x2="49" y2="8" fill="none"/><line x1="25" y1="14" x2="49" y2="8" stroke-width="4"/></g>'),
        (64, 82, 62, 19, -4, "floatB", '<g stroke="#C084FC" stroke-width="2.1" fill="none"><path d="M30,10 C45,10 52,22 50,35 C48,46 37,51 28,49 C21,48 20,41 25,38 C29,35 14,33 11,25 C8,16 18,10 30,10 Z"/><circle cx="23" cy="21" r="2.6" fill="#F87171" stroke="none"/><circle cx="34" cy="19" r="2.6" fill="#FBBF24" stroke="none"/><circle cx="42" cy="28" r="2.6" fill="#34D399" stroke="none"/><circle cx="36" cy="38" r="2.6" fill="#60A5FA" stroke="none"/></g>'),
        (29, 14, 72, 24, -8, "floatA", '<text x="4" y="38" font-family="Georgia,serif" font-size="19" font-style="italic" font-weight="bold" fill="#67E8F9">E = mc²</text>'),
        (60, 14, 52, 17, -1, "floatC", '<text x="12" y="45" font-family="Georgia,serif" font-size="40" font-weight="bold" fill="#60A5FA">Σ</text>'),
        (93, 84, 56, 16, -5, "floatB", '<g stroke="#4ADE80" stroke-width="2" fill="#22C55E" fill-opacity="0.6"><polygon points="30,8 35.5,21 49,22 38.5,31 42,45 30,37 18,45 21.5,31 11,22 24.5,21"/></g>'),
        (48, 48, 76, 26, -6, "floatC", '<text x="2" y="38" font-family="Georgia,serif" font-size="17" font-style="italic" font-weight="bold" fill="#E879F9">a²+b²=c²</text>'),
        (24, 62, 60, 20, -2, "floatA", '<g stroke="#38BDF8" stroke-width="2.2" fill="none" stroke-linejoin="round"><polygon points="30,12 54,23 30,34 6,23"/><path d="M15,27 L15,41 Q30,49 45,41 L45,27"/><line x1="54" y1="23" x2="54" y2="39"/></g>'),
        (72, 46, 56, 19, -9, "floatB", '<g stroke="#4ADE80" stroke-width="2.2" fill="none" stroke-linecap="round"><path d="M12,48 Q12,14 48,12 Q46,48 12,48 Z"/><path d="M12,48 L36,24" stroke-width="1.6"/></g>'),
        (38, 66, 62, 22, -4, "floatC", '<g stroke="#FACC15" stroke-width="2.2" fill="none" stroke-linecap="round"><circle cx="30" cy="24" r="14"/><path d="M24,38 L36,38 M25,44 L35,44 M27,49 L33,49"/><path d="M30,4 L30,7 M50,24 L47,24 M10,24 L13,24 M44,10 L42,12 M16,10 L18,12" stroke-width="1.8"/></g>'),
    ]
    spans = []
    for left, top, size, dur, delay, anim, inner in items:
        spans.append(
            f'<div class="edu-float {anim}" style="left:{left}%;top:{top}%;'
            f'width:{size}px;height:{size}px;animation-duration:{dur}s;animation-delay:{delay}s;">'
            f'<svg viewBox="0 0 60 60" width="{size}" height="{size}">{inner}</svg></div>'
        )
    return f'<div class="edu-bg-layer">{"".join(spans)}</div>'


def inject_colorful_theme() -> None:
    """Apply rich dark academic gradient + smoothly floating educational SVG icons."""
    floating_html = _floating_educational_icons_html()
    st.markdown(
        """
<style>
    /* Deep rich dark academic gradient backdrop */
    .stApp {
        background:
            radial-gradient(circle at 12% 18%, rgba(99, 102, 241, 0.28) 0%, transparent 42%),
            radial-gradient(circle at 86% 16%, rgba(236, 72, 153, 0.20) 0%, transparent 40%),
            radial-gradient(circle at 78% 82%, rgba(20, 184, 166, 0.22) 0%, transparent 42%),
            radial-gradient(circle at 18% 84%, rgba(168, 85, 247, 0.22) 0%, transparent 40%),
            linear-gradient(135deg, #090E1A 0%, #131230 35%, #0C2238 70%, #1A143A 100%);
        background-attachment: fixed;
        color: #F1F5F9;
    }

    /* Fixed floating educational icon layer behind app content */
    .edu-bg-layer {
        position: fixed;
        inset: 0;
        overflow: hidden;
        pointer-events: none;
        z-index: 0;
    }
    .edu-float {
        position: absolute;
        opacity: 0.34;
        filter: drop-shadow(0 0 10px rgba(129, 140, 248, 0.28));
        will-change: transform;
    }
    @keyframes floatA {
        0%, 100% { transform: translate(0px, 0px) rotate(-6deg); }
        33%      { transform: translate(14px, -22px) rotate(6deg); }
        66%      { transform: translate(-10px, -12px) rotate(-2deg); }
    }
    @keyframes floatB {
        0%, 100% { transform: translate(0px, 0px) rotate(4deg); }
        50%      { transform: translate(-16px, -26px) rotate(-9deg); }
    }
    @keyframes floatC {
        0%, 100% { transform: translate(0px, 0px) rotate(0deg) scale(1); }
        40%      { transform: translate(12px, 18px) rotate(8deg) scale(1.06); }
        75%      { transform: translate(-14px, -14px) rotate(-6deg) scale(0.96); }
    }
    .floatA { animation: floatA ease-in-out infinite; }
    .floatB { animation: floatB ease-in-out infinite; }
    .floatC { animation: floatC ease-in-out infinite; }

    /* Keep Streamlit content cleanly above the floating icons */
    .stApp > header {
        background: rgba(9, 14, 26, 0.45) !important;
        backdrop-filter: blur(6px);
    }
    section[data-testid="stMain"] .block-container {
        position: relative;
        z-index: 2;
    }

    /* High-contrast light typography on dark canvas */
    section[data-testid="stMain"] h1,
    section[data-testid="stMain"] h2,
    section[data-testid="stMain"] h3,
    section[data-testid="stMain"] h4,
    section[data-testid="stMain"] h5,
    section[data-testid="stMain"] [data-testid="stMarkdownContainer"] p,
    section[data-testid="stMain"] [data-testid="stMarkdownContainer"] li,
    section[data-testid="stMain"] label,
    section[data-testid="stMain"] [data-testid="stCaptionContainer"] {
        color: #E2E8F0;
    }
    section[data-testid="stMain"] [data-testid="stCaptionContainer"] {
        color: #94A3B8;
    }

    /* Sleek dark-glass sidebar */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, rgba(15, 23, 42, 0.94) 0%, rgba(30, 27, 75, 0.92) 100%) !important;
        border-right: 1px solid rgba(129, 140, 248, 0.28);
        backdrop-filter: blur(12px);
        z-index: 3;
    }
    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] [data-testid="stMetricValue"],
    section[data-testid="stSidebar"] [data-testid="stMetricLabel"] {
        color: #F1F5F9 !important;
    }
    section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
        color: #CBD5E1 !important;
    }

    /* Vibrant hero & landing banners */
    .hero-banner {
        background: linear-gradient(115deg, rgba(49, 46, 129, 0.92) 0%, rgba(109, 40, 217, 0.90) 45%, rgba(2, 132, 199, 0.90) 80%, rgba(13, 148, 136, 0.92) 100%) !important;
        box-shadow: 0 14px 36px rgba(79, 70, 229, 0.35) !important;
        border: 1px solid rgba(255, 255, 255, 0.22);
        backdrop-filter: blur(8px);
    }
    .landing-hero {
        background: linear-gradient(120deg, rgba(30, 27, 75, 0.88) 0%, rgba(79, 70, 229, 0.86) 38%, rgba(147, 51, 234, 0.86) 68%, rgba(13, 148, 136, 0.88) 100%);
        color: #FFFFFF;
        padding: 2.3rem 2.2rem;
        border-radius: 20px;
        text-align: center;
        margin: 0.8rem 0 1.8rem 0;
        box-shadow: 0 20px 50px rgba(79, 70, 229, 0.38);
        border: 1px solid rgba(255, 255, 255, 0.22);
        backdrop-filter: blur(10px);
    }
    .landing-hero h1 { font-size: 2.35rem; font-weight: 800; margin: 0 0 0.45rem 0; color: #FFFFFF !important; letter-spacing: -0.025em; }
    .landing-hero p { font-size: 1.05rem; color: #E0E7FF !important; margin: 0 auto; max-width: 720px; }

    .mode-card {
        border-radius: 18px;
        padding: 1.65rem 1.7rem;
        color: #FFFFFF;
        min-height: 225px;
        box-shadow: 0 16px 38px rgba(0, 0, 0, 0.35);
        margin-bottom: 0.75rem;
        border: 1px solid rgba(255, 255, 255, 0.24);
        backdrop-filter: blur(10px);
    }
    .mode-card-create { background: linear-gradient(135deg, rgba(67, 56, 202, 0.90) 0%, rgba(37, 99, 235, 0.88) 55%, rgba(8, 145, 178, 0.90) 100%); }
    .mode-card-manage { background: linear-gradient(135deg, rgba(190, 18, 60, 0.90) 0%, rgba(147, 51, 234, 0.88) 58%, rgba(79, 70, 229, 0.90) 100%); }
    .mode-card h2 { color: #FFFFFF !important; margin: 0.2rem 0 0.55rem 0; font-size: 1.48rem; font-weight: 800; }
    .mode-card p, .mode-card li { color: rgba(255, 255, 255, 0.95) !important; font-size: 0.93rem; line-height: 1.48; }
    .mode-card ul { margin: 0.4rem 0 0 1.1rem; padding: 0; }
    .mode-badge { display: inline-block; background: rgba(255,255,255,0.22); color: #FFFFFF; font-size: 0.72rem; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; padding: 0.2rem 0.65rem; border-radius: 999px; }

    /* Keep light cards, callouts, expanders & timetable cells ultra-readable */
    .rule-callout {
        background: rgba(255, 255, 255, 0.95);
        border-left: 5px solid #A855F7;
        border-radius: 12px;
        padding: 0.88rem 1.12rem;
        margin: 0.6rem 0 1rem 0;
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22);
        color: #1E293B !important;
        font-size: 0.88rem;
    }
    .rule-callout b, .rule-callout i, .rule-callout code { color: #0F172A !important; }

    .kpi-card {
        background: rgba(255, 255, 255, 0.96) !important;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.20) !important;
        border: 1px solid rgba(255, 255, 255, 0.6) !important;
    }
    .kpi-label { color: #475569 !important; }
    .kpi-value { color: #0F172A !important; }
    .kpi-sub { color: #64748B !important; }

    div[data-testid="stTabs"] [role="tablist"] {
        background: rgba(15, 23, 42, 0.76);
        padding: 0.34rem 0.45rem;
        border-radius: 12px;
        border: 1px solid rgba(129, 140, 248, 0.28);
        backdrop-filter: blur(8px);
    }
    div[data-testid="stTabs"] button[role="tab"] {
        color: #CBD5E1 !important;
    }
    div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
        color: #FFFFFF !important;
        background: linear-gradient(90deg, rgba(79,70,229,0.55), rgba(14,165,233,0.45));
        border-radius: 8px;
    }

    div[data-testid="stExpander"] {
        background: rgba(15, 23, 42, 0.72);
        border: 1px solid rgba(148, 163, 184, 0.28);
        border-radius: 12px;
        backdrop-filter: blur(8px);
    }
    div[data-testid="stExpander"] summary,
    div[data-testid="stExpander"] summary p {
        color: #F1F5F9 !important;
    }

    /* Keep timetable HTML tables crisp & dark-framed */
    .tt-wrap {
        border: 1px solid rgba(129, 140, 248, 0.35) !important;
        box-shadow: 0 10px 28px rgba(0, 0, 0, 0.32) !important;
    }
</style>
"""
        + floating_html,
        unsafe_allow_html=True,
    )


def render_landing_screen() -> None:
    """First-open screen presenting the two core application modes."""
    st.markdown(
        """
<div class="landing-hero">
    <h1>🎓 School Timetable Studio</h1>
    <p>Build conflict-free timetables with Google OR-Tools CP-SAT, seal them in a password-encrypted file with printable PDFs, and manage daily teacher leave substitutions effortlessly.</p>
</div>
""",
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown(
            """
<div class="mode-card mode-card-create">
    <span class="mode-badge">Option 1 · Generator</span>
    <h2>🛠️ Create Timetable & Save Data</h2>
    <p>Configure your school schedule and let CP-SAT optimize every slot automatically:</p>
    <ul>
        <li>Working days, timings, recesses & CSV import</li>
        <li>Multi-subject teachers (Theory + Lab) & auto even daily split</li>
        <li>Combined sections (e.g., <b>Maths / Hindi / Odia</b>) & Science/SST rotation</li>
        <li>Export <b>Encrypted <code>.ttenc</code></b>, printable <b>PDF</b>, Excel & CSV</li>
    </ul>
</div>
""",
            unsafe_allow_html=True,
        )
        if st.button("🚀 Open Timetable Creator", type="primary", width="stretch", key="go_create"):
            st.session_state.app_mode = "create"
            st.rerun()

    with c2:
        st.markdown(
            """
<div class="mode-card mode-card-manage">
    <span class="mode-badge">Option 2 · Operations</span>
    <h2>📋 Timetable Management</h2>
    <p>Unlock your saved encrypted timetable (<code>.ttenc</code>) for daily school operations:</p>
    <ul>
        <li>Mark one or more teachers absent / on leave for any day</li>
        <li><b>Smart Substitution Finder</b> (free teachers only, subject-independent)</li>
        <li>Enforces <b>General Daily Max</b> guard (never overloads a teacher!)</li>
        <li>Download printable <b>Daily Substitution Slip PDF</b> & CSV</li>
    </ul>
</div>
""",
            unsafe_allow_html=True,
        )
        if st.button("🔓 Open Timetable Management", width="stretch", key="go_manage"):
            st.session_state.app_mode = "manage"
            st.rerun()

    st.markdown("")
    st.markdown(
        """
<div class="rule-callout" style="text-align:center; border-left: 5px solid #0891B2;">
    <b>Subjects Featured:</b> &nbsp;
    π Mathematics &nbsp;·&nbsp; ⚛️ Physics &nbsp;·&nbsp; 🧪 Chemistry &nbsp;·&nbsp; 🧬 Biology &nbsp;·&nbsp;
    💻 Computer Science &nbsp;·&nbsp; 🌍 Geography &nbsp;·&nbsp; 📖 Literature &nbsp;·&nbsp; 🎵 Music &amp; Art &nbsp;·&nbsp; ⚽ PT
</div>
""",
        unsafe_allow_html=True,
    )


def render_management_mode(
    render_class_grid_fn: Callable,
    render_person_grid_fn: Callable,
    render_legend_fn: Callable,
    kpi_card_fn: Callable,
) -> None:
    """Full Option 2 workspace: import encrypted `.ttenc` & handle absent-teacher substitutions."""
    with st.sidebar:
        st.markdown("### 📋 Management")
        if st.button("← Home (Switch Mode)", width="stretch", key="mgmt_home_btn"):
            st.session_state.app_mode = None
            st.rerun()
        st.markdown("---")
        if st.session_state.get("mgmt_result") is not None:
            meta = st.session_state.get("mgmt_meta", {})
            st.success(f"Loaded: **{meta.get('school_name', 'Timetable')}**")
            if meta.get("saved_at"):
                st.caption(f"Saved: `{meta['saved_at']}`")
            if st.button("🔒 Lock / Upload Another File", width="stretch"):
                st.session_state.mgmt_input = None
                st.session_state.mgmt_result = None
                st.session_state.mgmt_meta = {}
                st.session_state.mgmt_subs = {}
                st.rerun()
        st.markdown("---")
        st.caption("**Subject Categories**")
        st.markdown(render_legend_fn(), unsafe_allow_html=True)

    st.markdown(
        """
<div class="hero-banner">
    <h1>📋 Timetable Management &amp; Leave Substitution</h1>
    <p>Unlock your encrypted <code>.ttenc</code> timetable to assign fair, conflict-free substitute teachers without exceeding anyone's normal daily class limit.</p>
</div>
""",
        unsafe_allow_html=True,
    )

    m_inp: Optional[TimetableInput] = st.session_state.get("mgmt_input")
    m_res: Optional[TimetableResult] = st.session_state.get("mgmt_result")

    if m_inp is None or m_res is None:
        st.markdown("### Step 1: Unlock Your Encrypted Timetable File (`.ttenc`)")
        u1, u2 = st.columns([1.4, 1.0], gap="large")
        with u1:
            uploaded = st.file_uploader(
                "Upload `.ttenc` encrypted timetable file",
                type=["ttenc", "json"],
                key="ttenc_uploader",
            )
            pwd = st.text_input("File Password", type="password", placeholder="Enter password used when saving", key="ttenc_pwd")
            if st.button("🔓 Unlock & Load Timetable", type="primary", width="stretch"):
                if uploaded is None:
                    st.warning("Please upload a `.ttenc` file first.")
                else:
                    try:
                        d_inp, d_res, d_meta = decrypt_timetable_bundle(uploaded.getvalue(), pwd)
                        st.session_state.mgmt_input = d_inp
                        st.session_state.mgmt_result = d_res
                        st.session_state.mgmt_meta = d_meta
                        st.session_state.mgmt_subs = {}
                        st.session_state.mgmt_sub_log = list(d_meta.get("substitution_log", []))
                        st.session_state.mgmt_file_pwd = pwd.strip()
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        with u2:
            st.markdown(
                """
<div class="rule-callout">
    <b>🔐 Why Encrypted?</b><br/>
    Your single <code>.ttenc</code> archive stores classes, teachers, combined blocks, rotations, and generated slots securely using <b>AES-128-CBC + HMAC-SHA256 (Fernet + PBKDF2)</b>.
</div>
""",
                unsafe_allow_html=True,
            )
            if st.session_state.get("last_result") and st.session_state.last_result.is_solved:
                if st.button("⚡ Use Timetable Created in Option 1", width="stretch"):
                    st.session_state.mgmt_input = st.session_state.last_input
                    st.session_state.mgmt_result = st.session_state.last_result
                    st.session_state.mgmt_meta = {
                        "school_name": st.session_state.get("school_name", "School Timetable"),
                        "saved_at": "Current session",
                    }
                    st.session_state.mgmt_subs = {}
                    st.session_state.mgmt_sub_log = list(st.session_state.get("mgmt_sub_log", []))
                    st.session_state.mgmt_file_pwd = str(st.session_state.get("ttenc_save_pwd", "")).strip()
                    st.rerun()
        return

    meta = st.session_state.get("mgmt_meta", {})
    school_name = meta.get("school_name", "School Timetable")
    profiles = group_teachers_by_person(m_inp.teachers)
    p_by_name = {pr.name: pr for pr in profiles}

    # Top overview bar
    o1, o2, o3, o4 = st.columns([1.2, 1.0, 1.0, 1.2])
    o1.markdown(kpi_card_fn("School", school_name, meta.get("saved_at", "")), unsafe_allow_html=True)
    o2.markdown(kpi_card_fn("Classes", str(len(m_inp.classes)), ", ".join(m_inp.classes[:5]) + ("..." if len(m_inp.classes) > 5 else "")), unsafe_allow_html=True)
    o3.markdown(kpi_card_fn("Faculty", str(len(profiles)), f"{len(m_inp.days)} days/week"), unsafe_allow_html=True)
    with o4:
        st.write("")
        pdf_bytes = build_timetable_pdf_bytes(m_inp, m_res, school_name=school_name)
        st.download_button(
            "🖨️ Download Full Timetable PDF",
            data=pdf_bytes,
            file_name="school_timetable.pdf",
            mime="application/pdf",
            width="stretch",
        )

    tab_sub, tab_ledger, tab_matrix, tab_msg, tab_m_cls, tab_m_tch = st.tabs(
        [
            "🙋 Leave Substitution",
            "📒 Fairness Ledger",
            "🗺️ Free Teachers & Lab Matrix",
            "📢 Messages & Display Board",
            "🏫 Class Timetables",
            "👨‍🏫 Teacher Timetables",
        ]
    )

    # Historical fairness counts (used automatically in Leave Substitution!)
    sub_log: List[dict] = list(st.session_state.get("mgmt_sub_log", []))
    hist_counts = compute_substitution_history_counts(sub_log)
    latest_slip_rows: List[dict] = []
    latest_date_str = datetime.date.today().strftime("%d %b %Y")
    latest_sel_day = m_inp.days[0] if m_inp.days else "Mon"
    latest_absent_names: List[str] = []

    # ---------- SUB-TAB 1: SUBSTITUTION FINDER ----------
    with tab_sub:
        st.markdown(
            """
<div class="rule-callout">
    <b>Substitution Fairness Rule:</b> Subject does <i>not</i> restrict coverage. A teacher can substitute a period <b>only if</b>:<br/>
    1. They are <b>FREE</b> in that period (and not absent or covering another class at the same time), <b>AND</b><br/>
    2. Taking it keeps their total classes today <b>≤ their General Daily Max</b> (their normal peak day across the week).<br/>
    <i>Example:</i> If Rajendra normally teaches 5/day (4 on Fri/Sat) and is already at <b>5/5</b> on Thu, while Anita is at <b>4/5</b> on Thu, <b>Anita</b> is assigned — Rajendra is skipped so he never gets 6!
</div>
""",
            unsafe_allow_html=True,
        )

        s1, s2, s3 = st.columns([0.9, 0.9, 2.2])
        with s1:
            sel_date = st.date_input("Leave Date", value=datetime.date.today(), key="sub_date")
            weekday_short = sel_date.strftime("%a")
            latest_date_str = sel_date.strftime("%d %b %Y")
        with s2:
            def_day_idx = m_inp.days.index(weekday_short) if weekday_short in m_inp.days else 0
            sel_day = st.selectbox("Timetable Day", options=m_inp.days, index=def_day_idx, key="sub_day")
            latest_sel_day = sel_day
        with s3:
            absent_names = st.multiselect(
                "Absent Teacher(s) / On Leave Today",
                options=[pr.name for pr in profiles],
                default=[],
                placeholder="Select 1 or more absent teachers...",
                key="sub_absent_list",
            )
            latest_absent_names = list(absent_names)

        if not absent_names:
            st.info("Select one or more absent teachers above to see affected periods and smart substitute recommendations.")
            # Show everyone's General Daily Max reference table
            ref_rows = []
            for pr in profiles:
                d_loads, gmax = get_person_normal_loads(m_inp, m_res, pr)
                ref_rows.append(
                    {
                        "Teacher": pr.name,
                        "Subject(s)": ", ".join(pr.subjects),
                        **d_loads,
                        "General Daily Max": gmax,
                        f"Headroom on {sel_day}": max(0, gmax - d_loads.get(sel_day, 0)),
                    }
                )
            st.markdown(f"#### Faculty Normal Daily Loads & Headroom on **{sel_day}**")
            st.dataframe(pd.DataFrame(ref_rows), width="stretch", hide_index=True)
        else:
            absent_keys = [person_key_for(n) for n in absent_names]
            affected_slots = get_absent_slots_for_day(m_inp, m_res, sel_day, absent_keys)

            if not affected_slots:
                st.success(f"No scheduled classes found for {', '.join(absent_names)} on **{sel_day}** — no substitutions needed!")
            else:
                ctx_key = f"{sel_day}|{'|'.join(sorted(absent_keys))}|{len(sub_log)}"
                if st.session_state.get("mgmt_subs_ctx") != ctx_key:
                    st.session_state.mgmt_subs = auto_assign_substitutions(
                        m_inp, m_res, sel_day, absent_keys, history_counts=hist_counts
                    )
                    st.session_state.mgmt_subs_ctx = ctx_key

                act1, act2 = st.columns([1.3, 2.5])
                if act1.button("⚡ Auto-Assign Best Substitutes", type="primary", width="stretch"):
                    st.session_state.mgmt_subs = auto_assign_substitutions(
                        m_inp, m_res, sel_day, absent_keys, history_counts=hist_counts
                    )
                    st.rerun()
                act2.caption(f"**{len(affected_slots)} period(s)** need coverage on **{sel_date.strftime('%d %b %Y')} ({sel_day})** · Ranked using **General Daily Max + Fairness History**.")

                current_subs: Dict[str, Optional[str]] = dict(st.session_state.get("mgmt_subs", {}))
                slip_rows = []
                st.markdown("#### Period-by-Period Substitution Plan")
                for slot in affected_slots:
                    skey = slot["slot_key"]
                    # Exclude this slot's own current pick when recomputing its dropdown options
                    other_subs = {k: v for k, v in current_subs.items() if k != skey and v}
                    eligible, blocked = find_substitute_candidates(
                        m_inp, m_res, sel_day, slot["period_index"], absent_keys, other_subs,
                        history_counts=hist_counts,
                    )
                    elig_names = [c["teacher_name"] for c in eligible]
                    options = ["— Unassigned —"] + elig_names
                    cur_pick = current_subs.get(skey)
                    if cur_pick not in elig_names:
                        cur_pick = None

                    lbl_extra = f" [{slot['rotation_sub_label']}]" if slot["is_rotation"] and slot["rotation_sub_label"] else (" [Combined]" if slot["is_combined"] else "")
                    with st.expander(
                        f"**{slot['period_label']} ({slot['time_range']})** · Class **{slot['class_name']}** · "
                        f"{slot['subject']}{lbl_extra} (Absent: {slot['absent_teacher']})  →  "
                        f"{'✅ ' + cur_pick if cur_pick else '⚠️ NEEDS SUBSTITUTE'}",
                        expanded=True,
                    ):
                        pc1, pc2 = st.columns([1.2, 1.8])
                        with pc1:
                            chosen = st.selectbox(
                                "Assign Substitute (Eligible Only — Below General Daily Max)",
                                options=options,
                                index=(options.index(cur_pick) if cur_pick in options else 0),
                                key=f"pick_sub_{skey}",
                            )
                            picked_name = None if chosen == "— Unassigned —" else chosen
                            current_subs[skey] = picked_name

                        load_check_txt = "—"
                        with pc2:
                            if eligible:
                                best = next((c for c in eligible if c["teacher_name"] == picked_name), eligible[0])
                                if picked_name:
                                    load_check_txt = f"{best['current_today']} → {best['after_taking']} / {best['general_daily_max']}"
                                    st.success(f"**{picked_name}** · {best['reason']}")
                                else:
                                    st.warning(f"Unassigned. Recommended: **{eligible[0]['teacher_name']}** ({eligible[0]['reason']}).")
                            else:
                                st.error("No free teacher is currently below their general daily max in this period!")

                        # Transparent audit of eligible & skipped teachers
                        t_elig, t_blk = st.tabs([f"✅ Eligible ({len(eligible)})", f"⛔ Free but at Daily Max ({len(blocked)})"])
                        with t_elig:
                            if eligible:
                                st.dataframe(pd.DataFrame([{"Teacher": c["teacher_name"], "Load Today": f"{c['current_today']}/{c['general_daily_max']}", "Headroom": f"+{c['headroom']}", "After Taking": f"{c['after_taking']}/{c['general_daily_max']}", "Weekly Load": c["weekly_total"]} for c in eligible]), width="stretch", hide_index=True)
                            else:
                                st.caption("None available below their general daily max.")
                        with t_blk:
                            if blocked:
                                st.dataframe(pd.DataFrame([{"Teacher": c["teacher_name"], "Load Today": f"{c['current_today']}/{c['general_daily_max']}", "Why Skipped": c["reason"]} for c in blocked]), width="stretch", hide_index=True)
                            else:
                                st.caption("No free teachers blocked by daily max cap.")

                        slip_rows.append(
                            {
                                "Date": sel_date.strftime("%d %b %Y"),
                                "Day": sel_day,
                                "Period": slot["period_label"],
                                "Time": slot["time_range"],
                                "Class": slot["class_name"],
                                "Subject": slot["subject"],
                                "Absent Teacher": slot["absent_teacher"],
                                "Substitute Teacher": picked_name or "UNASSIGNED",
                                "Sub Load Check": load_check_txt,
                            }
                        )

                st.session_state.mgmt_subs = current_subs
                latest_slip_rows = list(slip_rows)

                # Impact summary table for all substitutes assigned today
                sub_counts: Dict[str, int] = {}
                for v in current_subs.values():
                    if v:
                        pk = person_key_for(v)
                        sub_counts[pk] = sub_counts.get(pk, 0) + 1
                if sub_counts:
                    st.markdown("#### Substitute Load Impact Today")
                    imp_rows = []
                    for pk, added in sorted(sub_counts.items()):
                        pr = next(p for p in profiles if p.person_key == pk)
                        loads, gmax = get_person_normal_loads(m_inp, m_res, pr)
                        reg = loads.get(sel_day, 0)
                        imp_rows.append(
                            {
                                "Substitute Teacher": pr.name,
                                "Regular Classes Today": reg,
                                "Substitutions Added": f"+{added}",
                                "New Total Today": reg + added,
                                "General Daily Max": gmax,
                                "Past Logged Subs": hist_counts.get(pk, 0),
                                "Status": "OK (≤ Max)" if (reg + added) <= gmax else "EXCEEDED",
                            }
                        )
                    st.dataframe(pd.DataFrame(imp_rows), width="stretch", hide_index=True)

                st.markdown("---")
                d1, d2, d3 = st.columns(3)
                sub_pdf = build_substitution_pdf_bytes(school_name, sel_date.strftime("%d %b %Y"), sel_day, absent_names, slip_rows)
                d1.download_button("🖨️ Download Substitution Slip (.pdf)", sub_pdf, f"substitution_{sel_date}_{sel_day}.pdf", "application/pdf", type="primary", width="stretch")
                d2.download_button("📄 Download Substitution Slip (.csv)", pd.DataFrame(slip_rows).to_csv(index=False).encode("utf-8"), f"substitution_{sel_date}_{sel_day}.csv", "text/csv", width="stretch")
                if d3.button("💾 Log Today's Subs to Fairness Ledger", width="stretch", key="btn_log_subs"):
                    existing_keys = {
                        (e.get("date"), e.get("period"), e.get("class_name"), e.get("absent_teacher"))
                        for e in st.session_state.get("mgmt_sub_log", [])
                    }
                    added_n = 0
                    new_log = list(st.session_state.get("mgmt_sub_log", []))
                    for sr in slip_rows:
                        if sr["Substitute Teacher"] == "UNASSIGNED":
                            continue
                        dk = (sel_date.isoformat(), sr["Period"], sr["Class"], sr["Absent Teacher"])
                        if dk in existing_keys:
                            continue
                        new_log.append(
                            {
                                "date": sel_date.isoformat(),
                                "day": sel_day,
                                "period": sr["Period"],
                                "time": sr["Time"],
                                "class_name": sr["Class"],
                                "subject": sr["Subject"],
                                "absent_teacher": sr["Absent Teacher"],
                                "substitute_teacher": sr["Substitute Teacher"],
                                "substitute_person_key": person_key_for(sr["Substitute Teacher"]),
                            }
                        )
                        added_n += 1
                    st.session_state.mgmt_sub_log = new_log
                    st.success(f"Logged **{added_n}** substitution(s) to the Fairness Ledger! Save updated `.ttenc` in the **Fairness Ledger** tab.")
                    st.rerun()

    # ---------- SUB-TAB 2 (#1): FAIRNESS LEDGER ----------
    with tab_ledger:
        st.markdown("### 📒 Live Substitute History & Fairness Ledger")
        st.caption("Tracks every logged substitution over the month/term. **Auto-Assign** prioritizes teachers with **fewer historical coverages** while still obeying the **General Daily Max** guard.")
        log_list: List[dict] = list(st.session_state.get("mgmt_sub_log", []))
        cur_hist = compute_substitution_history_counts(log_list)
        this_month = datetime.date.today().strftime("%Y-%m")
        month_cnt = sum(1 for e in log_list if str(e.get("date", "")).startswith(this_month))

        l1, l2, l3, l4 = st.columns(4)
        l1.markdown(kpi_card_fn("Total Logged Subs", str(len(log_list)), "All-time in this file"), unsafe_allow_html=True)
        l2.markdown(kpi_card_fn("This Month", str(month_cnt), this_month), unsafe_allow_html=True)
        l3.markdown(kpi_card_fn("Teachers Covered", str(len(cur_hist)), f"of {len(profiles)} total"), unsafe_allow_html=True)
        if cur_hist:
            mx_pk = max(cur_hist, key=lambda k: cur_hist[k])
            mx_name = next((p.name for p in profiles if p.person_key == mx_pk), mx_pk)
            l4.markdown(kpi_card_fn("Most Covered", str(cur_hist[mx_pk]), mx_name), unsafe_allow_html=True)
        else:
            l4.markdown(kpi_card_fn("Most Covered", "0", "Log subs in Tab 1"), unsafe_allow_html=True)

        # Fairness summary table & chart
        last_date_map: Dict[str, str] = {}
        month_map: Dict[str, int] = {}
        for e in log_list:
            pk = e.get("substitute_person_key") or person_key_for(e.get("substitute_teacher", ""))
            dval = str(e.get("date", ""))
            if dval > last_date_map.get(pk, ""):
                last_date_map[pk] = dval
            if dval.startswith(this_month):
                month_map[pk] = month_map.get(pk, 0) + 1

        fair_rows = [
            {
                "Teacher": pr.name,
                "Subject(s)": ", ".join(pr.subjects),
                "Total Subs": cur_hist.get(pr.person_key, 0),
                "This Month": month_map.get(pr.person_key, 0),
                "Last Covered": last_date_map.get(pr.person_key, "—"),
            }
            for pr in profiles
        ]
        fair_rows.sort(key=lambda r: (-r["Total Subs"], r["Teacher"]))
        fc1, fc2 = st.columns([1.2, 1.0], gap="large")
        with fc1:
            st.markdown("#### Teacher Fairness Table")
            st.dataframe(pd.DataFrame(fair_rows), width="stretch", hide_index=True)
        with fc2:
            st.markdown("#### Coverage Count Chart")
            if log_list:
                chart_df = pd.DataFrame(fair_rows)[["Teacher", "Total Subs"]].set_index("Teacher")
                st.bar_chart(chart_df)
            else:
                st.info("No logged substitutions yet. Use **Leave Substitution → Log Today's Subs** to populate the ledger.")

        st.markdown("#### Full Substitution History Log")
        if log_list:
            st.dataframe(pd.DataFrame(reversed(log_list)), width="stretch", hide_index=True)
            b1, b2, b3 = st.columns(3)
            b1.download_button("📄 Export Ledger CSV", pd.DataFrame(log_list).to_csv(index=False).encode("utf-8"), "substitution_ledger.csv", "text/csv", width="stretch")
            if b2.button("↩ Undo Last Logged Entry", width="stretch"):
                st.session_state.mgmt_sub_log = log_list[:-1]
                st.rerun()
            if b3.button("🗑️ Clear Entire Log", width="stretch"):
                st.session_state.mgmt_sub_log = []
                st.rerun()

        # Re-export updated encrypted .ttenc containing the updated substitution log!
        st.markdown("---")
        st.markdown("#### 🔐 Save Updated `.ttenc` (Includes Fairness Ledger)")
        sp1, sp2 = st.columns([1.3, 1.1])
        save_pwd = sp1.text_input(
            "Password for updated `.ttenc`",
            value=str(st.session_state.get("mgmt_file_pwd", "")),
            type="password",
            key="mgmt_resave_pwd",
        )
        with sp2:
            st.write(""); st.write("")
            if save_pwd.strip():
                updated_enc = encrypt_timetable_bundle(
                    m_inp, m_res, save_pwd.strip(), school_name=school_name, substitution_log=log_list
                )
                st.download_button(
                    "🔐 Download Updated .ttenc Archive",
                    data=updated_enc,
                    file_name="school_timetable_updated.ttenc",
                    mime="application/octet-stream",
                    type="primary",
                    width="stretch",
                )
            else:
                st.caption("Enter password to save updated `.ttenc`.")

    # ---------- SUB-TAB 3 (#4): FREE TEACHERS & LAB/ROOM MATRIX ----------
    with tab_matrix:
        st.markdown("### 🗺️ Teacher Free-Period Matrix & Master Lab / Room Sheet")
        sub_free, sub_lab = st.tabs(["🆓 Free-Teacher Matrix (Day × Period)", "🔬 Lab / Room Occupancy & Clashes"])

        with sub_free:
            day_pick = st.selectbox("Select Day (or View Full Week Summary)", ["All Days"] + m_inp.days, key="free_mtx_day")
            days_to_show = m_inp.days if day_pick == "All Days" else [day_pick]
            parts = ['<div class="tt-wrap"><table class="tt-grid"><thead><tr><th>Day</th>']
            for p in m_inp.periods:
                cls_h = ' class="recess-hdr"' if p.is_recess else ""
                parts.append(f'<th{cls_h}>{html.escape(p.label)}<span class="hdr-time">{html.escape(p.time_range)}</span></th>')
            parts.append("</tr></thead><tbody>")

            free_csv_rows = []
            for d in days_to_show:
                parts.append(f'<tr><td class="day-col">{html.escape(d)}</td>')
                for p in m_inp.periods:
                    if p.is_recess:
                        parts.append('<td class="recess-cell">RECESS</td>')
                        continue
                    busy_pk = {a.person_key for a in m_res.assignments if a.day == d and a.period_index == p.index}
                    chips = []
                    free_names = []
                    elig_cnt = 0
                    for pr in profiles:
                        if pr.person_key in busy_pk:
                            continue
                        loads, gmax = get_person_normal_loads(m_inp, m_res, pr)
                        hr = gmax - loads.get(d, 0)
                        free_names.append(pr.name)
                        if hr > 0:
                            elig_cnt += 1
                            chips.append(f'<div style="font-size:0.68rem;background:#DCFCE7;color:#166534;padding:1px 4px;border-radius:4px;margin:1px 0;text-align:left;"><b>{html.escape(pr.name)}</b> (+{hr})</div>')
                        else:
                            chips.append(f'<div style="font-size:0.68rem;background:#F1F5F9;color:#64748B;padding:1px 4px;border-radius:4px;margin:1px 0;text-align:left;">{html.escape(pr.name)} (MAX)</div>')
                    hdr_cnt = f'<div style="font-size:0.69rem;font-weight:700;color:#1E293B;margin-bottom:3px;">{len(chips)} FREE · <span style="color:#166534;">{elig_cnt} OK</span></div>'
                    parts.append(f'<td style="vertical-align:top;padding:0.32rem;">{hdr_cnt}{"".join(chips) if chips else "<span style=\'color:#94A3B8;font-size:0.72rem;\'>All busy</span>"}</td>')
                    free_csv_rows.append({"Day": d, "Period": p.label, "Time": p.time_range, "Free Count": len(free_names), "Below Daily Max": elig_cnt, "Free Teachers": ", ".join(free_names)})
                parts.append("</tr>")
            parts.append("</tbody></table></div>")
            st.markdown("".join(parts), unsafe_allow_html=True)
            st.caption("Green pill **`(+N)`** = Free & below General Daily Max (ready for substitution). Gray pill **`(MAX)`** = Free, already at General Daily Max.")
            st.download_button("📄 Download Free-Teacher Matrix (.csv)", pd.DataFrame(free_csv_rows).to_csv(index=False).encode("utf-8"), "free_teacher_matrix.csv", "text/csv")

        with sub_lab:
            # Auto-detect Labs, Activity/Games, and Library rooms from assignments
            room_candidates = sorted(
                {
                    a.subject
                    for a in m_res.assignments
                    if a.subject_category in ("Lab", "Activity/Games")
                    or any(k in a.subject.lower() for k in ("lab", "library", "computer", "pet", "music", "art", "pe"))
                }
            )
            selected_rooms = st.multiselect(
                "Select Labs / Special Rooms / Venues to Track",
                options=sorted({a.subject for a in m_res.assignments}),
                default=room_candidates,
                key="mgmt_room_pick",
            )
            if not selected_rooms:
                st.info("Select at least one Lab or Special Venue above.")
            else:
                lab_day = st.selectbox("Select Day", ["All Days"] + m_inp.days, key="lab_day_pick")
                l_days = m_inp.days if lab_day == "All Days" else [lab_day]
                clash_total = 0
                lab_csv_rows = []
                for room in selected_rooms:
                    parts = ['<div class="tt-wrap"><table class="tt-grid"><thead><tr><th>Day</th>']
                    for p in m_inp.periods:
                        cls_h = ' class="recess-hdr"' if p.is_recess else ""
                        parts.append(f'<th{cls_h}>{html.escape(p.label)}<span class="hdr-time">{html.escape(p.time_range)}</span></th>')
                    parts.append("</tr></thead><tbody>")
                    room_clashes = 0
                    for d in l_days:
                        parts.append(f'<tr><td class="day-col">{html.escape(d)}</td>')
                        for p in m_inp.periods:
                            if p.is_recess:
                                parts.append('<td class="recess-cell">RECESS</td>')
                                continue
                            hits = [a for a in m_res.assignments if a.day == d and a.period_index == p.index and a.subject == room]
                            if not hits:
                                parts.append('<td class="free-cell">FREE</td>')
                            elif len(hits) == 1 or all(h.is_combined for h in hits):
                                a = hits[0]
                                c_lbl = "+".join(dict.fromkeys(h.class_name for h in hits))
                                parts.append(f'<td><div class="cell-card" style="background:#F5F3FF;border-left-color:#8B5CF6;color:#4C1D95;"><div class="cell-main">{html.escape(c_lbl)}</div><div class="cell-sub">{html.escape(a.teacher_name)}</div></div></td>')
                                lab_csv_rows.append({"Venue": room, "Day": d, "Period": p.label, "Classes": c_lbl, "Teacher": a.teacher_name, "Clash": "No"})
                            else:
                                room_clashes += 1
                                clash_total += 1
                                c_lbl = ", ".join(f"{h.class_name} ({h.teacher_name})" for h in hits)
                                parts.append(f'<td><div class="cell-card" style="background:#FEE2E2;border-left-color:#DC2626;color:#991B1B;"><div class="cell-main">⚠️ CLASH ({len(hits)})</div><div class="cell-sub">{html.escape(c_lbl)}</div></div></td>')
                                lab_csv_rows.append({"Venue": room, "Day": d, "Period": p.label, "Classes": c_lbl, "Teacher": "MULTIPLE", "Clash": "YES"})
                        parts.append("</tr>")
                    parts.append("</tbody></table></div>")
                    status_tag = f" — <span style='color:#FCA5A5;'>⚠️ {room_clashes} clash(es)</span>" if room_clashes else " — <span style='color:#86EFAC;'>No clashes</span>"
                    st.markdown(f"#### 🔬 {html.escape(room)}{status_tag}", unsafe_allow_html=True)
                    st.markdown("".join(parts), unsafe_allow_html=True)
                if clash_total == 0:
                    st.success("All selected Labs / Special Venues are 100% clash-free!")
                if lab_csv_rows:
                    st.download_button("📄 Download Lab Occupancy CSV", pd.DataFrame(lab_csv_rows).to_csv(index=False).encode("utf-8"), "lab_occupancy.csv", "text/csv")

    # ---------- SUB-TAB 4 (#7): WHATSAPP/EMAIL MESSAGES & DISPLAY BOARD ----------
    with tab_msg:
        st.markdown("### 📢 WhatsApp / Email Notices & Staffroom Display Board")
        sub_wa, sub_board = st.tabs(["📲 WhatsApp & Email Messages", "📺 Staffroom Display Board"])

        with sub_wa:
            if not latest_slip_rows:
                st.info("Go to **Tab 1 (`Leave Substitution`)** and select absent teacher(s) first to generate personalized WhatsApp & Email notices automatically!")
            else:
                assigned_rows = [r for r in latest_slip_rows if r["Substitute Teacher"] != "UNASSIGNED"]
                st.markdown(f"#### Full Staffroom Group Summary ({latest_date_str} · {latest_sel_day})")
                summary_lines = [
                    f"📚 *{school_name} — Substitution Plan*",
                    f"📅 Date: {latest_date_str} ({latest_sel_day})",
                    f"🚫 Absent: {', '.join(latest_absent_names)}",
                    "",
                ]
                for r in latest_slip_rows:
                    summary_lines.append(
                        f"• {r['Period']} ({r['Time']}) | Class {r['Class']} ({r['Subject']}) → *{r['Substitute Teacher']}*"
                    )
                full_msg = "\n".join(summary_lines)
                st.code(full_msg, language=None)
                wa_group_url = "https://wa.me/?text=" + urllib.parse.quote(full_msg)
                mail_group_url = "mailto:?subject=" + urllib.parse.quote(f"Substitution Plan - {latest_date_str}") + "&body=" + urllib.parse.quote(full_msg)
                st.markdown(f"[💬 Share on WhatsApp]({wa_group_url}) &nbsp;&nbsp;|&nbsp;&nbsp; [✉️ Open in Email Client]({mail_group_url})")

                st.markdown("---")
                st.markdown("#### Individual Messages per Substitute Teacher")
                by_sub: Dict[str, List[dict]] = {}
                for r in assigned_rows:
                    by_sub.setdefault(r["Substitute Teacher"], []).append(r)
                for sub_name, s_rows in sorted(by_sub.items()):
                    pr = p_by_name.get(sub_name)
                    loads, gmax = get_person_normal_loads(m_inp, m_res, pr) if pr else ({}, 0)
                    reg = loads.get(latest_sel_day, 0)
                    lines = [
                        f"Hi {sub_name},",
                        f"Substitution request for {latest_date_str} ({latest_sel_day}):",
                    ]
                    for r in s_rows:
                        lines.append(f"• {r['Period']} ({r['Time']}) · Class {r['Class']} · {r['Subject']} (for {r['Absent Teacher']})")
                    lines.append(f"Load today: {reg + len(s_rows)} / {gmax} (within normal daily max). Thank you!")
                    indiv_msg = "\n".join(lines)
                    with st.expander(f"✉️ {sub_name} ({len(s_rows)} period{'s' if len(s_rows)!=1 else ''})", expanded=True):
                        st.code(indiv_msg, language=None)
                        wa_u = "https://wa.me/?text=" + urllib.parse.quote(indiv_msg)
                        ml_u = "mailto:?subject=" + urllib.parse.quote(f"Substitution Duty - {latest_date_str}") + "&body=" + urllib.parse.quote(indiv_msg)
                        st.markdown(f"[💬 Send via WhatsApp]({wa_u}) &nbsp;&nbsp;|&nbsp;&nbsp; [✉️ Send via Email]({ml_u})")

        with sub_board:
            st.caption("Designed for fullscreen display on a **staffroom TV / monitor** (press `F11` in your browser).")
            board_cards = []
            if latest_slip_rows:
                for r in latest_slip_rows:
                    ok_col = "#10B981" if r["Substitute Teacher"] != "UNASSIGNED" else "#EF4444"
                    board_cards.append(
                        f'<div style="background:rgba(30,41,59,0.92);border-left:6px solid {ok_col};border-radius:14px;padding:1rem 1.2rem;color:#F8FAFC;">'
                        f'<div style="font-size:0.82rem;color:#94A3B8;font-weight:700;">{html.escape(r["Period"])} · {html.escape(r["Time"])}</div>'
                        f'<div style="font-size:1.35rem;font-weight:800;margin:0.15rem 0;">Class {html.escape(r["Class"])} — {html.escape(r["Subject"])}</div>'
                        f'<div style="font-size:0.92rem;color:#CBD5E1;">Absent: <b>{html.escape(r["Absent Teacher"])}</b></div>'
                        f'<div style="font-size:1.05rem;color:{ok_col};font-weight:700;margin-top:0.25rem;">→ Cover: {html.escape(r["Substitute Teacher"])}</div>'
                        f'</div>'
                    )
                grid_html = f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:1rem;margin:1rem 0;">{"".join(board_cards)}</div>'
            else:
                grid_html = '<div style="background:rgba(16,185,129,0.18);border:2px solid #10B981;border-radius:16px;padding:1.8rem;text-align:center;color:#ECFDF5;font-size:1.35rem;font-weight:700;margin:1rem 0;">✅ Full Faculty Present — No Substitutions Scheduled</div>'

            # Quick free-teachers strip for the selected day
            strip_cells = []
            for p in m_inp.periods:
                if p.is_recess:
                    strip_cells.append(f'<div style="background:#334155;border-radius:10px;padding:0.6rem;text-align:center;color:#CBD5E1;font-weight:700;">RECESS<br/><span style="font-size:0.7rem;font-weight:400;">{html.escape(p.time_range)}</span></div>')
                else:
                    busy_pk = {a.person_key for a in m_res.assignments if a.day == latest_sel_day and a.period_index == p.index}
                    free_n = sum(1 for pr in profiles if pr.person_key not in busy_pk)
                    strip_cells.append(f'<div style="background:rgba(56,189,248,0.16);border:1px solid #38BDF8;border-radius:10px;padding:0.6rem;text-align:center;color:#E0F2FE;"><b>{html.escape(p.label)}</b><br/><span style="font-size:1.15rem;font-weight:800;">{free_n}</span> <span style="font-size:0.7rem;">free</span></div>')

            board_html = (
                f'<div style="background:linear-gradient(135deg,#0F172A,#1E1B4B);border:2px solid rgba(129,140,248,0.5);border-radius:20px;padding:1.6rem 1.8rem;box-shadow:0 18px 46px rgba(0,0,0,0.45);">'
                f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.6rem;border-bottom:1px solid rgba(148,163,184,0.3);padding-bottom:0.8rem;">'
                f'<div><div style="font-size:1.65rem;font-weight:800;color:#FFFFFF;">🏫 {html.escape(school_name)}</div>'
                f'<div style="font-size:0.9rem;color:#A5B4FC;">Staffroom Digital Notice Board</div></div>'
                f'<div style="background:rgba(99,102,241,0.3);color:#FFFFFF;padding:0.4rem 0.9rem;border-radius:999px;font-weight:700;">📅 {html.escape(latest_date_str)} · {html.escape(latest_sel_day)}</div>'
                f'</div>'
                f'{grid_html}'
                f'<div style="font-size:0.82rem;color:#94A3B8;font-weight:700;margin:0.8rem 0 0.45rem 0;text-transform:uppercase;letter-spacing:0.06em;">Free Faculty Availability ({html.escape(latest_sel_day)})</div>'
                f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(88px,1fr));gap:0.5rem;">{"".join(strip_cells)}</div>'
                f'</div>'
            )
            st.markdown(board_html, unsafe_allow_html=True)

    # ---------- SUB-TAB 2: CLASS TIMETABLES ----------
    with tab_m_cls:
        st.markdown(render_legend_fn(), unsafe_allow_html=True)
        chosen_c = st.selectbox("Select Class", ["View All Classes"] + m_inp.classes, index=1 if m_inp.classes else 0, key="mgmt_cls_pick")
        for cls in (m_inp.classes if chosen_c == "View All Classes" else [chosen_c]):
            st.markdown(f"#### Class **{html.escape(cls)}**")
            st.markdown(render_class_grid_fn(m_inp, m_res, cls, "Day × Period"), unsafe_allow_html=True)

    # ---------- SUB-TAB 3: TEACHER TIMETABLES ----------
    with tab_m_tch:
        st.markdown(render_legend_fn(), unsafe_allow_html=True)
        chosen_p = st.selectbox("Select Teacher", ["View All Teachers"] + [pr.name for pr in profiles], key="mgmt_tch_pick")
        for pr in (profiles if chosen_p == "View All Teachers" else [p_by_name[chosen_p]]):
            _, gmax = get_person_normal_loads(m_inp, m_res, pr)
            st.markdown(f"#### {html.escape(pr.name)} <span style='font-size:0.86rem;color:#64748B;'>· {', '.join(pr.subjects)} · General Daily Max: <b>{gmax}</b></span>", unsafe_allow_html=True)
            st.markdown(render_person_grid_fn(m_inp, m_res, pr), unsafe_allow_html=True)
