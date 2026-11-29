import hashlib
import json

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..models import FeishuPersonnelSourceSnapshot
from .personnel_source_preflight import read_personnel_record

SOURCE = "FEISHU_PERSONNEL_MASTER"

# These sets are based on the confirmed live personnel-master field names. A source
# field is never made visible merely because the caller can read the directory.
SENSITIVE_PROFILE_FIELDS = {
    "联系电话",
    "邮箱",
    "联系地址",
    "紧急联系人",
    "紧急联系人关系",
    "紧急联系人电话号码",
    "身份证号",
    "生日",
    "民族",
    "政治面貌",
    "籍贯",
    "曾用名",
    "港澳通行证",
    "台胞证",
    "护照号",
    "人员（证照）类别",
    "个人飞书帐号",
    "飞书账号",
}
BANK_FIELDS = {
    "中国银行卡号",
    "中国银行开户行信息",
    "中国银行卡正反面pdf文件",
    "浙商银行卡号",
    "浙商银行开户行信息",
    "浙商银行卡正反面pdf文件",
    "招商银行卡号",
    "招商银行开户行信息",
    "招商银行卡正反面pdf文件",
    "其他银行卡号",
    "其他银行开户行信息",
    "其他银行卡正反面pdf文件",
    "银行卡号（工商银行）",
    "开户行信息（工商银行）",
}
PAYROLL_FIELDS = {
    "社保购买开始日期",
    "社保购买停止日期",
    "是否购买公积金",
    "社保单位",
    "是否享受待岗补贴",
    "晨星计划结算岗位成本",
    "薪资",
    "能力补贴",
    "雇主责任险",
}
ATTACHMENT_FIELDS = {
    "中国银行卡正反面pdf文件",
    "浙商银行卡正反面pdf文件",
    "招商银行卡正反面pdf文件",
    "其他银行卡正反面pdf文件",
    "身份证正反面pdf文件",
    "学信网报告（在校生）/毕业证、学位证（毕业生）",
}


def _person(actor, person_id):
    from modules.hr.models import Person
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_people")
    return get_object_or_404(
        Person.objects.filter(scope.people_filter()),
        pk=person_id,
    )


def _object_permission(actor, code, person_id):
    from modules.hr.models import Person
    from modules.iam.services import business_object_scope

    try:
        scope = business_object_scope(actor, code)
        return Person.objects.filter(scope.people_filter(), pk=person_id).exists()
    except PermissionDenied:
        return False


def _all_permission(actor, code):
    from modules.iam.services import business_permission_scope

    try:
        return business_permission_scope(actor, code) == "all"
    except PermissionDenied:
        return False


def _value_visible(name, *, profile, bank, payroll, attachments):
    if name in BANK_FIELDS:
        return bank and (name not in ATTACHMENT_FIELDS or attachments)
    if name in PAYROLL_FIELDS:
        return payroll
    if name in ATTACHMENT_FIELDS:
        return attachments
    if name in SENSITIVE_PROFILE_FIELDS:
        return profile
    return True


def _json_safe(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _configured_field_count():
    config = settings.FEISHU_PERSONNEL_SOURCE
    fields = config.get("fields") if isinstance(config, dict) else None
    return len(fields) if isinstance(fields, dict) else 0


def _mapping_digest():
    config = settings.FEISHU_PERSONNEL_SOURCE
    fields = config.get("fields") if isinstance(config, dict) else None
    if not isinstance(fields, dict):
        return ""
    payload = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _projection(actor, person_id, row=None):
    row = (
        row
        or FeishuPersonnelSourceSnapshot.objects.filter(person_id=person_id, source=SOURCE).first()
    )
    profile = _object_permission(actor, "hr.view_person_sensitive_profile", person_id)
    attachments = _object_permission(actor, "hr.view_person_material_attachments", person_id)
    bank = _all_permission(actor, "annotation.view_bank_accounts")
    payroll = _all_permission(actor, "payroll.view_current_position_costs")
    configured = _configured_field_count()
    snapshot = row.snapshot if row and isinstance(row.snapshot, dict) else {}
    fields = settings.FEISHU_PERSONNEL_SOURCE.get("fields", {})
    names = list(fields) if isinstance(fields, dict) else list(snapshot)
    values = []
    for name in names:
        value = snapshot.get(name)
        visible = _value_visible(
            name,
            profile=profile,
            bank=bank,
            payroll=payroll,
            attachments=attachments,
        )
        values.append(
            {
                "name": name,
                "field_id": fields.get(name) if isinstance(fields, dict) else None,
                "value": value if visible else None,
                "redacted": bool(value is not None and not visible),
            }
        )
    if row is None:
        state = "NOT_READ" if configured else "UNCONFIGURED"
    elif row.state == FeishuPersonnelSourceSnapshot.State.AVAILABLE:
        state = "AVAILABLE"
    elif snapshot:
        state = "STALE"
    else:
        state = "FAILED"
    return {
        "state": state,
        "source": SOURCE,
        "source_record_id": row.source_record_id if row else None,
        "mapped_field_count": row.mapped_field_count if row else configured,
        "mapping_digest": row.mapping_digest if row else _mapping_digest() or None,
        "last_attempt_at": row.last_attempt_at if row else None,
        "last_success_at": row.last_success_at if row else None,
        "failure_reason": row.failure_reason if row and row.state == "FAILED" else None,
        "fields": values,
    }


@sensitive_variables()
def personnel_source_snapshot(actor, person_id):
    _person(actor, person_id)
    return _projection(actor, person_id)


@sensitive_variables()
def personnel_contract_source(person_id):
    """Private business input, bound to the current employee and verified mapping."""
    row = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(
            person_id=person_id,
            source=SOURCE,
            state="AVAILABLE",
            last_success_at__isnull=False,
        )
        .first()
    )
    if (
        row is None
        or not row.source_record_id
        or row.employee_no_snapshot != row.person.employee_no
        or not row.mapping_digest
        or row.mapping_digest != _mapping_digest()
    ):
        return None
    return {
        "fields": row.snapshot,
        "source_record_id": row.source_record_id,
        "mapping_digest": row.mapping_digest,
        "read_at": row.last_success_at.isoformat(),
    }


@sensitive_variables()
def refresh_personnel_source(actor, person_id, *, transport=None):
    person = _person(actor, person_id)
    attempted_at = timezone.now()
    if not person.employee_no:
        reason = "personnel_employee_no_missing"
        result = None
    else:
        try:
            result = read_personnel_record(person.employee_no, transport=transport)
            reason = ""
        except ValueError as exc:
            result = None
            reason = str(exc)[:128] or "personnel_source_unavailable"
    with transaction.atomic():
        row, _ = FeishuPersonnelSourceSnapshot.objects.select_for_update().get_or_create(
            person=person,
            source=SOURCE,
            defaults={
                "employee_no_snapshot": person.employee_no or "UNKNOWN",
                "last_attempt_at": attempted_at,
            },
        )
        row.employee_no_snapshot = person.employee_no or row.employee_no_snapshot
        row.last_attempt_at = attempted_at
        if result is not None:
            row.source_record_id = result["source_record_id"]
            row.snapshot = _json_safe(result["fields"])
            row.mapped_field_count = result["mapped_fields"]
            row.mapping_digest = _mapping_digest()
            row.state = FeishuPersonnelSourceSnapshot.State.AVAILABLE
            row.last_success_at = attempted_at
            row.failure_reason = ""
        else:
            row.state = FeishuPersonnelSourceSnapshot.State.FAILED
            row.failure_reason = reason
        row.save(
            update_fields=[
                "employee_no_snapshot",
                "source_record_id",
                "snapshot",
                "mapped_field_count",
                "mapping_digest",
                "state",
                "last_attempt_at",
                "last_success_at",
                "failure_reason",
                "updated_at",
            ]
        )
        from modules.audit.services import record_business_operation

        record_business_operation(
            actor=actor,
            action="feishu_personnel_source.refreshed",
            object_type="feishu_personnel_source",
            object_id=row.pk,
            after={
                "state": row.state,
                "mapped_field_count": row.mapped_field_count,
                "mapping_digest": row.mapping_digest,
                "source_record_id": row.source_record_id,
                "last_attempt_at": row.last_attempt_at,
                "last_success_at": row.last_success_at,
                "failure_reason": row.failure_reason,
            },
        )
    return _projection(actor, person_id, row)
