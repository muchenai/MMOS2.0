"""Scoped activation, immutable cutover and execution proof authorization."""

import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.iam.models import IntegrationAuthorityGrant
from modules.organization.services import lock_structure_mutation

from ..dto.approval_execution import ApprovalExecutionInput, ApprovalExecutionRetryInput
from ..dto.directory_review import SyncPageQuery
from ..feishu.approval_field_mapping import MAPPINGS
from ..models import (
    ApprovalEvidence,
    ApprovalExecutionCommand,
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
    ApprovalTargetMapping,
    FeishuPersonMapping,
    FeishuSyncConfig,
    IntegrationInboxEvent,
    approval_execution_types,
)
from .approval_display import EXECUTION_ERRORS

OPERATION = "integration.configure_hr_approvals"


def runtime_enabled():
    # The public API and the dedicated worker must report the same runnable gate.
    return bool(
        getattr(settings, "FEISHU_APPROVAL_EXECUTION_ENABLED", False)
        and settings.FEISHU_APPROVAL_PROCESSING_ENABLED
        and settings.FEISHU_APPROVAL_APP_PROFILE == "hr"
    )


def execution_configs():
    return FeishuSyncConfig.objects.filter(
        app_id=settings.FEISHU_HR_APP_ID,
        tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        tenant__status="ACTIVE",
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__parent__isnull=True,
        company__company__isnull=True,
    ).exclude(app_id="")


def execution_event_authorized(event):
    """Current persisted proof only; never accept an observed event or caller assertions."""
    now = timezone.now()
    if (
        not runtime_enabled()
        or event.transport != "API_CONFIRMED"
        or not event.execution_job_id
        or not event.approval_created_at
        or not event.execution_policy_version
    ):
        raise PermissionDenied
    job = ApprovalExecutionJob.objects.select_related("policy", "config__tenant", "config__company")
    job = job.filter(pk=event.execution_job_id).first()
    if job is None:
        raise PermissionDenied
    policy, config = job.policy, job.config
    mapping = next((m for m in MAPPINGS.values() if m.approval_code == event.approval_code), None)
    if (
        not policy.enabled
        or not policy.started_at
        or not policy.valid_until
        or policy.valid_until <= now
        or not policy.principal_id
        or policy.version != event.execution_policy_version
        or job.policy.config_id != job.config_id
        or event.config_id != job.config_id
        or job.confirmed_event_id != event.pk
        or job.state != "RUNNING"
        or not job.fence
        or not job.lease_until
        or job.lease_until <= now
        or event.external_event_id != str(job.fence)
        or job.instance_code != event.instance_code
        or job.approval_code != event.approval_code
        or job.source_created_at != event.approval_created_at
        or event.approval_created_at < policy.started_at
        or not execution_configs().filter(pk=config.pk, read_enabled=True).exists()
        or event.config_version != config.version
        or (event.app_id, event.tenant_id) != (config.app_id, config.tenant_id)
        or mapping is None
        or mapping.approval_type not in policy.enabled_types
        or mapping.approval_type == "PERSONAL_INFO_CHANGE"
        and (
            not policy.personal_info_started_at
            or event.approval_created_at < policy.personal_info_started_at
        )
    ):
        raise PermissionDenied
    # HR invokes this after evidence exists; bind that evidence to the same restricted actor.
    if (
        ApprovalEvidence.objects.filter(event=event)
        .exclude(
            authority__principal_id=policy.principal_id,
        )
        .exists()
    ):
        raise PermissionDenied
    return True


def verify_approval_execution_event(event_id):
    if type(event_id) is not int or event_id < 1:
        raise PermissionDenied
    event = IntegrationInboxEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise PermissionDenied
    execution_event_authorized(event)


def verify_approval_execution_retry(event_id, command_id):
    if type(command_id) is not int or command_id < 1:
        raise PermissionDenied
    event = IntegrationInboxEvent.objects.filter(pk=event_id).first()
    if event is None:
        raise PermissionDenied
    execution_event_authorized(event)
    job = event.execution_job
    command = (
        ApprovalExecutionCommand.objects.select_related("actor")
        .filter(
            pk=command_id,
            policy_id=job.policy_id,
            request_digest=_digest({"retry": job.instance_code}),
            result__job_id=job.pk,
            result__state="PENDING",
        )
        .first()
    )
    latest = (
        ApprovalExecutionCommand.objects.filter(
            policy_id=job.policy_id,
            result__job_id=job.pk,
            request_digest=_digest({"retry": job.instance_code}),
        )
        .order_by("-created_at", "-pk")
        .first()
    )
    if (
        command is None
        or latest is None
        or latest.pk != command.pk
        or event.details.get("execution_retry_command_id") != command.pk
        or command.created_at > event.verified_at
        or not _visible_jobs(command.actor).filter(pk=job.pk).exists()
    ):
        raise PermissionDenied
    return {"actor_id": command.actor_id, "created_at": command.created_at}


def _config(actor, config_id, *, lock=False):
    iam.require_sync_operation(actor, OPERATION)
    rows = execution_configs().select_related("company", "tenant")
    if lock:
        rows = rows.select_for_update(of=("self",))
    return get_object_or_404(rows, pk=config_id)


def _mapping_counts(config):
    return {
        kind: ApprovalTargetMapping.objects.filter(
            config=config,
            kind=kind,
            is_active=True,
            approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code,
            widget_id=MAPPINGS["POSITION_TRANSFER"].fields[field],
            **{f"{field}__company_id": config.company_id, f"{field}__status": "ACTIVE"},
        ).count()
        for kind, field in [("DEPARTMENT", "department"), ("POSITION", "position")]
    }


def _result(config, policy=None):
    counts = _mapping_counts(config)
    return dict(
        config_id=config.pk,
        config_version=config.version,
        company_name=config.company.organization_name,
        version=policy.version if policy else 0,
        enabled=bool(policy and policy.enabled),
        enabled_types=policy.enabled_types if policy else approval_execution_types(),
        started_at=policy.started_at if policy else None,
        personal_info_started_at=policy.personal_info_started_at if policy else None,
        valid_until=policy.valid_until if policy else None,
        runtime_enabled=runtime_enabled(),
        can_manage=True,
        last_scan_at=policy.last_scan_at if policy else None,
        last_scan_error=policy.last_scan_error if policy else "",
        department_mapping_count=counts["DEPARTMENT"],
        position_mapping_count=counts["POSITION"],
    )


def approval_execution_configurations(actor):
    iam.require_sync_operation(actor, OPERATION)
    policies = {p.config_id: p for p in ApprovalExecutionPolicy.objects.all()}
    return {
        "items": [
            _result(c, policies.get(c.pk))
            for c in execution_configs().select_related("company").order_by("pk")
        ]
    }


def _preflight(config, types, policy=None):
    counts = _mapping_counts(config)
    scope = FeishuPersonMapping.objects.filter(
        app_id=config.app_id,
        tenant_id=config.tenant_id,
        person__company_id=config.company_id,
        employee_no_snapshot=F("person__employee_no"),
    ).exclude(employee_no_snapshot="")
    checks = [
        ("runtime", "后台执行开关", runtime_enabled(), "需要在专用人事执行服务启用运行时开关"),
        (
            "credentials",
            "HR 应用凭据",
            bool(settings.FEISHU_HR_APP_ID and settings.FEISHU_HR_APP_SECRET),
            "使用独立 HR 应用的只读审批与通讯录凭据",
        ),
        ("read_enabled", "审批读取配置", config.read_enabled, "需要允许 HR 应用读取"),
        (
            "person_mappings",
            "HR 人员身份映射",
            scope.exists(),
            "至少有一条同公司、准确工号的 HR 身份映射",
        ),
    ]
    if "PERSONAL_INFO_CHANGE" in types:
        from modules.hr.services import bank_account_storage_ready

        checks.append(
            (
                "bank_account_storage",
                "银行卡资料加密与同卡归并",
                bank_account_storage_ready(),
                "需配置有效的银行卡加密密钥和匹配密钥后再启用",
            )
        )
    if "POSITION_TRANSFER" in types:
        checks.extend(
            [
                (
                    "department_mappings",
                    "调岗部门映射",
                    counts["DEPARTMENT"] > 0,
                    "请维护飞书调岗部门选项与系统部门的对应关系",
                ),
                (
                    "position_mappings",
                    "调岗职位映射",
                    counts["POSITION"] > 0,
                    "请维护飞书调岗职位选项与系统职位的对应关系",
                ),
            ]
        )
    operations = set(types) | (
        {"DEPARTMENT_TRANSFER", "WORK_LOCATION_CHANGE"} if "POSITION_TRANSFER" in types else set()
    )
    conflicting = IntegrationAuthorityGrant.objects.filter(
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operation__in=operations,
        is_active=True,
        valid_until__gt=timezone.now(),
    )
    if policy and policy.principal_id:
        conflicting = conflicting.exclude(principal_id=policy.principal_id)
    checks.append(
        (
            "authority",
            "受限执行授权",
            not conflicting.exists(),
            "同一范围只能有一个有效的人事执行主体",
        )
    )
    return {
        "can_enable": all(c[2] for c in checks),
        "checks": [
            dict(code=code, label=label, ok=ok, blocking=True, detail=detail)
            for code, label, ok, detail in checks
        ],
    }


def approval_execution_preflight(actor, config_id, *, enabled_types=None):
    config = _config(actor, config_id)
    policy = ApprovalExecutionPolicy.objects.filter(config=config).first()
    types = enabled_types or (policy.enabled_types if policy else approval_execution_types())
    if isinstance(types, str):
        types = types.split(",")
    if not types or len(types) != len(set(types)) or not set(types) <= MAPPINGS.keys():
        raise HttpError(422, "审批类型不合法")
    return _preflight(config, types, policy)


def _digest(data):
    return hashlib.sha256(
        json.dumps(
            data,
            sort_keys=True,
            cls=DjangoJSONEncoder,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


@transaction.atomic
def save_approval_execution_configuration(actor, config_id, payload):
    data = validated(ApprovalExecutionInput, payload)
    lock_structure_mutation()
    config = _config(actor, config_id, lock=True)
    policy = ApprovalExecutionPolicy.objects.select_for_update().filter(config=config).first()
    digest = _digest(data)
    if policy:
        replay = ApprovalExecutionCommand.objects.filter(
            policy=policy,
            actor=actor,
            idempotency_key=data["idempotency_key"],
        ).first()
        if replay:
            if replay.request_digest != digest:
                raise HttpError(409, "同一操作编号的内容已经变化")
            return replay.result
    if data["version"] != (policy.version if policy else 0):
        raise HttpError(409, "审批执行配置已更新，请重新读取")
    if data["enabled"] and not _preflight(config, data["enabled_types"], policy)["can_enable"]:
        raise HttpError(409, "人事审批执行预检未通过，请先处理检查项")
    now = timezone.now()
    expiry = data["valid_until"] or (policy.valid_until if policy else None)
    if data["enabled"] and expiry is None:
        expiry = now + timedelta(days=90)
    if expiry is not None and data["enabled"] and not now < expiry <= now + timedelta(days=366):
        raise HttpError(422, "授权有效期须晚于当前时间且不超过一年")
    before = {
        "enabled": bool(policy and policy.enabled),
        "version": policy.version if policy else 0,
    }
    added_types = set(data["enabled_types"]) - set(policy.enabled_types if policy else [])
    if policy is None:
        policy = ApprovalExecutionPolicy(config=config)
    else:
        policy.version += 1
    operations = set(data["enabled_types"])
    if "POSITION_TRANSFER" in operations:
        operations.update({"DEPARTMENT_TRANSFER", "WORK_LOCATION_CHANGE"})
    principal = iam.configure_hr_approval_authority(
        actor,
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operations=operations,
        valid_until=expiry,
        enabled=data["enabled"],
        principal_id=policy.principal_id,
    )
    policy.principal = principal
    policy.enabled, policy.enabled_types, policy.valid_until = (
        data["enabled"],
        data["enabled_types"],
        expiry,
    )
    if policy.enabled and policy.started_at is None:
        policy.started_at, policy.scan_cursor_at = now, now
    elif policy.started_at and added_types:
        # New types inherit the immutable activation boundary. Existing job IDs
        # deduplicate safe re-scans; keeping the newer cursor would miss this type.
        policy.scan_cursor_at = policy.started_at
    if (
        policy.enabled
        and "PERSONAL_INFO_CHANGE" in policy.enabled_types
        and not policy.personal_info_started_at
    ):
        policy.personal_info_started_at = now
    policy.scan_state, policy.scan_fence, policy.scan_lease_until = {}, None, None
    policy.save()
    result = _result(config, policy)
    ApprovalExecutionCommand.objects.create(
        policy=policy,
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_digest=digest,
        result=json.loads(json.dumps(result, cls=DjangoJSONEncoder)),
    )
    record_business_operation(
        actor=actor,
        action="hr_approval.policy_updated",
        object_type="hr_approval_policy",
        object_id=policy.pk,
        before=before,
        after={
            "config_id": config.pk,
            "enabled": policy.enabled,
            "version": policy.version,
            "enabled_types": policy.enabled_types,
            "started_at": policy.started_at,
            "valid_until": policy.valid_until,
            "principal_id": policy.principal_id,
        },
    )
    return result


def approval_execution_targets(actor, config_id, kind, *, q="", offset=0, limit=20):
    from .directory_mappings import _targets
    from .sync_access import sync_context

    config = _config(actor, config_id)
    page = validated(SyncPageQuery, dict(q=q, offset=offset, limit=limit))
    q, offset, limit = page["q"], page["offset"], page["limit"]
    if kind not in {"departments", "positions"}:
        raise HttpError(422, "目标类型无效")
    field = "organization_name" if kind == "departments" else "position_name"
    rows = _targets(sync_context(actor), config, kind).filter(status="ACTIVE")
    if q:
        rows = rows.filter(**{field + "__icontains": q})
    return {
        "total": rows.count(),
        "items": [
            {"id": r.pk, "name": getattr(r, field), "version": r.version}
            for r in rows.order_by("pk")[offset : offset + limit]
        ],
    }


def _visible_jobs(actor):
    from .approval_display import _scope, _visible

    iam.require_sync_operation(actor, OPERATION)
    _, full = _scope(actor)
    rows = ApprovalExecutionJob.objects.filter(config__in=execution_configs())
    if not full:
        visible = _visible(actor)
        # Correlate both company configuration and instance before pagination or retry.
        from django.db.models import Exists, OuterRef

        visible = visible.filter(
            config_id=OuterRef("config_id"), instance_code=OuterRef("instance_code")
        )
        rows = rows.filter(Exists(visible))
    return rows


def _retryable(job):
    policy, now = job.policy, timezone.now()
    return bool(
        runtime_enabled()
        and policy.enabled
        and policy.started_at
        and policy.valid_until
        and policy.valid_until > now
        and job.state in {"FAILED", "REVIEW_REQUIRED"}
        and (job.source_created_at is None or job.source_created_at >= policy.started_at)
        and (not job.lease_until or job.lease_until <= now)
    )


def _job_approval_type(approval_code: str) -> str:
    from ..feishu.approval_field_mapping import (
        DISPLAY_MAPPINGS,
        default_display_mappings,
    )

    for source in (MAPPINGS, DISPLAY_MAPPINGS, default_display_mappings()):
        matched = next(
            (m.approval_type for m in source.values() if m.approval_code == approval_code),
            None,
        )
        if matched in {
            "PROBATION_CONVERSION",
            "POSITION_TRANSFER",
            "RESIGNATION",
            "PERSONAL_INFO_CHANGE",
        }:
            return matched
    return "UNKNOWN"


def _bound_metadata_person(meta, config):
    """按 approval_display_access.bound_metadata 同口径校验映射不变量，杜绝过期或跨公司泄露。"""
    if meta is None or not meta.person_mapping_id:
        return None
    mapping = meta.person_mapping
    if not mapping.person_id:
        return None
    person = mapping.person
    if (
        mapping.version != meta.mapping_version
        or mapping.app_id != config.app_id
        or mapping.tenant_id != config.tenant_id
        or person.company_id != config.company_id
        or person.person_type != "INTERNAL"
        or mapping.employee_no_snapshot != person.employee_no
    ):
        return None
    return person


def approval_execution_jobs(actor, config_id, *, q="", offset=0, limit=20):
    from django.db.models import Exists, OuterRef, Q

    from ..models import ApprovalDisplayMetadata

    config = _config(actor, config_id)
    page = validated(SyncPageQuery, dict(q=q, offset=offset, limit=limit))
    q, offset, limit = page["q"], page["offset"], page["limit"]
    rows = _visible_jobs(actor).filter(config=config).select_related("policy")

    valid_meta_qs = ApprovalDisplayMetadata.objects.filter(
        config=config,
        config_version=config.version,
    ).filter(Q(status="READ") | Q(status="FAILED", read_at__isnull=False))
    bound_q = (
        Q(person_mapping__isnull=False)
        & Q(person_mapping__version=F("mapping_version"))
        & Q(person_mapping__app_id=config.app_id)
        & Q(person_mapping__tenant_id=config.tenant_id)
        & Q(person_mapping__person__company_id=config.company_id)
        & Q(person_mapping__person__person_type="INTERNAL")
        & Q(person_mapping__employee_no_snapshot=F("person_mapping__person__employee_no"))
    )

    if q:
        matched_meta = valid_meta_qs.filter(
            config_id=OuterRef("config_id"),
            instance_code=OuterRef("instance_code"),
        ).filter(
            Q(serial_number__icontains=q)
            | (
                Q(person_mapping__isnull=True)
                & (Q(subject_ref_name__icontains=q) | Q(subject_ref_employee_no__icontains=q))
            )
            | (
                bound_q
                & (
                    Q(person_mapping__person__name__icontains=q)
                    | Q(person_mapping__person__employee_no__icontains=q)
                )
            )
        )
        rows = rows.filter(Q(instance_code__icontains=q) | Exists(matched_meta))

    total = rows.count()
    page_jobs = list(rows.order_by("-updated_at", "-pk")[offset : offset + limit])
    codes = [job.instance_code for job in page_jobs]
    meta_by_code: dict[str, ApprovalDisplayMetadata] = {}
    if codes:
        for meta in (
            valid_meta_qs.select_related("person_mapping__person")
            .filter(instance_code__in=codes)
            .order_by("pk")
        ):
            meta_by_code[meta.instance_code] = meta

    items = []
    for job in page_jobs:
        meta = meta_by_code.get(job.instance_code)
        person = _bound_metadata_person(meta, config)
        if person is not None:
            raw_name = person.name
            raw_emp_no = person.employee_no
        elif meta is not None and not meta.person_mapping_id:
            raw_name = meta.subject_ref_name
            raw_emp_no = meta.subject_ref_employee_no
        else:
            raw_name = ""
            raw_emp_no = ""
        items.append(
            dict(
                job_id=job.pk,
                instance_code=job.instance_code,
                serial_number=(meta.serial_number or "").strip() or None
                if meta is not None
                else None,
                person_name=(raw_name or "").strip() or None,
                employee_no=(raw_emp_no or "").strip() or None,
                approval_type=_job_approval_type(job.approval_code),
                state=job.state,
                execution_error=(
                    EXECUTION_ERRORS.get(
                        job.error_code,
                        "核验未完成，请检查飞书读取权限、身份映射与执行授权后重新核验。",
                    )
                    if job.error_code
                    else None
                ),
                source_created_at=job.source_created_at,
                effective_at=job.effective_at,
                last_checked_at=job.last_checked_at,
                can_retry=_retryable(job),
            )
        )
    return {
        "total": total,
        "items": items,
    }


@transaction.atomic
def retry_approval_execution(actor, instance_code, payload):
    data = validated(ApprovalExecutionRetryInput, payload)
    lock_structure_mutation()
    iam.require_sync_operation(actor, OPERATION)
    candidates = list(
        _visible_jobs(actor)
        .filter(instance_code=instance_code)
        .values_list("policy_id", flat=True)[:2]
    )
    if len(candidates) > 1:
        raise HttpError(409, "审批实例对应多个执行范围，请联系管理员核实")
    policy = get_object_or_404(
        ApprovalExecutionPolicy.objects.select_for_update(), pk=candidates[0] if candidates else 0
    )
    job = get_object_or_404(
        ApprovalExecutionJob.objects.select_for_update(), policy=policy, instance_code=instance_code
    )
    digest = _digest({"retry": instance_code})
    key = data["idempotency_key"]
    replay = ApprovalExecutionCommand.objects.filter(
        policy=policy, actor=actor, idempotency_key=key
    ).first()
    if replay:
        if replay.request_digest != digest:
            raise HttpError(409, "同一操作编号的内容已经变化")
        return replay.result
    if not _retryable(job):
        raise HttpError(409, "当前审批不支持重新核验，请检查执行状态和启用范围")
    job.state, job.error_code, job.next_attempt_at = "PENDING", "", timezone.now()
    job.round_attempt_count = job.enqueue_attempts = 0
    job.save(
        update_fields=[
            "state",
            "error_code",
            "next_attempt_at",
            "round_attempt_count",
            "enqueue_attempts",
            "updated_at",
        ]
    )
    result = {"job_id": job.pk, "state": job.state}
    ApprovalExecutionCommand.objects.create(
        policy=policy, actor=actor, idempotency_key=key, request_digest=digest, result=result
    )
    record_business_operation(
        actor=actor,
        action="hr_approval.execution_retried",
        object_type="hr_approval_policy",
        object_id=policy.pk,
        after={"job_id": job.pk},
    )
    from .. import services

    transaction.on_commit(lambda: services.enqueue_approval_execution_job(job.pk), robust=True)
    return result
