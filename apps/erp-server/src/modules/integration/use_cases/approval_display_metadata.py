"""Asynchronous safe metadata reads; independent of SDK ACK and execution evidence."""

import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, Subquery
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_contact_client import FeishuApprovalContactClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS, MAPPINGS
from ..feishu.outing import OUTING_CODES
from ..models import ApprovalDisplayMetadata, ApprovalTargetMapping, FeishuPersonMapping
from .approval_display_access import current_event, display_events, display_metadata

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
        if control.get("id") in container_widget_ids or control.get("type") == "mutableGroup":
            scan(control.get("value"))
    return found


def _contact(mapping, controls):
    """顶层优先；「加班人」或引用多维表格组内联系人递归查找。"""
    top = [c for c in controls if isinstance(c, dict) and c.get("id") == mapping.subject_widget_id]
    if top:
        return top[0] if len(top) == 1 else None
    found = _find_controls(
        controls,
        mapping.subject_widget_id,
        container_widget_ids=mapping.container_widget_ids if mapping.subject_nested else (),
    )
    return found[0] if len(found) == 1 else None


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


def _subject(detail, mapping):
    if mapping.subject_policy == "SELF_APPLICANT":
        return detail.initiator_open_id, None
    if mapping.subject_policy != "FORM_CONTACT":
        return None, None
    control = _contact(mapping, detail.controls)
    if control is not None and control.get("type") != "contact":
        return None, None
    ids = control.get("open_ids") if control is not None else None
    users = control.get("value", []) if control is not None else []
    if not ids:
        if mapping.subject_fallback:
            # 非必填的人员控件为空时按声明回退发起人；多选仍保留未关联状态。
            return detail.initiator_open_id, None
        return None, _single_user_id(users)
    if not isinstance(ids, list) or len(ids) != 1 or not isinstance(users, list) or len(users) > 1:
        return None, None
    if not isinstance(ids[0], str) or not re.fullmatch(r"ou_[a-zA-Z0-9_-]{1,125}", ids[0]):
        return None, None
    if mapping.subject_fallback:
        # 「加班人」这类多选联系人控件的 value 是显示名而非 user_id，归属只按 open_id 校验。
        return ids[0], None
    user = users[0] if users else None
    if user is not None and (
        not isinstance(user, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", user)
    ):
        return None, None
    return ids[0], user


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
            person__name=receipt["name"],
            person__company_id=receipt["company_id"],
            person__person_type=receipt["person_type"],
        ).exists()
    )


@sensitive_variables()
def enrich_approval_display(event_id, *, client=None, _payload=None, _expected_receipt=None):
    with transaction.atomic():
        event = current_event(event_id, lock=True, include_outing=_payload is None)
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
            projection.serial_number = projection.effective_at = projection.read_at = None
            projection.target_department = projection.target_position = None
            projection.outing_fields = {}
        projection.source_event = event
        projection.source_event_version = event.event_version
        if projection.attempt_count >= 4 and _payload is None:
            return None
        if _payload is not None:
            # A fresh verified link owns a separate bounded read budget. Its
            # already fetched subject can repair an exhausted older projection.
            projection.attempt_count = 0
        lease = timezone.now() + timedelta(seconds=120)
        projection.lease_until = lease
        projection.save()
    try:
        payload = _payload or (
            client or FeishuApprovalClient(app_id=event.app_id)
        ).fetch_display_metadata(event.instance_code, event.approval_code)
        detail = payload.instance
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
        open_id, user_id = (
            (detail.initiator_open_id, None) if outing else _subject(detail, mapping)
        )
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
            if mapped_open:
                open_id = mapped_open
            elif event.app_id:
                try:
                    fetched = FeishuApprovalContactClient(app_id=event.app_id).fetch_contact(
                        user_id, user_id_type="user_id"
                    )
                    resolved = fetched.get("open_id")
                    if isinstance(resolved, str) and re.fullmatch(
                        r"ou_[a-zA-Z0-9_-]{1,125}", resolved
                    ):
                        open_id = resolved
                except ApprovalReadError as exc:
                    if exc.retryable:
                        raise
        with transaction.atomic():
            current = current_event(event_id, lock=True, include_outing=_payload is None)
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
            person_mapping = (
                FeishuPersonMapping.objects.select_related("person")
                .filter(
                    app_id=event.app_id,
                    tenant_id=event.tenant_id,
                    open_id=open_id,
                    person__company_id=event.config.company_id,
                    person__person_type="INTERNAL",
                )
                .first()
                if open_id
                else None
            )
            if person_mapping and (
                person_mapping.employee_no_snapshot != person_mapping.person.employee_no
                or user_id is not None
                and person_mapping.user_id != user_id
            ):
                person_mapping = None
            projection.person_mapping = person_mapping
            projection.mapping_version = person_mapping.version if person_mapping else None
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
            from ..feishu.attendance_forms import attendance_codes

            if event.approval_code in attendance_codes() and person_mapping is None:
                projection.error_code = (
                    "approval_subject_unmatched" if open_id else "approval_subject_missing"
                )
                contact = (
                    _contact(mapping, detail.controls)
                    if mapping.subject_policy == "FORM_CONTACT"
                    else None
                )
                if contact and len(contact.get("open_ids") or []) > 1:
                    projection.error_code = "approval_subject_ambiguous"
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
        if exc.retryable and projection.attempt_count < 4:
            raise ApprovalReadError(projection.error_code, retryable=True) from None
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
    ids = (
        ids.filter(~Exists(completed), ~Exists(exhausted))
        .annotate(display_read_at=Subquery(metadata.values("read_at")[:1]))
        # Successful periodic refreshes move behind older waiting work. Missing
        # current-source/config projections come first; receipt order only breaks ties.
        .order_by(F("display_read_at").asc(nulls_first=True), "created_at", "pk")
    )
    selected = list(ids.values_list("pk", flat=True)[: max(1, min(limit, 100))])
    for pk in selected:
        from ..feishu.attendance_forms import attendance_codes
        from ..models import IntegrationInboxEvent

        code = (
            IntegrationInboxEvent.objects.filter(pk=pk)
            .values_list("approval_code", flat=True)
            .first()
        )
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
