"""Authorized candidate dossier projections. Source facts never run local workflow."""

from hashlib import sha256

from django.core.exceptions import PermissionDenied

from modules.iam import services as iam

from ..candidate_fields import (
    ATTACHMENT_KEYS,
    GROUPS,
    SALARY_KEYS,
    SOURCE_FIELDS,
    canonical_snapshot,
)
from .onboarding_access import permits_material_review


def profile_permissions(actor, scope):
    attachments = scope is None and permits_material_review(actor)
    if iam.business_permissions_enabled():
        salary = (
            iam.business_permission_scope(actor, "payroll.view_current_position_costs") == "all"
        )
    else:
        salary = actor.has_perm("payroll.view_current_position_costs")
    return attachments, salary


def attachment_key(token):
    return sha256(token.encode()).hexdigest()


def visible_snapshot(snapshot, *, candidate_id, attachments, salary):
    values = canonical_snapshot(snapshot)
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


def detail_groups(candidate, row, snapshot, *, attachments, salary, onboarding):
    retained = visible_snapshot(
        candidate.details.get("source_profile", {}),
        candidate_id=candidate.pk,
        attachments=attachments,
        salary=salary,
    )
    effective = {
        **{key: value for key, value in candidate.details.items() if value is not None},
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
                "label": f"来源{label}" if key.startswith("source_") else label,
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
