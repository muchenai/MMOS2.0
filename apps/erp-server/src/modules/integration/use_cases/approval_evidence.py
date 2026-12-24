"""当前实例、明确员工字段和通讯录三方核对；网络读取不持数据库锁。"""

import hashlib
import json
import re
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.models import IntegrationAuthorityGrant

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_contact_client import FeishuApprovalContactClient
from ..feishu.approval_field_mapping import MAPPINGS
from ..feishu.approval_subject import ApprovalSubjectError, resolve_approval_subject
from ..models import ApprovalEvidence, ApprovalTargetMapping, FeishuPersonMapping


def verify_active_execution_authority(config, policy, approval_code):
    """复核当前审批执行授权是否仍有效（用于等待生效态原地去重轮询，不要求旧事件匹配新 fence）。"""
    from modules.iam.services import require_integration_operation

    if (
        not settings.FEISHU_APPROVAL_PROCESSING_ENABLED
        or config is None
        or config.tenant.status != "ACTIVE"
    ):
        raise PermissionDenied
    mapping = next((m for m in MAPPINGS.values() if m.approval_code == approval_code), None)
    if mapping is None:
        raise ApprovalSubjectError("approval_mapping_required")
    grants = list(
        IntegrationAuthorityGrant.objects.filter(
            app_id=config.app_id,
            tenant_key=config.tenant.tenant_key,
            company_id=config.company_id,
            operation=mapping.approval_type,
            principal_id=policy.principal_id,
            is_active=True,
            valid_until__gt=timezone.now(),
        )[:2]
    )
    if len(grants) != 1:
        raise PermissionDenied
    grant = grants[0]
    require_integration_operation(
        principal_user_id=grant.principal_id,
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operation=mapping.approval_type,
        expected_version=grant.version,
    )
    return grant


def authority_for(event):
    from modules.iam.services import require_integration_operation

    config = event.config
    api_confirmed = event.transport == "API_CONFIRMED"
    if api_confirmed:
        from .approval_execution_policy import execution_event_authorized

        execution_event_authorized(event)
    if (
        not settings.FEISHU_APPROVAL_PROCESSING_ENABLED
        or event.status == "OBSERVED"
        or event.transport == "SDK_WEBSOCKET"
        or config is None
        or event.approval_code == MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code
        and not api_confirmed
        or not api_confirmed
        and not config.approval_enabled
        or not api_confirmed
        and config.authority_mode != "ERP"
        or config.version != event.config_version
        or config.tenant_id != event.tenant_id
        or config.app_id != event.app_id
        or config.tenant.status != "ACTIVE"
    ):
        raise PermissionDenied
    mapping = next((m for m in MAPPINGS.values() if m.approval_code == event.approval_code), None)
    if mapping is None:
        raise ApprovalSubjectError("approval_mapping_required")
    query = IntegrationAuthorityGrant.objects.filter(
        app_id=event.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operation=mapping.approval_type,
        is_active=True,
        valid_until__gt=timezone.now(),
    )
    if api_confirmed:
        query = query.filter(principal_id=event.execution_job.policy.principal_id)
    grants = list(query[:2])
    if len(grants) != 1:
        raise PermissionDenied
    grant = grants[0]
    require_integration_operation(
        principal_user_id=grant.principal_id,
        app_id=event.app_id,
        tenant_key=config.tenant.tenant_key,
        company_id=config.company_id,
        operation=mapping.approval_type,
        expected_version=grant.version,
    )
    return grant


def read_approval(event):
    detail = FeishuApprovalClient(app_id=event.app_id).fetch_instance(
        event.instance_code, event.approval_code
    )
    if event.transport == "API_CONFIRMED":
        # The second read is an independent execution boundary, including the cutoff.
        from .approval_execution_policy import execution_event_authorized

        execution_event_authorized(event)
        if detail.approval_code == MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code:
            approved_at = detail.end_time.isoformat() if detail.end_time else None
            remote_status = "REVERTED" if detail.reverted else detail.status
            if (
                remote_status != event.approval_status
                or approved_at != event.details.get("personal_info_approved_at")
                or detail.actionable
                and (detail.end_time is None or detail.end_time > timezone.now())
            ):
                raise ApprovalReadError("personal_info_approval_not_current", retryable=True)
        if (
            detail.start_time is None
            or detail.start_time != event.approval_created_at
            or detail.start_time < event.execution_job.policy.started_at
            or detail.start_time > timezone.now()
        ):
            raise ApprovalReadError("approval_creation_time_invalid")
    if detail.actionable and event.approval_status in {
        "REVERTED",
        "CANCELED",
        "DELETED",
        "REJECTED",
    }:
        raise ApprovalReadError("approval_detail_not_current", retryable=True)
    if not detail.actionable:
        return detail, None, None
    contact_client = FeishuApprovalContactClient(app_id=event.app_id)
    resolved_contacts = {}

    def _resolve_user_id(user_id: str) -> str:
        fetched = contact_client.fetch_contact(user_id, user_id_type="user_id")
        resolved_contacts[user_id] = fetched
        return fetched["open_id"]

    subject = resolve_approval_subject(detail, resolve_user_id=_resolve_user_id)
    contact = resolved_contacts.get(subject.user_id) or contact_client.fetch_contact(
        subject.open_id, user_id_type="open_id"
    )
    return detail, subject, contact


def effective_time(detail):
    from modules.hr.services import resignation_effective_at

    mapping = next(m for m in MAPPINGS.values() if m.approval_code == detail.approval_code)
    name = {
        "RESIGNATION": "last_workday",
        "PROBATION_CONVERSION": "conversion_date",
        "POSITION_TRANSFER": "effective_date",
    }.get(mapping.approval_type)
    if name is None:
        raise ApprovalSubjectError("approval_mapping_required")
    is_location_change = False
    if mapping.approval_type == "POSITION_TRANSFER":
        kinds = [
            item for item in detail.controls if item.get("id") == mapping.fields["application_type"]
        ]
        kind = (
            kinds[0].get("value") if len(kinds) == 1 and kinds[0].get("type") == "radioV2" else None
        )
        is_location_change = kind in ("实习生工作地点变更", "更换职场地点")
        if is_location_change:
            # 实习生分支填写普通变更生效日，职场地点分支另有专用日期。
            if kind == "更换职场地点":
                name = "work_location_effective_date"
            targets = [
                item
                for item in detail.controls
                if item.get("id") == mapping.fields["work_location"]
            ]
            if (
                len(targets) != 1
                or targets[0].get("type") != "radioV2"
                or not isinstance(targets[0].get("value"), str)
                or not targets[0]["value"].strip()
                or len(targets[0]["value"]) > 256
            ):
                raise ApprovalSubjectError("approval_work_location_target_invalid")
    controls = [c for c in detail.controls if c.get("id") == mapping.fields[name]]
    if len(controls) != 1 or controls[0].get("type") != "date":
        raise ApprovalSubjectError("approval_date_invalid")
    value = controls[0].get("value")
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", value
    ):
        raise ApprovalSubjectError("approval_date_invalid")
    try:
        date = datetime.fromisoformat(value).astimezone(ZoneInfo("Asia/Shanghai")).date()
        result = (
            resignation_effective_at(date)
            if mapping.approval_type == "RESIGNATION"
            else datetime.combine(date, time.min, ZoneInfo("Asia/Shanghai"))
        )
    except (ValueError, OverflowError, HttpError):
        raise ApprovalSubjectError("approval_date_invalid") from None
    return "WORK_LOCATION_CHANGE" if is_location_change else mapping.approval_type, result


def _location_authority(event, grant):
    from modules.iam.services import require_integration_operation

    location_grant = IntegrationAuthorityGrant.objects.filter(
        principal_id=grant.principal_id,
        app_id=event.app_id,
        tenant_key=event.config.tenant.tenant_key,
        company_id=event.config.company_id,
        operation="WORK_LOCATION_CHANGE",
        is_active=True,
        valid_until__gt=timezone.now(),
    ).first()
    if location_grant is None:
        raise ApprovalSubjectError("approval_work_location_authority_required")
    require_integration_operation(
        principal_user_id=grant.principal_id,
        app_id=event.app_id,
        tenant_key=event.config.tenant.tenant_key,
        company_id=event.config.company_id,
        operation="WORK_LOCATION_CHANGE",
        expected_version=location_grant.version,
    )
    return location_grant


def _location_target(event, detail):
    widget_id = MAPPINGS["POSITION_TRANSFER"].fields["work_location"]
    value = next(c["value"] for c in detail.controls if c["id"] == widget_id)
    target = ApprovalTargetMapping.objects.filter(
        config_id=event.config_id,
        approval_code=event.approval_code,
        widget_id=widget_id,
        kind="WORK_LOCATION",
        external_value=value,
        is_active=True,
    ).first()
    if target is None:
        raise ApprovalSubjectError("approval_work_location_mapping_required")
    return target


def record_evidence(event, grant, detail, subject, contact, *, personal_digest=None):
    """调用方已持结构锁及事件锁；证据只经当前读取生成，不接客户端人员主键。"""
    current = authority_for(event)
    if current.pk != grant.pk or current.version != grant.version:
        raise PermissionDenied
    mapping = (
        FeishuPersonMapping.objects.select_related("person")
        .filter(
            app_id=event.app_id,
            tenant_id=event.tenant_id,
            open_id=subject.open_id,
        )
        .first()
    )
    if (
        not mapping
        or mapping.person.company_id != event.config.company_id
        or mapping.person.person_type != "INTERNAL"
        or not mapping.person.employee_no
        or contact.get("open_id") != subject.open_id
        or mapping.employee_no_snapshot != mapping.person.employee_no
        or contact.get("employee_no") != mapping.person.employee_no
        or subject.user_id is not None
        and contact.get("user_id") != subject.user_id
        or mapping.user_id is not None
        and contact.get("user_id") != mapping.user_id
        or mapping.union_id is not None
        and contact.get("union_id") != mapping.union_id
    ):
        raise ApprovalSubjectError("approval_identity_conflict")
    if personal_digest is not None:
        if (
            detail.approval_code != MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code
            or detail.end_time is None
            or subject.source != "SELF_APPLICANT"
        ):
            raise ApprovalSubjectError("personal_info_evidence_invalid")
        kind, effective_at = "PERSONAL_INFO_CHANGE", detail.end_time
    else:
        kind, effective_at = effective_time(detail)
    targets = {}
    if kind == "POSITION_TRANSFER":
        from .approval_transfer import transfer_targets

        targets = transfer_targets(event, grant, mapping.person, detail)
    elif kind == "WORK_LOCATION_CHANGE":
        target = _location_target(event, detail)
        grant = _location_authority(event, grant)
        targets = dict(work_location_mapping=target, work_location_mapping_version=target.version)
    digest = hashlib.sha256(
        json.dumps(
            dict(
                app_id=event.app_id,
                tenant_id=event.tenant_id,
                instance=event.instance_code,
                approval=event.approval_code,
                person_id=mapping.person_id,
                employee_no=mapping.employee_no_snapshot,
                open_id=subject.open_id,
                source=subject.source,
                kind=kind,
                effective_at=effective_at.isoformat(),
                department_id=targets["department_mapping"].department_id
                if kind == "POSITION_TRANSFER"
                else None,
                position_id=targets["position_mapping"].position_id
                if kind == "POSITION_TRANSFER"
                else None,
                # Keep historical digests unchanged for the existing approval types.
                **(
                    {"work_location_id": target.work_location_id}
                    if kind == "WORK_LOCATION_CHANGE"
                    else {}
                ),
            ),
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return ApprovalEvidence.objects.create(
        event=event,
        person_mapping=mapping,
        mapping_version=mapping.version,
        authority=grant,
        authority_version=grant.version,
        person=mapping.person,
        assignment_version=mapping.person.assignment_version,
        change_type=kind,
        subject_source=subject.source,
        effective_at=effective_at,
        detail_digest=personal_digest or digest,
        **targets,
    )


def record_revocation_evidence(event, grant, detail):
    previous = (
        ApprovalEvidence.objects.filter(
            event__config_id=event.config_id,
            event__instance_code=event.instance_code,
            event__approval_code=event.approval_code,
            approval_status="APPROVED",
            reverted=False,
        )
        .order_by("-pk")
        .first()
    )
    if previous is None:
        return None
    if previous.change_type == "WORK_LOCATION_CHANGE":
        grant = _location_authority(event, grant)
    return ApprovalEvidence.objects.create(
        event=event,
        person_mapping=previous.person_mapping,
        mapping_version=previous.mapping_version,
        authority=grant,
        authority_version=grant.version,
        person_id=previous.person_id,
        assignment_version=previous.assignment_version,
        change_type=previous.change_type,
        subject_source=previous.subject_source,
        effective_at=previous.effective_at,
        detail_digest=previous.detail_digest,
        approval_status=detail.status,
        reverted=detail.reverted,
        department_mapping=previous.department_mapping,
        department_mapping_version=previous.department_mapping_version,
        position_mapping=previous.position_mapping,
        position_mapping_version=previous.position_mapping_version,
        department_authority=previous.department_authority,
        department_authority_version=previous.department_authority_version,
        work_location_mapping=previous.work_location_mapping,
        work_location_mapping_version=previous.work_location_mapping_version,
    )
