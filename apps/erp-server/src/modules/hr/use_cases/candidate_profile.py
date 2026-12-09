"""Authorized candidate dossier projections. Source facts never run local workflow."""

from hashlib import sha256

from django.core.exceptions import PermissionDenied

from ..candidate_fields import (
    ATTACHMENT_KEYS,
    GROUPS,
    SALARY_KEYS,
    SOURCE_FIELDS,
    canonical_snapshot,
)
from ..models import OnboardingMaterialReceipt
from .formal_candidate_intake import CANDIDATE_FIELDS, SOURCE_VERSION_CONFLICT
from .onboarding_registration_receipts import RECEIPT, original_registered_person


def salary_source_matches(candidate, snapshot):
    return (
        isinstance(snapshot, dict)
        and all(
            isinstance(snapshot.get(key), str)
            and snapshot[key].strip()
            and snapshot[key] == candidate.details.get(key)
            for key in ("name", "recruitment_number")
        )
        and snapshot.get("legacy_employee_no") in (None, "", candidate.details.get("employee_no"))
    )


def candidate_salary_person_id(actor, candidate):
    """Resolve the registered salary subject within the actor's current granular scope."""
    from ..services import can_access_person_sensitive_field

    # The admission receipt binds both objects. Source text and an allocated number can
    # exist before registration and cannot identify the subject of a salary permission.
    bindings = list(
        OnboardingMaterialReceipt.objects.filter(candidate=candidate, bound_person__isnull=False)
        .select_related("onboarding", "bound_person")
        .order_by("pk")[:2]
    )
    if len(bindings) != 1:
        return None
    receipt = bindings[0]
    case = receipt.onboarding
    if (
        receipt.match_status != OnboardingMaterialReceipt.MatchStatus.MATCHED
        or receipt.match_issue
        or case is None
        or case.person_id != receipt.bound_person_id
        or str(case.details.get("local_training_candidate_id")) != str(candidate.pk)
    ):
        return None
    source = getattr(candidate, "formal_source", None)
    if source is not None:
        registration = case.details.get(RECEIPT)
        if (
            source.disposition != "internal"
            or source.read_issue == SOURCE_VERSION_CONFLICT
            or "candidate_identity_conflict" in source.issues
            or candidate.source_key != f"feishu-candidate:{source.source}:{source.record_id}"
            or case.details.get("formal_candidate_source") != candidate.source_key
            or candidate.details.get("employee_no") != case.details.get("employee_no")
            or candidate.details.get("name") != receipt.bound_person.name
            or candidate.details.get("recruitment_number") != receipt.recruitment_number
            or not salary_source_matches(candidate, source.snapshot)
            or not isinstance(registration, dict)
            or registration.get("state") != "registered"
            or registration.get("receipt_id") != receipt.pk
            or original_registered_person(case) != case.person_id
        ):
            return None
    elif not (
        not case.details.get("formal_candidate_source")
        and case.details.get("local_registered_at")
        and candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id")
        == case.pk
    ):
        return None
    if can_access_person_sensitive_field(actor, case.person_id, "hr.view_person_salary"):
        return case.person_id
    return None


def attachment_key(token):
    return sha256(token.encode()).hexdigest()


def _source_value(value, *, attachment):
    if isinstance(value, list):
        return [_source_value(item, attachment=attachment) for item in value]
    if not isinstance(value, dict):
        return value
    # Structured source fields carry people, links, or file descriptors. Historical JSON
    # can contain extra properties at any of these levels.
    keys = ("name", "type", "file_token") if attachment else ("id", "name", "text", "link", "type")
    result = {key: value[key] for key in keys if isinstance(value.get(key), str)}
    if type(value.get("size")) is int:
        result["size"] = value["size"]
    if not attachment and isinstance(value.get("linked_record_ids"), list):
        result["linked_record_ids"] = [
            key for key in value["linked_record_ids"] if isinstance(key, str)
        ]
    return result or None


def visible_snapshot(snapshot, *, candidate_id, attachments, salary, granular):
    values = canonical_snapshot(snapshot)
    if granular:
        values = {
            key: _source_value(value, attachment=key in ATTACHMENT_KEYS)
            for key, value in values.items()
            if key in CANDIDATE_FIELDS
            and (key not in ATTACHMENT_KEYS or value is None or isinstance(value, list))
        }
    for key in SALARY_KEYS:
        if not salary:
            values.pop(key, None)
    for key in ATTACHMENT_KEYS:
        files = values.get(key)
        if not attachments:
            values.pop(key, None)
        elif isinstance(files, list):
            values[key] = [
                {
                    "name": item.get("name") or "附件",
                    "type": item.get("type"),
                    "size": item.get("size"),
                    "download_path": (
                        f"/api/v1/hr/candidates/{candidate_id}/attachments/{key}/"
                        f"{attachment_key(item['file_token'])}"
                    )
                    if item.get("file_token")
                    else None,
                }
                for item in files
                if isinstance(item, dict)
            ]
    return values


def onboarding_summary(actor, candidate, row):
    if not row["has_onboarding"]:
        reasons = {
            "number_missing": "招聘编号缺失，待来源核对",
            "number_unverified": "招聘编号待核验",
            "number_duplicate": "招聘编号重复，待来源核对",
            "onboarding_conflict": "入职清单关联待核对",
        }
        return {
            "status": "未生成",
            "summary": reasons.get(row["onboarding_link_issue"]),
            "person_id": None,
        }
    if not row["onboarding_id"]:
        return {"status": "已关联", "summary": "办理详情需入职清单查看权限", "person_id": None}
    from .local_onboarding_account import list_local_onboarding_accounts

    try:
        cases = list_local_onboarding_accounts(actor, onboarding_id=row["onboarding_id"])
    except PermissionDenied:
        cases = []
    if not cases or cases[0]["candidate_id"] != candidate.pk:
        return {"status": "待核对", "summary": "入职关联或查看范围待核对", "person_id": None}
    case = cases[0]
    if case.get("training_terminated_at") or case.get("exit", {}).get("state") == "terminated":
        status = "已终止"
    elif case["registration_completed"]:
        status = "已完成" if case["contract_status"] == "signed" else "待签合同"
    else:
        status = "办理中"
    person_id = case.get("formal_registration", {}).get("person_id")
    return {
        "status": status,
        "summary": {
            "hiring_intent": case.get("hiring_intent"),
            "account": case["account"]["status"],
            "contract": case["contract_status"],
            "materials": case.get("material_check", {}).get("state"),
            "registration": case["registration_completed"],
        },
        "person_id": person_id,
    }


DETAIL_FIELD_LABEL_OVERRIDES = {
    "source": "招聘渠道",
}


def detail_groups(candidate, row, snapshot, *, attachments, salary, onboarding, granular):
    profile = candidate.details.get("source_profile", {})
    retained = visible_snapshot(
        profile,
        candidate_id=candidate.pk,
        attachments=attachments,
        granular=granular,
        salary=salary
        and (not granular or not row["formal"] or salary_source_matches(candidate, profile)),
    )
    local_fields = candidate.details
    if granular:
        # Formal salary facts come from the verified record or its retained source profile.
        local_fields = visible_snapshot(
            local_fields,
            candidate_id=candidate.pk,
            attachments=attachments,
            granular=granular,
            salary=salary and not row["formal"],
        )
    effective = {
        **{key: value for key, value in local_fields.items() if value is not None},
        **retained,
        **{key: value for key, value in snapshot.items() if value not in (None, "", [])},
        "name": row["name"],
        "recruitment_number": row["recruitment_number"],
        "first_day_status": row["first_day_status"],
        "training_result": row["training_result"],
    }
    grouped = {key: [] for key, _ in GROUPS}
    for key, label, group in SOURCE_FIELDS:
        redacted = (key in ATTACHMENT_KEYS and not attachments) or (
            key in SALARY_KEYS and not salary
        )
        current = None if redacted else effective.get(key)
        original = None if redacted else snapshot.get(key)
        grouped[group].append(
            {
                "key": key,
                "label": DETAIL_FIELD_LABEL_OVERRIDES.get(key, label),
                "value": current,
                "source_value": original,
                "redacted": redacted,
                "source_field": True,
            }
        )
    grouped["basic"] = [
        {
            "key": "source_system",
            "label": "来源系统",
            "value": "MMOS1" if row["formal"] else "历史副本",
        },
        {"key": "source_record_id", "label": "源记录标识", "value": row["source_record_id"]},
        {"key": "employee_no", "label": "员工编号", "value": row["employee_no"]},
        *grouped["basic"],
    ]
    phase = (
        "评定结果"
        if row["day_two_outcome"]
        or row.get("day_three_outcome")
        or row["day_one_outcome"] == "eliminated"
        else ("次日评定" if row["day_one_passed"] else "首日评定")
    )
    if row.get("training_flow") == "project_v1":
        period = row.get("project_training")
        phase = "已放弃培训" if row.get("first_day_status") == "岗前培训中放弃" else "待签退"
        if period:
            phase = {
                "training": "逾期未评定" if period["overdue"] else "项目培训中",
                "passed": "通过",
                "eliminated": "淘汰",
            }[period["state"]]
            grouped["training"].extend(
                [
                    {
                        "key": "locked_training_days",
                        "label": "本次培训工作日天数",
                        "value": period["locked_days"],
                    },
                    {
                        "key": "training_deadline",
                        "label": "评定截止日期",
                        "value": str(period["deadline_on"]) if period["deadline_on"] else None,
                    },
                ]
            )
    grouped["training"].extend(
        [
            {"key": "training_stage", "label": "培训阶段", "value": phase},
            {"key": "subsidy_days", "label": "本地补贴天数", "value": row["subsidy_days"]},
            {"key": "subsidy_amount", "label": "本地应发金额", "value": row["subsidy_amount"]},
        ]
    )
    grouped["onboarding"] = [
        {"key": "onboarding_status", "label": "入职清单状态", "value": onboarding["status"]},
        {"key": "onboarding_summary", "label": "办理摘要", "value": onboarding["summary"]},
        {"key": "person_link", "label": "主库关联", "value": onboarding["person_id"]},
        *grouped["onboarding"],
    ]
    return [{"key": key, "label": label, "fields": grouped[key]} for key, label in GROUPS]
