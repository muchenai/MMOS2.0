"""2.19 验收 11–15、50、51。所有操作通过真实用户、应用接口及数据库。"""

from datetime import timedelta

import pytest
from django.utils import timezone
from tests.test_project_trials import _record_result
from tests.test_rev7_trial_review import complete, trial_setup

from modules.annotation.models import ProjectOutputConfiguration, ProjectWorkItem
from modules.annotation.use_cases.operations.trial_costs import _windows
from modules.approval.models import ApprovalTask
from modules.audit.models import BusinessOperation
from modules.hr.use_cases import recruitment_requests as hr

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
    settings.TRIAL_FAILURE_FLOW = "FULL"


def decide(actor, trial, action, key, reason=""):
    return actor.post(
        f"/api/v1/annotation-projects/trials/{trial.pk}/failure-decision",
        {"version": trial.version, "decision": action, "idempotency_key": key, "reason": reason},
        content_type="application/json",
    )


def test_external_confirmation_rounds_and_reversal(settings):
    pmo, pm, project, trial = trial_setup()
    trial.started_at = timezone.now() - timedelta(days=2)
    trial.save(update_fields=["started_at"])
    tasks = ApprovalTask.objects.filter(
        instance__approval_type="TRIAL_FAILURE_CONFIRM", instance__object_id=trial.pk
    )
    response = _record_result(pm, trial, **EXTERNAL)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "PENDING_PMO_CONFIRM"
    assert response.json()["can_withdraw_failure"]
    assert not response.json()["can_confirm_failure"]
    trial.refresh_from_db()
    assert trial.failure_reason == "客户目标价过低" and trial.responsibility == "商务 / 客户增长侧"
    first = _windows([project.pk])[project.pk]
    assert first.failure_revision == 1
    assert tasks.get().status == "PENDING"
    assert not hr.recruitment_trial_failed(trial_id=trial.pk, project_id=project.pk)
    assert decide(pm, trial, "APPROVE", "own").status_code == 403
    assert decide(pmo, trial, "RETURN", "blank").status_code == 422
    assert decide(pmo, trial, "RETURN", "return", "请补证").status_code == 200
    assert decide(pm, trial, "WITHDRAW", "stale").status_code == 409
    trial.refresh_from_db()
    assert trial.status == "RETROSPECTIVE"
    assert not hr.recruitment_trial_failed(trial_id=trial.pk, project_id=project.pk)
    assert _windows([project.pk])[project.pk] == first
    assert complete(pm, trial, material_url="https://example.com/retro").status_code == 409
    assert _record_result(pm, trial, **EXTERNAL).status_code == 422
    settings.TRIAL_FAILURE_FLOW = "TRANSITION"
    resubmitted = _record_result(pm, trial, evidence_text="客户书面确认目标价", **EXTERNAL)
    assert resubmitted.status_code == 200, resubmitted.content
    assert resubmitted.json()["status"] == "PENDING_PMO_CONFIRM"
    assert tasks.filter(status="PENDING").get().round == 2
    assert _windows([project.pk])[project.pk] == first
    trial.refresh_from_db()
    assert decide(pm, trial, "WITHDRAW", "withdraw").status_code == 200
    assert decide(pm, trial, "WITHDRAW", "withdraw").status_code == 200
    assert decide(pmo, trial, "APPROVE", "stale").status_code == 409
    trial.refresh_from_db()
    assert project.pk not in _windows([project.pk])
    assert trial.status == "IN_PROGRESS" and not trial.result
    assert trial.result_revisions.count() == 4
    transfers = BusinessOperation.objects.filter(
        object_type="project_trial", object_id=str(trial.pk), action__startswith="trial.cost_"
    ).order_by("pk")
    assert list(transfers.values_list("action", flat=True)) == [
        "trial.cost_transferred",
        "trial.cost_reversed",
    ]
    assert transfers[0].after["first_result_at"] == transfers[1].after["first_result_at"]
    assert {event.after["failure_revision"] for event in transfers} == {1}
    assert trial.result_revisions.get(action="WITHDRAWN").failure_revision == 1
    assert not tasks.filter(status="PENDING").exists()
    new = _record_result(pm, trial, **EXTERNAL)
    assert new.status_code == 200, new.content
    assert new.json()["project_status"] == "ENDED"
    assert _windows([project.pk])[project.pk].failure_revision == 5
    assert tasks.count() == 2
    assert hr.recruitment_trial_failed(trial_id=trial.pk, project_id=project.pk)


def test_external_approval_does_not_create_retrospective_or_repeat_decision():
    pmo, pm, project, trial = trial_setup()
    _record_result(pm, trial, **EXTERNAL)
    trial.refresh_from_db()
    response = decide(pmo, trial, "APPROVE", "ok")
    assert response.status_code == 200, response.content
    assert response.json()["project_status"] == "ENDED"
    assert decide(pmo, trial, "APPROVE", "ok").status_code == 200
    assert decide(pmo, trial, "RETURN", "ok", "重试").status_code == 409
    assert trial.result_revisions.count() == 2
    assert not ProjectWorkItem.objects.filter(project=project, kind="TRIAL_REVIEW").exists()


def test_returned_external_can_change_to_internal_and_finish_once():
    pmo, pm, project, trial = trial_setup()
    _record_result(pm, trial, **EXTERNAL)
    trial.refresh_from_db()
    assert decide(pmo, trial, "RETURN", "return", "请核对").status_code == 200
    trial.refresh_from_db()
    changed = _record_result(pm, trial, material_url="https://example.com/retro", **INTERNAL)
    assert changed.status_code == 200, changed.content
    assert changed.json()["project_status"] == "ENDED"
    assert changed.json()["failure_revision"] == 1
    assert not ProjectWorkItem.objects.filter(
        project=project, kind="TRIAL_REVIEW", status="OPEN"
    ).exists()


def test_internal_requires_codes_and_only_others_require_description():
    _, pm, project, trial = trial_setup()
    for code in ("BAD_CODE", "OTHER_EXTERNAL", "OTHER_INTERNAL"):
        response = _record_result(pm, trial, **{**INTERNAL, "failure_reason_code": code})
        assert response.status_code == 422, response.content
    assert _record_result(pm, trial, result="FAILURE", failure_reason="自由文本").status_code == 422
    assert (
        _record_result(pm, trial, material_url="ftp://example.com", **INTERNAL).status_code == 422
    )
    assert (
        _record_result(pm, trial, **{**INTERNAL, "responsibility_code": "BAD"}).status_code == 422
    )
    assert not trial.result_revisions.exists()
    payload = {
        **INTERNAL,
        "failure_reason_code": "OTHER_INTERNAL",
        "failure_description": "样本不齐",
    }
    result = _record_result(pm, trial, **payload)
    assert result.status_code == 200, result.content
    assert result.json()["failure_description"] == "样本不齐"
    assert result.json()["status"] == "RETROSPECTIVE"
    assert complete(pm, trial).status_code == 422
    final = complete(pm, trial, material_url="https://example.com/retro")
    assert final.status_code == 200, final.content
    assert final.json()["status"] == "FAILED"
    assert ProjectWorkItem.objects.get(project=project, kind="TRIAL_REVIEW").status == "DONE"


def test_both_failure_groups_and_success_require_output():
    _, pm, project, trial = trial_setup()
    ProjectOutputConfiguration.objects.filter(project=project).update(source_status="DISABLED")
    for payload in (EXTERNAL, INTERNAL, {"result": "SUCCESS"}):
        assert _record_result(pm, trial, **payload).status_code == 409
    assert not trial.result_revisions.exists()
    assert project.pk not in _windows([project.pk])


def test_deferred_trial_success_keeps_output_and_only_missing_work():
    _, pm, project, trial = trial_setup()
    project.quotation_timing = "DEFERRED_BEFORE_ACCEPTANCE"
    project.requires_trial = True
    project.save(update_fields=["requires_trial", "quotation_timing"])
    response = _record_result(pm, trial)
    assert response.status_code == 200, response.content
    assert response.json()["project_status"] == "WAITING_START"
    tasks = ProjectWorkItem.objects.filter(project=project, status="OPEN")
    assert tasks.get(kind="PROJECT_QUOTATION").is_deferred
    assert tasks.filter(kind="STARTUP_MANAGEMENT").count() == 1
    assert not tasks.filter(kind__in=("OUTPUT_REPAIR", "TRIAL_OUTPUT")).exists()


def test_cli_preview_and_execution_use_same_failure_rules():
    from modules.annotation import services
    from modules.iam.models import User

    pmo, pm, project, trial = trial_setup()
    owner = User.objects.get(pk=pm.session["_auth_user_id"])
    reviewer = User.objects.get(pk=pmo.session["_auth_user_id"])
    params = {"trial_id": trial.pk, "version": trial.version, **EXTERNAL}
    preview = services.cli_sensitive_preview(owner, "trial.result", params)
    assert preview.impact["to_status"] == "TRIAL_FAILURE_REVIEW"
    assert preview.impact["company_borne"]
    assert not trial.result_revisions.exists()
    _, result = services.cli_sensitive_execute(
        owner, "trial.result", preview.canonical_params, key="register", prepared=None
    )
    decision = {"trial_id": trial.pk, "version": result["version"], "decision": "APPROVE"}
    confirmation = services.cli_sensitive_preview(reviewer, "trial.failure-decision", decision)
    assert confirmation.impact["to_status"] == "ENDED"
    assert confirmation.bindings["round"] == 1
    _, final = services.cli_sensitive_execute(
        reviewer,
        "trial.failure-decision",
        confirmation.canonical_params,
        key="approve",
        prepared=None,
    )
    assert final["project_status"] == "ENDED"
    assert _windows([project.pk])[project.pk].failure_revision == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_withdrawal_and_confirmation_only_apply_one_action():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.iam.models import User

    pmo, pm, project, trial = trial_setup()
    response = _record_result(pm, trial, **EXTERNAL)
    assert response.status_code == 200, response.content
    trial.refresh_from_db()
    barrier = Barrier(2)

    def submit(user_id, decision):
        close_old_connections()
        try:
            user = User.objects.get(pk=user_id)
            barrier.wait(timeout=10)
            return services.trial_failure_decision(
                user,
                trial.pk,
                {
                    "version": trial.version,
                    "decision": decision,
                    "idempotency_key": decision,
                },
            )["project_status"]
        except HttpError as error:
            return error.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [
            pool.submit(submit, pm.session["_auth_user_id"], "WITHDRAW"),
            pool.submit(submit, pmo.session["_auth_user_id"], "APPROVE"),
        ]
        results = [task.result(timeout=30) for task in pending]
    project.refresh_from_db()
    assert 409 in results and project.status in results
    assert project.status in {"TRIAL", "ENDED"}
    assert trial.result_revisions.count() == 2
    assert (project.pk in _windows([project.pk])) == (project.status == "ENDED")
