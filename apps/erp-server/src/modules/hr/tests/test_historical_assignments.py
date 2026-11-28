"""历史材料补录的正常入口、缺项保留、并发版本及授权回归。"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.db import close_old_connections
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_organization_assignment_api as auth_tests
from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.historical_assignment_schemas import HistoricalAssignmentPage
from modules.hr.models import EmploymentAssignment, PersonnelChange
from modules.organization.models import WorkLocation

from . import test_company_assignment as assignments

pytestmark = pytest.mark.django_db
_roster = pytest.fixture(name="roster")(assignments.roster.__wrapped__)
_admin_client = pytest.fixture(name="admin_client")(auth_tests.admin_client.__wrapped__)


def history_data(r, **changes):
    location = WorkLocation.objects.create(
        code="history-location",
        name="历史办公区",
        status="ABANDONED",
        validity_mode="ALWAYS_DISABLED",
        creation_key=uuid4(),
        created_by=r.actor,
    )
    snapshot = {
        "department": {"id": r.first.pk, "name": "原部门名称"},
        "position": {"id": r.position.pk, "name": "原岗位名称"},
        "work_location": {"id": location.pk, "name": "原办公地点"},
        "manager": {"id": r.manager.pk, "name": "原直属经理"},
    }
    today = timezone.localdate()
    return {
        "source_reference": "approved-history-001",
        "evidence_reference": "纸质任职证明档案-001",
        "effective_from": today - timedelta(days=60),
        "effective_to": today - timedelta(days=31),
        "before": snapshot,
        "after": snapshot,
        "reason": "依据人事原始任职材料补齐缺段",
        "expected_assignment_version": 0,
        **changes,
    }


def test_valid_history_uses_old_names_and_preserves_current_assignment(roster):
    r = roster
    data = history_data(r, expected_assignment_version=1)
    current = assignments.change(r)
    result = services.save_historical_assignment(r.actor, r.person.pk, data)
    assert result["status"] == "APPLIED" and result["review_issues"] == []
    history = EmploymentAssignment.objects.get(pk=result["assignment_id"])
    assert history.department_name_snapshot == "原部门名称"
    assert history.work_location_name_snapshot == "原办公地点"
    assert history.status == "CLOSED" and history.source_change_id == result["id"]
    assert history.employment_type == "" and history.job_level == ""
    current.refresh_from_db()
    r.person.refresh_from_db()
    assert current.status == "ACTIVE" and current.effective_to is None
    assert r.person.organization_id == r.first.pk and r.person.assignment_version == 2
    receipt = BusinessOperation.objects.get(action="assignment.history_saved")
    assert receipt.after["before"] == receipt.after["after"]
    assert receipt.after["evidence_reference"] == data["evidence_reference"]
    HistoricalAssignmentPage.model_validate(services.historical_assignments(r.actor, r.person.pk))


def test_same_source_replay_reuses_assignment_and_audit(roster):
    data = history_data(roster)
    first = services.save_historical_assignment(roster.actor, roster.person.pk, data)
    second = services.save_historical_assignment(roster.actor, roster.person.pk, data)
    assert first == second
    assert PersonnelChange.objects.count() == EmploymentAssignment.objects.count() == 1
    assert BusinessOperation.objects.filter(action="assignment.history_saved").count() == 1


def test_real_session_http_preserves_period_and_both_snapshots(admin_client, roster):
    data = history_data(roster)
    data["before"]["department"] = {"id": roster.second.pk, "name": "变动前旧部门"}
    # Before and after are separate source facts, even when the source initially matched.
    data["after"] = {**data["after"], "department": {"id": roster.first.pk, "name": "变动后旧部门"}}
    path = f"/api/v1/hr/people/{roster.person.pk}/historical-assignments"
    response = admin_client.post(path, data, content_type="application/json")
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["status"] == "APPLIED"
    assert result["effective_from"] == data["effective_from"].isoformat()
    page = admin_client.get(path)
    assert page.status_code == 200
    assert page.json()["items"][0]["evidence_reference"] == "纸质任职证明档案-001"
    detail = services.personnel_change_detail(roster.actor, result["id"])
    assert detail["before"]["department_name"] == "变动前旧部门"
    assert detail["after"]["department_name"] == "变动后旧部门"
    options = admin_client.get(
        f"/api/v1/hr/people/{roster.person.pk}/historical-assignment-options",
        {"kind": "department"},
    )
    assert options.status_code == 200
    assert {item["id"] for item in options.json()} == {roster.first.pk, roster.second.pk}


@pytest.mark.parametrize(
    "missing", ["effective_from", "effective_to", "evidence_reference", "after"]
)
def test_incomplete_material_is_saved_for_review_without_inventing_history(roster, missing):
    data = history_data(roster)
    data.pop(missing)
    result = services.save_historical_assignment(roster.actor, roster.person.pk, data)
    assert result["status"] == "REVIEW_REQUIRED" and result["review_issues"]
    assert result["assignment_id"] is None and not EmploymentAssignment.objects.exists()
    assert result["source_reference"] == data["source_reference"]


def test_overlap_retains_material_and_existing_period(roster):
    r = roster
    data = history_data(r)
    existing = EmploymentAssignment.objects.create(
        person=r.person,
        organization=r.first,
        effective_from=data["effective_from"],
        effective_to=data["effective_to"],
        status="CLOSED",
    )
    result = services.save_historical_assignment(r.actor, r.person.pk, data)
    assert result["status"] == "REVIEW_REQUIRED"
    assert "与已有任职期间重叠，需核对来源及日期" in result["review_issues"]
    existing.refresh_from_db()
    assert existing.effective_to == data["effective_to"]
    assert EmploymentAssignment.objects.count() == 1


def test_confirmed_first_assignment_keeps_absent_before_separate_from_unknown(roster):
    data = history_data(roster, before=None)
    result = services.save_historical_assignment(roster.actor, roster.person.pk, data)
    assert result["status"] == "APPLIED" and result["before"] is None
    detail = services.personnel_change_detail(roster.actor, result["id"])
    assert detail["before"]["department_id"] is None
    assert detail["after"]["department_name"] == "原部门名称"


def test_first_assignment_declaration_conflicting_with_older_history_requires_review(roster):
    data = history_data(roster, before=None)
    EmploymentAssignment.objects.create(
        person=roster.person,
        organization=roster.first,
        status="CLOSED",
        effective_from=data["effective_from"] - timedelta(days=30),
        effective_to=data["effective_from"] - timedelta(days=1),
    )
    result = services.save_historical_assignment(roster.actor, roster.person.pk, data)
    assert result["status"] == "REVIEW_REQUIRED" and result["assignment_id"] is None
    assert "已有更早任职段，请核对首次任职依据" in result["review_issues"]


def test_correction_requires_both_versions_and_records_before_after(roster):
    r = roster
    data = history_data(r)
    first = services.save_historical_assignment(r.actor, r.person.pk, data)
    corrected = {
        **data,
        "reason": "核对材料后更正历史日期",
        "effective_to": data["effective_to"] - timedelta(days=1),
    }
    with pytest.raises(HttpError, match="当前版本"):
        services.save_historical_assignment(r.actor, r.person.pk, corrected)
    corrected.update(expected_record_version=1)
    with pytest.raises(HttpError, match="任职记录已变化"):
        services.save_historical_assignment(r.actor, r.person.pk, corrected)
    corrected.update(expected_assignment_version=1)
    second = services.save_historical_assignment(r.actor, r.person.pk, corrected)
    assert second["assignment_id"] == first["assignment_id"] and second["record_version"] == 2
    audit = BusinessOperation.objects.filter(action="assignment.history_saved").latest("pk")
    assert audit.before["effective_to"] != audit.after["effective_to"]


def test_ordinary_assignment_permission_cannot_import_history(roster, settings):
    actor, person = create_ready_actor(settings, suffix="history-viewer")
    grant_operation(person, "hr.view_people")
    grant_operation(person, "hr.view_assignment_history")
    grant_operation(person, "hr.change_primary_assignment")
    data = history_data(roster)
    with pytest.raises(PermissionDenied):
        services.save_historical_assignment(actor, roster.person.pk, data)
    operation = grant_operation(person, "hr.import_assignment_history")
    result = services.save_historical_assignment(actor, roster.person.pk, data)
    assert result["status"] == "APPLIED"
    operation.is_active = False
    operation.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.save_historical_assignment(actor, roster.person.pk, data)


def test_import_does_not_expand_person_visibility(roster, settings):
    actor, person = create_ready_actor(settings, suffix="history-self")
    grant_operation(person, "hr.view_people", scope="self")
    grant_operation(person, "hr.import_assignment_history")
    with pytest.raises(Http404):
        services.save_historical_assignment(actor, roster.person.pk, history_data(roster))


def test_manager_choices_obey_person_read_scope(roster, settings):
    actor, person = create_ready_actor(settings, suffix="history-manager-scope")
    attach_company_fixture(person)
    grant_operation(person, "hr.view_people", scope="self")
    grant_operation(person, "hr.import_assignment_history")
    assert services.historical_assignment_options(actor, person.pk, kind="manager") == []


@pytest.mark.parametrize("period", ["reversed", "future"])
def test_invalid_period_cannot_write(roster, period):
    data = history_data(roster)
    if period == "reversed":
        data["effective_to"] = data["effective_from"] - timedelta(days=1)
    else:
        data["effective_to"] = timezone.localdate() + timedelta(days=1)
    with pytest.raises(HttpError) as caught:
        services.save_historical_assignment(roster.actor, roster.person.pk, data)
    assert caught.value.status_code == 422
    assert not PersonnelChange.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_source_reuses_one_historical_segment(roster):
    data = history_data(roster)
    gate = Barrier(2)

    def save():
        close_old_connections()
        try:
            gate.wait(timeout=10)
            return services.save_historical_assignment(roster.actor, roster.person.pk, data)["id"]
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: save(), range(2)))
    assert results[0] == results[1]
    assert PersonnelChange.objects.count() == EmploymentAssignment.objects.count() == 1
    assert BusinessOperation.objects.filter(action="assignment.history_saved").count() == 1
