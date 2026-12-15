"""独立账号确认只用已保存映射；不能随导入开通或恢复停用身份。"""

from dataclasses import replace
from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import grant_operation
from modules.hr.models import Person, PersonnelChange
from modules.iam.models import (
    FeishuIdentity,
    IntegrationAuthorityGrant,
    LoginGrant,
    PermissionScope,
    User,
    UserPersonLink,
)
from modules.iam.permission_catalog import BUSINESS_CATALOG
from modules.integration import services
from modules.integration.models import ApprovalEvidence, FeishuPersonMapping
from test_directory_confirmation import ready as confirmation_fixture  # noqa: F401
from test_directory_execution import confirmed
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_directory_resolution import decision_roster as decision_fixture  # noqa: F401
from test_hr_display import event as approval_event
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def accounts_ready(request, settings, monkeypatch):
    from modules.integration import tasks

    monkeypatch.setattr(tasks.execute_directory_import_task, "delay", lambda *args: None)
    settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED = True
    definition = BUSINESS_CATALOG["iam.provision_directory_accounts"]
    monkeypatch.setitem(
        BUSINESS_CATALOG,
        "iam.provision_directory_accounts",
        replace(definition, integration_status="integrated"),
    )
    r = request.getfixturevalue("confirmation_fixture")
    grant_operation(r.person, "iam.provision_directory_accounts", "all")
    # 当前权限修改发生在新确认预览之前，而不是默默追认旧摘要。
    confirmed(r)
    services.execute_directory_import(r.batch.pk)
    r.batch.refresh_from_db()
    assert r.batch.status == "SUCCEEDED"
    r.imported = Person.objects.get(employee_no="NEW-01")
    r.people = dict(person_ids=[r.imported.pk])
    return r


def preview(r):
    return services.preview_directory_accounts(r.actor, r.batch.pk, r.people)


def provision(r, data=None):
    data = data or dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=preview(r)["preview_digest"],
        idempotency_key="accounts-confirmation",
    )
    return services.provision_directory_accounts(r.actor, r.batch.pk, data)


def test_account_preview_does_not_open_accounts(accounts_ready):
    r = accounts_ready
    counts = [m.objects.count() for m in (User, LoginGrant, FeishuIdentity, UserPersonLink)]
    result = preview(r)
    assert result["can_confirm"] is True
    assert result["items"][0]["person_id"] == r.imported.pk
    assert result["items"][0]["status"] == "ELIGIBLE"
    assert counts == [m.objects.count() for m in (User, LoginGrant, FeishuIdentity, UserPersonLink)]
    assert "open_id" not in str(result) and "password" not in str(result)


def test_explicit_confirmation_creates_only_passwordless_nonprivileged_account(
    accounts_ready, mocker, django_capture_on_commit_callbacks
):
    r = accounts_ready
    data = dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=preview(r)["preview_digest"],
        idempotency_key="account-idempotent",
    )
    publish = mocker.patch("modules.integration.tasks.refresh_avatars_task.apply_async")
    with django_capture_on_commit_callbacks(execute=True):
        result = provision(r, data)
        assert not publish.called
    assert result["accounts_created"] == 1 and result["ready"] == 1
    grant = LoginGrant.objects.get(employee_no="NEW-01")
    user = grant.user
    assert user.is_active and not user.has_usable_password()
    assert not user.is_staff and not user.is_superuser and not user.is_integration_principal
    assert not user.groups.exists() and not user.user_permissions.exists()
    assert FeishuIdentity.objects.get(open_id="ou-new").user_id == user.pk
    assert UserPersonLink.objects.get(person=r.imported).user_id == user.pk
    with django_capture_on_commit_callbacks(execute=True):
        repeated = provision(r, data)
    publish.assert_called_once_with(args=[[r.imported.pk], None], retry=False)
    assert repeated["replayed"] is True and repeated["accounts_created"] == 1
    assert LoginGrant.objects.filter(employee_no="NEW-01").count() == 1


def test_fully_provisioned_selection_has_no_new_confirmation_action(accounts_ready):
    r = accounts_ready
    provision(r)
    result = preview(r)
    assert result["items"][0]["status"] == "READY"
    assert result["can_confirm"] is False


def test_independent_permission_is_required_even_for_import_operator(accounts_ready):
    r = accounts_ready
    PermissionScope.objects.filter(
        person=r.person, permission__codename="provision_directory_accounts"
    ).delete()
    with pytest.raises(PermissionDenied):
        preview(r)
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_edited_mapping_invalidates_account_preview(accounts_ready):
    r = accounts_ready
    data = dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=preview(r)["preview_digest"],
        idempotency_key="old-account-preview",
    )
    mapping = r.imported.feishu_mappings.get()
    mapping.version += 1
    mapping.save()
    with pytest.raises(HttpError) as error:
        provision(r, data)
    assert error.value.status_code == 409
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_disabled_existing_grant_cannot_be_reactivated(accounts_ready):
    r = accounts_ready
    disabled = User.objects.create_user(username="disabled-existing", is_active=False)
    LoginGrant.objects.create(
        user=disabled,
        employee_no="NEW-01",
        tenant_key=r.tenant.tenant_key,
        display_name="旧账号",
        is_active=False,
    )
    result = preview(r)
    assert result["can_confirm"] is False and result["items"][0]["status"] == "CONFLICT"
    with pytest.raises(HttpError):
        provision(r)
    disabled.refresh_from_db()
    assert not disabled.is_active
    assert not UserPersonLink.objects.filter(person=r.imported).exists()


def test_system_principal_cannot_be_converted_to_employee_account(accounts_ready):
    r = accounts_ready
    principal = User(username="system-principal-account", is_integration_principal=True)
    principal.set_unusable_password()
    principal.save()
    LoginGrant.objects.create(
        user=principal,
        employee_no="NEW-01",
        tenant_key=r.tenant.tenant_key,
        display_name="系统主体",
    )
    assert preview(r)["items"][0]["status"] == "CONFLICT"
    with pytest.raises(HttpError):
        provision(r)
    principal.refresh_from_db()
    assert principal.is_integration_principal
    assert not UserPersonLink.objects.filter(person=r.imported).exists()
    assert not FeishuIdentity.objects.filter(open_id="ou-new").exists()


@pytest.fixture
def pending_resignation(accounts_ready):
    r = accounts_ready
    person = r.imported
    mapping = FeishuPersonMapping.objects.get(
        person=person, tenant=r.tenant, app_id=r.config.app_id
    )
    cutoff = timezone.now() + timedelta(days=1)
    authority = IntegrationAuthorityGrant.objects.create(
        principal=User.objects.create_user(
            username="resignation-worker", is_integration_principal=True
        ),
        company=person.company,
        app_id=mapping.app_id,
        tenant_key=r.tenant.tenant_key,
        operation="RESIGNATION",
        valid_until=cutoff + timedelta(days=1),
    )
    event = approval_event(
        r, instance="directory-resignation", transport="HTTP_SIGNED", status="PROCESSED"
    )
    evidence = ApprovalEvidence.objects.create(
        event=event,
        person_mapping=mapping,
        mapping_version=mapping.version,
        authority=authority,
        authority_version=authority.version,
        person=person,
        assignment_version=person.assignment_version,
        change_type="RESIGNATION",
        subject_source="SELF_APPLICANT",
        effective_at=cutoff,
        detail_digest="a" * 64,
    )
    PersonnelChange.objects.create(
        person=person,
        company=person.company,
        source_event=event,
        approval_evidence=evidence,
        source_key=event.correlation_key,
        expected_version=person.assignment_version,
        change_type="RESIGNATION",
        status="WAITING",
        effective_at=cutoff,
        access_cutoff_at=cutoff,
    )
    Person.objects.filter(pk=person.pk).update(employment_status="LEAVING")
    return r, cutoff


@pytest.mark.parametrize("at_cutoff", [False, True], ids=["before-cutoff", "at-cutoff"])
def test_first_account_for_leaving_employee_respects_cutoff(
    pending_resignation, monkeypatch, at_cutoff
):
    r, cutoff = pending_resignation
    grants = LoginGrant.objects.filter(employee_no=r.imported.employee_no)
    assert not grants.exists()
    monkeypatch.setattr(timezone, "now", lambda: cutoff - timedelta(seconds=1))
    before = preview(r)
    assert before["can_confirm"] is True
    command = dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=before["preview_digest"],
        idempotency_key="first-account",
    )
    if at_cutoff:
        monkeypatch.setattr(timezone, "now", lambda: cutoff)
        assert preview(r)["can_confirm"] is False
        with pytest.raises(HttpError) as error:
            provision(r, command)
        assert error.value.status_code == 409
        assert not grants.exists()
    else:
        assert provision(r, command)["accounts_created"] == 1
        assert grants.get().is_active


def test_other_identity_with_same_employee_number_is_conflict(accounts_ready):
    r = accounts_ready
    stray = User.objects.create_user(username="stray-identity")
    FeishuIdentity.objects.create(
        user=stray,
        app_id=r.config.app_id,
        tenant_key=r.tenant.tenant_key,
        employee_no="NEW-01",
        open_id="ou-unrelated",
    )
    assert preview(r)["items"][0]["status"] == "CONFLICT"
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_iam_command_cannot_bypass_closed_account_switch(accounts_ready, settings):
    from modules.iam import services as iam
    from modules.iam.types import DirectoryAccountCommand

    r = accounts_ready
    mapping = r.imported.feishu_mappings.get()
    settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED = False
    with pytest.raises(HttpError) as error:
        iam.provision_directory_account(
            r.actor,
            DirectoryAccountCommand(
                company_id=r.company.pk,
                person_id=r.imported.pk,
                assignment_version=r.imported.assignment_version,
                mapping_id=mapping.pk,
                mapping_version=mapping.version,
                idempotency_key="direct-command",
            ),
        )
    assert error.value.status_code == 503
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_raw_records_account_service_is_retired_in_granular_mode(accounts_ready):
    from modules.iam import services as iam
    from modules.iam.use_cases.directory_accounts import DIRECTORY_SYNC_OPERATIONS

    r = accounts_ready
    for code in DIRECTORY_SYNC_OPERATIONS:
        grant_operation(r.person, code, "all")
    PermissionScope.objects.filter(
        person=r.person, permission__codename="provision_directory_accounts"
    ).delete()
    with pytest.raises(HttpError) as error:
        iam.sync_directory_accounts(
            r.actor,
            app_id=r.config.app_id,
            tenant_key=r.tenant.tenant_key,
            records=[
                dict(employee_no="NEW-01", open_id="ou-new", name="任意姓名", status="ACTIVE")
            ],
        )
    assert error.value.status_code == 503
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_account_http_routes_use_selection_and_confirm_protocol(accounts_ready):
    r = accounts_ready
    base = f"/api/v1/integrations/feishu/directory/batches/{r.batch.pk}/accounts"
    response = r.client.post(base + "/preview", data=r.people, content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["can_confirm"]
    response = r.client.post(
        base,
        data=dict(
            **r.people,
            expected_version=r.batch.version,
            preview_digest=response.json()["preview_digest"],
            idempotency_key="http-account-confirm",
        ),
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["accounts_created"] == 1


@pytest.mark.parametrize("ids", [[], [True], [0], [-1], [1, 1], ["1"]])
def test_account_selection_requires_distinct_positive_integer_ids(accounts_ready, ids):
    with pytest.raises(HttpError) as error:
        services.preview_directory_accounts(
            accounts_ready.actor, accounts_ready.batch.pk, dict(person_ids=ids)
        )
    assert error.value.status_code == 422


def test_scope_deny_excludes_selected_person_from_account_confirmation(accounts_ready):
    from django.http import Http404

    r = accounts_ready
    denied = grant_operation(r.person, "iam.provision_directory_accounts", "people", effect="deny")
    denied.people.add(r.imported)
    with pytest.raises(Http404):
        preview(r)
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_foreign_tenant_mapping_cannot_open_an_account(accounts_ready):
    r = accounts_ready
    from modules.integration.models import FeishuTenant

    other = FeishuTenant.objects.create(tenant_key="not-allowed")
    r.imported.feishu_mappings.update(tenant=other)
    with pytest.raises(HttpError) as error:
        preview(r)
    assert error.value.status_code == 409
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_revoke_confirmation_permission_after_preview_creates_no_account(accounts_ready):
    r = accounts_ready
    data = dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=preview(r)["preview_digest"],
        idempotency_key="revoked-account-confirmation",
    )
    PermissionScope.objects.filter(
        person=r.person, permission__codename="provision_directory_accounts"
    ).delete()
    with pytest.raises(PermissionDenied):
        provision(r, data)
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()


def test_account_audit_failure_rolls_back_accounts_not_imported_person(accounts_ready, monkeypatch):
    from modules.audit import services as audit

    r = accounts_ready
    real = audit.record_business_operation

    def fail_confirmation(**kwargs):
        if kwargs["action"] == "directory_accounts.confirmed":
            raise RuntimeError("audit unavailable")
        return real(**kwargs)

    monkeypatch.setattr(audit, "record_business_operation", fail_confirmation)
    with pytest.raises(RuntimeError):
        provision(r)
    assert Person.objects.filter(employee_no="NEW-01").exists()
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()
    assert not FeishuIdentity.objects.filter(open_id="ou-new").exists()
    assert not UserPersonLink.objects.filter(person=r.imported).exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_account_confirmations_create_one_account(accounts_ready):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    r = accounts_ready
    data = dict(
        **r.people,
        expected_version=r.batch.version,
        preview_digest=preview(r)["preview_digest"],
        idempotency_key="concurrent-account-confirm",
    )
    barrier = Barrier(2)

    def submit():
        close_old_connections()
        try:
            actor = User.objects.get(pk=r.actor.pk)
            barrier.wait(timeout=10)
            return services.provision_directory_accounts(actor, r.batch.pk, data)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        results = [f.result(timeout=40) for f in futures]
    assert sorted(result["replayed"] for result in results) == [False, True]
    assert LoginGrant.objects.filter(employee_no="NEW-01").count() == 1


def test_leaving_without_accepted_resignation_gets_no_first_account(accounts_ready):
    # 首次开通对离职中人员只认已核验离职计划的截止；没有计划就无法确定截止，不能开通。
    r = accounts_ready
    Person.objects.filter(pk=r.imported.pk).update(employment_status="LEAVING")
    assert preview(r)["can_confirm"] is False
    with pytest.raises(HttpError) as error:
        provision(r)
    assert error.value.status_code == 409
    assert not LoginGrant.objects.filter(employee_no="NEW-01").exists()
