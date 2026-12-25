"""人工决策只保存结构化证据；准备检查不是导入授权或执行凭证。"""

from copy import deepcopy

import pytest

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, User, UserPersonLink
from modules.integration.models import IntegrationSyncItem
from test_directory_preview import complete
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db
BASE = "/api/v1/integrations/feishu/directory/batches"


@pytest.fixture
def decision_roster(request):
    r = request.getfixturevalue("preview_fixture")
    grant_operation(r.person, "integration.manage_mapping", "all")
    grant_operation(r.person, "integration.confirm_import", "all")
    grant_operation(r.person, "hr.create_person", "all")
    grant_operation(r.person, "hr.edit_person", "all")
    grant_operation(r.person, "hr.change_primary_assignment", "all")
    grant_operation(r.person, "organization.create_department", "all")
    grant_operation(r.person, "organization.edit_department", "all")
    grant_operation(r.person, "organization.reparent_department", "all")
    grant_operation(r.person, "organization.create_position", "all")
    grant_operation(r.person, "organization.edit_position", "all")
    source = deepcopy(r.snapshot["users"][0])
    source.update(open_id="ou-new", employee_no="NEW-01", name="新员工", user_id="u-new")
    r.snapshot["users"].append(source)
    r.batch = complete(r, "decision-preview")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    return r


def payload(r, item=None, decision="APPLY"):
    r.batch.refresh_from_db()
    item = item or r.item
    item.refresh_from_db()
    return dict(
        expected_version=r.batch.version,
        item_version=item.version,
        preview_digest=r.batch.preview_digest,
        decision=decision,
    )


def decide(r, item=None, decision="APPLY", data=None):
    item = item or r.item
    return r.client.patch(
        f"{BASE}/{r.batch.pk}/items/{item.pk}/decision",
        data=data or payload(r, item, decision),
        content_type="application/json",
    )


def preflight(r, data=None):
    r.batch.refresh_from_db()
    return r.client.post(
        f"{BASE}/{r.batch.pk}/preflight",
        data=data or dict(expected_version=r.batch.version, preview_digest=r.batch.preview_digest),
        content_type="application/json",
    )


def test_apply_records_provenance_digest_and_audit_without_business_writes(decision_roster):
    r = decision_roster
    before = payload(r)
    counts = [
        model.objects.count()
        for model in (
            Person,
            EmploymentAssignment,
            User,
            LoginGrant,
            FeishuIdentity,
            UserPersonLink,
        )
    ]
    response = decide(r, data=before)
    assert response.status_code == 200, response.content
    r.item.refresh_from_db()
    r.batch.refresh_from_db()
    assert r.item.decision == "APPLY" and r.item.action == "IMPORT"
    assert r.item.decided_by_id == r.actor.pk and r.item.decided_at is not None
    assert r.item.version == before["item_version"] + 1
    assert r.batch.version == before["expected_version"] + 1
    assert r.batch.preview_digest != before["preview_digest"]
    assert response.json()["item"]["decision"] == "APPLY"
    assert response.json()["preview_digest"] == r.batch.preview_digest
    event = BusinessOperation.objects.get(action="feishu_directory.item_decided")
    assert event.actor_id == r.actor.pk and str(event.object_id) == str(r.item.pk)
    assert event.after["decision"] == "APPLY"
    assert "新员工" not in str(event.after) and "ou-new" not in str(event.after)
    assert counts == [
        model.objects.count()
        for model in (
            Person,
            EmploymentAssignment,
            User,
            LoginGrant,
            FeishuIdentity,
            UserPersonLink,
        )
    ]
    assert r.batch.status == "PREVIEW" and r.batch.confirmed_at is None
    r.config.refresh_from_db()
    assert r.config.authority_mode == "INITIALIZING" and r.queued == [r.batch.pk]


def test_keep_changed_data_does_not_accept_upstream_values(decision_roster):
    r = decision_roster
    response = decide(r, decision="KEEP")
    assert response.status_code == 200, response.content
    r.item.refresh_from_db()
    assert r.item.decision == "KEEP" and r.item.action == "KEEP" and r.item.status == "READY"
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    assert preflight(r).json()["blocked_reasons"] == ["no_changes", "import_disabled"]


def test_review_has_typed_preview_fields_for_unmapped_person_not_raw_snapshot(decision_roster):
    r = decision_roster
    response = r.client.get(f"{BASE}/{r.batch.pk}/items")
    item = next(i for i in response.json()["items"] if i["id"] == r.item.pk)
    assert item["proposed_values"] == dict(
        name="新员工",
        employee_no="NEW-01",
        department_id=r.person.organization_id,
        position_id=r.position.pk,
        parent_id=None,
    )
    assert item["before_values"] is not None
    assert "after_snapshot" not in response.content.decode()
    assert "user_id" not in str(item["proposed_values"])
    PermissionScope.objects.filter(permission__codename="view_people").delete()
    grant_operation(r.person, "hr.view_people", "department")
    visible = r.client.get(f"{BASE}/{r.batch.pk}/items").json()["items"]
    assert all(i["before_values"] is None and i["proposed_values"] is None for i in visible)
    assert not any(i["id"] == r.item.pk for i in visible)


def test_preview_across_business_date_requires_fresh_assignment_basis(decision_roster, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    r = decision_roster
    data = payload(r)
    check = dict(expected_version=r.batch.version, preview_digest=r.batch.preview_digest)
    next_day = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda *args, **kwargs: next_day)
    assert decide(r, data=data).status_code == 409
    assert preflight(r, check).status_code == 409


def test_conflict_can_only_be_skipped_not_forced_to_apply(decision_roster):
    r = decision_roster
    r.snapshot["users"][-1]["employee_no"] = ""
    r.batch = complete(r, "conflicting-preview")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    before = payload(r)
    assert decide(r, data=before).status_code == 409
    assert decide(r, decision="KEEP").status_code == 409
    response = decide(r, decision="SKIP")
    assert response.status_code == 200, response.content
    r.item.refresh_from_db()
    assert r.item.status == "SKIPPED" and r.item.classification == "CONFLICT"
    assert r.item.error_code == "employee_no_missing" and r.item.decision == "SKIP"


def test_completed_decision_cannot_be_silently_overwritten(decision_roster):
    r = decision_roster
    assert decide(r).status_code == 200
    assert decide(r, decision="KEEP").status_code == 409
    r.item.refresh_from_db()
    assert r.item.decision == "APPLY"
    assert BusinessOperation.objects.filter(action="feishu_directory.item_decided").count() == 1


@pytest.mark.parametrize(
    "field,value", [("expected_version", 1), ("item_version", 99), ("preview_digest", "a" * 64)]
)
def test_old_version_or_digest_rejected_without_decision(decision_roster, field, value):
    r = decision_roster
    data = payload(r)
    data[field] = value
    assert decide(r, data=data).status_code == 409
    r.item.refresh_from_db()
    assert r.item.decision == "" and r.item.version == 1
    assert not BusinessOperation.objects.filter(action="feishu_directory.item_decided").exists()


@pytest.mark.parametrize(
    "change",
    [
        "config",
        "person",
        "assignment",
        "mapping",
        "permission",
        "payload",
        "before",
        "item_version",
        "scope_proof",
        "external_id",
    ],
)
def test_changed_basis_blocks_decision_and_preflight(decision_roster, change):
    r = decision_roster
    data = payload(r)
    check = dict(expected_version=r.batch.version, preview_digest=r.batch.preview_digest)
    if change == "config":
        r.config.version += 1
        r.config.save()
    elif change == "person":
        Person.objects.filter(pk=r.person.pk).update(name="主库已改")
    elif change == "assignment":
        r.person.assignments.update(position=None)
    elif change == "mapping":
        r.person_mapping.version += 1
        r.person_mapping.save()
    elif change == "permission":
        grant_operation(r.person, "hr.edit_person", "department")
        # 生产维护服务会递增修订；直接建夹具不触发生产授权命令。
        from modules.iam.services import advance_authorization_revision

        advance_authorization_revision()
    elif change in {"payload", "before"}:
        field = "after_snapshot" if change == "payload" else "before_snapshot"
        IntegrationSyncItem.objects.filter(pk=r.item.pk).update(**{field: {"name": "篡改"}})
    elif change == "item_version":
        IntegrationSyncItem.objects.filter(pk=r.item.pk).update(version=7)
    elif change == "external_id":
        IntegrationSyncItem.objects.filter(pk=r.item.pk).update(external_id="ou-other")
    else:
        r.batch.details["scope_proof"]["complete"] = False
        r.batch.save()
    assert decide(r, data=data).status_code == 409
    assert preflight(r, check).status_code == 409
    r.item.refresh_from_db()
    assert r.item.decision == ""


@pytest.mark.parametrize(
    "code",
    [
        "integration.manage_mapping",
        "integration.view_sync",
        "hr.view_people",
        "organization.view_departments",
        "organization.view_positions",
    ],
)
def test_resolution_requires_full_review_permission_intersection(decision_roster, code):
    r = decision_roster
    data = payload(r)
    PermissionScope.objects.filter(permission__codename=code.split(".")[1]).delete()
    assert decide(r, data=data).status_code == 403
    assert preflight(r).status_code == 403
    r.item.refresh_from_db()
    assert r.item.decision == ""


def test_apply_new_person_requires_create_permission_but_skip_does_not(decision_roster):
    r = decision_roster
    PermissionScope.objects.filter(permission__codename="create_person").delete()
    r.batch = complete(r, "without-create-permission")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    assert decide(r).status_code == 403
    assert decide(r, decision="SKIP").status_code == 200


def test_preflight_requires_explicit_choices_and_cannot_bypass_closed_switch(decision_roster):
    r = decision_roster
    response = preflight(r)
    assert response.status_code == 200, response.content
    assert response.json()["blocked_reasons"] == ["decisions_incomplete", "import_disabled"]
    assert decide(r).status_code == 200
    response = preflight(r)
    assert response.json()["preparation_passed"] is True
    assert response.json()["blocked_reasons"] == ["import_disabled"]
    assert response.json()["execution_enabled"] is False and response.json()["can_confirm"] is False
    assert (
        r.client.post(
            f"{BASE}/{r.batch.pk}/confirm", data={}, content_type="application/json"
        ).status_code
        == 422
    )
    assert (
        r.client.post(
            f"{BASE}/{r.batch.pk}/accounts", data={}, content_type="application/json"
        ).status_code
        == 422
    )
    r.batch.refresh_from_db()
    assert r.batch.status == "PREVIEW" and r.batch.confirmed_by_id is None


@pytest.mark.parametrize("code", ["integration.confirm_import", "hr.create_person"])
def test_preflight_checks_configured_confirm_and_domain_permissions(decision_roster, code):
    r = decision_roster
    assert decide(r).status_code == 200
    PermissionScope.objects.filter(permission__codename=code.split(".")[1]).delete()
    # 新预览取得当前修订；上一份过期不能据旧权限确认。
    r.batch = complete(r, "current-without-permission")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    response = preflight(r)
    assert response.status_code == 200, response.content
    reasons = response.json()["blocked_reasons"]
    assert (
        "confirm_permission_missing"
        if code.startswith("integration")
        else "domain_permission_missing"
    ) in reasons
    assert response.json()["preparation_passed"] is False


def test_pending_confirm_permission_deny_is_not_collapsed_to_all(decision_roster):
    r = decision_roster
    denied = grant_operation(r.person, "integration.confirm_import", "people", effect="deny")
    denied.people.add(r.person)
    r.batch = complete(r, "deny-confirm-preview")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    assert "confirm_permission_missing" in preflight(r).json()["blocked_reasons"]


@pytest.mark.parametrize("scope", ["people", "department", "department_tree"])
def test_local_mapping_scope_cannot_review_unmapped_candidates(decision_roster, scope):
    r = decision_roster
    PermissionScope.objects.filter(permission__codename="manage_mapping").delete()
    grant = grant_operation(r.person, "integration.manage_mapping", scope)
    if scope == "people":
        grant.people.add(r.person)
    assert decide(r).status_code == 403
    assert preflight(r).status_code == 403


@pytest.mark.parametrize(
    "change,missing",
    [
        ("person_name", "hr.edit_person"),
        ("assignment", "hr.change_primary_assignment"),
        ("department_name", "organization.edit_department"),
        ("department_parent", "organization.reparent_department"),
        ("position", "organization.create_position"),
    ],
)
def test_domain_action_intersection_cannot_be_replaced_by_mapping_permission(
    decision_roster, change, missing
):
    r = decision_roster
    PermissionScope.objects.filter(permission__codename=missing.split(".")[1]).delete()
    if change == "person_name":
        r.snapshot["users"][0]["name"] = "上游改名"
    elif change == "assignment":
        from modules.organization.models import FeishuDepartmentMapping

        FeishuDepartmentMapping.objects.create(
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            external_id="od-other",
            organization=r.other,
        )
        r.snapshot["departments"].append(
            dict(external_id="od-other", name=r.other.organization_name, parent_external_id="0")
        )
        r.snapshot["users"][0]["department_ids"] = ["od-other"]
    elif change == "department_name":
        r.snapshot["departments"][0]["name"] = "上游部门改名"
    elif change == "department_parent":
        from modules.organization.models import FeishuDepartmentMapping

        FeishuDepartmentMapping.objects.create(
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            external_id="od-other",
            organization=r.other,
        )
        r.snapshot["departments"].append(
            dict(external_id="od-other", name=r.other.organization_name, parent_external_id="0")
        )
        r.snapshot["departments"][0]["parent_external_id"] = "od-other"
    else:
        r.snapshot["users"][-1]["job_title"] = "新职位"
    r.batch = complete(r, f"domain-{change}")
    r.item = (
        r.batch.sync_items.get(entity_kind="PERSON", person=r.person)
        if change in {"person_name", "assignment"}
        else r.batch.sync_items.get(entity_kind="DEPARTMENT", external_id="od-visible")
        if change.startswith("department")
        else r.batch.sync_items.get(entity_kind="POSITION", position__isnull=True)
    )
    assert r.item.classification in {"NEW", "CHANGED"}
    assert decide(r).status_code == 403
    assert "domain_permission_missing" in preflight(r).json()["blocked_reasons"]
    assert decide(r, decision="KEEP").status_code == 200


def test_not_visible_cannot_mark_person_left(decision_roster):
    r = decision_roster
    r.snapshot["users"] = [r.snapshot["users"][-1]]
    r.snapshot["scope"]["user_ids"] = []
    r.batch = complete(r, "missing-person-preview")
    r.item = r.batch.sync_items.get(entity_kind="PERSON", person=r.person)
    assert r.item.classification == "NOT_VISIBLE"
    assert decide(r).status_code == 409
    assert decide(r, decision="KEEP").status_code == 200
    r.person.refresh_from_db()
    assert r.person.status == "ACTIVE" and r.person.employment_status != "LEFT"


@pytest.mark.django_db(transaction=True)
def test_concurrent_decisions_have_one_winner_and_one_version_conflict(decision_roster):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections
    from ninja.errors import HttpError

    from modules.integration import services

    r = decision_roster
    data = payload(r)
    barrier = Barrier(2)

    def submit():
        close_old_connections()
        try:
            actor = User.objects.get(pk=r.actor.pk)
            barrier.wait(timeout=10)
            try:
                services.resolve_directory_sync_item(actor, r.batch.pk, r.item.pk, data)
                return 200
            except HttpError as error:
                return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        assert sorted(f.result(timeout=30) for f in futures) == [200, 409]
    r.item.refresh_from_db()
    r.batch.refresh_from_db()
    assert r.item.version == data["item_version"] + 1
    assert r.batch.version == data["expected_version"] + 1
    assert BusinessOperation.objects.filter(action="feishu_directory.item_decided").count() == 1


@pytest.mark.parametrize("item_kind", ["DEPARTMENT", "POSITION"])
def test_unchanged_objects_cannot_apply_mutations(decision_roster, item_kind):
    r = decision_roster
    item = r.batch.sync_items.get(entity_kind=item_kind)
    assert decide(r, item).status_code == 409
    assert decide(r, item, "KEEP").status_code == 200


def test_decision_cannot_address_item_from_other_batch(decision_roster):
    r = decision_roster
    other = complete(r, "other-preview")
    item = other.sync_items.get(entity_kind="PERSON", external_id="ou-new")
    assert decide(r, item).status_code == 404


def test_legacy_or_invalid_decision_protocol_is_rejected(decision_roster):
    r = decision_roster
    assert decide(r, data={"action": "IMPORT", "position_name": "任意职位"}).status_code == 422
    data = payload(r)
    data["employee_no"] = "spoofed"
    assert decide(r, data=data).status_code == 422
    assert (
        r.client.patch(
            f"{BASE}/{r.batch.pk}/items/ou-new",
            data={"action": "IMPORT"},
            content_type="application/json",
        ).status_code
        == 503
    )
    data = payload(r)
    data["decision"] = "USE"
    assert decide(r, data=data).status_code == 422


def test_audit_failure_rolls_back_decision_and_batch_digest(decision_roster, monkeypatch):
    r = decision_roster
    before = payload(r)
    from modules.audit import services as audit
    from modules.integration import services

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "record_business_operation", fail)
    with pytest.raises(RuntimeError):
        services.resolve_directory_sync_item(r.actor, r.batch.pk, r.item.pk, before)
    r.item.refresh_from_db()
    r.batch.refresh_from_db()
    assert r.item.decision == "" and r.item.version == before["item_version"]
    assert r.batch.version == before["expected_version"]
    assert r.batch.preview_digest == before["preview_digest"]


def test_review_exposes_display_names_for_full_scope_and_preserves_parent_mapping_required(
    decision_roster,
):
    """R27-03 / R27-05: 核对差异透出可读展示名、按范围脱敏并保留 parent_mapping_required 错误码。"""
    from modules.organization.models import FeishuDepartmentMapping

    r = decision_roster
    FeishuDepartmentMapping.objects.create(
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        external_id="od-other",
        organization=r.other,
    )
    r.snapshot["departments"].append(
        dict(external_id="od-other", name=r.other.organization_name, parent_external_id="0")
    )
    r.snapshot["departments"][0]["parent_external_id"] = "od-other"
    r.snapshot["departments"].append(
        dict(external_id="od-unmapped-parent", name="未映射上级部门", parent_external_id="0")
    )
    r.snapshot["departments"].append(
        dict(external_id="od-orphan", name="待映射子部门", parent_external_id="od-unmapped-parent")
    )
    batch = complete(r, "display-names-and-parent-conflict")
    assert batch.status == "PREVIEW", batch.error_code

    response = r.client.get(f"{BASE}/{batch.pk}/items")
    assert response.status_code == 200, response.content
    items = response.json()["items"]

    person_item = next(
        i for i in items if i["entity_kind"] == "PERSON" and i["external_id"] == "ou-new"
    )
    assert person_item["proposed_display"] == dict(
        department_name=r.person.organization.organization_name,
        position_name=r.position.position_name,
        parent_name=None,
    )

    reparent_dept = next(
        i for i in items if i["entity_kind"] == "DEPARTMENT" and i["external_id"] == "od-visible"
    )
    assert reparent_dept["proposed_display"]["parent_name"] == r.other.organization_name

    orphan_dept = next(
        i for i in items if i["entity_kind"] == "DEPARTMENT" and i["external_id"] == "od-orphan"
    )
    assert orphan_dept["classification"] == "CONFLICT"
    assert orphan_dept["error_code"] == "parent_mapping_required"

    # 权限收窄后，before_display / proposed_display 与原值字段一并脱敏为 None
    PermissionScope.objects.filter(permission__codename="view_people").delete()
    grant_operation(r.person, "hr.view_people", "department")
    scoped_items = r.client.get(f"{BASE}/{batch.pk}/items").json()["items"]
    assert all(i["before_display"] is None and i["proposed_display"] is None for i in scoped_items)
