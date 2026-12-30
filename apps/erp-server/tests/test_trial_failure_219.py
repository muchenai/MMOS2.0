"""外因登记即结束，内部原因沿用 2.19 的复盘规则。"""

from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_project_trials import _record_result
from tests.test_rev7_trial_review import complete, trial_setup

from modules.annotation.models import (
    ProjectOutputConfiguration,
    ProjectStatusHistory,
    ProjectWorkItem,
)
from modules.annotation.models.settlement import SettlementInvoice, SettlementReceipt
from modules.annotation.use_cases.operations.trial_costs import _windows
from modules.approval.models import ApprovalTask
from modules.audit.models import BusinessOperation
from modules.hr.models import RecruitmentRequest
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
EXTERNAL = {
    "result": "FAILURE",
    "failure_reason_code": "CLIENT_TARGET_PRICE_LOW",
    "responsibility_code": "BUSINESS",
}
INTERNAL = {
    "result": "FAILURE",
    "failure_reason_code": "SELF_PERSONNEL_MISMATCH",
    "responsibility_code": "HR_RECRUITMENT",
}


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


@pytest.mark.parametrize(
    "code",
    [
        "CLIENT_INTERNAL_DECIDED",
        "CLIENT_CANCELLED",
        "CLIENT_TARGET_PRICE_LOW",
        "CLIENT_RULE_SCOPE_CHANGE",
        "OTHER_EXTERNAL",
    ],
)
def test_external_failure_ends_trial_and_project_without_approval_or_review(code):
    pmo, pm, project, trial = trial_setup()
    payload = {**EXTERNAL, "failure_reason_code": code}
    if code == "CLIENT_CANCELLED":
        payload.update(
            responsibility_code="CLIENT",
            evidence_text="客户通知取消",
            evidence_url="https://example.com/cancellation",
        )
    if code == "OTHER_EXTERNAL":
        assert _record_result(pmo, trial, **payload).status_code == 422
        assert not trial.result_revisions.exists()
        payload["failure_description"] = "客户侧试标环境关闭"
    response = _record_result(pmo, trial, **payload)
    assert response.status_code == 200, response.content
    result = response.json()
    assert (result["result"], result["status"], result["project_status"]) == (
        "FAILURE",
        "FAILED",
        "ENDED",
    )
    assert result["failure_category"] == "EXTERNAL_NO_REVIEW"
    assert result["failure_reason_code"] == code
    assert not result["can_complete_retrospective"] and not result["can_correct_result"]
    assert (
        not {"can_confirm_failure", "can_withdraw_failure", "can_resubmit_failure"} & result.keys()
    )
    project.refresh_from_db()
    trial.refresh_from_db()
    assert (project.status, trial.status, trial.result) == ("ENDED", "FAILED", "FAILURE")
    assert project.ended_on == timezone.localdate(trial.first_result_at)
    assert trial.result_revisions.get().failure_reason_code == code
    detail = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/trial").json()
    for field, value in payload.items():
        assert detail[field] == value
        assert detail["revisions"][0][field] == value
    assert list(
        ProjectStatusHistory.objects.filter(project=project, from_status="TRIAL").values_list(
            "to_status", flat=True
        )
    ) == ["ENDED"]
    assert not ApprovalTask.objects.filter(
        instance__approval_type="TRIAL_FAILURE_CONFIRM", instance__object_id=trial.pk
    ).exists()
    assert not ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").exists()


def test_external_failure_replay_preserves_cost_and_ends_recruitment_once():
    pmo, pm, project, trial = trial_setup()
    now = timezone.now()
    trial.started_at = now - timedelta(days=2)
    trial.save(update_fields=["started_at"])
    department = Organization.objects.create(organization_code="TR", organization_name="试标组")
    position = Position.objects.create(
        position_code="TR", position_name="标注员", organization=department
    )
    request = RecruitmentRequest.objects.create(
        applicant_id=pm.session["_auth_user_id"],
        applicant_person=project.pm,
        department=department,
        position=position,
        project=project,
        trial=trial,
        source="TRIAL",
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=timezone.localdate() + timedelta(days=5),
        idempotency_key="trial-hiring",
        submitted_at=now,
        latest_submitted_at=now,
    )
    payload = {
        **EXTERNAL,
        "idempotency_key": "external-failure",
        "evidence_text": "客户书面确认目标价",
        "evidence_url": "https://example.com/reason",
    }
    response = _record_result(pmo, trial, **payload)
    assert response.status_code == 200, response.content
    request.refresh_from_db()
    assert (request.status, request.end_reason) == ("ENDED", "TRIAL_FAILED")
    first = _windows([project.pk])[project.pk]
    assert first.failure_revision == 1
    replay = _record_result(pmo, trial, **payload)
    assert replay.status_code == 200 and replay.json()["status"] == "FAILED"
    assert replay.json()["first_result_at"] == response.json()["first_result_at"]
    assert _record_result(pmo, trial, **{**payload, "evidence_text": "不同佐证"}).status_code == 409
    trial.refresh_from_db()
    assert trial.failure_reason == "客户目标价过低" and trial.responsibility == "商务 / 客户增长侧"
    assert (
        trial.evidence_text == payload["evidence_text"]
        and trial.evidence_url == payload["evidence_url"]
    )
    assert _windows([project.pk])[project.pk] == first
    transfers = BusinessOperation.objects.filter(
        object_type="project_trial", object_id=str(trial.pk), action__startswith="trial.cost_"
    )
    assert transfers.get().action == "trial.cost_transferred"
    assert trial.result_revisions.count() == 1
    assert not ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").exists()


def test_closed_external_failure_cannot_be_reopened_through_legacy_actions():
    pmo, pm, project, trial = trial_setup()
    assert _record_result(pmo, trial, **EXTERNAL).status_code == 200
    trial.refresh_from_db()
    assert _record_result(pmo, trial, **EXTERNAL).status_code == 409
    assert complete(pm, trial, material_url="https://example.com/retro").status_code == 409
    correction = pmo.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/correction",
        {"version": trial.version, "result": "SUCCESS", "reason": "更正试标"},
        content_type="application/json",
    )
    assert correction.status_code == 403
    for actor, action in ((pmo, "APPROVE"), (pmo, "RETURN"), (pm, "WITHDRAW")):
        obsolete = actor.post(
            f"/api/v1/annotation-projects/trials/{trial.pk}/failure-decision",
            {"version": trial.version, "decision": action, "idempotency_key": action},
            content_type="application/json",
        )
        assert obsolete.status_code == 404
    project.refresh_from_db()
    assert project.status == "ENDED" and trial.result_revisions.count() == 1


@pytest.mark.parametrize("document", ["invoice", "receipt"])
def test_external_failure_finance_block_rolls_back_result_and_cost(document):
    pmo, pm, project, trial = trial_setup()
    fields = {
        "project": project,
        "actor_id": pm.session["_auth_user_id"],
        "amount": "1.00",
        "evidence_url": "https://example.com/finance",
        "idempotency_key": "blocked",
        "request_hash": "seed",
    }
    if document == "invoice":
        SettlementInvoice.objects.create(invoice_no="I-1", issued_on=timezone.localdate(), **fields)
    else:
        SettlementReceipt.objects.create(
            reference="R-1", received_on=timezone.localdate(), **fields
        )
    response = _record_result(pmo, trial, **EXTERNAL)
    assert response.status_code == 409, response.content
    project.refresh_from_db()
    trial.refresh_from_db()
    assert project.status == "TRIAL" and project.ended_on is None
    assert not trial.result and trial.status == "IN_PROGRESS"
    assert not trial.result_revisions.exists() and project.pk not in _windows([project.pk])
    assert not BusinessOperation.objects.filter(
        action="trial.cost_transferred", object_type="project_trial", object_id=str(trial.pk)
    ).exists()


def test_failure_requires_codes_and_only_others_require_description():
    pmo, pm, project, trial = trial_setup()
    for code in ("BAD_CODE", "OTHER_EXTERNAL", "OTHER_INTERNAL"):
        response = _record_result(pmo, trial, **{**INTERNAL, "failure_reason_code": code})
        assert response.status_code == 422, response.content
    invalid = _record_result(pmo, trial, result="FAILURE", failure_reason="自由文本")
    assert invalid.status_code == 422
    assert (
        _record_result(pmo, trial, material_url="ftp://example.com", **INTERNAL).status_code == 422
    )
    assert (
        _record_result(pmo, trial, **{**INTERNAL, "responsibility_code": "BAD"}).status_code == 422
    )
    assert (
        _record_result(pmo, trial, evidence_url="ftp://example.com", **EXTERNAL).status_code == 422
    )
    invalid = _record_result(pmo, trial, material_url="https://example.com", **EXTERNAL)
    assert invalid.status_code == 422
    assert not trial.result_revisions.exists()
    payload = {
        **INTERNAL,
        "failure_reason_code": "OTHER_INTERNAL",
        "failure_description": "样本不齐",
    }
    result = _record_result(pmo, trial, **payload)
    assert result.status_code == 200, result.content
    assert result.json()["failure_description"] == "样本不齐"
    assert result.json()["status"] == "RETROSPECTIVE"
    assert complete(pm, trial).status_code == 422
    final = complete(pm, trial, material_url="https://example.com/retro")
    assert final.status_code == 200, final.content
    assert final.json()["status"] == "FAILED"
    assert ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW").status == "DONE"


def test_internal_failure_with_review_link_can_still_end_immediately():
    pmo, pm, project, trial = trial_setup()
    response = _record_result(pmo, trial, material_url="https://example.com/review", **INTERNAL)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "FAILED" and response.json()["project_status"] == "ENDED"
    assert response.json()["failure_category"] == "INTERNAL_NEED_REVIEW"
    assert not ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").exists()


def test_both_failure_groups_and_success_require_output():
    pmo, pm, project, trial = trial_setup()
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    for payload in (EXTERNAL, INTERNAL, {"result": "SUCCESS"}):
        assert _record_result(pmo, trial, **payload).status_code == 409
    assert not trial.result_revisions.exists()
    assert project.pk not in _windows([project.pk])
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="CONFIGURED")
    project.quotation_timing = "BEFORE_START"
    project.save(update_fields=["quotation_timing"])
    result = _record_result(pmo, trial)
    assert result.status_code == 200, result.content
    assert result.json()["project_status"] == "WAITING_QUOTE"
    assert result.json()["quotation_timing"] == "BEFORE_START"
    assert _record_result(pmo, trial, **EXTERNAL).status_code == 409
    revision = trial.result_revisions.get()
    assert revision.result == "SUCCESS"
    assert revision.output_binding["source_version"] == 1


def test_deferred_trial_success_keeps_output_and_only_missing_work():
    from modules.annotation import services
    from modules.iam.models import User

    pmo, pm, project, trial = trial_setup()
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.requires_trial = True
    project.save(update_fields=["requires_trial", "quotation_timing"])
    params = {"trial_id": trial.pk, "version": trial.version, "result": "SUCCESS"}
    actor = User.objects.get(pk=pmo.session["_auth_user_id"])
    preview = services.cli_sensitive_preview(actor, "trial.result", params)
    assert preview.impact["to_status"] == "OPERATING"
    assert not trial.result_revisions.exists()
    response = _record_result(pmo, trial)
    assert response.status_code == 200, response.content
    assert response.json()["project_status"] == "OPERATING"
    for item in (
        pm.get("/api/v1/annotation-projects/trials").json()["items"][0],
        pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/trial").json(),
    ):
        assert item["quotation_timing"] == "DEFERRED_BEFORE_ACCEPTANCE"
        assert (item["project_status"], item["result"]) == ("OPERATING", "SUCCESS")
    blocked = pm.post(
        "/api/v1/annotation-projects/acceptances",
        {"project_id": project.pk, "idempotency_key": "before-price", "amount": "100.00"},
        content_type="application/json",
    )
    assert blocked.status_code == 409, blocked.content
    assert "QUOTATION_REQUIRED_BEFORE_ACCEPTANCE" in blocked.json()["detail"]
    tasks = ProjectWorkItem.objects.filter(project=project, status="OPEN")
    assert tasks.get(kind="PROJECT_QUOTATION").is_deferred
    assert tasks.filter(kind="STARTUP_MANAGEMENT").count() == 1
    assert not tasks.filter(kind__in=("OUTPUT_REPAIR", "TRIAL_OUTPUT")).exists()


def test_internal_review_rejects_bad_link_then_finishes_once_without_reassigning_cost():
    pmo, pm, project, trial = trial_setup()
    result = _record_result(
        pmo,
        trial,
        result="FAILURE",
        failure_reason_code="SELF_QUALITY_FAIL",
        responsibility_code="DELIVERY",
    )
    assert result.status_code == 200, result.content
    item = ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW")
    cost = _windows([project.pk])[project.pk]
    link = "https://example.com/review"
    assert complete(pmo, trial, material_url=link).status_code == 403
    for invalid in (" ", "ftp://example.com"):
        assert complete(pm, trial, material_url=invalid).status_code == 422
    assert complete(pm, trial, material_url=link, failure_reason="改写").status_code == 422
    project.refresh_from_db()
    item.refresh_from_db()
    assert project.status == "RETROSPECTIVE" and item.status == "OPEN"
    assert trial.result_revisions.count() == 1
    completed = complete(pm, trial, material_url=link)
    assert completed.status_code == 200, completed.content
    assert completed.json()["project_status"] == "ENDED"
    item.refresh_from_db()
    assert item.status == "DONE"
    registered, reviewed = trial.result_revisions.order_by("revision")
    assert (registered.action, reviewed.action) == ("REGISTERED", "REVIEWED")
    assert (registered.material_url, reviewed.material_url) == ("", link)
    assert registered.failure_reason == reviewed.failure_reason == "质量未达标"
    assert registered.responsibility_code == reviewed.responsibility_code == "DELIVERY"
    assert registered.output_binding == reviewed.output_binding
    assert _windows([project.pk])[project.pk] == cost
    assert (
        BusinessOperation.objects.filter(
            action="trial.cost_transferred", object_type="project_trial", object_id=trial.pk
        ).count()
        == 1
    )


def test_cli_preview_and_execution_use_same_failure_rules():
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.iam.models import User

    pmo, pm, project, trial = trial_setup()
    registrar = User.objects.get(pk=pmo.session["_auth_user_id"])
    owner = User.objects.get(pk=pm.session["_auth_user_id"])
    params = {"trial_id": trial.pk, "version": trial.version, **EXTERNAL}
    with pytest.raises(PermissionDenied):
        services.cli_sensitive_preview(owner, "trial.result", params)
    preview = services.cli_sensitive_preview(registrar, "trial.result", params)
    assert preview.impact["to_status"] == "ENDED"
    assert preview.impact["company_borne"]
    assert not trial.result_revisions.exists()
    _, result = services.cli_sensitive_execute(
        registrar, "trial.result", preview.canonical_params, key="register", prepared=None
    )
    assert result["project_status"] == "ENDED"
    assert _windows([project.pk])[project.pk].failure_revision == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_external_failure_commands_apply_once():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.iam.models import User

    pmo, pm, project, trial = trial_setup()
    user_id = pmo.session["_auth_user_id"]
    barrier = Barrier(2)

    def submit(key):
        close_old_connections()
        try:
            user = User.objects.get(pk=user_id)
            barrier.wait(timeout=10)
            return services.record_trial_result(
                user, trial.pk, {"version": trial.version, **EXTERNAL, "idempotency_key": key}
            )["project_status"]
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(submit, key) for key in ("first", "second")]
        assert {task.result(timeout=30) for task in pending} == {"ENDED", 409}
    project.refresh_from_db()
    assert project.status == "ENDED"
    assert trial.result_revisions.count() == 1
    assert _windows([project.pk])[project.pk].failure_revision == 1
