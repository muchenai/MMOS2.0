"""Automated SSO -> FeishuPersonMapping sync, safety boundaries, and backfill command tests."""

import json
from io import StringIO
from types import SimpleNamespace

import httpx
import pytest
from django.core.management import call_command
from tests.granular_helpers import attach_company_fixture, grant_operation

from modules.annotation.tests import test_subproject_applications as foundation_tests
from modules.annotation.tests import test_subproject_reviews as review_tests
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, LoginGrant, User, UserPersonLink
from modules.iam.services import link_person, provision_access, resolve_identity
from modules.integration import services
from modules.integration.feishu.oauth_client import FeishuError, FeishuProfile
from modules.integration.models import (
    FeishuPersonMapping,
    FeishuSyncConfig,
    FeishuTenant,
    ProjectGroupRequest,
)
from modules.organization.models import Organization

subproject_fixture = foundation_tests.subproject_fixture
review_fixture = review_tests.review_fixture

pytestmark = pytest.mark.django_db


def _setup_company_and_sync(settings, *, app_id="sso-app", tenant_key="tenant-sso"):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = app_id
    settings.FEISHU_CLIENT_SECRET = "test-client-secret"
    settings.FEISHU_PROJECT_APP_ID = app_id
    settings.FEISHU_PROJECT_APP_SECRET = "test-project-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = [tenant_key]

    company = Organization.objects.create(
        organization_code=f"CO-{app_id}",
        organization_name="测试公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    department = Organization.objects.create(
        organization_code=f"DEPT-{app_id}",
        organization_name="技术部",
        organization_type="DEPARTMENT",
        company=company,
        parent=company,
        status="ACTIVE",
    )
    tenant = FeishuTenant.objects.create(tenant_key=tenant_key, name="测试租户", status="ACTIVE")
    sync = FeishuSyncConfig.objects.create(
        app_id=app_id, tenant=tenant, company=company, read_enabled=True
    )
    return SimpleNamespace(company=company, department=department, tenant=tenant, sync=sync)


def _create_internal_person(env, *, employee_no, name="测试员工", employment_status="EMPLOYED"):
    person = Person.objects.create(
        employee_no=employee_no,
        name=name,
        person_type="INTERNAL",
        status="ACTIVE",
        company=env.company,
        organization=env.department,
        employment_status=employment_status,
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=env.company,
        organization=env.department,
        effective_from="2026-01-01",
    )
    return person


def test_resolve_identity_auto_links_person_and_syncs_mapping(settings):
    env = _setup_company_and_sync(settings)
    person = _create_internal_person(env, employee_no="MCE0001")
    grant = provision_access(
        tenant_key="tenant-sso", employee_no="MCE0001", display_name="测试员工"
    )

    user, identity = resolve_identity(
        FeishuProfile("tenant-sso", "ou_sso_001", "MCE0001", "on_sso_001", "uid_sso_001")
    )
    assert user.pk == grant.user_id
    assert identity.feishu_user_id == "uid_sso_001"

    link = UserPersonLink.objects.get(user=user)
    assert link.person_id == person.pk

    mapping = FeishuPersonMapping.objects.get(app_id="sso-app", tenant=env.tenant, person=person)
    assert mapping.open_id == "ou_sso_001"
    assert mapping.user_id == "uid_sso_001"
    assert mapping.union_id == "on_sso_001"
    assert mapping.employee_no_snapshot == "MCE0001"
    assert mapping.version == 1

    # Re-login is idempotent and does not bump mapping version.
    resolve_identity(
        FeishuProfile("tenant-sso", "ou_sso_001", "MCE0001", "on_sso_001", "uid_sso_001")
    )
    mapping.refresh_from_db()
    assert mapping.version == 1

    op = BusinessOperation.objects.get(
        action="feishu_mapping.synced_from_sso", object_id=mapping.pk
    )
    assert "ou_sso_001" not in json.dumps(op.after)
    assert "uid_sso_001" not in json.dumps(op.after)


def test_resolve_identity_backfills_blank_user_id_and_enriches_mapping(settings):
    env = _setup_company_and_sync(settings)
    person = _create_internal_person(env, employee_no="MCE0002")
    provision_access(tenant_key="tenant-sso", employee_no="MCE0002", display_name="补全员工")

    # First login without user_id / union_id
    resolve_identity(FeishuProfile("tenant-sso", "ou_sso_002", "MCE0002", "", ""))
    mapping = FeishuPersonMapping.objects.get(app_id="sso-app", tenant=env.tenant, person=person)
    assert mapping.user_id is None
    assert mapping.union_id is None
    assert mapping.version == 1

    # Returning login brings user_id / union_id
    resolve_identity(
        FeishuProfile("tenant-sso", "ou_sso_002", "MCE0002", "on_sso_002", "uid_sso_002")
    )
    mapping.refresh_from_db()
    assert mapping.user_id == "uid_sso_002"
    assert mapping.union_id == "on_sso_002"
    assert mapping.version == 2


def test_resolve_identity_does_not_block_login_on_missing_sync_config_or_conflict(settings):
    env = _setup_company_and_sync(settings)
    p1 = _create_internal_person(env, employee_no="MCE0003")
    p2 = _create_internal_person(env, employee_no="MCE0004")
    # Pre-occupy conflicting open_id on p1
    FeishuPersonMapping.objects.create(
        app_id="sso-app",
        tenant=env.tenant,
        person=p1,
        open_id="ou_existing_different",
        employee_no_snapshot="MCE0003",
    )
    provision_access(tenant_key="tenant-sso", employee_no="MCE0003", display_name="冲突员工")
    user1, _ = resolve_identity(
        FeishuProfile("tenant-sso", "ou_sso_003", "MCE0003", "on_sso_003", "uid_sso_003")
    )
    assert user1.is_active
    # Conflicting mapping must NEVER be silently overwritten.
    assert (
        FeishuPersonMapping.objects.get(app_id="sso-app", tenant=env.tenant, person=p1).open_id
        == "ou_existing_different"
    )

    # Missing FeishuSyncConfig must not block SSO login either.
    FeishuSyncConfig.objects.all().delete()
    provision_access(tenant_key="tenant-sso", employee_no="MCE0004", display_name="无配置员工")
    user2, _ = resolve_identity(
        FeishuProfile("tenant-sso", "ou_sso_004", "MCE0004", "on_sso_004", "uid_sso_004")
    )
    assert UserPersonLink.objects.filter(user=user2, person=p2).exists()
    assert not FeishuPersonMapping.objects.filter(person=p2).exists()


def test_link_person_automatically_syncs_feishu_person_mapping(settings):
    env = _setup_company_and_sync(settings)
    admin = User.objects.create_superuser("link-admin", "admin@example.com", None)
    person = _create_internal_person(env, employee_no="MCE0010")
    grant = provision_access(
        tenant_key="tenant-sso", employee_no="MCE0010", display_name="手工关联"
    )
    FeishuIdentity.objects.create(
        user_id=grant.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_link_010",
        union_id="on_link_010",
        feishu_user_id="uid_link_010",
        employee_no="MCE0010",
    )

    link_person(admin, user_id=grant.user_id, person_id=person.pk)
    mapping = FeishuPersonMapping.objects.get(app_id="sso-app", tenant=env.tenant, person=person)
    assert mapping.open_id == "ou_link_010"
    assert mapping.user_id == "uid_link_010"
    assert mapping.union_id == "on_link_010"
    assert mapping.employee_no_snapshot == "MCE0010"


def test_project_group_creation_succeeds_from_sso_bindings_without_manual_mappings(
    review_fixture, settings, monkeypatch
):
    from modules.integration.feishu.project_group_client import FeishuProjectGroupClient
    from modules.integration.use_cases import project_groups

    f = review_fixture
    grant_operation(f.person, "annotation.view_project", "self")
    settings.FEISHU_PROJECT_GROUPS_ENABLED = True
    settings.FEISHU_CLIENT_ID = "granular-tests"
    settings.FEISHU_PROJECT_APP_ID = "granular-tests"
    settings.FEISHU_PROJECT_APP_SECRET = "synthetic-project-secret"

    company = attach_company_fixture(f.person)
    attach_company_fixture(f.pa_person)
    attach_company_fixture(f.reviewer_person)
    department = Organization.objects.create(
        organization_code="group-dept-sso",
        organization_name="应用部",
        company=company,
        parent=company,
    )
    staff = Person.objects.create(
        employee_no="staff-sso-01",
        name="应用部成员",
        company=company,
        organization=department,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=staff, company=company, organization=department, effective_from="2026-01-01"
    )
    staff_grant = provision_access(
        tenant_key="test-tenant", employee_no="staff-sso-01", display_name="应用部成员"
    )
    FeishuIdentity.objects.create(
        user_id=staff_grant.user_id,
        app_id="granular-tests",
        tenant_key="test-tenant",
        open_id="ou_staff_sso",
        union_id="on_staff_sso",
        feishu_user_id="uid_staff_sso",
        employee_no="staff-sso-01",
    )
    UserPersonLink.objects.create(user_id=staff_grant.user_id, person=staff, created_by=f.reviewer)

    for person in (f.person, f.pa_person, f.reviewer_person):
        person.employment_status = "EMPLOYED"
        person.save(update_fields=["employment_status"])

    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    sync = FeishuSyncConfig.objects.create(app_id="granular-tests", tenant=tenant, company=company)
    # Deliberately create ZERO FeishuPersonMapping rows beforehand!
    assert FeishuPersonMapping.objects.count() == 0

    services.update_project_group_configuration(
        f.reviewer,
        sync.pk,
        {
            "version": 0,
            "idempotency_key": "sso-group-init",
            "enabled": True,
            "person_ids": [f.reviewer_person.pk],
            "department_ids": [department.pk],
        },
    )

    expected_open_ids = set(
        FeishuIdentity.objects.filter(
            app_id="granular-tests",
            user__userpersonlink__person_id__in=[
                f.person.pk,
                f.pa_person.pk,
                f.reviewer_person.pk,
                staff.pk,
            ],
        ).values_list("open_id", flat=True)
    )
    assert len(expected_open_ids) == 4
    created_name = []
    created_owner = []
    created_members = []

    def transport(request):
        path = request.url.path
        if path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        if path == "/open-apis/contact/v3/users/batch":
            items = [
                {"open_id": oid, "status": {"is_frozen": False, "is_resigned": False}}
                for oid in expected_open_ids
            ]
            return httpx.Response(200, json={"code": 0, "data": {"items": items}})
        if request.method == "POST" and path == "/open-apis/im/v1/chats":
            body = json.loads(request.content)
            created_name[:] = [body["name"]]
            created_owner[:] = [body["owner_id"]]
            created_members[:] = [body["owner_id"], *body["user_id_list"]]
            return httpx.Response(200, json={"code": 0, "data": {"chat_id": "oc_sso_group"}})
        if path.endswith("/is_in_chat"):
            return httpx.Response(200, json={"code": 0, "data": {"is_in_chat": True}})
        if path == "/open-apis/im/v1/chats/oc_sso_group":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "name": created_name[0],
                        "owner_id": created_owner[0],
                        "owner_id_type": "open_id",
                        "chat_mode": "group",
                        "chat_type": "private",
                        "external": False,
                        "tenant_key": "test-tenant",
                    },
                },
            )
        if path == "/open-apis/im/v1/chats/oc_sso_group/members":
            items = [
                {"member_id_type": "open_id", "member_id": oid, "tenant_key": "test-tenant"}
                for oid in expected_open_ids
            ]
            return httpx.Response(
                200, json={"code": 0, "data": {"items": items, "has_more": False}}
            )
        raise AssertionError(f"Unexpected request: {request.method} {path}")

    monkeypatch.setattr(
        project_groups,
        "group_client",
        lambda: FeishuProjectGroupClient(httpx.MockTransport(transport)),
    )

    approved = f.approve(f.submit())
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert FeishuPersonMapping.objects.filter(app_id="granular-tests", tenant=tenant).count() == 4
    if row.state == "PENDING":
        assert services.execute_project_group_creation(row.pk) == "SUCCEEDED"
        row.refresh_from_db()
    assert row.state == "SUCCEEDED"
    assert row.reason_code == ""
    assert row.chat_id == "oc_sso_group"
    assert set(created_members) == expected_open_ids


def test_distinct_project_app_never_auto_reuses_login_sso_open_id(review_fixture, settings):
    f = review_fixture
    settings.FEISHU_PROJECT_GROUPS_ENABLED = True
    settings.FEISHU_CLIENT_ID = "granular-tests"
    settings.FEISHU_PROJECT_APP_ID = "distinct-project-app"
    settings.FEISHU_PROJECT_APP_SECRET = "synthetic-project-secret"

    company = attach_company_fixture(f.person)
    attach_company_fixture(f.pa_person)
    attach_company_fixture(f.reviewer_person)
    for person in (f.person, f.pa_person, f.reviewer_person):
        person.employment_status = "EMPLOYED"
        person.save(update_fields=["employment_status"])

    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    sync = FeishuSyncConfig.objects.create(
        app_id="distinct-project-app", tenant=tenant, company=company
    )
    services.update_project_group_configuration(
        f.reviewer,
        sync.pk,
        {
            "version": 0,
            "idempotency_key": "distinct-app-init",
            "enabled": True,
            "person_ids": [f.reviewer_person.pk],
            "department_ids": [],
        },
    )

    approved = f.approve(f.submit())
    services.recover_project_group_deliveries()
    row = ProjectGroupRequest.objects.get(project_id=approved["project_id"])
    assert row.state == "FAILED"
    assert row.reason_code == "identity_invalid"
    assert not FeishuPersonMapping.objects.filter(app_id="distinct-project-app").exists()


@pytest.mark.parametrize(
    "phase, response, error",
    [
        ("token", {}, FeishuError),
        ("token", None, FeishuError),
        ("message", {"code": 12345}, FeishuError),
        ("message", {}, services.PersonnelDeliveryUnconfirmed),
        ("message", {"code": "0"}, services.PersonnelDeliveryUnconfirmed),
        ("message", {"code": 0, "data": {}}, services.PersonnelDeliveryUnconfirmed),
        ("message", None, services.PersonnelDeliveryUnconfirmed),
    ],
)
def test_digest_distinguishes_rejection_from_unknown_receipt(
    settings, monkeypatch, phase, response, error
):
    from modules.integration.feishu import bot_client

    settings.FEISHU_PROJECT_APP_ID = "test-project"
    settings.FEISHU_PROJECT_APP_SECRET = "test-only"

    def respond(request):
        if phase == "message" and str(request.url) == bot_client.TENANT_TOKEN_URL:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        if response is None:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json=response)

    client = bot_client.FeishuBotClient("project", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(services, "_personnel_schedule_recipient", lambda person_id: "uid_test")
    monkeypatch.setattr(bot_client, "FeishuBotClient", lambda domain: client)
    with pytest.raises(error):
        services.send_personnel_schedule_digest(1, {"elements": []}, message_key="test-daily")


def test_schedule_notice_uses_same_app_sso_fallback_and_isolates_distinct_app(
    settings, monkeypatch
):
    env = _setup_company_and_sync(settings)
    person = _create_internal_person(env, employee_no="MCE0020")
    grant = provision_access(tenant_key="tenant-sso", employee_no="MCE0020", display_name="排班")
    FeishuIdentity.objects.create(
        user_id=grant.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_sched_020",
        union_id="on_sched_020",
        feishu_user_id="uid_sched_020",
        employee_no="MCE0020",
    )
    UserPersonLink.objects.create(user_id=grant.user_id, person=person, created_by_id=grant.user_id)

    sent = []

    class StubBot:
        def __init__(self, domain):
            self.domain = domain

        def send_text(self, user_id, text, *, message_key):
            sent.append((self.domain, user_id, text, message_key))
            return {"ok": True}

        def send_card(self, user_id, card, *, message_key):
            sent.append((self.domain, user_id, card, message_key))
            return {"ok": True}

    monkeypatch.setattr("modules.integration.feishu.bot_client.FeishuBotClient", StubBot)
    assert services.send_personnel_schedule_notice(person.pk, "排班通知", message_key="k1") == {
        "ok": True
    }
    assert sent == [("project", "uid_sched_020", "排班通知", "k1")]
    card = {"elements": [{"tag": "markdown", "content": "人员异常日报"}]}
    services.send_personnel_schedule_digest(person.pk, card, message_key="daily")
    assert sent[-1] == ("project", "uid_sched_020", card, "daily")
    assert FeishuPersonMapping.objects.filter(
        app_id="sso-app", tenant=env.tenant, person=person, user_id="uid_sched_020"
    ).exists()

    # Distinct project app must NOT fall back to login SSO identity.
    settings.FEISHU_PROJECT_APP_ID = "other-project-app"
    with pytest.raises(FeishuError, match="bot_recipient_unverified"):
        services.send_personnel_schedule_notice(person.pk, "排班通知", message_key="k2")
    with pytest.raises(FeishuError, match="bot_recipient_unverified"):
        services.send_personnel_schedule_digest(person.pk, card, message_key="daily")


def test_sync_person_mapping_rejects_inactive_left_or_mismatched_identity(settings):
    env = _setup_company_and_sync(settings)
    # 1. Inactive FeishuIdentity
    p_inactive = _create_internal_person(env, employee_no="MCE0031")
    g1 = provision_access(tenant_key="tenant-sso", employee_no="MCE0031", display_name="停用身份")
    FeishuIdentity.objects.create(
        user_id=g1.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_inact_031",
        feishu_user_id="uid_inact_031",
        employee_no="MCE0031",
        is_active=False,
    )
    UserPersonLink.objects.create(user_id=g1.user_id, person=p_inactive, created_by_id=g1.user_id)
    assert services.sync_person_mapping_from_sso(p_inactive.pk).status == "skipped"

    # 2. Employee number mismatch
    p_mismatch = _create_internal_person(env, employee_no="MCE0032")
    g2 = provision_access(tenant_key="tenant-sso", employee_no="MCE0032", display_name="工号错位")
    FeishuIdentity.objects.create(
        user_id=g2.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_mis_032",
        feishu_user_id="uid_mis_032",
        employee_no="WRONG_NO",
    )
    UserPersonLink.objects.create(user_id=g2.user_id, person=p_mismatch, created_by_id=g2.user_id)
    res_mismatch = services.sync_person_mapping_from_sso(p_mismatch.pk)
    assert res_mismatch.status == "conflict"
    assert res_mismatch.reason == "employee_no_mismatch"

    # 3. LEFT person
    p_left = _create_internal_person(env, employee_no="MCE0033", employment_status="LEFT")
    g3 = provision_access(tenant_key="tenant-sso", employee_no="MCE0033", display_name="离职人员")
    FeishuIdentity.objects.create(
        user_id=g3.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_left_033",
        feishu_user_id="uid_left_033",
        employee_no="MCE0033",
    )
    UserPersonLink.objects.create(user_id=g3.user_id, person=p_left, created_by_id=g3.user_id)
    assert services.sync_person_mapping_from_sso(p_left.pk).status == "skipped"
    assert FeishuPersonMapping.objects.count() == 0


def test_sync_sso_person_mappings_command_dry_run_apply_and_idempotency(settings):
    env = _setup_company_and_sync(settings)
    for idx in (1, 2):
        emp = f"MCE010{idx}"
        person = _create_internal_person(env, employee_no=emp, name=f"员工{idx}")
        grant = provision_access(
            tenant_key="tenant-sso", employee_no=emp, display_name=f"员工{idx}"
        )
        FeishuIdentity.objects.create(
            user_id=grant.user_id,
            app_id="sso-app",
            tenant_key="tenant-sso",
            open_id=f"ou_cmd_{idx}",
            union_id=f"on_cmd_{idx}",
            feishu_user_id=f"uid_cmd_{idx}",
            employee_no=emp,
        )
        UserPersonLink.objects.create(
            user_id=grant.user_id, person=person, created_by_id=grant.user_id
        )

    # One conflicting record to verify isolation (others still succeed).
    p_conflict = _create_internal_person(env, employee_no="MCE0103", name="冲突员工")
    g_conflict = provision_access(
        tenant_key="tenant-sso", employee_no="MCE0103", display_name="冲突员工"
    )
    FeishuIdentity.objects.create(
        user_id=g_conflict.user_id,
        app_id="sso-app",
        tenant_key="tenant-sso",
        open_id="ou_cmd_3_new",
        feishu_user_id="uid_cmd_3",
        employee_no="MCE0103",
    )
    UserPersonLink.objects.create(
        user_id=g_conflict.user_id, person=p_conflict, created_by_id=g_conflict.user_id
    )
    FeishuPersonMapping.objects.create(
        app_id="sso-app",
        tenant=env.tenant,
        person=p_conflict,
        open_id="ou_cmd_3_old",
        employee_no_snapshot="MCE0103",
    )

    # Dry-run writes nothing
    out_dry = StringIO()
    call_command("sync_sso_person_mappings", stdout=out_dry)
    dry = json.loads(out_dry.getvalue())
    assert dry["applied"] is False
    assert dry["scanned"] == 3
    assert dry["created"] == 2
    assert dry["conflicts"] == 1
    assert FeishuPersonMapping.objects.count() == 1
    assert "ou_cmd_" not in out_dry.getvalue()

    # Apply creates the 2 valid rows and leaves conflict untouched
    out_apply = StringIO()
    call_command("sync_sso_person_mappings", "--apply", stdout=out_apply)
    applied = json.loads(out_apply.getvalue())
    assert applied["applied"] is True
    assert applied["created"] == 2
    assert applied["conflicts"] == 1
    assert FeishuPersonMapping.objects.count() == 3

    # Second apply is completely idempotent
    out_repeat = StringIO()
    call_command("sync_sso_person_mappings", "--apply", stdout=out_repeat)
    repeat = json.loads(out_repeat.getvalue())
    assert repeat["created"] == 0
    assert repeat["updated"] == 0
    assert repeat["unchanged"] == 2
    assert repeat["conflicts"] == 1
    assert LoginGrant.objects.count() == 3
