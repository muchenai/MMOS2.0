"""REQ-0053 F01 — project closure is independent of final acceptance and trial outcomes."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import bind_project_pmo, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services
from modules.annotation.models import (
    ProjectFlowCommand,
    ProjectManualClosure,
    ProjectOutputSyncJob,
    ProjectQuote,
    ProjectStatusHistory,
    ProjectTrial,
    ProjectTrialResultRevision,
    ProjectWorkItem,
    QuotationAmendment,
)
from modules.approval import services as approvals
from modules.audit.models import BusinessOperation
from modules.hr.models import RecruitmentRequest
from modules.iam.models import FeishuIdentity, PermissionScope

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(settings):
    settings.SESSION_COOKIE_SECURE = False
    ctx = create_settlement_context(settings, suffix="manual-close")
    ctx.project.flow_revision = 7
    ctx.project.commercial_workflow_version = 2
    ctx.project.save()
    bind_project_pmo(ctx.other_person)
    grant_operation(ctx.other_person, "annotation.view_project")
    grant_operation(ctx.other_person, "annotation.close_project_manually")
    ctx.data = {
        "version": ctx.project.version,
        "reason": "  客户提前终止  ",
        "idempotency_key": "close",
    }
    return ctx


@pytest.mark.parametrize(
    "status",
    [
        "TRIAL",
        "RETROSPECTIVE",
        "WAITING_QUOTE",
        "QUOTING",
        "WAITING_START",
        "OPERATING",
        "PAUSED",
        "STAGE_DELIVERED",
        "FINAL_DELIVERED",
    ],
)
def test_close_once_from_each_supported_state(ctx, status):
    ctx.project.status = status
    ctx.project.save()
    trial = ProjectTrial.objects.create(project=ctx.project, status="IN_PROGRESS")
    result = services.close_project_manually(ctx.other, ctx.project.pk, ctx.data)
    assert result["project_status"] == "CLOSED"
    assert result["closure"]["from_status"] == status
    assert result["closure"]["reason"] == "客户提前终止"
    assert result["closure"]["closed_by_id"] == ctx.other.pk
    assert services.close_project_manually(ctx.other, ctx.project.pk, ctx.data) == result
    for change in [{"idempotency_key": "second"}, {"reason": "不同原因"}]:
        with pytest.raises(HttpError) as error:
            services.close_project_manually(ctx.other, ctx.project.pk, ctx.data | change)
        assert error.value.status_code == 409
    ctx.project.refresh_from_db()
    trial.refresh_from_db()
    assert ctx.project.status == "CLOSED" and ctx.project.ended_on
    assert ctx.project.version == ctx.data["version"] + 1
    assert ctx.project.manual_closure.history == ProjectStatusHistory.objects.get(
        project=ctx.project
    )
    assert (
        ProjectFlowCommand.objects.filter(project=ctx.project, operation="MANUAL_CLOSE").count()
        == 1
    )
    assert not trial.result and not trial.result_revisions.exists()
    assert (
        BusinessOperation.objects.filter(
            action="project.delivery", object_id=ctx.project.pk
        ).count()
        == 1
    )


def test_close_api_detail_and_validation(ctx):
    client = Client()
    client.force_login(ctx.other)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.other).pk
    session["iam_auth_version"] = ctx.other.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/projects/{ctx.project.pk}"
    assert client.get(url).json()["can_manual_close"] is True

    def post(**changes):
        return client.post(
            url + "/manual-close", ctx.data | changes, content_type="application/json"
        )

    assert post(reason="   ").status_code == 422
    assert post(version=ctx.project.version + 1).status_code == 409
    assert not ProjectStatusHistory.objects.exists()
    response = post()
    assert response.status_code == 200, response.content
    detail = client.get(url).json()
    assert not detail["can_manual_close"]
    assert detail["manual_closure"] == response.json()["closure"]
    assert services.project_detail(ctx.actor, ctx.project.pk).get("manual_closure") is None


def test_close_requires_both_pmo_role_and_action_grant(ctx):
    grant_operation(ctx.person, "annotation.close_project_manually")
    for superuser in (False, True):
        ctx.actor.is_superuser = superuser
        ctx.actor.save()
        assert not services.project_detail(ctx.actor, ctx.project.pk)["can_manual_close"]
        with pytest.raises(PermissionDenied):
            services.close_project_manually(ctx.actor, ctx.project.pk, ctx.data)
    PermissionScope.objects.filter(
        person=ctx.other_person, permission__codename="close_project_manually"
    ).delete()
    assert not services.project_detail(ctx.other, ctx.project.pk)["can_manual_close"]
    with pytest.raises(PermissionDenied):
        services.close_project_manually(ctx.other, ctx.project.pk, ctx.data)
    assert not ProjectManualClosure.objects.exists()


def test_close_cancels_only_production_work_and_pending_approvals(ctx):
    now = timezone.now()
    project = ctx.project
    trial = ProjectTrial.objects.create(project=project, status="SUCCEEDED", result="SUCCESS")
    revision = ProjectTrialResultRevision.objects.create(
        trial=trial, revision=1, result="SUCCESS", recorded_by=ctx.other, recorded_at=now
    )
    quote = ProjectQuote.objects.create(
        project=project,
        created_by=ctx.other,
        trial_result_revision=revision,
        round=1,
        is_legacy=False,
        status="DRAFT",
    )
    amendment = QuotationAmendment.objects.create(
        project=project,
        actor=ctx.actor,
        quote=quote,
        base_version=1,
        before={},
        after={},
        preview_fingerprint="v1",
        reason="变更",
        idempotency_key="q1",
        request_hash="x",
    )
    request = RecruitmentRequest.objects.create(
        project=project,
        applicant=ctx.actor,
        submitted_at=now,
        latest_submitted_at=now,
        applicant_person=ctx.person,
        department=ctx.person.organization,
        position=ctx.person.position,
        ownership_type="PROJECT",
        ownership_id=project.pk,
        headcount=1,
        deadline=now.date() + timedelta(days=10),
        idempotency_key="r1",
        request_hash="r",
    )
    job = ProjectOutputSyncJob.objects.create(
        project=project,
        actor=ctx.actor,
        date_from=now.date(),
        date_to=now.date(),
        source_version=1,
        logical_source_id="s",
        status="PENDING_APPROVAL",
        authority_mode="APPROVAL",
    )
    for kind in [
        "TRIAL_OUTPUT",
        "TRIAL_REVIEW",
        "OPERATING_RECONCILE",
        "OPERATING_STAFFING",
        "OUTPUT_REPAIR",
        "STARTUP_MANAGEMENT",
    ]:
        ProjectWorkItem.objects.create(project=project, kind=kind, source_key=kind, title=kind)
    tasks = [
        approvals.open_business_task(
            approval_type=kind,
            object_type=model,
            object_id=row.pk,
            initiator_id=ctx.actor.pk,
            round=1,
            snapshot={"project_id": project.pk},
        )
        for kind, model, row in [
            ("PROJECT_QUOTATION_AMENDMENT", "quotation_amendment", amendment),
            ("RECRUITMENT_REQUEST", "recruitment_request", request),
            ("PROJECT_OUTPUT_BACKFILL", "project_output_sync_job", job),
            ("PROJECT_ACCEPTANCE", "acceptance_batch", ctx.batch),
        ]
    ]
    result = services.close_project_manually(ctx.other, project.pk, ctx.data)
    assert result["terminated"]["recruitment"] == 1
    for row in (quote, amendment, request, job, *tasks):
        row.refresh_from_db()
    assert quote.status == amendment.status == "TERMINATED"
    assert request.status == "ENDED" and request.end_reason == "PROJECT_CLOSED"
    assert job.status == "CANCELED"
    assert not ProjectWorkItem.objects.filter(project=project, status="OPEN").exists()
    assert [task.status for task in tasks] == ["CANCELLED"] * 3 + ["PENDING"]
    assert all(task.instance.status == task.status for task in tasks)
    assert BusinessOperation.objects.filter(action="approval.cancelled").count() == 3


def test_closed_project_rejects_manual_and_scheduled_output_sync(ctx):
    from uuid import uuid4

    from modules.annotation.models import ProjectOutputConfiguration
    from output_person_type_fixtures import ensure_output_person_type_seeds

    ensure_output_person_type_seeds()
    now = timezone.now()
    config = ProjectOutputConfiguration.objects.create(
        project=ctx.project, updated_by=ctx.actor, source_status="CONFIGURED", validated_at=now
    )
    grant_operation(ctx.person, "annotation.view_project_output")
    grant_operation(ctx.person, "annotation.sync_project_output")
    services.close_project_manually(ctx.other, ctx.project.pk, ctx.data)
    assert services.schedule_output_sync(slot="DAILY") == 0
    with pytest.raises(HttpError) as denied:
        services.request_output_sync(
            ctx.actor,
            ctx.project.pk,
            {
                "idempotency_key": uuid4(),
                "version": config.version,
                "date_from": now.date(),
                "date_to": now.date(),
            },
        )
    assert denied.value.status_code == 409
    assert not ProjectOutputSyncJob.objects.filter(project=ctx.project).exists()


@pytest.mark.django_db(transaction=True)
def test_two_pmos_cannot_both_close_the_project(ctx):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections

    from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy

    grant_operation(ctx.person, "annotation.close_project_manually")
    AuthorizationBinding.objects.create(
        role=ProjectAuthorizationPolicy.objects.get(pk=1).role,
        person=ctx.person,
        target_type="person",
        reason="second PMO",
    )
    barrier = Barrier(2)

    def close(actor):
        close_old_connections()
        try:
            barrier.wait(timeout=15)
            return services.close_project_manually(actor, ctx.project.pk, ctx.data)[
                "project_status"
            ]
        except HttpError as error:
            return error.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(close, [ctx.actor, ctx.other])) == {"CLOSED", 409}
    assert ProjectManualClosure.objects.count() == ProjectStatusHistory.objects.count() == 1
