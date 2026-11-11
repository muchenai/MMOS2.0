import hashlib
import json

from django.db import connection, transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.annotation.models import Project, ProjectInitiationRequest
from modules.audit.services import record_business_operation
from modules.integration.services import (
    schedule_trial_resource_dispatch,
    trial_resource_capabilities,
)

from ..dto import TrialRecruitmentCommand
from ..models import RecruitmentDemand
from .trial_recruitment import _result


@transaction.atomic
def create_execution_recruitment(*, actor, project_id, application_id, command):
    from django.conf import settings

    if getattr(settings, "RECRUITMENT_REQUESTS_ENABLED", False):
        raise HttpError(409, "请使用招聘提报统一表单提交，并由招聘经理审批分配")
    payload = validated(TrialRecruitmentCommand, command)
    canonical = json.dumps(
        {
            "demand_type": "EXECUTION",
            "project_id": project_id,
            "application_id": application_id,
            "headcount": payload["headcount"],
            "requirement_text": payload["requirement_text"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    lock_key = int.from_bytes(
        hashlib.sha256(f"recruitment:{actor.pk}:{payload['idempotency_key']}".encode()).digest()[
            :8
        ],
        signed=True,
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
    previous = RecruitmentDemand.objects.filter(
        requested_by=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if previous:
        if previous.request_hash != fingerprint or previous.demand_type != "EXECUTION":
            raise HttpError(409, "幂等键已用于其他招聘需求")
        return _result(previous)

    project = get_object_or_404(Project, pk=project_id, is_legacy=False)
    application = get_object_or_404(ProjectInitiationRequest, pk=application_id, project=project)
    capability = trial_resource_capabilities()["recruitment"]
    row = RecruitmentDemand.objects.create(
        demand_type=RecruitmentDemand.DemandType.EXECUTION,
        project=project,
        trial=None,
        initiation_application=application,
        requested_by=actor,
        headcount=payload["headcount"],
        requirement_text=payload["requirement_text"],
        status="DRAFT",
        dispatch_status=(
            RecruitmentDemand.DispatchStatus.PENDING
            if capability["configured"]
            else RecruitmentDemand.DispatchStatus.NOT_CONFIGURED
        ),
        idempotency_key=payload["idempotency_key"],
        request_hash=fingerprint,
        error_code="" if capability["configured"] else capability["code"],
    )
    record_business_operation(
        actor=actor,
        action="project.execution_recruitment_requested",
        object_type="recruitment_demand",
        object_id=row.pk,
        after={
            "project_id": project.pk,
            "application_id": application.pk,
            "headcount": row.headcount,
            "dispatch_status": row.dispatch_status,
            "error_code": row.error_code,
            "version": row.version,
        },
    )
    if capability["configured"]:
        schedule_trial_resource_dispatch("recruitment", row.pk)
    return _result(row)


@transaction.atomic
def retry_execution_recruitment(*, actor, demand_id):
    row = get_object_or_404(
        RecruitmentDemand.objects.select_for_update(),
        pk=demand_id,
        demand_type=RecruitmentDemand.DemandType.EXECUTION,
    )
    if row.dispatch_status != RecruitmentDemand.DispatchStatus.FAILED:
        raise HttpError(409, "只有投递失败的招聘需求可以重试")
    capability = trial_resource_capabilities()["recruitment"]
    if not capability["configured"]:
        raise HttpError(409, "招聘接口尚未配置")
    row.dispatch_status = RecruitmentDemand.DispatchStatus.PENDING
    row.error_code = ""
    row.version += 1
    row.save(update_fields=["dispatch_status", "error_code", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="project.execution_recruitment_retry",
        object_type="recruitment_demand",
        object_id=row.pk,
        after={"dispatch_status": row.dispatch_status, "version": row.version},
    )
    schedule_trial_resource_dispatch("recruitment", row.pk)
    return _result(row)


def execution_recruitment_demands(project_id):
    return [
        _result(row, confirmed_count=row.confirmed_count)
        for row in RecruitmentDemand.objects.filter(
            project_id=project_id, demand_type=RecruitmentDemand.DemandType.EXECUTION
        )
        .annotate(confirmed_count=Count("confirmed_people"))
        .order_by("-created_at", "-pk")
    ]
