"""记录本地候选人培训评定，并按结果衔接入职办理。"""

from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.iam import services as iam_services
from modules.organization import services as organization_services
from modules.organization.models import Organization
from modules.payroll import services as payroll

from ..models import Candidate, CandidateSourceRecord, OnboardingMaterialIntake, PendingOnboarding
from .candidate_copy_supplement import COPY_SOURCE_PREFIX
from .candidate_intake import candidate_batch_date
from .candidate_numbers import FORMAL_SOURCE_KEY
from .candidate_sample_supplement import (
    ELIGIBLE_IDS,
    SOURCE_PREFIX,
    lock_local_candidate_updates,
)
from .formal_candidate_intake import (
    SOURCE_VERSION_CONFLICT,
    TRAINING_SCOPE_CONFIRMATION,
    TRAINING_SCOPE_UNVERIFIED,
    formal_training_scope_confirmed,
    training_scope_confirmation,
    training_scope_review_version,
)
from .onboarding_access import authorize_onboarding_action as _authorize
from .onboarding_access import (
    onboarding_case_scope,
    onboarding_simulation_enabled,
    permits_material_review,
    permits_onboarding_action,
)
from .training_subsidy import publish_subsidy, subsidy_fact, subsidy_projections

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


def _training_scope_filter(actor, scope, *, write=False):
    """把培训数据范围下推成 SQL 条件；与 _within_training_scope 的判定保持一致。"""
    if scope is None:
        return Q()
    from modules.annotation.services import member_project_ids

    person_id, departments = scope
    project_ids = member_project_ids(actor, "training_assess")
    visible = Q(training_project_id__in=project_ids)
    if person_id is not None:
        visible |= (
            Q(training_project__pm_id=person_id)
            | Q(training_project__deputy_pm_id=person_id)
            | Q(training_project__mentor_pm_id=person_id)
        )
    if write:
        visible &= ~Q(training_project__status__in=TERMINAL_PROJECT_STATUSES)
    # 部门经理判定与候选人库列表共用同一份组织字典，避免逐条全表加载。
    loaded = {row.pk: row for row in Organization.objects.all()}
    managed = [
        department_id
        for department_id in set(departments)
        | {row.pk for row in loaded.values() if row.manager_user_id == actor.pk}
        if departments.get(department_id)
        or organization_services.is_department_manager(
            actor, department_id, context={"departments": loaded}
        )
    ]
    return visible | Q(training_department_id__in=managed)


def _within_training_scope(
    actor, candidate, scope, *, write=False, lock=False, member_projects=None
):
    if scope is None:
        return True
    if write and _is_formal(candidate) and not formal_training_scope_confirmed(candidate):
        return False
    person_id, departments = scope
    if candidate.training_project_id:
        project = (
            Project.objects.select_for_update().get(pk=candidate.training_project_id)
            if lock
            else candidate.training_project
        )
        if member_projects is None:
            from modules.annotation.services import member_project_ids

            member_projects = member_project_ids(actor, "training_assess")
        return bool(
            (
                (
                    person_id
                    and person_id in {project.pm_id, project.deputy_pm_id, project.mentor_pm_id}
                )
                or project.pk in member_projects
            )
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
    """按公司日历给出三个培训工作日；已有排期原样保留，不被后来的日历调整改写。"""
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
    working = []
    issue = None
    for offset in range(lookahead):
        day = start + timedelta(days=offset)
        if day not in days:
            # 日历只覆盖到前两天时保留已算出的工作日，不反过来推翻老结果。
            if not working:
                issue = "calendar_incomplete"
            break
        if days[day]:
            working.append(day)
            if len(working) == 3:
                break
    if not working and issue is None:
        issue = "next_workday_missing"
    result = {**schedule}
    if working:
        result["day_two"] = working[0].isoformat()
    if len(working) > 1:
        result["day_three"] = working[1].isoformat()
    if issue:
        result["issue"] = issue
    # 老结果已有日期时不能被后来的日历调整改写。
    if saved:
        for key in ("day_two", "day_three"):
            if saved.get(key):
                result[key] = saved[key]
        if saved.get("issue") and "day_three" not in saved:
            result["issue"] = saved["issue"]
    return result


def _number_claimed_by_another_candidate(candidate, number):
    return (
        Candidate.objects.filter(status="ACTIVE", details__recruitment_number=number)
        .exclude(pk=candidate.pk)
        .exists()
    )


def recruitment_number_verified(candidate, *, scope_digest=None):
    if candidate.details.get("recruitment_link") != "ready":
        return False
    if not _is_formal(candidate):
        return True
    source = getattr(candidate, "formal_source", None)
    if (
        source is None
        or source.read_issue == SOURCE_VERSION_CONFLICT
        or not source.number_verified_at
        or not source.number_scope_digest
    ):
        return False
    if scope_digest is None:
        from modules.integration.services import active_candidate_number_scope_digest

        scope_digest = active_candidate_number_scope_digest()
    return scope_digest == source.number_scope_digest


def _link_passed_training(candidate, result):
    details = candidate.details
    number = details.get("recruitment_number")
    if not number:
        return {**result, "onboarding_link_issue": "number_missing"}
    if details.get("recruitment_link") == "duplicate":
        return {**result, "onboarding_link_issue": "number_duplicate"}
    if not recruitment_number_verified(candidate):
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
                **(
                    {
                        "formal_candidate_source": candidate.source_key,
                        "employee_no": details.get("employee_no"),
                        "feishu_account_creation_required": True,
                    }
                    if _is_formal(candidate)
                    else {}
                ),
            }
        )
    if _is_formal(candidate):
        from ..services import schedule_formal_onboarding_registration

        schedule_formal_onboarding_registration(onboarding.pk)
    if _is_formal(candidate) and settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED:
        from .onboarding_company_account import ensure_account_request

        ensure_account_request(onboarding)
    from .onboarding_anomalies import sync_onboarding_intent_reminders

    sync_onboarding_intent_reminders(onboarding, candidate)
    return {**result, "onboarding_id": onboarding.pk, "onboarding_link_issue": None}


def _link_with_recovery(candidate, result):
    if not _is_formal(candidate):
        return _link_passed_training(candidate, result)
    try:
        with transaction.atomic():
            return _link_passed_training(candidate, result)
    except DatabaseError:
        return {**result, "onboarding_link_issue": "onboarding_conflict"}


def _reconcile_after_training(candidate):
    from .onboarding_material_matching import reconcile_onboarding_material

    number = candidate.details.get("recruitment_number")
    if _is_formal(candidate):
        try:
            with transaction.atomic():
                reconcile_onboarding_material(number, preserve_existing=True)
        except DatabaseError:
            return False
        return True
    reconcile_onboarding_material(number)
    return True


def _retry_training_link(actor, candidate, previous):
    result = _link_with_recovery(candidate, previous)
    if result.get("onboarding_id") and not _reconcile_after_training(candidate):
        result = {**result, "onboarding_link_issue": "onboarding_conflict"}
    if result != previous:
        details = candidate.details
        candidate.details = {
            **details,
            "local_training": {**details["local_training"], "day_2": result},
        }
        candidate.save(update_fields=["details", "updated_at"])
    if result != previous and result["onboarding_id"] is not None:
        record_business_operation(
            actor=actor,
            action="candidate.training_onboarding_linked",
            object_type="candidate",
            object_id=candidate.pk,
            after={"onboarding_id": result["onboarding_id"]},
        )
    return result


def recover_formal_training_link(candidate, *, actor=None):
    second = candidate.details.get("local_training", {}).get("day_2", {})
    if second.get("passed_date") and (
        not second.get("onboarding_id") or second.get("onboarding_link_issue")
    ):
        _retry_training_link(actor, candidate, second)


@transaction.atomic
def retry_formal_training_link(actor, candidate_id):
    _authorize(actor, "hr.add_pendingonboarding")
    scope = _training_scope(actor)
    lock_local_candidate_updates()
    candidate = (
        _local_candidates()
        .select_for_update(of=("self",))
        .filter(pk=candidate_id, formal_source__isnull=False)
        .first()
    )
    if not candidate or not _within_training_scope(actor, candidate, scope, write=True, lock=True):
        raise PermissionDenied
    recover_formal_training_link(candidate, actor=actor)
    return True


@transaction.atomic
def record_local_training_pass(
    actor,
    candidate_id,
    *,
    day,
    outcome="passed",
    subsidy_days=None,
    correction_reason=None,
):
    """维护旧版培训历史或更正；新培训通过 2.14 项目评定入口办理。"""
    _authorize(actor, "hr.change_candidate")
    if correction_reason is not None:
        _authorize(actor, CORRECT_TRAINING)
        correction_reason = correction_reason.strip()
        if not correction_reason or len(correction_reason) > 200:
            raise HttpError(422, "请填写有效更正原因")
        if outcome != "eliminated" and not (day in (2, 3) and outcome == "passed"):
            raise HttpError(422, "请选择有效的淘汰或第二天通过结果")
    if day not in (1, 2, 3):
        raise HttpError(400, "培训日须为第一天、第二天或第三天")
    if outcome not in {"passed", "eliminated"}:
        raise HttpError(400, "培训结果不适用于当前培训日")
    maximum = 3 if day == 3 else 2
    if outcome == "eliminated":
        days = payroll.parse_training_subsidy_days(subsidy_days, maximum=maximum)
        if days is None:
            raise HttpError(400, f"实际补贴天数须为0至{maximum}天，最多一位小数")
    scope = _training_scope(actor)
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        if scope is not None:
            raise PermissionDenied
        raise HttpError(404, "未找到候选人")
    if candidate.details.get("training_flow") == "project_v1":
        raise HttpError(409, "本候选人使用项目培训流程，请从项目评定入口办理")
    if settings.HR_ONBOARDING_ENABLED and day == 1 and outcome == "eliminated":
        raise PermissionDenied("人发基础培训淘汰本期冻结")
    if (correction_reason is not None and scope is not None) or not _within_training_scope(
        actor, candidate, scope, write=True, lock=True
    ):
        raise PermissionDenied
    if not _eligible_for_training(candidate):
        raise HttpError(409, "候选人须完成岗位核对或分流后才能参加内部培训评定")
    if day in (2, 3) and outcome == "passed" and not _is_formal(candidate):
        _authorize(actor, "hr.add_pendingonboarding")

    # 本地评定单独保存，来源表的首日状态保留供核对。
    details = candidate.details
    training = details.get("local_training", {})
    day_key = f"day_{day}"
    previous = training.get(day_key)
    later_days = ("day_2", "day_3") if day == 1 else (("day_3",) if day == 2 else ())
    if correction_reason is not None and (
        not previous or any(training.get(key) for key in later_days)
    ):
        raise HttpError(409, "只能更正最近一次已登记的培训结果")
    if correction_reason is None and day < 3 and training.get("day_3"):
        raise HttpError(409, "第三天已评定结案，不能补录更早日期")
    if previous:
        if previous.get("outcome", "passed") == outcome and (
            outcome != "eliminated"
            or payroll.parse_training_subsidy_days(
                previous.get("subsidy_days"), maximum=previous.get("locked_days", 2)
            )
            == days
        ):
            if (
                day in (2, 3)
                and outcome == "passed"
                and not _is_formal(candidate)
                and not previous.get("onboarding_id")
            ):
                return _retry_training_link(actor, candidate, previous)
            if outcome == "eliminated" and (
                correction_reason or not previous.get("subsidy_correction_reason")
            ):
                if correction_reason and day in (2, 3) and previous.get("onboarding_id"):
                    _terminate_corrected_onboarding(
                        actor, candidate, previous["onboarding_id"], timezone.now()
                    )
                _publish_current_subsidy(actor, candidate)
            return previous
        if correction_reason is None:
            raise HttpError(409, "本日已有评定结果，须走人事更正流程")

    now = timezone.now()
    schedule = _training_schedule(details, training.get("schedule"))
    result = {
        "outcome": "passed",
        "training_day": day,
        "passed_at": now.isoformat(),
        "passed_date": candidate_batch_date(now).isoformat(),
        "onboarding_id": None,
    }
    if outcome != "passed":
        result = {
            "outcome": outcome,
            "training_day": day,
            "assessed_at": now.isoformat(),
            "onboarding_id": None,
        }
        if outcome == "eliminated":
            result.update(subsidy_days=str(days), subsidy_amount=int(days * 80))
            if day == 3:
                result["locked_days"] = 3
    if day in (2, 3) and outcome == "passed":
        if correction_reason and previous.get("onboarding_id"):
            result["onboarding_id"] = previous["onboarding_id"]
        prior_subsidy = subsidy_fact(details) if correction_reason else None
        if prior_subsidy and payroll.read_training_subsidies([candidate.pk], include_amount=False):
            result["subsidy_review"] = {
                "basis": prior_subsidy[0],
                "subsidy_days": prior_subsidy[1].get("subsidy_days"),
            }
        result = _link_with_recovery(candidate, result)
        if result.get("onboarding_id") and not _reconcile_after_training(candidate):
            result["onboarding_link_issue"] = "onboarding_conflict"

    if correction_reason is not None and outcome == "eliminated":
        result["onboarding_id"] = previous.get("onboarding_id")
        if result["onboarding_id"] is not None:
            _terminate_corrected_onboarding(actor, candidate, result["onboarding_id"], now)
    if correction_reason is not None:
        result["correction_reason"] = correction_reason
        if outcome == "eliminated":
            result["subsidy_correction_reason"] = correction_reason
    stored = {**training, day_key: result, "schedule": schedule}
    # 第三天的结论同时落到最终结果位，下游入职/补贴继续读原字段；
    # 第二天自己的结论单独留住，避免界面上第三天的结论冒充第二天的评定。
    if day == 3:
        stored["day_2_own"] = training.get("day_2_own") or training.get("day_2")
        stored["day_2"] = result
    candidate.details = {**details, "local_training": stored}
    if outcome == "eliminated":
        publish_subsidy(actor, candidate.pk, subsidy_fact(candidate.details))
    candidate.save(update_fields=["details", "updated_at"])
    if day in (2, 3) or outcome == "eliminated":
        from .onboarding_handoffs import resolve_training_handoffs

        resolve_training_handoffs(actor, candidate.pk)
    if correction_reason is not None and result["onboarding_id"] is not None:
        _reconcile_after_training(candidate)
    after = {
        "training_day": day,
        "training_outcome": outcome,
        "onboarding_id": result["onboarding_id"],
    }
    before = None
    if correction_reason is not None:
        action = "candidate.training_corrected"
        before = {
            "training_day": day,
            "training_outcome": previous.get("outcome", "passed"),
            "onboarding_id": previous.get("onboarding_id"),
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


def _publish_current_subsidy(actor, candidate):
    fact = subsidy_fact(candidate.details)
    if not fact:
        raise HttpError(409, "暂无有效培训补贴依据")
    if fact[0] == "corrected":
        _authorize(actor, CORRECT_TRAINING)
    before = fact[1].get("subsidy_generation")
    publish_subsidy(actor, candidate.pk, fact)
    after = fact[1].get("subsidy_generation")
    if before != after:
        candidate.save(update_fields=["details", "updated_at"])
    if fact[0] == "project_elimination":
        from ..models import ProjectTrainingEnrollment

        enrollment = (
            ProjectTrainingEnrollment.objects.select_for_update()
            .filter(candidate=candidate)
            .first()
        )
        if enrollment is not None and enrollment.assessment.get("subsidy_generation") != after:
            assessment = dict(enrollment.assessment)
            if after is None:
                assessment.pop("subsidy_generation", None)
            else:
                assessment["subsidy_generation"] = after
            enrollment.assessment = assessment
            enrollment.save(update_fields=["assessment"])
    return after is None


@transaction.atomic
def retry_training_subsidy(actor, candidate_id):
    scope = _training_scope(actor)
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if not candidate:
        raise PermissionDenied
    if subsidy_fact(candidate.details):
        if not _within_training_scope(actor, candidate, scope, write=True, lock=True):
            raise PermissionDenied
        _authorize(actor, "hr.change_candidate")
        if not any(
            permits_onboarding_action(actor, code)
            for code in ("hr.view_candidate", "hr.view_pendingonboarding")
        ):
            raise PermissionDenied
        return _publish_current_subsidy(actor, candidate)
    if onboarding_case_scope(actor) is not None:
        raise PermissionDenied
    from .local_onboarding_account import request_local_onboarding_exit
    from .training_subsidy import confirmed_exit_subsidy

    case_id = candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id")
    row = (
        PendingOnboarding.objects.filter(
            pk=case_id, details__local_training_candidate_id=candidate.pk
        )
        .select_for_update()
        .first()
    )
    if not row or not confirmed_exit_subsidy(row, candidate.details):
        raise HttpError(409, "暂无有效培训补贴依据")
    request_local_onboarding_exit(actor, row.pk, reason="重试已确认的培训应发")
    row.refresh_from_db(fields=["details"])
    return row.details["local_exit"].get("subsidy_generation") is None


def _terminate_corrected_onboarding(actor, candidate, onboarding_id, now):
    from .training_account_exit import stop_training_account_work

    row = (
        PendingOnboarding.objects.select_for_update()
        .filter(pk=onboarding_id, details__local_training_candidate_id=candidate.pk)
        .first()
    )
    if row is None or row.person_id is not None or row.details.get("local_registered_at"):
        raise HttpError(409, "入职清单关联异常或已建档，请先核对下游记录")
    if row.status == "TERMINATED" and row.details.get("training_terminated_at"):
        if stop_training_account_work(row, actor) and not row.details.get(
            "training_account_followup_required"
        ):
            row.details["training_account_followup_required"] = True
            row.save(update_fields=["details", "updated_at"])
        return
    if row.status != "ACTIVE":
        raise HttpError(409, "入职办理已有其他结果，请先核对下游记录")
    account_followup = stop_training_account_work(row, actor)
    row.status = "TERMINATED"
    row.details = {
        **row.details,
        "training_terminated_at": now.isoformat(),
        "training_account_followup_required": account_followup,
    }
    row.registration_due_at = None
    row.save(update_fields=["status", "details", "registration_due_at", "updated_at"])


def _is_formal(candidate):
    return bool(candidate.source_key and FORMAL_SOURCE_KEY.fullmatch(candidate.source_key))


def _eligible_for_training(candidate):
    if _is_formal(candidate):
        return candidate.status == "ACTIVE" and candidate.formal_source.disposition == "internal"
    return (
        not candidate.source_key.startswith(SOURCE_PREFIX)
        or candidate.source_key.removeprefix(SOURCE_PREFIX) in ELIGIBLE_IDS
    )


def _local_candidates(*, legacy_only=False, include_samples=True):
    source = Q(source_key__startswith=COPY_SOURCE_PREFIX)
    if include_samples and onboarding_simulation_enabled():
        source |= Q(source_key__startswith=SOURCE_PREFIX)
    if not legacy_only and settings.HR_ONBOARDING_ENABLED:
        source |= Q(Exists(CandidateSourceRecord.objects.filter(candidate_id=OuterRef("pk"))))
    return Candidate.objects.filter(source)


_UNSET = object()


def training_candidates_in_scope(actor, *, write=False, candidate_ids=None, scope=_UNSET):
    if scope is _UNSET:
        scope = _training_scope(actor)
    candidates = _local_candidates().select_related(
        "training_project", "training_department", "formal_source"
    )
    if candidate_ids is not None:
        candidates = candidates.filter(pk__in=candidate_ids)
    if scope is not None:
        candidates = candidates.filter(_training_scope_filter(actor, scope, write=write))
    return [
        candidate
        for candidate in candidates
        if _within_training_scope(actor, candidate, scope, write=write)
    ]


def local_training_candidates(actor, *, recruitment_number=None):
    _authorize(actor, "hr.view_candidate")
    scope = _training_scope(actor)
    can_edit = permits_onboarding_action(actor, "hr.change_candidate")
    can_create = permits_onboarding_action(actor, "hr.add_pendingonboarding")
    can_correct = scope is None and permits_onboarding_action(actor, CORRECT_TRAINING)
    candidates = (
        _local_candidates(legacy_only=True)
        .select_related("training_project", "training_department")
        .order_by("-pk")
    )
    if recruitment_number is not None and recruitment_number.strip():
        candidates = candidates.filter(details__recruitment_number=recruitment_number.strip())
    if scope is None and permits_material_review(actor):
        submitted = OnboardingMaterialIntake.objects.filter(
            Q(receipt__candidate_id=OuterRef("pk")) | Q(candidate_id=OuterRef("pk")),
            submitted_at__isnull=False,
        ).order_by("-pk")
        candidates = candidates.annotate(material_intake_id=Subquery(submitted.values("pk")[:1]))
    visible = [
        candidate for candidate in candidates if _within_training_scope(actor, candidate, scope)
    ]
    subsidies = subsidy_projections(actor, {row.pk: row.details for row in visible})
    rows = []
    for candidate in visible:
        subsidy = subsidies.get(candidate.pk)
        money = subsidy["money"] if subsidy else None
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
        third = training.get("day_3", {})
        own_second = (training.get("day_2_own") or {}) if "day_2_own" in training else second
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
                "day_two_own_outcome": own_second.get("outcome", "passed") if own_second else None,
                "day_three_outcome": third.get("outcome", "passed") if third else None,
                "subsidy_days": money["days"] if money else None,
                "subsidy_amount": money["amount"] if money else None,
                "training_subsidy": {**subsidy, "can_retry": subsidy["can_retry"] and can_assess}
                if subsidy
                else None,
                "reserve_requirement": latest.get("reserve_requirement"),
                "onboarding_id": second.get("onboarding_id"),
                "onboarding_link_issue": second.get("onboarding_link_issue"),
                "can_edit": can_assess,
                "can_create_onboarding": can_assess and can_create,
                "can_eliminate_first_day": not settings.HR_ONBOARDING_ENABLED,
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
    candidate = (
        _local_candidates(legacy_only=True).select_for_update().filter(pk=candidate_id).first()
    )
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
        and second.get("outcome") == "passed"
        and not second.get("onboarding_id")
        and permits_onboarding_action(actor, "hr.add_pendingonboarding")
        and _retry_training_link(actor, candidate, second)["onboarding_id"] is not None
    ):
        return
    reconcile_onboarding_material(number)


def training_scope_options(actor, *, kind, search):
    _authorize(actor, MANAGE_TRAINING_SCOPE)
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
def assign_training_scope(actor, candidate_id, *, kind, target_id, reason, expected_version=None):
    _authorize(actor, MANAGE_TRAINING_SCOPE)
    if _training_scope(actor) is not None:
        raise PermissionDenied
    reason = reason.strip()
    if not reason or len(reason) > 200:
        raise HttpError(422, "请填写培训归属的核对依据")
    lock_local_candidate_updates()
    candidate = _local_candidates().select_for_update().filter(pk=candidate_id).first()
    if candidate is None:
        raise HttpError(404, "未找到候选人")
    if candidate.training_checkouts.filter(match_state="matched").exists():
        raise HttpError(409, "已签退关联的培训项目已锁定，请核对原签退和培训事实")
    if _is_formal(candidate):
        if expected_version != training_scope_review_version(candidate):
            raise HttpError(409, "培训归属已变化，请刷新候选详情后重新核对")
    else:
        _authorize(actor, "hr.change_candidate")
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
    reviewed = False
    update_fields = ["training_project", "training_department", "updated_at"]
    if _is_formal(candidate):
        source = candidate.formal_source
        confirmation = training_scope_confirmation(
            source.snapshot, (project_id, department_id), manual=True
        )
        reviewed = (
            candidate.details.get(TRAINING_SCOPE_CONFIRMATION) != confirmation
            or TRAINING_SCOPE_UNVERIFIED in source.issues
        )
        candidate.details = {**candidate.details, TRAINING_SCOPE_CONFIRMATION: confirmation}
        update_fields.append("details")
        if TRAINING_SCOPE_UNVERIFIED in source.issues:
            source.issues = [issue for issue in source.issues if issue != TRAINING_SCOPE_UNVERIFIED]
            source.save(update_fields=["issues"])
    if before != after or reviewed:
        candidate.training_project_id, candidate.training_department_id = project_id, department_id
        candidate.save(update_fields=update_fields)
        if _is_formal(candidate):
            from ..services import schedule_formal_onboarding_registration

            schedule_formal_onboarding_registration(
                candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id")
            )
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
