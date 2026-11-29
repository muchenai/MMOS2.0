"""Field-authorized projections of the actual renewal signing snapshot."""

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.http import FileResponse
from ninja.errors import HttpError

from modules.iam import services as iam

from ..models import Person, RenewalSigningAttempt
from .onboarding_access import permits_contract_action
from .renewal_policy import record_person_id, renewal_round


def _scope(actor, code, person_id):
    try:
        if code in {"annotation.view_bank_accounts", "payroll.view_current_position_costs"}:
            return iam.business_permission_scope(actor, code) == "all"
        return Person.objects.filter(
            iam.business_object_scope(actor, code).people_filter(), pk=person_id
        ).exists()
    except PermissionDenied:
        return False


def can_read_renewal_original(actor, person_id):
    return permits_contract_action(actor, "hr.view_employmentcontract_original") and all(
        _scope(actor, code, person_id)
        for code in (
            "hr.view_person_sensitive_profile",
            "annotation.view_bank_accounts",
            "payroll.view_current_position_costs",
        )
    )


def execution_detail(actor, record, person):
    attempt = (
        RenewalSigningAttempt.objects.select_related("contract")
        .filter(renewal=record, round_no=renewal_round(record.details))
        .first()
    )
    own = iam.active_person_id(actor) == person.pk
    can_payroll = own or _scope(actor, "payroll.view_current_position_costs", person.pk)
    can_profile = _scope(actor, "hr.view_person_sensitive_profile", person.pk)
    can_bank = _scope(actor, "annotation.view_bank_accounts", person.pk)
    salary = record.details.get("salary_snapshot") or {}
    salary_issue = None
    if not salary and can_payroll and record.details.get("stage") == "待员工确认":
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
        notices = [row for row in notices if row["recipient_id"] == iam.active_person_id(actor)]
    from .renewal_signing_basis import salary_basis_digest

    pdf_url = None
    if attempt and attempt.contract and can_read_renewal_original(actor, person.pk):
        from .local_onboarding_account import _archived_contract_path

        if _archived_contract_path(attempt.contract):
            pdf_url = f"/api/v1/hr/contract-renewals/{record.pk}/pdf"
    elif record.details.get("stage") == "已完成" and record.details.get("new_contract_id"):
        from ..models import EmploymentContract
        from .local_onboarding_account import _archived_contract_path
        from .onboarding_access import permits_historical_contract_read

        if permits_historical_contract_read(actor) and permits_contract_action(
            actor, "hr.view_employmentcontract_original"
        ):
            contract = EmploymentContract.objects.filter(
                pk=record.details["new_contract_id"],
                status="ACTIVE",
                details__source="hr_historical_material",
                details__person_id=person.pk,
            ).first()
            if contract and _archived_contract_path(contract):
                pdf_url = f"/api/v1/hr/historical-contracts/{contract.pk}/pdf?download=false"

    return {
        "salary_basis": salary_basis_digest(salary) if salary and own else None,
        "salary_amount": salary.get("amount") if can_payroll else None,
        "salary_unit": salary.get("unit") if can_payroll else None,
        "salary_captured_at": salary.get("captured_at") if can_payroll else None,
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
        "can_record_manual_salary": can_manage
        and _scope(actor, "payroll.view_current_position_costs", person.pk),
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
    if (
        record is None
        or not _visible_people(actor).filter(pk=record_person_id(record.details)).exists()
    ):
        raise HttpError(404, "未找到可查看的续签合同")
    if not can_read_renewal_original(actor, record_person_id(record.details)):
        raise PermissionDenied
    attempts = RenewalSigningAttempt.objects.select_related("contract").filter(renewal=record)
    attempt = (
        attempts.filter(contract_id=contract_id)
        if contract_id
        else attempts.filter(round_no=renewal_round(record.details))
    ).first()
    path = (
        _archived_contract_path(attempt.contract)
        if attempt and attempt.contract and attempt.contract.status == "ACTIVE"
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
