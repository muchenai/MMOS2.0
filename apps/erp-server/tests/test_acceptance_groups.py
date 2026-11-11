from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from tests.test_acceptance_v2 import BASE, action, post, setup_v2

from modules.annotation.models import AcceptanceBatch, Project
from modules.approval.models import ApprovalTask
from modules.integration.models import FileObject

pytestmark = pytest.mark.django_db
GROUPS = "/api/v1/annotation-projects/acceptance-groups"


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def ready_group(*, amount="100.25", second_amount="50.10", first_final=False, second_final=True):
    pmo, pm, project, row, payload = setup_v2(amount=amount, final=first_final)
    Project.objects.filter(pk=project.pk).update(flow_revision=7)
    project.refresh_from_db()
    first = action(pm, row, "submit").json()
    other = Project.objects.get(pk=project.pk)
    other.pk = None
    other.project_code += "-G"
    other.project_name += "第二项目"
    other.save(force_insert=True)
    file = FileObject.objects.get(pk=payload["evidence_file_id"])
    file.pk = None
    file.project = other
    file.storage_key += "-g"
    file.save(force_insert=True)
    second = post(
        pm,
        BASE,
        {
            **payload,
            "project_id": other.pk,
            "evidence_file_id": file.pk,
            "is_final": second_final,
            "amount": second_amount,
            "idempotency_key": "group-second",
        },
    ).json()
    second = action(pm, second, "submit").json()
    data = {
        "items": [
            {"acceptance_id": r["acceptance_id"], "version": r["version"]} for r in (first, second)
        ],
        "idempotency_key": "approve-group",
        "reason": "合并审核",
    }
    return pmo, pm, project, other, first, second, data


@pytest.mark.parametrize("fault", ["none", "stale", "duplicate", "other-customer"])
def test_retired_combined_approval_preserves_every_pending_member(fault):
    from modules.annotation.models import AcceptanceApprovalGroup, Customer, ProjectWorkItem

    pmo, _, _, other, _, _, data = ready_group()
    if fault == "stale":
        data["items"][1]["version"] += 1
    elif fault == "duplicate":
        data["items"].append(data["items"][0])
    elif fault == "other-customer":
        other.customer = Customer.objects.create(customer_name="Other customer")
        other.save(update_fields=["customer"])
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 409, response.content
    assert AcceptanceBatch.objects.filter(status="SUBMITTED").count() == 2
    assert (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_ACCEPTANCE", status="PENDING"
        ).count()
        == 2
    )
    assert not AcceptanceApprovalGroup.objects.exists()
    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()


def test_individual_reviews_keep_original_identity_and_close_only_final_project():
    from modules.annotation.models import AcceptanceApprovalGroup, ProjectWorkItem

    pmo, _, project, other, first, second, _ = ready_group()
    for row in (first, second):
        task = ApprovalTask.objects.get(
            instance__approval_type="PROJECT_ACCEPTANCE",
            instance__object_id=str(row["acceptance_id"]),
            status="PENDING",
        )
        response = action(pmo, row, "review", approve=True)
        assert response.status_code == 200, response.content
        batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
        event = batch.events.get(action="APPROVE")
        assert event.after["billing_snapshot"]["approval_task_id"] == task.pk
        assert event.after["billing_snapshot"]["approval_instance_id"] == task.instance_id
        task.refresh_from_db()
        assert task.status == "APPROVE"
    project.refresh_from_db()
    other.refresh_from_db()
    assert project.status == "OPERATING" and other.status == "CLOSED"
    assert not AcceptanceApprovalGroup.objects.exists()
    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()


def test_historical_approval_group_and_members_remain_immutable(settings, tmp_path):
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import AcceptanceApprovalMember

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    _, _, _, _, group, _, _ = approved_group()
    member = group.members.first()
    for row in (group, member):
        with pytest.raises(ValueError, match="immutable"):
            row.save()
        with pytest.raises(ValueError, match="immutable"):
            row.delete()
    with pytest.raises(ValueError, match="immutable"):
        AcceptanceApprovalMember.objects.filter(pk=member.pk).update(amount="1")


def test_pmo_historical_group_detail_hides_finance(settings, tmp_path):
    from tests.test_rev7_group_invoices import approved_group

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, _, _, group, _, _ = approved_group()
    body = pmo.get(GROUPS + f"/{group.pk}").json()
    assert body["current_target_amount"] is None
    assert body["finance_status"] is None and body["can_create_invoice"] is False
    assert all(item["current_target_amount"] is None for item in body["members"])
    assert pmo.get("/api/v1/annotation-projects/billing-requests").json()["count"] == 0
    finance = pmo.get("/api/v1/annotation-projects/finance-groups").json()
    assert finance["count"] == 1
    assert Decimal(finance["items"][0]["current_target_amount"]) == Decimal("150.00")


def test_all_member_visibility_is_required_for_historical_group(settings, tmp_path):
    from django.contrib.auth.models import Permission
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation import services
    from modules.hr.models import Person

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, pm, _, other, group, _, _ = approved_group()
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_settlement")
    )
    other_pm = Person.objects.create(employee_no="OTHER-PM-G", name="Other PM")
    Project.objects.filter(pk=other.pk).update(pm=other_pm)
    assert pm.get(f"/api/v1/annotation-projects/finance-groups/{group.pk}").status_code == 403
    assert pm.get("/api/v1/annotation-projects/finance-groups").json()["count"] == 0
    assert all(
        row["kind"] != "ACCEPTANCE_GROUP_FINANCE"
        for row in services.project_work_items(user)["items"]
    )


def test_delayed_handoff_cannot_recreate_retired_finance_work(settings, tmp_path):
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation import services
    from modules.annotation.models import AcceptanceGroupHandoff, ProjectWorkItem

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, _, _, group, _, _ = approved_group()
    work = group.handoff.finance_work_item
    ProjectWorkItem.objects.filter(pk=work.pk).update(status="RETIRED")
    AcceptanceGroupHandoff.objects.filter(group=group).update(status="FAILED")
    assert services.process_group_handoff(group.pk) is False
    assert services.recover_acceptance_group_handoffs() == 0
    assert (
        post(pmo, GROUPS + f"/{group.pk}/retry", {"idempotency_key": "retired"}).status_code == 409
    )
    work.refresh_from_db()
    assert work.status == "RETIRED"
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1


def test_legacy_zero_endpoints_cannot_complete_historical_group(settings, tmp_path):
    from tests.test_rev7_group_invoices import approved_group

    from modules.annotation.models import AcceptanceBillingRequest

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, _, _, group, batches, _ = approved_group(second_amount="0.00")
    request = AcceptanceBillingRequest.objects.get(batch=batches[1])
    for path in (
        f"/api/v1/annotation-projects/billing-requests/{request.pk}/complete-zero",
        f"/api/v1/annotation-projects/finance-groups/{group.pk}/complete-zero",
    ):
        response = post(pmo, path, {"reason": "Requires PMO application"})
        assert response.status_code == 409, response.content
    request.refresh_from_db()
    assert request.status == "PENDING"


def test_single_review_period_adjustment_preserves_original_period_in_audit():
    pmo, _, _, _, first, _, _ = ready_group()
    result = action(pmo, first, "review", approve=True, period_end="2026-10-06")
    assert result.status_code == 200, result.content
    batch = AcceptanceBatch.objects.get(pk=first["acceptance_id"])
    event = batch.events.get(action="APPROVE")
    assert event.before["period_end"] == "2026-10-08"
    assert event.after["period_end"] == "2026-10-06"
    assert event.after["billing_snapshot"]["period_end"] == "2026-10-06"


def test_finance_can_download_only_frozen_group_evidence_with_all_member_scope(settings, tmp_path):
    from django.core.exceptions import PermissionDenied
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.integration.services import download_file

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    from tests.test_rev7_group_invoices import approved_group

    _, _, project, _, _, batches, _ = approved_group()
    file = FileObject.objects.get(pk=batches[0].evidence_file_id)
    default_storage.save(file.storage_key, ContentFile(b"approved-evidence"))
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="finance-group-evidence")
    grant_operation(person, "annotation.view_project", "all")
    invoice_scope = grant_operation(person, "annotation.view_settlement_invoice", "all")
    response = download_file(actor, file.pk)
    assert b"".join(response.streaming_content) == b"approved-evidence"
    response.file_to_stream.close()
    unrelated = FileObject.objects.get(pk=file.pk)
    unrelated.pk = None
    unrelated.storage_key += "-unapproved"
    unrelated.save(force_insert=True)
    with pytest.raises(PermissionDenied):
        download_file(actor, unrelated.pk)
    Project.objects.filter(pk=project.pk).update(pm=person)
    invoice_scope.scope = "self"
    invoice_scope.save(update_fields=["scope"])
    with pytest.raises(PermissionDenied):
        download_file(actor, file.pk)


@pytest.mark.parametrize("disable_before_approval", [True, False])
def test_inactive_subject_does_not_block_approval_or_create_finance_work(disable_before_approval):
    from modules.annotation.models import (
        AcceptanceBillingRequest,
        Customer,
        CustomerCompany,
        ProjectWorkItem,
    )

    pmo, _, project, _, first, second, _ = ready_group()
    if disable_before_approval:
        CustomerCompany.objects.filter(pk=project.company_id).update(status="INACTIVE")
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    for batch in (first, second):
        response = action(pmo, batch, "review", approve=True)
        assert response.status_code == 200, response.content
    CustomerCompany.objects.filter(pk=project.company_id).update(status="INACTIVE")
    requests = AcceptanceBillingRequest.objects.filter(
        batch_id__in=[first["acceptance_id"], second["acceptance_id"]]
    )
    assert requests.count() == 2
    assert set(requests.values_list("company_id", flat=True)) == {project.company_id}
    assert (
        AcceptanceBatch.objects.filter(
            pk__in=requests.values("batch_id"), status="ACCEPTED"
        ).count()
        == 2
    )
    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()
