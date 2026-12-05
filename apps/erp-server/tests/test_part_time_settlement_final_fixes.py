"""Real session capabilities and payment eligibility regressions from final review."""

import pytest
from django.contrib.auth.models import Permission

import test_finance_approval_records as fixtures
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.iam.models import FeishuIdentity, PermissionScope
from test_part_time_settlement_import import prepare

configure = fixtures.configure
config = fixtures.config
pytestmark = pytest.mark.django_db
CODES = (
    "view_part_time_settlements_all",
    "reveal_part_time_identity",
    "link_part_time_settlement_person",
)


@pytest.mark.parametrize("mode", ["LEGACY", "GRANULAR"])
@pytest.mark.parametrize("kind", ["hr", "finance", "dual", "none"])
def test_actual_session_capabilities_use_explicit_current_module_grants(
    settings, client, mode, kind
):
    actor, person = create_ready_actor(settings)
    if mode == "GRANULAR":
        activate_granular_permissions()

    def grant(code):
        if mode == "GRANULAR":
            grant_operation(person, code)
        else:
            app, name = code.split(".")
            actor.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=name)
            )

    if kind in {"hr", "dual"}:
        grant("annotation." + CODES[0])
    if kind != "none":
        grant("annotation." + CODES[1])
        grant("annotation." + CODES[2])
    if kind in {"finance", "dual"}:
        grant("integration.view_finance_approval")
        grant("integration.read_finance_approval")
        if mode == "GRANULAR":
            grant("iam.access_finance")
            if kind == "finance":
                before = services.capabilities(actor)["operations"]
                assert before["annotation." + CODES[1]] is False
                assert before["annotation." + CODES[2]] is False
                grant("iam.fin_finance_approval_approval_type_view")
                grant("iam.fin_finance_approval_attachments_view")
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get("/api/v1/annotation-projects/capabilities")
    assert response.status_code == 200
    operations = response.json()["operations"]
    assert operations["annotation." + CODES[0]] is (kind in {"hr", "dual"})
    assert operations["annotation." + CODES[1]] is (kind != "none")
    assert operations["annotation." + CODES[2]] is (kind in {"finance", "dual"})
    if kind == "hr":
        if mode == "GRANULAR":
            assert response.json()["finance_access"] is False
        assert operations["integration.read_finance_approval"] is False
        assert operations["annotation.allocate_cash_entry"] is False
    # Prime the stale caller's permission cache, then revoke persisted authority.
    actor.has_perm("annotation." + CODES[1])
    actor.user_permissions.clear()
    PermissionScope.objects.filter(person=person).delete()
    stale = services.capabilities(actor)["operations"]
    assert all(stale["annotation." + code] is False for code in CODES)
    response = client.get("/api/v1/annotation-projects/capabilities")
    assert response.status_code == 200
    assert all(response.json()["operations"]["annotation." + code] is False for code in CODES)
    actor.is_active = False
    actor.save(update_fields=["is_active"])
    assert all(
        services.capabilities(actor)["operations"]["annotation." + code] is False for code in CODES
    )
    assert client.get("/api/v1/annotation-projects/capabilities").status_code in {401, 403}


@pytest.mark.parametrize(
    "change",
    [
        {"conclusion": "PENDING"},
        {"conclusion": "REJECTED"},
        {"approved_amount": None},
        {"project_match": "UNMATCHED"},
        {"project_id": None, "project_match": "UNMATCHED"},
        {"last_success_at": None},
        {"read_at": None, "read_status": "FAILED"},
        {"source_approval_code": "stale"},
        {"currency": "USD"},
    ],
)
def test_payment_affordance_rejects_ineligible_source(config, monkeypatch, change):
    from django.contrib.auth import get_user_model

    from modules.annotation.models import Customer, Project
    from modules.integration.models import FinanceApprovalRecord

    row = prepare(config, monkeypatch, copies=1)
    project = Project.objects.create(
        project_code="ELIGIBLE",
        project_name="Eligible",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(project=project, project_match="MATCHED")
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(**change)
    actor = get_user_model().objects.create_superuser(username="eligibility")
    assert services.part_time_settlement_detail(actor, row.pk)["can_link_payment"] is False


def test_ready_payment_affordance_ignores_attachment_person_and_cost_progress(config, monkeypatch):
    from django.contrib.auth import get_user_model

    from modules.annotation.models import Customer, Project
    from modules.integration.models import FinanceApprovalRecord

    row = prepare(config, monkeypatch, copies=1)
    project = Project.objects.create(
        project_code="READY",
        project_name="Ready",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(project=project, project_match="MATCHED")
    row.part_time_archives.update(state="FAILED", error_code="synthetic")
    actor = get_user_model().objects.create_superuser(username="ready")
    assert services.part_time_settlement_detail(actor, row.pk)["can_link_payment"] is True


@pytest.mark.parametrize("all_read", [False, True])
def test_payment_affordance_keeps_finance_field_rights_with_dual_read_grant(
    config, monkeypatch, settings, all_read
):
    from modules.annotation.models import Customer, Project
    from modules.hr.models import Person
    from modules.iam.finance_field_catalog import FINANCE_FIELDS
    from modules.integration.models import FinanceApprovalRecord

    row = prepare(config, monkeypatch, copies=1)
    project = Project.objects.create(
        project_code="FIELDS",
        project_name="Fields",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(project=project, project_match="MATCHED")
    actor, person = create_ready_actor(settings)
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["test-tenant", fixtures.TENANT]
    Person.objects.filter(pk=person.pk).update(company=config.company)
    activate_granular_permissions()
    for code in ("iam.access_finance", "integration.view_finance_approval"):
        grant_operation(person, code)
    for field in FINANCE_FIELDS["finance_approval"].values():
        grant_operation(person, field.code())
    if all_read:
        grant_operation(person, "annotation.view_part_time_settlements_all")
    assert services.part_time_settlement_detail(actor, row.pk)["can_link_payment"] is True
    grant_operation(
        person, FINANCE_FIELDS["finance_approval"]["approved_amount"].code(), effect="deny"
    )
    detail = services.part_time_settlement_detail(actor, row.pk)
    if all_read:
        assert detail["approved_amount"] == "1200.00"
    assert detail["can_link_payment"] is False


def test_list_checks_each_record_source_when_configuration_validity_is_shared(config, monkeypatch):
    from django.contrib.auth import get_user_model

    from modules.annotation.models import Customer, Project
    from modules.integration.models import FinanceApprovalRecord

    row = prepare(config, monkeypatch, copies=1)
    project = Project.objects.create(
        project_code="MIXED",
        project_name="Mixed",
        customer=Customer.objects.create(customer_name="Synthetic"),
    )
    FinanceApprovalRecord.objects.filter(pk=row.pk).update(project=project, project_match="MATCHED")
    stale = FinanceApprovalRecord.objects.get(pk=row.pk)
    stale.pk = None
    stale.source_instance_code = "stale-same-config"
    stale.source_approval_code = "unconfigured-definition"
    stale.save()
    actor = get_user_model().objects.create_superuser(username="mixed")
    items = {item["id"]: item for item in services.part_time_settlements(actor)["items"]}
    assert items[row.pk]["can_link_payment"] is True
    assert items[stale.pk]["can_link_payment"] is False
    config.read_enabled = False
    config.save(update_fields=["read_enabled"])
    items = services.part_time_settlements(actor)["items"]
    assert len(items) == 2
    assert all(item["can_link_payment"] is False for item in items)


def test_source_retry_replays_uncertain_request_and_accepts_next_version(config, monkeypatch):
    from django.contrib.auth import get_user_model
    from ninja.testing import TestClient

    from modules.integration.finance_approval_api import router
    from modules.integration.models import FinanceApprovalRecord

    row = prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_superuser(username="repeat-retry")
    api = TestClient(router)
    path = f"/{row.pk}/retry"
    request = {"version": row.version, "idempotency_key": "version-one"}
    first = api.post(path, json=request, auth=actor)
    assert first.status_code == 202
    replay = api.post(path, json=request, auth=actor)
    assert replay.status_code == 202
    assert replay.json()["id"] == first.json()["id"]
    current = FinanceApprovalRecord.objects.get(pk=row.pk)
    assert current.version > row.version
    second = api.post(
        path, json={"version": current.version, "idempotency_key": "version-two"}, auth=actor
    )
    assert second.status_code == 202
    assert second.json()["id"] != first.json()["id"]


@pytest.mark.parametrize("capability", CODES)
def test_settlement_permissions_are_covered_as_manual_grants(capability):
    from modules.iam.use_cases.permission_conversion import converter_coverage

    code = "annotation." + capability
    coverage = converter_coverage()
    assert code in coverage["manual_only_operations"]
    assert code not in coverage["implemented_operations"]
    assert code not in coverage["missing_operations"]


@pytest.mark.parametrize(
    "legacy",
    ["hr.manage_people", "annotation.manage_all_projects", "integration.view_finance_approval"],
)
@pytest.mark.parametrize("explicit", [False, True])
def test_conversion_preview_does_not_infer_settlement_grants(settings, legacy, explicit):
    from django.contrib.auth import get_user_model

    from modules.iam import services as iam

    actor, person = create_ready_actor(settings)
    app, name = legacy.split(".")
    actor.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=name))
    if legacy == "integration.view_finance_approval":
        actor.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="integration", codename="read_finance_approval"
            )
        )
    module_codes = {"annotation." + code for code in CODES}
    if explicit:
        for code in module_codes:
            grant_operation(person, code)
    rows = PermissionScope.objects.filter(person=person, permission__codename__in=CODES)
    before = list(rows.order_by("pk").values())
    admin = get_user_model().objects.create_superuser(username="converter-review-admin")
    report = iam.preview_permission_conversion(admin)
    targets = {
        operation["permission_code"]
        for source in report["candidate_sources"]
        for operation in source["operations"]
    }
    assert targets.isdisjoint(module_codes)
    assert module_codes <= set(report["converter_coverage"]["manual_only_operations"])
    assert module_codes.isdisjoint(report["converter_coverage"]["missing_operations"])
    assert list(rows.order_by("pk").values()) == before
    assert rows.count() == (3 if explicit else 0)
    if explicit:
        pending = {
            item["permission_code"]
            for item in report["pending_configurations"]
            if item["source_type"] == "scope"
        }
        assert module_codes <= pending
