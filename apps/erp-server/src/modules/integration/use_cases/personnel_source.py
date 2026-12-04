import hashlib
import json
import re
from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..feishu.contract_client import BitableViewReader, ContractClientError
from ..models import FeishuPersonnelSourceSnapshot
from .personal_information import BANK_FIELD
from .personnel_attachment_archive import (
    APPROVAL_PREFIX,
    account_fingerprint,
    archive_rows,
    attachment_view,
    read_archived_bytes,
    reserve_attachment,
)
from .personnel_source_preflight import (
    _source,
    _valid_id,
    read_all_personnel_records,
    read_personnel_record,
)

SOURCE = "FEISHU_PERSONNEL_MASTER"

# These sets are based on the confirmed live personnel-master field names. A source
# field is never made visible merely because the caller can read the directory.
SENSITIVE_PROFILE_FIELDS = {
    "联系电话",
    "邮箱",
    "身份证号",
    "生日",
    "民族",
    "政治面貌",
    "籍贯",
    "曾用名",
    "港澳通行证",
    "台胞证",
    "护照号",
    "首次入境时间",
    "预计离境时间",
    "人员（证照）类别",
    "身份证正反面pdf文件",
    "个人飞书帐号",
    "飞书账号",
    "工作号",
}
CONTACT_PROFILE_FIELDS = {
    "联系地址",
    "紧急联系人",
    "紧急联系人关系",
    "紧急联系人电话号码",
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
BANK_ATTACHMENT_NUMBER_FIELDS = {
    "中国银行卡正反面pdf文件": "中国银行卡号",
    "浙商银行卡正反面pdf文件": "浙商银行卡号",
    "招商银行卡正反面pdf文件": "招商银行卡号",
    "其他银行卡正反面pdf文件": "其他银行卡号",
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
    "简历汇总",
}
MASKED_NUMBER_FIELDS = {
    "身份证号",
    "港澳通行证",
    "台胞证",
    "护照号",
    "中国银行卡号",
    "浙商银行卡号",
    "招商银行卡号",
    "其他银行卡号",
    "银行卡号（工商银行）",
    "工商银行卡号",
}


def _canonical_field_name(name):
    return re.sub(r"[\s()（）]+", "", str(name))


_CANONICAL_SENSITIVE_PROFILE_FIELDS = {_canonical_field_name(n) for n in SENSITIVE_PROFILE_FIELDS}
_CANONICAL_CONTACT_PROFILE_FIELDS = {_canonical_field_name(n) for n in CONTACT_PROFILE_FIELDS}
_CANONICAL_BANK_FIELDS = {_canonical_field_name(n) for n in BANK_FIELDS}
_CANONICAL_PAYROLL_FIELDS = {_canonical_field_name(n) for n in PAYROLL_FIELDS}
_CANONICAL_ATTACHMENT_FIELDS = {_canonical_field_name(n) for n in ATTACHMENT_FIELDS}
_CANONICAL_MASKED_NUMBER_FIELDS = {_canonical_field_name(n) for n in MASKED_NUMBER_FIELDS}


def _extract_plain_text(value):
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return str(value).strip()
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "".join(_extract_plain_text(item) for item in value).strip()
    if isinstance(value, dict):
        if "value" in value:
            return _extract_plain_text(value.get("value"))
        if "text" in value:
            return _extract_plain_text(value.get("text"))
    return ""


def _mask_number_value(value):
    text = _extract_plain_text(value)
    if not text:
        return None
    if len(text) <= 4:
        return "*" * len(text)
    return "*" * (len(text) - 4) + text[-4:]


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
    canonical = _canonical_field_name(name)
    if canonical in _CANONICAL_BANK_FIELDS:
        return bank and (canonical not in _CANONICAL_ATTACHMENT_FIELDS or attachments)
    if canonical in _CANONICAL_PAYROLL_FIELDS:
        return payroll
    if canonical in _CANONICAL_CONTACT_PROFILE_FIELDS:
        return profile or attachments
    if canonical in _CANONICAL_ATTACHMENT_FIELDS:
        return attachments and (canonical not in _CANONICAL_SENSITIVE_PROFILE_FIELDS or profile)
    if canonical in _CANONICAL_SENSITIVE_PROFILE_FIELDS:
        return profile
    return True


def _json_safe(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _configured_field_count():
    config = settings.FEISHU_PERSONNEL_SOURCE
    fields = config.get("fields") if isinstance(config, dict) else None
    return len(fields) if isinstance(fields, dict) else 0


def _mapping_digest(*, bound=True):
    config = settings.FEISHU_PERSONNEL_SOURCE
    fields = config.get("fields") if isinstance(config, dict) else None
    if not isinstance(fields, dict):
        return ""
    source = {key: config.get(key) for key in ("tenant_key", "base_id", "table_id", "view_id")}
    payload = json.dumps(
        {**source, "fields": fields} if bound else fields,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _personnel_attachments(value):
    if not isinstance(value, list):
        return {}
    result = {}
    for item in value:
        if not isinstance(item, dict):
            continue
        token = item.get("file_token")
        if not _valid_id(token):
            continue
        raw_name = item.get("name")
        name = (
            PurePosixPath(raw_name.replace("\\", "/")).name[:255]
            if isinstance(raw_name, str)
            else ""
        )
        name = " ".join(name.splitlines())
        digest = hashlib.sha256(token.encode()).hexdigest()
        result[digest] = (name or "飞书档案附件", token)
    return result


def _attachment_links(person_id, field_id, value):
    prefix = f"/api/v1/hr/people/{person_id}/feishu-source/attachments/{field_id}/"
    return [
        {"name": name, "download_url": prefix + key}
        for key, (name, _) in _personnel_attachments(value).items()
    ]


def _master_archive_rows(person_id):
    tenant = settings.FEISHU_PERSONNEL_SOURCE.get("tenant_key")
    if not tenant:
        return archive_rows(person_id).none()
    return archive_rows(person_id).filter(approval_event__isnull=True, tenant_key=tenant)


def _master_attachment_versions(person_id, field_id, value, archives, record):
    versions = []
    current_files = _personnel_attachments(value)
    for row in archives:
        view = attachment_view(row)
        if (
            row.source_record_id == record
            and row.field_id == field_id
            and row.fingerprint in current_files
            and row.source_digest == _mapping_digest()
        ):
            view["current_source_available"] = True
        versions.append(view)
    known = {row.fingerprint for row in archives if row.source_record_id == record}
    return versions + [
        file
        for file in _attachment_links(person_id, field_id, value)
        if file["download_url"].rsplit("/", 1)[-1] not in known
    ]


def _reserve_master_attachments(row):
    config = settings.FEISHU_PERSONNEL_SOURCE
    if (
        not row.last_success_at
        or not _valid_id(row.source_record_id)
        or not isinstance(row.snapshot, dict)
        or not config.get("tenant_key")
        or not row.mapping_digest
        or row.mapping_digest != _mapping_digest()
    ):
        return
    for name in ATTACHMENT_FIELDS:
        field_id = config["fields"].get(name)
        if not _valid_id(field_id):
            continue
        account = account_fingerprint(row.snapshot.get(BANK_ATTACHMENT_NUMBER_FIELDS.get(name)))
        for digest, (filename, token) in _personnel_attachments(row.snapshot.get(name)).items():
            reserve_attachment(
                person_id=row.person_id,
                employee_no=row.employee_no_snapshot,
                tenant_key=config["tenant_key"],
                source_digest=row.mapping_digest,
                source_record_id=row.source_record_id,
                field_id=field_id,
                field_name=name,
                fingerprint=digest,
                file_token=token,
                approval_event=None,
                account_fingerprint=account,
                name=filename,
                observed_at=row.last_success_at,
            )


def _can_view_attachment(actor, person_id, name):
    attachments = _object_permission(actor, "hr.view_person_material_attachments", person_id)
    if name.startswith(APPROVAL_PREFIX):
        return attachments and (
            name != APPROVAL_PREFIX + BANK_FIELD
            or _all_permission(actor, "annotation.view_bank_accounts")
        )
    return _value_visible(
        name,
        profile=_object_permission(actor, "hr.view_person_sensitive_profile", person_id),
        bank=_all_permission(actor, "annotation.view_bank_accounts"),
        payroll=False,
        attachments=attachments,
    )


def personnel_approval_attachments(actor, person_id):
    _person(actor, person_id)
    if not _object_permission(actor, "hr.view_person_material_attachments", person_id):
        return []
    rows = archive_rows(person_id).filter(
        approval_event__config__company_id=F("person__company_id"),
        approval_event__config__tenant__status="ACTIVE",
    )
    bank = _all_permission(actor, "annotation.view_bank_accounts")
    return [
        (row.approval_event_id, row.field_name.removeprefix(APPROVAL_PREFIX), attachment_view(row))
        for row in rows
        if bank or row.field_name != APPROVAL_PREFIX + BANK_FIELD
    ]


def _projection(actor, person_id, row=None):
    row = (
        row
        or FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(person_id=person_id, source=SOURCE)
        .first()
    )
    profile = _object_permission(actor, "hr.view_person_sensitive_profile", person_id)
    attachments = _object_permission(actor, "hr.view_person_material_attachments", person_id)
    bank = _all_permission(actor, "annotation.view_bank_accounts")
    payroll = _all_permission(actor, "payroll.view_current_position_costs")
    configured = _configured_field_count()
    identity_changed = bool(row and row.employee_no_snapshot != row.person.employee_no)
    snapshot = (
        row.snapshot if row and isinstance(row.snapshot, dict) and not identity_changed else {}
    )
    fields = settings.FEISHU_PERSONNEL_SOURCE.get("fields", {})
    names = list(fields) if isinstance(fields, dict) else list(snapshot)
    attachment_mapping_verified = bool(
        row and row.last_success_at and row.mapping_digest == _mapping_digest()
    )
    archives = list(_master_archive_rows(person_id)) if attachments else []
    names = list(dict.fromkeys([*names, *(file.field_name for file in archives)]))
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
        raw_present = value is not None
        canonical = _canonical_field_name(name)
        field_id = fields.get(name) if isinstance(fields, dict) else None
        if canonical in _CANONICAL_ATTACHMENT_FIELDS and visible:
            value = _master_attachment_versions(
                person_id,
                field_id,
                value if attachment_mapping_verified and _valid_id(field_id) else None,
                [file for file in archives if _canonical_field_name(file.field_name) == canonical],
                row.source_record_id if row else "",
            )
        elif visible and canonical in _CANONICAL_MASKED_NUMBER_FIELDS:
            value = _mask_number_value(value)
        values.append(
            {
                "name": name,
                "field_id": field_id,
                "value": value if visible else None,
                "redacted": bool(raw_present and not visible),
            }
        )
    if row is None:
        state = "NOT_READ" if configured else "UNCONFIGURED"
    elif identity_changed:
        state = "FAILED"
    elif row.state == FeishuPersonnelSourceSnapshot.State.AVAILABLE:
        state = "AVAILABLE"
    elif snapshot:
        state = "STALE"
    else:
        state = "FAILED"
    return {
        "state": state,
        "source": SOURCE,
        "source_record_id": row.source_record_id if row and not identity_changed else None,
        "mapped_field_count": row.mapped_field_count if row else configured,
        "mapping_digest": row.mapping_digest if row else _mapping_digest() or None,
        "last_attempt_at": row.last_attempt_at if row else None,
        "last_success_at": row.last_success_at if row and not identity_changed else None,
        "failure_reason": "personnel_employee_no_changed"
        if identity_changed
        else row.failure_reason
        if row and row.state == "FAILED"
        else None,
        "fields": values,
    }


@sensitive_variables()
def personnel_source_snapshot(actor, person_id):
    _person(actor, person_id)
    return _projection(actor, person_id)


@sensitive_variables()
def personnel_contract_source(person_id):
    """Private business input, bound to the current employee and verified mapping."""
    source = _verified_personnel_source(person_id)
    if source is None or source["state"] != FeishuPersonnelSourceSnapshot.State.AVAILABLE:
        return None
    return {key: value for key, value in source.items() if key != "state"}


def _verified_personnel_source(person_id, *, require_bound_source=False):
    valid_mappings = {_mapping_digest()}
    if not require_bound_source:
        valid_mappings.add(_mapping_digest(bound=False))
    row = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(
            person_id=person_id,
            source=SOURCE,
            last_success_at__isnull=False,
        )
        .first()
    )
    if (
        row is None
        or not row.source_record_id
        or row.employee_no_snapshot != row.person.employee_no
        or not isinstance(row.snapshot, dict)
        or not row.mapping_digest
        or row.mapping_digest not in valid_mappings
    ):
        return None
    return {
        "fields": row.snapshot,
        "state": row.state,
        "source_record_id": row.source_record_id,
        "mapping_digest": row.mapping_digest,
        "read_at": row.last_success_at.isoformat(),
    }


def _fallback_bank_personnel_source(person_id):
    """Retain last verified snapshot for read-only bank projection when source mapping changes."""
    row = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(
            person_id=person_id,
            source=SOURCE,
            last_success_at__isnull=False,
        )
        .first()
    )
    if (
        row is None
        or not row.source_record_id
        or row.employee_no_snapshot != row.person.employee_no
        or not isinstance(row.snapshot, dict)
        or not row.mapping_digest
    ):
        return None
    return {
        "fields": row.snapshot,
        "state": "STALE",
        "source_record_id": row.source_record_id,
        "mapping_digest": row.mapping_digest,
        "read_at": row.last_success_at.isoformat(),
    }


@sensitive_variables()
def personnel_bank_source(actor, person_id):
    if not _all_permission(actor, "annotation.view_bank_accounts"):
        raise PermissionDenied
    _person(actor, person_id)
    source = _verified_personnel_source(
        person_id, require_bound_source=True
    ) or _fallback_bank_personnel_source(person_id)
    can_attach = _object_permission(actor, "hr.view_person_material_attachments", person_id)
    archives = (
        list(_master_archive_rows(person_id).filter(field_name__in=BANK_ATTACHMENT_NUMBER_FIELDS))
        if can_attach
        else []
    )
    if not source and not archives:
        return None
    fields = source["fields"] if source else {}
    record = source["source_record_id"] if source else ""
    mapping_verified = bool(source and source["mapping_digest"] == _mapping_digest())
    links, linked = {}, set()
    if can_attach:
        for field, number_field in BANK_ATTACHMENT_NUMBER_FIELDS.items():
            account = account_fingerprint(fields.get(number_field))
            versions = [
                row
                for row in archives
                if account and row.account_fingerprint == account and row.field_name == field
            ]
            linked.update(row.pk for row in versions)
            field_id = (settings.FEISHU_PERSONNEL_SOURCE.get("fields") or {}).get(field)
            links[field] = _master_attachment_versions(
                person_id,
                field_id,
                fields.get(field) if mapping_verified and _valid_id(field_id) else None,
                versions,
                record,
            )
    return {
        **(source or {"state": "FAILED", "source_record_id": "", "read_at": None}),
        "fields": {
            **{key: fields[key] for key in BANK_FIELDS - ATTACHMENT_FIELDS if key in fields},
            **links,
        },
        "unlinked_attachments": [attachment_view(row) for row in archives if row.pk not in linked],
    }


@sensitive_variables()
def personnel_source_attachment(actor, person_id, field_id, key, *, transport=None):
    _person(actor, person_id)

    def archived_row():
        master = _master_archive_rows(person_id).filter(field_id=field_id)
        approval = archive_rows(person_id).filter(
            field_id=field_id,
            version_key=key,
            approval_event__config__company_id=F("person__company_id"),
            approval_event__config__tenant__status="ACTIVE",
        )
        rows = list((master.filter(Q(version_key=key) | Q(fingerprint=key)) | approval)[:2])
        if len(rows) > 1:
            exact = [row for row in rows if row.version_key == key]
            if not exact:
                raise HttpError(409, "存在多个附件版本，请刷新后选择原件")
            return exact[0]
        return rows[0] if rows else None

    archived = archived_row()
    if archived is not None:
        if not _can_view_attachment(actor, person_id, archived.field_name):
            raise PermissionDenied
        if archived.state == archived.State.ARCHIVED:
            data = read_archived_bytes(archived)
            _person(actor, person_id)
            if archived_row() != archived or not _can_view_attachment(
                actor, person_id, archived.field_name
            ):
                raise PermissionDenied
            return {"content": data, "name": archived.name}
        if archived.approval_event_id:
            raise HttpError(409, "飞书审批附件尚未归档或读取失败")

    def locate():
        mapping = settings.FEISHU_PERSONNEL_SOURCE.get("fields", {})
        name = next((name for name in ATTACHMENT_FIELDS if mapping.get(name) == field_id), None)
        if name is None:
            raise HttpError(404, "未找到飞书人员资料附件")
        if not _value_visible(
            name,
            profile=_object_permission(actor, "hr.view_person_sensitive_profile", person_id),
            bank=_all_permission(actor, "annotation.view_bank_accounts"),
            payroll=False,
            attachments=_object_permission(actor, "hr.view_person_material_attachments", person_id),
        ):
            raise PermissionDenied
        source = _verified_personnel_source(person_id, require_bound_source=True)
        files = _personnel_attachments(source["fields"].get(name)) if source else {}
        fingerprint = archived.fingerprint if archived else key
        if fingerprint not in files or (
            archived
            and (
                source["source_record_id"] != archived.source_record_id
                or source["mapping_digest"] != archived.source_digest
            )
        ):
            if archived:
                raise HttpError(409, "历史原件尚未归档或读取失败")
            raise HttpError(404, "附件已变更或人员档案尚未核验")
        return source["source_record_id"], source["mapping_digest"], files[fingerprint]

    record, mapping_version, (filename, token) = locate()
    if _mapping_digest() != mapping_version:
        raise HttpError(409, "来源配置已变更，请刷新人员详情")
    try:
        reader = BitableViewReader(
            _source(settings.FEISHU_PERSONNEL_SOURCE), app_profile="hr", transport=transport
        )
        data = reader.download_attachment(token, field_id, record, max_bytes=10 * 1024 * 1024)
    except (ContractClientError, ValueError):
        raise HttpError(503, "飞书人员资料附件暂不可用") from None
    _person(actor, person_id)
    if locate() != (record, mapping_version, (filename, token)):
        raise HttpError(409, "附件已变更，请刷新人员详情")
    return {"content": data, "name": filename}


@sensitive_variables()
def refresh_personnel_source(actor, person_id, *, transport=None):
    person = _person(actor, person_id)
    attempted_at = timezone.now()
    mapping_digest = _mapping_digest()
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
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
        current = _person(actor, person_id)
        if current.employee_no != person.employee_no or _mapping_digest() != mapping_digest:
            raise HttpError(409, "人员身份或资料来源已变更，请重新读取")
        row, _ = FeishuPersonnelSourceSnapshot.objects.select_for_update().get_or_create(
            person=person,
            source=SOURCE,
            defaults={
                "employee_no_snapshot": person.employee_no or "UNKNOWN",
                "last_attempt_at": attempted_at,
            },
        )
        if row.last_attempt_at and row.last_attempt_at > attempted_at:
            return _projection(actor, person_id, row)
        row.last_attempt_at = attempted_at
        if result is not None:
            if row.employee_no_snapshot == person.employee_no:
                _reserve_master_attachments(row)
            row.employee_no_snapshot = person.employee_no
            row.source_record_id = result["source_record_id"]
            row.snapshot = _json_safe(result["fields"])
            row.mapped_field_count = result["mapped_fields"]
            row.mapping_digest = mapping_digest
            row.state = FeishuPersonnelSourceSnapshot.State.AVAILABLE
            row.last_success_at = attempted_at
            row.failure_reason = ""
            _reserve_master_attachments(row)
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


def backfill_personnel_attachment_archives(*, after_id, limit, apply):
    mapping = _mapping_digest()
    if not mapping or not settings.FEISHU_PERSONNEL_SOURCE.get("tenant_key"):
        raise ValueError("personnel_source_unconfigured")
    ids = list(
        FeishuPersonnelSourceSnapshot.objects.filter(
            pk__gt=after_id,
            source=SOURCE,
            mapping_digest=mapping,
            last_success_at__isnull=False,
            employee_no_snapshot=F("person__employee_no"),
        )
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    if apply:
        for pk in ids:
            with transaction.atomic():
                row = (
                    FeishuPersonnelSourceSnapshot.objects.select_for_update(of=("self",))
                    .filter(pk=pk, employee_no_snapshot=F("person__employee_no"))
                    .first()
                )
                if row:
                    _reserve_master_attachments(row)
    return {"matched": len(ids), "after_id": ids[-1] if ids else after_id}


def _match_source_record(employee_no, bundle):
    key = (employee_no or "").strip()
    if not key:
        return "unmatched", None
    if key in bundle["exact_ambiguous"]:
        return "ambiguous", None
    exact = bundle["exact_records"].get(key)
    if exact is not None:
        return "matched", exact
    if bundle["is_auto_number"]:
        match = re.search(r"(\d+)\Z", key)
        if match:
            num = match.group(1)
            if num in bundle["numeric_ambiguous"]:
                return "ambiguous", None
            numeric = bundle["numeric_records"].get(num)
            if numeric is not None:
                return "matched", numeric
    return "unmatched", None


@sensitive_variables()
def sync_all_personnel_sources(actor=None, *, transport=None):
    """Batch-read Feishu personnel master records and populate snapshots for scoped people."""
    from modules.hr.models import Person
    from modules.hr.services import require_people_admin
    from modules.iam.services import business_permissions_enabled, business_read_scope

    people_qs = Person.objects.exclude(employee_no__isnull=True).exclude(employee_no="")
    if actor is not None:
        if business_permissions_enabled():
            scope = business_read_scope(actor, "hr.view_people")
            people_qs = people_qs.filter(scope.people_filter())
        else:
            require_people_admin(actor)
    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config or not config.get("fields"):
        if actor is not None:
            raise HttpError(409, "尚未配置飞书人员主库来源映射")
        return {
            "state": "unconfigured",
            "total_people": 0,
            "source_records": 0,
            "synced": 0,
            "unmatched": 0,
            "ambiguous": 0,
            "synced_at": None,
        }
    attempted_at = timezone.now()
    mapping_digest = _mapping_digest()
    try:
        bundle = read_all_personnel_records(transport=transport)
    except ValueError as exc:
        reason = str(exc)[:128] or "personnel_source_unavailable"
        if actor is not None:
            raise HttpError(503, f"飞书人员主库读取失败：{reason}") from None
        return {
            "state": "failed",
            "total_people": 0,
            "source_records": 0,
            "synced": 0,
            "unmatched": 0,
            "ambiguous": 0,
            "synced_at": attempted_at,
        }
    people = list(people_qs.only("pk", "employee_no").order_by("pk"))
    existing = {
        row.person_id: row
        for row in FeishuPersonnelSourceSnapshot.objects.filter(
            source=SOURCE,
            person_id__in=[person.pk for person in people],
        )
    }
    to_create = []
    to_update = []
    previous_changed_rows = []
    changed_rows = []
    synced = 0
    unmatched = 0
    ambiguous = 0
    mapped_fields = bundle["mapped_fields"]

    for person in people:
        status, record = _match_source_record(person.employee_no, bundle)
        row = existing.get(person.pk)
        if status == "unmatched":
            unmatched += 1
            continue
        if status == "ambiguous":
            ambiguous += 1
            if row is None:
                to_create.append(
                    FeishuPersonnelSourceSnapshot(
                        person=person,
                        source=SOURCE,
                        employee_no_snapshot=person.employee_no,
                        state=FeishuPersonnelSourceSnapshot.State.FAILED,
                        last_attempt_at=attempted_at,
                        failure_reason="personnel_record_ambiguous",
                    )
                )
            elif not (row.last_attempt_at and row.last_attempt_at > attempted_at):
                row.last_attempt_at = attempted_at
                row.state = FeishuPersonnelSourceSnapshot.State.FAILED
                row.failure_reason = "personnel_record_ambiguous"
                row.updated_at = attempted_at
                to_update.append(row)
            continue

        synced += 1
        safe_snapshot = _json_safe(record["fields"])
        record_id = record["source_record_id"]
        if row is None:
            new_row = FeishuPersonnelSourceSnapshot(
                person=person,
                source=SOURCE,
                employee_no_snapshot=person.employee_no,
                source_record_id=record_id,
                snapshot=safe_snapshot,
                mapped_field_count=mapped_fields,
                mapping_digest=mapping_digest,
                state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
                last_attempt_at=attempted_at,
                last_success_at=attempted_at,
                failure_reason="",
            )
            to_create.append(new_row)
            changed_rows.append(new_row)
            continue
        if row.last_attempt_at and row.last_attempt_at > attempted_at:
            continue
        changed = (
            row.state != FeishuPersonnelSourceSnapshot.State.AVAILABLE
            or row.employee_no_snapshot != person.employee_no
            or row.source_record_id != record_id
            or row.mapping_digest != mapping_digest
            or row.snapshot != safe_snapshot
        )
        if changed and row.employee_no_snapshot == person.employee_no and row.last_success_at:
            previous_changed_rows.append(
                FeishuPersonnelSourceSnapshot(
                    person_id=row.person_id,
                    employee_no_snapshot=row.employee_no_snapshot,
                    source_record_id=row.source_record_id,
                    snapshot=row.snapshot,
                    mapping_digest=row.mapping_digest,
                    last_success_at=row.last_success_at,
                )
            )
        row.employee_no_snapshot = person.employee_no
        row.source_record_id = record_id
        row.snapshot = safe_snapshot
        row.mapped_field_count = mapped_fields
        row.mapping_digest = mapping_digest
        row.state = FeishuPersonnelSourceSnapshot.State.AVAILABLE
        row.last_attempt_at = attempted_at
        row.last_success_at = attempted_at
        row.failure_reason = ""
        row.updated_at = attempted_at
        to_update.append(row)
        if changed:
            changed_rows.append(row)

    with transaction.atomic():
        for prev in previous_changed_rows:
            _reserve_master_attachments(prev)
        if to_create:
            FeishuPersonnelSourceSnapshot.objects.bulk_create(to_create, batch_size=500)
        if to_update:
            FeishuPersonnelSourceSnapshot.objects.bulk_update(
                to_update,
                [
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
                ],
                batch_size=500,
            )
        for row in changed_rows:
            _reserve_master_attachments(row)
        if actor is not None:
            from modules.audit.services import record_business_operation

            record_business_operation(
                actor=actor,
                action="feishu_personnel_source.batch_synced",
                object_type="feishu_personnel_source",
                object_id=0,
                after={
                    "state": "completed",
                    "total_people": len(people),
                    "source_records": bundle["total_records"],
                    "synced": synced,
                    "unmatched": unmatched,
                    "ambiguous": ambiguous,
                    "mapping_digest": mapping_digest,
                },
            )
    return {
        "state": "completed",
        "total_people": len(people),
        "source_records": bundle["total_records"],
        "synced": synced,
        "unmatched": unmatched,
        "ambiguous": ambiguous,
        "synced_at": attempted_at,
    }
