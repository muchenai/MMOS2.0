from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone

from modules.annotation import models, services
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


def _member(project, person, joined_at):
    return models.ProjectMember.objects.create(
        project=project,
        member_type="INTERNAL",
        person=person,
        project_role="标注员",
        work_type="标注",
        joined_at=joined_at,
        status="ACTIVE",
        name_snapshot=person.name,
        employee_no_snapshot=person.employee_no,
    )


def test_resignation_ends_all_current_memberships_and_is_idempotent(output_fixture):
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.save(update_fields=["is_legacy", "project_origin"])
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    second = models.Project.objects.create(
        project_code="OUT-2",
        project_name="Output 2",
        customer=fixture.project.customer,
        pm=fixture.person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    effective_at = datetime(2026, 11, 20, tzinfo=ZoneInfo("Asia/Shanghai"))
    first_member = _member(
        fixture.project, fixture.person, datetime(2026, 11, 1, tzinfo=effective_at.tzinfo)
    )
    second_member = _member(
        second, fixture.person, datetime(2026, 11, 2, tzinfo=effective_at.tzinfo)
    )

    ended = services.end_person_project_members(
        actor=fixture.actor,
        person_id=fixture.person.pk,
        effective_at=effective_at,
        source_change_id=17,
    )
    assert {row["project_member_id"] for row in ended} == {first_member.pk, second_member.pk}
    assert set(
        models.ProjectMember.objects.filter(person=fixture.person).values_list("status", flat=True)
    ) == {"EXITED"}
    assert set(
        models.ProjectMember.objects.filter(person=fixture.person).values_list(
            "exited_at", flat=True
        )
    ) == {effective_at}

    again = services.end_person_project_members(
        actor=fixture.actor,
        person_id=fixture.person.pk,
        effective_at=effective_at,
        source_change_id=17,
    )
    assert again == []
    assert len(services.project_personnel(fixture.actor, fixture.project.pk)) == 1
    assert not any(
        row["current_member"]
        for row in services.project_personnel(fixture.actor, fixture.project.pk)
    )


def test_project_person_associations_mark_ended_members_as_historical(output_fixture):
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.save(update_fields=["is_legacy", "project_origin"])
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    worker = Person.objects.create(employee_no="HISTORY-PERSON", name="历史项目人员")
    member = _member(
        fixture.project,
        worker,
        datetime(2026, 11, 1, tzinfo=ZoneInfo("Asia/Shanghai")),
    )
    member.status = "EXITED"
    member.exited_at = datetime(2026, 11, 20, tzinfo=ZoneInfo("Asia/Shanghai"))
    member.save(update_fields=["status", "exited_at"])

    rows = services.person_project_associations(fixture.actor, worker.pk)
    row = next(item for item in rows if item["project_id"] == fixture.project.pk)
    assert row["membership_status"] == "HISTORICAL"
    assert row["roles"] == []


def test_project_end_closes_current_members_and_keeps_history(output_fixture):
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.save(update_fields=["is_legacy", "project_origin"])
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    joined_at = datetime(2026, 11, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    member = _member(fixture.project, fixture.person, joined_at)
    effective_at = datetime(2026, 11, 20, tzinfo=joined_at.tzinfo)

    ended = services.end_project_members(
        actor=fixture.actor,
        project_id=fixture.project.pk,
        effective_at=effective_at,
        source="project_status:OPERATING->CLOSED",
    )
    assert [row["project_member_id"] for row in ended] == [member.pk]
    member.refresh_from_db()
    assert member.status == "EXITED"
    assert member.exited_at == effective_at
    assert (
        services.end_project_members(
            actor=fixture.actor,
            project_id=fixture.project.pk,
            effective_at=effective_at,
            source="project_status:OPERATING->CLOSED",
        )
        == []
    )

    fixture.project.status = "CLOSED"
    fixture.project.save(update_fields=["status"])
    rows = services.project_personnel(fixture.actor, fixture.project.pk)
    historical = next(row for row in rows if row["key"] == f"person:{fixture.person.pk}")
    assert historical["current_member"] is False
    association = next(
        row
        for row in services.person_project_associations(fixture.actor, fixture.person.pk)
        if row["project_id"] == fixture.project.pk
    )
    assert association["membership_status"] == "HISTORICAL"


def test_training_registration_creates_one_project_member_and_handles_terminal_project(
    output_fixture,
):
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.save(update_fields=["is_legacy", "project_origin"])
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    joined_at = timezone.now()

    member = services.ensure_person_project_member(
        actor=fixture.actor,
        person_id=fixture.person.pk,
        project_id=fixture.project.pk,
        effective_at=joined_at,
        source="test.training_registration",
    )
    repeated = services.ensure_person_project_member(
        actor=fixture.actor,
        person_id=fixture.person.pk,
        project_id=fixture.project.pk,
        effective_at=joined_at,
        source="test.training_registration",
    )

    assert member.pk == repeated.pk
    assert models.ProjectMember.objects.filter(
        project=fixture.project, person=fixture.person, status="ACTIVE"
    ).count() == 1

    fixture.project.status = "CLOSED"
    fixture.project.save(update_fields=["status"])
    other = Person.objects.create(employee_no="TERMINAL-TRAINING", name="终态培训人员")
    terminal = services.ensure_person_project_member(
        actor=fixture.actor,
        person_id=other.pk,
        project_id=fixture.project.pk,
        effective_at=joined_at,
        source="test.training_registration",
    )
    assert terminal.status == "EXITED"
    assert terminal.exited_at == joined_at


def test_terminal_project_owner_is_historical(output_fixture):
    fixture = output_fixture
    fixture.project.is_legacy = False
    fixture.project.project_origin = "HISTORICAL_IMPORT"
    fixture.project.status = "CLOSED"
    fixture.project.save(update_fields=["is_legacy", "project_origin", "status"])
    fixture.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )

    row = next(
        item
        for item in services.person_project_associations(fixture.actor, fixture.person.pk)
        if item["project_id"] == fixture.project.pk
    )
    assert row["roles"] == ["项目负责人"]
    assert row["membership_status"] == "HISTORICAL"
