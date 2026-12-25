"""Version project periods and count only confirmed company calendar workdays."""

from datetime import date, timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.organization import services as organization

from ..models import OnboardingHandoff, ProjectTrainingPolicyRevision
from ..project_training_schemas import MAX_TRAINING_POLICY_DAYS


def require_training_actor(actor):
    if (
        not actor
        or not actor.is_active
        or not actor.is_authenticated
        or iam.interactive_login_forbidden(actor.pk)
        or iam.person_access_ended(actor.pk)
    ):
        raise PermissionDenied


def training_permission(actor, code):
    require_training_actor(actor)
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, code) == "all"
    return actor.has_perm(code)


def _hr_training_handoffs(actor):
    from .onboarding_access import permits_onboarding_action

    if actor.pk == getattr(settings, "HR_ONBOARDING_BUSINESS_OWNER_USER_ID", None) and all(
        permits_onboarding_action(actor, permission)
        for permission in (
            "hr.view_candidate",
            "hr.manage_candidate_training_scope",
            "hr.correct_candidate_training",
            "hr.change_pendingonboarding",
        )
    ):
        return OnboardingHandoff.objects.filter(
            recipient_user=actor,
            recipient_role=OnboardingHandoff.RecipientRole.HR,
            item_kind=OnboardingHandoff.ItemKind.TRAINING,
            trigger=OnboardingHandoff.Trigger.PROJECT_ENDED,
            state__in=[OnboardingHandoff.State.OPEN, OnboardingHandoff.State.RESOLVED],
            project__status__in=TERMINAL_PROJECT_STATUSES,
        )
    return OnboardingHandoff.objects.none()


def _actor_may_assess_training(actor):
    return (
        training_permission(actor, "hr.assess_onboarding_candidates")
        if iam.business_permissions_enabled()
        else actor.has_perm("hr.change_candidate")
    )


def _actor_has_all_scope_assessment(actor):
    from .onboarding_access import permits_onboarding_action

    return permits_onboarding_action(actor, "hr.manage_candidate_training_scope") and (
        not iam.business_permissions_enabled()
        or permits_onboarding_action(actor, "hr.change_candidate")
    )


def assessment_project_ids(actor):
    from modules.annotation.services import member_project_ids

    require_training_actor(actor)
    if not settings.HR_ONBOARDING_ENABLED:
        return set()
    projects = set(member_project_ids(actor, "training_assess"))
    if _actor_may_assess_training(actor):
        if _actor_has_all_scope_assessment(actor):
            projects.update(
                Project.objects.exclude(status__in=TERMINAL_PROJECT_STATUSES).values_list(
                    "pk", flat=True
                )
            )
        else:
            person_id = iam.active_person_id(actor)
            if person_id:
                projects.update(
                    Project.objects.filter(
                        Q(pm_id=person_id) | Q(deputy_pm_id=person_id) | Q(mentor_pm_id=person_id)
                    ).values_list("pk", flat=True)
                )
    active = set(
        Project.objects.filter(pk__in=projects)
        .exclude(status__in=TERMINAL_PROJECT_STATUSES)
        .values_list("pk", flat=True)
    )
    active.update(_hr_training_handoffs(actor).values_list("project_id", flat=True))
    return active


def assessable_candidates(actor, candidates, *, projects):
    requested = {(project, candidate) for project, candidate in candidates if project in projects}
    project_ids = {project for project, _ in requested}
    terminal = set(
        Project.objects.filter(
            pk__in=project_ids, status__in=TERMINAL_PROJECT_STATUSES
        ).values_list("pk", flat=True)
    )
    assessable = {pair for pair in requested if pair[0] not in terminal}
    if terminal:
        handed_off = (
            _hr_training_handoffs(actor)
            .filter(
                project_id__in=terminal, candidate_id__in=[candidate for _, candidate in requested]
            )
            .values_list("project_id", "candidate_id")
        )
        assessable.update(requested.intersection(handed_off))
    return assessable


def can_assess_candidate(actor, candidate_id, project_id, *, projects=None):
    if not project_id:
        return False
    projects = assessment_project_ids(actor) if projects is None else projects
    return bool(assessable_candidates(actor, [(project_id, candidate_id)], projects=projects))


def assessment_department_ids(actor):
    from modules.organization.models import Organization

    require_training_actor(actor)
    if not settings.HR_ONBOARDING_ENABLED or not _actor_may_assess_training(actor):
        return set()
    active_departments = Organization.objects.filter(
        organization_type="DEPARTMENT",
        status="ACTIVE",
        deleted_at__isnull=True,
        company__status="ACTIVE",
        company__deleted_at__isnull=True,
    )
    if _actor_has_all_scope_assessment(actor):
        return set(active_departments.values_list("pk", flat=True))
    active_ids = list(active_departments.values_list("pk", flat=True))
    if not active_ids:
        return set()
    loaded = {row.pk: row for row in Organization.objects.all()}
    if not any(row.manager_user_id == actor.pk for row in loaded.values()):
        return set()
    context = {"departments": loaded}
    return {
        pk for pk in active_ids if organization.is_department_manager(actor, pk, context=context)
    }


def can_assess_department(actor, department_id, *, departments=None):
    if not department_id:
        return False
    departments = assessment_department_ids(actor) if departments is None else departments
    return department_id in departments


def policy_at(project_id, at):
    return (
        ProjectTrainingPolicyRevision.objects.filter(project_id=project_id, effective_at__lte=at)
        .order_by("-effective_at", "-version")
        .first()
    )


def current_policy_revisions(project_ids, *, at=None):
    ids = {project_id for project_id in project_ids if project_id}
    if not ids:
        return {}
    now = at or timezone.now()
    latest = {}
    rows = ProjectTrainingPolicyRevision.objects.filter(
        project_id__in=ids, effective_at__lte=now
    ).order_by("project_id", "-effective_at", "-version")
    for row in rows:
        if row.project_id not in latest:
            latest[row.project_id] = row
    return latest


def current_policy_days_map(project_ids, *, at=None):
    revisions = current_policy_revisions(project_ids, at=at)
    return {
        project_id: (revisions[project_id].days if project_id in revisions else 3)
        for project_id in project_ids
        if project_id
    }


def training_policies(actor, *, search=""):
    if not training_permission(actor, "hr.configure_project_training"):
        raise PermissionDenied
    projects = Project.objects.exclude(status__in=TERMINAL_PROJECT_STATUSES).order_by("-pk")
    term = (search or "").strip()
    if term:
        projects = projects.filter(
            Q(project_name__icontains=term) | Q(project_code__icontains=term)
        )
    project_rows = list(projects[:200])
    revisions = current_policy_revisions([project.pk for project in project_rows])
    return {
        "items": [
            {
                "project_id": project.pk,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "project_status": project.status,
                "days": revisions[project.pk].days if project.pk in revisions else 3,
                "version": revisions[project.pk].version if project.pk in revisions else 0,
                "updated_at": (
                    revisions[project.pk].effective_at if project.pk in revisions else None
                ),
                "can_configure": True,
            }
            for project in project_rows
        ]
    }


def training_policy(actor, project_id):
    from .onboarding_access import permits_onboarding_action

    require_training_actor(actor)
    configure = training_permission(actor, "hr.configure_project_training")
    if (
        not configure
        and project_id not in assessment_project_ids(actor)
        and not permits_onboarding_action(actor, "hr.manage_candidate_training_scope")
    ):
        raise PermissionDenied
    if not Project.objects.filter(pk=project_id).exists():
        raise HttpError(404, "未找到项目")
    current = policy_at(project_id, timezone.now())
    return {
        "project_id": project_id,
        "days": current.days if current else 3,
        "version": current.version if current else 0,
        "can_configure": configure,
    }


@transaction.atomic
def save_training_policy(actor, project_id, *, days, expected_version):
    if not training_permission(actor, "hr.configure_project_training"):
        raise PermissionDenied
    if type(days) is not int or days < 1 or days > MAX_TRAINING_POLICY_DAYS:
        raise HttpError(422, f"请填写 1～{MAX_TRAINING_POLICY_DAYS} 之间的正整数")
    project = Project.objects.select_for_update().filter(pk=project_id).first()
    if project is None:
        raise HttpError(404, "未找到项目")
    current = policy_at(project.pk, timezone.now())
    version = current.version if current else 0
    if expected_version != version:
        raise HttpError(409, "培训周期配置已变化，请刷新后重试")
    revision = ProjectTrainingPolicyRevision.objects.create(
        project=project,
        version=version + 1,
        days=days,
        changed_by=actor,
        effective_at=timezone.now(),
    )
    record_business_operation(
        actor=actor,
        action="project_training.policy_saved",
        object_type="project_training_policy",
        object_id=project.pk,
        before={"days": current.days if current else 3, "version": version},
        after={"days": days, "version": revision.version, "project_id": project.pk},
    )
    return training_policy(actor, project_id)


def _locked_calendar_schedule(*, revision, count, company_id, submitted_at):
    start = submitted_at.astimezone(timezone.get_default_timezone()).date()
    result = {
        "policy_revision": revision,
        "locked_days": count,
        "company_id": company_id,
        "started_on": start,
        "deadline_on": None,
        "calendar_issue": "",
    }
    if company_id is None:
        return {**result, "calendar_issue": "calendar_company_unknown"}
    cursor = start
    remaining = count
    while cursor <= date.max:
        through = min(date.max, cursor + timedelta(days=min(365, (date.max - cursor).days)))
        days = organization.company_calendar_projection(company_id, cursor, through)["days"]
        while cursor <= through:
            if cursor not in days:
                return {**result, "calendar_issue": "calendar_incomplete"}
            if days[cursor]:
                remaining -= 1
                if remaining == 0:
                    return {**result, "deadline_on": cursor}
            if cursor == date.max:
                return {**result, "calendar_issue": "calendar_incomplete"}
            cursor += timedelta(days=1)
    return {**result, "calendar_issue": "calendar_incomplete"}


def locked_schedule(project_id, submitted_at):
    """Read in bounded chunks, with no business ceiling on the configured period."""
    revision = policy_at(project_id, submitted_at)
    count = revision.days if revision else 3
    company_id = organization.sole_calendar_company_id()
    return _locked_calendar_schedule(
        revision=revision, count=count, company_id=company_id, submitted_at=submitted_at
    )


def locked_department_schedule(department, submitted_at):
    """Lock default 3-workday department training period on the company calendar."""
    company_id = (
        department.company_id
        if department is not None and department.company_id
        else organization.sole_calendar_company_id()
    )
    return _locked_calendar_schedule(
        revision=None, count=3, company_id=company_id, submitted_at=submitted_at
    )


def training_workday_dates(company_id, started_on, locked_days, *, limit=31):
    """Return the confirmed company-calendar workday dates for day 1..N (capped for UI display)."""
    if (
        company_id is None
        or started_on is None
        or not isinstance(locked_days, int)
        or locked_days < 1
    ):
        return []
    target = min(locked_days, limit)
    collected = []
    cursor = started_on
    while cursor <= date.max and len(collected) < target:
        through = min(date.max, cursor + timedelta(days=min(90, (date.max - cursor).days)))
        days = organization.company_calendar_projection(company_id, cursor, through)["days"]
        while cursor <= through and len(collected) < target:
            if cursor not in days:
                return collected
            if days[cursor]:
                collected.append(cursor)
            if cursor == date.max:
                return collected
            cursor += timedelta(days=1)
    return collected
