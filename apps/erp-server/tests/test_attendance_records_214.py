from datetime import date

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from tests.granular_helpers import grant_operation

from modules.hr import services as hr
from modules.integration import services
from modules.integration.feishu.attendance_forms import LEAVE_CODE, OVERTIME_CODE
from modules.integration.models import (
    ApprovalDisplayMetadata,
    FeishuPersonalAttendanceRead,
    FeishuPersonMapping,
)
from test_hr_display import allow, event, map_person
from test_hr_display import roster as hr_display_roster  # noqa: F401 -- fixture
from test_sync_queries import sync_roster  # noqa: F401 -- fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def roster(request, settings):
    r = request.getfixturevalue("hr_display_roster")
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID = r.config.app_id
    settings.FEISHU_HR_APP_SECRET = "synthetic-secret"
    return r


def attendance_record(r, *, key, state="APPROVED", person=None, code=LEAVE_CODE):
    person = person or r.person
    mapping = FeishuPersonMapping.objects.filter(person=person, app_id=r.config.app_id).first()
    if mapping is None:
        mapping = map_person(r, person, open_id=f"ou_person{person.pk}")
    source = event(r, instance=key, approval_code=code, state=state)
    return ApprovalDisplayMetadata.objects.create(
        config=r.config,
        config_version=r.config.version,
        instance_code=key,
        approval_code=code,
        source_event=source,
        source_event_version=source.event_version,
        person_mapping=mapping,
        mapping_version=mapping.version,
        status="READ",
        read_at=timezone.now(),
        outing_fields={
            "feishu_status": state,
            "leave_type": "事假",
            "start_at": "2026-11-30T09:00:00+08:00",
            "end_at": "2026-12-02T18:00:00+08:00",
            "duration": "24",
            "duration_unit": "HOUR",
        },
    )


@pytest.mark.parametrize("code", [LEAVE_CODE, OVERTIME_CODE])
def test_hr_lists_use_actual_intersection_and_return_cross_month_instance_once(roster, code):
    r = roster
    allow(r)
    attendance_record(r, key="cross-month", code=code)
    kind = "LEAVE" if code == LEAVE_CODE else "OVERTIME"
    for start, end in [
        (date(2026, 11, 1), date(2026, 11, 30)),
        (date(2026, 12, 1), date(2026, 12, 1)),
        (date(2026, 11, 1), date(2026, 12, 31)),
    ]:
        result = services.approval_display_page(
            r.actor, approval_type=kind, occurred_from=start, occurred_to=end
        )
        assert result["count"] == 1
        assert result["items"][0]["form_detail"]["end_at"] == "2026-12-02T18:00:00+08:00"
    assert (
        services.approval_display_page(
            r.actor,
            approval_type=kind,
            occurred_from=date(2026, 12, 3),
            occurred_to=date(2026, 12, 31),
        )["count"]
        == 0
    )


def test_person_tab_only_returns_own_current_effective_approvals_without_hr_approval_grant(roster):
    r = roster
    grant_operation(r.person, "hr.view_people", "self")
    first = attendance_record(r, key="own-passed")
    attendance_record(r, key="own-second-same-day")
    attendance_record(r, key="own-pending", state="PENDING")
    attendance_record(r, key="own-rejected", state="REJECTED")
    attendance_record(r, key="own-canceled", state="CANCELED")
    attendance_record(r, key="other-passed", person=r.outsider)
    query = {"kind": "LEAVE", "date_from": date(2026, 12, 1), "date_to": date(2026, 12, 1)}
    result = hr.attendance_approval_records(r.actor, r.person.pk, **query)
    assert result["count"] == 2
    assert {row["person_id"] for row in result["items"]} == {r.person.pk}
    with pytest.raises(PermissionDenied):
        hr.attendance_approval_records(r.actor, r.outsider.pk, **query)
    with pytest.raises(PermissionDenied):
        services.approval_display_page(r.actor)
    revoked = event(
        r, instance="own-passed", version=200, state="REVERTED", approval_code=LEAVE_CODE
    )
    first.source_event = revoked
    first.source_event_version = 200
    first.outing_fields["feishu_status"] = "REVERTED"
    first.save()
    assert hr.attendance_approval_records(r.actor, r.person.pk, **query)["count"] == 1


def test_daily_range_combines_months_and_never_returns_other_person(roster, settings):
    r = roster
    settings.FEISHU_PERSONAL_ATTENDANCE = {"enabled": True}
    grant_operation(r.person, "hr.view_people", "self")
    for person in (r.person, r.outsider):
        for month, day in [(date(2026, 11, 1), "2026-11-30"), (date(2026, 12, 1), "2026-12-01")]:
            FeishuPersonalAttendanceRead.objects.create(
                person=person,
                month=month,
                state="SUCCESS",
                attempted_at=timezone.now(),
                read_at=timezone.now(),
                daily=[{"date": day, "values": {"hours": "8"}}],
            )
    query = {"date_from": date(2026, 11, 30), "date_to": date(2026, 12, 1)}
    result = hr.attendance_daily_records(r.actor, r.person.pk, **query)
    assert [row["date"] for row in result["daily"]] == ["2026-11-30", "2026-12-01"]
    with pytest.raises(PermissionDenied):
        hr.attendance_daily_records(r.actor, r.outsider.pk, **query)
