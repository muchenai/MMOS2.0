"""记录本地候选人培训评定，并按结果衔接入职办理。"""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.project_status import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.iam import services as iam_services
from modules.organization import services as organization_services
from modules.organization.models import Organization

from ..models import Candidate, OnboardingMaterialIntake, PendingOnboarding
from .candidate_copy_supplement import COPY_SOURCE_PREFIX
from .candidate_intake import candidate_batch_date
from .candidate_sample_supplement import (
    ELIGIBLE_IDS,
    SOURCE_PREFIX,
    lock_local_candidate_updates,
)
from .onboarding_access import authorize_onboarding_action as _authorize
from .onboarding_access import permits_material_review, permits_onboarding_action

CORRECT_TRAINING = "hr.correct_candidate_training"
MANAGE_TRAINING_SCOPE = "hr.manage_candidate_training_scope"


def _manages_training_scope(actor):
    return permits_onboarding_action(actor, MANAGE_TRAINING_SCOPE)


def _training_scope(actor):
    if (
        not actor.is_active
        or iam_services.interactive_login_forbidden(actor.pk)
        or iam_services.person_access_ended(actor.pk)
    ):
        raise PermissionDenied
    if _manages_training_scope(actor):
        return None
    return iam_services.active_person_id(actor), {}


def _within_training_scope(actor, candidate, scope, *, write=False, lock=False):
    if scope is None:
        return True
    person_id, departments = scope
    if candidate.training_project_id:
        project = (
            Project.objects.select_for_update().get(pk=candidate.training_project_id)
            if lock
            else candidate.training_project
        )
        return bool(
            person_id
            and project.pm_id == person_id
            and (not write or project.status not in TERMINAL_PROJECT_STATUSES)
        )
    department_id = candidate.training_department_id
    if department_id is not None:
        if lock:
            organization_services.lock_structure_mutation()
        if department_id not in departments:
            departments[department_id] = organization_services.is_department_manager(
                actor, department_id
            )
        return departments[department_id]
    return False


CALENDAR_LOOKAHEAD_DAYS = 31


def _training_schedule(details, saved):
    if saved and saved.get("day_two"):
        return saved
    arrival = (saved or {}).get("day_one") or details.get("arrival_date")
    try:
        first = date.fromisoformat(arrival) if isinstance(arrival, str) else None
    except ValueError:
        first = None
    if first is None:
        return {"issue": "arrival_date_missing"}
    schedule = {"day_one": first.isoformat()}
    company_id = organization_services.sole_calendar_company_id()
    if company_id is None:
        return {**schedule, "issue": "calendar_company_unknown"}

    lookahead = min(CALENDAR_LOOKAHEAD_DAYS, (date.max - first).days)
    if not lookahead:
        return {**schedule, "issue": "next_workday_missing"}
    start = first + timedelta(days=1)
    end = first + timedelta(days=lookahead)
    days = organization_services.company_calendar_projection(company_id, start, end)["days"]
    for offset in range(lookahead):
        day = start + timedelta(days=offset)
        if day not in days:
            return {**schedule, "issue": "calendar_incomplete"}
        if days[day]:
            return {**schedule, "day_two": day.isoformat()}
    return {**schedule, "issue": "next_workday_missing"}


def _number_claimed_by_another_candidate(candidate, number):
    return (
        Candidate.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .exclude(pk=candidate.pk)
        .exists()
    )


def _link_passed_training(candidate, result):
    details = candidate.details
    number = details.get("recruitment_number")
    if not number:
        return {**result, "onboarding_link_issue": "number_missing"}
    if details.get("recruitment_link") != "ready":
        return {**result, "onboarding_link_issue": "number_unverified"}
    if _number_claimed_by_another_candidate(candidate, number):
        return {**result, "onboarding_link_issue": "number_duplicate"}

    candidates_onboardings = PendingOnboarding.objects.annotate(
        training_candidate=KeyTextTransform("local_training_candidate_id", "details")
    )
    if (
        candidates_onboardings.filter(status="ACTIVE", details__recruitment_number=number)
        .filter(Q(training_candidate__isnull=True) | ~Q(training_candidate=str(candidate.pk)))
        .exists()
    ):
        return {**result, "onboarding_link_issue": "onboarding_conflict"}

    rows = list(
        candidates_onboardings.select_for_update()
        .filter(training_candidate=str(candidate.pk))
        .order_by("pk")[:2]
    )
    if rows:
        onboarding = rows[0]
        if (
            len(rows) != 1
            or onboarding.status != "ACTIVE"
            or onboarding.details.get("recruitment_number") != number
        ):
            return {**result, "onboarding_link_issue": "onboarding_conflict"}
    else:
        onboarding = PendingOnboarding.objects.create(
            details={
                "local_training_candidate_id": candidate.pk,
                "recruitment_number": number,
                "training_passed_date": result["passed_date"],
                "local_account": {"status": "pending"},
            }
        )
    return {**result, "onboarding_id": onboarding.pk, "onboarding_link_issue": None}


def _retry_training_link(actor, candidate, previous):
    result = _link_passed_training(candidate, previous)
    if result != previous:
        details = candidate.details
        candidate.details = {
            **details,
            "local_training": {**details["local_training"], "day_2": result},
        }
        candidate.save(update_fields=["details", "updated_at"])
    if result["onboarding_id"] is not None:
        from .onboarding_material_matching import reconcile_onboarding_material

        reconcile_onboarding_material(candidate.details["recruitment_number"])
        record_business_operation(
            actor=actor,
            action="candidate.training_onboarding_linked",
            object_type="candidate",
            object_id=candidate.pk,
            after={"onboarding_id": result["onboarding_id"]},
        )
    return result


@transaction.atomic
def record_local_training_pass(
    actor,
    candidate_id,
    *,
    day,
    outcome="passed",
    subsidy_days=None,
    reserve_requirement=None,
    correction_reason=None,
):
    """按顺序记录两天培训结果，第二天通过时创建或复用清单。"""
    _authorize(actor, "hr.change_candidate")
    if correction_reason is not None:
        _authorize(actor, CORRECT_TRAINING)
        correction_reason = correction_reason.strip()
        if not correction_reason or len(correction_reason) > 200 or outcome != "eliminated":
            raise HttpError(422, "请填写更正原因，并选择淘汰结果")
    if day not in (1, 2):
        raise HttpError(400, "培训日须为第一天或第二天")
    if outcome not in {"passed", "eliminated", "reserve"} or (day == 1 and outcome == "reserve"):
        raise HttpError(400, "培训结果不适用于当前培训日")
    if outcome == "eliminated":
        try:
            days = Decimal(str(subsidy_days))
        except InvalidOperation as exc:
            raise HttpError(400, "请填写实际补贴天数") from exc
        if not days.is_finite() or not 0 <= days <= 2 or days.as_tuple().exponent < -1:
            raise HttpError(400, "实际补贴天数须为0至2天，最多一位小数")
    if outcome == "reserve" and not (reserve_requirement or "").strip():
        raise HttpError(400, "请填写培训储备的分流要求")
    if day == 2 and outcome == "passed":
        _authorize(actor, "hr.add_pendingonboarding")
    scope = _training_scope(actor)
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        if scope is not None:
            raise PermissionDenied
        raise HttpError(404, "未找到已补采的本地候选人")
    if (correction_reason is not None and scope is not None) or not _within_training_scope(
        actor, candidate, scope, write=True, lock=True
    ):
        raise PermissionDenied
    if (
        candidate.source_key.startswith(SOURCE_PREFIX)
        and candidate.source_key.removeprefix(SOURCE_PREFIX) not in ELIGIBLE_IDS
    ):
        raise HttpError(409, "候选人须完成岗位核对或分流后才能参加内部培训评定")

    # 本地评定单独保存，来源表的首日状态保留供核对。
    details = candidate.details
    training = details.get("local_training", {})
    first = training.get("day_1", {})
    if day == 2 and (not first or first.get("outcome", "passed") != "passed"):
        raise HttpError(409, "须先记录第一天培训通过")
    day_key = f"day_{day}"
    previous = training.get(day_key)
    if correction_reason is not None and (not previous or (day == 1 and training.get("day_2"))):
        raise HttpError(409, "只能更正最近一次已登记的培训结果")
    if previous:
        if (
            previous.get("outcome", "passed") == outcome
            and (outcome != "eliminated" or Decimal(previous["subsidy_days"]) == days)
            and (
                outcome != "reserve"
                or previous["reserve_requirement"] == reserve_requirement.strip()
            )
        ):
            if day == 2 and outcome == "passed" and not previous.get("onboarding_id"):
                return _retry_training_link(actor, candidate, previous)
            return previous
        if correction_reason is None:
            raise HttpError(409, "本日已有评定结果，须走人事更正流程")

    now = timezone.now()
    schedule = _training_schedule(details, training.get("schedule"))
    result = {
        "passed_at": now.isoformat(),
        "passed_date": candidate_batch_date(now).isoformat(),
        "onboarding_id": None,
    }
    if outcome != "passed":
        result = {"outcome": outcome, "assessed_at": now.isoformat(), "onboarding_id": None}
        if outcome == "eliminated":
            result.update(subsidy_days=str(days), subsidy_amount=int(days * 80))
        else:
            result["reserve_requirement"] = reserve_requirement.strip()
    if day == 2 and outcome == "passed":
        result = _link_passed_training(candidate, result)

    if correction_reason is not None:
        result["onboarding_id"] = previous.get("onboarding_id")
        if result["onboarding_id"] is not None:
            _terminate_corrected_onboarding(candidate, result["onboarding_id"], now)
    candidate.details = {
        **details,
        "local_training": {**training, day_key: result, "schedule": schedule},
    }
    candidate.save(update_fields=["details", "updated_at"])
    if result["onboarding_id"] is not None:
        from .onboarding_material_matching import reconcile_onboarding_material

        reconcile_onboarding_material(details.get("recruitment_number"))
    after = {
        "training_day": day,
        "training_outcome": outcome,
        "onboarding_id": result["onboarding_id"],
    }
    before = None
    if correction_reason is not None:
        action = "candidate.training_corrected"
        after.update(subsidy_days=result["subsidy_days"], subsidy_amount=result["subsidy_amount"])
        before = {
            "training_day": day,
            "training_outcome": previous.get("outcome", "passed"),
            "onboarding_id": previous.get("onboarding_id"),
            "subsidy_days": previous.get("subsidy_days"),
            "subsidy_amount": previous.get("subsidy_amount"),
        }
    else:
        action = (
            "candidate.training_passed" if outcome == "passed" else "candidate.training_assessed"
        )
    record_business_operation(
        actor=actor,
        action=action,
        object_type="candidate",
        object_id=candidate.pk,
        before=before,
        after=after,
        reason=correction_reason or "",
    )
    return result


def _terminate_corrected_onboarding(candidate, onboarding_id, now):
    row = (
        PendingOnboarding.objects.select_for_update()
        .filter(pk=onboarding_id, details__local_training_candidate_id=candidate.pk)
        .first()
    )
    if row is None or row.person_id is not None:
        raise HttpError(409, "入职清单关联异常或已建档，请先核对下游记录")
    if row.status == "TERMINATED" and row.details.get("training_terminated_at"):
        return
    if (
        row.status != "ACTIVE"
        or row.details.get("direct_contract_id")
        or row.details.get("local_contract_launch", {}).get("status")
        in {"launched", "needs_review"}
    ):
        raise HttpError(409, "入职办理已有其他结果，请先核对下游记录")
    local_account = row.details.get("local_account", {})
    account_followup = bool(
        row.details.get("feishu_account") or local_account.get("status") in {"created", "activated"}
    )
    row.status = "TERMINATED"
    row.details = {
        **row.details,
        "training_terminated_at": now.isoformat(),
        "training_account_followup_required": account_followup,
    }
    row.save(update_fields=["status", "details", "updated_at"])


def _local_candidates():
    return Candidate.objects.filter(
        Q(source_key__startswith=COPY_SOURCE_PREFIX) | Q(source_key__startswith=SOURCE_PREFIX)
    )


def training_candidates_in_scope(actor, *, write=False):
    scope = _training_scope(actor)
    candidates = _local_candidates().select_related("training_project", "training_department")
    return [
        candidate
        for candidate in candidates
        if _within_training_scope(actor, candidate, scope, write=write)
    ]


def local_training_candidates(actor):
    _authorize(actor, "hr.view_candidate")
    scope = _training_scope(actor)
    can_edit = permits_onboarding_action(actor, "hr.change_candidate")
    can_create = permits_onboarding_action(actor, "hr.add_pendingonboarding")
    can_correct = scope is None and permits_onboarding_action(actor, CORRECT_TRAINING)
    candidates = (
        _local_candidates()
        .select_related("training_project", "training_department")
        .order_by("-pk")
    )
    if scope is None and permits_material_review(actor):
        submitted = OnboardingMaterialIntake.objects.filter(
            Q(receipt__candidate_id=OuterRef("pk")) | Q(candidate_id=OuterRef("pk")),
            submitted_at__isnull=False,
        ).order_by("-pk")
        candidates = candidates.annotate(material_intake_id=Subquery(submitted.values("pk")[:1]))
    rows = []
    for candidate in candidates:
        if not _within_training_scope(actor, candidate, scope):
            continue
        can_assess = (
            can_edit
            and _within_training_scope(actor, candidate, scope, write=True)
            and (
                not candidate.source_key.startswith(SOURCE_PREFIX)
                or candidate.source_key.removeprefix(SOURCE_PREFIX) in ELIGIBLE_IDS
            )
        )
        details = candidate.details
        training = details.get("local_training", {})
        first = training.get("day_1", {})
        second = training.get("day_2", {})
        latest = second or first
        rows.append(
            {
                "id": candidate.pk,
                "source_record_id": candidate.source_key.removeprefix(COPY_SOURCE_PREFIX),
                "recruitment_number": details.get("recruitment_number"),
                "number_verified": details.get("recruitment_link") == "ready",
                "department": details.get("department")
                or (
                    candidate.training_department.organization_name
                    if candidate.training_department_id
                    else None
                ),
                **{
                    key: details[key]
                    for key in ("name", "role", "project", "arrival_date", "first_day_status")
                    if details.get(key)
                },
                "training_schedule": training.get("schedule"),
                "last_assessed_at": latest.get("assessed_at") or latest.get("passed_at"),
                "training_passed_date": second.get("passed_date"),
                "day_one_passed": bool(first) and first.get("outcome", "passed") == "passed",
                "day_one_outcome": first.get("outcome", "passed") if first else None,
                "day_two_outcome": second.get("outcome", "passed") if second else None,
                "subsidy_days": latest.get("subsidy_days"),
                "subsidy_amount": latest.get("subsidy_amount"),
                "reserve_requirement": latest.get("reserve_requirement"),
                "onboarding_id": second.get("onboarding_id"),
                "onboarding_link_issue": second.get("onboarding_link_issue"),
                "can_edit": can_assess,
                "can_create_onboarding": can_assess and can_create,
                "can_correct": bool(latest) and can_assess and can_correct,
                "can_verify_number": can_edit and scope is None,
                "can_assign_scope": can_edit and scope is None,
                "material_intake_id": getattr(candidate, "material_intake_id", None),
                "training_project_id": candidate.training_project_id,
                "training_department_id": candidate.training_department_id,
            }
        )
    return rows


@transaction.atomic
def verify_local_recruitment_number(actor, candidate_id, *, recruitment_number=None):
    """确认本地样本编号存在且在本地候选库唯一。"""
    _authorize(actor, "hr.change_candidate")
    if _training_scope(actor) is not None:
        raise PermissionDenied
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        raise HttpError(404, "未找到已补采的本地候选人")
    number = candidate.details.get("recruitment_number")
    if recruitment_number is not None:
        supplied = recruitment_number.strip()
        if not supplied or len(supplied) > 128:
            raise HttpError(422, "请输入有效的招聘编号")
        if number and number != supplied:
            raise HttpError(409, "已有招聘编号，请刷新后核对")
        if candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id"):
            raise HttpError(409, "已生成入职清单，请核对原办理")
        number = supplied
    if not number:
        raise HttpError(409, "候选人缺少招聘编号")
    if _number_claimed_by_another_candidate(candidate, number):
        raise HttpError(409, "招聘编号重复，须先核对来源")
    if (
        candidate.details.get("recruitment_link") != "ready"
        or candidate.details.get("recruitment_number") != number
    ):
        candidate.details = {
            **candidate.details,
            "recruitment_number": number,
            "recruitment_link": "ready",
        }
        candidate.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="candidate.local_number_verified",
            object_type="candidate",
            object_id=candidate.pk,
        )
    from .onboarding_material_matching import reconcile_onboarding_material

    second = candidate.details.get("local_training", {}).get("day_2", {})
    if (
        second.get("passed_date")
        and second.get("outcome", "passed") == "passed"
        and not second.get("onboarding_id")
        and permits_onboarding_action(actor, "hr.add_pendingonboarding")
        and _retry_training_link(actor, candidate, second)["onboarding_id"] is not None
    ):
        return
    reconcile_onboarding_material(number)


def training_scope_options(actor, *, kind, search):
    _authorize(actor, "hr.change_candidate")
    if _training_scope(actor) is not None:
        raise PermissionDenied
    if kind == "project":
        rows = (
            Project.objects.exclude(status__in=TERMINAL_PROJECT_STATUSES)
            .filter(Q(project_name__icontains=search) | Q(project_code__icontains=search))
            .order_by("project_name", "pk")
            .values_list("pk", "project_name", "project_code")
        )
    else:
        rows = (
            Organization.objects.filter(
                organization_type="DEPARTMENT",
                status="ACTIVE",
                deleted_at__isnull=True,
                company__status="ACTIVE",
                company__deleted_at__isnull=True,
            )
            .filter(Q(organization_name__icontains=search) | Q(organization_code__icontains=search))
            .order_by("organization_name", "pk")
            .values_list("pk", "organization_name", "organization_code")
        )
    return [{"id": pk, "label": f"{name} · {code}"} for pk, name, code in rows[:30]]


@transaction.atomic
def assign_training_scope(actor, candidate_id, *, kind, target_id, reason):
    _authorize(actor, "hr.change_candidate")
    if _training_scope(actor) is not None:
        raise PermissionDenied
    reason = reason.strip()
    if not reason or len(reason) > 200:
        raise HttpError(422, "请填写培训归属的核对依据")
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        raise HttpError(404, "未找到候选人")
    project_id = department_id = None
    if kind == "project":
        if (
            not Project.objects.filter(pk=target_id)
            .exclude(status__in=TERMINAL_PROJECT_STATUSES)
            .exists()
        ):
            raise HttpError(422, "请选择有效项目")
        project_id = target_id
    elif kind == "department":
        if not Organization.objects.filter(
            pk=target_id,
            organization_type="DEPARTMENT",
            status="ACTIVE",
            deleted_at__isnull=True,
            company__status="ACTIVE",
            company__deleted_at__isnull=True,
        ).exists():
            raise HttpError(422, "请选择有效部门")
        department_id = target_id
    else:
        raise HttpError(422, "请选择有效的培训归属类型")
    before = {
        "training_project_id": candidate.training_project_id,
        "training_department_id": candidate.training_department_id,
    }
    after = {"training_project_id": project_id, "training_department_id": department_id}
    if before != after:
        candidate.training_project_id, candidate.training_department_id = project_id, department_id
        candidate.save(update_fields=["training_project", "training_department", "updated_at"])
        record_business_operation(
            actor=actor,
            action="candidate.training_scope_assigned",
            object_type="candidate",
            object_id=candidate.pk,
            before=before,
            after=after,
            reason=reason,
        )
    return True
