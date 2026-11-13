from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import attach_company_fixture, create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import Customer, Project, ProjectInitiationRequest
from modules.iam.models import BusinessPermissionCutover, FeishuIdentity

pytestmark = pytest.mark.django_db


def test_creation_permission_is_registered_for_manual_assignment():
    assert Permission.objects.filter(
        content_type__app_label="annotation", codename="create_subproject"
    ).exists()


@pytest.fixture(params=["LEGACY", "GRANULAR"])
def subproject_fixture(settings, request):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": request.param})
    creator, person = create_ready_actor(settings, suffix="child-pm")
    attach_company_fixture(person)
    other, other_person = create_ready_actor(settings, suffix="parent-pm")
    pa, pa_person = create_ready_actor(settings, suffix="child-pa")
    pa_person.employment_status = "EMPLOYED"
    pa_person.save(update_fields=["employment_status"])
    customer = Customer.objects.create(customer_name="主项目客户", project_prefix="SUB")
    parent = Project.objects.create(
        project_code="MAIN-1",
        project_name="主项目",
        customer=customer,
        pm=other_person,
        status="OPERATING",
        started_on=date(2026, 10, 1),
        business_type="标注",
        terminal="平台A",
        risk_level="低",
        execution_plan="执行计划",
        remarks="继承备注",
        project_tag="图像",
    )
    parent.role_assignments.create(role="PA", person=pa_person)
    for actor, owner in ((creator, person), (pa, pa_person)):
        actor.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename="view_project")
        )
        grant_operation(owner, "annotation.view_application", "self")
        grant_operation(owner, "annotation.edit_application", "self")
    grant = grant_operation(person, "annotation.create_subproject", "self")
    # New child writes are PMO operations; the assigned PM remains a separate
    # validated identity (this fixture deliberately selects the initiator).
    for code in (
        "assign_application_pm",
        "direct_create_project",
        "view_application",
        "edit_application",
    ):
        grant_operation(person, "annotation." + code)
        creator.user_permissions.add(
            Permission.objects.get(content_type__app_label="annotation", codename=code)
        )
    grant_operation(
        person, "annotation.view_project", "all" if request.param == "LEGACY" else "self"
    )
    for code in ("view_quotation", "change_quotation"):
        grant_operation(person, "annotation." + code, "self")

    def preview(project=parent, actor=creator):
        return services.subproject_inheritance(actor, project.pk)

    def save(*, project=parent, actor=creator, **extra):
        inheritance = preview(project, actor)
        return services.save_subproject_application(
            actor,
            {
                "parent_id": project.pk,
                "parent_version": inheritance["parent_version"],
                "inheritance_token": inheritance["inheritance_token"],
                "idempotency_key": "first-draft",
                "pm_id": person.pk,
                **extra,
            },
        )

    return SimpleNamespace(
        creator=creator,
        person=person,
        other=other,
        other_person=other_person,
        pa=pa,
        pa_person=pa_person,
        parent=parent,
        customer=customer,
        grant=grant,
        save=save,
        preview=preview,
        mode=request.param,
    )


def test_child_pm_is_creator_and_quote_is_not_inherited(subproject_fixture):
    f = subproject_fixture
    result = f.save(project_name="新子项目", quotation=None)
    application = ProjectInitiationRequest.objects.get(pk=result["id"])
    assert application.responsible_pm_id == f.person.pk
    assert application.parent_id == f.parent.pk
    assert application.quotation is None
    assert application.snapshot["customer_id"] == f.customer.pk
    assert application.snapshot["pa_ids"] == [f.pa_person.pk]
    assert application.snapshot["pa_people"][0]["name"] == f.pa_person.name
    assert application.snapshot["terminal"] == "平台A"
    assert application.snapshot["remarks"] == "继承备注"
    assert application.requirement_id is None
    assert application.project_type == "SUBPROJECT"
    assert result["can_direct_initiate"] is False
    assert result["can_submit"] is False


def test_blank_name_and_quote_are_valid_draft(subproject_fixture):
    result = subproject_fixture.save()
    assert result["snapshot"]["project_name"] == ""
    assert result["quotation"] is None
    assert result["status"] == "EDITING"


def test_cross_pm_selection_does_not_grant_full_project_read(subproject_fixture):
    f = subproject_fixture
    page = services.subproject_parent_options(f.creator, {"search": "MAIN"})
    assert [row["id"] for row in page["items"]] == [f.parent.pk]
    assert "quotation" not in page["items"][0]
    with pytest.raises((PermissionDenied, Http404)):
        services.project_detail(f.creator, f.parent.pk)
    assert f.preview()["snapshot"]["customer_name"] == "主项目客户"


def test_pa_read_and_application_grants_do_not_grant_creation(subproject_fixture):
    f = subproject_fixture
    with pytest.raises(PermissionDenied):
        services.subproject_parent_options(f.pa, {})
    with pytest.raises(PermissionDenied):
        services.subproject_inheritance(f.pa, f.parent.pk)
    assert ProjectInitiationRequest.objects.count() == 0


def test_expired_creation_permission_is_rechecked_on_save(subproject_fixture):
    f = subproject_fixture
    preview = f.preview()
    f.grant.valid_until = timezone.now() - timedelta(seconds=1)
    f.grant.save(update_fields=["valid_until"])
    with pytest.raises(PermissionDenied):
        services.save_subproject_application(
            f.creator,
            {
                "parent_id": f.parent.pk,
                "parent_version": preview["parent_version"],
                "inheritance_token": preview["inheritance_token"],
                "idempotency_key": "expired",
            },
        )


@pytest.mark.parametrize(
    "tamper", [{"responsible_pm_id": 1}, {"customer_id": 1}, {"snapshot": {}}, {"unknown": "bad"}]
)
def test_draft_rejects_client_inheritance_or_pm_tampering(subproject_fixture, tamper):
    with pytest.raises(HttpError) as error:
        subproject_fixture.save(**tamper)
    assert error.value.status_code == 422
    assert not ProjectInitiationRequest.objects.exists()


def test_pmo_detail_entry_keeps_parent_fixed_across_parent_pm_changes(subproject_fixture):
    f = subproject_fixture
    result = f.save(entry_source="PROJECT_DETAIL", entry_parent_id=f.parent.pk)
    f.parent.pm = f.person
    f.parent.save(update_fields=["pm"])
    saved = f.save(
        application_id=result["id"],
        version=result["version"],
        idempotency_key="edit-detail",
        entry_source="PROJECT_DETAIL",
        entry_parent_id=f.parent.pk,
    )
    assert saved["parent_id"] == f.parent.pk and saved["entry_parent_id"] == f.parent.pk


@pytest.mark.parametrize("change", ["version", "field", "role"])
def test_save_rejects_stale_parent_preview(subproject_fixture, change):
    f = subproject_fixture
    preview = f.preview()
    if change == "role":
        f.pa_person.name = "变更后的PA"
        f.pa_person.save(update_fields=["name"])
    else:
        field, value = ("version", 2) if change == "version" else ("terminal", "平台B")
        Project.objects.filter(pk=f.parent.pk).update(**{field: value})
    with pytest.raises(HttpError) as error:
        services.save_subproject_application(
            f.creator,
            {
                "parent_id": f.parent.pk,
                "parent_version": preview["parent_version"],
                "inheritance_token": preview["inheritance_token"],
                "idempotency_key": "stale",
            },
        )
    assert error.value.status_code == 409


def test_parent_change_reloads_inheritance_and_preserves_explicit_name_and_quote(
    subproject_fixture,
):
    f = subproject_fixture
    first = f.save(
        project_name="保留名称", quotation={"pricing_method": "计件", "unit_price": "1.250000"}
    )
    second_parent = Project.objects.create(
        project_code="MAIN-2",
        project_name="另一个主项目",
        customer=f.customer,
        pm=f.other_person,
        terminal="平台B",
        status="CLOSED",
    )
    result = f.save(
        project=second_parent,
        application_id=first["id"],
        version=first["version"],
        idempotency_key="change-parent",
    )
    assert result["snapshot"]["project_name"] == "保留名称"
    assert result["quotation"] == {
        "pricing_method": "计件",
        "unit_price": "1.250000",
        "currency": "CNY",
    }
    assert result["snapshot"]["terminal"] == "平台B"
    assert result["parent_id"] == second_parent.pk


@pytest.mark.parametrize("state", ["VOIDED", "child"])
def test_rejects_void_or_nested_parent(subproject_fixture, state):
    f = subproject_fixture
    if state == "child":
        root = Project.objects.create(project_code="ROOT", project_name="root", customer=f.customer)
        f.parent.parent = root
        f.parent.save(update_fields=["parent"])
    else:
        f.parent.status = state
        f.parent.save(update_fields=["status"])
    assert f.parent.pk not in {
        row["id"] for row in services.subproject_parent_options(f.creator, {})["items"]
    }
    with pytest.raises(HttpError) as error:
        f.preview()
    assert error.value.status_code == 422


def test_save_is_idempotent_and_conflicting_reuse_fails(subproject_fixture):
    f = subproject_fixture
    result = f.save(project_name="一次")
    assert f.save(project_name="一次")["id"] == result["id"]
    with pytest.raises(HttpError) as error:
        f.save(project_name="篡改")
    assert error.value.status_code == 409
    assert ProjectInitiationRequest.objects.count() == 1


@pytest.mark.parametrize(
    "operation",
    [
        "save_application",
        "submit_application",
        "withdraw_application",
        "direct_initiate_application",
    ],
)
def test_ordinary_mutations_cannot_process_child_drafts(subproject_fixture, operation):
    f = subproject_fixture
    result = f.save()
    with pytest.raises((HttpError, Http404)) as error:
        getattr(services, operation)(f.creator, result["id"], {"version": 1, "reason": "撤回"})
    assert isinstance(error.value, Http404) or error.value.status_code in {404, 409}
    assert ProjectInitiationRequest.objects.get(pk=result["id"]).status == "EDITING"


def test_creator_can_read_child_application_through_existing_detail(subproject_fixture):
    f = subproject_fixture
    result = f.save()
    detail = services.application_detail(f.creator, result["id"])
    assert detail["project_type"] == "SUBPROJECT"
    assert detail["parent_id"] == f.parent.pk
    assert detail["entry_source"] == "CREATE" and detail["entry_parent_id"] is None


def test_candidate_list_includes_typed_child_without_requirement(subproject_fixture):
    f = subproject_fixture
    draft = f.save(project_name="子项目候选")
    result = services.application_candidates(f.creator)
    row = next(row for row in result["items"] if row["application_id"] == draft["id"])
    assert row["requirement_id"] is None
    assert row["requirement_code"] is None
    assert row["project_type"] == "SUBPROJECT"
    assert row["parent_id"] == f.parent.pk


def test_creator_capability_is_explicit_and_immediately_revocable(subproject_fixture):
    f = subproject_fixture
    assert services.capabilities(f.creator)["operations"]["annotation.create_subproject"]
    assert not services.capabilities(f.pa)["operations"]["annotation.create_subproject"]
    f.grant.delete()
    assert not services.capabilities(f.creator)["operations"]["annotation.create_subproject"]


def test_revoked_creation_keeps_scoped_read_but_disables_edit_hint(subproject_fixture):
    f = subproject_fixture
    draft = f.save()
    f.grant.delete()
    detail = services.application_detail(f.creator, draft["id"])
    assert detail["id"] == draft["id"]
    assert detail["can_edit"] is False


@pytest.mark.parametrize(
    "quote",
    [
        {"pricing_method": "计件", "unit_price": "-1"},
        {"pricing_method": "计件", "unit_price": "1.1234567"},
        {"pricing_method": "计件", "unit_price": "1", "currency": "USD"},
        {"pricing_method": "随意计价", "unit_price": "1"},
    ],
)
def test_quote_rejects_illegal_price_precision_currency_or_method(subproject_fixture, quote):
    with pytest.raises(HttpError) as error:
        subproject_fixture.save(quotation=quote)
    assert error.value.status_code == 422


def test_inherited_blanks_are_preserved_and_system_facts_excluded(subproject_fixture):
    f = subproject_fixture
    Project.objects.filter(pk=f.parent.pk).update(
        risk_level=None,
        started_on=None,
        commercial_workflow_version=1,
        ended_on=date(2026, 10, 10),
        status="CLOSED",
    )
    preview = f.preview()
    assert preview["snapshot"]["risk_level"] is None
    assert preview["snapshot"]["start_date"] is None
    excluded = {
        "project_id",
        "project_code",
        "requirement_id",
        "ended_on",
        "version",
        "status",
        "commercial_workflow_version",
        "quotation",
        "output_configuration",
        "profit_file_id",
    }
    assert not excluded.intersection(preview["snapshot"])
    result = f.save()
    assert result["snapshot"]["start_date"] is None


def test_http_draft_validation_null_detail_permissions_versions_and_replay(subproject_fixture):
    f = subproject_fixture

    def client_for(actor):
        client = Client()
        client.force_login(actor)
        session = client.session
        session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
        session["iam_auth_version"] = actor.auth_version
        session.save()
        return client

    client = client_for(f.creator)
    base = "/api/v1/annotation-projects/"
    preview_response = client.get(f"{base}subprojects/parents/{f.parent.pk}/inheritance")
    assert preview_response.status_code == 200
    preview = preview_response.json()
    payload = {key: preview[key] for key in ("parent_id", "parent_version", "inheritance_token")}
    payload["idempotency_key"] = "http-first"
    payload["pm_id"] = f.person.pk
    url = f"{base}subprojects/applications"
    assert (
        client.post(
            url, {**payload, "customer_id": f.customer.pk}, content_type="application/json"
        ).status_code
        == 422
    )
    response = client.post(url, payload, content_type="application/json")
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["requirement_id"] is None and result["quotation"] is None
    detail = client.get(f"{base}applications/{result['id']}")
    assert detail.status_code == 200 and detail.json()["project_type"] == "SUBPROJECT"
    replay = client.post(url, payload, content_type="application/json")
    assert replay.status_code == 200 and replay.json()["id"] == result["id"]
    changed = {
        **payload,
        "application_id": result["id"],
        "idempotency_key": "http-update",
        "version": 99,
    }
    assert client.post(url, changed, content_type="application/json").status_code == 409
    changed["version"] = result["version"]
    assert client.post(url, changed, content_type="application/json").status_code == 200
    assert client_for(f.pa).get(f"{base}subprojects/parent-options").status_code == 403
    assert ProjectInitiationRequest.objects.count() == 1


def test_inactive_customer_blocks_existing_draft_save_without_mutation(subproject_fixture):
    f = subproject_fixture
    draft = f.save(project_name="原名称")
    before = ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get()
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    with pytest.raises(HttpError, match="客户已停用"):
        f.save(
            application_id=draft["id"],
            version=draft["version"],
            project_name="不能保存",
            idempotency_key="inactive-save",
        )
    assert ProjectInitiationRequest.objects.filter(pk=draft["id"]).values().get() == before


def test_inactive_customer_draft_can_switch_to_active_customer(subproject_fixture):
    f = subproject_fixture
    draft = f.save(project_name="原名称")
    f.customer.status = "INACTIVE"
    f.customer.save(update_fields=["status"])
    active = Customer.objects.create(
        customer_code="NEW", customer_name="替换客户", project_prefix="NEW"
    )
    result = f.save(
        application_id=draft["id"],
        version=draft["version"],
        project_name="更新名称",
        idempotency_key="replace-inactive-customer",
        project_fields={"customer_id": active.pk},
    )
    assert result["snapshot"]["customer_id"] == active.pk
    assert result["snapshot"]["project_name"] == "更新名称"
    assert result["version"] == draft["version"] + 1
