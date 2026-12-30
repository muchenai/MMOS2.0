import hashlib
import hmac
import json
import logging
import re
from datetime import datetime
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.db.models.fields.json import KeyTransform
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..feishu.contract_client import BitableViewReader, ContractClientError
from ..models import FeishuPersonnelSourceSnapshot
from .historical_person_source import (
    _extract_date as _extract_source_date,
)
from .historical_person_source import (
    _extract_employment_type as _extract_source_employment_type,
)
from .historical_person_source import (
    _extract_text as _extract_source_text,
)
from .personal_information import BANK_FIELD, EDUCATION_FIELD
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
logger = logging.getLogger(__name__)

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
BANK_ATTACHMENT_NUMBER_FIELDS = {
    "中国银行卡正反面pdf文件": "中国银行卡号",
    "浙商银行卡正反面pdf文件": "浙商银行卡号",
    "招商银行卡正反面pdf文件": "招商银行卡号",
    "其他银行卡正反面pdf文件": "其他银行卡号",
}
BANK_NUMBER_FIELDS = {
    *BANK_ATTACHMENT_NUMBER_FIELDS.values(),
    "银行卡号（工商银行）",
    "工商银行卡号",
}
BANK_FIELDS = {
    *BANK_NUMBER_FIELDS,
    *BANK_ATTACHMENT_NUMBER_FIELDS,
    "中国银行开户行信息",
    "浙商银行开户行信息",
    "招商银行开户行信息",
    "其他银行开户行信息",
    "开户行信息（工商银行）",
}

POSITION_COST_REFERENCE = "晨星计划结算岗位成本"
PAYROLL_FIELDS = {
    "社保购买开始日期",
    "社保购买停止日期",
    "是否购买公积金",
    "社保单位",
    "是否享受待岗补贴",
    "薪资",
    "能力补贴",
    "雇主责任险",
}
ATTACHMENT_FIELDS = {
    *BANK_ATTACHMENT_NUMBER_FIELDS,
    "身份证正反面pdf文件",
    "学信网报告（在校生）/毕业证、学位证（毕业生）",
    "简历汇总",
}
MASKED_NUMBER_FIELDS = {"身份证号", "港澳通行证", "台胞证", "护照号", *BANK_NUMBER_FIELDS}
_BANK_NUMBER_IN_TEXT = re.compile(r"(?:[0-9][\s-]*){11,}[0-9]")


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


def _bank_branch_summary(value):
    # Branch information is free text and may itself include a card number.
    text = _extract_plain_text(value)
    masked = _BANK_NUMBER_IN_TEXT.sub(
        lambda match: _mask_number_value(re.sub(r"\D", "", match[0])), text
    )
    return masked or None


def _person(actor, person_id):
    from modules.hr.models import Person
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_people")
    return get_object_or_404(
        Person.objects.filter(scope.people_filter()),
        pk=person_id,
    )


def _person_binding(person):
    return person.employee_no, person.company_id, person.organization_id


def _object_permission(actor, code, person_id):
    from modules.hr.models import Person
    from modules.iam.services import business_object_scope

    try:
        scope = business_object_scope(actor, code)
        return Person.objects.filter(scope.people_filter(), pk=person_id).exists()
    except PermissionDenied:
        return False


def _attachment_permissions(actor, person_id):
    from modules.hr.services import can_access_person_sensitive_field

    attachments = _object_permission(actor, "hr.view_person_material_attachments", person_id)
    bank_files = attachments and can_access_person_sensitive_field(
        actor, person_id, "hr.view_person_bank_details"
    )
    return attachments, bank_files


def _value_visible(name, *, profile, bank_summary, bank_files, salary, cost_reference, attachments):
    canonical = _canonical_field_name(name)
    if canonical == POSITION_COST_REFERENCE:
        return cost_reference
    if canonical in _CANONICAL_BANK_FIELDS:
        return bank_files if canonical in _CANONICAL_ATTACHMENT_FIELDS else bank_summary
    if canonical in _CANONICAL_PAYROLL_FIELDS:
        return salary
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


def _approval_archive_rows(person_id):
    return archive_rows(person_id).filter(
        approval_event__config__company_id=F("person__company_id"),
        approval_event__config__tenant__status="ACTIVE",
        approval_event__config__tenant__tenant_key=F("tenant_key"),
        approval_event__tenant_id=F("approval_event__config__tenant_id"),
        approval_event__app_id=F("approval_event__config__app_id"),
        approval_event__instance_code=F("source_record_id"),
    )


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
    attachments, bank_files = _attachment_permissions(actor, person_id)
    canonical = _canonical_field_name(name)
    if name == APPROVAL_PREFIX + BANK_FIELD:
        return bank_files
    if name == APPROVAL_PREFIX + EDUCATION_FIELD:
        return attachments
    if canonical not in _CANONICAL_ATTACHMENT_FIELDS:
        return False
    if canonical in _CANONICAL_BANK_FIELDS:
        return bank_files
    return attachments and (
        canonical not in _CANONICAL_SENSITIVE_PROFILE_FIELDS
        or _object_permission(actor, "hr.view_person_sensitive_profile", person_id)
    )


def personnel_approval_attachments(actor, person_id):
    _person(actor, person_id)
    attachments, bank_files = _attachment_permissions(actor, person_id)
    if not attachments:
        return []
    fields = [APPROVAL_PREFIX + EDUCATION_FIELD]
    if bank_files:
        fields.append(APPROVAL_PREFIX + BANK_FIELD)
    rows = _approval_archive_rows(person_id).filter(field_name__in=fields)
    return [
        (row.approval_event_id, row.field_name.removeprefix(APPROVAL_PREFIX), attachment_view(row))
        for row in rows
    ]


def _projection(actor, person_id, row=None):
    from modules.hr.services import can_access_person_sensitive_field
    from modules.iam.services import business_permission_scope

    row = (
        row
        or FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(person_id=person_id, source=SOURCE)
        .first()
    )
    attachments, bank_files = _attachment_permissions(actor, person_id)
    access = {
        "attachments": attachments,
        "bank_files": bank_files,
        "profile": _object_permission(actor, "hr.view_person_sensitive_profile", person_id),
        "bank_summary": can_access_person_sensitive_field(
            actor, person_id, "hr.view_person_bank_summary"
        ),
        "salary": can_access_person_sensitive_field(actor, person_id, "hr.view_person_salary"),
    }
    configured = _configured_field_count()
    identity_changed = bool(row and row.employee_no_snapshot != row.person.employee_no)
    snapshot = (
        row.snapshot if row and isinstance(row.snapshot, dict) and not identity_changed else {}
    )
    fields = settings.FEISHU_PERSONNEL_SOURCE.get("fields", {})
    names = list(fields) if isinstance(fields, dict) else list(snapshot)
    # 岗位成本参考沿用原读取门槛，不能把该来源字段作为员工实薪返回。
    access["cost_reference"] = (
        any(_canonical_field_name(name) == POSITION_COST_REFERENCE for name in names)
        and business_permission_scope(actor, "payroll.view_current_position_costs") == "all"
    )
    attachment_mapping_verified = bool(
        row and row.last_success_at and row.mapping_digest == _mapping_digest()
    )
    archives = []
    if attachments:
        archives = [
            file
            for file in _master_archive_rows(person_id)
            if _value_visible(file.field_name, **access)
        ]
    names = list(dict.fromkeys([*names, *(file.field_name for file in archives)]))
    values = []
    for name in names:
        value = snapshot.get(name)
        visible = _value_visible(name, **access)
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
        elif visible and canonical in _CANONICAL_BANK_FIELDS:
            value = _bank_branch_summary(value)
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
def personnel_source_sensitive_numbers(actor, person_id):
    """Read raw sensitive ID/permit numbers from verified snapshot after object permission check."""
    _person(actor, person_id)
    if not _object_permission(actor, "hr.view_person_sensitive_profile", person_id):
        raise PermissionDenied
    row = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(person_id=person_id, source=SOURCE)
        .first()
    )
    if (
        row is None
        or row.employee_no_snapshot != row.person.employee_no
        or not isinstance(row.snapshot, dict)
    ):
        return {}
    snapshot = row.snapshot
    out: dict[str, str] = {}
    mapping = (
        ("identity_card_number", ("身份证号",)),
        ("return_permit_number", ("港澳通行证", "回乡证")),
        ("taiwan_permit_number", ("台胞证",)),
        ("passport_number", ("护照号",)),
    )
    for key, names in mapping:
        for name in names:
            text = _extract_plain_text(snapshot.get(name))
            if text:
                out[key] = text
                break
    return out


@sensitive_variables()
def personnel_contract_source(person_id):
    """Private business input, bound to the current employee and verified mapping."""
    source = _verified_personnel_source(person_id)
    if source is None or source["state"] != FeishuPersonnelSourceSnapshot.State.AVAILABLE:
        return None
    return {key: value for key, value in source.items() if key != "state"}


def _verified_personnel_source(person_id, *, require_bound_source=False, lock=False):
    valid_mappings = {_mapping_digest()}
    if not require_bound_source:
        valid_mappings.add(_mapping_digest(bound=False))
    rows = FeishuPersonnelSourceSnapshot.objects.select_related("person").filter(
        person_id=person_id, source=SOURCE, last_success_at__isnull=False
    )
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = rows.first()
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


def _single_bank_number(value):
    if isinstance(value, str):
        return "".join(value.split()).replace("-", "")
    if isinstance(value, dict):
        return _single_bank_number(value.get("text") or value.get("value"))
    if isinstance(value, list) and len(value) == 1:
        return _single_bank_number(value[0])
    return ""


@sensitive_variables()
def _bank_summary_fields(fields):
    """Keep complete numbers inside the source. HR can merge exact matches without the number."""
    summary = {}
    match_keys = {}
    lookup = getattr(settings, "HR_BANK_ACCOUNT_LOOKUP_KEY", "")
    for name in BANK_FIELDS - ATTACHMENT_FIELDS:
        if name not in fields:
            continue
        value = fields[name]
        if name not in BANK_NUMBER_FIELDS:
            summary[name] = _bank_branch_summary(value)
            continue
        # Only a single textual value is eligible for an exact HR account match.
        number = _single_bank_number(value)
        summary[name] = _mask_number_value(number) or ("****" if value else None)
        if number.isascii() and number.isdigit() and 12 <= len(number) <= 32:
            match_keys[name] = (
                hmac.digest(lookup.encode(), number.encode(), "sha256").hex()
                if isinstance(lookup, str) and len(lookup) >= 32
                else account_fingerprint(number)
            )
    return summary, match_keys


@sensitive_variables()
def personnel_bank_source(actor, person_id):
    """Person-scoped input for HR's masked account list, including exact-match keys only there."""
    from modules.hr.services import can_access_person_sensitive_field

    if not can_access_person_sensitive_field(actor, person_id, "hr.view_person_bank_summary"):
        raise PermissionDenied
    source = _verified_personnel_source(
        person_id, require_bound_source=True
    ) or _fallback_bank_personnel_source(person_id)
    _, can_attach = _attachment_permissions(actor, person_id)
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
    summary, match_keys = _bank_summary_fields(fields)
    return {
        "state": source["state"] if source else "FAILED",
        "source_record_id": record,
        "read_at": source["read_at"] if source else None,
        "mapping_digest": source["mapping_digest"] if source else None,
        "fields": {**summary, **links},
        "account_match_keys": match_keys,
        "unlinked_attachments": [attachment_view(row) for row in archives if row.pk not in linked],
    }


@sensitive_variables()
def personnel_source_attachment(actor, person_id, field_id, key, *, transport=None):
    binding = _person_binding(_person(actor, person_id))

    def require_same_person():
        if _person_binding(_person(actor, person_id)) != binding:
            raise PermissionDenied

    def archived_row(*, lock=False):
        master = _master_archive_rows(person_id).filter(field_id=field_id)
        approval = _approval_archive_rows(person_id).filter(field_id=field_id, version_key=key)
        candidates = master.filter(Q(version_key=key) | Q(fingerprint=key)) | approval
        if lock:
            candidates = candidates.select_for_update(of=("self",))
        rows = list(candidates[:2])
        if len(rows) > 1:
            exact = [row for row in rows if row.version_key == key]
            if not exact:
                if any(not _can_view_attachment(actor, person_id, row.field_name) for row in rows):
                    raise PermissionDenied
                raise HttpError(409, "存在多个附件版本，请刷新后选择原件")
            return exact[0]
        return rows[0] if rows else None

    def recheck_archive(original):
        # Pin the version after I/O. The row lock also invalidates GET-scoped IAM reads.
        current = archived_row(lock=True)
        require_same_person()
        if (
            current != original
            or current.version_key != original.version_key
            or current.field_name != original.field_name
            or current.source_record_id != original.source_record_id
            or current.source_digest != original.source_digest
            or current.fingerprint != original.fingerprint
            or current.approval_event_id != original.approval_event_id
            or not _can_view_attachment(actor, person_id, current.field_name)
        ):
            raise PermissionDenied
        return current

    archived = archived_row()
    if archived is not None:
        if not _can_view_attachment(actor, person_id, archived.field_name):
            raise PermissionDenied
        if archived.state == archived.State.ARCHIVED:
            data = read_archived_bytes(archived)
            with transaction.atomic():
                current = recheck_archive(archived)
                if (
                    current.state != current.State.ARCHIVED
                    or current.content_digest != archived.content_digest
                ):
                    raise PermissionDenied
                return {"content": data, "name": current.name}
        if archived.approval_event_id:
            raise HttpError(409, "飞书审批附件尚未归档或读取失败")

    def authorized_field_name():
        mapping = settings.FEISHU_PERSONNEL_SOURCE.get("fields") or {}
        names = [name for name, mapped_id in mapping.items() if mapped_id == field_id]
        if len(names) != 1 or _canonical_field_name(names[0]) not in _CANONICAL_ATTACHMENT_FIELDS:
            raise HttpError(404, "未找到飞书人员资料附件")
        name = names[0]
        if not _can_view_attachment(actor, person_id, name):
            raise PermissionDenied
        return name

    def locate(name, source):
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

    record, mapping_version, (filename, token) = locate(
        authorized_field_name(), _verified_personnel_source(person_id, require_bound_source=True)
    )
    if _mapping_digest() != mapping_version:
        raise HttpError(409, "来源配置已变更，请刷新人员详情")
    try:
        reader = BitableViewReader(
            _source(settings.FEISHU_PERSONNEL_SOURCE), app_profile="hr", transport=transport
        )
        data = reader.download_attachment(token, field_id, record, max_bytes=10 * 1024 * 1024)
    except (ContractClientError, ValueError):
        raise HttpError(503, "飞书人员资料附件暂不可用") from None
    with transaction.atomic():
        source = _verified_personnel_source(person_id, require_bound_source=True, lock=True)
        if archived:
            recheck_archive(archived)
        else:
            require_same_person()
        if locate(authorized_field_name(), source) != (record, mapping_version, (filename, token)):
            raise HttpError(409, "附件已变更，请刷新人员详情")
        return {"content": data, "name": filename}


_HIRE_DATE_KEYS = ("入职日期", "入职时间", "到岗日期", "实际入职日期")
_PROBATION_START_KEYS = ("试用期开始日期", "试用开始日期", "试用期起始日期")
_STAGE_KEYS = ("人员阶段", "试用阶段", "试用状态", "在职阶段", "状态阶段")
_EMP_TYPE_KEYS = ("用工类型", "员工类型", "人员类型", "聘用类型")
_RESIGNATION_DATE_KEYS = (
    "最后工作日",
    "最后工作日期",
    "离职日期",
    "实际离职日期",
    "离职时间",
    "离职生效日期",
    "停用日期",
)
# 仅在全部正式离职日期列均为空或无效时才降级读取，绝不覆盖正式日期。
_ESTIMATED_RESIGNATION_DATE_KEYS = (
    "预计最后工作日期（来自审批同步数据）",
    "预计最后工作日",
)


def _snapshot_value(snapshot, keys):
    if not isinstance(snapshot, dict):
        return None
    for key in keys:
        if key in snapshot and snapshot[key] not in (None, "", []):
            return snapshot[key]
    canonical_targets = {_canonical_field_name(key) for key in keys}
    for name, value in snapshot.items():
        if value not in (None, "", []) and _canonical_field_name(name) in canonical_targets:
            return value
    return None


def _extract_snapshot_date_by_keys(snapshot, keys):
    if not isinstance(snapshot, dict):
        return None
    canonical_values = {}
    for name, value in snapshot.items():
        if value in (None, "", []):
            continue
        canonical_values.setdefault(_canonical_field_name(name), []).append(value)
    for key in keys:
        if key in snapshot and snapshot[key] not in (None, "", []):
            dt = _extract_source_date(snapshot[key])
            if dt is not None:
                return dt
        for value in canonical_values.get(_canonical_field_name(key), ()):
            dt = _extract_source_date(value)
            if dt is not None:
                return dt
    return None


def _extract_snapshot_resignation_date(snapshot):
    return _extract_snapshot_date_by_keys(
        snapshot, _RESIGNATION_DATE_KEYS
    ) or _extract_snapshot_date_by_keys(snapshot, _ESTIMATED_RESIGNATION_DATE_KEYS)


def _extract_snapshot_probation_status(snapshot):
    from modules.hr.models import Person

    raw = _extract_source_text(_snapshot_value(snapshot, _STAGE_KEYS))
    if not raw:
        return None
    text = raw.strip()
    upper = text.upper()
    if upper == "PROBATION" or "试用" in text or "待转正" in text or "未转正" in text:
        return Person.ProbationStatus.PROBATION
    if upper == "REGULAR" or "转正" in text or "正式" in text:
        return Person.ProbationStatus.REGULAR
    return None


def _extract_snapshot_employment_type(snapshot):
    from modules.hr.services import normalize_onboarding_employment_type

    raw = _extract_source_text(_snapshot_value(snapshot, _EMP_TYPE_KEYS))
    if raw:
        canonical = normalize_onboarding_employment_type(raw)
        if canonical:
            return canonical
        extracted = _extract_source_employment_type({"用工类型": raw})
        if extracted:
            return extracted
    stage_raw = _extract_source_text(_snapshot_value(snapshot, _STAGE_KEYS))
    if stage_raw:
        canonical = normalize_onboarding_employment_type(stage_raw)
        if canonical:
            return canonical
        if "实习" in stage_raw:
            return "INTERN"
        if "返聘" in stage_raw or "劳务" in stage_raw:
            return "REEMPLOYED"
    return None


def _extract_snapshot_person_facts(snapshot):
    probation_start = _extract_source_date(_snapshot_value(snapshot, _PROBATION_START_KEYS))
    hire_date = _extract_source_date(_snapshot_value(snapshot, _HIRE_DATE_KEYS)) or probation_start
    return {
        "hire_date": hire_date,
        "probation_start_date": probation_start,
        "employment_type": _extract_snapshot_employment_type(snapshot),
        "probation_status": _extract_snapshot_probation_status(snapshot),
        "resignation_date": _extract_snapshot_resignation_date(snapshot),
    }


def _sync_person_fields_from_snapshots(person_snapshots, *, now):
    """把飞书主库已核实事实经 HR 公开服务幂等补齐到 Person，不覆盖 MMOS 内已确认流程事实。"""
    from modules.hr.services import sync_person_fields_from_verified_facts

    if not person_snapshots:
        return
    person_facts = [
        (person.pk, _extract_snapshot_person_facts(snapshot))
        for person, snapshot in person_snapshots
    ]
    sync_person_fields_from_verified_facts(person_facts, now=now)


def personnel_snapshot_resignation_dates(person_ids):
    """读取已核实飞书人员主库快照中的历史离职日期（仅用于无 MMOS 审批记录的老员工兜底）。"""
    if not person_ids:
        return {}
    rows = FeishuPersonnelSourceSnapshot.objects.filter(
        source=SOURCE,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        person_id__in=person_ids,
        last_success_at__isnull=False,
        employee_no_snapshot=F("person__employee_no"),
    ).values_list("person_id", "snapshot")
    dates = {}
    for person_id, snapshot in rows:
        dt = _extract_snapshot_resignation_date(snapshot)
        if dt is not None:
            dates[person_id] = dt
    return dates


def personnel_snapshot_employment_types(person_ids):
    """读取已核实飞书人员主库快照中的员工类型，提取口径与回填相同；只读，供 HR 核对。

    先只取员工类型、人员阶段的精确列，省去整份快照；精确列不足以得出与整份快照相同的
    结论时（要靠同义列名匹配），再读整份快照。
    """
    if not person_ids:
        return {}
    rows = FeishuPersonnelSourceSnapshot.objects.filter(
        source=SOURCE,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        person_id__in=person_ids,
        last_success_at__isnull=False,
        employee_no_snapshot=F("person__employee_no"),
    )
    keys = (*_EMP_TYPE_KEYS, *_STAGE_KEYS)
    aliases = {
        f"_roster_key_{index}": KeyTransform(key, "snapshot") for index, key in enumerate(keys)
    }
    types = {}
    needs_full = []
    for person_id, *values in rows.annotate(**aliases).values_list("person_id", *aliases):
        partial = {
            key: value
            for key, value in zip(keys, values, strict=True)
            if value not in (None, "", [])
        }
        has_type = any(key in partial for key in _EMP_TYPE_KEYS)
        value = _extract_snapshot_employment_type(partial) if has_type else None
        if value is None and not (has_type and any(key in partial for key in _STAGE_KEYS)):
            needs_full.append(person_id)
        elif value:
            types[person_id] = value
    if needs_full:
        for person_id, snapshot in rows.filter(person_id__in=needs_full).values_list(
            "person_id", "snapshot"
        ):
            value = _extract_snapshot_employment_type(snapshot)
            if value:
                types[person_id] = value
    return types


_BEIJING = ZoneInfo("Asia/Shanghai")
_MS_TIMESTAMP_MIN = 946_656_000_000  # 2000-01-01T00:00:00Z
_MS_TIMESTAMP_MAX = 4_102_444_800_000  # 2100-01-01T00:00:00Z
_EDUCATION_ATTACHMENT_FIELD = "学信网报告（在校生）/毕业证、学位证（毕业生）"
_CANONICAL_EDUCATION_ATTACHMENT_FIELD = _canonical_field_name(_EDUCATION_ATTACHMENT_FIELD)
_HEX_KEY_RE = re.compile(r"^[0-9a-f]{64}$")
_PROJECT_PROFILE_SOURCE_FIELDS = (
    ("gender", "性别"),
    ("work_email", "邮箱"),
    ("education", "学历"),
    ("school", "学校"),
    ("institution_tier", "院校等级"),
    ("major", "专业"),
    ("major_type", "专业类型"),
    ("graduation", "毕业年月"),
    ("english", "英语水平"),
    ("ability_tags", "能力标签"),
    ("resume_supplement", "简历补充"),
)


def _format_ms_timestamp(ms: float) -> str | None:
    if not (_MS_TIMESTAMP_MIN <= ms <= _MS_TIMESTAMP_MAX):
        return None
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=_BEIJING).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _is_plain_text_segment(item) -> bool:
    return (
        isinstance(item, dict)
        and isinstance(item.get("text"), str)
        and "id" not in item
        and "download_url" not in item
        and "avatar_url" not in item
    )


def _readable_project_source_value(value) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return _format_ms_timestamp(float(value)) or str(value)
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            return None
        if len(trimmed) == 13 and trimmed.isdigit():
            return _format_ms_timestamp(float(trimmed)) or trimmed
        return trimmed
    if isinstance(value, list):
        if not value:
            return None
        if all(_is_plain_text_segment(item) for item in value):
            joined = "".join(item["text"] for item in value).strip()
            if not joined:
                return None
            if len(joined) == 13 and joined.isdigit():
                return _format_ms_timestamp(float(joined)) or joined
            return joined
        items = [
            formatted
            for item in value
            if (formatted := _readable_project_source_value(item)) is not None
        ]
        return "、".join(items) if items else None
    if isinstance(value, dict):
        if "link_record_ids" in value:
            ids = value.get("link_record_ids")
            count = len([item for item in ids if item]) if isinstance(ids, list) else 0
            return f"已关联 {count} 条记录" if count else None
        if "value" in value:
            return _readable_project_source_value(value.get("value"))
        if any(key in value for key in ("name", "en_name", "avatar_url")):
            return _readable_project_source_value(
                value.get("name") or value.get("en_name") or value.get("text")
            )
        if "text" in value or "label" in value:
            return _readable_project_source_value(value.get("text") or value.get("label"))
    return None


def _empty_project_profile_fields() -> dict[str, str | bool | None]:
    empty: dict[str, str | bool | None] = {key: None for key, _ in _PROJECT_PROFILE_SOURCE_FIELDS}
    empty["company_feishu_account"] = None
    empty["company_feishu_account_conflict"] = False
    return empty


def _extract_project_profile_fields(snapshot: dict) -> dict[str, str | bool | None]:
    result: dict[str, str | bool | None] = {
        key: _readable_project_source_value(_snapshot_value(snapshot, (source_name,)))
        for key, source_name in _PROJECT_PROFILE_SOURCE_FIELDS
    }
    account_values = list(
        dict.fromkeys(
            value
            for key in ("工作号", "飞书账号")
            if (value := _readable_project_source_value(_snapshot_value(snapshot, (key,))))
        )
    )
    result["company_feishu_account"] = " / ".join(account_values) if account_values else None
    result["company_feishu_account_conflict"] = len(account_values) > 1
    return result


@sensitive_variables()
def personnel_project_profile_fields_by_person(
    person_ids,
) -> dict[int, dict[str, str | bool | None]]:
    """按白名单批量从已核实飞书人员主库快照提取项目侧用人展示字段，严禁透出隐私与附件。"""
    ids = {pid for pid in person_ids if type(pid) is int and pid > 0}
    if not ids:
        return {}
    matched: dict[int, dict[str, str | bool | None]] = {}
    rows = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(person_id__in=ids, source=SOURCE, last_success_at__isnull=False)
        .only("person_id", "employee_no_snapshot", "snapshot", "person__employee_no")
    )
    for row in rows:
        if (
            row.employee_no_snapshot != row.person.employee_no
            or not isinstance(row.snapshot, dict)
            or not row.snapshot
        ):
            continue
        matched[row.person_id] = _extract_project_profile_fields(row.snapshot)
    return {pid: matched.get(pid) or _empty_project_profile_fields() for pid in ids}


@sensitive_variables()
def personnel_project_profile_fields(person_id: int) -> dict[str, str | bool | None]:
    """仅按白名单从已核实飞书人员主库快照提取项目侧用人展示字段，严禁透出隐私与附件。"""
    if type(person_id) is not int or person_id <= 0:
        return _empty_project_profile_fields()
    return personnel_project_profile_fields_by_person([person_id])[person_id]


def _is_education_archive_field(field_name: str) -> bool:
    return (
        field_name == APPROVAL_PREFIX + EDUCATION_FIELD
        or _canonical_field_name(field_name) == _CANONICAL_EDUCATION_ATTACHMENT_FIELD
    )


def _education_source_field_mapping() -> tuple[str, str] | None:
    fields = settings.FEISHU_PERSONNEL_SOURCE.get("fields")
    if not isinstance(fields, dict):
        return None
    matches = [
        (name, field_id)
        for name, field_id in fields.items()
        if _canonical_field_name(name) == _CANONICAL_EDUCATION_ATTACHMENT_FIELD
        and _valid_id(field_id)
    ]
    return matches[0] if len(matches) == 1 else None


@sensitive_variables()
def personnel_project_education_attachments(person_id: int) -> list[dict]:
    """仅返回指定员工已核验飞书审批及人员主库中的学历证明附件清单，不含其他任何附件。"""
    approval_rows = list(
        _approval_archive_rows(person_id).filter(field_name=APPROVAL_PREFIX + EDUCATION_FIELD)
    )
    master_rows = [
        row
        for row in _master_archive_rows(person_id)
        if _canonical_field_name(row.field_name) == _CANONICAL_EDUCATION_ATTACHMENT_FIELD
    ]
    snap_row = (
        FeishuPersonnelSourceSnapshot.objects.select_related("person")
        .filter(person_id=person_id, source=SOURCE, last_success_at__isnull=False)
        .first()
    )
    identity_ok = bool(
        snap_row
        and snap_row.employee_no_snapshot == snap_row.person.employee_no
        and isinstance(snap_row.snapshot, dict)
    )
    mapping = _education_source_field_mapping()
    digest = _mapping_digest()
    mapping_verified = bool(
        identity_ok and mapping is not None and digest and snap_row.mapping_digest == digest
    )
    current_files = (
        _personnel_attachments(snap_row.snapshot.get(mapping[0]))
        if mapping_verified and mapping is not None and snap_row is not None
        else {}
    )
    record_id = snap_row.source_record_id if identity_ok and snap_row is not None else ""
    mapped_field_id = mapping[1] if mapping is not None else ""

    items = [
        {
            "attachment_key": f"archive_{row.version_key}",
            "name": row.name,
            "state": row.state,
            "observed_at": row.observed_at,
            "current_source_available": False,
        }
        for row in approval_rows
    ]
    known_fingerprints: set[str] = set()
    for row in master_rows:
        if record_id and row.source_record_id == record_id:
            known_fingerprints.add(row.fingerprint)
        items.append(
            {
                "attachment_key": f"archive_{row.version_key}",
                "name": row.name,
                "state": row.state,
                "observed_at": row.observed_at,
                "current_source_available": bool(
                    mapping_verified
                    and row.source_record_id == record_id
                    and row.field_id == mapped_field_id
                    and row.fingerprint in current_files
                    and row.source_digest == digest
                ),
            }
        )
    for fingerprint, (filename, _) in current_files.items():
        if fingerprint in known_fingerprints:
            continue
        items.append(
            {
                "attachment_key": f"source_{fingerprint}",
                "name": filename,
                "state": None,
                "observed_at": snap_row.last_success_at if snap_row is not None else None,
                "current_source_available": True,
            }
        )
    return items


@sensitive_variables()
def download_personnel_project_education_attachment(
    person_id: int, attachment_key: str, *, transport=None
) -> dict:
    """下载指定员工的白名单学历证明附件（调用方须先完成项目访问与成员归属鉴权）。"""
    from modules.hr.models import Person

    person = get_object_or_404(Person, pk=person_id)
    binding = _person_binding(person)

    def require_same_person():
        current_person = Person.objects.filter(pk=person_id).first()
        if current_person is None or _person_binding(current_person) != binding:
            raise PermissionDenied

    if attachment_key.startswith("archive_"):
        version_key = attachment_key.removeprefix("archive_")
        if not _HEX_KEY_RE.fullmatch(version_key):
            raise HttpError(404, "未找到学历证明附件")

        def archived_row(*, lock=False):
            approval = _approval_archive_rows(person_id).filter(
                field_name=APPROVAL_PREFIX + EDUCATION_FIELD, version_key=version_key
            )
            master = _master_archive_rows(person_id).filter(version_key=version_key)
            candidates = approval | master
            if lock:
                candidates = candidates.select_for_update(of=("self",))
            rows = [row for row in candidates[:2] if _is_education_archive_field(row.field_name)]
            return rows[0] if len(rows) == 1 else None

        def recheck_archive(original):
            current = archived_row(lock=True)
            require_same_person()
            if (
                current != original
                or current.version_key != original.version_key
                or current.field_name != original.field_name
                or current.source_record_id != original.source_record_id
                or current.source_digest != original.source_digest
                or current.fingerprint != original.fingerprint
                or current.approval_event_id != original.approval_event_id
            ):
                raise PermissionDenied
            return current

        archived = archived_row()
        if archived is None:
            raise HttpError(404, "未找到学历证明附件")
        if archived.state == archived.State.ARCHIVED:
            data = read_archived_bytes(archived)
            with transaction.atomic():
                current = recheck_archive(archived)
                if (
                    current.state != current.State.ARCHIVED
                    or current.content_digest != archived.content_digest
                ):
                    raise PermissionDenied
                return {"content": data, "name": current.name}
        if archived.approval_event_id:
            raise HttpError(409, "飞书审批附件尚未归档或读取失败")

        mapping = _education_source_field_mapping()
        if mapping is None or mapping[1] != archived.field_id:
            raise HttpError(409, "历史原件尚未归档或读取失败")
        source_name, field_id = mapping
        source = _verified_personnel_source(person_id, require_bound_source=True)
        files = _personnel_attachments(source["fields"].get(source_name)) if source else {}
        if (
            not source
            or source["source_record_id"] != archived.source_record_id
            or source["mapping_digest"] != archived.source_digest
            or archived.fingerprint not in files
        ):
            raise HttpError(409, "历史原件尚未归档或读取失败")
        if _mapping_digest() != source["mapping_digest"]:
            raise HttpError(409, "来源配置已变更，请刷新人员详情")
        filename, token = files[archived.fingerprint]
        try:
            reader = BitableViewReader(
                _source(settings.FEISHU_PERSONNEL_SOURCE), app_profile="hr", transport=transport
            )
            data = reader.download_attachment(
                token, field_id, source["source_record_id"], max_bytes=10 * 1024 * 1024
            )
        except (ContractClientError, ValueError):
            raise HttpError(503, "飞书学历证明附件暂不可用") from None
        with transaction.atomic():
            latest = _verified_personnel_source(person_id, require_bound_source=True, lock=True)
            recheck_archive(archived)
            latest_files = (
                _personnel_attachments(latest["fields"].get(source_name)) if latest else {}
            )
            if (
                not latest
                or latest["source_record_id"] != source["source_record_id"]
                or latest["mapping_digest"] != source["mapping_digest"]
                or latest_files.get(archived.fingerprint) != (filename, token)
            ):
                raise HttpError(409, "附件已变更，请刷新人员详情")
            return {"content": data, "name": filename}

    if attachment_key.startswith("source_"):
        fingerprint = attachment_key.removeprefix("source_")
        if not _HEX_KEY_RE.fullmatch(fingerprint):
            raise HttpError(404, "未找到学历证明附件")
        mapping = _education_source_field_mapping()
        if mapping is None:
            raise HttpError(404, "未找到学历证明附件")
        source_name, field_id = mapping
        source = _verified_personnel_source(person_id, require_bound_source=True)
        files = _personnel_attachments(source["fields"].get(source_name)) if source else {}
        if not source or fingerprint not in files:
            raise HttpError(404, "附件已变更或人员档案尚未核验")
        if _mapping_digest() != source["mapping_digest"]:
            raise HttpError(409, "来源配置已变更，请刷新人员详情")
        filename, token = files[fingerprint]
        try:
            reader = BitableViewReader(
                _source(settings.FEISHU_PERSONNEL_SOURCE), app_profile="hr", transport=transport
            )
            data = reader.download_attachment(
                token, field_id, source["source_record_id"], max_bytes=10 * 1024 * 1024
            )
        except (ContractClientError, ValueError):
            raise HttpError(503, "飞书学历证明附件暂不可用") from None
        with transaction.atomic():
            latest = _verified_personnel_source(person_id, require_bound_source=True, lock=True)
            require_same_person()
            latest_files = (
                _personnel_attachments(latest["fields"].get(source_name)) if latest else {}
            )
            if (
                not latest
                or latest["source_record_id"] != source["source_record_id"]
                or latest["mapping_digest"] != source["mapping_digest"]
                or latest_files.get(fingerprint) != (filename, token)
            ):
                raise HttpError(409, "附件已变更，请刷新人员详情")
            return {"content": data, "name": filename}

    raise HttpError(404, "未找到学历证明附件")


@sensitive_variables()
def refresh_personnel_source(actor, person_id, *, transport=None):
    person = _person(actor, person_id)
    attempted_at = timezone.now()
    mapping_digest = _mapping_digest()

    def require_current_binding():
        current = _person(actor, person_id)
        if (
            _person_binding(current) != _person_binding(person)
            or _mapping_digest() != mapping_digest
        ):
            raise HttpError(409, "人员身份或资料来源已变更，请重新读取")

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
            problems = list(getattr(exc, "problems", ()))
            logger.warning(
                "personnel_source_refresh_failed person_id=%s reason=%s problems=%r",
                person_id,
                reason,
                problems,
            )
    with transaction.atomic():
        from modules.organization.services import lock_structure_mutation

        lock_structure_mutation()
        row, _ = FeishuPersonnelSourceSnapshot.objects.select_for_update().get_or_create(
            person=person,
            source=SOURCE,
            defaults={
                "employee_no_snapshot": person.employee_no or "UNKNOWN",
                "last_attempt_at": attempted_at,
            },
        )
        require_current_binding()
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
            _sync_person_fields_from_snapshots([(person, row.snapshot)], now=attempted_at)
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
    require_current_binding()
    return _projection(actor, person_id)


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


SYNC_ERROR_MESSAGE_LIMIT = 256  # HrBackgroundSyncJob.error_message 的长度


def _problem_summary(problems, prefix):
    """列问题摘要接在 prefix 之后，整条不超过后台任务能保存的长度；超出部分以日志为准。"""
    if not problems:
        return ""
    head = f"（共 {len(problems)} 处："
    tail = "）"
    more = "…，完整列表见同步日志"
    room = SYNC_ERROR_MESSAGE_LIMIT - len(prefix) - len(head) - len(tail)
    if room <= 0:
        return ""
    text = "；".join(problems)
    if len(text) <= room:
        return head + text + tail
    if room <= len(more):
        return ""
    text = text[: room - len(more)].rstrip("；") + more
    return head + text + tail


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
        # 列对不上时带出列名（表结构信息），手工同步的报错与定时任务日志都能直接看到原因。
        problems = list(getattr(exc, "problems", ()))
        logger.warning(
            "personnel_source_sync_failed reason=%s manual=%s problems=%r",
            reason,
            actor is not None,
            problems,
        )
        if actor is not None:
            prefix = f"飞书人员主库读取失败：{reason}"
            raise HttpError(503, prefix + _problem_summary(problems, prefix)) from None
        return {
            "state": "failed",
            "reason": reason,
            "field_problems": problems,
            "total_people": 0,
            "source_records": 0,
            "synced": 0,
            "unmatched": 0,
            "ambiguous": 0,
            "synced_at": attempted_at,
        }
    people = list(
        people_qs.only(
            "pk",
            "employee_no",
            "hire_date",
            "probation_start_date",
            "employment_type",
            "probation_status",
        ).order_by("pk")
    )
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
    matched_person_snapshots = []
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
        matched_person_snapshots.append((person, safe_snapshot))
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
    # 人员字段回填单独一个短事务，只在这里取组织结构锁：回填看到的当前任职不会与 HR 任职
    # 变更交错，也不必在改写上千条快照期间一直占着全局结构锁。回填幂等，失败时下次重做。
    if matched_person_snapshots or actor is not None:
        with transaction.atomic():
            from modules.organization.services import lock_structure_mutation

            lock_structure_mutation()
            # 只用本次写入、仍可用且工号未换绑的最新快照：跳过较新单人刷新或换绑。
            still_current = (
                set(
                    FeishuPersonnelSourceSnapshot.objects.filter(
                        source=SOURCE,
                        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
                        person_id__in=[person.pk for person, _ in matched_person_snapshots],
                        last_attempt_at=attempted_at,
                        last_success_at=attempted_at,
                        employee_no_snapshot=F("person__employee_no"),
                    ).values_list("person_id", flat=True)
                )
                if matched_person_snapshots
                else set()
            )
            _sync_person_fields_from_snapshots(
                [
                    (person, facts)
                    for person, facts in matched_person_snapshots
                    if person.pk in still_current
                ],
                now=attempted_at,
            )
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
