"""审批待生效与生效事务；员工编号、登录绑定、历史项目不随异动重建。"""

from datetime import datetime, time, timedelta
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

BJ = ZoneInfo("Asia/Shanghai")
PAST_EFFECTIVE_ERROR = "past_effective_date"
SUPERSEDED_ERROR = "superseded_by_later_assignment"


def classify_late_arrival(evidence):
    """区分启用前存量与运行期迟到；口径与审批执行策略的启用边界一致。

    缺启用时点或审批实际发生时间时返回 unknown，保留最近可信状态待核对。
    """
    event = evidence.event
    job = event.execution_job if event.execution_job_id else None
    started_at = job.policy.started_at if job is not None else None
    occurred_at = event.approval_created_at
    if started_at is None or occurred_at is None:
        return "unknown"
    return "backfill" if occurred_at < started_at else "runtime_late"


def late_change_superseded(change_type, effective_date, assignment, today):
    """迟到重判不能倒改已被后续任职取代的主任职。"""
    return (
        effective_date < today
        and change_type in {"RESIGNATION", "POSITION_TRANSFER", "WORK_LOCATION_CHANGE"}
        and assignment.effective_from > effective_date
    )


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
    today = timezone.now().astimezone(BJ).date()
    current = current_for_change(person, today)
    if person.assignment_version != evidence.assignment_version:
        raise HttpError(409, "人员任职在审批核验期间发生变化")
    effective_date = evidence.effective_at.astimezone(BJ).date()
    past = effective_date < today
    # 2.8.1 §2：获批结果晚到按当前时间重判；启用前的历史存量仍交人工核对。
    late_kind = classify_late_arrival(evidence) if past else ""
    runtime_late = late_kind == "runtime_late"
    hold = past and not runtime_late
    superseded = runtime_late and late_change_superseded(
        evidence.change_type, effective_date, current, today
    )
    details = {}
    if past:
        details = {
            "late_kind": late_kind,
            "late_approval_occurred_at": (
                evidence.event.approval_created_at.isoformat()
                if evidence.event.approval_created_at
                else None
            ),
            "late_rejudged_at": timezone.now().isoformat() if runtime_late else None,
        }
    # 运行期迟到按获批日重判并立即生效；历史存量不倒改，保持待核对。
    # 离职访问截止取获批生效日；已被新任职取代的迟到单不设撤权截止。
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
        if evidence.change_type == "RESIGNATION" and (not past or (runtime_late and not superseded))
        else None,
        status="REVIEW_REQUIRED" if hold else "WAITING",
        error_code=PAST_EFFECTIVE_ERROR if hold else "",
        details=details,
    )
    if (
        evidence.change_type == "RESIGNATION"
        and not past
        and person.employment_status == Person.EmploymentStatus.EMPLOYED
    ):
        person.employment_status = Person.EmploymentStatus.LEAVING
        person.save(update_fields=["employment_status", "updated_at"])
    _audit(actor, "lifecycle.late_rejudged" if runtime_late else "lifecycle.staged", change)
    return change


@transaction.atomic
def apply_approval_change(change_id, evidence_id):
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
    return _apply_change(change, evidence, actor)


def _apply_change(change, evidence, actor):
    """应用已核验的人事计划；调用方负责证据、范围与状态校验。"""
    from modules.iam.services import advance_authorization_revision, revoke_resigned_person_access

    person = Person.objects.select_for_update().get(pk=change.person_id)
    if person.assignment_version != change.expected_version:
        change.status, change.error_code = "CONFLICT", "assignment_version_changed"
        change.save(update_fields=["status", "error_code", "updated_at"])
        _audit(actor, "lifecycle.review_required", change)
        return change
    today = timezone.now().astimezone(BJ).date()
    assignment = current_for_change(
        person,
        today,
        allow_leaving=change.change_type == "RESIGNATION",
    )
    if assignment is None:
        raise HttpError(409, "缺少有效主任职")
    before = person.employment_status
    before_probation = person.probation_status
    effective_date = change.effective_at.astimezone(BJ).date()
    # 迟到重判倒改不了已被后续任职取代的历史：保留核对依据，不硬插旧段。
    if late_change_superseded(change.change_type, effective_date, assignment, today):
        change.status, change.error_code = "REVIEW_REQUIRED", SUPERSEDED_ERROR
        change.access_cutoff_at = None
        change.details = {
            **(change.details or {}),
            "superseded": {
                "effective_date": effective_date.isoformat(),
                "current_assignment_from": assignment.effective_from.isoformat(),
                "checked_at": timezone.now().isoformat(),
            },
        }
        change.save(
            update_fields=["status", "error_code", "access_cutoff_at", "details", "updated_at"]
        )
        _audit(actor, "lifecycle.review_required", change)
        return change
    created_resignation_id: int | None = None
    if change.change_type == "RESIGNATION":
        assignment.status, assignment.effective_to = "CLOSED", effective_date
        assignment.save(update_fields=["status", "effective_to", "updated_at"])
        person.employment_status = "LEFT"
        resignation_obj = Resignation.objects.create(
            person=person,
            change=change,
            status="APPLIED",
            last_working_date=effective_date - timedelta(days=1),
        )
        created_resignation_id = resignation_obj.pk
        from modules.annotation import services as annotation_services

        annotation_services.end_person_project_members(
            actor=actor,
            person_id=person.pk,
            effective_at=change.effective_at,
            source_change_id=change.pk,
        )
        # 2.10.0 §3.1／§4.7：离职正式生效时结束对应劳动、劳务或实习主合同执行，
        # 保密等其他协议按自身期限独立判断。单份合同失败只留痕，不回退离职。
        from .contract_exit import terminate_main_contracts_for_exit

        terminate_main_contracts_for_exit(
            person,
            effective_on=effective_date,
            change_id=change.pk,
            reason="离职正式生效，按最后工作日次日结束主合同执行",
        )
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
        if created_resignation_id is not None:
            import logging

            from django.db import transaction

            from .certificate_dispatch import evaluate_resignation_certificate_readiness

            _pid = person.pk
            _rid = created_resignation_id
            _cid = change.pk

            def _trigger_resignation_cert() -> None:
                try:
                    evaluate_resignation_certificate_readiness(
                        _pid,
                        resignation_id=_rid,
                        personnel_change_id=_cid,
                    )
                except Exception:
                    logging.getLogger(__name__).warning(
                        "resignation_cert_auto_trigger_failed person_id=%s resignation_id=%s",
                        _pid,
                        _rid,
                        exc_info=True,
                    )

            transaction.on_commit(_trigger_resignation_cert)
    advance_authorization_revision()
    _audit(actor, "lifecycle.applied", change)
    return change


def _authorize_past_release(actor, change):
    from modules.iam.models import UserPersonLink
    from modules.iam.services import (
        active_user,
        business_authorization_summary,
        business_permissions_enabled,
    )

    user = active_user(actor, exclude_authorities=True, exclude_access_ended=True)
    if user is None:
        raise PermissionDenied
    permission = (
        "hr.set_person_status"
        if change.change_type == "RESIGNATION"
        else "hr.change_primary_assignment"
    )
    if business_permissions_enabled():
        summary = business_authorization_summary(user, granular=True)
        if summary["scopes"].get(permission, "none") == "none":
            raise PermissionDenied
        scope = summary["object_scopes"].get(permission)
        if (
            scope is None
            or not Person.objects.filter(scope.people_filter(), pk=change.person_id).exists()
        ):
            raise PermissionDenied
        if not user.is_superuser:
            if summary["person_id"] is None or summary["person_id"] == change.person_id:
                raise PermissionDenied
            if UserPersonLink.objects.filter(
                person_id=change.person_id, user__is_superuser=True
            ).exists():
                raise PermissionDenied
        return user, scope
    if not (user.has_perm(permission) or user.has_perm("hr.manage_people")):
        raise PermissionDenied
    return user, None


@transaction.atomic
def release_past_change(actor, change_id, *, effective_from=None, reason=""):
    """人工放行启用前存量计划：确认后按当前时点应用，生效日可指定但不晚于今天。"""
    lock_structure_mutation()
    change = PersonnelChange.objects.select_for_update().filter(pk=change_id).first()
    if change is None:
        raise HttpError(404, "人事计划不存在")
    user, scope = _authorize_past_release(actor, change)
    if change.status != "REVIEW_REQUIRED" or change.error_code != PAST_EFFECTIVE_ERROR:
        raise HttpError(409, "当前人事计划不需要人工放行")
    evidence = change.approval_evidence
    if evidence is None:
        raise HttpError(409, "缺少可核验的审批证据，请重新核验审批结果")
    if (
        change.source_event_id != evidence.event_id
        or change.source_key != evidence.event.correlation_key
        or change.person_id != evidence.person_id
        or change.request_digest != evidence.detail_digest
        or evidence.approval_status != "APPROVED"
        or evidence.reverted
    ):
        raise HttpError(409, "审批生效证据与原计划不一致")
    if change.change_type not in {
        "RESIGNATION",
        "POSITION_TRANSFER",
        "WORK_LOCATION_CHANGE",
        "PROBATION_CONVERSION",
    }:
        raise HttpError(409, "异动类型尚未完成映射")
    reason = (reason or "").strip()
    if not reason:
        raise HttpError(422, "请填写放行依据")
    person = Person.objects.select_for_update().get(pk=change.person_id)
    if change.change_type in {"POSITION_TRANSFER", "WORK_LOCATION_CHANGE"}:
        from modules.integration.services import approval_targets_match_evidence

        if change.change_type != evidence.change_type or change.company_id != person.company_id:
            raise HttpError(409, "审批生效证据与原计划不一致")
        if not approval_targets_match_evidence(evidence):
            change.error_code = "approval_target_mapping_changed"
            change.save(update_fields=["error_code", "updated_at"])
            _audit(user, "lifecycle.review_required", change)
            return change
    if change.change_type == "POSITION_TRANSFER" and scope is not None:
        if not scope.assignment_department_allowed(
            person, evidence.department_mapping.department_id
        ):
            raise PermissionDenied
        if not user.is_superuser:
            from modules.iam.services import assignment_authorization_impact

            assignment_authorization_impact(
                user,
                person.pk,
                company_id=person.company_id,
                department_id=evidence.department_mapping.department_id,
                position_id=evidence.position_mapping.position_id,
                manager_id=person.manager_id,
                check_manager=False,
            )
    now = timezone.now()
    previous_effective = change.effective_at
    if effective_from is not None and (
        previous_effective is None or effective_from != previous_effective.astimezone(BJ).date()
    ):
        target = datetime.combine(effective_from, time.min, tzinfo=BJ)
        if target > now:
            raise HttpError(422, "放行日期不能晚于当前时间")
        change.effective_at = target
        if change.change_type == "RESIGNATION":
            change.access_cutoff_at = target
    if change.change_type == "RESIGNATION" and change.access_cutoff_at is None:
        # 人工放行即视为接受该离职计划，补建访问截止边界并立即撤权。
        change.access_cutoff_at = change.effective_at
    # 人工确认即接受当前任职事实，避免放行后立刻因版本变化转冲突。
    change.expected_version = person.assignment_version
    change.details = {
        **(change.details or {}),
        "past_release": {
            "reason": reason,
            "released_by": getattr(actor, "pk", None),
            "released_at": now.isoformat(),
            "original_effective_at": (
                previous_effective.astimezone(BJ).isoformat() if previous_effective else None
            ),
        },
    }
    change.status, change.error_code = "WAITING", ""
    change.save(
        update_fields=[
            "effective_at",
            "access_cutoff_at",
            "expected_version",
            "details",
            "status",
            "error_code",
            "updated_at",
        ]
    )
    _audit(actor, "lifecycle.past_released", change)
    if change.effective_at <= timezone.now():
        return _apply_change(change, evidence, actor)
    return change


@transaction.atomic
def reconcile_revoked_approval(evidence_id):
    lock_structure_mutation()
    evidence, actor = verified_evidence(evidence_id)
    if evidence.approval_status == "APPROVED" and not evidence.reverted:
        raise HttpError(409, "审批仍为有效通过状态")
    if not evidence.reverted and evidence.approval_status not in {
        "REVERTED",
        "CANCELED",
        "DELETED",
        "REJECTED",
    }:
        raise HttpError(409, "审批未处于明确撤销或驳回终态，不得取消已接收计划")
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
def hold_unprocessable_approval_change(event_id, *, execution_job_id=None):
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
    waiting = PersonnelChange.objects.select_for_update(of=("self",)).filter(
        source_key=event.correlation_key, status="WAITING"
    )
    if event.transport == "API_CONFIRMED":
        # 执行任务可能在生成新回执前失败，前一次回执仍是成功的。只接受本任务的终态。
        job = event.execution_job
        if (
            job.pk != execution_job_id
            or job.confirmed_event_id != event.pk
            or job.config_id != event.config_id
            or job.instance_code != event.instance_code
            or job.approval_code != event.approval_code
            or job.state not in {"FAILED", "REVIEW_REQUIRED", "BEFORE_CUTOFF"}
            or job.next_attempt_at is not None
            or job.fence is not None
            or job.lease_until is not None
        ):
            return
        waiting = waiting.filter(source_event__execution_job_id=job.pk)
    else:
        if execution_job_id is not None:
            return
        if event.worker_token and event.lease_until and event.lease_until > timezone.now():
            return
        if not (
            event.status == "CONFLICT"
            or (event.status == "FAILED" and event.next_attempt_at is None)
            or event.round_attempt_count >= 4
        ):
            return
    change = waiting.first()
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
    current_for_change(
        person,
        timezone.now().astimezone(BJ).date(),
        allow_leaving=change.change_type == "RESIGNATION",
    )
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
        .exclude(source_event__transport="API_CONFIRMED")
        .order_by("effective_at", "pk")
        .values_list("source_event_id", flat=True)[:limit]
    )
