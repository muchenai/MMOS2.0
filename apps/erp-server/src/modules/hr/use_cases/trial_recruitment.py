import hashlib
import json

from django.db import IntegrityError, connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.annotation.models import Project, ProjectInitiationRequest, ProjectTrial
from modules.audit.services import record_business_operation
from modules.integration.services import (
    schedule_trial_resource_dispatch,
    trial_resource_capabilities,
)

from ..dto import TrialRecruitmentCommand, TrialRecruitmentPersonCommand
from ..models import Person, RecruitmentDemand, RecruitmentDemandPerson

CONFIRMABLE_RECRUITMENT_STATUSES = {"DRAFT", "PENDING_SEND", "RECEIVED", "PROCESSING"}


def _result(row, *, confirmed_count=None):
    if confirmed_count is None:
        confirmed_count = row.confirmed_people.count()
    return {
        "demand_id": row.pk,
        "demand_type": row.demand_type,
        "project_id": row.project_id,
        "trial_id": row.trial_id,
        "application_id": row.initiation_application_id,
        "headcount": row.headcount,
        "requirement_text": row.requirement_text,
        "status": row.status,
        "dispatch_status": row.dispatch_status,
        "can_retry": row.dispatch_status == RecruitmentDemand.DispatchStatus.FAILED,
        "error_code": row.error_code,
        "confirmed_count": confirmed_count,
        "version": row.version,
        "created_at": row.created_at,
    }


@transaction.atomic
def create_trial_recruitment(*, actor, project_id, trial_id, application_id, command):
    from django.conf import settings

    if getattr(settings, "RECRUITMENT_REQUESTS_ENABLED", False):
        raise HttpError(409, "请使用招聘提报统一表单提交，并由招聘经理审批分配")
    payload = validated(TrialRecruitmentCommand, command)
    canonical = json.dumps(
        {
            "project_id": project_id,
            "trial_id": trial_id,
            "application_id": application_id,
            "headcount": payload["headcount"],
            "requirement_text": payload["requirement_text"],
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    lock_key = int.from_bytes(
        hashlib.sha256(
            f"trial-recruitment:{actor.pk}:{payload['idempotency_key']}".encode()
        ).digest()[:8],
        signed=True,
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
    previous = RecruitmentDemand.objects.filter(
        requested_by=actor,
        idempotency_key=payload["idempotency_key"],
    ).first()
    if previous:
        if previous.request_hash != fingerprint:
            raise HttpError(409, "幂等键已用于其他试标招聘需求")
        return _result(previous)

    project = get_object_or_404(Project, pk=project_id, is_legacy=False)
    trial = get_object_or_404(ProjectTrial, pk=trial_id, project=project)
    application = get_object_or_404(
        ProjectInitiationRequest,
        pk=application_id,
        project=project,
    )
    capability = trial_resource_capabilities()["recruitment"]
    dispatch_status = (
        RecruitmentDemand.DispatchStatus.PENDING
        if capability["configured"]
        else RecruitmentDemand.DispatchStatus.NOT_CONFIGURED
    )
    row = RecruitmentDemand.objects.create(
        demand_type=RecruitmentDemand.DemandType.TRIAL,
        project=project,
        trial=trial,
        initiation_application=application,
        requested_by=actor,
        headcount=payload["headcount"],
        requirement_text=payload["requirement_text"],
        status="DRAFT",
        dispatch_status=dispatch_status,
        idempotency_key=payload["idempotency_key"],
        request_hash=fingerprint,
        error_code="" if capability["configured"] else capability["code"],
    )
    record_business_operation(
        actor=actor,
        action="trial.recruitment_requested",
        object_type="recruitment_demand",
        object_id=row.pk,
        after={
            "project_id": project.pk,
            "trial_id": trial.pk,
            "application_id": application.pk,
            "headcount": row.headcount,
            "status": row.status,
            "dispatch_status": row.dispatch_status,
            "error_code": row.error_code,
            "version": row.version,
        },
    )
    if capability["configured"]:
        schedule_trial_resource_dispatch("recruitment", row.pk)
    return _result(row)


@transaction.atomic
def confirm_trial_recruitment_person(*, demand_id, command):
    payload = validated(TrialRecruitmentPersonCommand, command)
    canonical = json.dumps(
        {"demand_id": demand_id, "person_id": payload["person_id"]},
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    demand = get_object_or_404(
        RecruitmentDemand.objects.select_for_update(of=("self",)).select_related("trial__project"),
        pk=demand_id,
        demand_type__in=[
            RecruitmentDemand.DemandType.TRIAL,
            RecruitmentDemand.DemandType.EXECUTION,
        ],
    )
    previous = RecruitmentDemandPerson.objects.filter(
        demand=demand,
        result_key=payload["result_key"],
    ).first()
    if previous:
        if previous.result_hash != fingerprint:
            raise HttpError(409, "结果键已用于其他招聘到位人员")
        return _result(demand)
    if demand.status not in CONFIRMABLE_RECRUITMENT_STATUSES:
        raise HttpError(409, "当前招聘需求状态不能确认到位人员")
    if demand.demand_type == RecruitmentDemand.DemandType.TRIAL:
        if demand.trial.project.status != "TRIAL" or demand.trial.status != "IN_PROGRESS":
            raise HttpError(409, "试标已经结束，招聘到位结果不再生效")
    elif demand.project.status not in {"OPERATING", "PAUSED"}:
        raise HttpError(409, "项目已不在执行阶段，招聘到位结果不再生效")
    confirmed_count = demand.confirmed_people.count()
    if confirmed_count >= demand.headcount:
        raise HttpError(409, "招聘到位人数已经达到需求人数")
    person = (
        Person.objects.filter(
            pk=payload["person_id"],
            status="ACTIVE",
            person_type="INTERNAL",
            employee_no__isnull=False,
        )
        .exclude(employee_no="")
        .first()
    )
    if not person:
        raise HttpError(409, "人员必须先进入人员主库并具备有效员工编号")
    if RecruitmentDemandPerson.objects.filter(demand=demand, person=person).exists():
        raise HttpError(409, "该人员已经关联到当前招聘需求")
    try:
        with transaction.atomic():
            RecruitmentDemandPerson.objects.create(
                demand=demand,
                person=person,
                result_key=payload["result_key"],
                result_hash=fingerprint,
                confirmed_at=timezone.now(),
            )
    except IntegrityError:
        raise HttpError(409, "招聘到位人员或结果键重复") from None
    confirmed_count += 1
    demand.status = "PERSON_CONFIRMED" if confirmed_count == demand.headcount else "PROCESSING"
    demand.version += 1
    demand.save(update_fields=["status", "version", "updated_at"])
    return _result(demand)
