"""组织初版验收：真实模型和公开服务，合成身份仅用于Pytest库。"""

from datetime import date
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity
from modules.organization import services
from modules.organization.models import Organization, Position
from modules.organization.types import PositionCommand

from .test_company_resources import roster as roster

pytestmark = pytest.mark.django_db


def department_data(r, **changes):
    return (
        dict(
            name="开发部",
            company_id=r.company.pk,
            parent_id=r.company.pk,
            status="ACTIVE",
            sort_order=2,
            remarks="测试资料",
            manager_user_id=None,
            idempotency_key=uuid4(),
        )
        | changes
    )


def position_data(r, department, **changes):
    return (
        dict(
            name="后端开发",
            company_id=r.company.pk,
            department_id=department.pk,
            status="ACTIVE",
            default_manager_id=None,
            validity_mode="ALWAYS_ENABLED",
            valid_from=None,
            valid_until=None,
            idempotency_key=uuid4(),
        )
        | changes
    )


def test_department_create_retry_metadata_and_duplicate(roster):
    r = roster
    payload = department_data(r)
    first = services.save_department_profile(r.actor, payload)
    again = services.save_department_profile(r.actor, payload)
    assert first.pk == again.pk and first.sort_order == 2 and first.remarks == "测试资料"
    with pytest.raises(HttpError) as exc:
        services.save_department_profile(r.actor, department_data(r, name=" 开发部 "))
    assert exc.value.status_code == 409
    assert Organization.objects.filter(company=r.company, organization_name="开发部").count() == 1


def test_department_edit_requires_version_and_keeps_id(roster):
    r = roster
    data = department_data(r)
    row = services.save_department_profile(r.actor, data)
    version = row.version
    updated = services.save_department_profile(
        r.actor,
        data | dict(idempotency_key=None, expected_version=version, remarks="已核对"),
        department_id=row.pk,
    )
    assert updated.pk == row.pk and updated.remarks == "已核对"
    with pytest.raises(HttpError) as exc:
        services.save_department_profile(
            r.actor, data | dict(expected_version=version), department_id=row.pk
        )
    assert exc.value.status_code == 409


def test_manager_account_is_not_employee_current_manager(roster):
    r = roster
    r.person.company = r.company
    r.person.save(update_fields=["company"])
    row = services.save_department_profile(r.actor, department_data(r, manager_user_id=r.actor.pk))
    assert row.manager_user_id == r.actor.pk
    r.person.refresh_from_db()
    assert r.person.manager_id is None


def test_foreign_company_manager_rejected_without_partial_create(roster):
    r = roster
    with pytest.raises(HttpError) as exc:
        services.save_department_profile(r.actor, department_data(r, manager_user_id=r.actor.pk))
    assert exc.value.status_code == 422
    assert not Organization.objects.filter(company=r.company, organization_name="开发部").exists()


def test_position_same_department_unique_other_department_allowed_and_retry(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    data = position_data(r, d)
    first = services.save_position_profile(r.actor, data)
    assert services.save_position_profile(r.actor, data).pk == first.pk
    with pytest.raises(HttpError) as exc:
        services.save_position_profile(r.actor, position_data(r, d, name=" 后端开发 "))
    assert exc.value.status_code == 409
    other = services.save_department_profile(r.actor, department_data(r, name="IT部"))
    assert services.save_position_profile(r.actor, position_data(r, other)).pk != first.pk
    assert first.organization_id is None  # 不把历史部门字段当成新归属。


def test_position_date_boundaries_and_disabled_status(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    p = services.save_position_profile(
        r.actor,
        position_data(
            r,
            d,
            validity_mode="DATE_RANGE",
            valid_from=date(2026, 11, 10),
            valid_until=date(2026, 11, 20),
        ),
    )
    assert services.position_is_selectable(p, date(2026, 11, 10))
    assert services.position_is_selectable(p, date(2026, 11, 20))
    assert not services.position_is_selectable(p, date(2026, 11, 21))
    p.status = "INACTIVE"
    assert not services.position_is_selectable(p, date(2026, 11, 15))


def test_invalid_position_dates_do_not_leave_skeleton(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    with pytest.raises(HttpError) as exc:
        services.save_position_profile(
            r.actor,
            position_data(
                r,
                d,
                validity_mode="DATE_RANGE",
                valid_from=date(2026, 11, 20),
                valid_until=date(2026, 11, 10),
            ),
        )
    assert exc.value.status_code == 422
    assert not Position.objects.filter(company=r.company).exists()


def test_position_default_manager_does_not_change_person(roster):
    r = roster
    r.person.company = r.company
    r.person.save(update_fields=["company"])
    d = services.save_department_profile(r.actor, department_data(r))
    p = services.save_position_profile(r.actor, position_data(r, d, default_manager_id=r.person.pk))
    assert p.default_manager_id == r.person.pk
    r.person.refresh_from_db()
    assert r.person.manager_id is None


def test_referenced_position_cannot_move_or_delete(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    data = position_data(r, d)
    p = services.save_position_profile(r.actor, data)
    r.person.position = p
    r.person.save(update_fields=["position"])
    other = services.save_department_profile(r.actor, department_data(r, name="IT部"))
    with pytest.raises(HttpError) as exc:
        services.save_position_profile(
            r.actor,
            data | dict(department_id=other.pk, expected_version=p.version),
            position_id=p.pk,
        )
    assert exc.value.status_code == 409
    grant_operation(r.person, "organization.delete_position")
    with pytest.raises(HttpError) as exc:
        services.delete_structure_resource(
            r.actor, {"expected_version": p.version}, kind="position", object_id=p.pk
        )
    assert exc.value.status_code == 409
    p.refresh_from_db()
    assert p.department_id == d.pk and p.deleted_at is None


def test_referenced_unassigned_position_can_receive_initial_department(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    p = services.save_position(
        r.actor,
        PositionCommand("待回填岗位", r.company.pk, expected_version=None),
    )
    r.person.position = p
    r.person.save(update_fields=["position"])

    saved = services.save_position_profile(
        r.actor,
        position_data(r, d, name=p.position_name, expected_version=p.version),
        position_id=p.pk,
    )

    assert saved.department_id == d.pk


def test_delete_independent_permission_and_children_protection(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    with pytest.raises(PermissionDenied):
        services.delete_structure_resource(
            r.actor, {"expected_version": d.version}, kind="department", object_id=d.pk
        )
    grant_operation(r.person, "organization.delete_department")
    services.save_department_profile(r.actor, department_data(r, name="开发一组", parent_id=d.pk))
    with pytest.raises(HttpError) as exc:
        services.delete_structure_resource(
            r.actor, {"expected_version": d.version}, kind="department", object_id=d.pk
        )
    assert exc.value.status_code == 409


def test_unreferenced_deletion_blocks_create_replay(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    data = position_data(r, d)
    p = services.save_position_profile(r.actor, data)
    grant_operation(r.person, "organization.delete_position")
    assert services.delete_structure_resource(
        r.actor, {"expected_version": p.version}, kind="position", object_id=p.pk
    ) == {"deleted": True}
    assert p.pk not in [x.pk for x in services.list_positions(r.actor)]
    with pytest.raises(HttpError):
        services.save_position_profile(r.actor, data)


def test_profile_audit_failure_rolls_back(roster, monkeypatch):
    r = roster

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.organization.use_cases.foundation.audit.record_business_operation", fail
    )
    with pytest.raises(RuntimeError):
        services.save_department_profile(r.actor, department_data(r))
    assert not Organization.objects.filter(company=r.company, organization_name="开发部").exists()


def client_for(actor):
    client = Client()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    return client


def test_http_profiles_and_legacy_post_cannot_skip_department(roster):
    r = roster
    c = client_for(r.actor)
    data = department_data(r)
    data["idempotency_key"] = str(data["idempotency_key"])
    response = c.post(
        "/api/v1/organization/structure/departments", data, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    d = Organization.objects.get(pk=response.json()["organization_id"])
    pos = position_data(r, d)
    pos["idempotency_key"] = str(pos["idempotency_key"])
    response = c.post("/api/v1/organization/positions", pos, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["department_id"] == d.pk
    assert (
        c.post(
            "/api/v1/organization/positions",
            dict(name="绕过", company_id=r.company.pk),
            content_type="application/json",
        ).status_code
        == 422
    )
    assert (
        Client()
        .get("/api/v1/organization/structure/manager-options", {"company_id": r.company.pk})
        .status_code
        == 401
    )


def test_manager_options_do_not_expose_sensitive_fields(roster):
    r = roster
    r.person.company = r.company
    r.person.save(update_fields=["company"])
    d = services.save_department_profile(r.actor, department_data(r))
    rows = services.manager_options(r.actor, company_id=r.company.pk, department_id=d.pk)
    assert set(rows[0]) == {"person_id", "employee_no", "name", "user_id"}
    assert rows[0]["user_id"] == r.actor.pk


def test_initialization_preview_stale_reject_and_repeat(roster):
    r = roster
    preview = services.initialize_department_structure(r.actor, company_id=r.company.pk)
    assert len(preview["items"]) == 23 and not preview["applied"]
    assert not Organization.objects.filter(company=r.company).exists()
    with pytest.raises(HttpError):
        services.initialize_department_structure(
            r.actor, company_id=r.company.pk, apply=True, fingerprint="0" * 64
        )
    services.initialize_department_structure(
        r.actor, company_id=r.company.pk, apply=True, fingerprint=preview["fingerprint"]
    )
    second = services.initialize_department_structure(r.actor, company_id=r.company.pk)
    assert all(item["action"] == "KEEP" for item in second["items"])
    services.initialize_department_structure(
        r.actor, company_id=r.company.pk, apply=True, fingerprint=second["fingerprint"]
    )
    assert Organization.objects.filter(company=r.company).count() == 23


def test_initialization_does_not_merge_existing_names(roster):
    r = roster
    services.save_department_profile(r.actor, department_data(r, name="总经办"))
    preview = services.initialize_department_structure(r.actor, company_id=r.company.pk)
    assert preview["items"][0]["action"] == "REVIEW_REQUIRED"
    with pytest.raises(HttpError):
        services.initialize_department_structure(
            r.actor, company_id=r.company.pk, apply=True, fingerprint=preview["fingerprint"]
        )
    assert Organization.objects.filter(company=r.company).count() == 1


def test_manager_relation_checks_current_account_and_person(roster):
    r = roster
    r.person.company = r.company
    r.person.save(update_fields=["company"])
    row = services.save_department_profile(r.actor, department_data(r, manager_user_id=r.actor.pk))
    assert services.is_department_manager(r.actor, row.pk)
    r.person.employment_status = "LEFT"
    r.person.save(update_fields=["employment_status"])
    assert not services.is_department_manager(r.actor, row.pk)


def test_database_blocks_whitespace_duplicate_names(roster):
    from django.db import IntegrityError, transaction

    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    with pytest.raises(IntegrityError), transaction.atomic():
        Organization.objects.create(
            organization_code="space-duplicate",
            organization_name=" 开发部 ",
            organization_type="DEPARTMENT",
            parent=r.company,
            company=r.company,
        )
    services.save_position_profile(r.actor, position_data(r, d))
    with pytest.raises(IntegrityError), transaction.atomic():
        Position.objects.create(
            position_code="space-position",
            position_name=" 后端开发 ",
            department=d,
            company=r.company,
        )


def test_preflight_is_readonly_and_reports_pending_positions(roster):
    import io
    import json

    from django.core.management import call_command

    r = roster
    Position.objects.create(
        position_code="unconfirmed-old", position_name="旧岗位", company=r.company
    )
    before = BusinessOperation.objects.count()
    output = io.StringIO()
    call_command("check_organization_foundation", stdout=output)
    data = json.loads(output.getvalue())
    assert data["positions_pending_department_confirmation"] >= 1
    assert BusinessOperation.objects.count() == before


def test_invalid_manager_is_correctable_http_error_without_write(roster):
    r = roster
    c = client_for(r.actor)
    data = department_data(r, manager_user_id=999999999)
    data["idempotency_key"] = str(data["idempotency_key"])
    response = c.post(
        "/api/v1/organization/structure/departments", data, content_type="application/json"
    )
    assert response.status_code == 422, response.content
    assert not Organization.objects.filter(company=r.company, organization_name="开发部").exists()


def test_profile_cannot_use_edit_permission_to_change_status(roster):
    from modules.iam.models import PermissionScope

    r = roster
    data = department_data(r)
    d = services.save_department_profile(r.actor, data)
    PermissionScope.objects.filter(
        person=r.person, permission__codename="set_department_status"
    ).delete()
    with pytest.raises(PermissionDenied):
        services.save_department_profile(
            r.actor,
            data
            | dict(
                status="INACTIVE",
                remarks="不能部分保存",
                expected_version=d.version,
                idempotency_key=None,
            ),
            department_id=d.pk,
        )
    d.refresh_from_db()
    assert d.status == "ACTIVE" and d.remarks == "测试资料"


def test_unknown_source_fields_are_not_manual_configuration(roster):
    r = roster
    d = services.save_department_profile(r.actor, department_data(r))
    with pytest.raises(HttpError) as exc:
        services.save_position_profile(r.actor, position_data(r, d, bonus_level="自行编造"))
    assert exc.value.status_code == 422
    assert not Position.objects.filter(company=r.company).exists()


def test_position_source_configuration_is_editable_audited_and_versioned(roster, settings):
    r = roster
    settings.HR_POSITION_SOURCE_OPTIONS = {
        "key_position_type": ["来源类型甲"],
        "bonus_level": ["来源级别乙"],
    }
    d = services.save_department_profile(r.actor, department_data(r))
    payload = position_data(r, d, key_position_type="来源类型甲", bonus_level="来源级别乙")
    position = services.save_position_profile(r.actor, payload)
    assert (position.key_position_type, position.bonus_level) == ("来源类型甲", "来源级别乙")
    version = position.version
    assert services.save_position_profile(r.actor, payload).pk == position.pk
    position = services.save_position_profile(
        r.actor,
        position_data(r, d, expected_version=version, idempotency_key=None),
        position_id=position.pk,
    )
    assert position.key_position_type == "来源类型甲" and position.bonus_level == "来源级别乙"
    settings.HR_POSITION_SOURCE_OPTIONS = {}
    options = services.position_configuration_options(r.actor, company_id=r.company.pk)
    assert options["key_position_type"] == ["来源类型甲"]


def test_manager_options_filters_active_accounts_before_slicing_and_includes_selected(roster):
    from modules.hr.models import Person
    from modules.iam.models import User, UserPersonLink

    r = roster
    r.person.company = r.company
    r.person.save(update_fields=["company"])
    dept = services.save_department_profile(r.actor, department_data(r))

    # Create 60 unlinked internal employees ahead of linked managers.
    Person.objects.bulk_create(
        [
            Person(
                employee_no=f"NOACC-{i:03d}",
                name=f"无账号员工{i:03d}",
                company=r.company,
                status="ACTIVE",
                person_type="INTERNAL",
                employment_status="EMPLOYED",
            )
            for i in range(60)
        ]
    )
    linked_people = []
    for i in range(55):
        u = User.objects.create_user(username=f"mgr-user-{i:03d}", is_active=True)
        p = Person.objects.create(
            employee_no=f"MGR-{i:03d}",
            name=f"有效经理{i:03d}",
            company=r.company,
            status="ACTIVE",
            person_type="INTERNAL",
            employment_status="EMPLOYED",
        )
        UserPersonLink.objects.create(user=u, person=p, created_by=r.actor)
        linked_people.append((u, p))

    # Even with 60 unlinked persons ahead, department manager options still return 50 linked users.
    rows = services.manager_options(r.actor, company_id=r.company.pk, department_id=dept.pk)
    assert len(rows) == 50
    assert all(row["user_id"] is not None for row in rows)
    assert any(row["person_id"] == linked_people[0][1].pk for row in rows)

    # Selecting the 55th manager beyond the first 50 still pins them in the response.
    tail_user, tail_person = linked_people[-1]
    assert all(row["user_id"] != tail_user.pk for row in rows)
    with_selected = services.manager_options(
        r.actor,
        company_id=r.company.pk,
        department_id=dept.pk,
        selected_user_id=tail_user.pk,
    )
    assert with_selected[0]["user_id"] == tail_user.pk
    assert with_selected[0]["person_id"] == tail_person.pk

    # Position options also preserve a selected person beyond top 50.
    pos_with_selected = services.manager_options(
        r.actor,
        company_id=r.company.pk,
        selected_person_id=tail_person.pk,
    )
    assert pos_with_selected[0]["person_id"] == tail_person.pk
