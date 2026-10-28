from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError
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


def test_group_approval_preserves_original_ids_and_closes_only_final_project():
    pmo, _, project, other, first, second, data = ready_group()
    result = post(pmo, GROUPS + "/approve", data)
    assert result.status_code == 200, result.content
    body = result.json()
    assert Decimal(body["total_amount"]) == Decimal("150.35")
    assert {m["batch_id"] for m in body["members"]} == {
        first["acceptance_id"],
        second["acceptance_id"],
    }
    project.refresh_from_db()
    other.refresh_from_db()
    assert project.status == "OPERATING" and other.status == "CLOSED"
    assert AcceptanceBatch.objects.filter(status="ACCEPTED").count() == 2
    assert (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_ACCEPTANCE", status="PENDING"
        ).count()
        == 0
    )
    from modules.annotation.models import AcceptanceApprovalGroup, ProjectWorkItem

    assert AcceptanceApprovalGroup.objects.count() == 1
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1
    repeated = post(pmo, GROUPS + "/approve", data)
    assert repeated.status_code == 200 and repeated.json()["id"] == body["id"]
    assert (
        post(pmo, GROUPS + "/approve", {**data, "idempotency_key": "other-key"}).status_code == 409
    )


def test_group_rejects_stale_member_without_partial_approval():
    pmo, _, _, _, first, _, data = ready_group()
    data["items"][1]["version"] += 1
    response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 409, response.content
    assert AcceptanceBatch.objects.get(pk=first["acceptance_id"]).status == "SUBMITTED"


def test_group_core_storage_failure_rolls_back_every_member_and_closure():
    from modules.approval.services import record_business_review

    pmo, _, project, other, _, _, data = ready_group(first_final=True, second_final=False)
    reviewed = 0

    def fail_second(**kwargs):
        nonlocal reviewed
        reviewed += 1
        if reviewed == 2:
            raise DatabaseError
        return record_business_review(**kwargs)

    with (
        patch(
            "modules.annotation.use_cases.acceptance_groups.record_business_review",
            side_effect=fail_second,
        ),
        pytest.raises(DatabaseError),
    ):
        post(pmo, GROUPS + "/approve", data)
    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceApprovalMember

    project.refresh_from_db()
    assert project.status == "OPERATING" and project.ended_on is None
    assert not AcceptanceApprovalGroup.objects.exists()
    assert not AcceptanceApprovalMember.objects.exists()
    assert AcceptanceBatch.objects.filter(status="SUBMITTED").count() == 2
    other.refresh_from_db()
    assert other.status == "OPERATING"
    assert (
        ApprovalTask.objects.filter(
            instance__approval_type="PROJECT_ACCEPTANCE", status="PENDING"
        ).count()
        == 2
    )


def test_group_failed_handoff_preserves_approval_and_retry_reuses_one_finance_item():
    pmo, _, _, other, _, _, data = ready_group()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["handoff_status"] == "FAILED"
    other.refresh_from_db()
    assert other.status == "CLOSED"
    from modules.annotation.models import ProjectWorkItem

    assert (
        ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_EXCEPTION", status="OPEN").count()
        == 1
    )
    retried = post(pmo, GROUPS + f"/{body['id']}/retry", {"idempotency_key": "retry-one"})
    assert retried.status_code == 200, retried.content
    assert retried.json()["handoff_status"] == "READY"
    assert (
        ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_EXCEPTION", status="OPEN").count()
        == 0
    )
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1
    assert (
        post(pmo, GROUPS + f"/{body['id']}/retry", {"idempotency_key": "retry-one"}).status_code
        == 200
    )
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1


@pytest.mark.parametrize("disable_before_approval", [True, False])
def test_inactive_customer_blocks_new_handoff_but_keeps_approval_and_can_retry(
    disable_before_approval,
):
    from modules.annotation.models import AcceptanceBillingRequest, Customer, ProjectWorkItem
    from modules.annotation.use_cases.acceptance_group_handoff import process_group_handoff

    pmo, _, project, _, first, second, data = ready_group()
    if disable_before_approval:
        Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.process_group_handoff",
        return_value=False,
    ):
        response = post(pmo, GROUPS + "/approve", data)
    assert response.status_code == 200, response.content
    group_id = response.json()["id"]
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    assert not process_group_handoff(group_id)
    detail = pmo.get(GROUPS + f"/{group_id}").json()
    assert detail["handoff_status"] == "FAILED"
    assert detail["error_code"] == "CUSTOMER_INACTIVE"
    todos = pmo.get("/api/v1/annotation-projects/project-work-items").json()["items"]
    exception = next(row for row in todos if row["kind"] == "ACCEPTANCE_GROUP_EXCEPTION")
    assert exception["error_code"] == "CUSTOMER_INACTIVE"
    assert (
        AcceptanceBatch.objects.filter(
            pk__in=[first["acceptance_id"], second["acceptance_id"]], status="ACCEPTED"
        ).count()
        == 2
    )
    assert not AcceptanceBillingRequest.objects.filter(
        batch__approval_group_member__group_id=group_id
    ).exists()
    assert not ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").exists()
    Customer.objects.filter(pk=project.customer_id).update(status="ACTIVE")
    retried = post(pmo, GROUPS + f"/{group_id}/retry", {"idempotency_key": "inactive-retry"})
    assert retried.status_code == 200, retried.content
    assert retried.json()["handoff_status"] == "READY"
    todos = pmo.get("/api/v1/annotation-projects/project-work-items").json()["items"]
    exception = next(row for row in todos if row["kind"] == "ACCEPTANCE_GROUP_EXCEPTION")
    assert exception["error_code"] == ""
    assert (
        AcceptanceBillingRequest.objects.filter(
            batch__approval_group_member__group_id=group_id
        ).count()
        == 2
    )
    Customer.objects.filter(pk=project.customer_id).update(status="INACTIVE")
    assert process_group_handoff(group_id)
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1


def test_cross_customer_duplicate_and_self_review_reject_whole_selection():
    from modules.annotation.models import Customer

    pmo, pm, _, other, _, _, data = ready_group()
    duplicate = {**data, "items": [data["items"][0], data["items"][0]]}
    assert post(pmo, GROUPS + "/approve", duplicate).status_code == 422
    assert post(pm, GROUPS + "/approve", data).status_code == 403
    customer = Customer.objects.create(
        customer_code="OTHER-G", customer_name="另一客户", project_prefix="OG"
    )
    Project.objects.filter(pk=other.pk).update(customer=customer)
    result = post(pmo, GROUPS + "/approve", data)
    assert result.status_code == 409, result.content
    assert AcceptanceBatch.objects.filter(status="SUBMITTED").count() == 2


def test_returned_member_is_never_silently_ignored_and_other_can_approve_separately():
    pmo, _, _, _, first, second, data = ready_group()
    returned = action(pmo, first, "review", approve=False, reason="单独补充依据")
    assert returned.status_code == 200
    assert post(pmo, GROUPS + "/approve", data).status_code == 409
    approved = action(pmo, second, "review", approve=True)
    assert approved.status_code == 200, approved.content
    assert approved.json()["approval_group_id"] is not None
    assert AcceptanceBatch.objects.get(pk=first["acceptance_id"]).status == "NEEDS_CHANGES"


def test_approval_group_and_members_cannot_be_changed_or_deleted():
    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceApprovalMember

    pmo, _, _, _, _, _, data = ready_group()
    group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
    group = AcceptanceApprovalGroup.objects.get(pk=group_id)
    member = group.members.first()
    for row in (group, member):
        with pytest.raises(ValueError, match="immutable"):
            row.save()
        with pytest.raises(ValueError, match="immutable"):
            row.delete()
    with pytest.raises(ValueError, match="immutable"):
        AcceptanceApprovalMember.objects.filter(pk=member.pk).update(amount="1")
    assert post(pmo, GROUPS + "/approve", {**data, "items": [data["items"][0]]}).status_code == 409


def test_worker_uses_saved_facts_after_actor_revocation_and_finance_item_is_reused():
    from modules.annotation import services
    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceBillingRequest,
        ProjectWorkItem,
    )
    from modules.annotation.use_cases.acceptance_group_handoff import materialize_group_handoff

    pmo, _, _, _, _, _, data = ready_group()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
    group = AcceptanceApprovalGroup.objects.get(pk=group_id)
    # Simulates a committed delivery whose acknowledgement was lost.
    work = materialize_group_handoff(group, group.handoff)
    group.handoff.next_attempt_at = None
    group.handoff.save(update_fields=["next_attempt_at"])
    get_user_model().objects.filter(pk=group.approved_by_id).update(is_active=False)
    assert services.process_group_handoff(group_id) is True
    group.handoff.refresh_from_db()
    assert group.handoff.finance_work_item_id == work.pk
    assert ProjectWorkItem.objects.filter(kind="ACCEPTANCE_GROUP_FINANCE").count() == 1
    assert AcceptanceBillingRequest.objects.count() == 2
    assert group.handoff.history.count() == 2


def test_pmo_group_detail_hides_finance_and_group_excluded_from_legacy_billing_rows():
    pmo, _, _, _, _, _, data = ready_group()
    group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
    body = pmo.get(GROUPS + f"/{group_id}").json()
    assert body["current_target_amount"] is None
    assert body["finance_status"] is None and body["can_create_invoice"] is False
    assert all(item["current_target_amount"] is None for item in body["members"])
    assert pmo.get("/api/v1/annotation-projects/billing-requests").json()["count"] == 0
    finance = pmo.get("/api/v1/annotation-projects/finance-groups").json()
    assert finance["count"] == 1 and Decimal(
        finance["items"][0]["current_target_amount"]
    ) == Decimal("150.35")


def test_all_member_visibility_is_required_for_finance_detail_list_and_work_item():
    from django.contrib.auth.models import Permission

    from modules.annotation import services
    from modules.hr.models import Person

    pmo, pm, _, other, _, _, data = ready_group()
    group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename="view_settlement")
    )
    other_pm = Person.objects.create(employee_no="OTHER-PM-G", name="其他 PM")
    Project.objects.filter(pk=other.pk).update(pm=other_pm)
    assert pm.get("/api/v1/annotation-projects/finance-groups/" + str(group_id)).status_code == 403
    assert pm.get("/api/v1/annotation-projects/finance-groups").json()["count"] == 0
    assert all(
        row["kind"] != "ACCEPTANCE_GROUP_FINANCE"
        for row in services.project_work_items(user)["items"]
    )


def test_persisted_automatic_retry_is_finite_and_explicit_retry_rechecks_authority():
    from modules.annotation import services
    from modules.annotation.models import AcceptanceGroupHandoff
    from modules.annotation.use_cases.acceptance_group_handoff import MAX_AUTOMATIC_ATTEMPTS

    pmo, pm, _, _, _, _, data = ready_group()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
        for _ in range(MAX_AUTOMATIC_ATTEMPTS + 2):
            AcceptanceGroupHandoff.objects.filter(group_id=group_id).update(next_attempt_at=None)
            services.recover_acceptance_group_handoffs()
    handoff = AcceptanceGroupHandoff.objects.get(group_id=group_id)
    assert handoff.attempts == handoff.history.count() == MAX_AUTOMATIC_ATTEMPTS
    assert post(pm, GROUPS + f"/{group_id}/retry", {"idempotency_key": "denied"}).status_code == 403
    assert (
        post(pmo, GROUPS + f"/{group_id}/retry", {"idempotency_key": "explicit"}).json()[
            "handoff_status"
        ]
        == "READY"
    )


@pytest.mark.django_db(transaction=True)
def test_competing_reversed_selections_approve_only_one_group_without_deadlock():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connection, connections
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceApprovalMember

    pmo, _, _, _, _, _, data = ready_group()
    actor_id = int(pmo.session["_auth_user_id"])
    barrier = Barrier(2)

    def approve(index):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            actor = get_user_model().objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            try:
                services.approve_acceptance_group(
                    actor,
                    {
                        **data,
                        "items": list(reversed(data["items"])) if index else data["items"],
                        "idempotency_key": f"concurrent-{index}",
                    },
                )
                return 200
            except HttpError as error:
                return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, [0, 1]))
    assert sorted(results) == [200, 409]
    assert AcceptanceApprovalGroup.objects.count() == 1
    assert AcceptanceApprovalMember.objects.count() == 2


def test_zero_group_completes_all_members_without_invoice_or_project_reopening():
    from modules.annotation.models import (
        AcceptanceBillingRequest,
        ProjectWorkItem,
        SettlementInvoice,
    )

    pmo, _, _, other, _, _, data = ready_group(amount="0", second_amount="0")
    group_id = post(pmo, GROUPS + "/approve", data).json()["id"]
    detail = pmo.get(f"/api/v1/annotation-projects/finance-groups/{group_id}").json()
    assert detail["can_complete_zero"] is True and detail["can_create_invoice"] is False
    response = post(
        pmo,
        f"/api/v1/annotation-projects/finance-groups/{group_id}/complete-zero",
        {"reason": "全部零金额"},
    )
    assert response.status_code == 200, response.content
    assert response.json()["finance_status"] == "COMPLETED"
    assert AcceptanceBillingRequest.objects.filter(status="COMPLETED").count() == 2
    work = ProjectWorkItem.objects.get(kind="ACCEPTANCE_GROUP_FINANCE")
    assert work.status == "DONE" and work.completed_at is not None
    assert all(member["status"] == "COMPLETED" for member in work.evidence["members"])
    assert not SettlementInvoice.objects.exists()
    other.refresh_from_db()
    assert other.status == "CLOSED"


def test_one_missing_project_approval_permission_rejects_entire_group(settings):
    from django.core.exceptions import PermissionDenied

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation import services

    _, _, project, _, _, _, data = ready_group()
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="group-reviewer")
    Project.objects.filter(pk=project.pk).update(pm=person)
    grant_operation(person, "annotation.view_project", "all")
    grant_operation(person, "annotation.view_acceptance", "all")
    grant_operation(person, "annotation.approve_acceptance", "self")
    with pytest.raises(PermissionDenied):
        services.approve_acceptance_group(actor, data)
    assert AcceptanceBatch.objects.filter(status="SUBMITTED").count() == 2


def test_candidates_filter_customer_and_single_approval_keeps_original_approval_identity():
    pmo, _, project, _, first, _, _ = ready_group()
    task = ApprovalTask.objects.get(
        instance__approval_type="PROJECT_ACCEPTANCE",
        instance__object_id=str(first["acceptance_id"]),
        status="PENDING",
    )
    response = pmo.get(GROUPS + "/candidates", {"customer_id": project.customer_id})
    assert response.status_code == 200, response.content
    assert response.json()["count"] == 2
    result = action(pmo, first, "review", approve=True)
    assert result.status_code == 200, result.content
    from modules.annotation.models import AcceptanceApprovalMember

    member = AcceptanceApprovalMember.objects.get(batch_id=first["acceptance_id"])
    assert member.snapshot["approval_task_id"] == task.pk
    assert member.snapshot["approval_instance_id"] == task.instance_id
    assert (
        pmo.get(GROUPS + "/candidates", {"customer_id": project.customer_id}).json()["count"] == 1
    )


def test_legacy_zero_endpoint_cannot_bypass_group_authorization_and_completion():
    from modules.annotation.models import AcceptanceBillingRequest

    pmo, _, _, _, first, _, data = ready_group(amount="0", second_amount="0")
    post(pmo, GROUPS + "/approve", data)
    request = AcceptanceBillingRequest.objects.get(batch_id=first["acceptance_id"])
    response = post(
        pmo,
        f"/api/v1/annotation-projects/billing-requests/{request.pk}/complete-zero",
        {"reason": "不能逐条绕过"},
    )
    assert response.status_code == 409, response.content
    request.refresh_from_db()
    assert request.status == "PENDING"


def test_finance_can_download_only_frozen_group_evidence_with_all_member_scope(settings, tmp_path):
    from django.core.exceptions import PermissionDenied
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.integration.services import download_file

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, project, _, first, _, data = ready_group()
    post(pmo, GROUPS + "/approve", data)
    file = FileObject.objects.get(pk=first["evidence_file_id"])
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


@pytest.mark.parametrize("target", ["0.00", "200.00"])
def test_existing_invoice_target_correction_requires_existing_adjustment_flow(
    target, settings, tmp_path
):
    from tests.test_rev7_group_invoices import URL, approved_group

    from modules.annotation.models import AcceptanceBillingRequest

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    pmo, _, _, _, group, _, body = approved_group()
    response = post(pmo, URL, body)
    assert response.status_code == 200, response.content
    AcceptanceBillingRequest.objects.filter(batch__approval_group_member__group=group).update(
        current_target_amount=target, status="PENDING"
    )
    detail = pmo.get(f"/api/v1/annotation-projects/finance-groups/{group.pk}").json()
    assert detail["can_create_invoice"] is False
    assert detail["can_complete_zero"] is False
    assert detail["finance_status"] == "ADJUSTMENT_PENDING"
    assert detail["total_amount"] == "150.00"


def test_single_group_review_period_adjustment_preserves_original_period_in_audit():
    pmo, _, _, _, first, _, _ = ready_group()
    result = action(pmo, first, "review", approve=True, period_end="2026-10-06")
    assert result.status_code == 200, result.content
    batch = AcceptanceBatch.objects.get(pk=first["acceptance_id"])
    event = batch.events.get(action="APPROVE")
    assert event.before["period_end"] == "2026-10-08"
    assert event.after["period_end"] == "2026-10-06"
    assert batch.approval_group_member.snapshot["period_end"] == "2026-10-06"
