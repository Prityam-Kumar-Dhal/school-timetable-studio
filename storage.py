"""Encrypted single-file timetable storage, printable PDF generator, and Substitution Engine."""

from __future__ import annotations

import base64
import dataclasses
import datetime
import io
import json
import os
from typing import Dict, List, Optional, Tuple

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from solver import (
    Assignment,
    CombinedBlock,
    CombinedTrack,
    DiagnosticIssue,
    PeriodSlot,
    PersonProfile,
    SolverWeights,
    SplitSubjectRule,
    SubjectRotationEntry,
    Teacher,
    TimeWindowRule,
    TimetableInput,
    TimetableResult,
    Violation,
    format_daily_split,
    get_teaching_periods,
    group_teachers_by_person,
    person_key_for,
)

FORMAT_VERSION = "1.0"
PBKDF2_ITERATIONS = 200_000


# ---------------------------------------------------------------------------
# Password-Based Authenticated Encryption (.ttenc single-file archive)
# ---------------------------------------------------------------------------

def _derive_fernet_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))


def _serialize_bundle(
    inp: TimetableInput,
    res: TimetableResult,
    school_name: str = "School Timetable",
    substitution_log: Optional[List[dict]] = None,
) -> dict:
    """Convert TimetableInput + TimetableResult + substitution history into JSON dict."""
    return {
        "school_name": school_name,
        "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "input": dataclasses.asdict(inp),
        "result": dataclasses.asdict(res),
        "substitution_log": list(substitution_log or []),
    }


def _deserialize_bundle(data: dict) -> Tuple[TimetableInput, TimetableResult, dict]:
    """Reconstruct strongly typed TimetableInput + TimetableResult from JSON dict."""
    raw_inp = data["input"]
    raw_res = data["result"]

    periods = [PeriodSlot(**p) for p in raw_inp.get("periods", [])]
    teachers = [Teacher(**t) for t in raw_inp.get("teachers", [])]
    combined_blocks = [
        CombinedBlock(
            id=b["id"],
            name=b["name"],
            classes=list(b.get("classes", [])),
            tracks=[CombinedTrack(**tr) for tr in b.get("tracks", [])],
            slot_mode=b.get("slot_mode", "Fixed"),
            fixed_slots=[(str(d), int(pi)) for d, pi in b.get("fixed_slots", [])],
            weekly_periods=int(b.get("weekly_periods", 1)),
            enabled=bool(b.get("enabled", True)),
        )
        for b in raw_inp.get("combined_blocks", [])
    ]
    rotation_rules = [
        SplitSubjectRule(
            id=r["id"],
            subject_name=r["subject_name"],
            subject_category=r.get("subject_category", "Standard"),
            classes=list(r.get("classes", [])),
            entries=[SubjectRotationEntry(**e) for e in r.get("entries", [])],
            enabled=bool(r.get("enabled", True)),
        )
        for r in raw_inp.get("rotation_rules", [])
    ]
    time_rules = TimeWindowRule(**raw_inp.get("time_rules", {}))
    weights = SolverWeights(**raw_inp.get("weights", {}))
    inp = TimetableInput(
        days=list(raw_inp.get("days", [])),
        periods=periods,
        classes=list(raw_inp.get("classes", [])),
        teachers=teachers,
        combined_blocks=combined_blocks,
        rotation_rules=rotation_rules,
        time_rules=time_rules,
        weights=weights,
        timeout_seconds=float(raw_inp.get("timeout_seconds", 15.0)),
        max_consecutive_teacher_periods=int(raw_inp.get("max_consecutive_teacher_periods", 3)),
        random_seed=int(raw_inp.get("random_seed", 42)),
    )

    assignments = [Assignment(**a) for a in raw_res.get("assignments", [])]
    diagnostics = [DiagnosticIssue(**d) for d in raw_res.get("diagnostics", [])]
    violations = [Violation(**v) for v in raw_res.get("violations", [])]
    res = TimetableResult(
        status=raw_res.get("status", "UNKNOWN"),
        solve_time=float(raw_res.get("solve_time", 0.0)),
        objective_value=raw_res.get("objective_value"),
        best_bound=raw_res.get("best_bound"),
        assignments=assignments,
        diagnostics=diagnostics,
        violations=violations,
        violation_counts=dict(raw_res.get("violation_counts", {})),
        teacher_daily_loads=dict(raw_res.get("teacher_daily_loads", {})),
        person_daily_loads=dict(raw_res.get("person_daily_loads", {})),
        person_target_splits=dict(raw_res.get("person_target_splits", {})),
        person_effective_caps=dict(raw_res.get("person_effective_caps", {})),
        class_daily_loads=dict(raw_res.get("class_daily_loads", {})),
        unfilled_class_slots=dict(raw_res.get("unfilled_class_slots", {})),
        infeasibility_reasons=list(raw_res.get("infeasibility_reasons", [])),
    )

    meta = {
        "school_name": data.get("school_name", "School Timetable"),
        "saved_at": data.get("saved_at", ""),
        "substitution_log": list(data.get("substitution_log", [])),
    }
    return inp, res, meta


def encrypt_timetable_bundle(
    inp: TimetableInput,
    res: TimetableResult,
    password: str,
    school_name: str = "School Timetable",
    substitution_log: Optional[List[dict]] = None,
) -> bytes:
    """Encrypt the entire timetable (+ optional substitution log) into `.ttenc` bytes."""
    if not password or not password.strip():
        raise ValueError("Please enter a password to encrypt the timetable file.")
    salt = os.urandom(16)
    key = _derive_fernet_key(password.strip(), salt)
    f = Fernet(key)
    plaintext = json.dumps(
        _serialize_bundle(
            inp, res, school_name=school_name, substitution_log=substitution_log
        ),
        ensure_ascii=False,
    ).encode("utf-8")
    token = f.encrypt(plaintext)
    envelope = {
        "app": "school-timetable-generator",
        "version": FORMAT_VERSION,
        "salt": base64.b64encode(salt).decode("ascii"),
        "token": token.decode("ascii"),
    }
    return json.dumps(envelope, indent=2).encode("utf-8")


def decrypt_timetable_bundle(
    raw_bytes: bytes, password: str
) -> Tuple[TimetableInput, TimetableResult, dict]:
    """Decrypt and validate a `.ttenc` file. Raises ValueError on bad password or file."""
    if not password or not password.strip():
        raise ValueError("Please enter the file password to unlock this timetable.")
    try:
        envelope = json.loads(raw_bytes.decode("utf-8"))
        if envelope.get("app") != "school-timetable-generator":
            raise ValueError("This file is not a valid encrypted timetable (.ttenc) file.")
        salt = base64.b64decode(envelope["salt"])
        token = envelope["token"].encode("ascii")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Corrupted or invalid `.ttenc` file format.") from exc

    try:
        key = _derive_fernet_key(password.strip(), salt)
        plaintext = Fernet(key).decrypt(token)
        payload = json.loads(plaintext.decode("utf-8"))
        return _deserialize_bundle(payload)
    except InvalidToken as exc:
        raise ValueError("Incorrect password or file was modified.") from exc
    except Exception as exc:
        raise ValueError(f"Could not read encrypted timetable contents: {exc}") from exc


# ---------------------------------------------------------------------------
# Smart Substitution Finder (Absent Teacher Leave Coverage!)
# ---------------------------------------------------------------------------

def get_person_normal_loads(
    inp: TimetableInput,
    res: TimetableResult,
    profile: PersonProfile,
) -> Tuple[Dict[str, int], int]:
    """Return ({day: regular_count}, general_daily_max) for a physical teacher.

    Example: Rajendra Dhal [5, 5, 5, 5, 4, 4] -> general_daily_max = 5.
    Anita Sharma [4, 5, 5, 4, 5, 5] -> general_daily_max = 5.
    """
    loads = {
        d: int(res.person_daily_loads.get(profile.person_key, {}).get(d, 0))
        for d in inp.days
    }
    general_max = max(loads.values(), default=0)
    return loads, general_max


def get_absent_slots_for_day(
    inp: TimetableInput,
    res: TimetableResult,
    day: str,
    absent_person_keys: List[str],
) -> List[dict]:
    """Return every teaching slot needing substitution on `day` for the absent teacher(s)."""
    absent_set = {person_key_for(k) for k in absent_person_keys}
    p_order = {p.index: p for p in inp.periods}
    grouped: Dict[Tuple[int, str, str], dict] = {}

    for a in res.assignments:
        if a.day != day or a.person_key not in absent_set:
            continue
        # Deduplicate multi-section combined block for the same absent teacher into 1 entry
        cls_display = (
            "+".join(dict.fromkeys(a.combined_classes or [a.class_name]))
            if a.is_combined
            else a.class_name
        )
        key = (a.period_index, a.person_key, cls_display)
        if key not in grouped:
            p_obj = p_order.get(a.period_index)
            grouped[key] = {
                "slot_key": f"{day}|P{a.period_index}|{a.person_key}|{cls_display}",
                "day": day,
                "period_index": a.period_index,
                "period_label": p_obj.label if p_obj else a.period_label,
                "time_range": p_obj.time_range if p_obj else a.time_range,
                "class_name": cls_display,
                "subject": a.subject,
                "absent_teacher": a.teacher_name,
                "absent_person_key": a.person_key,
                "is_combined": a.is_combined,
                "is_rotation": a.is_rotation,
                "rotation_sub_label": a.rotation_sub_label or "",
            }

    out = list(grouped.values())
    out.sort(key=lambda s: (s["period_index"], s["class_name"], s["absent_teacher"]))
    return out


def compute_substitution_history_counts(substitution_log: List[dict]) -> Dict[str, int]:
    """Count total historical substitutions per normalized `person_key`."""
    counts: Dict[str, int] = {}
    for entry in substitution_log or []:
        name = entry.get("substitute_teacher") or ""
        pk = entry.get("substitute_person_key") or person_key_for(name)
        if pk and pk != "unassigned":
            counts[pk] = counts.get(pk, 0) + 1
    return counts


def find_substitute_candidates(
    inp: TimetableInput,
    res: TimetableResult,
    day: str,
    period_index: int,
    absent_person_keys: List[str],
    already_assigned_subs: Optional[Dict[str, str]] = None,
    history_counts: Optional[Dict[str, int]] = None,
) -> Tuple[List[dict], List[dict]]:
    """Rank eligible & blocked teachers for covering `(day, period_index)`.

    Core rule (subject-independent):
    1. Teacher must NOT be absent that day, must have NO regular class at
       `(day, period_index)`, and must NOT already be covering another absent
       teacher at `(day, period_index)`.
    2. STRICT GENERAL DAILY MAX GUARD:
       `regular_load_today + subs_already_today < general_daily_max`
       where `general_daily_max = max(regular_load(d) for all working days d)`.
    3. When `history_counts` is supplied, rotates substitutions fairly across
       teachers with fewer historical coverages first!
    """
    absent_set = {person_key_for(k) for k in absent_person_keys}
    already_assigned_subs = already_assigned_subs or {}
    history_counts = history_counts or {}

    # Build busy set for (day, period_index)
    busy_at_slot = {
        a.person_key
        for a in res.assignments
        if a.day == day and a.period_index == period_index
    }
    subs_today_count: Dict[str, int] = {}
    subs_busy_at_slot = set()
    for skey, sub_name in already_assigned_subs.items():
        if not sub_name:
            continue
        spk = person_key_for(sub_name)
        parts = skey.split("|")
        if len(parts) >= 2 and parts[0] == day:
            subs_today_count[spk] = subs_today_count.get(spk, 0) + 1
            if parts[1] == f"P{period_index}":
                subs_busy_at_slot.add(spk)

    eligible: List[dict] = []
    blocked_free: List[dict] = []

    for pr in group_teachers_by_person(inp.teachers):
        pk = pr.person_key
        if pk in absent_set:
            continue
        if pk in busy_at_slot or pk in subs_busy_at_slot:
            continue  # Has a class right now — not even free

        day_loads, general_max = get_person_normal_loads(inp, res, pr)
        reg_today = day_loads.get(day, 0)
        sub_today = subs_today_count.get(pk, 0)
        current_today = reg_today + sub_today
        headroom = general_max - current_today
        weekly_total = sum(day_loads.values())

        info = {
            "teacher_name": pr.name,
            "person_key": pk,
            "subjects": ", ".join(pr.subjects),
            "regular_today": reg_today,
            "subs_today": sub_today,
            "current_today": current_today,
            "general_daily_max": general_max,
            "headroom": headroom,
            "weekly_total": weekly_total,
            "history_count": int(history_counts.get(pk, 0)),
            "after_taking": current_today + 1,
        }

        if headroom > 0:
            hist_note = f" · Past subs: {info['history_count']}" if history_counts else ""
            info["reason"] = (
                f"FREE · Load {current_today}/{general_max} today "
                f"(headroom +{headroom}; taking gives {current_today + 1}/{general_max}){hist_note}"
            )
            eligible.append(info)
        else:
            info["reason"] = (
                f"FREE, but already at general daily max ({current_today}/{general_max})"
            )
            blocked_free.append(info)

    # Fair ranking: most headroom -> fewest historical subs -> lowest load today -> fewest subs today -> lowest weekly total
    eligible.sort(
        key=lambda c: (
            -c["headroom"],
            c["history_count"],
            c["current_today"],
            c["subs_today"],
            c["weekly_total"],
            c["teacher_name"],
        )
    )
    blocked_free.sort(
        key=lambda c: (c["current_today"], c["history_count"], c["weekly_total"], c["teacher_name"])
    )
    return eligible, blocked_free


def auto_assign_substitutions(
    inp: TimetableInput,
    res: TimetableResult,
    day: str,
    absent_person_keys: List[str],
    history_counts: Optional[Dict[str, int]] = None,
) -> Dict[str, Optional[str]]:
    """Greedily pick the fairest eligible substitute for every absent slot on `day`."""
    slots = get_absent_slots_for_day(inp, res, day, absent_person_keys)
    assignments: Dict[str, Optional[str]] = {}
    for slot in slots:
        eligible, _ = find_substitute_candidates(
            inp,
            res,
            day,
            slot["period_index"],
            absent_person_keys,
            assignments,
            history_counts=history_counts,
        )
        assignments[slot["slot_key"]] = eligible[0]["teacher_name"] if eligible else None
    return assignments


# ---------------------------------------------------------------------------
# Printable Landscape PDF Generators (ReportLab)
# ---------------------------------------------------------------------------

def _pdf_colors():
    from reportlab.lib import colors

    return {
        "Heavy": colors.HexColor("#EEF2FF"),
        "Standard": colors.HexColor("#F0FDFA"),
        "Language": colors.HexColor("#FFFBEB"),
        "Lab": colors.HexColor("#F5F3FF"),
        "Activity/Games": colors.HexColor("#ECFDF5"),
        "Combined": colors.HexColor("#FFE4E6"),
        "Rotation": colors.HexColor("#E0F2FE"),
        "RECESS": colors.HexColor("#E2E8F0"),
        "FREE": colors.HexColor("#FAFAFA"),
        "Header": colors.HexColor("#1E293B"),
        "SubHeader": colors.HexColor("#334155"),
        "RecessHdr": colors.HexColor("#64748B"),
        "Border": colors.HexColor("#CBD5E1"),
        "DayBg": colors.HexColor("#F1F5F9"),
        "OkBg": colors.HexColor("#DCFCE7"),
        "OkTxt": colors.HexColor("#166534"),
    }


def build_timetable_pdf_bytes(
    inp: TimetableInput,
    res: TimetableResult,
    school_name: str = "School Timetable",
) -> bytes:
    """Generate a colorful, print-ready landscape A4 PDF with all Class & Teacher sheets."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    pal = _pdf_colors()
    buf = io.BytesIO()
    page_w, page_h = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=school_name,
    )

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TTTitle", parent=styles["Title"], fontSize=16, textColor=pal["Header"], spaceAfter=2, alignment=0)
    sub_st = ParagraphStyle("TTSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#475569"), spaceAfter=8)
    hdr_st = ParagraphStyle("TTHdr", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=colors.white, alignment=1)
    cell_st = ParagraphStyle("TTCell", parent=styles["Normal"], fontSize=6.8, leading=8.5, textColor=colors.HexColor("#0F172A"), alignment=1)
    cell_bold_st = ParagraphStyle("TTCellB", parent=cell_st, fontName="Helvetica-Bold")

    story = []
    usable_w = page_w - 24 * mm

    # --- Class Pages ---
    for ci, cls in enumerate(inp.classes):
        if ci > 0:
            story.append(PageBreak())
        story.append(Paragraph(f"{school_name} — Class {cls}", title_st))
        story.append(Paragraph(f"Status: {res.status}  |  Generated: {datetime.datetime.now().strftime('%d %b %Y, %I:%M %p')}  |  CP-SAT Optimizer", sub_st))

        slot_map: Dict[Tuple[str, int], List[Assignment]] = {}
        for a in res.assignments:
            if a.class_name == cls:
                slot_map.setdefault((a.day, a.period_index), []).append(a)

        header_row = [Paragraph("<b>Day</b>", hdr_st)]
        for p in inp.periods:
            header_row.append(Paragraph(f"<b>{p.label}</b><br/>{p.time_range}", hdr_st))

        table_data = [header_row]
        ts_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), pal["Header"]),
            ("GRID", (0, 0), (-1, -1), 0.5, pal["Border"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]
        for pi, p in enumerate(inp.periods, start=1):
            if p.is_recess:
                ts_cmds.append(("BACKGROUND", (pi, 0), (pi, 0), pal["RecessHdr"]))

        for ri, d in enumerate(inp.days, start=1):
            row = [Paragraph(f"<b>{d}</b>", cell_bold_st)]
            ts_cmds.append(("BACKGROUND", (0, ri), (0, ri), pal["DayBg"]))
            for pi, p in enumerate(inp.periods, start=1):
                if p.is_recess:
                    row.append(Paragraph("<i>RECESS</i>", cell_st))
                    ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["RECESS"]))
                else:
                    items = slot_map.get((d, p.index), [])
                    if not items:
                        row.append(Paragraph("FREE", cell_st))
                        ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["FREE"]))
                    elif len(items) == 1 and not items[0].is_combined:
                        a = items[0]
                        if a.is_rotation:
                            lbl = a.rotation_sub_label or "ROT"
                            row.append(Paragraph(f"<b>{a.subject}</b><br/>[{lbl}]<br/>{a.teacher_name}", cell_st))
                            ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["Rotation"]))
                        else:
                            row.append(Paragraph(f"<b>{a.subject}</b><br/>{a.teacher_name}", cell_st))
                            ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal.get(a.subject_category, pal["Standard"])))
                    else:
                        subjs = " / ".join(dict.fromkeys(a.subject for a in items))
                        ts = " / ".join(dict.fromkeys(a.teacher_name for a in items))
                        shared = "+".join(items[0].combined_classes or [cls])
                        row.append(Paragraph(f"<b>{subjs}</b><br/>[{shared}]<br/>{ts}", cell_st))
                        ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["Combined"]))
            table_data.append(row)

        day_col_w = 16 * mm
        other_w = (usable_w - day_col_w) / max(1, len(inp.periods))
        tbl = Table(table_data, colWidths=[day_col_w] + [other_w] * len(inp.periods), repeatRows=1)
        tbl.setStyle(TableStyle(ts_cmds))
        story.append(tbl)

    # --- Teacher Pages ---
    profiles = group_teachers_by_person(inp.teachers)
    slots_per_day = len(get_teaching_periods(inp.periods))
    for pr in profiles:
        story.append(PageBreak())
        split = res.person_target_splits.get(pr.person_key, [])
        tot_w = sum(res.person_daily_loads.get(pr.person_key, {}).values())
        story.append(Paragraph(f"{pr.name} ({pr.designation}) — Teacher Timetable", title_st))
        story.append(Paragraph(f"Subject(s): {', '.join(pr.subjects)}  |  Weekly Load: {tot_w} periods  |  Auto Split: {format_daily_split(split)}", sub_st))

        slot_map = {}
        for a in res.assignments:
            if a.person_key == pr.person_key:
                slot_map.setdefault((a.day, a.period_index), []).append(a)

        header_row = [Paragraph("<b>Day</b>", hdr_st)] + [Paragraph(f"<b>{p.label}</b><br/>{p.time_range}", hdr_st) for p in inp.periods] + [Paragraph("<b>Load</b>", hdr_st)]
        table_data = [header_row]
        ts_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), pal["Header"]),
            ("GRID", (0, 0), (-1, -1), 0.5, pal["Border"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        for pi, p in enumerate(inp.periods, start=1):
            if p.is_recess:
                ts_cmds.append(("BACKGROUND", (pi, 0), (pi, 0), pal["RecessHdr"]))
        load_col = 1 + len(inp.periods)
        for ri, d in enumerate(inp.days, start=1):
            row = [Paragraph(f"<b>{d}</b>", cell_bold_st)]
            ts_cmds.append(("BACKGROUND", (0, ri), (0, ri), pal["DayBg"]))
            for pi, p in enumerate(inp.periods, start=1):
                if p.is_recess:
                    row.append(Paragraph("<i>RECESS</i>", cell_st))
                    ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["RECESS"]))
                else:
                    items = slot_map.get((d, p.index), [])
                    if not items:
                        row.append(Paragraph("—", cell_st))
                    elif items[0].is_combined:
                        a = items[0]
                        cls_l = "+".join(dict.fromkeys(a.combined_classes or [x.class_name for x in items]))
                        row.append(Paragraph(f"<b>{cls_l}</b><br/>[Combined]<br/>{a.subject}", cell_st))
                        ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["Combined"]))
                    elif items[0].is_rotation:
                        a = items[0]
                        row.append(Paragraph(f"<b>{a.class_name}</b><br/>{a.subject}<br/>[{a.rotation_sub_label or 'ROT'}]", cell_st))
                        ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal["Rotation"]))
                    else:
                        a = items[0]
                        row.append(Paragraph(f"<b>{a.class_name}</b><br/>{a.subject}", cell_st))
                        ts_cmds.append(("BACKGROUND", (pi, ri), (pi, ri), pal.get(a.subject_category, pal["Standard"])))
            ld = res.person_daily_loads.get(pr.person_key, {}).get(d, 0)
            cap = res.person_effective_caps.get(pr.person_key, {}).get(d, slots_per_day)
            row.append(Paragraph(f"<b>{ld} / {cap}</b>", cell_st))
            ts_cmds.append(("BACKGROUND", (load_col, ri), (load_col, ri), pal["OkBg"]))
            table_data.append(row)

        day_col_w = 15 * mm
        load_w = 16 * mm
        other_w = (usable_w - day_col_w - load_w) / max(1, len(inp.periods))
        tbl = Table(table_data, colWidths=[day_col_w] + [other_w] * len(inp.periods) + [load_w], repeatRows=1)
        tbl.setStyle(TableStyle(ts_cmds))
        story.append(tbl)

    doc.build(story)
    return buf.getvalue()


def build_substitution_pdf_bytes(
    school_name: str,
    date_str: str,
    day: str,
    absent_teachers: List[str],
    rows: List[dict],
) -> bytes:
    """Generate a clean, printable Daily Substitution Slip PDF."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    pal = _pdf_colors()
    buf = io.BytesIO()
    page_w, _ = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(f"{school_name} — Daily Substitution Arrangement", ParagraphStyle("ST", parent=styles["Title"], fontSize=16, textColor=pal["Header"], alignment=0)),
        Paragraph(f"Date: <b>{date_str} ({day})</b>  |  Absent Teacher(s): <b>{', '.join(absent_teachers)}</b>", ParagraphStyle("SS", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#334155"), spaceAfter=10)),
    ]
    cell_st = ParagraphStyle("SC", parent=styles["Normal"], fontSize=8.5, leading=11)
    hdr_st = ParagraphStyle("SH", parent=cell_st, textColor=colors.white, fontName="Helvetica-Bold", alignment=1)
    headers = ["Period", "Time", "Class", "Subject", "Absent Teacher", "Substitute Teacher", "Load Check", "Signature"]
    data = [[Paragraph(h, hdr_st) for h in headers]]
    for r in rows:
        data.append([
            Paragraph(str(r.get("Period", "")), cell_st),
            Paragraph(str(r.get("Time", "")), cell_st),
            Paragraph(f"<b>{r.get('Class', '')}</b>", cell_st),
            Paragraph(str(r.get("Subject", "")), cell_st),
            Paragraph(str(r.get("Absent Teacher", "")), cell_st),
            Paragraph(f"<b>{r.get('Substitute Teacher', 'UNASSIGNED')}</b>", cell_st),
            Paragraph(str(r.get("Sub Load Check", "")), cell_st),
            Paragraph("", cell_st),
        ])
    usable_w = page_w - 28 * mm
    widths = [18 * mm, 28 * mm, 24 * mm, 34 * mm, 42 * mm, 48 * mm, 34 * mm, usable_w - 228 * mm]
    tbl = Table(data, colWidths=widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), pal["Header"]),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, pal["DayBg"]]),
        ("GRID", (0, 0), (-1, -1), 0.5, pal["Border"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 14 * mm))
    story.append(Paragraph("Principal / Vice-Principal Signature: _______________________________", styles["Normal"]))
    doc.build(story)
    return buf.getvalue()
