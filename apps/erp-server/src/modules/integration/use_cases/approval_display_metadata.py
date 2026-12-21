"""Asynchronous safe metadata reads; independent of SDK ACK and execution evidence."""

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import CharField, Exists, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Cast, Concat
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_contact_client import FeishuApprovalContactClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS, MAPPINGS
from ..feishu.attendance_forms import attendance_codes
from ..feishu.oauth_client import FeishuError
from ..feishu.outing import OUTING_CODES
from ..models import (
    ApprovalDisplayMetadata,
    ApprovalTargetMapping,
    AttendanceApprovalRead,
    FeishuPersonMapping,
)
from .approval_display_access import current_event, display_events, display_metadata

UNMATCHED_REASONS: dict[str, str] = {
    "subject_missing": "审批表单未填写申请人/人员控件，暂无法匹配人员主库",
    "subject_ambiguous": "审批表单选择了多名人员，系统无法自动确定归属",
    "feishu_mapping_missing": (
        "未同步到该员工的飞书账号映射，请在飞书同步中心同步通讯录并完成身份关联"
    ),
    "person_not_internal": "该飞书账号映射到的员工属于外部人员库，不属于内部员工主库",
    "company_mismatch": (
        "该员工主库「所属公司」为空或与当前审批配置主体不一致，请在人员主库核对所属公司"
    ),
    "employee_no_mismatch": (
        "该员工的飞书映射工号与人员主库当前工号不一致，请核对工号并重新同步映射"
    ),
}

SAFE_ERRORS = frozenset(
    {
        "approval_detail_invalid",
        "approval_read_unavailable",
        "approval_read_rejected",
        "approval_read_not_configured",
        "approval_display_invalid",
        "approval_display_stale",
        "approval_subject_unmatched",
        "approval_subject_missing",
        "approval_subject_ambiguous",
    }
)


def _find_controls(controls, widget_id, *, container_widget_ids=()):
    found = [c for c in controls if isinstance(c, dict) and c.get("id") == widget_id]
    if found:
        return found

    def scan(node, depth=0):
        if depth > 12:
            return
        if isinstance(node, list):
            for item in node:
                scan(item, depth + 1)
        elif isinstance(node, dict):
            if node.get("id") == widget_id:
                found.append(node)
                return
            for child in node.values():
                if isinstance(child, (dict, list)):
                    scan(child, depth + 1)

    for control in controls:
        if not isinstance(control, dict):
            continue
        if control.get("id") in container_widget_ids or control.get("type") in {
            "mutableGroup",
            "workGroup",
        }:
            scan(control.get("value"))
    return found


def _contact_with_status(mapping, controls):
    """顶层优先；「加班人」或引用多维表格组内联系人递归查找，并标记是否存在多个控件冲突。"""
    top = [c for c in controls if isinstance(c, dict) and c.get("id") == mapping.subject_widget_id]
    if top:
        return (top[0], False) if len(top) == 1 else (None, True)
    found = _find_controls(
        controls,
        mapping.subject_widget_id,
        container_widget_ids=mapping.container_widget_ids if mapping.subject_nested else (),
    )
    if len(found) > 1:
        return None, True
    return (found[0], False) if len(found) == 1 else (None, False)


def _contact(mapping, controls):
    """顶层优先；「加班人」或引用多维表格组内联系人递归查找。"""
    return _contact_with_status(mapping, controls)[0]


def _single_user_id(users):
    if not isinstance(users, list) or len(users) != 1:
        return None
    user = users[0]
    if (
        not isinstance(user, str)
        or user.startswith("ou_")
        or re.fullmatch(r"\d{17,}", user)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", user)
    ):
        return None
    return user


def _extract_contact_label(control):
    """从联系人控件 value 中提取可读姓名（排除 open_id / union_id / 纯 ASCII 技术 ID）。"""
    if not isinstance(control, dict):
        return ""
    users = control.get("value")
    if not isinstance(users, list) or len(users) != 1:
        return ""
    raw = users[0]
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text or text.startswith(("ou_", "on_")) or re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", text):
        return ""
    return text[:128]


def _subject_with_reason(detail, mapping):
    if mapping.subject_policy == "SELF_APPLICANT":
        if detail.initiator_open_id:
            return detail.initiator_open_id, None, "", None
        return None, None, "subject_missing", None
    if mapping.subject_policy != "FORM_CONTACT":
        return None, None, "subject_missing", None
    control, multiple_widgets = _contact_with_status(mapping, detail.controls)
    if multiple_widgets:
        return None, None, "subject_ambiguous", None
    if control is None or control.get("type") != "contact":
        if mapping.subject_fallback:
            return (
                detail.initiator_open_id or None,
                None,
                "" if detail.initiator_open_id else "subject_missing",
                None,
            )
        return None, None, "subject_missing", None
    ids = control.get("open_ids")
    users = control.get("value", [])
    if (isinstance(ids, list) and len(ids) > 1) or (isinstance(users, list) and len(users) > 1):
        return None, None, "subject_ambiguous", control
    if not ids:
        has_user_values = isinstance(users, list) and any(
            isinstance(item, str) and item.strip() for item in users
        )
        if mapping.subject_fallback and not has_user_values:
            # 非必填的人员控件为空时按声明回退发起人；多选或仅填显示名缺 open_id 不回退发起人。
            return (
                detail.initiator_open_id or None,
                None,
                "" if detail.initiator_open_id else "subject_missing",
                control,
            )
        uid = _single_user_id(users)
        return None, uid, "" if uid else "subject_missing", control
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(users, list):
        return None, None, "subject_missing", control
    if not isinstance(ids[0], str) or not re.fullmatch(r"ou_[a-zA-Z0-9_-]{1,125}", ids[0]):
        return None, None, "subject_missing", control
    if mapping.subject_fallback:
        # 「加班人」这类多选联系人控件的 value 是显示名而非 user_id，归属只按 open_id 校验。
        return ids[0], None, "", control
    user = users[0] if users else None
    if user is not None and (
        not isinstance(user, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", user)
    ):
        return None, None, "subject_missing", control
    return ids[0], user, "", control


def _subject(detail, mapping):
    open_id, user_id, _, _ = _subject_with_reason(detail, mapping)
    return open_id, user_id


def _match_person_mapping(event, open_id, user_id, subject_reason):
    """严格校验 FeishuPersonMapping；匹配失败时返回精确未匹配原因码与候选映射（绝不放宽绑定）。"""
    if subject_reason:
        return None, subject_reason, None
    if not open_id:
        return None, "feishu_mapping_missing", None
    candidate = (
        FeishuPersonMapping.objects.select_related("person")
        .filter(
            app_id=event.app_id,
            tenant_id=event.tenant_id,
            open_id=open_id,
        )
        .first()
    )
    if candidate is None:
        return None, "feishu_mapping_missing", None
    if candidate.person.person_type != "INTERNAL":
        return None, "person_not_internal", candidate
    if candidate.person.company_id != event.config.company_id:
        return None, "company_mismatch", candidate
    if candidate.employee_no_snapshot != candidate.person.employee_no:
        return None, "employee_no_mismatch", candidate
    if user_id is not None and candidate.user_id != user_id:
        return None, "feishu_mapping_missing", candidate
    return candidate, "", candidate


def _read_subject_reference(
    event,
    detail,
    open_id,
    user_id,
    contact_control,
    contact_ref,
    candidate,
    *,
    contact_client=None,
    client=None,
):
    """仅展示用参考信息读取：优先复用已读联系人与本地候选映射，缺失时弱依赖飞书联系人接口。"""
    ref_name = (contact_ref.get("name") or "").strip() if isinstance(contact_ref, dict) else ""
    ref_employee_no = (
        (contact_ref.get("employee_no") or "").strip() if isinstance(contact_ref, dict) else ""
    )
    if candidate is not None:
        if not ref_name and candidate.person.name:
            ref_name = candidate.person.name.strip()
        if not ref_employee_no:
            ref_employee_no = (
                candidate.employee_no_snapshot or candidate.person.employee_no or ""
            ).strip()
    if (not ref_name or (candidate is None and not ref_employee_no)) and (
        contact_client is not None or (event.app_id and event.app_id != "local-approval-test")
    ):
        lookup_id, lookup_type = (
            (open_id, "open_id")
            if open_id
            else ((user_id, "user_id") if user_id else (detail.initiator_open_id, "open_id"))
        )
        if lookup_id:
            reader = contact_client
            if reader is None:
                transport = getattr(client, "transport", None) if client is not None else None
                if client is None or transport is not None:
                    reader = FeishuApprovalContactClient(transport=transport, app_id=event.app_id)
            if reader is not None:
                try:
                    fetched = reader.fetch_contact_reference(lookup_id, user_id_type=lookup_type)
                    if isinstance(fetched, dict):
                        if not ref_name and isinstance(fetched.get("name"), str):
                            ref_name = fetched["name"].strip()
                        if not ref_employee_no and isinstance(fetched.get("employee_no"), str):
                            ref_employee_no = fetched["employee_no"].strip()
                except (ApprovalReadError, FeishuError):
                    pass
    if not ref_name:
        ref_name = _extract_contact_label(contact_control)
    return ref_name[:128], ref_employee_no[:64]


def _effective(detail, mapping):
    key = {
        "RESIGNATION": "last_workday",
        "PROBATION_CONVERSION": "conversion_date",
        "POSITION_TRANSFER": "effective_date",
        "SALARY_ADJUSTMENT": "effective_date",
    }.get(mapping.approval_type)
    if key is None:
        return None
    controls = _find_controls(
        detail.controls,
        mapping.fields[key],
        container_widget_ids=mapping.container_widget_ids,
    )
    if not controls:
        return None
    value = controls[0].get("value")
    if controls[0].get("type") != "date" or not isinstance(value, str):
        raise ApprovalReadError("approval_display_invalid")
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            day = datetime.fromisoformat(value).date()
        elif re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})",
            value,
        ):
            day = datetime.fromisoformat(value).astimezone(ZoneInfo("Asia/Shanghai")).date()
        else:
            raise ApprovalReadError("approval_display_invalid")
        if mapping.approval_type == "RESIGNATION":
            day += timedelta(days=1)
        return datetime.combine(day, time.min, ZoneInfo("Asia/Shanghai"))
    except (ValueError, OverflowError):
        raise ApprovalReadError("approval_display_invalid") from None


def _target(event, detail, mapping, key, kind):
    if mapping.approval_type != "POSITION_TRANSFER":
        return None
    controls = [c for c in detail.controls if c.get("id") == mapping.fields[key]]
    if len(controls) != 1 or not isinstance(controls[0].get("value"), str):
        return None
    row = (
        ApprovalTargetMapping.objects.select_related("department", "position")
        .filter(
            config=event.config,
            approval_code=event.approval_code,
            widget_id=mapping.fields[key],
            external_value=controls[0]["value"],
            kind=kind,
            is_active=True,
        )
        .first()
    )
    target = getattr(row, key, None)
    return target if target and target.company_id == event.config.company_id else None


def _expected_subject(event, payload, receipt):
    mapping = next(m for m in DISPLAY_MAPPINGS.values() if m.approval_code == event.approval_code)
    open_id, user_id = _subject(payload.instance, mapping)
    return (
        open_id == receipt["open_id"]
        and (user_id is None or user_id == receipt["user_id"])
        and event.app_id == receipt["app_id"]
        and event.tenant_id == receipt["tenant_id"]
        and FeishuPersonMapping.objects.filter(
            pk=receipt["mapping_id"],
            version=receipt["mapping_version"],
            app_id=event.app_id,
            tenant_id=event.tenant_id,
            open_id=receipt["open_id"],
            user_id=receipt["user_id"],
            union_id=receipt["union_id"],
            employee_no_snapshot=receipt["employee_no"],
            person__employee_no=receipt["employee_no"],
            person__company_id=receipt["company_id"],
            person__person_type=receipt["person_type"],
        ).exists()
    )


@sensitive_variables()
def enrich_approval_display(
    event_id,
    *,
    client=None,
    contact_client=None,
    _payload=None,
    _expected_receipt=None,
    _force=False,
    _raise_on_error=False,
):
    with transaction.atomic():
        event = current_event(event_id, lock=True, include_outing=_expected_receipt is None)
        if event is None:
            return None
        if _expected_receipt is not None and not _expected_subject(
            event, _payload, _expected_receipt
        ):
            return None
        config_version = event.config.version
        projection, _ = ApprovalDisplayMetadata.objects.select_for_update().get_or_create(
            config=event.config,
            instance_code=event.instance_code,
            defaults={"config_version": config_version, "approval_code": event.approval_code},
        )
        if projection.approval_code != event.approval_code:
            return None
        if projection.lease_until and projection.lease_until > timezone.now():
            return None
        if projection.config_version != config_version or projection.source_event_id != event.pk:
            projection.config_version = config_version
            projection.status, projection.error_code, projection.attempt_count = "NOT_READ", "", 0
            projection.person_mapping = projection.mapping_version = None
            projection.subject_ref_name = projection.subject_ref_employee_no = ""
            projection.unmatched_reason_code = ""
            projection.serial_number = projection.effective_at = projection.read_at = None
            projection.target_department = projection.target_position = None
            projection.outing_fields = {}
        projection.source_event = event
        projection.source_event_version = event.event_version
        if projection.attempt_count >= 4 and _payload is None and not _force:
            return None
        if _payload is not None or _force:
            # A fresh verified link or explicit HR rematch owns a fresh bounded read budget.
            projection.attempt_count = 0
        lease = timezone.now() + timedelta(seconds=120)
        projection.lease_until = lease
        projection.save()
    try:
        payload = _payload or (
            client or FeishuApprovalClient(app_id=event.app_id)
        ).fetch_display_metadata(event.instance_code, event.approval_code)
        detail = payload.instance
        observed_status = "REVERTED" if detail.reverted else detail.status
        observed_occurred = (
            (detail.end_time or detail.start_time)
            if (detail.reverted or detail.status != "PENDING")
            else detail.start_time
        )
        if (
            (event.approval_status or "").upper() in {"REVERTED", "CANCELED", "DELETED"}
            and observed_status == "APPROVED"
            and (
                observed_occurred is None
                or int(observed_occurred.timestamp() * 1000) < (event.event_version or 0)
            )
        ):
            raise ApprovalReadError("approval_display_stale", retryable=True)
        outing = event.approval_code in OUTING_CODES
        mapping = next(
            (m for m in DISPLAY_MAPPINGS.values() if m.approval_code == event.approval_code), None
        )
        effective_at = None if outing else _effective(detail, mapping)
        form_fields = payload.form_fields or {}
        if outing and (
            detail.instance_code != event.instance_code
            or detail.approval_code not in OUTING_CODES
            or not form_fields
        ):
            raise ApprovalReadError("approval_display_invalid")
        if outing:
            open_id, user_id, subject_reason, contact_control = (
                detail.initiator_open_id or None,
                None,
                "" if detail.initiator_open_id else "subject_missing",
                None,
            )
        else:
            open_id, user_id, subject_reason, contact_control = _subject_with_reason(
                detail, mapping
            )
        contact_ref = None
        if not outing and not open_id and user_id:
            mapped_open = (
                FeishuPersonMapping.objects.filter(
                    app_id=event.app_id,
                    tenant_id=event.tenant_id,
                    user_id=user_id,
                    person__company_id=event.config.company_id,
                    person__person_type="INTERNAL",
                )
                .values_list("open_id", flat=True)
                .first()
            )
            if not mapped_open:
                # 兜底查任意同应用/租户映射的 open_id，以便精准区分公司不一致或外部人员原因。
                mapped_open = (
                    FeishuPersonMapping.objects.filter(
                        app_id=event.app_id,
                        tenant_id=event.tenant_id,
                        user_id=user_id,
                    )
                    .values_list("open_id", flat=True)
                    .first()
                )
            if mapped_open:
                open_id = mapped_open
            elif contact_client is not None or event.app_id:
                try:
                    reader = contact_client or FeishuApprovalContactClient(app_id=event.app_id)
                    fetched = reader.fetch_contact_reference(user_id, user_id_type="user_id")
                    contact_ref = fetched
                    resolved = fetched.get("open_id")
                    if isinstance(resolved, str) and re.fullmatch(
                        r"ou_[a-zA-Z0-9_-]{1,125}", resolved
                    ):
                        open_id = resolved
                except ApprovalReadError as exc:
                    if exc.retryable:
                        raise
                except FeishuError:
                    pass
        # 在事务外预判是否需要读取仅展示参考信息，避免持锁期间发生网络调用。
        pre_matched, _, pre_candidate = _match_person_mapping(
            event, open_id, user_id, subject_reason
        )
        ref_name, ref_employee_no = (
            ("", "")
            if pre_matched is not None
            else _read_subject_reference(
                event,
                detail,
                open_id,
                user_id,
                contact_control,
                contact_ref,
                pre_candidate,
                contact_client=contact_client,
                client=client,
            )
        )
        with transaction.atomic():
            current = current_event(event_id, lock=True, include_outing=_expected_receipt is None)
            projection = ApprovalDisplayMetadata.objects.select_for_update().get(pk=projection.pk)
            if current is None or current.config.version != config_version:
                if projection.lease_until == lease:
                    projection.lease_until = None
                    projection.save(update_fields=["lease_until", "updated_at"])
                return None
            if _expected_receipt is not None and not _expected_subject(
                current, payload, _expected_receipt
            ):
                projection.lease_until = None
                projection.save(update_fields=["lease_until", "updated_at"])
                return None
            if (
                projection.lease_until != lease
                or projection.config_version != config_version
                or projection.source_event_id != event.pk
            ):
                return None
            person_mapping, unmatched_reason, candidate = _match_person_mapping(
                event, open_id, user_id, subject_reason
            )
            projection.person_mapping = person_mapping
            projection.mapping_version = person_mapping.version if person_mapping else None
            if person_mapping is not None:
                projection.subject_ref_name = ""
                projection.subject_ref_employee_no = ""
                projection.unmatched_reason_code = ""
            else:
                final_ref_name = ref_name
                final_ref_emp = ref_employee_no
                if candidate is not None:
                    if not final_ref_name and candidate.person.name:
                        final_ref_name = candidate.person.name.strip()[:128]
                    if not final_ref_emp:
                        final_ref_emp = (
                            candidate.employee_no_snapshot or candidate.person.employee_no or ""
                        ).strip()[:64]
                projection.subject_ref_name = final_ref_name
                projection.subject_ref_employee_no = final_ref_emp
                projection.unmatched_reason_code = unmatched_reason
            projection.serial_number = payload.serial_number
            projection.effective_at = effective_at
            # 组控件审批（外出/请假/加班）的明细存在同一列；其他审批保持为空。
            projection.outing_fields = (
                {**form_fields, "feishu_status": "REVERTED" if detail.reverted else detail.status}
                if form_fields
                else {}
            )
            if not outing:
                projection.target_department = _target(
                    event, detail, mapping, "department", "DEPARTMENT"
                )
                projection.target_position = _target(event, detail, mapping, "position", "POSITION")
            projection.status, projection.error_code = "READ", ""
            if event.approval_code in attendance_codes() and person_mapping is None:
                if unmatched_reason == "subject_ambiguous":
                    projection.error_code = "approval_subject_ambiguous"
                elif unmatched_reason == "subject_missing":
                    projection.error_code = "approval_subject_missing"
                else:
                    projection.error_code = "approval_subject_unmatched"
            projection.read_at = timezone.now()
            projection.lease_until = None
            projection.save()
            return projection.pk
    except ApprovalReadError as exc:
        with transaction.atomic():
            projection = ApprovalDisplayMetadata.objects.select_for_update().get(pk=projection.pk)
            if projection.lease_until != lease:
                return None
            projection.status = "FAILED"
            projection.error_code = (
                exc.code if exc.code in SAFE_ERRORS else "approval_display_invalid"
            )
            projection.attempt_count += 1
            if not exc.retryable:
                projection.attempt_count = 4
            projection.lease_until = None
            projection.save(
                update_fields=["status", "error_code", "attempt_count", "lease_until", "updated_at"]
            )
        if (exc.retryable and projection.attempt_count < 4) or _raise_on_error:
            raise ApprovalReadError(projection.error_code, retryable=exc.retryable) from None
        return None


def queue_approval_display_reads(*, limit=50):
    """A bounded scheduler/command entry; never called by the receiver or user GET."""
    from ..tasks import enrich_approval_display_task

    latest = (
        display_events(include_outing=True)
        .order_by("config_id", "instance_code", "-event_version", "-pk")
        .distinct("config_id", "instance_code")
    )
    ids = (
        display_events(include_outing=True)
        .filter(pk__in=Subquery(latest.values("pk")))
        .order_by("created_at", "pk")
    )
    metadata = display_metadata().filter(
        config_id=OuterRef("config_id"),
        instance_code=OuterRef("instance_code"),
        source_event_id=OuterRef("pk"),
    )
    completed = (
        metadata.filter(status="READ")
        .filter(
            Q(person_mapping__version=F("mapping_version"))
            | Q(person_mapping__isnull=True, read_at__gte=timezone.now() - timedelta(minutes=5))
        )
        .filter(
            # Transfer options can be added or corrected without a config-version bump.
            # Refresh their independent display snapshot after five minutes even when
            # the exact employee/source binding remains current.
            ~Q(approval_code=MAPPINGS["POSITION_TRANSFER"].approval_code)
            | Q(read_at__gte=timezone.now() - timedelta(minutes=5))
        )
    )
    exhausted = metadata.filter(attempt_count__gte=4)
    # Attendance can fail before any display projection exists. Exclude only this
    # event and configuration version so a newer request receives a fresh budget.
    failed_reads = AttendanceApprovalRead.objects.filter(
        config_id=OuterRef("config_id"),
        config_version=OuterRef("config__version"),
        instance_code=OuterRef("instance_code"),
        approval_code=OuterRef("approval_code"),
        approval_code__in=attendance_codes(),
        request_key=Concat(Value("event:"), Cast(OuterRef("pk"), CharField())),
        state="failed",
    )
    ids = (
        ids.filter(~Exists(completed), ~Exists(exhausted), ~Exists(failed_reads))
        .annotate(display_read_at=Subquery(metadata.values("read_at")[:1]))
        # Successful periodic refreshes move behind older waiting work. Missing
        # current-source/config projections come first; receipt order only breaks ties.
        .order_by(F("display_read_at").asc(nulls_first=True), "created_at", "pk")
    )
    selected = list(ids.values_list("pk", "approval_code")[: max(1, min(limit, 100))])
    for pk, code in selected:
        if code in attendance_codes():
            from .attendance_approval_reads import request_attendance_event_read

            request_attendance_event_read(pk)
        else:
            transaction.on_commit(lambda pk=pk: enrich_approval_display_task.delay(pk))
    return len(selected)


def refresh_empty_approval_forms(*, limit=100):
    """Synchronously re-enrich READ projections whose extracted form fields are still empty."""
    rows = list(
        display_metadata()
        .filter(status="READ", outing_fields={}, source_event_id__isnull=False)
        .order_by("-updated_at", "-pk")[: max(1, min(limit, 500))]
    )
    updated = 0
    for projection in rows:
        try:
            if enrich_approval_display(projection.source_event_id) is not None:
                updated += 1
        except ApprovalReadError:
            continue
    return updated
