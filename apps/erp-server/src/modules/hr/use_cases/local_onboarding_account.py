"""在本地入职清单记录模拟的飞书账号创建和激活结果。"""

import json
import re
from datetime import date
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_STORED, ZipFile
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.http import FileResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization import services as organization_services
from modules.organization.models import Organization, Position

from ..contract_execution_policy import contract_execution
from ..models import EmploymentContract, OnboardingMaterialIntake, PendingOnboarding, Person
from ..onboarding_policy import (
    ActivationTimeout,
    ContractSigningEvidence,
    ContractSigningStatus,
    OnboardingEvidence,
    account_activation_timeout,
    onboarding_blockers,
    resolve_contract_signing_status,
)
from .candidate_sample_supplement import _authorize, lock_local_candidate_updates
from .candidate_training import _local_candidates, _training_scope, training_candidates_in_scope
from .onboarding_access import (
    permits_contract_action,
    permits_material_review,
    permits_onboarding_action,
    person_status_scope,
    require_pending_person_status_change,
)


@transaction.atomic
def record_local_account_result(actor, onboarding_id, *, account_id, activated=False):
    """按同一入职清单处理创建和激活回执，保留首次成功时间。"""
    if not account_id or len(account_id) > 128:
        raise HttpError(400, "账号标识无效")
    onboarding = _lock_local_onboarding(actor, onboarding_id)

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
    account = row.details.get("local_account", {"status": "pending"})
    evidence = row.details.get("feishu_account", {})
    if evidence.get("created_at"):
        account = {
            **account,
            "created_at": evidence["created_at"],
            "status": "created",
            "activation_check": evidence.get("activation_timeout"),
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


def _local_registration_blockers(row):
    """按现有本地办理事实列出待核对条件。"""
    account = _onboarding_account(row)
    return onboarding_blockers(
        OnboardingEvidence(
            training_passed=bool(row.details.get("training_passed_date")),
            account_activated=account.get("status") == "activated",
            abandoned=bool(account.get("abandoned_at")),
            hiring_confirmed=bool(row.details.get("local_hiring_confirmed_at")),
            personal_data_complete=bool(row.details.get("local_registered_at")),
            identity_verified=bool(row.details.get("local_registered_at")),
            department_confirmed=bool(row.details.get("local_registered_at")),
            position_confirmed=bool(row.details.get("local_registered_at")),
            work_location_confirmed=row.work_location_id is not None,
            manager_confirmed=bool(row.details.get("local_registered_at")),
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


def _visible_local_onboarding(actor, *, write=False):
    """返回当前账号可查看的本地入职记录及对应候选资料。"""
    _authorize(actor, "hr.view_pendingonboarding")
    visible_people = _visible_onboarding_people(actor)
    candidates = {
        str(candidate.pk): candidate.details
        for candidate in training_candidates_in_scope(actor, write=write)
    }
    # 文本比较可兼容历史清单中的数字或字符串候选人标识。
    rows = (
        PendingOnboarding.objects.annotate(
            training_candidate=KeyTextTransform("local_training_candidate_id", "details")
        )
        .filter(training_candidate__in=candidates.keys())
        .filter(Q(person__isnull=True) | Q(person__in=visible_people))
        .select_related("person")
        .order_by("-pk")
    )
    return rows, candidates


def list_local_onboarding_accounts(actor):
    """查询本地培训生成的入职清单及账号回执。"""
    rows, candidates = _visible_local_onboarding(actor)
    can_simulate = permits_onboarding_action(actor, "hr.change_pendingonboarding")
    has_hr_scope = _training_scope(actor) is None
    can_request_exit = can_simulate and has_hr_scope
    can_view_material = has_hr_scope and permits_material_review(actor)
    rows = list(rows)
    direct_contracts = _direct_contracts(rows)
    pending_person_ids = {
        row.person_id
        for row in rows
        if row.person_id
        and row.details.get("local_registered_at")
        and row.person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
        and row.person.status == "ACTIVE"
    }
    writable_person_ids = (
        set(
            person_status_scope(actor)
            .filter(pk__in=pending_person_ids)
            .values_list("pk", flat=True)
        )
        if can_simulate and pending_person_ids
        else set()
    )
    submitted = dict(
        OnboardingMaterialIntake.objects.filter(
            submitted_at__isnull=False,
            receipt__match_status="MATCHED",
            receipt__onboarding_id__in=[row.pk for row in rows],
        ).values_list("receipt__onboarding_id", "pk")
    )
    results = []
    for row in rows:
        direct = _direct_contract_view(row, direct_contracts)
        results.append(
            {
                "id": row.pk,
                "candidate_id": int(row.training_candidate),
                "recruitment_number": row.details.get("recruitment_number"),
                "training_passed_date": row.details.get("training_passed_date"),
                "person_name": row.person.name if row.person_id else None,
                "employee_no": row.person.employee_no if row.person_id else None,
                "project": candidates[row.training_candidate].get("project"),
                "hiring_confirmed": bool(row.details.get("local_hiring_confirmed_at")),
                "registration_completed": row.person_id is not None,
                "account": _onboarding_account(row),
                "contract_status": direct["contract_status"]
                if direct
                else row.details.get("local_contract_status", "unknown"),
                "contract_launch": (
                    {"status": direct["launch_status"], "task_id": direct["task_id"], "missing": []}
                    if direct
                    else _contract_launch_summary(row)
                ),
                "registration_blockers": _local_registration_blockers(row),
                "recruitment_link_verified": bool(row.details.get("local_materials_verified_at")),
                **({"material_submitted": True} if row.pk in submitted else {}),
                **(
                    {"material_intake_id": submitted[row.pk]}
                    if can_view_material and row.pk in submitted
                    else {}
                ),
                "training_terminated_at": row.details.get("training_terminated_at"),
                "training_account_followup_required": bool(
                    row.details.get("training_account_followup_required")
                ),
                **(
                    {"exit": row.details["local_exit"]}
                    if "local_exit" in row.details
                    else {"can_request_exit": True}
                    if can_request_exit and row.status == "ACTIVE" and row.person_id is None
                    else {}
                ),
                **(
                    {"can_confirm_signature": False}
                    if row.person_id in pending_person_ids
                    and row.person_id not in writable_person_ids
                    else {}
                ),
                "can_simulate": can_simulate
                and row.status == "ACTIVE"
                and "local_exit" not in row.details
                and "direct_contract_id" not in row.details,
            }
        )
    return results


def list_local_onboarding_contracts(actor):
    """从已保存的合同读取签署状态，并核对本次入职及任务关联。"""
    from .direct_onboarding_contract import UNCERTAIN_STATES, permits_direct_recovery

    can_recover = permits_direct_recovery(actor)
    rows, _ = _visible_local_onboarding(actor)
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
        direct = _direct_contract_view(row, direct_contracts)
        if direct:
            facts = direct_contracts[direct["id"]].details
            launch_state = facts.get("state")
            results.append(
                {
                    "onboarding_id": row.pk,
                    "person_name": row.person.name,
                    "recruitment_number": row.details.get("recruitment_number"),
                    **direct,
                    "can_verify_retry": (
                        can_recover
                        and launch_state == "needs_review"
                        and not facts.get("retry_blocked_reason")
                    ),
                    "execution": contract_execution(
                        direct["contract_status"],
                        direct_contracts[direct["id"]].details.get("terms"),
                        today=today,
                    ),
                    "recovery_reference": (
                        facts.get("reference")
                        if can_recover and launch_state in UNCERTAIN_STATES
                        else None
                    ),
                    "can_record_terms": can_change_terms and direct["archive_status"] == "archived",
                    "can_export_original": can_export,
                    "can_view_original": (
                        can_view_original and direct["archive_status"] == "archived"
                    ),
                }
            )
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
        results.append(
            {
                "id": contract.pk if contract else None,
                "onboarding_id": row.pk,
                "person_name": row.person.name if row.person_id else None,
                "recruitment_number": number,
                "task_id": task_id if contract else None,
                "launch_status": "needs_review" if needs_review else "launched",
                "contract_status": signing_status,
                "execution": contract_execution(signing_status, None, today=today),
                **({"can_export_original": True} if can_export else {}),
            }
        )
    return results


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
    require_people_admin(actor, "create_person")
    _authorize(actor, "hr.change_pendingonboarding")
    rows, _ = _visible_local_onboarding(actor)
    if not rows.filter(pk=onboarding_id, status="ACTIVE", person__isnull=True).exists():
        raise HttpError(404, "未找到待建档入职清单")

    search = search.strip()
    if kind == "work_locations":
        return organization_services.selectable_work_location_options(
            business_day=timezone.localdate(), search=search
        )
    if kind == "departments":
        rows = (
            _registration_departments()
            .filter(organization_name__icontains=search)
            .order_by("organization_name", "pk")
            .values_list("pk", "organization_name", "company__organization_name")[:50]
        )
        return [{"id": pk, "label": f"{name} · {company}"} for pk, name, company in rows]

    department = _registration_departments().filter(pk=department_id).first()
    if department is None:
        return []
    if kind == "positions":
        rows = (
            _registration_positions(department)
            .filter(position_name__icontains=search)
            .order_by("position_name", "pk")
            .values_list("pk", "position_name")[:50]
        )
        return [{"id": pk, "label": name} for pk, name in rows]

    managers = _registration_managers(department).filter(pk__in=_visible_onboarding_people(actor))
    rows = (
        managers.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("name", "pk")
        .values_list("pk", "name", "employee_no")[:50]
    )
    return [
        {"id": pk, "label": f"{name} · {number}" if number else name} for pk, name, number in rows
    ]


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
        contract.details = {**contract.details, "terms": terms}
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


def _archived_contract_path(contract):
    path = contract.details.get("pdf_path")
    pattern = rf"hr/direct-contracts/{contract.pk}/[0-9a-f]{{64}}\.pdf"
    return path if isinstance(path, str) and re.fullmatch(pattern, path) else None


def export_local_onboarding_contracts(actor, onboarding_ids):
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
    # FileResponse owns the archive after the successful handoff.
    archive = SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115
    manifest = []
    versions = {}
    try:
        with ZipFile(archive, "w", compression=ZIP_STORED) as output:
            for row in selected:
                facts = _direct_contract_view(row, contracts)
                contract = contracts[facts["id"]] if facts else None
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
                    except OSError:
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

    account = _onboarding_account(row)
    prerequisites = {"abandoned", "exited", "training", "hiring_intent", "account_activation"}
    if prerequisites.intersection(_local_registration_blockers(row)):
        raise HttpError(409, "请确认培训通过、入职意愿及账号激活，并核对退出状态")
    if not (account.get("activated_at") or account.get("activation_verified_at")):
        raise HttpError(409, "缺少账号激活时间")
    _verify_local_materials(actor, row)
    candidate = _local_candidates().get(pk=row.details["local_training_candidate_id"])
    second = candidate.details.get("local_training", {}).get("day_2", {})
    if second.get("onboarding_id") != row.pk or second.get("outcome", "passed") != "passed":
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
                employment_status=(
                    Person.EmploymentStatus.EMPLOYED
                    if row.details.get("local_contract_status") == "signed"
                    else Person.EmploymentStatus.PENDING_ONBOARDING
                ),
            )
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
    _authorize(actor, "hr.change_pendingonboarding")
    if _training_scope(actor) is not None:
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写确认不入职的依据")
    rows, candidates = _visible_local_onboarding(actor, write=True)
    row = rows.select_for_update(of=("self",)).filter(pk=onboarding_id).first()
    if row is None:
        raise HttpError(404, "未找到本次入职办理")
    if row.details.get("local_exit"):
        return row.details["local_exit"]
    if row.status != "ACTIVE" or row.person_id is not None:
        raise HttpError(409, "已建档或已终止的记录请按对应人事流程处理")
    training = candidates[row.training_candidate].get("local_training", {}).get("day_2", {})
    if training.get("onboarding_id") != row.pk or training.get("outcome", "passed") != "passed":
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
    has_account = bool(evidence) or account["status"] == "created"
    result = {
        "state": "requires_approval" if activated else "terminated",
        "account_cleanup": (
            "awaiting_approval" if activated else "pending" if has_account else "not_required"
        ),
        "subsidy_amount": None if activated else 160,
        "requested_at": timezone.now().isoformat(),
    }
    row.status = row.status if activated else "TERMINATED"
    row.details = {**row.details, "local_exit": result}
    row.save(update_fields=["status", "details", "updated_at"])
    record_business_operation(
        actor=actor,
        action="onboarding.local_exit_requested",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={key: result[key] for key in ("state", "account_cleanup", "subsidy_amount")},
        reason=reason,
    )
    return result


@transaction.atomic
def simulate_local_onboarding_account(actor, onboarding_id, *, stage):
    row = _lock_local_onboarding(actor, onboarding_id)
    if stage == "verify_materials":
        return _verify_local_materials(actor, row)
    if stage == "confirm_hiring":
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
    if stage == "check_timeout":
        return _check_local_activation_timeout(actor, row)
    if stage not in ("create", "activate"):
        raise HttpError(400, "模拟操作无效")
    # 回执标识由本地清单决定，重试时复用原账号。
    account = row.details.get("local_account", {})
    return record_local_account_result(
        actor,
        onboarding_id,
        account_id=account.get("account_id") or f"demo-onboarding-{onboarding_id}",
        activated=stage == "activate",
    )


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
        .order_by("pk")
        .values_list("pk", "details__recruitment_link")[:2]
    )
    candidate_id = str(row.details.get("local_training_candidate_id"))
    if len(matches) > 1:
        raise HttpError(409, "招聘编号重复，请先在候选人库核对来源。")
    if not matches or str(matches[0][0]) != candidate_id:
        raise HttpError(409, "招聘编号与本次入职关联的候选人不一致，请先核对来源。")
    if matches[0][1] != "ready":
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
    row = _lock_local_onboarding(actor, onboarding_id)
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
    organization_services.lock_structure_mutation()
    row = _lock_local_onboarding(actor, onboarding_id)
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
