"""Normalize the confirmed self-service approval form, preserving selected groups only."""

import re
from datetime import datetime
from urllib.parse import unquote, urlsplit

from django.views.decorators.debug import sensitive_variables

from ..feishu.approval_field_mapping import MAPPINGS
from ..feishu.approval_subject import ApprovalSubjectError
from ..feishu.finance_approval_attachments import attachment_reference, validated_url

KIND = "PERSONAL_INFO_CHANGE"
EDUCATION_FIELD = "enrollment_proof"
BANK_FIELD = "bank_card_pdf"
GROUPS = {
    "联系方式": ("phone", "address"),
    "联系方式变更": ("phone", "address"),
    "联系电话": ("phone",),
    "联系电话变更": ("phone",),
    "联系地址": ("address",),
    "联系地址变更": ("address",),
    "紧急联系人": ("emergency_name", "emergency_relationship", "emergency_phone"),
    "紧急联系人变更": ("emergency_name", "emergency_relationship", "emergency_phone"),
    "毕业院校": ("school", "graduation", "major", "education", EDUCATION_FIELD),
    "毕业院校变更": ("school", "graduation", "major", "education", EDUCATION_FIELD),
    "银行卡": ("bank_name", "bank_branch", "bank_account", BANK_FIELD),
    "银行卡变更": ("bank_name", "bank_branch", "bank_account", BANK_FIELD),
}
CONTROLS = {
    "graduation": "graduation_month",
    "emergency_name": "emergency_contact",
    "emergency_relationship": "emergency_relation",
}


def current_mapping():
    return MAPPINGS[KIND]


def _values(detail):
    names = {widget: key for key, widget in current_mapping().fields.items()}
    return {names[c["id"]]: c.get("value") for c in detail.controls if c["id"] in names}


@sensitive_variables()
def approval_files(detail, name):
    files = _values(detail).get(name)
    if files is None or files == "":
        return {}
    if not isinstance(files, list) or len(files) > 20:
        raise ApprovalSubjectError("personal_info_attachment_invalid")
    result = {}
    for value in files:
        try:
            reference = attachment_reference(value)
        except ValueError:
            raise ApprovalSubjectError("personal_info_attachment_invalid") from None
        # Retain opaque Feishu file IDs too. Unavailable originals remain pending/failed.
        result[reference] = value
    return result


def file_name(value):
    try:
        path = urlsplit(validated_url(value)).path
    except ValueError:
        return "飞书审批附件"
    name = unquote(path.rsplit("/", 1)[-1]).replace("/", "_").replace("\\", "_")
    return " ".join(name.splitlines())[:255] if "." in name else "飞书审批附件"


@sensitive_variables()
def approved_payload(detail):
    raw = _values(detail)
    groups = raw.get("change_types")
    if (
        not isinstance(groups, list)
        or not groups
        or any(not isinstance(group, str) for group in groups)
    ):
        raise ApprovalSubjectError("personal_info_change_types_invalid")
    normalized_groups = [group.strip() for group in groups]
    if any(group not in GROUPS for group in normalized_groups):
        raise ApprovalSubjectError("personal_info_change_types_invalid")
    selected = {key for group in normalized_groups for key in GROUPS[group]}
    values, bank, files = {}, {}, {}
    for key in sorted(selected):
        if key in (EDUCATION_FIELD, BANK_FIELD):
            attachments = approval_files(detail, key)
            if attachments:
                files[key] = attachments
            continue
        value = raw.get(CONTROLS.get(key, key))
        if value is None or value == "":
            if key.startswith("bank_"):
                raise ApprovalSubjectError("personal_info_bank_fields_missing")
            continue
        if not isinstance(value, str) or not value.strip() or len(value) > 300:
            raise ApprovalSubjectError("personal_info_field_invalid")
        value = value.strip()
        if key == "graduation":
            try:
                value = datetime.fromisoformat(value).strftime("%Y-%m")
            except ValueError:
                if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", value):
                    raise ApprovalSubjectError("personal_info_graduation_invalid") from None
        if key.startswith("bank_"):
            limit = {"bank_name": 200, "bank_branch": 300, "bank_account": 32}[key]
            if len(value) > limit:
                raise ApprovalSubjectError("personal_info_bank_fields_invalid")
            bank[key] = value
        else:
            values[key] = value
    if any(
        not (set(GROUPS[group]) & (values.keys() | bank.keys() | files.keys()))
        for group in normalized_groups
    ):
        raise ApprovalSubjectError("personal_info_selected_fields_missing")
    return values, bank, files
