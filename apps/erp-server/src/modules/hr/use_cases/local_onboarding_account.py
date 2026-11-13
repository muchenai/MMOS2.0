"""在本地入职清单记录模拟的飞书账号创建和激活结果。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization import services as organization_services
from modules.organization.models import Organization, Position

from ..models import EmploymentContract, PendingOnboarding, Person
from ..onboarding_policy import (
    ActivationTimeout,
    ContractSigningEvidence,
    ContractSigningStatus,
    OnboardingEvidence,
    account_activation_timeout,
    onboarding_blockers,
    resolve_contract_signing_status,
)
from .candidate_sample_supplement import _authorize
from .candidate_training import _local_candidates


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


def _local_registration_blockers(row):
    """按现有本地办理事实列出待核对条件。"""
    account = row.details.get("local_account", {})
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


def _visible_local_onboarding(actor):
    """返回当前账号可查看的本地入职记录及对应候选资料。"""
    _authorize(actor, "hr.view_pendingonboarding")
    visible_people = _visible_onboarding_people(actor)
    candidates = {
        str(pk): details for pk, details in _local_candidates().values_list("pk", "details")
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
    can_simulate = actor.has_perm("hr.change_pendingonboarding")
    return [
        {
            "id": row.pk,
            "recruitment_number": row.details.get("recruitment_number"),
            "training_passed_date": row.details.get("training_passed_date"),
            "person_name": row.person.name if row.person_id else None,
            "employee_no": row.person.employee_no if row.person_id else None,
            "project": candidates[row.training_candidate].get("project"),
            "hiring_confirmed": bool(row.details.get("local_hiring_confirmed_at")),
            "registration_completed": row.person_id is not None,
            "account": row.details.get("local_account", {"status": "pending"}),
            "contract_status": row.details.get("local_contract_status", "unknown"),
            "contract_launch": _contract_launch_summary(row),
            "registration_blockers": _local_registration_blockers(row),
            "recruitment_link_verified": bool(row.details.get("local_materials_verified_at")),
            "can_simulate": can_simulate and row.status == "ACTIVE",
        }
        for row in rows
    ]


def list_local_onboarding_contracts(actor):
    """从已保存的合同读取签署状态，并核对本次入职及任务关联。"""
    rows, _ = _visible_local_onboarding(actor)
    linked_rows = [
        (row, row.details.get("local_contract_launch", {}).get("contract_id")) for row in rows
    ]
    contracts = EmploymentContract.objects.filter(
        details__source="local_onboarding_simulation"
    ).in_bulk({contract_id for _, contract_id in linked_rows if type(contract_id) is int})
    results = []
    for row, contract_id in linked_rows:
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
        results.append(
            {
                "id": contract.pk if contract else None,
                "onboarding_id": row.pk,
                "person_name": row.person.name if row.person_id else None,
                "recruitment_number": number,
                "task_id": task_id if contract else None,
                "launch_status": "needs_review" if needs_review else "launched",
                "contract_status": contract.details["signing_status"] if contract else "unknown",
            }
        )
    return results


@transaction.atomic
def register_local_onboarding_person(actor, onboarding_id, payload):
    """以人工核验的本地测试资料建档，同一办理只创建一条主库记录。"""
    if not settings.DEBUG:
        raise HttpError(404, "本地建档未启用")
    from modules.iam.services import business_permissions_enabled, business_read_scope

    from .people import require_people_admin

    organization_services.lock_structure_mutation()
    require_people_admin(actor, "create_person")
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

    account = row.details.get("local_account", {})
    prerequisites = {"abandoned", "exited", "training", "hiring_intent", "account_activation"}
    if prerequisites.intersection(_local_registration_blockers(row)):
        raise HttpError(409, "请确认培训通过、入职意愿及账号激活，并核对退出状态")
    if not account.get("activated_at"):
        raise HttpError(409, "缺少账号激活时间")
    _verify_local_materials(actor, row)
    candidate = _local_candidates().get(pk=row.details["local_training_candidate_id"])
    second = candidate.details.get("local_training", {}).get("day_2", {})
    if second.get("onboarding_id") != row.pk or second.get("outcome", "passed") != "passed":
        raise HttpError(409, "本次办理缺少有效的次日培训通过结果")

    name = payload.name.strip()
    if not name:
        raise HttpError(422, "请输入姓名")
    department = Organization.objects.filter(
        pk=payload.department_id,
        organization_type="DEPARTMENT",
        status="ACTIVE",
        deleted_at__isnull=True,
        company__organization_type="COMPANY",
        company__status="ACTIVE",
        company__deleted_at__isnull=True,
    ).first()
    if department is None:
        raise HttpError(422, "部门或所属公司无效")
    if not Position.objects.filter(
        pk=payload.position_id,
        department=department,
        company_id=department.company_id,
        status="ACTIVE",
        deleted_at__isnull=True,
    ).exists():
        raise HttpError(422, "岗位与部门不匹配或已停用")
    if not Person.objects.filter(
        pk=payload.manager_id,
        company_id=department.company_id,
        status="ACTIVE",
        person_type="INTERNAL",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    ).exists():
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
    record_business_operation(
        actor=actor,
        action="onboarding.local_registered",
        object_type="pending_onboarding",
        object_id=row.pk,
        after={"person_id": person.pk},
    )
    return {"person_id": person.pk}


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
    _authorize(actor, "hr.view_pendingonboarding")
    _authorize(actor, "hr.change_pendingonboarding")
    row = (
        PendingOnboarding.objects.select_for_update()
        .filter(pk=onboarding_id, status="ACTIVE", details__has_key="local_training_candidate_id")
        .filter(Q(person__isnull=True) | Q(person__in=_visible_onboarding_people(actor)))
        .first()
    )
    if (
        row is None
        or not _local_candidates()
        .filter(
            pk=row.details["local_training_candidate_id"],
        )
        .exists()
    ):
        raise HttpError(404, "未找到本地入职清单")
    return row


def _verify_local_materials(actor, row):
    """核对本地候选记录与本次入职的招聘编号关联。"""
    account = row.details.get("local_account", {"status": "pending"})
    if account.get("abandoned_at"):
        raise HttpError(409, "已判定放弃入职，请核对退出办理")
    number = row.details.get("recruitment_number")
    matches = (
        list(
            _local_candidates()
            .filter(details__recruitment_number=number)
            .order_by("pk")
            .values_list("pk", "details__recruitment_link")[:2]
        )
        if number
        else []
    )
    candidate_id = str(row.details.get("local_training_candidate_id"))
    if len(matches) != 1 or str(matches[0][0]) != candidate_id or matches[0][1] != "ready":
        raise HttpError(409, "招聘编号缺失、重复或尚未核验")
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
        missing.append("合同测试资料未准备")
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


@transaction.atomic
def simulate_local_contract_receipt(actor, onboarding_id, *, signed):
    """用同一份测试任务核对签署回执，保留已确认的结果。"""
    row = _lock_local_onboarding(actor, onboarding_id)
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
    status = resolve_contract_signing_status(
        ContractSigningEvidence(task_id, "已完成" if signed else "签署中", recruitment_number),
        expected_task_id=task_id,
        recruitment_number=recruitment_number,
        previous=previous,
    )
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
        if status == ContractSigningStatus.SIGNED and row.details.get("local_registered_at"):
            Person.objects.filter(
                pk=row.person_id,
                status="ACTIVE",
                employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
            ).update(employment_status=Person.EmploymentStatus.EMPLOYED, updated_at=timezone.now())
        record_business_operation(
            actor=actor,
            action="onboarding.local_contract_receipt",
            object_type="pending_onboarding",
            object_id=row.pk,
            after={"contract_status": status.value},
        )
    return {"contract_status": status}
