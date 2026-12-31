"""查询培训生成的入职清单并保存人事办理信息。"""

import json
import re
from collections import defaultdict
from datetime import date
from itertools import islice
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.http import FileResponse, Http404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import company_department_valid
from modules.integration import services as integration_services
from modules.organization import services as organization_services
from modules.organization.models import Organization, Position

from ..contract_execution_policy import contract_execution
from ..material_intake_form import saved_material_check
from ..models import (
    EmploymentContract,
    OnboardingAnomaly,
    OnboardingMaterialIntake,
    PendingOnboarding,
    Person,
)
from ..onboarding_policy import (
    ActivationTimeout,
    ContractSigningEvidence,
    ContractSigningStatus,
    OnboardingEvidence,
    account_activation_timeout,
    onboarding_blockers,
    resolve_contract_signing_status,
)
from .candidate_numbers import claim_person_number
from .candidate_sample_supplement import _authorize, lock_local_candidate_updates
from .candidate_training import (
    _is_formal,
    _local_candidates,
    _training_schedule,
    _training_scope,
    _within_training_scope,
    recruitment_number_verified,
    training_candidates_in_scope,
)
from .employment_types import (
    contract_template_blocker,
    normalize_onboarding_employment_type,
    resolve_contract_type,
)
from .onboarding_access import (
    onboarding_case_scope,
    onboarding_simulation_enabled,
    permits_contract_action,
    permits_contract_template_action,
    permits_material_review,
    permits_onboarding_action,
    person_status_scope,
    require_onboarding_simulation,
    require_pending_person_status_change,
)


@transaction.atomic
def record_local_account_result(actor, onboarding_id, *, account_id, activated=False):
    """按同一入职清单处理创建和激活回执，保留首次成功时间。"""
    require_onboarding_simulation()
    if not account_id or len(account_id) > 128:
        raise HttpError(400, "账号标识无效")
    onboarding = _lock_local_onboarding(actor, onboarding_id)
    _require_sample_case(onboarding)

    # 旧清单没有账号状态时，从待开通开始处理。
    previous = onboarding.details.get("local_account", {"status": "pending"})
    known_id = previous.get("account_id")
    if known_id and known_id != account_id:
        raise HttpError(409, "账号标识与已记录的账号不一致")
    if activated and not known_id:
        raise HttpError(409, "须先记录账号创建成功")
    status = previous["status"]
    if status == "activated" or (status == "created" and not activated):
        return previous

    now = timezone.now().isoformat()
    account = {
        **previous,
        "account_id": account_id,
        "status": "activated" if activated else "created",
    }
    account["activated_at" if activated else "created_at"] = now
    onboarding.details = {**onboarding.details, "local_account": account}
    onboarding.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="onboarding.local_account_result",
        object_type="pending_onboarding",
        object_id=onboarding.pk,
        after={"account_status": account["status"]},
    )
    return account


def _onboarding_account(row):
    account = {"status": "pending"}
    formal = bool(row.details.get("formal_candidate_source"))
    if not formal and onboarding_simulation_enabled():
        account.update(row.details.get("local_account", {}))
    evidence = row.details.get("feishu_account", {})
    if formal and evidence:
        account["status"] = "created"
        account["evidence_source"] = evidence.get("evidence_source", "existing_binding")
        account["activation_state"] = (
            evidence.get("activation_status") if evidence.get("checked_at") else "review"
        )
        account["activation_verified_at"] = evidence.get("checked_at")
        if account["activation_state"] == "review" and evidence.get("last_confirmed_at"):
            account["last_confirmed_activation_state"] = evidence.get("last_confirmed_state")
            account["last_confirmed_activation_at"] = evidence["last_confirmed_at"]
        account["activation_check"] = evidence.get("activation_timeout", "review")
    if formal and row.details.get("local_account", {}).get("abandoned_at"):
        account["abandoned_at"] = row.details["local_account"]["abandoned_at"]
    if evidence.get("created_at"):
        account = {
            **account,
            "created_at": evidence["created_at"],
            "status": "created",
            "activation_check": evidence.get("activation_timeout", "review" if formal else None),
        }
    if evidence.get("activation_status") == "activated" and evidence.get("checked_at"):
        return {
            **account,
            "status": "activated",
            "activation_verified_at": evidence["checked_at"],
        }
    return account


def _direct_contracts(rows):
    ids = {
        row.details["direct_contract_id"]
        for row in rows
        if type(row.details.get("direct_contract_id")) is int
    }
    return EmploymentContract.objects.filter(
        status="ACTIVE", details__source="fadada_direct"
    ).in_bulk(ids)


def _direct_contract_view(row, contracts):
    from .direct_onboarding_contract import RETRY_READY

    contract_id = row.details.get("direct_contract_id")
    contract = contracts.get(contract_id) if type(contract_id) is int else None
    if (
        contract is None
        or row.person_id is None
        or contract.details.get("person_id") != row.person_id
        or contract.details.get("onboarding_id") != row.pk
    ):
        return None
    facts = contract.details
    task_id = facts.get("task_id")
    signed_at = facts.get("signed_at") if task_id else None
    if (
        row.details.get("formal_candidate_source")
        and facts.get("formal_task_completed") is not True
    ):
        signed_at = None
    return {
        "id": contract.pk,
        "task_id": task_id,
        "launch_status": (
            "launched"
            if task_id
            else RETRY_READY
            if facts.get("state") == RETRY_READY
            else "needs_review"
        ),
        "contract_status": "signed" if signed_at else "unsigned" if task_id else "unknown",
        "contract_number": facts.get("contract_number") if signed_at else None,
        "signed_at": signed_at,
        "archive_status": (
            (
                "archived"
                if facts.get("pdf_path")
                else "needs_review"
                if facts.get("archive_issue")
                else "pending"
            )
            if signed_at
            else None
        ),
    }


def _preparation_facts(row):
    saved = row.details.get("hr_preparation")
    saved = saved if isinstance(saved, dict) else {}
    intent = saved.get("hiring_intent")
    if intent not in ("PENDING", "CONFIRMED", "DECLINED"):
        sample_confirmed = not row.details.get("formal_candidate_source") and row.details.get(
            "local_hiring_confirmed_at"
        )
        intent = "CONFIRMED" if sample_confirmed else "PENDING"
    return {
        "hiring_intent": intent,
        "employment_type": normalize_onboarding_employment_type(saved.get("employment_type")),
        "department_id": saved.get("department_id"),
        "position_id": saved.get("position_id"),
        "work_location_id": row.work_location_id,
        "manager_id": saved.get("manager_id"),
    }


def _suggested_employment_type(row):
    candidate_id = row.details.get("local_training_candidate_id")
    if not candidate_id:
        return None
    from ..models import Candidate

    candidate = Candidate.objects.select_related("formal_source").filter(pk=candidate_id).first()
    if candidate is None:
        return None
    raw = (candidate.details or {}).get("employment_type")
    if not raw and getattr(candidate, "formal_source", None):
        raw = (candidate.formal_source.snapshot or {}).get("employment_type")
    return normalize_onboarding_employment_type(raw)


def _direct_contract_missing(row, *, formal):
    if formal:
        block_reason = row.details.get("contract_block_reason")
        missing_type = row.details.get("contract_missing_type")
        templates = getattr(settings, "FADADA_ONBOARDING_TEMPLATE_PAYLOADS", None)
        if not block_reason and row.person_id and isinstance(templates, dict) and templates:
            person_emp = row.person.employment_type
            block_reason = contract_template_blocker(person_emp)
            if not block_reason:
                contract_type = resolve_contract_type(person_emp)
                if contract_type not in templates:
                    block_reason = "contract_template_unconfigured"
                    missing_type = contract_type
        if block_reason == "employment_type_unconfirmed":
            return ["请先在人事维护中确认用工类型后再发起合同"]
        if block_reason == "intern_type_unconfirmed":
            return ["请先区分「在校实习生」或「往届实习生」后再发起合同"]
        if block_reason == "contract_template_unconfigured":
            return [
                f"尚未配置「{missing_type}」对应的法大大入职模板"
                if missing_type
                else "尚未配置对应法大大入职模板"
            ]
        missing_fields = row.details.get("contract_missing_fields")
        if isinstance(missing_fields, list):
            fields = [
                item.get("field")
                for item in missing_fields
                if isinstance(item, dict) and item.get("field")
            ]
            if fields:
                return [f"合同模板必填字段待补齐：{'、'.join(fields)}"]
    return ["尚未取得真实签署任务"]


def _preparation_open(row, candidate_details):
    training = candidate_details.get("local_training", {}).get("day_2", {})
    return (
        row.details.get("formal_candidate_source") is not None
        and row.status == "ACTIVE"
        and row.person_id is None
        and not row.details.get("local_registered_at")
        and not row.details.get("local_exit")
        and not row.details.get("training_terminated_at")
        and not row.details.get("local_account", {}).get("abandoned_at")
        and row.details.get("feishu_account", {}).get("activation_timeout")
        != ActivationTimeout.ABANDONED
        and training.get("onboarding_id") == row.pk
        and training.get("outcome") == "passed"
        and bool(training.get("passed_date"))
    )


def _local_registration_blockers(row, *, material_complete=False):
    """按已有办理事实列出待核对条件。"""
    account = _onboarding_account(row)
    preparation = _preparation_facts(row)
    registered = bool(row.details.get("local_registered_at"))
    return onboarding_blockers(
        OnboardingEvidence(
            training_passed=bool(row.details.get("training_passed_date")),
            account_activated=account.get("status") == "activated",
            abandoned=bool(account.get("abandoned_at"))
            or account.get("activation_check") == ActivationTimeout.ABANDONED,
            hiring_confirmed=preparation["hiring_intent"] == "CONFIRMED",
            personal_data_complete=material_complete or registered,
            identity_verified=registered,
            department_confirmed=bool(preparation["department_id"]) or registered,
            position_confirmed=bool(preparation["position_id"]) or registered,
            work_location_confirmed=row.work_location_id is not None,
            manager_confirmed=bool(preparation["manager_id"]) or registered,
        )
    )


def _visible_onboarding_people(actor):
    from modules.iam.services import business_permissions_enabled, business_read_scope

    visible_people = Person.objects.none()
    if business_permissions_enabled():
        try:
            people_scope = business_read_scope(actor, "hr.view_people")
        except PermissionDenied:
            pass
        else:
            visible_people = Person.objects.filter(people_scope.people_filter())
    elif actor.is_active and actor.has_perm("hr.manage_people"):
        visible_people = Person.objects.all()
    return visible_people


def _visible_local_onboarding(actor, *, write=False, onboarding_ids=None):
    """返回当前账号可查看的本地入职记录及对应候选资料。"""
    _authorize(actor, "hr.view_pendingonboarding")
    visible_people = _visible_onboarding_people(actor)
    # 文本比较可兼容历史清单中的数字或字符串候选人标识。
    rows = (
        PendingOnboarding.objects.annotate(
            training_candidate=KeyTextTransform("local_training_candidate_id", "details")
        )
        .filter(Q(person__isnull=True) | Q(person__in=visible_people))
        .select_related("person")
        .order_by("-pk")
    )
    candidate_ids = None
    if onboarding_ids is not None:
        rows = rows.filter(pk__in=onboarding_ids)
        candidate_ids = {
            int(value)
            for value in rows.order_by().values_list("training_candidate", flat=True)
            if value
            and value.isascii()
            and value.isdigit()
            and len(value) <= 19
            and int(value) <= 2**63 - 1
        }
    candidates = {
        str(candidate.pk): candidate.details
        for candidate in training_candidates_in_scope(
            actor, write=write, candidate_ids=candidate_ids, scope=onboarding_case_scope(actor)
        )
    }
    return rows.filter(training_candidate__in=candidates.keys()), candidates


def visible_project_onboarding_case_ids(actor, case_ids):
    if not case_ids or not permits_onboarding_action(actor, "hr.view_pendingonboarding"):
        return set()
    from .onboarding_access import onboarding_enabled

    if not onboarding_enabled():
        return set()
    rows, _ = _visible_local_onboarding(actor, onboarding_ids=case_ids)
    return set(rows.values_list("pk", flat=True))


def _linked_material_check(row, submissions, *, can_review):
    if not submissions:
        return {"state": "UNLINKED"}, None
    if len(submissions) != 1:
        return {"state": "REVIEW"}, None
    intake = submissions[0]
    receipt = intake.receipt
    recruitment_number = row.details.get("recruitment_number")
    if (
        receipt.match_status != "MATCHED"
        or not recruitment_number
        or intake.recruitment_number != recruitment_number
        or receipt.recruitment_number != recruitment_number
        or str(receipt.candidate_id) != row.training_candidate
        or (receipt.bound_person_id is not None and receipt.bound_person_id != row.person_id)
    ):
        return {"state": "REVIEW"}, None
    if not can_review:
        return {"state": "SUBMITTED"}, intake
    return saved_material_check(intake), intake


_MATERIAL_CHECK_LABELS = {
    "UNLINKED": "未关联资料",
    "REVIEW": "关联待核对",
    "SUBMITTED": "已提交",
    "INCOMPLETE": "待本人补齐",
    "COMPLETE": "齐全",
}
_MATERIAL_BLOCKER_CODES = {
    "personal_data",
    "identity",
    "department",
    "position",
    "work_location",
    "manager",
}


def _prefetch_onboarding_rows(rows):
    return rows.select_related(
        "person",
        "work_location",
        "account_request",
        "training_account_exit",
    ).prefetch_related("signing_receipts")


def _onboarding_processing_status(row_dict):
    exit_info = row_dict.get("exit") or {}
    if row_dict.get("training_terminated_at") or exit_info.get("state") == "terminated":
        return "已终止"
    if exit_info.get("state") == "requires_approval":
        return "退出待审批"
    if row_dict.get("registration_completed"):
        return "已完成" if row_dict.get("contract_status") == "signed" else "待签合同"
    return "办理中"


def _onboarding_materials_status(row_dict):
    material_check = row_dict.get("material_check")
    if material_check:
        return _MATERIAL_CHECK_LABELS.get(material_check["state"], material_check["state"])
    if not row_dict.get("recruitment_link_verified"):
        return "关联待核对"
    blockers = row_dict.get("registration_blockers") or []
    return "有待核验项" if any(code in _MATERIAL_BLOCKER_CODES for code in blockers) else "齐全"


def _matches_materials_filter(row_dict, target):
    if _onboarding_materials_status(row_dict) == target:
        return True
    has_material = bool(row_dict.get("material_check") or row_dict.get("recruitment_link_verified"))
    return has_material and target in (row_dict.get("registration_blockers") or [])


@sensitive_variables()
def _serialize_local_onboarding_rows(actor, rows, candidates, *, include_heavy=True):
    if not rows:
        return []
    can_manage = permits_onboarding_action(actor, "hr.change_pendingonboarding")
    simulation_enabled = onboarding_simulation_enabled()
    case_scope = onboarding_case_scope(actor)
    has_hr_scope = case_scope is None
    has_training_scope = _training_scope(actor) is None
    can_request_exit = can_manage and has_hr_scope
    can_view_material = has_hr_scope and permits_material_review(actor)
    from modules.iam.services import business_permissions_enabled

    from .formal_onboarding_registration import may_retry_registration, registration_projection
    from .onboarding_company_account import account_request_view, can_request_account
    from .training_account_exit import training_account_exit_view
    from .training_subsidy import can_view_amount, redact_exit, subsidy_projections

    may_register = settings.HR_ONBOARDING_ENABLED and may_retry_registration(actor)
    can_open_person = business_permissions_enabled()

    preparations = {row.pk: _preparation_facts(row) for row in rows}
    prep_dept_ids = {
        facts["department_id"] for facts in preparations.values() if facts["department_id"]
    }
    prep_pos_ids = {facts["position_id"] for facts in preparations.values() if facts["position_id"]}
    prep_departments = (
        dict(
            Organization.objects.filter(pk__in=prep_dept_ids).values_list("pk", "organization_name")
        )
        if include_heavy and prep_dept_ids
        else {}
    )
    prep_positions = (
        dict(Position.objects.filter(pk__in=prep_pos_ids).values_list("pk", "position_name"))
        if include_heavy and prep_pos_ids
        else {}
    )
    anomalies_by_onboarding = defaultdict(list)
    if include_heavy:
        from django.db.models import Prefetch

        from ..models import OnboardingAnomalyDispatch
        from .onboarding_anomalies import _recipient_display_names
        from .onboarding_anomalies import _view as anomaly_view

        anomalies = list(
            OnboardingAnomaly.objects.filter(onboarding_id__in=[row.pk for row in rows])
            .select_related("recipient_user")
            .prefetch_related(
                Prefetch(
                    "dispatches",
                    queryset=OnboardingAnomalyDispatch.objects.order_by("-updated_at", "-pk"),
                    to_attr="ordered_dispatches",
                )
            )
        )
        recipient_names = _recipient_display_names(
            [anomaly.recipient_user_id for anomaly in anomalies if anomaly.recipient_user_id]
        )
        for anomaly in anomalies:
            anomalies_by_onboarding[anomaly.onboarding_id].append(
                anomaly_view(
                    anomaly,
                    person_names=recipient_names,
                    dispatches=anomaly.ordered_dispatches,
                )
            )
    subsidies = (
        subsidy_projections(
            actor, {int(row.training_candidate): candidates[row.training_candidate] for row in rows}
        )
        if include_heavy
        else {}
    )
    may_request_account = (
        include_heavy
        and can_manage
        and settings.FEISHU_ONBOARDING_ACTIVATION_ENABLED
        and can_request_account(actor)
    )
    writable_candidates = candidates
    if (
        include_heavy
        and not has_hr_scope
        and (
            (can_manage or may_register)
            and any(_preparation_open(row, candidates[row.training_candidate]) for row in rows)
        )
    ):
        writable_candidates = {
            str(candidate.pk)
            for candidate in training_candidates_in_scope(actor, write=True, scope=case_scope)
        }
    writable_training_candidates = candidates
    if (
        include_heavy
        and not has_training_scope
        and any(
            subsidy["can_retry"] and subsidy["basis"] != "confirmed_exit"
            for subsidy in subsidies.values()
        )
    ):
        writable_training_candidates = {
            str(candidate.pk) for candidate in training_candidates_in_scope(actor, write=True)
        }
    direct_contracts = _direct_contracts(rows)
    pending_person_ids = (
        {
            row.person_id
            for row in rows
            if row.person_id
            and row.details.get("local_registered_at")
            and row.person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
            and row.person.status == "ACTIVE"
        }
        if include_heavy
        else set()
    )
    writable_person_ids = (
        set(
            person_status_scope(actor)
            .filter(pk__in=pending_person_ids)
            .values_list("pk", flat=True)
        )
        if include_heavy and can_manage and simulation_enabled and pending_person_ids
        else set()
    )
    submitted = defaultdict(list)
    intakes = OnboardingMaterialIntake.objects.filter(
        submitted_at__isnull=False,
        receipt__onboarding_id__in=[row.pk for row in rows],
    ).select_related("receipt")
    if not (include_heavy and can_view_material):
        intakes = intakes.defer(
            "materials",
            "contact_overrides",
            "education_overrides",
            "personal_overrides",
            "bank_overrides",
            "attachment_paths",
        )
    for intake in intakes:
        submitted[intake.receipt.onboarding_id].append(intake)
    results = []
    project_schedules = {}
    if include_heavy:
        from ..models import ProjectTrainingEnrollment

        project_schedules = {
            str(item["candidate_id"]): item
            for item in ProjectTrainingEnrollment.objects.filter(
                candidate_id__in=candidates
            ).values("candidate_id", "locked_days", "started_on", "deadline_on", "calendar_issue")
        }
    show_exit_amount = (
        can_view_amount(actor)
        if include_heavy and any("local_exit" in row.details for row in rows)
        else False
    )
    for row in rows:
        direct = _direct_contract_view(row, direct_contracts)
        candidate = candidates[row.training_candidate]
        training = candidate.get("local_training", {})
        training_schedule = (
            None
            if not include_heavy or candidate.get("training_flow") == "project_v1"
            else _training_schedule(candidate, training.get("schedule"))
        )
        subsidy = subsidies.get(int(row.training_candidate))
        material_check, intake = _linked_material_check(
            row, submitted[row.pk], can_review=include_heavy and can_view_material
        )
        formal = bool(row.details.get("formal_candidate_source"))
        row_simulation = simulation_enabled and not formal
        can_manage_row = can_manage and row.status == "ACTIVE" and "local_exit" not in row.details
        hiring_intent = preparations[row.pk]["hiring_intent"]
        prep = preparations[row.pk]
        can_prepare = (
            include_heavy
            and settings.HR_ONBOARDING_ENABLED
            and can_manage_row
            and row.training_candidate in writable_candidates
            and _preparation_open(row, candidate)
        )
        contract_status = "unknown"
        contract_launch = {
            "status": "pending",
            "task_id": None,
            "missing": _direct_contract_missing(row, formal=formal) if include_heavy else [],
        }
        if direct:
            contract_status = direct["contract_status"]
            contract_launch = {
                "status": direct["launch_status"],
                "task_id": direct["task_id"],
                "missing": [],
            }
        elif row_simulation:
            contract_status = row.details.get("local_contract_status", "unknown")
            contract_launch = _contract_launch_summary(row) if include_heavy else contract_launch
        signing_receipt = getattr(row, "signing_receipt", None) if formal else None
        if (
            signing_receipt
            and signing_receipt.candidate_source_key == row.details.get("formal_candidate_source")
            and signing_receipt.employee_no == row.details.get("employee_no")
            and signing_receipt.recruitment_number == row.details.get("recruitment_number")
            and (
                not direct
                or direct["task_id"] == signing_receipt.task_id
                or signing_receipt.applied_at
            )
        ):
            if contract_status != "signed":
                contract_status = (
                    signing_receipt.state
                    if (
                        not row.person_id
                        or signing_receipt.state != "signed"
                        or signing_receipt.applied_at
                    )
                    else "unknown"
                )
            contract_launch = {
                "status": "launched",
                "task_id": signing_receipt.task_id,
                "missing": [],
            }
        else:
            signing_receipt = None
        if "local_exit" in row.details:
            exit_payload = (
                {
                    "exit": redact_exit(
                        actor, row.details["local_exit"], show_amount=show_exit_amount
                    )
                }
                if include_heavy
                else {"exit": {"state": row.details["local_exit"].get("state")}}
            )
        elif can_request_exit and row.status == "ACTIVE" and row.person_id is None:
            exit_payload = {"can_request_exit": True}
        else:
            exit_payload = {}
        results.append(
            {
                "id": row.pk,
                "anomalies": anomalies_by_onboarding[row.pk],
                "candidate_id": int(row.training_candidate),
                "recruitment_number": row.details.get("recruitment_number"),
                "training_passed_date": row.details.get("training_passed_date"),
                "person_name": row.person.name if row.person_id else candidate.get("name"),
                "employee_no": row.person.employee_no
                if row.person_id
                else candidate.get("employee_no"),
                "project": candidate.get("project"),
                # Candidate snapshots are already filtered by _visible_local_onboarding,
                # so these recruitment-source fields do not widen the data scope.
                "recruiter": candidate.get("recruiter"),
                "role": prep_positions.get(prep["position_id"]) or candidate.get("role"),
                "work_location": (
                    row.work_location.name if row.work_location_id and row.work_location else None
                )
                or candidate.get("work_location"),
                "department": (
                    prep_departments.get(prep["department_id"]) or candidate.get("department")
                ),
                "arrival_date": candidate.get("arrival_date"),
                "training_schedule": training_schedule,
                **(
                    {"project_training_schedule": project_schedules[row.training_candidate]}
                    if row.training_candidate in project_schedules
                    else {}
                ),
                "hiring_confirmed": hiring_intent == "CONFIRMED",
                "hiring_intent": hiring_intent if formal else None,
                "can_prepare": can_prepare,
                **(
                    {"account_request": account_request_view(row.account_request)}
                    if include_heavy and formal and hasattr(row, "account_request")
                    else {}
                ),
                **(
                    {"can_request_account": True}
                    if include_heavy
                    and formal
                    and may_request_account
                    and can_manage_row
                    and row.training_candidate in writable_candidates
                    and (
                        row.details.get("feishu_account")
                        or can_prepare
                        and (
                            settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED
                            or hasattr(row, "account_request")
                            and row.account_request.sent_at
                        )
                    )
                    and not row.details.get("training_terminated_at")
                    else {}
                ),
                "account": _onboarding_account(row),
                "contract_status": contract_status,
                "contract_launch": contract_launch,
                **(
                    {"signing_table_lookup_missing": signing_receipt.lookup_missing}
                    if signing_receipt
                    else {}
                ),
                **(
                    registration_projection(
                        row,
                        candidate_details=candidate,
                        may_retry=may_register and row.training_candidate in writable_candidates,
                        can_open_person=can_open_person,
                    )
                    if formal
                    else {
                        "registration_completed": row.person_id is not None,
                        "registration_blockers": _local_registration_blockers(row),
                        "recruitment_link_verified": bool(
                            row.details.get("local_materials_verified_at")
                        ),
                    }
                ),
                "material_check": material_check,
                **(
                    {
                        "training_subsidy": {
                            **subsidy,
                            "can_retry": subsidy["can_retry"]
                            and (
                                has_hr_scope
                                if subsidy["basis"] == "confirmed_exit"
                                else (
                                    has_training_scope
                                    or row.training_candidate in writable_training_candidates
                                )
                            ),
                        }
                    }
                    if subsidy
                    else {}
                ),
                **({"material_submitted": True} if intake is not None else {}),
                **(
                    {"material_intake_id": intake.pk}
                    if include_heavy and can_view_material and intake
                    else {}
                ),
                **(
                    {"training_account_exit": training_account_exit_view(row.training_account_exit)}
                    if include_heavy and getattr(row, "training_account_exit", None)
                    else {}
                ),
                "training_terminated_at": row.details.get("training_terminated_at"),
                "training_account_followup_required": bool(
                    row.details.get("training_account_followup_required")
                ),
                **exit_payload,
                **(
                    {"can_confirm_signature": False}
                    if include_heavy
                    and row.person_id in pending_person_ids
                    and row.person_id not in writable_person_ids
                    else {}
                ),
                "can_manage": can_manage_row,
                "can_simulate": (
                    can_manage_row and row_simulation and "direct_contract_id" not in row.details
                ),
            }
        )
    return results


@sensitive_variables()
def list_local_onboarding_accounts(actor, *, person_id=None, onboarding_id=None):
    """查询本地培训生成的入职清单及账号回执。"""
    rows, candidates = _visible_local_onboarding(
        actor,
        onboarding_ids=[onboarding_id] if onboarding_id is not None else None,
    )
    if onboarding_id is not None:
        rows = rows.filter(pk=onboarding_id)
    if person_id is not None:
        rows = rows.filter(person_id=person_id)
    return _serialize_local_onboarding_rows(
        actor, list(_prefetch_onboarding_rows(rows)), candidates
    )


@sensitive_variables()
def list_local_onboarding_account_page(
    actor,
    *,
    page=1,
    page_size=20,
    q="",
    processing_status=None,
    contract_status=None,
    materials_status=None,
    project=None,
):
    """分页与服务端筛选入职清单。"""
    rows, candidates = _visible_local_onboarding(actor)
    visible_candidate_ids = set(rows.order_by().values_list("training_candidate", flat=True))
    projects = sorted(
        {
            candidates[cid]["project"].strip()
            for cid in visible_candidate_ids
            if cid in candidates
            and isinstance(candidates[cid].get("project"), str)
            and candidates[cid]["project"].strip()
        }
    )
    project_value = (project or "").strip()
    if project_value:
        matched_cids = [
            cid
            for cid in visible_candidate_ids
            if cid in candidates and candidates[cid].get("project") == project_value
        ]
        rows = rows.filter(training_candidate__in=matched_cids)
    term = (q or "").strip()
    if term:
        folded = term.casefold()
        name_cids = [
            cid
            for cid in visible_candidate_ids
            if cid in candidates and folded in str(candidates[cid].get("name") or "").casefold()
        ]
        q_cond = (
            Q(person__name__icontains=term)
            | Q(details__recruitment_number__icontains=term)
            | Q(details__employee_no__icontains=term)
            | Q(person__employee_no__icontains=term)
            | Q(training_candidate__in=name_cids)
        )
        if term.isascii() and term.isdigit() and len(term) <= 10:
            q_cond |= Q(pk=int(term))
        rows = rows.filter(q_cond)

    offset = (page - 1) * page_size
    if not (processing_status or contract_status or materials_status):
        total = rows.count()
        page_rows = list(_prefetch_onboarding_rows(rows)[offset : offset + page_size])
        items = _serialize_local_onboarding_rows(actor, page_rows, candidates)
    else:
        all_rows = list(_prefetch_onboarding_rows(rows))
        lightweight = _serialize_local_onboarding_rows(
            actor, all_rows, candidates, include_heavy=False
        )
        matched_rows = []
        for raw_row, view in zip(all_rows, lightweight, strict=True):
            if processing_status and _onboarding_processing_status(view) != processing_status:
                continue
            if contract_status and view["contract_status"] != contract_status:
                continue
            if materials_status and not _matches_materials_filter(view, materials_status):
                continue
            matched_rows.append(raw_row)
        total = len(matched_rows)
        items = _serialize_local_onboarding_rows(
            actor, matched_rows[offset : offset + page_size], candidates
        )
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "filter_options": {"projects": projects},
    }


def _resolve_onboarding_contract_type(row, *, facts=None, candidate_details=None):
    if isinstance(facts, dict):
        explicit = facts.get("contract_type")
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
    person_emp = getattr(row.person, "employment_type", None) if row.person_id else None
    prep_emp = _preparation_facts(row).get("employment_type")
    cand_emp = (
        normalize_onboarding_employment_type((candidate_details or {}).get("employment_type"))
        if isinstance(candidate_details, dict)
        else None
    )
    resolved = resolve_contract_type(person_emp or prep_emp or cand_emp)
    return resolved or None


def _signed_business_date(signed_at):
    if not signed_at:
        return None
    dt = parse_datetime(signed_at) if isinstance(signed_at, str) else signed_at
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, ZoneInfo("Asia/Shanghai"))
    return dt.astimezone(ZoneInfo("Asia/Shanghai")).date()


def _collect_onboarding_contract_rows(actor, rows, candidates):
    from .direct_onboarding_contract import (
        UNCERTAIN_STATES,
        may_retry_terminal_task,
        permits_direct_recovery,
    )
    from .historical_contracts import _may_read_original

    can_recover = permits_direct_recovery(actor)
    can_dispatch_contracts = permits_contract_template_action(actor, "hr.dispatch_contracts")
    simulation_enabled = onboarding_simulation_enabled()
    linked_rows = [
        (row, row.details.get("local_contract_launch", {}).get("contract_id")) for row in rows
    ]
    contracts = EmploymentContract.objects.filter(
        details__source="local_onboarding_simulation"
    ).in_bulk({contract_id for _, contract_id in linked_rows if type(contract_id) is int})
    direct_contracts = _direct_contracts([row for row, _ in linked_rows])
    can_view_original = permits_contract_action(actor, "hr.view_employmentcontract_original")
    can_change_terms = can_view_original and permits_contract_action(
        actor, "hr.change_employmentcontract"
    )
    can_export = can_view_original and permits_contract_action(
        actor, "hr.export_employmentcontracts"
    )
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    results = []
    for row, contract_id in linked_rows:
        candidate_details = candidates.get(row.training_candidate)
        direct = _direct_contract_view(row, direct_contracts)
        if direct:
            contract = direct_contracts[direct["id"]]
            facts = contract.details
            if facts.get("ledger_deleted") is True:
                continue
            may_read = _may_read_original(
                actor, contract, row.person_id, has_original_perm=can_view_original
            )
            launch_state = facts.get("state")
            is_revoked = bool(
                facts.get("provider_terminal") is True
                or str(launch_state or "").strip().lower()
                in {"revoked", "terminated", "cancelled", "expired", "abolished"}
            )
            can_cancel_signing = bool(
                can_dispatch_contracts
                and direct["id"]
                and direct["task_id"]
                and direct["contract_status"] != "signed"
                and not is_revoked
                and not facts.get("terminal_result_conflict")
                and facts.get("source") != "local_onboarding_simulation"
            )
            contract_type = _resolve_onboarding_contract_type(
                row, facts=facts, candidate_details=candidate_details
            )
            results.append(
                {
                    "onboarding_id": row.pk,
                    "person_name": row.person.name,
                    "recruitment_number": row.details.get("recruitment_number"),
                    **({"contract_type": contract_type} if contract_type else {}),
                    **direct,
                    "is_revoked": is_revoked,
                    "can_cancel_signing": can_cancel_signing,
                    "can_verify_retry": (
                        can_recover
                        and launch_state == "needs_review"
                        and not facts.get("task_id")
                        and not facts.get("retry_blocked_reason")
                    ),
                    "can_relaunch": can_recover and may_retry_terminal_task(facts),
                    "execution": contract_execution(
                        direct["contract_status"],
                        facts.get("terms"),
                        today=today,
                    ),
                    "recovery_reference": (
                        facts.get("reference")
                        if can_recover and launch_state in UNCERTAIN_STATES
                        else None
                    ),
                    "can_record_terms": can_change_terms and direct["archive_status"] == "archived",
                    "can_export_original": can_export and may_read,
                    "can_view_original": may_read and direct["archive_status"] == "archived",
                }
            )
            continue
        if not simulation_enabled:
            continue
        launch = row.details.get("local_contract_launch", {})
        contract = contracts.get(contract_id) if type(contract_id) is int else None
        number = row.details.get("recruitment_number")
        task_id = f"demo-contract-{row.pk}"
        if contract is not None and (
            contract.details.get("onboarding_id") != row.pk
            or contract.details.get("task_id") != task_id
            or contract.details.get("recruitment_number") != number
        ):
            continue
        needs_review = launch.get("status") == "needs_review" and contract_id is None
        if contract is None and not needs_review:
            continue
        signing_status = contract.details["signing_status"] if contract else "unknown"
        contract_type = _resolve_onboarding_contract_type(
            row,
            facts=contract.details if contract else None,
            candidate_details=candidate_details,
        )
        results.append(
            {
                "id": contract.pk if contract else None,
                "onboarding_id": row.pk,
                "person_name": row.person.name if row.person_id else None,
                "recruitment_number": number,
                **({"contract_type": contract_type} if contract_type else {}),
                "task_id": task_id if contract else None,
                "launch_status": "needs_review" if needs_review else "launched",
                "contract_status": signing_status,
                "execution": contract_execution(signing_status, None, today=today),
                **({"can_export_original": True} if can_export else {}),
            }
        )
    return results


def list_local_onboarding_contracts(actor, *, person_id=None):
    """从已保存的合同读取签署状态，并核对本次入职及任务关联。"""
    rows, candidates = _visible_local_onboarding(actor)
    if person_id is not None:
        rows = rows.filter(person_id=person_id)
    return _collect_onboarding_contract_rows(actor, rows, candidates)


def list_local_onboarding_contract_page(
    actor,
    *,
    page=1,
    page_size=20,
    q="",
    contract_status=None,
    execution_state=None,
    contract_type=None,
    signed_from=None,
    signed_to=None,
):
    """分页与服务端筛选入职合同。"""
    if signed_from and signed_to and signed_from > signed_to:
        raise HttpError(422, "签署开始日期不能晚于结束日期")
    rows, candidates = _visible_local_onboarding(actor)
    all_items = _collect_onboarding_contract_rows(actor, rows, candidates)
    contract_types = sorted(
        {
            *(item["contract_type"] for item in all_items if item.get("contract_type")),
            "劳动合同",
            "实习生协议",
            "兼职劳务合同",
        }
    )
    term = (q or "").strip().casefold()
    type_filter = (contract_type or "").strip()
    filtered = []
    for item in all_items:
        if term and not any(
            term in str(item.get(field) or "").casefold()
            for field in ("person_name", "recruitment_number", "task_id", "contract_number")
        ):
            continue
        if contract_status and item.get("contract_status") != contract_status:
            continue
        if execution_state and (item.get("execution") or {}).get("state") != execution_state:
            continue
        if type_filter and item.get("contract_type") != type_filter:
            continue
        if signed_from or signed_to:
            signed_day = _signed_business_date(item.get("signed_at"))
            if signed_day is None:
                continue
            if signed_from and signed_day < signed_from:
                continue
            if signed_to and signed_day > signed_to:
                continue
        filtered.append(item)
    offset = (page - 1) * page_size
    return {
        "items": filtered[offset : offset + page_size],
        "total": len(filtered),
        "page": page,
        "page_size": page_size,
        "filter_options": {"contract_types": contract_types},
    }


def _registration_departments():
    return Organization.objects.filter(
        organization_type="DEPARTMENT",
        status="ACTIVE",
        deleted_at__isnull=True,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__deleted_at__isnull=True,
    )


def _registration_positions(department):
    return Position.objects.filter(
        department=department,
        company_id=department.company_id,
        status="ACTIVE",
        deleted_at__isnull=True,
    )


def _registration_managers(department):
    return Person.objects.filter(
        company_id=department.company_id,
        status="ACTIVE",
        person_type="INTERNAL",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )


def local_registration_options(actor, onboarding_id, *, kind, department_id=None, search=""):
    from .people import require_people_admin

    if not settings.DEBUG:
        raise HttpError(404, "未找到入职清单")
    require_onboarding_simulation()
    require_people_admin(actor, "create_person")
    _authorize(actor, "hr.change_pendingonboarding")
    rows, _ = _visible_local_onboarding(actor)
    if not rows.filter(pk=onboarding_id, status="ACTIVE", person__isnull=True).exists():
        raise HttpError(404, "未找到待建档入职清单")

    return _registration_options(actor, kind=kind, department_id=department_id, search=search)


def _registration_options(actor, *, kind, department_id, search, business_day=None):
    search = search.strip()
    if kind == "work_locations":
        return organization_services.selectable_work_location_options(
            business_day=business_day or timezone.localdate(), search=search
        )
    context = {"departments": Organization.objects.in_bulk()} if business_day else None
    if kind == "departments":
        rows = (
            _registration_departments()
            .filter(organization_name__icontains=search)
            .order_by("organization_name", "pk")
            .values_list("pk", "organization_name", "company_id", "company__organization_name")
        )
        if context is None:
            departments = rows[:50]
        else:
            available = (
                row for row in rows.iterator() if company_department_valid(row[0], row[2], context)
            )
            departments = islice(available, 50)
        return [{"id": pk, "label": f"{name} · {company}"} for pk, name, _, company in departments]

    department = _registration_departments().filter(pk=department_id).first()
    if department is None or (
        context is not None
        and not company_department_valid(department.pk, department.company_id, context)
    ):
        return []
    if kind == "positions":
        rows = (
            _registration_positions(department)
            .filter(position_name__icontains=search)
            .order_by("position_name", "pk")
        )
        if business_day is None:
            return [{"id": row.pk, "label": row.position_name} for row in rows[:50]]
        available = (
            row
            for row in rows.iterator()
            if organization_services.position_is_selectable(row, business_day, context=context)
        )
        return [{"id": row.pk, "label": row.position_name} for row in islice(available, 50)]

    managers = _registration_managers(department).filter(pk__in=_visible_onboarding_people(actor))
    rows = (
        managers.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("name", "pk")
        .values_list("pk", "name", "employee_no")[:50]
    )
    return [
        {"id": pk, "label": f"{name} · {number}" if number else name} for pk, name, number in rows
    ]


def _preparation_case(actor, onboarding_id, *, lock=False):
    if not settings.HR_ONBOARDING_ENABLED:
        raise HttpError(404, "正式入职办理尚未启用")
    _authorize(actor, "hr.change_pendingonboarding")
    rows, candidates = _visible_local_onboarding(actor, write=True)
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = rows.filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到本次入职办理")
    if not _preparation_open(row, candidates[row.training_candidate]):
        raise HttpError(409, "入职已建档、停止办理或培训关联待核对，请重新读取")
    candidate = (
        _local_candidates(include_samples=False)
        .select_related("formal_source", "training_project")
        .filter(pk=row.training_candidate, source_key=row.details["formal_candidate_source"])
        .first()
    )
    if candidate is None or not _is_formal(candidate) or not hasattr(candidate, "formal_source"):
        raise HttpError(409, "正式候选来源关联待核对")
    if not _within_training_scope(
        actor, candidate, onboarding_case_scope(actor), write=True, lock=lock
    ):
        raise HttpError(404, "未找到本次入职办理")
    return row


_ASSIGNMENT_LABELS = {
    "department": "部门",
    "position": "岗位",
    "work_location": "工作地点",
    "manager": "直属经理",
}


def _saved_reference(value):
    text = str(value) if isinstance(value, (str, int)) else ""
    if not re.fullmatch(r"[0-9]{1,19}", text):
        return None
    key = int(text)
    return key if 0 < key < 2**63 else None


def _preparation_targets(facts, *, viewer=None):
    facts = {key: _saved_reference(value) for key, value in facts.items() if key.endswith("_id")}
    business_day = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    department = _registration_departments().filter(pk=facts["department_id"]).first()
    context = {"departments": Organization.objects.in_bulk()} if department else None
    if department and not company_department_valid(department.pk, department.company_id, context):
        department = None
    position = manager = location = None
    if department:
        if facts["position_id"]:
            position = _registration_positions(department).filter(pk=facts["position_id"]).first()
            if position and not organization_services.position_is_selectable(
                position, business_day, context=context
            ):
                position = None
        if facts["manager_id"]:
            managers = _registration_managers(department).filter(pk=facts["manager_id"])
            if viewer is not None:
                managers = managers.filter(pk__in=_visible_onboarding_people(viewer))
            manager = managers.first()
    if facts["work_location_id"]:
        try:
            location = organization_services.selectable_work_location(
                facts["work_location_id"], business_day=business_day
            )
        except Http404:
            pass
        except HttpError as exc:
            if exc.status_code != 422:
                raise

    return dict(department=department, position=position, manager=manager, work_location=location)


def _preparation_options_for_facts(actor, facts):
    targets = _preparation_targets(facts, viewer=actor)
    department, position = targets["department"], targets["position"]
    manager, location = targets["manager"], targets["work_location"]
    return {
        "department": {"id": department.pk, "label": department.organization_name}
        if department
        else None,
        "position": {"id": position.pk, "label": position.position_name} if position else None,
        "work_location": {"id": location.pk, "label": location.name} if location else None,
        "manager": {"id": manager.pk, "label": manager.name} if manager else None,
    }


def onboarding_preparation(actor, onboarding_id):
    row = _preparation_case(actor, onboarding_id)
    facts = _preparation_facts(row)
    options = _preparation_options_for_facts(actor, facts)
    employment_type = facts["employment_type"] or _suggested_employment_type(row)
    return {
        # Use the full timestamp as the edit token; JSON datetime encoding truncates it.
        "version": row.updated_at.isoformat(timespec="microseconds"),
        "hiring_intent": facts["hiring_intent"],
        "employment_type": employment_type,
        "contract_type": resolve_contract_type(employment_type) or None,
        **options,
        "fields_to_review": [
            label
            for field, label in _ASSIGNMENT_LABELS.items()
            if facts[f"{field}_id"] is not None and options[field] is None
        ],
    }


def onboarding_preparation_options(actor, onboarding_id, *, kind, department_id=None, search=""):
    _preparation_case(actor, onboarding_id)
    return _registration_options(
        actor,
        kind=kind,
        department_id=department_id,
        search=search,
        business_day=timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
    )


@transaction.atomic
def save_onboarding_preparation(actor, onboarding_id, payload):
    lock_local_candidate_updates()
    organization_services.lock_structure_mutation()
    row = _preparation_case(actor, onboarding_id, lock=True)
    if row.updated_at != payload.expected_version:
        raise HttpError(409, "办理记录已变化，请重新读取核对")
    reason = payload.reason.strip()
    if not reason:
        raise HttpError(422, "请填写保存原因")
    before = _preparation_facts(row)
    after = payload.model_dump(exclude={"expected_version", "reason"})
    raw_employment_type = after.get("employment_type")
    if isinstance(raw_employment_type, str) and raw_employment_type.strip():
        normalized_emp = normalize_onboarding_employment_type(raw_employment_type)
        if not normalized_emp:
            raise HttpError(
                422,
                "请选择明确的用工类型（全职、在校实习生、往届实习生、兼职劳务或返聘）",
            )
        after["employment_type"] = normalized_emp
    else:
        after["employment_type"] = None
    options = _preparation_options_for_facts(actor, after)
    for field, label in _ASSIGNMENT_LABELS.items():
        if after[f"{field}_id"] is not None and options[field] is None:
            raise HttpError(422, f"{label}不可选，请重新选择")

    if after != before:
        row.details = {
            **row.details,
            "hr_preparation": {
                key: value for key, value in after.items() if key != "work_location_id"
            },
        }
        fields = ["details", "updated_at"]
        if row.work_location_id != after["work_location_id"]:
            row.work_location_id = after["work_location_id"]
            row.work_location_version += 1
            fields.extend(("work_location", "work_location_version"))
        row.save(update_fields=fields)
        record_business_operation(
            actor=actor,
            action="onboarding.preparation_saved",
            object_type="pending_onboarding",
            object_id=row.pk,
            before=before,
            after=after,
            reason=reason,
        )

    from ..services import schedule_formal_onboarding_registration

    schedule_formal_onboarding_registration(row.pk)
    from .onboarding_anomalies import _row_candidate, sync_onboarding_intent_reminders

    candidate = _row_candidate(row)
    if candidate:
        sync_onboarding_intent_reminders(row, candidate)
    return {
        "version": row.updated_at.isoformat(timespec="microseconds"),
        "hiring_intent": after["hiring_intent"],
        "employment_type": after["employment_type"],
        "contract_type": resolve_contract_type(after["employment_type"]) or None,
        **options,
        "fields_to_review": [],
    }


def _lock_verified_contract(actor, onboarding_id):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    rows, _ = _visible_local_onboarding(actor, write=True)
    row = rows.select_for_update(of=("self",)).filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到人员合同")
    contract_id = row.details.get("direct_contract_id")
    contract = (
        EmploymentContract.objects.select_for_update()
        .filter(pk=contract_id, status="ACTIVE", details__source="fadada_direct")
        .first()
        if type(contract_id) is int
        else None
    )
    facts = _direct_contract_view(row, {contract.pk: contract}) if contract else None
    if not facts or facts["archive_status"] != "archived":
        raise HttpError(409, "请先核验已归档的签署原件")
    return contract


@transaction.atomic
def record_local_onboarding_contract_terms(actor, onboarding_id, payload):
    contract = _lock_verified_contract(actor, onboarding_id)
    reason = payload.reason.strip()
    if not reason:
        raise HttpError(422, "请填写合同期限的核对依据")
    if payload.term_type == "fixed" and (
        payload.ends_on is None or payload.ends_on < payload.starts_on
    ):
        raise HttpError(422, "固定期限合同须填写有效的起止日期")
    if payload.term_type == "open_ended" and payload.ends_on is not None:
        raise HttpError(422, "无固定期限合同无需填写截止日期")

    previous = contract.details.get("terms") or {}
    revision = previous.get("revision", 0)
    if revision != payload.expected_revision:
        raise HttpError(409, "合同期限已变化，请刷新后再核对")
    termination = previous.get("termination_effective_on")
    if termination and (
        payload.starts_on > date.fromisoformat(termination)
        or (payload.ends_on is not None and payload.ends_on < date.fromisoformat(termination))
    ):
        raise HttpError(409, "合同期限与已登记的终止日期冲突")
    terms = {
        **previous,
        "term_type": payload.term_type,
        "starts_on": payload.starts_on.isoformat(),
        "ends_on": payload.ends_on.isoformat() if payload.ends_on else None,
    }
    return _save_contract_terms(
        actor, contract, previous, terms, reason, "employment_contract.terms_recorded"
    )


@transaction.atomic
def record_local_onboarding_contract_termination(actor, onboarding_id, payload):
    contract = _lock_verified_contract(actor, onboarding_id)
    previous = contract.details.get("terms") or {}
    if previous.get("revision", 0) != payload.expected_revision:
        raise HttpError(409, "合同期限已变化，请刷新后再核对")
    reason = payload.reason.strip()
    if not reason:
        raise HttpError(422, "请填写确认终止的材料或业务依据")
    execution = contract_execution("signed", previous, today=payload.effective_on)
    if execution["state"] != "in_effect" and not (
        execution["state"] == "terminated"
        and execution["termination_effective_on"] == payload.effective_on
    ):
        raise HttpError(409, "终止日期必须在已核验的合同有效期内")
    if previous.get("termination_effective_on") and (
        previous["termination_effective_on"] != payload.effective_on.isoformat()
    ):
        raise HttpError(409, "该合同已有终止登记，请走更正流程")
    terms = {**previous, "termination_effective_on": payload.effective_on.isoformat()}
    return _save_contract_terms(
        actor, contract, previous, terms, reason, "employment_contract.termination_recorded"
    )


def _save_contract_terms(actor, contract, previous, terms, reason, action):
    if terms != previous:
        terms["revision"] = previous.get("revision", 0) + 1
        contract.details = {
            **contract.details,
            "terms": terms,
            "historical_revision": contract.details.get("historical_revision", 0) + 1,
        }
        contract.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action=action,
            object_type="employment_contract",
            object_id=contract.pk,
            before=previous,
            after=terms,
            reason=reason,
        )
    return True


def view_local_onboarding_contract_pdf(actor, onboarding_id):
    from .historical_contracts import _may_read_original

    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    rows, _ = _visible_local_onboarding(actor)
    row = rows.filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到可查看的合同原件")
    contracts = _direct_contracts([row])
    facts = _direct_contract_view(row, contracts)
    if not facts or facts["archive_status"] != "archived":
        raise HttpError(404, "未找到可查看的合同原件")
    contract = contracts[facts["id"]]
    if not _may_read_original(actor, contract, row.person_id, has_original_perm=True):
        raise PermissionDenied
    path = _archived_contract_path(contract)
    if path is None:
        raise HttpError(404, "未找到可查看的合同原件")
    try:
        stream = default_storage.open(path, "rb")
    except FileNotFoundError:
        raise HttpError(404, "归档文件暂不可用") from None
    response = FileResponse(
        stream, filename=f"contract-{contract.pk}.pdf", content_type="application/pdf"
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


def _archived_contract_path(contract, *, path=None):
    path = contract.details.get("pdf_path") if path is None else path
    if not isinstance(path, str) or not path:
        return None
    patterns = [
        rf"hr/direct-contracts/{contract.pk}/[0-9a-f]{{64}}\.pdf",
        rf"hr/contracts/word-pdf/{contract.pk}/[0-9a-f]{{16,64}}\.pdf",
    ]
    person_id = contract.details.get("person_id")
    if isinstance(person_id, int) or (isinstance(person_id, str) and person_id.isdigit()):
        patterns.append(rf"hr/historical-backfill/{person_id}/[0-9a-f_]{{16,96}}\.pdf")
    if contract.details.get("source") == "fadada_renewal":
        from ..models import RenewalSigningAttempt

        attempt = RenewalSigningAttempt.objects.filter(contract=contract).first()
        if attempt is None:
            return None
        patterns = [rf"hr/renewals/{attempt.renewal_id}/{attempt.round_no}/[0-9a-f]{{64}}\.pdf"]
    return path if any(re.fullmatch(pattern, path) for pattern in patterns) else None


def export_local_onboarding_contracts(actor, onboarding_ids):
    from .historical_contracts import _may_read_original

    if not permits_contract_action(actor, "hr.export_employmentcontracts"):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    ids = set(onboarding_ids)
    if not ids or len(ids) > 30 or min(ids) <= 0:
        raise HttpError(422, "请选择 1 到 30 份人员合同")
    rows, _ = _visible_local_onboarding(actor)
    selected = list(rows.filter(pk__in=ids).order_by("pk"))
    if len(selected) != len(ids):
        raise PermissionDenied
    contracts = _direct_contracts(selected)
    if any(contract.details.get("ledger_deleted") is True for contract in contracts.values()):
        raise PermissionDenied
    # FileResponse owns the archive after the successful handoff.
    archive = SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115
    manifest = []
    versions = {}
    try:
        with ZipFile(archive, "w", compression=ZIP_STORED) as output:
            for row in selected:
                facts = _direct_contract_view(row, contracts)
                contract = contracts[facts["id"]] if facts else None
                if contract and not _may_read_original(
                    actor, contract, row.person_id, has_original_perm=True
                ):
                    raise PermissionDenied
                path = (
                    _archived_contract_path(contract)
                    if facts and facts["archive_status"] == "archived"
                    else None
                )
                item = {
                    "onboarding_id": row.pk,
                    "employee_no": row.person.employee_no if row.person_id else None,
                    "contract_number": facts["contract_number"] if facts else None,
                    "issue": "未归档原件",
                }
                if path:
                    try:
                        with default_storage.open(path, "rb") as stream:
                            maximum = 25 * 1024 * 1024
                            content = stream.read(maximum + 1)
                    except integration_services.STORAGE_IO_ERRORS:
                        item["issue"] = "归档文件不可用"
                    else:
                        if content and len(content) <= maximum:
                            item["issue"] = None
                            item["file"] = f"contract-{contract.pk}.pdf"
                            output.writestr(item["file"], content)
                            versions[str(contract.pk)] = path.rsplit("/", 1)[1].removesuffix(".pdf")
                        else:
                            item["issue"] = "归档文件为空或超出导出大小"
                manifest.append(item)
            output.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        record_business_operation(
            actor=actor,
            action="employment_contract.originals_exported",
            object_type="employment_contract_export",
            object_id=selected[0].pk,
            after={
                "onboarding_ids": sorted(ids),
                "document_versions": versions,
                "missing_count": len(ids) - len(versions),
            },
        )
        if not versions:
            raise HttpError(409, "所选合同原件均不可用，请核对归档状态后重试")
        archive.seek(0)
        response = FileResponse(
            archive,
            as_attachment=True,
            filename="employment-contracts.zip",
            content_type="application/zip",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except Exception:
        archive.close()
        raise


@transaction.atomic
def register_local_onboarding_person(actor, onboarding_id, payload):
    """以人工核验的本地测试资料建档，同一办理只创建一条主库记录。"""
    if not settings.DEBUG:
        raise HttpError(404, "本地建档未启用")
    require_onboarding_simulation()
    from modules.iam.services import business_permissions_enabled, business_read_scope

    from .onboarding_material_matching import preserve_registered_material_binding
    from .people import require_people_admin

    require_people_admin(actor, "create_person")
    lock_local_candidate_updates()
    organization_services.lock_structure_mutation()
    row = _lock_local_onboarding(actor, onboarding_id)
    people_scope = (
        business_read_scope(actor, "hr.view_people") if business_permissions_enabled() else None
    )
    if row.person_id:
        if (
            people_scope
            and not Person.objects.filter(people_scope.people_filter(), pk=row.person_id).exists()
        ):
            raise PermissionDenied
        if not row.details.get("local_registered_at"):
            raise HttpError(409, "办理已关联人员，请核对现有主库记录")
        return {"person_id": row.person_id}

    _require_sample_case(row)
    account = _onboarding_account(row)
    prerequisites = {"abandoned", "exited", "training", "hiring_intent", "account_activation"}
    if prerequisites.intersection(_local_registration_blockers(row)):
        raise HttpError(409, "请确认培训通过、入职意愿及账号激活，并核对退出状态")
    if not (account.get("activated_at") or account.get("activation_verified_at")):
        raise HttpError(409, "缺少账号激活时间")
    _verify_local_materials(actor, row)
    candidate = _local_candidates().get(pk=row.details["local_training_candidate_id"])
    second = candidate.details.get("local_training", {}).get("day_2", {})
    if second.get("onboarding_id") != row.pk or second.get("outcome") != "passed":
        raise HttpError(409, "本次办理缺少有效的次日培训通过结果")

    name = payload.name.strip()
    if not name:
        raise HttpError(422, "请输入姓名")
    department = _registration_departments().filter(pk=payload.department_id).first()
    if department is None:
        raise HttpError(422, "部门或所属公司无效")
    if not _registration_positions(department).filter(pk=payload.position_id).exists():
        raise HttpError(422, "岗位与部门不匹配或已停用")
    if not _registration_managers(department).filter(pk=payload.manager_id).exists():
        raise HttpError(422, "直属经理须为同公司在职人员")
    organization_services.selectable_work_location(
        payload.work_location_id, business_day=timezone.localdate()
    )
    from .personnel_summary import confirmed_candidate_dates

    training_start = confirmed_candidate_dates(candidate)
    employment_type = normalize_onboarding_employment_type(payload.employment_type) or ""
    try:
        with transaction.atomic():
            person = Person.objects.create(
                employee_no=payload.employee_no,
                name=name,
                company_id=department.company_id,
                organization=department,
                position_id=payload.position_id,
                manager_id=payload.manager_id,
                work_location_ref_id=payload.work_location_id,
                hire_date=training_start,
                probation_start_date=training_start,
                first_work_date=training_start,
                employment_type=employment_type,
                probation_status=(
                    Person.ProbationStatus.PROBATION
                    if employment_type == "FULL_TIME"
                    else Person.ProbationStatus.UNKNOWN
                ),
                employment_status=(
                    Person.EmploymentStatus.EMPLOYED
                    if row.details.get("local_contract_status") == "signed"
                    else Person.EmploymentStatus.PENDING_ONBOARDING
                ),
            )
            claim_person_number(person.employee_no, person.pk)
    except ValueError:
        raise HttpError(409, "员工编号已占用，请核对编号登记") from None
    except IntegrityError as exc:
        if Person.objects.filter(employee_no=payload.employee_no).exists():
            raise HttpError(409, "员工编号已存在，请核对主库记录") from exc
        raise
    if (
        people_scope
        and not Person.objects.filter(people_scope.people_filter(), pk=person.pk).exists()
    ):
        raise PermissionDenied
    row.person = person
    row.work_location_id = payload.work_location_id
    row.details = {**row.details, "local_registered_at": timezone.now().isoformat()}
    row.save(update_fields=["person", "work_location", "details", "updated_at"])
    preserve_registered_material_binding(row)
    from ..material_intake_form import effective_material_fields
    from .person_contact_identity import sync_person_identity_from_hr
    from .work_experience import carry_candidate_work_experience

    linked_intake = (
        OnboardingMaterialIntake.objects.filter(
            receipt__onboarding=row,
            submitted_at__isnull=False,
        )
        .order_by("-pk")
        .first()
    )
    if linked_intake is not None:
        sync_person_identity_from_hr(
            person_id=person.pk,
            id_number=str(effective_material_fields(linked_intake).get("identity_number") or ""),
            actor=actor,
            overwrite=False,
        )
    carry_candidate_work_experience(candidate, person.pk)
    record_business_operation(
        actor=actor,
        action="onboarding.local_registered",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={"person_id": person.pk},
    )
    return {"person_id": person.pk}


@transaction.atomic
def request_local_onboarding_exit(actor, onboarding_id, *, reason):
    from .candidate_sample_supplement import lock_local_candidate_updates
    from .training_subsidy import confirmed_exit_subsidy, publish_subsidy, redact_exit

    _authorize(actor, "hr.change_pendingonboarding")
    if onboarding_case_scope(actor) is not None:
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写确认不入职的依据")
    lock_local_candidate_updates()
    rows, candidates = _visible_local_onboarding(actor, write=True)
    row = rows.select_for_update(of=("self",)).filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到本次入职办理")
    if row.details.get("local_exit"):
        result = row.details["local_exit"]
        fact = confirmed_exit_subsidy(row, candidates[row.training_candidate])
        if fact:
            before = result.get("subsidy_generation")
            publish_subsidy(actor, int(row.training_candidate), fact)
            if before != result.get("subsidy_generation"):
                row.save(update_fields=["details", "updated_at"])
        return redact_exit(actor, result)
    if row.status != "ACTIVE" or row.person_id is not None:
        raise HttpError(409, "已建档或已终止的记录请按对应人事流程处理")
    training = candidates[row.training_candidate].get("local_training", {}).get("day_2", {})
    if training.get("onboarding_id") != row.pk or training.get("outcome") != "passed":
        raise HttpError(409, "请先核对本次培训通过记录")

    account = _onboarding_account(row)
    evidence = row.details.get("feishu_account")
    if evidence and (
        evidence.get("activation_status") not in {"waiting", "activated"}
        or not evidence.get("checked_at")
    ):
        raise HttpError(409, "企业账号激活结果待核对，请先核验")
    activated = (
        evidence["activation_status"] == "activated"
        if evidence
        else account["status"] == "activated"
    )
    account_followup = False
    if not activated:
        from .training_account_exit import stop_training_account_work

        account_followup = stop_training_account_work(row, actor)
    has_account = bool(evidence) or account["status"] == "created" or account_followup
    result = {
        "state": "requires_approval" if activated else "terminated",
        "account_cleanup": (
            "awaiting_approval" if activated else "pending" if has_account else "not_required"
        ),
        "subsidy_amount": None
        if activated or candidates[row.training_candidate].get("training_flow") == "project_v1"
        else 160,
        "requested_at": timezone.now().isoformat(),
    }
    row.status = row.status if activated else "TERMINATED"
    row.details = {
        **row.details,
        "local_exit": result,
        **({"training_account_followup_required": account_followup} if not activated else {}),
    }
    fact = confirmed_exit_subsidy(row, candidates[row.training_candidate])
    if fact:
        publish_subsidy(actor, int(row.training_candidate), fact)
    row.save(update_fields=["status", "details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="onboarding.local_exit_requested",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={key: result[key] for key in ("state", "account_cleanup")},
        reason=reason,
    )
    return redact_exit(actor, result)


@transaction.atomic
def simulate_local_onboarding_account(actor, onboarding_id, *, stage):
    row = _lock_local_onboarding(actor, onboarding_id)
    if stage == "verify_materials":
        return _verify_local_materials(actor, row)
    if stage == "confirm_hiring":
        _require_sample_case(row)
        account = row.details.get("local_account", {"status": "pending"})
        if account.get("abandoned_at"):
            raise HttpError(409, "已判定放弃入职，请核对退出办理")
        if not row.details.get("local_hiring_confirmed_at"):
            row.details = {**row.details, "local_hiring_confirmed_at": timezone.now().isoformat()}
            row.save(update_fields=["details", "updated_at"])
            record_business_operation(
                actor=actor,
                action="onboarding.local_hiring_confirmed",
                object_type="pending_onboarding",
                object_id=row.pk,
                after={"hiring_confirmed": True},
            )
        return account
    _require_sample_case(row)
    if stage == "check_timeout":
        require_onboarding_simulation()
        return _check_local_activation_timeout(actor, row)
    if stage not in ("create", "activate"):
        raise HttpError(400, "模拟操作无效")
    # 回执标识由本地清单决定，重试时复用原账号。
    account = _onboarding_account(row)
    return record_local_account_result(
        actor,
        onboarding_id,
        account_id=account.get("account_id") or f"demo-onboarding-{onboarding_id}",
        activated=stage == "activate",
    )


def _require_sample_case(row):
    if row.details.get("formal_candidate_source"):
        raise HttpError(409, "正式入职办理须使用已核实的外部凭证")


def _lock_local_onboarding(actor, onboarding_id):
    _authorize(actor, "hr.change_pendingonboarding")
    rows, _ = _visible_local_onboarding(actor, write=True)
    row = (
        rows.select_for_update(of=("self",))
        .filter(pk=onboarding_id, status="ACTIVE")
        .exclude(details__has_key="local_exit")
        .first()
    )
    if row is None:
        raise HttpError(404, "未找到本地入职清单")
    return row


def _verify_local_materials(actor, row):
    """核对本地候选记录与本次入职的招聘编号关联。"""
    account = row.details.get("local_account", {"status": "pending"})
    if account.get("abandoned_at"):
        raise HttpError(409, "已判定放弃入职，请核对退出办理")
    number = row.details.get("recruitment_number")
    if not number:
        raise HttpError(409, "这条入职清单缺少招聘编号，请先核对候选人记录。")
    matches = list(
        _local_candidates()
        .filter(details__recruitment_number=number)
        .select_related("formal_source")
        .order_by("pk")[:2]
    )
    candidate_id = str(row.details.get("local_training_candidate_id"))
    if len(matches) > 1:
        raise HttpError(409, "招聘编号重复，请先在候选人库核对来源。")
    if not matches or str(matches[0].pk) != candidate_id:
        raise HttpError(409, "招聘编号与本次入职关联的候选人不一致，请先核对来源。")
    if not recruitment_number_verified(matches[0]):
        raise HttpError(409, "请先在候选人库搜索该招聘编号并完成核验，再回到入职清单核对关联。")
    if not row.details.get("local_materials_verified_at"):
        row.details = {**row.details, "local_materials_verified_at": timezone.now().isoformat()}
        row.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="onboarding.local_materials_verified",
            object_type="pending_onboarding",
            object_id=row.pk,
            after={"materials_verified": True},
        )
    return account


def _check_local_activation_timeout(actor, row):
    """以本地账号回执为依据核对超时，保留首次放弃结论。"""
    account = row.details.get("local_account", {"status": "pending"})
    now = timezone.now()
    raw_created_at = account.get("created_at")
    try:
        created_at = parse_datetime(raw_created_at) if isinstance(raw_created_at, str) else None
    except ValueError:
        created_at = None
    activated = {"created": False, "activated": True}.get(account["status"])
    result = account_activation_timeout(
        created_at=created_at,
        checked_at=now,
        account_activated=activated,
        already_built=row.person_id is not None,
        already_abandoned=bool(account.get("abandoned_at")),
    )
    if account.get("activation_check") == result:
        return account

    updated = {**account, "activation_check": result.value}
    if result == ActivationTimeout.ABANDONED:
        updated.setdefault("abandoned_at", now.isoformat())
    row.details = {**row.details, "local_account": updated}
    row.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="onboarding.local_activation_check",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={"activation_check": result.value},
    )
    return updated


def _contract_launch_summary(row):
    """读取本地模拟发起结果，并指出当前缺少哪些条件。"""
    launch = row.details.get("local_contract_launch", {})
    missing = []
    if row.details.get("local_account", {}).get("status") != "activated":
        missing.append("企业飞书账号未激活")
    if not launch.get("sample_data_ready"):
        missing.append("合同资料未准备")
    if not row.details.get("recruitment_number"):
        missing.append("缺少招聘编号")
    return {
        "status": launch.get("status", "pending"),
        "task_id": launch.get("task_id"),
        "missing": missing,
    }


def _local_contract_for_task(row, launch, task_id, status):
    """在已锁定的入职办理下创建或核对本地合同，兼容旧模拟记录。"""
    if task_id != f"demo-contract-{row.pk}":
        raise HttpError(409, "合同任务与本次入职办理的关联待核对")
    association = {
        "source": "local_onboarding_simulation",
        "onboarding_id": row.pk,
        "task_id": task_id,
        "recruitment_number": row.details["recruitment_number"],
    }
    contract_id = launch.get("contract_id")
    if contract_id is None:
        contract = EmploymentContract.objects.create(
            details={**association, "signing_status": status.value}
        )
        return contract, {**launch, "contract_id": contract.pk}

    contract = EmploymentContract.objects.select_for_update().filter(pk=contract_id).first()
    if contract is None or any(
        contract.details.get(key) != value for key, value in association.items()
    ):
        raise HttpError(409, "合同任务与本次入职办理的关联待核对")
    return contract, launch


@transaction.atomic
def simulate_local_contract_launch(actor, onboarding_id, *, action):
    """用本地样本验证发起条件、防重和超时处理。"""
    require_onboarding_simulation()
    row = _lock_local_onboarding(actor, onboarding_id)
    _require_sample_case(row)
    if "direct_contract_id" in row.details:
        raise HttpError(409, "此合同已关联法大大办理，请查看真实签署结果")
    summary = _contract_launch_summary(row)
    launch = row.details.get("local_contract_launch", {})
    if row.details.get("local_account", {}).get("abandoned_at"):
        raise HttpError(409, "已判定放弃入职，请核对退出办理")
    # 锁住同一条入职记录，重复点击或结果不明时复用已保存的结果。
    if summary["status"] != "pending" or row.details.get("local_contract_status") in {
        "signed",
        "unsigned",
    }:
        return summary
    if action == "prepare":
        if launch.get("sample_data_ready"):
            return summary
        launch = {"sample_data_ready": True}
    elif action in {"launch", "timeout"}:
        if summary["missing"]:
            raise HttpError(409, "、".join(summary["missing"]))
        launch = {
            **launch,
            "status": "needs_review" if action == "timeout" else "launched",
            "task_id": None if action == "timeout" else f"demo-contract-{row.pk}",
        }
        if launch["task_id"]:
            _, launch = _local_contract_for_task(
                row, launch, launch["task_id"], ContractSigningStatus.UNKNOWN
            )
    else:
        raise HttpError(400, "模拟操作无效")
    row.details = {**row.details, "local_contract_launch": launch}
    row.save(update_fields=["details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="onboarding.local_contract_launch",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={"contract_launch_status": action if action == "prepare" else launch["status"]},
    )
    return _contract_launch_summary(row)


def simulate_local_contract_receipt(actor, onboarding_id, *, signed):
    return _apply_local_contract_receipt(
        actor, onboarding_id, simulated_status="已完成" if signed else "签署中"
    )


def apply_local_contract_evidence(actor, onboarding_id, *, evidence: ContractSigningEvidence):
    """Exercise the local writeback with independently supplied signing evidence."""
    return _apply_local_contract_receipt(actor, onboarding_id, evidence=evidence)


@transaction.atomic
def _apply_local_contract_receipt(actor, onboarding_id, *, evidence=None, simulated_status=None):
    """用同一份测试任务核对签署回执，保留已确认的结果。"""
    require_onboarding_simulation()
    organization_services.lock_structure_mutation()
    row = _lock_local_onboarding(actor, onboarding_id)
    _require_sample_case(row)
    if "direct_contract_id" in row.details:
        raise HttpError(409, "此合同已关联法大大办理，请查看真实签署结果")
    recruitment_number = row.details.get("recruitment_number")
    launch = row.details.get("local_contract_launch", {})
    task_id = launch.get("task_id")
    if launch.get("status") == "needs_review":
        raise HttpError(409, "合同发起结果待核对，请先确认签署任务")
    if not task_id and row.details.get("local_contract_status") in {"unsigned", "signed"}:
        # 旧模拟记录已经存在签署结果，继续使用原来的任务标识。
        task_id = f"demo-contract-{row.pk}"
    if not recruitment_number or not task_id:
        raise HttpError(409, "请先模拟发起签约")
    previous = ContractSigningStatus(row.details.get("local_contract_status", "unknown"))
    if row.details.get("local_account", {}).get("abandoned_at"):
        return {"contract_status": previous}
    if simulated_status is not None:
        evidence = ContractSigningEvidence(task_id, simulated_status, recruitment_number)
    status = resolve_contract_signing_status(
        evidence,
        expected_task_id=task_id,
        recruitment_number=recruitment_number,
        previous=previous,
    )
    if simulated_status is None and status == previous:
        return {"contract_status": previous}
    person = None
    if status == ContractSigningStatus.SIGNED and row.details.get("local_registered_at"):
        person = require_pending_person_status_change(actor, row.person_id)
    contract, linked_launch = _local_contract_for_task(row, launch, task_id, status)
    # 在同一事务内更新合同与清单，重复回执不重复写入。
    if contract.details.get("signing_status") != status.value:
        contract.details = {**contract.details, "signing_status": status.value}
        contract.save(update_fields=["details", "updated_at"])
    if status != previous or linked_launch != launch:
        row.details = {
            **row.details,
            "local_contract_launch": linked_launch,
            "local_contract_status": status.value,
        }
        row.save(update_fields=["details", "updated_at"])
        if person:
            person.employment_status = Person.EmploymentStatus.EMPLOYED
            person.save(update_fields=["employment_status", "updated_at"])
        record_business_operation(
            actor=actor,
            action="onboarding.local_contract_receipt",
            object_type="pending_onboarding",
            object_id=row.pk,
            after={"contract_status": status.value},
        )
    return {"contract_status": status}
