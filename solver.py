"""Google OR-Tools CP-SAT constraint satisfaction engine for School Timetables."""

from __future__ import annotations

import os
import pickle
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


ALL_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SUBJECT_CATEGORIES = ["Heavy", "Standard", "Language", "Lab", "Activity/Games"]


def person_key_for(name: str) -> str:
    """Canonical identity key so multiple subject rows for the same teacher merge cleanly."""
    return " ".join(str(name or "").strip().lower().split())


def compute_even_daily_targets(total_weekly: int, num_days: int) -> List[int]:
    """Distribute weekly classes evenly across days on an average basis.

    Example: 28 classes / 6 days -> [4, 4, 5, 5, 5, 5]
    (2 days with 4 classes, 4 days with 5 classes).
    """
    if num_days <= 0:
        return []
    total = max(0, int(total_weekly))
    lo, rem = divmod(total, num_days)
    return [lo] * (num_days - rem) + [lo + 1] * rem


def format_daily_split(dist: List[int]) -> str:
    """Format an even daily distribution compactly, e.g. '4+4+5+5+5+5'."""
    return "+".join(str(v) for v in dist) if dist else "0"


@dataclass
class PeriodSlot:
    index: int  # 1-based across all slots including recess
    label: str
    start_time: str
    end_time: str
    is_recess: bool = False

    @property
    def time_range(self) -> str:
        return f"{self.start_time}–{self.end_time}"


@dataclass
class Teacher:
    """One (Teacher, Subject) assignment row.

    Multiple rows sharing the same `name` (same `person_key`) represent the SAME
    physical teacher handling 2+ subjects (e.g., Physics Theory + Physics Lab).
    When `manual_cap_override` is False (default), the solver automatically
    computes balanced daily bounds `floor(W/D) .. ceil(W/D)` from the teacher's
    total weekly workload!
    """

    id: str
    name: str
    designation: str
    subject: str
    subject_category: str = "Standard"
    assigned_classes: List[str] = field(default_factory=list)
    max_per_day: Dict[str, int] = field(default_factory=dict)
    weekly_targets: Dict[str, int] = field(default_factory=dict)
    same_cap_all_days: bool = False
    fixed_daily_cap: int = 0
    manual_cap_override: bool = False  # False => auto average daily distribution!

    @property
    def person_key(self) -> str:
        return person_key_for(self.name)

    @property
    def total_target(self) -> int:
        return sum(
            max(0, int(self.weekly_targets.get(cls, 0)))
            for cls in self.assigned_classes
        )

    def effective_day_cap(self, day: str, teaching_periods_per_day: int) -> int:
        if not self.manual_cap_override:
            return teaching_periods_per_day
        raw = self.fixed_daily_cap if self.same_cap_all_days else self.max_per_day.get(day, 0)
        return min(max(0, int(raw)), teaching_periods_per_day)

    def total_capacity(self, days: List[str], teaching_periods_per_day: int) -> int:
        return sum(self.effective_day_cap(day, teaching_periods_per_day) for day in days)


@dataclass
class PersonProfile:
    """Aggregated physical teacher profile across 1 or more subject assignment rows."""

    person_key: str
    name: str
    designation: str
    subjects: List[str]
    teacher_ids: List[str]
    teacher_indices: List[int]
    primary_teacher: Teacher

    @property
    def uses_auto_balance(self) -> bool:
        return not any(t.manual_cap_override for t in [self.primary_teacher])

    def effective_day_cap(self, day: str, teaching_periods_per_day: int) -> int:
        return self.primary_teacher.effective_day_cap(day, teaching_periods_per_day)

    def total_capacity(self, days: List[str], teaching_periods_per_day: int) -> int:
        return sum(self.effective_day_cap(day, teaching_periods_per_day) for day in days)


def group_teachers_by_person(teachers: List[Teacher]) -> List[PersonProfile]:
    """Group (Teacher, Subject) rows by physical teacher (`person_key`)."""
    grouped: Dict[str, List[Tuple[int, Teacher]]] = {}
    for idx, t in enumerate(teachers):
        grouped.setdefault(t.person_key, []).append((idx, t))

    profiles: List[PersonProfile] = []
    for pkey, items in grouped.items():
        # Prefer any row with manual_cap_override=True as primary cap source
        primary_t = next((t for _, t in items if t.manual_cap_override), items[0][1])
        subjects = list(dict.fromkeys(t.subject for _, t in items))
        profiles.append(
            PersonProfile(
                person_key=pkey,
                name=primary_t.name,
                designation=primary_t.designation,
                subjects=subjects,
                teacher_ids=[t.id for _, t in items],
                teacher_indices=[i for i, _ in items],
                primary_teacher=primary_t,
            )
        )
    return profiles


@dataclass
class CombinedTrack:
    teacher_id: str
    teacher_name: str
    designation: str
    subject: str
    subject_category: str = "Standard"

    @property
    def person_key(self) -> str:
        return person_key_for(self.teacher_name)


@dataclass
class CombinedBlock:
    id: str
    name: str
    classes: List[str] = field(default_factory=list)
    tracks: List[CombinedTrack] = field(default_factory=list)
    slot_mode: str = "Fixed"  # "Fixed" or "Auto"
    fixed_slots: List[Tuple[str, int]] = field(default_factory=list)
    weekly_periods: int = 1
    enabled: bool = True

    def normalized_fixed_slots(self) -> List[Tuple[str, int]]:
        seen = set()
        out: List[Tuple[str, int]] = []
        for d, p_idx in self.fixed_slots:
            key = (str(d).strip(), int(p_idx))
            if key not in seen:
                seen.add(key)
                out.append(key)
        return out

    @property
    def period_count(self) -> int:
        if not self.enabled:
            return 0
        if self.slot_mode == "Fixed":
            return len(self.normalized_fixed_slots())
        return max(0, int(self.weekly_periods))


@dataclass
class SubjectRotationEntry:
    days: List[str] = field(default_factory=list)
    teacher_id: str = ""
    teacher_name: str = ""
    designation: str = ""
    sub_label: str = ""
    periods_per_day: int = 1

    @property
    def person_key(self) -> str:
        return person_key_for(self.teacher_name)


@dataclass
class SplitSubjectRule:
    id: str
    subject_name: str
    subject_category: str = "Standard"
    classes: List[str] = field(default_factory=list)
    entries: List[SubjectRotationEntry] = field(default_factory=list)
    enabled: bool = True

    def class_weekly_count(self, active_days: List[str]) -> int:
        if not self.enabled:
            return 0
        day_set = set(active_days)
        return sum(
            max(0, int(e.periods_per_day)) * len(set(e.days) & day_set)
            for e in self.entries
        )


@dataclass
class TimeWindowRule:
    avoid_first_period: List[str] = field(default_factory=lambda: ["Activity/Games"])
    avoid_last_period: List[str] = field(default_factory=lambda: ["Heavy"])
    avoid_peak_noon_periods: List[str] = field(
        default_factory=lambda: ["Activity/Games"]
    )
    peak_noon_period_indices: List[int] = field(default_factory=list)
    prefer_before_recess: List[str] = field(default_factory=lambda: ["Heavy"])
    prefer_after_recess: List[str] = field(default_factory=lambda: ["Lab"])
    same_period_categories: List[str] = field(
        default_factory=lambda: ["Heavy", "Standard", "Language"]
    )
    same_period_min_days: int = 3
    same_period_max_days: int = 5


@dataclass
class SolverWeights:
    consecutive_same_subject: int = 100
    avoid_last_period: int = 30
    avoid_first_period: int = 30
    avoid_peak_noon: int = 25
    prefer_before_recess: int = 40
    prefer_after_recess: int = 45
    same_period_consistency: int = 60
    daily_balance: int = 35
    teacher_fatigue: int = 5


@dataclass
class TimetableInput:
    days: List[str]
    periods: List[PeriodSlot]
    classes: List[str]
    teachers: List[Teacher]
    combined_blocks: List[CombinedBlock] = field(default_factory=list)
    rotation_rules: List[SplitSubjectRule] = field(default_factory=list)
    time_rules: TimeWindowRule = field(default_factory=TimeWindowRule)
    weights: SolverWeights = field(default_factory=SolverWeights)
    timeout_seconds: float = 15.0
    max_consecutive_teacher_periods: int = 3
    random_seed: int = 42


@dataclass
class Assignment:
    day: str
    period_index: int
    period_label: str
    time_range: str
    class_name: str
    teacher_id: str
    teacher_name: str
    designation: str
    subject: str
    subject_category: str
    is_combined: bool = False
    combined_block_id: Optional[str] = None
    combined_block_name: Optional[str] = None
    combined_classes: List[str] = field(default_factory=list)
    is_rotation: bool = False
    rotation_sub_label: Optional[str] = None

    @property
    def person_key(self) -> str:
        return person_key_for(self.teacher_name)


@dataclass
class Violation:
    category: str
    severity: str
    message: str
    penalty: int = 0


@dataclass
class DiagnosticIssue:
    level: str  # "ERROR", "WARNING", "INFO"
    title: str
    detail: str


@dataclass
class TimetableResult:
    status: str
    solve_time: float
    objective_value: Optional[float]
    best_bound: Optional[float]
    assignments: List[Assignment] = field(default_factory=list)
    diagnostics: List[DiagnosticIssue] = field(default_factory=list)
    violations: List[Violation] = field(default_factory=list)
    violation_counts: Dict[str, int] = field(default_factory=dict)
    teacher_daily_loads: Dict[str, Dict[str, int]] = field(default_factory=dict)
    person_daily_loads: Dict[str, Dict[str, int]] = field(default_factory=dict)
    person_target_splits: Dict[str, List[int]] = field(default_factory=dict)
    person_effective_caps: Dict[str, Dict[str, int]] = field(default_factory=dict)
    class_daily_loads: Dict[str, Dict[str, int]] = field(default_factory=dict)
    unfilled_class_slots: Dict[str, int] = field(default_factory=dict)
    infeasibility_reasons: List[str] = field(default_factory=list)

    @property
    def is_solved(self) -> bool:
        return self.status in ("OPTIMAL", "FEASIBLE")


def get_teaching_periods(periods: List[PeriodSlot]) -> List[PeriodSlot]:
    return sorted([p for p in periods if not p.is_recess], key=lambda p: p.index)


def get_adjacent_teaching_pairs(periods: List[PeriodSlot]) -> List[Tuple[int, int]]:
    teaching = get_teaching_periods(periods)
    return [
        (teaching[i].index, teaching[i + 1].index)
        for i in range(len(teaching) - 1)
        if teaching[i + 1].index == teaching[i].index + 1
    ]


def _active_combined_blocks(inp: TimetableInput) -> List[CombinedBlock]:
    return [b for b in inp.combined_blocks if b.enabled]


def _active_rotation_rules(inp: TimetableInput) -> List[SplitSubjectRule]:
    return [r for r in inp.rotation_rules if r.enabled]


def _compute_person_demands(
    inp: TimetableInput,
    profiles: List[PersonProfile],
) -> Tuple[
    Dict[str, int],
    Dict[str, int],
    Dict[str, int],
    Dict[str, int],
    Dict[Tuple[str, str], int],
    Dict[Tuple[str, str], int],
    Dict[Tuple[str, str], int],
    Dict[Tuple[str, str], int],
]:
    """Compute solo, combined, rotation demands and locked per-day counts."""
    class_set = set(inp.classes)
    day_set = set(inp.days)
    teaching_idx_set = {p.index for p in get_teaching_periods(inp.periods)}
    profile_keys = {pr.person_key for pr in profiles}

    cls_solo = {c: 0 for c in inp.classes}
    cls_comb = {c: 0 for c in inp.classes}
    cls_rot = {c: 0 for c in inp.classes}
    p_solo = {pr.person_key: 0 for pr in profiles}
    p_comb = {pr.person_key: 0 for pr in profiles}
    p_rot = {pr.person_key: 0 for pr in profiles}
    p_fixed_day: Dict[Tuple[str, str], int] = {}
    p_rot_day: Dict[Tuple[str, str], int] = {}
    c_fixed_day: Dict[Tuple[str, str], int] = {}
    c_rot_day: Dict[Tuple[str, str], int] = {}

    for t in inp.teachers:
        for cls in t.assigned_classes:
            if cls in class_set:
                tgt = max(0, int(t.weekly_targets.get(cls, 0)))
                cls_solo[cls] += tgt
                p_solo[t.person_key] += tgt

    for b in _active_combined_blocks(inp):
        b_classes = [c for c in dict.fromkeys(b.classes) if c in class_set]
        if not b_classes:
            continue
        p_keys = {tr.person_key for tr in b.tracks if tr.person_key in profile_keys}
        if b.slot_mode == "Fixed":
            valid_slots = [
                (d, pi)
                for d, pi in b.normalized_fixed_slots()
                if d in day_set and pi in teaching_idx_set
            ]
            cnt = len(valid_slots)
            for d, _ in valid_slots:
                for cls in b_classes:
                    c_fixed_day[(cls, d)] = c_fixed_day.get((cls, d), 0) + 1
                for pk in p_keys:
                    p_fixed_day[(pk, d)] = p_fixed_day.get((pk, d), 0) + 1
        else:
            cnt = max(0, int(b.weekly_periods))
        for cls in b_classes:
            cls_comb[cls] += cnt
        for pk in p_keys:
            p_comb[pk] += cnt

    for r in _active_rotation_rules(inp):
        r_classes = [c for c in dict.fromkeys(r.classes) if c in class_set]
        if not r_classes:
            continue
        for e in r.entries:
            ppd = max(0, int(e.periods_per_day))
            pk = e.person_key
            if ppd == 0 or pk not in profile_keys:
                continue
            for d in dict.fromkeys(e.days):
                if d not in day_set:
                    continue
                for cls in r_classes:
                    cls_rot[cls] += ppd
                    c_rot_day[(cls, d)] = c_rot_day.get((cls, d), 0) + ppd
                    p_rot[pk] += ppd
                    p_rot_day[(pk, d)] = p_rot_day.get((pk, d), 0) + ppd

    return (
        {c: cls_solo[c] + cls_comb[c] + cls_rot[c] for c in inp.classes},
        p_solo,
        p_comb,
        p_rot,
        p_fixed_day,
        p_rot_day,
        c_fixed_day,
        c_rot_day,
    )


def _compute_auto_bounds(
    total_weekly: int,
    days: List[str],
    slots_per_day: int,
    locked_by_day: Dict[str, int],
    has_asymmetric_rotation: bool,
) -> Tuple[int, int, List[int]]:
    """Return (lo_bound, hi_bound, even_dist) for an auto-balanced physical teacher."""
    num_days = len(days)
    dist = compute_even_daily_targets(total_weekly, num_days)
    lo = total_weekly // num_days if num_days else 0
    hi = (total_weekly + num_days - 1) // num_days if num_days else 0
    max_locked = max(locked_by_day.values(), default=0)
    if has_asymmetric_rotation:
        # Respect day-specific rotation spikes gracefully (e.g. teacher only works Mon/Tue!)
        eff_lo = 0
        eff_hi = min(slots_per_day, max(hi, max_locked))
    else:
        eff_lo = lo
        eff_hi = min(slots_per_day, max(hi, max_locked))
    return eff_lo, eff_hi, dist


def analyze_feasibility(inp: TimetableInput) -> List[DiagnosticIssue]:
    issues: List[DiagnosticIssue] = []

    if not inp.days:
        issues.append(DiagnosticIssue("ERROR", "No working days selected", "Select at least one working day."))
        return issues
    if not inp.classes:
        issues.append(DiagnosticIssue("ERROR", "No classes defined", "Add at least one class-section."))
        return issues
    teaching_periods = get_teaching_periods(inp.periods)
    if not teaching_periods:
        issues.append(DiagnosticIssue("ERROR", "No teaching periods available", "All periods are marked as RECESS."))
        return issues
    if not inp.teachers:
        issues.append(DiagnosticIssue("ERROR", "No teachers defined", "Add at least one teacher row."))
        return issues

    class_set = set(inp.classes)
    day_set = set(inp.days)
    teaching_idx_set = {p.index for p in teaching_periods}
    period_map = {p.index: p for p in inp.periods}
    slots_per_day = len(teaching_periods)
    total_class_capacity = len(inp.days) * slots_per_day
    profiles = group_teachers_by_person(inp.teachers)
    profile_by_key = {pr.person_key: pr for pr in profiles}

    if len(class_set) != len(inp.classes):
        issues.append(DiagnosticIssue("ERROR", "Duplicate class-section names", "Ensure every class name is unique."))

    # Validate combined blocks
    fixed_class_slot_owner: Dict[Tuple[str, str, int], str] = {}
    fixed_person_slot_owner: Dict[Tuple[str, str, int], str] = {}
    for block in _active_combined_blocks(inp):
        b_classes = [c for c in dict.fromkeys(block.classes) if c]
        unknown_b_cls = [c for c in b_classes if c not in class_set]
        if not b_classes:
            issues.append(DiagnosticIssue("ERROR", f"Combined block has no classes: {block.name}", "Select at least one class."))
            continue
        if unknown_b_cls:
            issues.append(DiagnosticIssue("ERROR", f"Unknown class in combined block: {block.name}", f"Unknown: {', '.join(unknown_b_cls)}."))
            continue
        if not block.tracks:
            issues.append(DiagnosticIssue("ERROR", f"Combined block has no tracks: {block.name}", "Add parallel subject tracks."))
            continue
        seen_p = set()
        for tr in block.tracks:
            pk = tr.person_key
            if pk not in profile_by_key:
                issues.append(DiagnosticIssue("ERROR", f"Missing teacher in combined block: {block.name}", f"'{tr.teacher_name}' not found."))
            elif pk in seen_p:
                issues.append(DiagnosticIssue("ERROR", f"Teacher assigned twice in same block: {block.name}", f"{tr.teacher_name} cannot teach two parallel tracks simultaneously."))
            seen_p.add(pk)
        if block.slot_mode == "Fixed":
            f_slots = block.normalized_fixed_slots()
            if not f_slots:
                issues.append(DiagnosticIssue("ERROR", f"No fixed slots selected: {block.name}", "Pick at least one Day·Period or switch to Auto."))
                continue
            for d, p_idx in f_slots:
                if d not in day_set:
                    issues.append(DiagnosticIssue("ERROR", f"Invalid day in {block.name}", f"Day '{d}' is not active."))
                    continue
                if p_idx not in teaching_idx_set:
                    p_info = period_map.get(p_idx)
                    why = "is marked RECESS" if (p_info and p_info.is_recess) else "does not exist"
                    issues.append(DiagnosticIssue("ERROR", f"Invalid period in {block.name}", f"{d} slot #{p_idx} {why}."))
                    continue
                p_lbl = period_map[p_idx].label
                for cls in b_classes:
                    prev = fixed_class_slot_owner.get((cls, d, p_idx))
                    if prev:
                        issues.append(DiagnosticIssue("ERROR", f"Overlapping fixed combined blocks in {cls}", f"{d} {p_lbl} has both '{prev}' and '{block.name}'."))
                    else:
                        fixed_class_slot_owner[(cls, d, p_idx)] = block.name
                for pk in seen_p:
                    if pk not in profile_by_key:
                        continue
                    prev_t = fixed_person_slot_owner.get((pk, d, p_idx))
                    if prev_t:
                        issues.append(DiagnosticIssue("ERROR", f"Teacher double-booked in fixed blocks: {profile_by_key[pk].name}", f"{d} {p_lbl} has both '{prev_t}' and '{block.name}'."))
                    else:
                        fixed_person_slot_owner[(pk, d, p_idx)] = block.name
        elif block.weekly_periods <= 0 or block.weekly_periods > total_class_capacity:
            issues.append(DiagnosticIssue("ERROR", f"Invalid weekly count in {block.name}", f"Must be 1..{total_class_capacity}."))

    # Validate rotation rules
    for rule in _active_rotation_rules(inp):
        if not rule.subject_name.strip():
            issues.append(DiagnosticIssue("ERROR", f"Rotation rule missing subject ({rule.id})", "Enter a unified subject name."))
            continue
        r_classes = [c for c in dict.fromkeys(rule.classes) if c]
        if not r_classes or any(c not in class_set for c in r_classes):
            issues.append(DiagnosticIssue("ERROR", f"Invalid classes in rotation rule: {rule.subject_name}", "Select valid active classes."))
            continue
        for entry in rule.entries:
            if entry.periods_per_day <= 0:
                continue
            if entry.person_key not in profile_by_key:
                issues.append(DiagnosticIssue("ERROR", f"Missing teacher in rotation rule: {rule.subject_name}", f"'{entry.teacher_name}' not found."))

    # Aggregate demands
    (
        cls_total,
        p_solo,
        p_comb,
        p_rot,
        p_fixed_day,
        p_rot_day,
        c_fixed_day,
        c_rot_day,
    ) = _compute_person_demands(inp, profiles)

    # Check per-(class, day) overflow from fixed combined + rotation
    for cls in inp.classes:
        for d in inp.days:
            req_d = c_fixed_day.get((cls, d), 0) + c_rot_day.get((cls, d), 0)
            if req_d > slots_per_day:
                issues.append(
                    DiagnosticIssue(
                        "ERROR",
                        f"Daily overload in {cls} on {d}",
                        f"Locked combined/rotation rules require {req_d} period(s), but only {slots_per_day} teaching slot(s) exist.",
                    )
                )

    # Unknown class warnings on solo rows
    for t in inp.teachers:
        unknown = [c for c in t.assigned_classes if c not in class_set]
        if unknown:
            issues.append(
                DiagnosticIssue(
                    "WARNING",
                    f"Unknown classes for {t.name} ({t.subject})",
                    f"Ignored unknown class(es): {', '.join(unknown)}.",
                )
            )

    # Physical-person checks (auto-balance average vs manual override!)
    total_teacher_demand = 0
    total_teacher_cap = 0
    for pr in profiles:
        pk = pr.person_key
        demand = p_solo[pk] + p_comb[pk] + p_rot[pk]
        total_teacher_demand += demand
        subj_str = ", ".join(pr.subjects)

        if pr.uses_auto_balance:
            total_teacher_cap += total_class_capacity
            hi_needed = (demand + len(inp.days) - 1) // len(inp.days)
            if hi_needed > slots_per_day:
                dist = compute_even_daily_targets(demand, len(inp.days))
                issues.append(
                    DiagnosticIssue(
                        "ERROR",
                        f"Teacher overloaded: {pr.name}",
                        f"{pr.name} ({subj_str}) has {demand} periods/week "
                        f"(auto even split: {format_daily_split(dist)}), requiring up to {hi_needed} periods/day, "
                        f"but only {slots_per_day} teaching periods/day exist ({total_class_capacity}/week max).",
                    )
                )
        else:
            cap = pr.total_capacity(inp.days, slots_per_day)
            total_teacher_cap += cap
            for d in inp.days:
                d_cap = pr.effective_day_cap(d, slots_per_day)
                f_cnt = p_fixed_day.get((pk, d), 0)
                r_cnt = p_rot_day.get((pk, d), 0)
                if f_cnt + r_cnt > d_cap:
                    issues.append(
                        DiagnosticIssue(
                            "ERROR",
                            f"Daily cap exceeded by locked rules: {pr.name}",
                            f"{pr.name} has {f_cnt + r_cnt} locked period(s) on {d}, exceeding manual cap of {d_cap}.",
                        )
                    )
            if demand > cap:
                issues.append(
                    DiagnosticIssue(
                        "ERROR",
                        f"Teacher capacity exceeded: {pr.name}",
                        f"{pr.name} ({subj_str}) requires {demand} periods/week, "
                        f"but manual daily caps sum to only {cap} (shortfall: {demand - cap}).",
                    )
                )

    # Class-level total demand vs weekly slots
    for cls in inp.classes:
        dem = cls_total[cls]
        if dem > total_class_capacity:
            issues.append(
                DiagnosticIssue(
                    "ERROR",
                    f"Class overloaded: {cls}",
                    f"Class {cls} has {dem} weekly period(s), but only "
                    f"{total_class_capacity} non-recess slot(s) exist "
                    f"({len(inp.days)} days × {slots_per_day} teaching periods; excess: {dem - total_class_capacity}).",
                )
            )
        elif dem < total_class_capacity:
            issues.append(
                DiagnosticIssue(
                    "INFO",
                    f"Free periods in {cls}",
                    f"Class {cls} has {dem}/{total_class_capacity} periods assigned ({total_class_capacity - dem} FREE slot(s)).",
                )
            )

    if total_teacher_demand > total_teacher_cap:
        issues.append(
            DiagnosticIssue(
                "ERROR",
                "Global teacher capacity shortfall",
                f"Total demand is {total_teacher_demand} periods/week vs combined capacity {total_teacher_cap}.",
            )
        )

    if not any(i.level == "ERROR" for i in issues):
        total_free = sum(max(0, total_class_capacity - cls_total[c]) for c in inp.classes)
        for d in inp.days:
            day_cap = sum(
                slots_per_day if pr.uses_auto_balance else pr.effective_day_cap(d, slots_per_day)
                for pr in profiles
            )
            min_needed = max(0, len(inp.classes) * slots_per_day - total_free)
            if day_cap < min_needed:
                issues.append(
                    DiagnosticIssue(
                        "ERROR",
                        f"Insufficient teaching capacity on {d}",
                        f"{d} needs at least {min_needed} teacher-period(s), but combined caps total {day_cap}.",
                    )
                )

    return issues


def _diagnose_infeasibility_with_assumptions(
    inp: TimetableInput,
    valid_pairs: List[Tuple[int, str]],
    teaching_periods: List[PeriodSlot],
    fixed_blocks: List[CombinedBlock],
    auto_blocks: List[CombinedBlock],
    rotation_rules: List[SplitSubjectRule],
    profiles: List[PersonProfile],
    person_bounds: Dict[str, Tuple[int, int]],
) -> List[str]:
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    x: Dict[Tuple[int, str, str, int], cp_model.IntVar] = {}
    slots_per_day = len(teaching_periods)
    day_set = set(inp.days)
    class_set = set(inp.classes)

    for t_idx, cls in valid_pairs:
        for d in inp.days:
            for p in teaching_periods:
                x[(t_idx, cls, d, p.index)] = model.NewBoolVar(f"p_{t_idx}_{cls}_{d}_{p.index}")

    cb_vars: Dict[Tuple[str, str, int], cp_model.IntVar] = {}
    for b in auto_blocks:
        for d in inp.days:
            for p in teaching_periods:
                cb_vars[(b.id, d, p.index)] = model.NewBoolVar(f"cb_{b.id}_{d}_{p.index}")
        model.Add(sum(cb_vars[(b.id, d, p.index)] for d in inp.days for p in teaching_periods) == b.weekly_periods)

    rot_by_cls_slot: Dict[Tuple[str, str, int], List[cp_model.IntVar]] = {}
    rot_by_p_slot: Dict[Tuple[str, str, int], List[cp_model.IntVar]] = {}
    rot_by_p_day: Dict[Tuple[str, str], List[cp_model.IntVar]] = {}
    for r in rotation_rules:
        r_classes = [c for c in dict.fromkeys(r.classes) if c in class_set]
        for e_idx, entry in enumerate(r.entries):
            ppd = max(0, int(entry.periods_per_day))
            pk = entry.person_key
            if ppd == 0:
                continue
            for d in dict.fromkeys(entry.days):
                if d not in day_set:
                    continue
                for cls in r_classes:
                    day_vars = []
                    for p in teaching_periods:
                        v = model.NewBoolVar(f"pr_{r.id}_{e_idx}_{cls}_{d}_{p.index}")
                        rot_by_cls_slot.setdefault((cls, d, p.index), []).append(v)
                        rot_by_p_slot.setdefault((pk, d, p.index), []).append(v)
                        rot_by_p_day.setdefault((pk, d), []).append(v)
                        day_vars.append(v)
                    model.Add(sum(day_vars) == ppd)

    def _fixed_cls_occ(cls: str, d: str, p_idx: int) -> int:
        return sum(1 for b in fixed_blocks if cls in b.classes and (d, p_idx) in b.normalized_fixed_slots())

    def _fixed_p_occ(pk: str, d: str, p_idx: int) -> int:
        return sum(1 for b in fixed_blocks if any(tr.person_key == pk for tr in b.tracks) and (d, p_idx) in b.normalized_fixed_slots())

    for cls in inp.classes:
        t_for_cls = [t_idx for t_idx, c in valid_pairs if c == cls]
        auto_for_cls = [b for b in auto_blocks if cls in b.classes]
        for d in inp.days:
            for p in teaching_periods:
                terms = [x[(t_idx, cls, d, p.index)] for t_idx in t_for_cls]
                terms += [cb_vars[(b.id, d, p.index)] for b in auto_for_cls]
                terms += rot_by_cls_slot.get((cls, d, p.index), [])
                rhs = 1 - _fixed_cls_occ(cls, d, p.index)
                if terms:
                    model.Add(sum(terms) <= max(0, rhs))

    pairs_by_person: Dict[str, List[Tuple[int, str]]] = {}
    for t_idx, cls in valid_pairs:
        pairs_by_person.setdefault(inp.teachers[t_idx].person_key, []).append((t_idx, cls))

    for pr in profiles:
        pk = pr.person_key
        p_pairs = pairs_by_person.get(pk, [])
        auto_for_p = [b for b in auto_blocks if any(tr.person_key == pk for tr in b.tracks)]
        for d in inp.days:
            for p in teaching_periods:
                terms = [x[(ti, c, d, p.index)] for ti, c in p_pairs]
                terms += [cb_vars[(b.id, d, p.index)] for b in auto_for_p]
                terms += rot_by_p_slot.get((pk, d, p.index), [])
                rhs = 1 - _fixed_p_occ(pk, d, p.index)
                if terms:
                    model.Add(sum(terms) <= max(0, rhs))

    for t_idx, cls in valid_pairs:
        target = int(inp.teachers[t_idx].weekly_targets.get(cls, 0))
        model.Add(sum(x[(t_idx, cls, d, p.index)] for d in inp.days for p in teaching_periods) == target)

    assumptions: List[cp_model.IntVar] = []
    assumption_labels: Dict[int, str] = {}
    for pr in profiles:
        pk = pr.person_key
        p_pairs = pairs_by_person.get(pk, [])
        auto_for_p = [b for b in auto_blocks if any(tr.person_key == pk for tr in b.tracks)]
        lo_b, hi_b = person_bounds[pk]
        for d in inp.days:
            cap = hi_b if pr.uses_auto_balance else pr.effective_day_cap(d, slots_per_day)
            fixed_d = sum(_fixed_p_occ(pk, d, p.index) for p in teaching_periods)
            terms = [x[(ti, c, d, p.index)] for ti, c in p_pairs for p in teaching_periods]
            terms += [cb_vars[(b.id, d, p.index)] for b in auto_for_p for p in teaching_periods]
            terms += rot_by_p_day.get((pk, d), [])
            if not terms:
                continue
            lit = model.NewBoolVar(f"cap_{pk}_{d}")
            model.Add(sum(terms) + fixed_d <= cap).OnlyEnforceIf(lit)
            if pr.uses_auto_balance and lo_b > 0:
                model.Add(sum(terms) + fixed_d >= lo_b).OnlyEnforceIf(lit)
            assumptions.append(lit)
            assumption_labels[lit.Index()] = f"{pr.name} ({', '.join(pr.subjects)}) daily bound {lo_b if pr.uses_auto_balance else 0}–{cap} on {d}"

    if assumptions:
        model.AddAssumptions(assumptions)
    probe = cp_model.CpSolver()
    probe.parameters.max_time_in_seconds = 3.0
    status = probe.Solve(model)
    reasons: List[str] = []
    if status == cp_model.INFEASIBLE:
        core = probe.SufficientAssumptionsForInfeasibility()
        for idx in core[:12]:
            if idx in assumption_labels:
                reasons.append(assumption_labels[idx])
        if len(core) > 12:
            reasons.append(f"...and {len(core) - 12} more tightly coupled daily bounds.")
    elif status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        reasons.append("Core assignment rules are solvable; check tight interactions between auto-balance bounds and locked slots.")
    return reasons


def _recess_split_index(periods: List[PeriodSlot]) -> Optional[int]:
    """Return index of the first recess slot (splits before- vs after-recess)."""
    recess_indices = [p.index for p in periods if p.is_recess]
    return min(recess_indices) if recess_indices else None


def _evaluate_violations(
    inp: TimetableInput,
    assignments: List[Assignment],
    teaching_periods: List[PeriodSlot],
) -> Tuple[List[Violation], Dict[str, int]]:
    violations: List[Violation] = []
    counts = {
        "Consecutive Same Subject": 0,
        "Heavy Subject in Last Period": 0,
        "Restricted Subject in Period 1": 0,
        "Restricted Subject in Peak Noon": 0,
        "Before-Recess Preference": 0,
        "After-Recess Preference": 0,
        "Same-Period Slot Consistency": 0,
        "Uneven Weekly Distribution": 0,
        "Teacher Fatigue (>N Consecutive)": 0,
    }
    if not teaching_periods:
        return violations, counts

    first_p = teaching_periods[0].index
    last_p = teaching_periods[-1].index
    recess_idx = _recess_split_index(inp.periods)
    peak_noon_set = set(inp.time_rules.peak_noon_period_indices)
    adj_pairs = set(get_adjacent_teaching_pairs(inp.periods))
    p_labels = {p.index: p.label for p in inp.periods}

    class_day_slot_subjs: Dict[Tuple[str, str, int], List[Assignment]] = {}
    class_subj_day_counts: Dict[Tuple[str, str, str], int] = {}
    class_subj_total: Dict[Tuple[str, str], int] = {}
    class_subj_cats: Dict[Tuple[str, str], set] = {}
    class_subj_period_days: Dict[Tuple[str, str], Dict[int, set]] = {}
    person_day_periods: Dict[Tuple[str, str], set] = {}
    person_names: Dict[str, str] = {}

    seen_p_slot = set()
    for a in assignments:
        pk = a.person_key
        class_day_slot_subjs.setdefault((a.class_name, a.day, a.period_index), []).append(a)
        class_subj_day_counts[(a.class_name, a.subject, a.day)] = class_subj_day_counts.get((a.class_name, a.subject, a.day), 0) + 1
        class_subj_total[(a.class_name, a.subject)] = class_subj_total.get((a.class_name, a.subject), 0) + 1
        class_subj_cats.setdefault((a.class_name, a.subject), set()).add(a.subject_category)
        class_subj_period_days.setdefault((a.class_name, a.subject), {}).setdefault(a.period_index, set()).add(a.day)
        person_names[pk] = a.teacher_name
        ps_key = (pk, a.day, a.period_index)
        if ps_key not in seen_p_slot:
            seen_p_slot.add(ps_key)
            person_day_periods.setdefault((pk, a.day), set()).add(a.period_index)

        tag = f" [Combined: {a.combined_block_name}]" if a.is_combined else ""
        if a.period_index == last_p and a.subject_category in inp.time_rules.avoid_last_period:
            counts["Heavy Subject in Last Period"] += 1
            violations.append(Violation("Heavy Subject in Last Period", "Medium", f"{a.class_name} · {a.day} {a.period_label}: {a.subject} ({a.teacher_name}){tag} in last period.", inp.weights.avoid_last_period))
        if a.period_index == first_p and a.subject_category in inp.time_rules.avoid_first_period:
            counts["Restricted Subject in Period 1"] += 1
            violations.append(Violation("Restricted Subject in Period 1", "Medium", f"{a.class_name} · {a.day} {a.period_label}: {a.subject} ({a.teacher_name}){tag} in Period 1.", inp.weights.avoid_first_period))
        if a.period_index in peak_noon_set and a.subject_category in inp.time_rules.avoid_peak_noon_periods:
            counts["Restricted Subject in Peak Noon"] += 1
            violations.append(Violation("Restricted Subject in Peak Noon", "Medium", f"{a.class_name} · {a.day} {a.period_label}: {a.subject} ({a.teacher_name}){tag} in peak noon slot.", inp.weights.avoid_peak_noon))
        if recess_idx is not None:
            if inp.weights.prefer_before_recess > 0 and a.period_index > recess_idx and a.subject_category in inp.time_rules.prefer_before_recess:
                counts["Before-Recess Preference"] += 1
                violations.append(Violation("Before-Recess Preference", "Low", f"{a.class_name} · {a.day} {a.period_label}: {a.subject} ({a.subject_category}){tag} scheduled after recess (preferred before recess).", inp.weights.prefer_before_recess))
            if inp.weights.prefer_after_recess > 0 and a.period_index < recess_idx and a.subject_category in inp.time_rules.prefer_after_recess:
                counts["After-Recess Preference"] += 1
                violations.append(Violation("After-Recess Preference", "Low", f"{a.class_name} · {a.day} {a.period_label}: {a.subject} ({a.subject_category}){tag} scheduled before recess (preferred after recess).", inp.weights.prefer_after_recess))

    for cls in inp.classes:
        for day in inp.days:
            for p1, p2 in sorted(adj_pairs):
                s1 = {a.subject for a in class_day_slot_subjs.get((cls, day, p1), [])}
                s2 = {a.subject for a in class_day_slot_subjs.get((cls, day, p2), [])}
                for subj in sorted(s1 & s2):
                    counts["Consecutive Same Subject"] += 1
                    violations.append(Violation("Consecutive Same Subject", "High", f"{cls} · {day}: {subj} back-to-back in {p_labels[p1]} & {p_labels[p2]}.", inp.weights.consecutive_same_subject))

    num_days = len(inp.days)
    for (cls, subj), total in sorted(class_subj_total.items()):
        lo = total // num_days
        hi = (total + num_days - 1) // num_days
        for day in inp.days:
            actual = class_subj_day_counts.get((cls, subj, day), 0)
            if actual > hi:
                diff = actual - hi
                counts["Uneven Weekly Distribution"] += diff
                violations.append(Violation("Uneven Weekly Distribution", "Medium", f"{cls} · {day}: {subj} appears {actual}x (ideal {lo}–{hi} for {total}/wk).", inp.weights.daily_balance * diff))
            elif actual < lo:
                diff = lo - actual
                counts["Uneven Weekly Distribution"] += diff
                violations.append(Violation("Uneven Weekly Distribution", "Low", f"{cls} · {day}: {subj} appears {actual}x (ideal {lo}–{hi} for {total}/wk).", inp.weights.daily_balance * diff))

    limit = max(1, inp.max_consecutive_teacher_periods)
    teaching_indices = [p.index for p in teaching_periods]
    if inp.weights.teacher_fatigue > 0 and len(teaching_indices) > limit:
        for (pk, day), pset in sorted(person_day_periods.items()):
            for start_i in range(len(teaching_indices) - limit):
                window = teaching_indices[start_i : start_i + limit + 1]
                if all(window[k + 1] == window[k] + 1 for k in range(len(window) - 1)) and all(w in pset for w in window):
                    counts["Teacher Fatigue (>N Consecutive)"] += 1
                    violations.append(Violation("Teacher Fatigue (>N Consecutive)", "Low", f"{person_names.get(pk, pk)} · {day}: {len(window)} consecutive periods ({', '.join(p_labels[w] for w in window)}).", inp.weights.teacher_fatigue))

    # Same-period consistency check (min..max days in the same period slot)
    sp_cats = set(inp.time_rules.same_period_categories)
    if inp.weights.same_period_consistency > 0 and sp_cats and num_days > 0:
        min_d = max(1, min(int(inp.time_rules.same_period_min_days), int(inp.time_rules.same_period_max_days)))
        max_d = min(num_days, max(int(inp.time_rules.same_period_min_days), int(inp.time_rules.same_period_max_days)))
        for (cls, subj), total in sorted(class_subj_total.items()):
            if not (class_subj_cats.get((cls, subj), set()) & sp_cats):
                continue
            p_days_map = class_subj_period_days.get((cls, subj), {})
            if not p_days_map:
                continue
            best_p, best_days = max(p_days_map.items(), key=lambda kv: len(kv[1]))
            best_cnt = len(best_days)
            if total >= min_d and best_cnt < min_d:
                short = min_d - best_cnt
                counts["Same-Period Slot Consistency"] += short
                violations.append(
                    Violation(
                        "Same-Period Slot Consistency",
                        "Medium",
                        f"{cls} · {subj}: best recurring slot is {p_labels[best_p]} on {best_cnt} day(s) "
                        f"(target: at least {min_d}–{max_d} days in same period).",
                        inp.weights.same_period_consistency * short,
                    )
                )
            for p_idx, dset in sorted(p_days_map.items()):
                if len(dset) > max_d:
                    over = len(dset) - max_d
                    counts["Same-Period Slot Consistency"] += over
                    violations.append(
                        Violation(
                            "Same-Period Slot Consistency",
                            "Low",
                            f"{cls} · {subj}: scheduled in {p_labels[p_idx]} on {len(dset)} days "
                            f"(at most {max_d} days allowed in same period).",
                            inp.weights.same_period_consistency * over,
                        )
                    )

    return violations, counts


def _solve_in_subprocess(inp: TimetableInput) -> TimetableResult:
    solver_dir = os.path.dirname(os.path.abspath(__file__))
    bootstrap = (
        "import pickle, sys; "
        f"sys.path.insert(0, {solver_dir!r}); "
        "import solver; "
        "inp = pickle.loads(sys.stdin.buffer.read()); "
        "res = solver._solve_in_process(inp); "
        "sys.stdout.buffer.write(pickle.dumps(res)); "
        "sys.stdout.buffer.flush()"
    )
    proc = subprocess.run(
        [sys.executable, "-c", bootstrap],
        input=pickle.dumps(inp),
        capture_output=True,
        timeout=max(30.0, float(inp.timeout_seconds) + 30.0),
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Isolated CP-SAT solver process failed: {err}")
    return pickle.loads(proc.stdout)


def _solve_in_process(inp: TimetableInput) -> TimetableResult:
    return solve_timetable(inp, _allow_subprocess=False)


def solve_timetable(
    inp: TimetableInput, _allow_subprocess: bool = True
) -> TimetableResult:
    t_start = time.perf_counter()
    diagnostics = analyze_feasibility(inp)
    errors = [d for d in diagnostics if d.level == "ERROR"]

    if errors:
        return TimetableResult(
            status="INFEASIBLE",
            solve_time=round(time.perf_counter() - t_start, 3),
            objective_value=None,
            best_bound=None,
            diagnostics=diagnostics,
            infeasibility_reasons=[f"{e.title}: {e.detail}" for e in errors],
        )

    try:
        from ortools.sat.python import cp_model
    except (OSError, ImportError) as exc:
        if not _allow_subprocess:
            raise ImportError(f"Failed to import ortools: {exc}") from exc
        return _solve_in_subprocess(inp)

    teaching_periods = get_teaching_periods(inp.periods)
    class_set = set(inp.classes)
    slots_per_day = len(teaching_periods)
    total_class_capacity = len(inp.days) * slots_per_day
    day_set = set(inp.days)

    profiles = group_teachers_by_person(inp.teachers)
    profile_by_key = {pr.person_key: pr for pr in profiles}
    active_blocks = _active_combined_blocks(inp)
    fixed_blocks = [b for b in active_blocks if b.slot_mode == "Fixed"]
    auto_blocks = [b for b in active_blocks if b.slot_mode != "Fixed"]
    rotation_rules = _active_rotation_rules(inp)

    (
        class_total_demand,
        p_solo,
        p_comb,
        p_rot,
        p_fixed_day,
        p_rot_day,
        _,
        _,
    ) = _compute_person_demands(inp, profiles)

    # Compute automatic even daily bounds (e.g., 28/6 -> [4,4,5,5,5,5], bounds 4..5!)
    person_bounds: Dict[str, Tuple[int, int]] = {}
    person_target_splits: Dict[str, List[int]] = {}
    person_effective_caps: Dict[str, Dict[str, int]] = {}
    for pr in profiles:
        pk = pr.person_key
        total_w = p_solo[pk] + p_comb[pk] + p_rot[pk]
        locked_by_day = {
            d: p_fixed_day.get((pk, d), 0) + p_rot_day.get((pk, d), 0) for d in inp.days
        }
        has_asym_rot = len({p_rot_day.get((pk, d), 0) for d in inp.days}) > 1
        lo_b, hi_b, dist = _compute_auto_bounds(
            total_w, inp.days, slots_per_day, locked_by_day, has_asym_rot
        )
        person_bounds[pk] = (lo_b, hi_b)
        person_target_splits[pk] = dist
        if pr.uses_auto_balance:
            person_effective_caps[pk] = {d: hi_b for d in inp.days}
        else:
            person_effective_caps[pk] = {
                d: pr.effective_day_cap(d, slots_per_day) for d in inp.days
            }

    fixed_cls_slots: Dict[Tuple[str, str, int], List[CombinedBlock]] = {}
    fixed_p_slots: Dict[Tuple[str, str, int], List[CombinedBlock]] = {}
    for b in fixed_blocks:
        for d, p_idx in b.normalized_fixed_slots():
            for cls in b.classes:
                if cls in class_set:
                    fixed_cls_slots.setdefault((cls, d, p_idx), []).append(b)
            for tr in b.tracks:
                if tr.person_key in profile_by_key:
                    fixed_p_slots.setdefault((tr.person_key, d, p_idx), []).append(b)

    valid_pairs: List[Tuple[int, str]] = []
    person_pairs: Dict[str, List[Tuple[int, str]]] = {}
    class_teachers: Dict[str, List[int]] = {c: [] for c in inp.classes}

    for t_idx, teacher in enumerate(inp.teachers):
        for cls in teacher.assigned_classes:
            if cls not in class_set:
                continue
            target = max(0, int(teacher.weekly_targets.get(cls, 0)))
            if target > 0:
                valid_pairs.append((t_idx, cls))
                person_pairs.setdefault(teacher.person_key, []).append((t_idx, cls))
                class_teachers[cls].append(t_idx)

    model = cp_model.CpModel()

    x: Dict[Tuple[int, str, str, int], cp_model.IntVar] = {}
    for t_idx, cls in valid_pairs:
        for d in inp.days:
            for p in teaching_periods:
                x[(t_idx, cls, d, p.index)] = model.NewBoolVar(f"x_{t_idx}_{cls}_{d}_{p.index}")

    cb: Dict[Tuple[str, str, int], cp_model.IntVar] = {}
    for b in auto_blocks:
        for d in inp.days:
            for p in teaching_periods:
                cb[(b.id, d, p.index)] = model.NewBoolVar(f"cb_{b.id}_{d}_{p.index}")
        model.Add(sum(cb[(b.id, d, p.index)] for d in inp.days for p in teaching_periods) == max(0, int(b.weekly_periods)))

    rot: Dict[Tuple[str, int, str, str, int], cp_model.IntVar] = {}
    rot_meta: Dict[Tuple[str, int, str, str, int], Tuple[SplitSubjectRule, SubjectRotationEntry, PersonProfile]] = {}
    rot_by_cls_slot: Dict[Tuple[str, str, int], List[cp_model.IntVar]] = {}
    rot_by_p_slot: Dict[Tuple[str, str, int], List[cp_model.IntVar]] = {}
    rot_by_p_day: Dict[Tuple[str, str], List[cp_model.IntVar]] = {}
    rot_by_cs_slot: Dict[Tuple[str, str, str, int], List[cp_model.IntVar]] = {}
    rot_cs_totals: Dict[Tuple[str, str], int] = {}

    for r in rotation_rules:
        r_classes = [c for c in dict.fromkeys(r.classes) if c in class_set]
        for e_idx, entry in enumerate(r.entries):
            ppd = max(0, int(entry.periods_per_day))
            pk = entry.person_key
            if ppd == 0 or pk not in profile_by_key:
                continue
            pr = profile_by_key[pk]
            for d in dict.fromkeys(entry.days):
                if d not in day_set:
                    continue
                for cls in r_classes:
                    day_vars = []
                    for p in teaching_periods:
                        v = model.NewBoolVar(f"rot_{r.id}_{e_idx}_{cls}_{d}_{p.index}")
                        key = (r.id, e_idx, cls, d, p.index)
                        rot[key] = v
                        rot_meta[key] = (r, entry, pr)
                        rot_by_cls_slot.setdefault((cls, d, p.index), []).append(v)
                        rot_by_p_slot.setdefault((pk, d, p.index), []).append(v)
                        rot_by_p_day.setdefault((pk, d), []).append(v)
                        rot_by_cs_slot.setdefault((cls, r.subject_name, d, p.index), []).append(v)
                        day_vars.append(v)
                    model.Add(sum(day_vars) == ppd)
                    rot_cs_totals[(cls, r.subject_name)] = rot_cs_totals.get((cls, r.subject_name), 0) + ppd

    auto_blocks_for_class: Dict[str, List[CombinedBlock]] = {c: [] for c in inp.classes}
    auto_blocks_for_person: Dict[str, List[CombinedBlock]] = {}
    for b in auto_blocks:
        for cls in dict.fromkeys(b.classes):
            if cls in auto_blocks_for_class:
                auto_blocks_for_class[cls].append(b)
        for pk in {tr.person_key for tr in b.tracks if tr.person_key in profile_by_key}:
            auto_blocks_for_person.setdefault(pk, []).append(b)

    # ---------------- HARD CONSTRAINTS ----------------

    # H1: Class slot occupancy
    for cls in inp.classes:
        t_list = class_teachers[cls]
        b_list = auto_blocks_for_class[cls]
        is_full = class_total_demand[cls] == total_class_capacity
        for d in inp.days:
            for p in teaching_periods:
                fixed_occ = len(fixed_cls_slots.get((cls, d, p.index), []))
                terms = [x[(t_idx, cls, d, p.index)] for t_idx in t_list]
                terms += [cb[(b.id, d, p.index)] for b in b_list]
                terms += rot_by_cls_slot.get((cls, d, p.index), [])
                rhs = 1 - fixed_occ
                if terms:
                    model.Add(sum(terms) == rhs) if is_full else model.Add(sum(terms) <= rhs)

    # H2: No physical teacher double-booking
    for pr in profiles:
        pk = pr.person_key
        p_pairs = person_pairs.get(pk, [])
        b_list = auto_blocks_for_person.get(pk, [])
        for d in inp.days:
            for p in teaching_periods:
                fixed_occ = len(fixed_p_slots.get((pk, d, p.index), []))
                terms = [x[(ti, cls, d, p.index)] for ti, cls in p_pairs]
                terms += [cb[(b.id, d, p.index)] for b in b_list]
                terms += rot_by_p_slot.get((pk, d, p.index), [])
                if fixed_occ > 0:
                    for var in terms:
                        model.Add(var == 0)
                elif len(terms) > 1:
                    model.Add(sum(terms) <= 1)

    # H4: Unified per-day load bounds (AUTO even average distribution OR manual override!)
    for pr in profiles:
        pk = pr.person_key
        p_pairs = person_pairs.get(pk, [])
        b_list = auto_blocks_for_person.get(pk, [])
        lo_b, hi_b = person_bounds[pk]
        for d in inp.days:
            fixed_d = sum(len(fixed_p_slots.get((pk, d, p.index), [])) for p in teaching_periods)
            terms = [x[(ti, cls, d, p.index)] for ti, cls in p_pairs for p in teaching_periods]
            terms += [cb[(b.id, d, p.index)] for b in b_list for p in teaching_periods]
            terms += rot_by_p_day.get((pk, d), [])
            if not terms:
                continue
            day_expr = sum(terms) + fixed_d
            if pr.uses_auto_balance:
                model.Add(day_expr <= hi_b)
                if lo_b > 0:
                    model.Add(day_expr >= lo_b)
            else:
                model.Add(day_expr <= pr.effective_day_cap(d, slots_per_day))

    # H5: Exact weekly target per (teacher, subject, class-section) solo row
    for t_idx, cls in valid_pairs:
        target = max(0, int(inp.teachers[t_idx].weekly_targets.get(cls, 0)))
        model.Add(sum(x[(t_idx, cls, d, p.index)] for d in inp.days for p in teaching_periods) == target)

    # ---------------- SOFT CONSTRAINTS ----------------
    penalty_terms: List[cp_model.LinearExpr] = []
    weights = inp.weights

    all_class_subjects = set()
    solo_cs_teachers: Dict[Tuple[str, str], List[int]] = {}
    auto_cs_blocks: Dict[Tuple[str, str], List[CombinedBlock]] = {}
    fixed_cs_slots: Dict[Tuple[str, str, str, int], int] = {}
    cs_totals: Dict[Tuple[str, str], int] = {}

    for t_idx, cls in valid_pairs:
        subj = inp.teachers[t_idx].subject
        key = (cls, subj)
        all_class_subjects.add(key)
        solo_cs_teachers.setdefault(key, []).append(t_idx)
        cs_totals[key] = cs_totals.get(key, 0) + max(0, int(inp.teachers[t_idx].weekly_targets.get(cls, 0)))

    for b in active_blocks:
        seen_subjs = set(tr.subject for tr in b.tracks)
        for cls in dict.fromkeys(b.classes):
            if cls not in class_set:
                continue
            for subj in seen_subjs:
                key = (cls, subj)
                all_class_subjects.add(key)
                cs_totals[key] = cs_totals.get(key, 0) + b.period_count
                if b.slot_mode == "Fixed":
                    for d, p_idx in b.normalized_fixed_slots():
                        fixed_cs_slots[(cls, subj, d, p_idx)] = 1
                else:
                    auto_cs_blocks.setdefault(key, []).append(b)

    for (cls, subj), r_tot in rot_cs_totals.items():
        all_class_subjects.add((cls, subj))
        cs_totals[(cls, subj)] = cs_totals.get((cls, subj), 0) + r_tot

    def _cs_slot_expr(cls: str, subj: str, d: str, p_idx: int):
        parts = [x[(t_idx, cls, d, p_idx)] for t_idx in solo_cs_teachers.get((cls, subj), [])]
        parts += [cb[(b.id, d, p_idx)] for b in auto_cs_blocks.get((cls, subj), [])]
        parts += rot_by_cs_slot.get((cls, subj, d, p_idx), [])
        f_const = fixed_cs_slots.get((cls, subj, d, p_idx), 0)
        return sum(parts) + f_const if parts else f_const

    # S1: Avoid consecutive same subject
    if weights.consecutive_same_subject > 0:
        adj_pairs = get_adjacent_teaching_pairs(inp.periods)
        for cls, subj in sorted(all_class_subjects):
            if cs_totals.get((cls, subj), 0) < 2:
                continue
            for d in inp.days:
                for p1, p2 in adj_pairs:
                    e1 = _cs_slot_expr(cls, subj, d, p1)
                    e2 = _cs_slot_expr(cls, subj, d, p2)
                    if isinstance(e1, int) and isinstance(e2, int):
                        continue
                    consec = model.NewBoolVar(f"c_{cls}_{subj}_{d}_{p1}_{p2}")
                    model.Add(consec >= e1 + e2 - 1)
                    penalty_terms.append(weights.consecutive_same_subject * consec)

    # S2: Time-window & Recess Placement preferences
    first_p = teaching_periods[0].index
    last_p = teaching_periods[-1].index
    recess_idx = _recess_split_index(inp.periods)
    peak_noon_set = set(inp.time_rules.peak_noon_period_indices)

    def _time_penalty_for_cat(cat: str, p_idx: int) -> int:
        pen = 0
        if weights.avoid_last_period > 0 and p_idx == last_p and cat in inp.time_rules.avoid_last_period:
            pen += weights.avoid_last_period
        if weights.avoid_first_period > 0 and p_idx == first_p and cat in inp.time_rules.avoid_first_period:
            pen += weights.avoid_first_period
        if weights.avoid_peak_noon > 0 and p_idx in peak_noon_set and cat in inp.time_rules.avoid_peak_noon_periods:
            pen += weights.avoid_peak_noon
        if recess_idx is not None:
            if weights.prefer_before_recess > 0 and p_idx > recess_idx and cat in inp.time_rules.prefer_before_recess:
                pen += weights.prefer_before_recess
            if weights.prefer_after_recess > 0 and p_idx < recess_idx and cat in inp.time_rules.prefer_after_recess:
                pen += weights.prefer_after_recess
        return pen

    for t_idx, cls in valid_pairs:
        cat = inp.teachers[t_idx].subject_category
        for p in teaching_periods:
            pen = _time_penalty_for_cat(cat, p.index)
            if pen > 0:
                for d in inp.days:
                    penalty_terms.append(pen * x[(t_idx, cls, d, p.index)])

    for b in auto_blocks:
        cats = [tr.subject_category for tr in b.tracks]
        for p in teaching_periods:
            pen = sum(_time_penalty_for_cat(c, p.index) for c in cats)
            if pen > 0:
                for d in inp.days:
                    penalty_terms.append(pen * cb[(b.id, d, p.index)])

    for key, var in rot.items():
        r_obj, _, _ = rot_meta[key]
        p_idx = key[4]
        pen = _time_penalty_for_cat(r_obj.subject_category, p_idx)
        if pen > 0:
            penalty_terms.append(pen * var)

    # S3: Balance subject distribution evenly across week
    if weights.daily_balance > 0:
        num_days = len(inp.days)
        for cls, subj in sorted(all_class_subjects):
            total = cs_totals.get((cls, subj), 0)
            if total == 0:
                continue
            lo = total // num_days
            hi = (total + num_days - 1) // num_days
            for d in inp.days:
                day_parts = []
                for p in teaching_periods:
                    expr = _cs_slot_expr(cls, subj, d, p.index)
                    if not (isinstance(expr, int) and expr == 0):
                        day_parts.append(expr)
                if not day_parts:
                    continue
                day_sum = sum(day_parts)
                over = model.NewIntVar(0, slots_per_day, f"ov_{cls}_{subj}_{d}")
                model.Add(over >= day_sum - hi)
                penalty_terms.append(weights.daily_balance * over)
                if lo > 0:
                    under = model.NewIntVar(0, lo, f"un_{cls}_{subj}_{d}")
                    model.Add(under >= lo - day_sum)
                    penalty_terms.append(weights.daily_balance * under)

    # S4: Teacher fatigue guard
    limit = max(1, inp.max_consecutive_teacher_periods)
    teaching_indices = [p.index for p in teaching_periods]
    if weights.teacher_fatigue > 0 and len(teaching_indices) > limit:
        for pr in profiles:
            pk = pr.person_key
            p_pairs = person_pairs.get(pk, [])
            b_list = auto_blocks_for_person.get(pk, [])
            for d in inp.days:
                d_cap = person_effective_caps[pk][d]
                if d_cap <= limit:
                    continue
                for start_i in range(len(teaching_indices) - limit):
                    window = teaching_indices[start_i : start_i + limit + 1]
                    if not all(window[k + 1] == window[k] + 1 for k in range(len(window) - 1)):
                        continue
                    w_terms = [x[(ti, cls, d, w)] for ti, cls in p_pairs for w in window]
                    w_terms += [cb[(b.id, d, w)] for b in b_list for w in window]
                    for w in window:
                        w_terms += rot_by_p_slot.get((pk, d, w), [])
                    f_cnt = sum(len(fixed_p_slots.get((pk, d, w), [])) for w in window)
                    if not w_terms:
                        continue
                    streak = model.NewBoolVar(f"tf_{pk}_{d}_{window[0]}")
                    model.Add(streak >= sum(w_terms) + f_cnt - limit)
                    penalty_terms.append(weights.teacher_fatigue * streak)

    # S5: Same-period recurring slot consistency (e.g., Maths in P1 for 3–5 days/week)
    sp_cats = set(inp.time_rules.same_period_categories)
    if weights.same_period_consistency > 0 and sp_cats and inp.days:
        num_days = len(inp.days)
        min_d = max(1, min(int(inp.time_rules.same_period_min_days), int(inp.time_rules.same_period_max_days)))
        max_d = min(num_days, max(int(inp.time_rules.same_period_min_days), int(inp.time_rules.same_period_max_days)))
        cs_cats_lookup: Dict[Tuple[str, str], set] = {}
        for t_idx, cls in valid_pairs:
            cs_cats_lookup.setdefault((cls, inp.teachers[t_idx].subject), set()).add(inp.teachers[t_idx].subject_category)
        for b in active_blocks:
            for cls in dict.fromkeys(b.classes):
                if cls in class_set:
                    for tr in b.tracks:
                        cs_cats_lookup.setdefault((cls, tr.subject), set()).add(tr.subject_category)
        for r in rotation_rules:
            for cls in dict.fromkeys(r.classes):
                if cls in class_set:
                    cs_cats_lookup.setdefault((cls, r.subject_name), set()).add(r.subject_category)

        for cls, subj in sorted(all_class_subjects):
            total = cs_totals.get((cls, subj), 0)
            if total == 0 or not (cs_cats_lookup.get((cls, subj), set()) & sp_cats):
                continue
            anchors = []
            for p in teaching_periods:
                p_parts = []
                for d in inp.days:
                    expr = _cs_slot_expr(cls, subj, d, p.index)
                    if not (isinstance(expr, int) and expr == 0):
                        p_parts.append(expr)
                cnt_p = sum(p_parts) if p_parts else 0
                # Hard-nudged soft upper cap: never exceed max_d days in the same period
                if not isinstance(cnt_p, int):
                    over_max = model.NewIntVar(0, num_days, f"spov_{cls}_{subj}_{p.index}")
                    model.Add(over_max >= cnt_p - max_d)
                    penalty_terms.append(weights.same_period_consistency * over_max)
                if total >= min_d:
                    anc = model.NewBoolVar(f"anc_{cls}_{subj}_{p.index}")
                    anchors.append(anc)
                    if not isinstance(cnt_p, int):
                        short = model.NewIntVar(0, min_d, f"spsh_{cls}_{subj}_{p.index}")
                        model.Add(short >= min_d - cnt_p - num_days * (1 - anc))
                        penalty_terms.append(weights.same_period_consistency * short)
                    elif cnt_p < min_d:
                        penalty_terms.append(weights.same_period_consistency * (min_d - cnt_p) * anc)
            if anchors:
                model.Add(sum(anchors) == 1)

    if penalty_terms:
        model.Minimize(sum(penalty_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, float(inp.timeout_seconds))
    solver.parameters.num_search_workers = 8
    solver.parameters.random_seed = int(inp.random_seed)

    raw_status = solver.Solve(model)
    status_name = solver.StatusName(raw_status)
    solve_time = round(time.perf_counter() - t_start, 3)

    if raw_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        reasons: List[str] = []
        if raw_status == cp_model.INFEASIBLE:
            reasons = _diagnose_infeasibility_with_assumptions(
                inp, valid_pairs, teaching_periods, fixed_blocks, auto_blocks, rotation_rules, profiles, person_bounds
            )
            if not reasons:
                reasons = [
                    "No valid schedule satisfies all hard constraints simultaneously. "
                    "Try checking class totals, rotation rules, or increasing daily teaching periods."
                ]
        elif raw_status == cp_model.UNKNOWN:
            reasons = [f"Solver timed out after {inp.timeout_seconds:.0f}s. Try increasing the solve timeout."]
        return TimetableResult(
            status=status_name,
            solve_time=solve_time,
            objective_value=None,
            best_bound=None,
            diagnostics=diagnostics,
            person_target_splits=person_target_splits,
            person_effective_caps=person_effective_caps,
            infeasibility_reasons=reasons,
        )

    assignments: List[Assignment] = []
    period_map = {p.index: p for p in inp.periods}
    person_daily_loads: Dict[str, Dict[str, int]] = {pr.person_key: {d: 0 for d in inp.days} for pr in profiles}
    class_daily_loads: Dict[str, Dict[str, int]] = {c: {d: 0 for d in inp.days} for c in inp.classes}

    for (t_idx, cls, d, p_idx), var in x.items():
        if solver.Value(var) == 1:
            t = inp.teachers[t_idx]
            p = period_map[p_idx]
            assignments.append(Assignment(d, p_idx, p.label, p.time_range, cls, t.id, t.name, t.designation, t.subject, t.subject_category))
            person_daily_loads[t.person_key][d] += 1
            class_daily_loads[cls][d] += 1

    def _emit_block_slot(block: CombinedBlock, d: str, p_idx: int) -> None:
        p = period_map[p_idx]
        b_classes = [c for c in dict.fromkeys(block.classes) if c in class_set]
        seen_p_in_slot = set()
        for cls in b_classes:
            class_daily_loads[cls][d] += 1
            for tr in block.tracks:
                pk = tr.person_key
                assignments.append(
                    Assignment(
                        d, p_idx, p.label, p.time_range, cls,
                        tr.teacher_id, tr.teacher_name, tr.designation, tr.subject, tr.subject_category,
                        is_combined=True, combined_block_id=block.id, combined_block_name=block.name,
                        combined_classes=list(b_classes),
                    )
                )
                if pk not in seen_p_in_slot:
                    seen_p_in_slot.add(pk)
                    if pk in person_daily_loads:
                        person_daily_loads[pk][d] += 1

    for b in fixed_blocks:
        for d, p_idx in b.normalized_fixed_slots():
            _emit_block_slot(b, d, p_idx)
    for b in auto_blocks:
        for d in inp.days:
            for p in teaching_periods:
                if solver.Value(cb[(b.id, d, p.index)]) == 1:
                    _emit_block_slot(b, d, p.index)
    for key, var in rot.items():
        if solver.Value(var) == 1:
            _, _, cls, d, p_idx = key
            r_obj, entry, pr = rot_meta[key]
            p = period_map[p_idx]
            assignments.append(
                Assignment(
                    d, p_idx, p.label, p.time_range, cls,
                    pr.primary_teacher.id, pr.name, pr.designation, r_obj.subject_name, r_obj.subject_category,
                    is_rotation=True, rotation_sub_label=(entry.sub_label.strip() or None),
                )
            )
            person_daily_loads[pr.person_key][d] += 1
            class_daily_loads[cls][d] += 1

    teacher_daily_loads = {t.id: person_daily_loads[t.person_key] for t in inp.teachers}
    day_order = {d: i for i, d in enumerate(inp.days)}
    class_order = {c: i for i, c in enumerate(inp.classes)}
    assignments.sort(key=lambda a: (class_order.get(a.class_name, 999), day_order.get(a.day, 999), a.period_index, a.subject))

    violations, violation_counts = _evaluate_violations(inp, assignments, teaching_periods)
    unfilled_class_slots = {cls: max(0, total_class_capacity - class_total_demand[cls]) for cls in inp.classes}

    return TimetableResult(
        status=status_name,
        solve_time=solve_time,
        objective_value=round(solver.ObjectiveValue(), 2) if penalty_terms else 0.0,
        best_bound=round(solver.BestObjectiveBound(), 2) if penalty_terms else 0.0,
        assignments=assignments,
        diagnostics=diagnostics,
        violations=violations,
        violation_counts=violation_counts,
        teacher_daily_loads=teacher_daily_loads,
        person_daily_loads=person_daily_loads,
        person_target_splits=person_target_splits,
        person_effective_caps=person_effective_caps,
        class_daily_loads=class_daily_loads,
        unfilled_class_slots=unfilled_class_slots,
    )
