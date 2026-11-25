"""审批待生效与生效事务；员工编号、登录绑定、历史项目不随异动重建。"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.organization.services import lock_structure_mutation

from ..models import (
    Person,
    PersonLifecycleHistory,
    PersonnelChange,
    ProbationConversion,
    Resignation,
)
from .approval_validation import verified_evidence
from .assignment_preview import current_for_change
from .assignment_validation import target_resources
from .assignment_write import replace_assignment


def _audit(actor, action, change):
    audit.record_business_operation(
        actor=actor,
        action=action,
        object_type="personnel_change",
        object_id=change.pk,
        after=dict(
            person_id=change.person_id,
            change_type=change.change_type,
            status=change.status,
            effective_at=change.effective_at,
            source_event_id=change.source_event_id,
            error_code=change.error_code,
        ),
    )


# 保密、竞业类约定独立于劳动关系，离职不随之终止。
_CONTRACT_KEPT_ON_RESIGNATION = ("保密", "NDA", "竞业")


def _terminate_labor_contracts_on_resignation(actor, person, effective_date):
    """离职生效时按生效日终止主劳动合同，保密与竞业约定继续按自身条件履行。"""
    from django.db.models import Q

    from ..contract_execution_policy import contract_execution
    from ..models import EmploymentContract

    contracts = (
        EmploymentContract.objects.select_for_update()
        .filter(Q(details__person_id=person.pk) | Q(details__personId=person.pk))
        .filter(status="ACTIVE")
        .order_by("pk")
    )
    for contract in contracts:
        details = contract.details if isinstance(contract.details, dict) else {}
        contract_type = str(details.get("contract_type") or "")
        if any(marker in contract_type for marker in _CONTRACT_KEPT_ON_RESIGNATION):
            continue
        terms = dict(details.get("terms") or {})
        if terms.get("termination_effective_on"):
            # 已有人工核对过的终止登记，不覆盖既有结论。
            continue
        signing_status = details.get("signing_status") or (
            "signed" if details.get("signed_at") else "unknown"
        )
        if contract_execution(signing_status, terms, today=effective_date)["state"] != "in_effect":
            # 未签署、未生效或已到期的合同不按离职改写。
            continue
        before = dict(terms)
        terms["termination_effective_on"] = effective_date.isoformat()
        terms["revision"] = before.get("revision", 0) + 1
        contract.details = {**details, "terms": terms}
        contract.save(update_fields=["details", "updated_at"])
        audit.record_business_operation(
            actor=actor,
            action="employment_contract.termination_recorded",
            object_type="employment_contract",
            object_id=contract.pk,
            before=before,
            after=terms,
            reason="离职生效，主劳动合同按生效日终止",
        )


@transaction.atomic
def stage_approval_change(evidence_id):
    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    if evidence.approval_status != "APPROVED" or evidence.reverted:
        raise HttpError(409, "审批未处于有效通过状态")
    event = evidence.event
    person = Person.objects.select_for_update().get(pk=evidence.person_id)
    existing = (
        PersonnelChange.objects.select_for_update().filter(source_key=event.correlation_key).first()
    )
    if existing:
        if existing.request_digest != evidence.detail_digest:
            raise HttpError(409, "同一审批的员工或生效内容已经变化，需要人工核查")
        return existing
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    current_for_change(person, today)
    if person.assignment_version != evidence.assignment_version:
        raise HttpError(409, "人员任职在审批核验期间发生变化")
    past = evidence.effective_at.astimezone(ZoneInfo("Asia/Shanghai")).date() < today
    # 已过期的首次到达不倒改历史；只有接受的离职计划才建立即时访问截止边界。
    change = PersonnelChange.objects.create(
        person=person,
        company_id=person.company_id,
        source_event=event,
        approval_evidence=evidence,
        source_key=event.correlation_key,
        request_digest=evidence.detail_digest,
        expected_version=person.assignment_version,
        change_type=evidence.change_type,
        effective_at=evidence.effective_at,
        access_cutoff_at=evidence.effective_at
        if evidence.change_type == "RESIGNATION" and not past
        else None,
        status="REVIEW_REQUIRED" if past else "WAITING",
        error_code="past_effective_date" if past else "",
    )
    if (
        evidence.change_type == "RESIGNATION"
        and not past
        and person.employment_status == Person.EmploymentStatus.EMPLOYED
    ):
        person.employment_status = Person.EmploymentStatus.LEAVING
        person.save(update_fields=["employment_status", "updated_at"])
    _audit(actor, "lifecycle.staged", change)
    return change


@transaction.atomic
def apply_approval_change(change_id, evidence_id):
    from modules.iam.services import advance_authorization_revision, revoke_resigned_person_access

    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    change = PersonnelChange.objects.select_for_update().get(pk=change_id)
    if (
        change.source_key != evidence.event.correlation_key
        or change.person_id != evidence.person_id
        or change.request_digest != evidence.detail_digest
        or evidence.approval_status != "APPROVED"
        or evidence.reverted
    ):
        raise HttpError(409, "审批生效证据与原计划不一致")
    if change.status != "WAITING" or change.effective_at > timezone.now():
        return change
    person = Person.objects.select_for_update().get(pk=change.person_id)
    if person.assignment_version != change.expected_version:
        change.status, change.error_code = "CONFLICT", "assignment_version_changed"
        change.save(update_fields=["status", "error_code", "updated_at"])
        _audit(actor, "lifecycle.review_required", change)
        return change
    today = timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date()
    assignment = current_for_change(
        person,
        today,
        allow_leaving=change.change_type == "RESIGNATION",
    )
    if assignment is None:
        raise HttpError(409, "缺少有效主任职")
    before = person.employment_status
    before_probation = person.probation_status
    effective_date = change.effective_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
    if change.change_type == "RESIGNATION":
        assignment.status, assignment.effective_to = "CLOSED", effective_date
        assignment.save(update_fields=["status", "effective_to", "updated_at"])
        person.employment_status = "LEFT"
        Resignation.objects.create(
            person=person,
            change=change,
            status="APPLIED",
            last_working_date=effective_date - timedelta(days=1),
        )
        from modules.annotation import services as annotation_services

        annotation_services.end_person_project_members(
            actor=actor,
            person_id=person.pk,
            effective_at=change.effective_at,
            source_change_id=change.pk,
        )
        _terminate_labor_contracts_on_resignation(actor, person, effective_date)
    elif change.change_type == "POSITION_TRANSFER":
        company, department, position, manager = target_resources(
            person,
            dict(
                company_id=person.company_id,
                department_id=evidence.department_mapping.department_id,
                position_id=evidence.position_mapping.position_id,
                manager_id=person.manager_id,
            ),
            business_day=effective_date,
        )
        assignment = replace_assignment(
            actor=actor,
            person=person,
            current=assignment,
            company=company,
            department=department,
            position=position,
            manager=manager,
            date=effective_date,
            reason="已核验飞书岗位变动审批",
        )
    elif change.change_type == "WORK_LOCATION_CHANGE":
        from modules.organization.services import selectable_work_location

        location = selectable_work_location(
            evidence.work_location_mapping.work_location_id, business_day=effective_date
        )
        if person.work_location_ref_id != location.pk:
            # 旧任职段保留当时地点；新任职段继承其他任职资料。
            person.work_location_ref = location
            person.save(update_fields=["work_location_ref", "updated_at"])
            assignment = replace_assignment(
                actor=actor,
                person=person,
                current=assignment,
                company=assignment.company,
                department=assignment.organization,
                position=assignment.position,
                manager=assignment.manager,
                date=effective_date,
                reason="已核验飞书工作地点变更",
            )
    elif change.change_type == "PROBATION_CONVERSION":
        if ProbationConversion.objects.filter(person=person, status="APPLIED").exists():
            raise HttpError(409, "已有转正记录，需要人工核查")
        ProbationConversion.objects.create(
            person=person, change=change, conversion_date=effective_date, status="APPLIED"
        )
        person.probation_status = Person.ProbationStatus.REGULAR
    else:
        raise HttpError(409, "异动类型尚未完成映射")
    if change.change_type not in {"POSITION_TRANSFER", "WORK_LOCATION_CHANGE"}:
        person.assignment_version += 1
        person.save(
            update_fields=[
                "employment_status",
                "probation_status",
                "assignment_version",
                "updated_at",
            ]
        )
    change.status, change.applied_at = "APPLIED", timezone.now()
    change.assignment, change.result_version = assignment, person.assignment_version
    change.approval_evidence = evidence
    change.save(
        update_fields=[
            "status",
            "applied_at",
            "assignment",
            "result_version",
            "approval_evidence",
            "updated_at",
        ]
    )
    PersonLifecycleHistory.objects.create(
        person=person,
        change=change,
        status="APPLIED",
        before_employment_status=before,
        after_employment_status=person.employment_status,
        details={
            "probation_snapshot_version": 1,
            "before": {"probation_status": before_probation},
            "after": {"probation_status": person.probation_status},
        },
    )
    if change.change_type == "RESIGNATION":
        revoke_resigned_person_access(change.pk)
    advance_authorization_revision()
    _audit(actor, "lifecycle.applied", change)
    return change


@transaction.atomic
def reconcile_revoked_approval(evidence_id):
    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    if evidence.approval_status == "APPROVED" and not evidence.reverted:
        raise HttpError(409, "审批仍为有效通过状态")
    change = (
        PersonnelChange.objects.select_for_update()
        .filter(source_key=evidence.event.correlation_key)
        .first()
    )
    if change is None or change.status in {"CANCELED", "COMPENSATION_REQUIRED"}:
        return change
    took_effect = bool(change.applied_at) or (
        change.access_cutoff_at is not None and change.access_cutoff_at <= timezone.now()
    )
    if not took_effect and change.change_type == "RESIGNATION":
        person = Person.objects.select_for_update().get(pk=change.person_id)
        has_other_future_resignation = (
            PersonnelChange.objects.filter(
                person_id=person.pk,
                change_type="RESIGNATION",
                status="WAITING",
                effective_at__gt=timezone.now(),
            )
            .exclude(pk=change.pk)
            .exists()
        )
        if (
            person.employment_status == Person.EmploymentStatus.LEAVING
            and not has_other_future_resignation
        ):
            person.employment_status = Person.EmploymentStatus.EMPLOYED
            person.save(update_fields=["employment_status", "updated_at"])
    change.status = "COMPENSATION_REQUIRED" if took_effect else "CANCELED"
    change.error_code = (
        "approval_revoked_after_effect" if took_effect else "approval_no_longer_approved"
    )
    change.save(update_fields=["status", "error_code", "updated_at"])
    _audit(actor, "lifecycle.review_required", change)
    return change


@transaction.atomic
def hold_unprocessable_approval_change(event_id):
    """终止自动重试的计划转人工核查；不改变人员、授权或已接受的访问截止。"""
    from modules.integration.models import IntegrationInboxEvent

    lock_structure_mutation()
    event = IntegrationInboxEvent.objects.select_for_update().get(
        pk=event_id, provider="FEISHU_APPROVAL_V1", verified_at__isnull=False
    )
    latest_id = (
        IntegrationInboxEvent.objects.filter(
            provider=event.provider, correlation_key=event.correlation_key
        )
        .exclude(status="OBSERVED")
        .order_by("-event_version", "-pk")
        .values_list("pk", flat=True)
        .first()
    )
    if latest_id != event.pk:
        return
    if event.worker_token and event.lease_until and event.lease_until > timezone.now():
        return
    terminal = (
        event.status == "CONFLICT"
        or (event.status == "FAILED" and event.next_attempt_at is None)
        or event.round_attempt_count >= 4
    )
    if not terminal:
        return
    change = (
        PersonnelChange.objects.select_for_update()
        .filter(source_key=event.correlation_key, status="WAITING")
        .first()
    )
    if change is not None:
        change.status, change.error_code = "REVIEW_REQUIRED", "approval_processing_blocked"
        change.save(update_fields=["status", "error_code", "updated_at"])
        _audit(None, "lifecycle.processing_blocked", change)


@transaction.atomic
def resume_approval_change(evidence_id, retry_command_id):
    """Only a later explicit retry may reopen a transient hold before its deadline."""
    from modules.iam.services import business_read_scope, require_sync_operation
    from modules.integration.models import ApprovalExecutionCommand
    from modules.integration.services import verify_approval_execution_retry

    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    if evidence.event.transport != "API_CONFIRMED" or type(retry_command_id) is not int:
        raise PermissionDenied
    change = (
        PersonnelChange.objects.select_for_update()
        .filter(source_key=evidence.event.correlation_key)
        .first()
    )
    if change is None or change.status != "REVIEW_REQUIRED":
        return change
    verify_approval_execution_retry(evidence.event_id, retry_command_id)
    command = (
        ApprovalExecutionCommand.objects.select_related("actor")
        .filter(
            pk=retry_command_id,
            policy_id=evidence.event.execution_job.policy_id,
            result__job_id=evidence.event.execution_job_id,
            result__state="PENDING",
            created_at__gt=change.updated_at,
        )
        .first()
    )
    if command is None:
        raise PermissionDenied
    require_sync_operation(command.actor, "integration.configure_hr_approvals")
    approvals = business_read_scope(command.actor, "integration.view_approval_events")
    people = business_read_scope(command.actor, "hr.view_people")
    if not Person.objects.filter(
        approvals.people_filter(), people.people_filter(), pk=evidence.person_id
    ).exists():
        raise PermissionDenied
    person = Person.objects.select_for_update().get(pk=change.person_id)
    if (
        change.error_code != "approval_processing_blocked"
        or change.applied_at is not None
        or change.effective_at <= timezone.now()
        or change.person_id != evidence.person_id
        or change.company_id != person.company_id
        or change.request_digest != evidence.detail_digest
        or change.effective_at != evidence.effective_at
        or change.expected_version != person.assignment_version
        or evidence.assignment_version != person.assignment_version
        or evidence.approval_status != "APPROVED"
        or evidence.reverted
    ):
        raise HttpError(409, "当前人事计划需要人工核实，不能自动恢复")
    current_for_change(person, timezone.now().astimezone(ZoneInfo("Asia/Shanghai")).date())
    change.status, change.error_code = "WAITING", ""
    change.save(update_fields=["status", "error_code", "updated_at"])
    _audit(actor, "lifecycle.resumed", change)
    return change


def due_approval_event_ids(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid approval scan limit")
    return list(
        PersonnelChange.objects.filter(
            status="WAITING",
            effective_at__lte=timezone.now(),
            source_event__isnull=False,
        )
        .order_by("effective_at", "pk")
        .values_list("source_event_id", flat=True)[:limit]
    )
