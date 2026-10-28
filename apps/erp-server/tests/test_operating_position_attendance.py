from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from modules.annotation.use_cases.operations.aggregation import OutputInput


def grouped(rows, people, issues=()):
    from modules.annotation.use_cases.operations.position_attendance import position_attendance

    facts = {
        row.source_id: SimpleNamespace(person_id=person)
        for row, person in zip(rows, people, strict=True)
    }
    return position_attendance(rows, facts, issues)


def row(pk, role, hours, **kwargs):
    return OutputInput(
        pk,
        date(2026, 10, 23),
        "internal",
        role=role,
        attendance_hours=Decimal(hours) if hours is not None else None,
        **kwargs,
    )


def test_real_positions_are_not_collapsed_and_people_are_deduplicated():
    result = grouped(
        [
            row(1, "代理PM", "8", work_type="标注"),
            row(2, "代理PM", "4", work_type="质检"),
            row(3, "项目助理", "6"),
            row(4, "新设岗位", "2"),
        ],
        [10, 10, 11, 12],
    )
    positions = {item["position_name"]: item for item in result}
    assert set(positions) == {"代理PM", "项目助理", "新设岗位"}
    assert positions["代理PM"]["person_count"] == 1
    assert positions["代理PM"]["attendance_hours"] == "12"
    assert positions["代理PM"]["attendance_days"] == "1.5"
    assert positions["代理PM"]["complete"] is True


def test_missing_or_stale_hours_are_not_zero_and_valid_zero_is_preserved():
    item = grouped(
        [
            row(1, "项目经理", "0"),
            row(2, "项目经理", None),
            row(3, "项目经理", "99", issues=("stale:output_fact",)),
        ],
        [10, 11, 12],
    )[0]
    assert item["attendance_hours"] == item["attendance_days"] == "0"
    assert item["known_count"] == 1 and item["missing_count"] == 2
    assert item["complete"] is False


def test_unlinked_people_never_take_a_source_role_as_verified_position():
    item = grouped([row(1, "项目经理", "8")], [None])[0]
    assert item["position_name"] is None
    assert item["person_count"] == 0 and item["missing_count"] == 1
    assert item["complete"] is False
    assert "missing:current_role" in [issue["code"] for issue in item["issues"]]


def test_sync_coverage_marks_known_attendance_partial_but_does_not_hide_it():
    item = grouped([row(1, "项目经理", "8")], [10], ("incomplete:output_date_coverage",))[0]
    assert item["attendance_days"] == "1"
    assert item["complete"] is False
    assert item["missing_count"] == 0
