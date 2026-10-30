"""Attendance from daily project facts, grouped by the linked HR person's position."""

from fractions import Fraction

from .aggregation import number
from .recalculation import issue_message


def position_attendance(rows, facts, source_issues):
    from .sources import amount_text

    groups = {}
    for row in rows:
        if row.source_kind == "external":
            continue
        person_id = getattr(facts[row.source_id], "person_id", None)
        position = row.role if person_id else None
        group = groups.setdefault(
            position,
            {"people": set(), "hours": [], "missing": 0, "issues": set(source_issues)},
        )
        if person_id:
            group["people"].add(person_id)
        hours = number(row.attendance_hours, "attendance_hours")
        codes = set((*row.issues, *hours.issues))
        if not position:
            codes.add("missing:current_role")
        if row.source_kind not in {"internal", "external"}:
            codes.add("unknown:source_kind")
        group["issues"].update(codes)
        group["missing"] += bool(codes)
        # Missing identity is shown separately, never assigned to a guessed role.
        # Stale source attempts cannot contribute to a known attendance subtotal.
        if hours.value is not None and not hours.issues and not row.issues:
            group["hours"].append(hours.value)
    result = []
    for position, group in sorted(
        groups.items(), key=lambda item: (item[0] is None, item[0] or "")
    ):
        hours = sum(group["hours"], Fraction(0)) if group["hours"] else None
        result.append(
            {
                "position_name": position,
                "person_count": len(group["people"]),
                "attendance_hours": amount_text(hours),
                "attendance_days": amount_text(hours / 8) if hours is not None else None,
                "known_count": len(group["hours"]),
                "missing_count": group["missing"],
                "complete": not group["issues"],
                "issues": [
                    {"code": code, "message": issue_message(code)}
                    for code in sorted(group["issues"])
                ],
            }
        )
    return result
