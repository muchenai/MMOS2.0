"""明确本地主键映射、读写交集、乐观锁与无登录授权副作用。"""

import json

import pytest

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.integration.models import FeishuPersonMapping
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping, Organization
from test_sync_queries import sync_roster as query_roster  # noqa: F401 - 注册共享 fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def sync_roster(request):
    r = request.getfixturevalue("query_roster")
    r.target = Person.objects.create(
        employee_no="E-map",
        name="待映射人员",
        company=r.company,
        organization=r.person.organization,
    )
    return r


def url(r, kind, target_id=None):
    base = f"/api/v1/integrations/feishu/configs/{r.config.pk}/mappings/{kind}"
    return base if target_id is None else f"{base}/{target_id}"


def grants(r, kind, scope="department"):
    grant_operation(r.person, "integration.view_sync", scope)
    grant_operation(r.person, "integration.manage_mapping", scope)
    if kind == "persons":
        grant_operation(r.person, "hr.view_people", scope)
        grant_operation(r.person, "hr.edit_person", scope)
    if kind == "departments":
        grant_operation(r.person, "organization.view_departments", scope)
        grant_operation(r.person, "organization.edit_department", scope)
    if kind == "positions":
        grant_operation(r.person, "organization.view_positions")
        grant_operation(r.person, "organization.edit_position")


def payload(r, **extra):
    return dict(
        config_version=1,
        target_version=r.target.assignment_version,
        expected_version=None,
        open_id="ou-explicit",
        employee_no=r.target.employee_no,
        **extra,
    )


def put(r, kind, target, data):
    return r.client.put(
        url(r, kind, target), data=json.dumps(data), content_type="application/json"
    )


def test_person_mapping_uses_explicit_id_without_opening_login(sync_roster):
    r = sync_roster
    grants(r, "persons")
    before = (
        LoginGrant.objects.count(),
        FeishuIdentity.objects.count(),
        UserPersonLink.objects.count(),
    )
    response = put(r, "persons", r.target.pk, payload(r))
    assert response.status_code == 200
    assert response.json()["target_id"] == r.target.pk
    assert response.json()["config_version"] == 2
    mapping = FeishuPersonMapping.objects.get()
    assert mapping.open_id == "ou-explicit" and mapping.employee_no_snapshot == r.target.employee_no
    assert (
        LoginGrant.objects.count(),
        FeishuIdentity.objects.count(),
        UserPersonLink.objects.count(),
    ) == before
    audit = BusinessOperation.objects.get(action="feishu_mapping.saved")
    assert audit.after["target_id"] == r.target.pk
    assert "ou-explicit" not in json.dumps(audit.after)


def test_mapping_editor_receives_existing_stable_ids_to_avoid_clearing_them(sync_roster):
    r = sync_roster
    grants(r, "persons")
    response = put(
        r, "persons", r.target.pk, payload(r, user_id="u-explicit", union_id="on-explicit")
    )
    assert response.status_code == 200
    result = r.client.get(url(r, "persons")).json()["items"][0]
    assert result["user_id"] == "u-explicit"
    assert result["union_id"] == "on-explicit"


@pytest.mark.parametrize(
    "missing",
    ["integration.manage_mapping", "integration.view_sync", "hr.view_people", "hr.edit_person"],
)
def test_mapping_requires_all_read_write_operations(sync_roster, missing):
    r = sync_roster
    for code in (
        "integration.manage_mapping",
        "integration.view_sync",
        "hr.view_people",
        "hr.edit_person",
    ):
        if code != missing:
            grant_operation(r.person, code)
    response = put(r, "persons", r.target.pk, payload(r))
    assert response.status_code in {403, 404}
    assert not FeishuPersonMapping.objects.exists()
    r.config.refresh_from_db()
    assert r.config.version == 1


def test_hidden_person_and_search_do_not_leak_mapping(sync_roster):
    r = sync_roster
    grants(r, "persons")
    FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.outsider,
        open_id="ou-hidden",
        employee_no_snapshot=r.outsider.employee_no,
    )
    assert put(r, "persons", r.outsider.pk, payload(r)).status_code == 404
    response = r.client.get(url(r, "persons"), {"q": "隐藏"})
    assert response.status_code == 200 and response.json()["total"] == 0


@pytest.mark.parametrize(
    "change",
    [
        dict(config_version=2),
        dict(target_version=999),
        dict(employee_no="wrong-number"),
        dict(open_id=""),
    ],
)
def test_stale_or_invalid_mapping_is_atomic(sync_roster, change):
    r = sync_roster
    grants(r, "persons")
    data = payload(r)
    data.update(change)
    assert put(r, "persons", r.target.pk, data).status_code in {409, 422}
    assert not FeishuPersonMapping.objects.exists()
    assert not BusinessOperation.objects.filter(action="feishu_mapping.saved").exists()


def test_mapping_replacement_requires_latest_versions(sync_roster):
    r = sync_roster
    grants(r, "persons")
    data = payload(r)
    assert put(r, "persons", r.target.pk, data).status_code == 200
    assert put(r, "persons", r.target.pk, data).status_code == 409
    data.update(config_version=2, expected_version=1, open_id="ou-updated")
    assert put(r, "persons", r.target.pk, data).status_code == 200
    mapping = FeishuPersonMapping.objects.get()
    assert mapping.version == 2 and mapping.open_id == "ou-updated"


def test_audit_fingerprint_tracks_optional_identity_changes(sync_roster):
    r = sync_roster
    grants(r, "persons")
    data = payload(r)
    assert put(r, "persons", r.target.pk, data).status_code == 200
    first = BusinessOperation.objects.get(action="feishu_mapping.saved")
    data.update(config_version=2, expected_version=1, user_id="user-now-confirmed")
    assert put(r, "persons", r.target.pk, data).status_code == 200
    latest = BusinessOperation.objects.filter(action="feishu_mapping.saved").latest("pk")
    assert latest.before["external_fingerprint"] == first.after["external_fingerprint"]
    assert latest.after["external_fingerprint"] != first.after["external_fingerprint"]
    assert "user-now-confirmed" not in json.dumps(latest.after)


def test_external_identity_cannot_be_stolen(sync_roster):
    r = sync_roster
    grants(r, "persons", "all")
    FeishuPersonMapping.objects.create(
        app_id=r.config.app_id,
        tenant=r.tenant,
        person=r.outsider,
        open_id="ou-explicit",
        employee_no_snapshot=r.outsider.employee_no,
    )
    assert put(r, "persons", r.target.pk, payload(r)).status_code == 409
    assert FeishuPersonMapping.objects.get().person_id == r.outsider.pk
    r.config.refresh_from_db()
    assert r.config.version == 1


def test_existing_login_identity_mismatch_cannot_be_mapped(sync_roster):
    r = sync_roster
    grants(r, "persons")
    # 此人的现有 SSO 身份与拟填 open_id 不同，拒绝另绑而不修改 SSO。
    data = payload(r)
    data.update(employee_no=r.person.employee_no, target_version=r.person.assignment_version)
    assert put(r, "persons", r.person.pk, data).status_code == 409
    assert FeishuIdentity.objects.get(user=r.actor).open_id == "open-sync-query"


@pytest.mark.parametrize("field", ["user_id", "union_id"])
def test_mapping_cannot_disagree_with_other_known_sso_ids(sync_roster, field):
    r = sync_roster
    grants(r, "persons")
    identity = FeishuIdentity.objects.get(user=r.actor)
    identity.feishu_user_id = "known-user"
    identity.union_id = "known-union"
    identity.save()
    data = payload(r)
    data.update(
        open_id=identity.open_id,
        employee_no=r.person.employee_no,
        target_version=r.person.assignment_version,
    )
    data[field] = "wrong-stable-id"
    assert put(r, "persons", r.person.pk, data).status_code == 409
    assert not FeishuPersonMapping.objects.exists()
    identity.refresh_from_db()
    assert identity.feishu_user_id == "known-user" and identity.union_id == "known-union"


@pytest.mark.parametrize("kind", ["departments", "positions"])
def test_organization_mapping_is_owned_by_organization_services(sync_roster, kind):
    r = sync_roster
    grants(r, kind, "all")
    target = r.person.organization if kind == "departments" else r.person.position
    data = dict(config_version=1, target_version=target.version, expected_version=None)
    data.update(
        {"external_id": "od-explicit"}
        if kind == "departments"
        else {"external_value": "工程师", "external_value_type": "JOB_TITLE"}
    )
    response = put(r, kind, target.pk, data)
    assert response.status_code == 200
    model = FeishuDepartmentMapping if kind == "departments" else FeishuPositionMapping
    assert model.objects.count() == 1
    assert response.json()["config_version"] == 2
    assert r.client.get(url(r, kind), {"q": "explict-no-match"}).json()["total"] == 0


def test_audit_failure_rolls_back_mapping_and_config(sync_roster, monkeypatch):
    r = sync_roster
    grants(r, "persons")

    def failed_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.integration.use_cases.directory_mappings.audit.record_business_operation",
        failed_audit,
    )
    with pytest.raises(RuntimeError):
        put(r, "persons", r.target.pk, payload(r))
    assert not FeishuPersonMapping.objects.exists()
    r.config.refresh_from_db()
    assert r.config.version == 1


def test_direct_organization_mapping_records_owned_audit(sync_roster):
    from modules.organization import services as organization

    r = sync_roster
    grants(r, "departments", "all")
    mapping = organization.bind_feishu_department(
        r.actor,
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        company_id=r.company.pk,
        external_id="od-direct",
        organization_id=r.person.organization_id,
        target_version=r.person.organization.version,
    )
    operation = BusinessOperation.objects.get(action="feishu_mapping.saved")
    assert operation.object_type == "feishu_department_mapping"
    assert operation.object_id == mapping.pk
    assert "od-direct" not in json.dumps(operation.after)


def test_direct_mapping_cannot_use_department_as_config_company(sync_roster):
    from django.core.exceptions import PermissionDenied

    from modules.organization import services as organization

    r = sync_roster
    r.actor.is_superuser = True
    r.actor.save()
    # 模拟未经过 full_clean 的异常配置，公开服务仍须 fail closed。
    bad_root = Organization.objects.create(
        organization_code="bad-root", organization_name="不是公司"
    )
    bad_target = Organization.objects.create(
        organization_code="bad-target",
        organization_name="异常部门",
        company=bad_root,
        parent=bad_root,
    )
    r.config.company = bad_root
    r.config.save()
    with pytest.raises(PermissionDenied):
        organization.bind_feishu_department(
            r.actor,
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            company_id=bad_root.pk,
            external_id="od-bad",
            organization_id=bad_target.pk,
            target_version=bad_target.version,
        )
    assert not FeishuDepartmentMapping.objects.exists()


@pytest.mark.parametrize("kind", ["departments", "positions"])
def test_organization_owned_audit_failure_is_atomic(sync_roster, monkeypatch, kind):
    r = sync_roster
    grants(r, kind, "all")

    def fail(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(
        "modules.organization.use_cases.mappings.audit.record_business_operation", fail
    )
    target = r.person.organization if kind == "departments" else r.person.position
    data = dict(config_version=1, target_version=target.version, expected_version=None)
    data.update(
        {"external_id": "od-direct"}
        if kind == "departments"
        else {"external_value": "工程师", "external_value_type": "JOB_TITLE"}
    )
    with pytest.raises(RuntimeError):
        put(r, kind, target.pk, data)
    model = FeishuDepartmentMapping if kind == "departments" else FeishuPositionMapping
    assert not model.objects.exists()
    r.config.refresh_from_db()
    assert r.config.version == 1
