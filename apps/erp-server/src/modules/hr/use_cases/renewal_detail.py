"""Field-authorized projections of the actual renewal signing snapshot."""

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.http import FileResponse
from ninja.errors import HttpError

from modules.iam import services as iam

from ..models import Person, RenewalSigningAttempt
from .onboarding_access import permits_contract_action
from .person_bank_accounts import _canonical, _full_card_number
from .renewal_policy import record_person_id, renewal_round, renewal_stage

# 续签 CLI 只公开已确认的业务字段。薪资依据摘要供员工确认当前轮次使用。
_CLI_DETAIL_FIELDS = (
    "id",
    "person_id",
    "person_name",
    "employee_no",
    "employee_type",
    "original_contract_id",
    "original_contract_number",
    "original_starts_on",
    "original_ends_on",
    "expiry_delta_days",
    "renewal_type",
    "renewal_starts_on",
    "renewal_ends_on",
    "stage",
    "assignee_name",
    "assignee_kind",
    "round_no",
    "version",
    "decision",
    "source_status",
    "salary_basis",
    "signing_attempt_state",
    "signing_issue",
    "signing_task_id",
    "pdf_url",
    "notification_issue",
    "round_history",
    "can_manage_signing",
    "can_record_manual_salary",
    "missing_items",
    "history",
    "reminders",
    "can_record_employee_decision",
    "can_record_pm_decision",
    "department_name",
    "position_name",
    "work_location",
    "manager_name",
    "contract_affiliation",
    "signing_company",
    "employee_decision",
    "employee_decided_at",
    "pm_decision",
    "pm_name",
    "pm_decided_at",
    "signing_task_status",
    "contract_number",
    "new_contract_id",
    "replacement_effective_on",
    "replacement_status",
    "contract_completed_at",
    "file_state",
    "discovery_state",
    "discovery_issues",
    "initial_reminder_at",
    "original_contract_url",
)
_CLI_NOTICE_FIELDS = (
    "id",
    "recipient_role",
    "recipient_id",
    "state",
    "scheduled_for",
    "sent_at",
    "attempts",
    "issue",
    "reasons",
)
_CLI_SIGNING_FIELDS = {
    ("gender", "性别"),
    ("school", "学校"),
    ("major", "专业"),
    ("position", "岗位"),
    ("source.姓名", "姓名"),
    ("source.性别", "性别"),
    ("source.学校", "学校"),
    ("source.专业", "专业"),
    ("source.工作地点", "工作地点"),
    ("source.岗位名称", "岗位名称"),
    ("source.部门", "部门"),
}


def _notice_history(events):
    return [
        {
            key: event[key]
            for key in ("state", "at", "attempt", "issue")
            if key in event and isinstance(event[key], (str, int))
        }
        for event in events or []
        if isinstance(event, dict)
    ]


def restricted_renewal_detail(detail):
    """从已按操作者授权的 Web 详情生成 HR 和审批 CLI 共用的只读投影。"""
    data = detail.model_dump(mode="python") if hasattr(detail, "model_dump") else detail
    result = {key: data[key] for key in _CLI_DETAIL_FIELDS if key in data}
    result.update(salary_amount=None, salary_unit=None, salary_captured_at=None, salary_issue=None)
    result["signing_fields"] = []
    for field in data.get("signing_fields", []):
        key, label = field["key"], field["label"]
        redacted = field.get("redacted", True) or (key, label) not in _CLI_SIGNING_FIELDS
        result["signing_fields"].append(
            {
                "key": key,
                "label": label,
                "value": None if redacted else field["value"],
                "redacted": redacted,
            }
        )
    result["notifications"] = [
        {
            **{key: notice[key] for key in _CLI_NOTICE_FIELDS if key in notice},
            "delivery_history": _notice_history(notice.get("delivery_history")),
        }
        for notice in data.get("notifications", [])
    ]
    return result


def _can_view_sensitive_profile(actor, person_id):
    try:
        scope = iam.business_object_scope(actor, "hr.view_person_sensitive_profile")
        return Person.objects.filter(scope.people_filter(), pk=person_id).exists()
    except PermissionDenied:
        return False


def can_read_renewal_original(actor, person_id):
    from ..services import can_access_person_sensitive_field

    return (
        permits_contract_action(actor, "hr.view_employmentcontract_original")
        and _can_view_sensitive_profile(actor, person_id)
        and can_access_person_sensitive_field(actor, person_id, "hr.view_person_salary")
        and can_access_person_sensitive_field(actor, person_id, "hr.view_person_bank_details")
    )


def execution_detail(actor, record, person):
    from ..services import can_access_person_sensitive_field

    attempt = (
        RenewalSigningAttempt.objects.select_related("contract")
        .filter(renewal=record, round_no=renewal_round(record.details), person=person)
        .first()
    )
    granular = iam.business_permissions_enabled()
    actor_person_id = iam.active_person_id(actor)
    own = actor_person_id == person.pk
    can_read_salary = own or (
        granular and can_access_person_sensitive_field(actor, person.pk, "hr.view_person_salary")
    )
    can_profile = _can_view_sensitive_profile(actor, person.pk)
    can_bank = granular and can_access_person_sensitive_field(
        actor, person.pk, "hr.view_person_bank_details"
    )
    can_mask_bank = (
        granular
        and not can_bank
        and can_access_person_sensitive_field(actor, person.pk, "hr.view_person_bank_summary")
    )
    salary = record.details.get("salary_snapshot") or {}
    salary_issue = None
    if not salary and can_read_salary and record.details.get("stage") == "待员工确认":
        from .renewal_signing_basis import current_salary

        try:
            salary = current_salary(person)
        except HttpError:
            salary_issue = "现有日薪标准或计薪单位尚未核实"
    context = attempt.snapshot.get("context", {}) if attempt else {}
    if not context:
        from .renewal_signing_basis import signing_context

        context = signing_context(person, record.details, "", require_company=False)
    fields = []
    for key, label, private, bank in (
        ("gender", "性别", False, False),
        ("identity_type", "证件类型", True, False),
        ("identity_number", "证件号码", True, False),
        ("phone", "联系电话", True, False),
        ("address", "联系地址", True, False),
        ("school", "学校", False, False),
        ("major", "专业", False, False),
        ("bank", "银行名称", False, True),
        ("bank_account", "银行账号", False, True),
        ("bank_branch", "开户行", False, True),
    ):
        allowed = (not private or can_profile) and (not bank or can_bank)
        value = context.get("materials", {}).get(key)
        if key == "bank_account" and can_mask_bank:
            number = _canonical(value)
            if _full_card_number(number):
                value, allowed = f"****{number[-4:]}", True
        fields.append(
            {
                "key": key,
                "label": label,
                "value": str(value) if allowed and value not in (None, "") else None,
                "redacted": not allowed,
            }
        )
    source = context.get("source") or {}
    for key in (
        "姓名",
        "性别",
        "人员（证照）类别",
        "身份证号",
        "联系电话",
        "联系地址",
        "学校",
        "专业",
        "工作地点",
        "岗位名称",
        "部门",
    ):
        private = key in {"身份证号", "联系电话", "联系地址", "人员（证照）类别"}
        value = source.get(key)
        fields.append(
            {
                "key": "source." + key,
                "label": key,
                "value": str(value)
                if (not private or can_profile) and value not in (None, "")
                else None,
                "redacted": private and not can_profile,
            }
        )
    notices = list(
        record.notifications.order_by("-scheduled_for", "-pk").values(
            "id",
            "recipient_role",
            "state",
            "scheduled_for",
            "sent_at",
            "attempts",
            "issue",
            "reasons",
            "recipient_id",
            "delivery_history",
        )
    )
    can_manage = permits_contract_action(actor, "hr.change_employmentcontract")
    if not can_manage:
        notices = [row for row in notices if row["recipient_id"] == actor_person_id]
    if granular:
        for notice in notices:
            notice["delivery_history"] = _notice_history(notice["delivery_history"])
    from .renewal_signing_basis import salary_basis_digest

    pdf_url = None
    if (
        attempt
        and attempt.contract
        and attempt.contract.status == "ACTIVE"
        and record_person_id(attempt.contract.details) == person.pk
        and can_read_renewal_original(actor, person.pk)
    ):
        from .local_onboarding_account import _archived_contract_path

        if _archived_contract_path(attempt.contract):
            pdf_url = f"/api/v1/hr/contract-renewals/{record.pk}/pdf"
    elif record.details.get("stage") == "已完成" and record.details.get("new_contract_id"):
        from ..models import EmploymentContract
        from .historical_contracts import _may_read_original
        from .local_onboarding_account import _archived_contract_path
        from .onboarding_access import permits_historical_contract_read

        if permits_historical_contract_read(actor):
            contract = EmploymentContract.objects.filter(
                pk=record.details["new_contract_id"],
                status="ACTIVE",
                details__source="hr_historical_material",
                details__person_id=person.pk,
            ).first()
            if (
                contract
                and _may_read_original(actor, contract, person.pk)
                and _archived_contract_path(contract)
            ):
                pdf_url = f"/api/v1/hr/historical-contracts/{contract.pk}/pdf?download=false"

    return {
        "salary_basis": salary_basis_digest(salary) if salary and own else None,
        "salary_amount": salary.get("amount") if can_read_salary else None,
        "salary_unit": salary.get("unit") if can_read_salary else None,
        "salary_captured_at": salary.get("captured_at") if can_read_salary else None,
        "salary_issue": salary_issue,
        "signing_fields": fields,
        "signing_attempt_state": attempt.state if attempt else None,
        "signing_issue": attempt.issue if attempt else record.details.get("signing_issue"),
        "signing_task_id": attempt.task_id if attempt else None,
        "signing_company": record.details.get("signing_company"),
        "contract_affiliation": record.details.get("contract_affiliation")
        or context.get("config", {}).get("signing_company"),
        "pdf_url": pdf_url,
        "notifications": notices,
        "notification_issue": record.details.get("notification_issue"),
        "round_history": [
            {
                key: item.get(key)
                for key in (
                    "round_no",
                    "stage",
                    "employee_decision",
                    "pm_decision",
                    "reason",
                    "restarted_at",
                )
            }
            for item in record.details.get("round_history", [])
            if isinstance(item, dict)
        ],
        "can_manage_signing": can_manage
        and record.details.get("stage") in {"待发放合同", "签署中", "已完成"},
        "can_record_manual_salary": granular
        and can_manage
        and renewal_stage(record.details) in {"待人事办理", "人事办理中"}
        and permits_contract_action(actor, "hr.view_employmentcontract_original")
        and can_access_person_sensitive_field(actor, person.pk, "hr.record_renewal_salary"),
    }


def renewal_pdf(actor, renewal_id, *, download=False, contract_id=None):
    from ..models import ContractRenewal
    from .contract_renewals import _visible_people
    from .local_onboarding_account import _archived_contract_path

    if not permits_contract_action(actor, "hr.view_employmentcontract_original") or (
        download and not permits_contract_action(actor, "hr.export_employmentcontracts")
    ):
        raise PermissionDenied
    record = ContractRenewal.objects.filter(pk=renewal_id).first()
    person_id = record_person_id(record.details) if record else None
    if person_id is None or not _visible_people(actor).filter(pk=person_id).exists():
        raise HttpError(404, "未找到可查看的续签合同")
    if not can_read_renewal_original(actor, person_id):
        raise PermissionDenied
    attempts = RenewalSigningAttempt.objects.select_related("contract").filter(
        renewal=record, person_id=person_id
    )
    attempt = (
        attempts.filter(contract_id=contract_id)
        if contract_id
        else attempts.filter(round_no=renewal_round(record.details))
    ).first()
    path = (
        _archived_contract_path(attempt.contract)
        if attempt
        and attempt.contract
        and attempt.contract.status == "ACTIVE"
        and record_person_id(attempt.contract.details) == person_id
        else None
    )
    if not path:
        raise HttpError(404, "本次合同文件尚未归档")
    try:
        stream = default_storage.open(path, "rb")
    except FileNotFoundError:
        raise HttpError(404, "归档文件暂不可用") from None
    response = FileResponse(
        stream,
        as_attachment=download,
        filename=f"renewal-{record.pk}.pdf",
        content_type="application/pdf",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


def renewal_contract_pdf(actor, contract_id, *, download=False):
    attempt = RenewalSigningAttempt.objects.filter(contract_id=contract_id).first()
    if attempt is None:
        raise HttpError(404, "未找到对应的续签合同原件")
    return renewal_pdf(actor, attempt.renewal_id, download=download, contract_id=contract_id)
