from unittest.mock import Mock

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.hr import services as hr
from modules.hr.models import PendingOnboarding, Person
from modules.iam.models import LoginGrant, UserPersonLink
from modules.integration import services
from modules.integration.direct_contract_types import DirectContractPreparation
from modules.integration.feishu.contact_client import FeishuContactClient
from modules.integration.feishu.oauth_client import FeishuError
from modules.integration.models import FeishuPersonMapping, FeishuSyncConfig, FeishuTenant
from modules.organization.models import Organization


def flags(**changes):
    return dict(
        is_activated=True,
        is_frozen=False,
        is_resigned=False,
        is_exited=False,
        is_unjoin=False,
        **changes,
    )


def test_contact_states_are_read_by_explicit_ids_and_keep_absence_unknown(settings):
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "test-app", "test-secret"
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"items": [{"open_id": "ou_1", "employee_no": "E1", "status": flags()}]},
            },
        )

    client = FeishuContactClient(httpx.MockTransport(handler))
    result = client.fetch_employment_states(["ou_1", "ou_missing"])
    assert result == {"ou_1": {"employee_no": "E1", "status": flags()}}
    assert calls[-1].url.params.get_list("user_ids") == ["ou_1", "ou_missing"]
    assert calls[-1].url.params["user_id_type"] == "open_id"


@pytest.mark.parametrize("bad", ["missing", "duplicate", "foreign"])
def test_bad_upstream_status_or_identity_is_rejected(settings, bad):
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "test-app", "test-secret"
    row = {"open_id": "ou_1", "employee_no": "E1", "status": flags()}
    if bad == "missing":
        del row["status"]["is_frozen"]
    if bad == "foreign":
        row["open_id"] = "ou_other"

    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token"})
        return httpx.Response(
            200, json={"code": 0, "data": {"items": [row, row] if bad == "duplicate" else [row]}}
        )

    with pytest.raises(FeishuError):
        FeishuContactClient(httpx.MockTransport(handler)).fetch_employment_states(["ou_1"])


@pytest.fixture
def roster(settings, monkeypatch):
    settings.FEISHU_APPROVAL_APP_PROFILE = "hr"
    settings.FEISHU_HR_APP_ID, settings.FEISHU_HR_APP_SECRET = "test-hr", "test-secret"
    settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET = "test-hr", "test-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant"]
    monkeypatch.setattr(FeishuContactClient, "list_directory_users", lambda self: [])
    actor = get_user_model().objects.create_superuser(username="employment-admin")
    tenant = FeishuTenant.objects.create(tenant_key="test-tenant")
    company = Organization.objects.create(
        organization_code="C1", organization_name="测试公司", organization_type="COMPANY"
    )
    FeishuSyncConfig.objects.create(
        app_id="test-hr", tenant=tenant, company=company, read_enabled=True
    )
    people = []
    for i in range(4):
        person = Person.objects.create(employee_no=f"E{i}", name=f"测试{i}", company=company)
        people.append(person)
        if i != 3:
            FeishuPersonMapping.objects.create(
                app_id="test-hr",
                tenant=tenant,
                person=person,
                open_id=f"ou_{i}",
                employee_no_snapshot=person.employee_no,
            )
    return actor, people


@pytest.mark.django_db
def test_preview_apply_replay_and_frozen_are_distinct(roster, monkeypatch):
    actor, people = roster
    source = {
        "ou_0": {"employee_no": "E0", "status": flags()},
        "ou_1": {"employee_no": "E1", "status": {**flags(), "is_resigned": True}},
        "ou_2": {"employee_no": "E2", "status": {**flags(), "is_frozen": True}},
    }
    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", lambda self, ids: source)
    preview = services.sync_feishu_employment(actor, batch_key="batch-1")
    assert preview["counts"] == {"EMPLOYED": 1, "LEFT": 1, "REVIEW": 1, "UNMAPPED": 1}
    assert not Person.objects.exclude(employment_status=None).exists()
    result = services.sync_feishu_employment(
        actor, batch_key="batch-1", expected_digest=preview["digest"]
    )
    assert result["updated"] == 2
    assert Person.objects.get(pk=people[0].pk).employment_status == "EMPLOYED"
    departed = Person.objects.get(pk=people[1].pk)
    assert (departed.employment_status, departed.status) == ("LEFT", "INACTIVE")
    assert Person.objects.get(pk=people[2].pk).employment_status is None
    count = BusinessOperation.objects.count()
    replay = services.sync_feishu_employment(
        actor, batch_key="batch-1", expected_digest=preview["digest"]
    )
    assert replay == result
    assert BusinessOperation.objects.count() == count


@pytest.mark.django_db
def test_activated_account_keeps_pending_person_eligible_for_first_contract(roster, monkeypatch):
    actor, people = roster
    person = people[0]
    person.employment_status = "PENDING_ONBOARDING"
    person.save(update_fields=["employment_status"])
    case = PendingOnboarding.objects.create(
        person=person,
        details={
            "formal_candidate_source": "feishu-candidate:test:one",
            "employee_no": person.employee_no,
            "feishu_account": {"activation_status": "activated"},
        },
    )
    monkeypatch.setattr(
        FeishuContactClient,
        "fetch_employment_states",
        lambda self, ids: {
            "ou_0": {"employee_no": "E0", "status": flags()},
            "ou_1": {"employee_no": "E1", "status": flags()},
        },
    )
    preview = services.sync_feishu_employment(actor, batch_key="pending")
    assert {
        "person_id": person.pk,
        "employee_no": person.employee_no,
        "person_name": person.name,
        "reason": "pending_onboarding",
    } in preview["issues"]
    result = services.sync_feishu_employment(
        actor, batch_key="pending", expected_digest=preview["digest"]
    )
    assert result["updated"] == 1
    people[1].refresh_from_db()
    assert people[1].employment_status == "EMPLOYED"
    person.refresh_from_db()
    assert person.employment_status == "PENDING_ONBOARDING"

    provider = Mock()
    provider.prepare.return_value = DirectContractPreparation(
        person_id=person.pk,
        account_activated=True,
        materials_ready=True,
        configuration_verified=True,
        existing_task=False,
        template_payload={"signTemplateId": "formal"},
    )
    provider.launch.return_value = "first-task"
    monkeypatch.setattr(services, "get_direct_contract_provider", lambda: provider)
    assert hr.process_direct_onboarding_contract(case.pk) == "launched"
    provider.launch.assert_called_once()


@pytest.mark.django_db
def test_locked_employment_write_rejects_pending_onboarding(roster):
    actor, people = roster
    person = people[0]
    person.employment_status = "PENDING_ONBOARDING"
    person.save(update_fields=["employment_status"])
    row = {
        "person_id": person.pk,
        "employee_no": person.employee_no,
        "updated_at": person.updated_at.isoformat(),
        "target": "EMPLOYED",
    }
    with pytest.raises(HttpError) as exc:
        hr.apply_directory_employment_states(
            actor,
            [row],
            batch_key="pending",
            app_id="test-hr",
            digest="test",
            tenant_key="test-tenant",
        )
    assert exc.value.status_code == 409
    person.refresh_from_db()
    assert person.employment_status == "PENDING_ONBOARDING"


@pytest.mark.django_db
def test_identity_conflict_and_closed_person_are_not_overwritten(roster, monkeypatch):
    actor, people = roster
    people[0].employment_status = "LEFT"
    people[0].save()
    monkeypatch.setattr(
        FeishuContactClient,
        "fetch_employment_states",
        lambda self, ids: {
            "ou_0": {"employee_no": "E0", "status": flags()},
            "ou_1": {"employee_no": "WRONG", "status": flags()},
        },
    )
    result = services.sync_feishu_employment(actor, batch_key="conflict")
    assert result["counts"] == {"REVIEW": 3, "UNMAPPED": 1}
    assert result["updated"] == 0
    assert Person.objects.get(pk=people[0].pk).employment_status == "LEFT"


@pytest.mark.django_db
def test_denied_actor_cannot_read_or_apply(roster, monkeypatch):
    actor, _ = roster
    actor.is_superuser = False
    actor.save()

    def should_not_read(*args):
        raise AssertionError("denied actor must not read Feishu")

    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", should_not_read)
    with pytest.raises(PermissionDenied):
        services.sync_feishu_employment(actor, batch_key="denied")


@pytest.mark.django_db
def test_upstream_failure_has_no_person_write(roster, monkeypatch):
    actor, _ = roster

    def fail(*args):
        raise FeishuError("feishu_unavailable")

    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", fail)
    with pytest.raises(FeishuError):
        services.sync_feishu_employment(actor, batch_key="failed")
    assert not Person.objects.exclude(employment_status=None).exists()


@pytest.mark.django_db
def test_explicit_departure_revokes_existing_access_but_does_not_create_an_account(
    roster, monkeypatch
):
    actor, people = roster
    user = get_user_model().objects.create(username="departing-user")
    grant = LoginGrant.objects.create(
        user=user, tenant_key="test-tenant", employee_no="E1", display_name="员工"
    )
    UserPersonLink.objects.create(user=user, person=people[1], created_by=actor)
    before_version = user.auth_version
    monkeypatch.setattr(
        FeishuContactClient,
        "fetch_employment_states",
        lambda self, ids: {"ou_1": {"employee_no": "E1", "status": {**flags(), "is_exited": True}}},
    )
    preview = services.sync_feishu_employment(actor, batch_key="departure")
    services.sync_feishu_employment(actor, batch_key="departure", expected_digest=preview["digest"])
    user.refresh_from_db()
    grant.refresh_from_db()
    assert not user.is_active and not grant.is_active
    assert user.auth_version == before_version + 1
    assert LoginGrant.objects.count() == 1
    assert UserPersonLink.objects.count() == 1


@pytest.mark.django_db
def test_departed_person_revokes_preopened_unlinked_account_only_in_allowed_tenant(
    roster, monkeypatch
):
    actor, _ = roster
    user = get_user_model().objects.create(username="unlinked-departed")
    other = get_user_model().objects.create(username="other-tenant")
    grant = LoginGrant.objects.create(
        user=user, tenant_key="test-tenant", employee_no="E1", display_name="员工"
    )
    foreign = LoginGrant.objects.create(
        user=other, tenant_key="other-tenant", employee_no="E1", display_name="另租户"
    )
    monkeypatch.setattr(
        FeishuContactClient,
        "fetch_employment_states",
        lambda self, ids: {
            "ou_1": {"employee_no": "E1", "status": {**flags(), "is_resigned": True}}
        },
    )
    preview = services.sync_feishu_employment(actor, batch_key="unlinked")
    services.sync_feishu_employment(actor, batch_key="unlinked", expected_digest=preview["digest"])
    grant.refresh_from_db()
    foreign.refresh_from_db()
    user.refresh_from_db()
    other.refresh_from_db()
    assert not grant.is_active and not user.is_active
    assert foreign.is_active and other.is_active
    assert not UserPersonLink.objects.exists()


@pytest.mark.django_db
def test_changed_preview_or_disabled_reading_cannot_apply(roster, monkeypatch):
    actor, people = roster
    states = {"ou_0": {"employee_no": "E0", "status": flags()}}
    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", lambda self, ids: states)
    preview = services.sync_feishu_employment(actor, batch_key="stale")
    states["ou_0"]["status"]["is_frozen"] = True
    with pytest.raises(HttpError, match="已变化"):
        services.sync_feishu_employment(actor, batch_key="stale", expected_digest=preview["digest"])
    assert Person.objects.get(pk=people[0].pk).employment_status is None
    FeishuSyncConfig.objects.update(read_enabled=False)
    with pytest.raises(HttpError, match="关闭"):
        services.sync_feishu_employment(actor, batch_key="closed")


@pytest.mark.django_db
def test_audit_failure_rolls_back_entire_batch_including_revocation(roster, monkeypatch):
    from modules.audit import services as audit

    actor, people = roster
    user = get_user_model().objects.create(username="rollback-user")
    grant = LoginGrant.objects.create(
        user=user, tenant_key="test-tenant", employee_no="E1", display_name="员工"
    )
    UserPersonLink.objects.create(user=user, person=people[1], created_by=actor)
    states = {
        "ou_0": {"employee_no": "E0", "status": flags()},
        "ou_1": {"employee_no": "E1", "status": {**flags(), "is_resigned": True}},
    }
    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", lambda self, ids: states)
    preview = services.sync_feishu_employment(actor, batch_key="rollback")
    original = audit.record_business_operation

    def fail_second(**kwargs):
        if kwargs.get("object_id") == people[1].pk:
            raise RuntimeError("audit unavailable")
        return original(**kwargs)

    monkeypatch.setattr(audit, "record_business_operation", fail_second)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.sync_feishu_employment(
            actor, batch_key="rollback", expected_digest=preview["digest"]
        )
    assert not Person.objects.exclude(employment_status=None).exists()
    user.refresh_from_db()
    grant.refresh_from_db()
    assert user.is_active and grant.is_active
    assert not BusinessOperation.objects.exists()


@pytest.mark.django_db
def test_expired_state_read_does_not_apply(roster, monkeypatch):
    from modules.integration.use_cases import employment_sync

    actor, people = roster
    clock = [0]
    monkeypatch.setattr(employment_sync, "monotonic", lambda: clock[0], raising=False)

    def slow_read(self, ids):
        clock[0] = 121
        return {"ou_0": {"employee_no": "E0", "status": flags()}}

    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", slow_read)
    with pytest.raises(HttpError, match="超时"):
        services.sync_feishu_employment(actor, batch_key="expired")
    assert Person.objects.get(pk=people[0].pk).employment_status is None


@pytest.mark.django_db
def test_unique_employee_number_can_update_unmapped_person_without_creating_identity(
    roster, monkeypatch
):
    actor, people = roster
    monkeypatch.setattr(
        FeishuContactClient,
        "list_directory_users",
        lambda self: [{"open_id": "ou_new", "employee_no": "E3"}],
    )
    monkeypatch.setattr(
        FeishuContactClient,
        "fetch_employment_states",
        lambda self, ids: {"ou_new": {"employee_no": "E3", "status": flags()}},
    )
    preview = services.sync_feishu_employment(actor, batch_key="missing-mapping")
    assert preview["counts"] == {"REVIEW": 3, "EMPLOYED": 1}
    services.sync_feishu_employment(
        actor, batch_key="missing-mapping", expected_digest=preview["digest"]
    )
    assert Person.objects.get(pk=people[3].pk).employment_status == "EMPLOYED"
    assert FeishuPersonMapping.objects.count() == 3
    assert not LoginGrant.objects.exists() and not UserPersonLink.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "rows",
    [
        [
            {"open_id": "ou_duplicate_a", "employee_no": "E3"},
            {"open_id": "ou_duplicate_b", "employee_no": "E3"},
        ],
        [{"open_id": "ou_0", "employee_no": "E3"}],
    ],
)
def test_ambiguous_employee_or_claimed_open_id_is_not_used(roster, monkeypatch, rows):
    actor, people = roster
    monkeypatch.setattr(FeishuContactClient, "list_directory_users", lambda self: rows)
    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", lambda self, ids: {})
    preview = services.sync_feishu_employment(actor, batch_key="ambiguous")
    assert preview["counts"] == {"REVIEW": 3, "UNMAPPED": 1}
    services.sync_feishu_employment(actor, batch_key="ambiguous", expected_digest=preview["digest"])
    assert Person.objects.get(pk=people[3].pk).employment_status is None


@pytest.mark.django_db
def test_supplemental_account_claimed_during_read_aborts_apply(roster, monkeypatch):
    actor, people = roster
    monkeypatch.setattr(
        FeishuContactClient,
        "list_directory_users",
        lambda self: [{"open_id": "ou_new", "employee_no": "E3"}],
    )
    states = {"ou_new": {"employee_no": "E3", "status": flags()}}
    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", lambda self, ids: states)
    preview = services.sync_feishu_employment(actor, batch_key="claim-race")
    other_company = Organization.objects.create(
        organization_code="C2", organization_name="另一公司", organization_type="COMPANY"
    )
    other = Person.objects.create(employee_no="OTHER", name="另一人员", company=other_company)
    tenant = FeishuTenant.objects.get(tenant_key="test-tenant")

    def claim_during_read(self, ids):
        FeishuPersonMapping.objects.create(
            app_id="test-hr",
            tenant=tenant,
            person=other,
            open_id="ou_new",
            employee_no_snapshot="OTHER",
        )
        return states

    monkeypatch.setattr(FeishuContactClient, "fetch_employment_states", claim_during_read)
    with pytest.raises(HttpError, match="占用"):
        services.sync_feishu_employment(
            actor, batch_key="claim-race", expected_digest=preview["digest"]
        )
    assert Person.objects.get(pk=people[3].pk).employment_status is None
