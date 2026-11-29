"""Current responsibilities and observed participation, merged by person identity."""

from datetime import date

from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

from modules.hr.models import Candidate, OnboardingAnomaly, PendingOnboarding, Person

from ..models import ProjectMember, ProjectOutputParticipation
from ..project_roles import role_owners
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import project_for_actor, require_project_operation, visible_projects

ROLE_LABELS = {
    "ANNOTATOR": "标注员",
    "TRIAL_PARTICIPANT": "试标人员",
    "PM": "PM",
    "PA": "PA",
    "QA": "QA",
}


def authorize_personnel_handoff(actor, project_id, trigger):
    """Validate the originating project action at the HR service boundary."""
    project = project_for_actor(actor, project_id, include_members=True)
    if trigger == "RESPONSIBLE_CHANGED":
        require_project_operation(actor, project, "reassign_project")
    elif trigger == "PROJECT_ENDED":
        from .settlement_access import operation_allowed, require_operation

        if not any(
            operation_allowed(actor, project, code)
            for code in (
                "annotation.approve_acceptance",
                "annotation.confirm_acceptance",
                "annotation.retry_acceptance_billing",
            )
        ):
            require_operation(actor, project, "annotation.close_project")
    else:
        from ninja.errors import HttpError

        raise HttpError(422, "不支持的人员交接类型")


def _merge_review_state(current, incoming):
    if "PENDING_REVIEW" in {current, incoming}:
        return "PENDING_REVIEW"
    if "HISTORICAL" in {current, incoming}:
        return "HISTORICAL"
    return "NORMAL"


def _candidate_date(value):
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _candidate_text(value):
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _training_candidate_row(candidate, *, project_is_current):
    details = candidate.details if isinstance(candidate.details, dict) else {}
    training = details.get("local_training") or {}
    day_one = training.get("day_1") or {}
    day_two = training.get("day_2") or {}
    outcomes = {day_one.get("outcome"), day_two.get("outcome")}
    terminated = bool(details.get("training_terminated_at"))
    current_member = (
        project_is_current
        and candidate.status == "ACTIVE"
        and not terminated
        and not outcomes.intersection({"eliminated", "reserve"})
    )
    name = (
        _candidate_text(details.get("name"))
        or _candidate_text(details.get("姓名"))
        or "待核对候选人"
    )
    role = (
        _candidate_text(details.get("role"))
        or _candidate_text(details.get("position"))
        or _candidate_text(details.get("应聘岗位"))
    )
    arrival = _candidate_date(details.get("arrival_date"))
    return {
        "key": f"candidate:{candidate.pk}",
        "employee_no": _candidate_text(details.get("employee_no")),
        "name": name,
        "position": role,
        "member_type": "INTERNAL",
        "external_subject_id": None,
        "identity_status": None,
        "roles": ["培训人员"],
        "sources": ["候选人培训"],
        "current_member": current_member,
        "work_types": [],
        "first_work_date": arrival,
        "last_work_date": None,
        "relation_review_state": "NORMAL",
    }


def project_personnel(actor, project_id):
    project = project_for_actor(actor, project_id, include_members=True)
    owners = [
        (project.pm_id, "PM"),
        (project.deputy_pm_id, "代理 PM"),
        (project.mentor_pm_id, "带教 PM"),
    ]
    owners.extend(role_owners(project))
    people = {
        person.pk: person
        for person in Person.objects.filter(pk__in=[pk for pk, _ in owners if pk]).select_related(
            "position"
        )
    }
    rows = {}

    def add(key, employee_no, name, position, role, source):
        if key not in rows:
            rows[key] = {
                "key": key,
                "employee_no": employee_no or "",
                "name": name,
                "position": position,
                "member_type": "INTERNAL",
                "external_subject_id": None,
                "identity_status": None,
                "roles": [],
                "sources": [],
                "current_member": False,
                "work_types": [],
                "first_work_date": None,
                "last_work_date": None,
                "relation_review_state": "NORMAL",
            }
        label = ROLE_LABELS.get(role, role)
        if label and label not in rows[key]["roles"]:
            rows[key]["roles"].append(label)
        if source not in rows[key]["sources"]:
            rows[key]["sources"].append(source)
        return rows[key]

    def internal(person, role, source):
        row = add(
            f"person:{person.pk}",
            person.employee_no,
            person.name,
            person.position.position_name if person.position else "",
            role,
            source,
        )
        row["member_type"] = person.person_type
        row["person_id"] = person.pk
        row["special_plans"] = (
            person.special_plans if isinstance(person.special_plans, list) else []
        )
        return row

    def external(subject, role, source):
        row = add(
            f"external:{subject.pk}", subject.subject_code, subject.display_name, "", role, source
        )
        row.update(
            member_type="EXTERNAL",
            external_subject_id=subject.pk,
            identity_status=subject.identity_status,
        )
        return row

    for pk, role in owners:
        if pk in people:
            internal(people[pk], role, "职责配置")
    now = timezone.now()
    members = (
        ProjectMember.objects.filter(project=project)
        .filter(Q(joined_at__lte=now) | Q(exited_at__lte=now))
        .select_related("person__position", "external_subject", "secondment_request")
        .order_by("pk")
    )
    for member in members:
        secondment = getattr(member, "secondment_request", None)
        if secondment is not None and secondment.status != "APPROVED":
            continue
        if member.person_id:
            current = (
                project.status not in TERMINAL_PROJECT_STATUSES
                and member.status == "ACTIVE"
                and member.joined_at <= now
                and (member.exited_at is None or member.exited_at > now)
                and member.person.status == "ACTIVE"
                and member.person.employment_status != Person.EmploymentStatus.LEFT
            )
            row = internal(member.person, member.project_role, "项目成员")
            row["current_member"] |= current
        elif member.external_subject_id:
            row = external(member.external_subject, member.project_role, "项目成员")
            row["current_member"] |= (
                project.status not in TERMINAL_PROJECT_STATUSES
                and member.status == "ACTIVE"
                and member.joined_at <= now
                and (member.exited_at is None or member.exited_at > now)
                and member.external_subject.is_active
                and member.external_subject.identity_status != "MERGED"
            )
        else:
            continue
        if member.work_type and member.work_type not in row["work_types"]:
            row["work_types"].append(member.work_type)
    participation = (
        ProjectOutputParticipation.objects.filter(project=project)
        .select_related("person__position", "external_subject")
        .order_by("person_id", "pk")
    )
    for link in participation:
        if link.external_subject_id and link.external_subject.identity_status == "MERGED":
            continue
        row = (
            internal(link.person, "", "产出同步")
            if link.person_id
            else external(link.external_subject, "", "产出同步")
        )
        row["work_types"] = sorted(set(row["work_types"]) | set(link.work_types))
        row["first_work_date"] = min(
            row["first_work_date"] or link.first_work_date, link.first_work_date
        )
        row["last_work_date"] = max(
            row["last_work_date"] or link.last_work_date, link.last_work_date
        )
        row["relation_review_state"] = _merge_review_state(
            row["relation_review_state"], link.relation_review_state
        )
    candidates = Candidate.objects.filter(training_project_id=project.pk).only(
        "pk", "details", "status"
    )
    from modules.hr.services import project_training_personnel, visible_project_onboarding_case_ids

    training = project_training_personnel(actor, project.pk)
    cases = {}
    for case in (
        PendingOnboarding.objects.annotate(
            training_candidate=KeyTextTransform("local_training_candidate_id", "details")
        )
        .filter(training_candidate__in=[str(pk) for pk in candidates.values_list("pk", flat=True)])
        .select_related("person__position")
    ):
        cases.setdefault(case.training_candidate, []).append(case)
    case_ids = [case.pk for group in cases.values() for case in group]
    visible_cases = visible_project_onboarding_case_ids(actor, case_ids)
    anomalies = {}
    for case_id, kind in (
        OnboardingAnomaly.objects.filter(
            onboarding__in=case_ids,
            state__in=["OPEN", "NEEDS_REVIEW"],
        )
        .values_list("onboarding_id", "kind")
        .distinct()
    ):
        anomalies.setdefault(case_id, []).append(kind)
    for candidate in candidates:
        current_training = training.get(candidate.pk)
        if candidate.details.get("training_flow") == "project_v1" and current_training is None:
            continue
        candidate_row = _training_candidate_row(
            candidate, project_is_current=project.status not in TERMINAL_PROJECT_STATUSES
        )
        if current_training:
            candidate_row["candidate_id"] = candidate.pk
            candidate_row["can_assess_training"] = current_training["can_assess"]
            candidate_row["current_member"] &= current_training["current_member"]
        matching_cases = cases.get(str(candidate.pk), [])
        case = matching_cases[0] if len(matching_cases) == 1 else None
        if len(matching_cases) > 1:
            candidate_row["relation_review_state"] = "PENDING_REVIEW"
            candidate_row["can_assess_training"] = False
        local = candidate.details.get("local_training") or {}
        candidate_row["candidate_id"] = candidate.pk
        day_one = (local.get("day_1") or {}).get("outcome")
        day_two = (local.get("day_2") or {}).get("outcome")
        if current_training:
            candidate_row["training_stage"] = current_training["state"]
        elif day_two in {"passed", "eliminated", "reserve"}:
            candidate_row["training_stage"] = day_two
        elif day_one == "eliminated":
            candidate_row["training_stage"] = "eliminated"
        else:
            candidate_row["training_stage"] = "day_2" if day_one == "passed" else "day_1"
        labels = candidate.details.get("training_plan")
        labels = [labels] if isinstance(labels, str) else labels
        candidate_row["special_plans"] = (
            [
                label
                for label in (labels or [])
                if isinstance(label, str) and label.strip() and label != "无"
            ]
            if isinstance(labels, (list, type(None)))
            else []
        )
        candidate_row["onboarding_anomalies"] = anomalies.get(case.pk, []) if case else []
        candidate_row["onboarding_id"] = case.pk if case and case.pk in visible_cases else None
        if case and case.status != "ACTIVE":
            candidate_row["current_member"] = False
        if case and case.person_id:
            target = internal(case.person, "", "候选人培训")
            target["training_stage"] = candidate_row["training_stage"]
            target["onboarding_anomalies"] = candidate_row["onboarding_anomalies"]
            target["candidate_id"] = candidate.pk
            target["onboarding_id"] = candidate_row["onboarding_id"]
            target["can_assess_training"] = candidate_row.get("can_assess_training", False)
            target["current_member"] |= (
                candidate_row["current_member"]
                and case.person.status == "ACTIVE"
                and case.person.employment_status != "LEFT"
            )
        else:
            rows.setdefault(candidate_row["key"], candidate_row)
    from .external_people import _current_external_members

    for row in rows.values():
        subject_id = row.get("external_subject_id")
        if (
            subject_id
            and _current_external_members()
            .filter(external_subject_id=subject_id)
            .exclude(project=project)
            .exists()
        ):
            row["relation_review_state"] = "PENDING_REVIEW"
    return list(rows.values())


def project_personnel_output_history(
    actor, project_id, key, *, output_project_id, offset, limit, request=None
):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404
    from ninja.errors import HttpError

    from modules.audit.services import record_output_person_read

    from ..models import ProjectOutputConfiguration, ProjectOutputFact
    from .output_access import output_authorization, output_project_allowed
    from .output_queries import records
    from .output_trial_scope import trial_output_filter

    query = {"offset": offset, "limit": limit}
    try:
        row = next((row for row in project_personnel(actor, project_id) if row["key"] == key), None)
        if row is None:
            raise Http404
        if row.get("person_id"):
            identity = {"person_id": row["person_id"]}
        elif row.get("external_subject_id"):
            identity = {"external_subject_id": row["external_subject_id"]}
        else:
            return {"projects": [], "count": 0, "items": []}
        rows = ProjectOutputFact.objects.filter(
            trial_output_filter(), record_kind="DETAIL", **identity
        )
        project_ids = rows.order_by().values("project_id").distinct()
        available = visible_projects(actor, include_members=True).filter(
            Q(pk=project_id) | Q(pk__in=project_ids)
        )
        authorization = output_authorization(actor)
        projects = {
            project.pk: project.project_name
            for project in available.order_by("project_name", "pk")
            if output_project_allowed(actor, project, authorization=authorization)
        }
        if not projects or (output_project_id is not None and output_project_id not in projects):
            raise PermissionDenied
        scope = [output_project_id] if output_project_id is not None else projects
        result = records(rows.filter(project_id__in=scope), query)
    except (PermissionDenied, Http404, HttpError):
        record_output_person_read(
            actor=actor, project_id=project_id, query=query, outcome="denied", request=request
        )
        raise
    record_output_person_read(
        actor=actor,
        project_id=project_id,
        query=query,
        outcome="succeeded",
        result_count=result["count"],
        identity=identity,
        request=request,
    )
    sources = dict(
        ProjectOutputConfiguration.objects.filter(project_id__in=projects).values_list(
            "project_id", "logical_source_id"
        )
    )
    return {
        **result,
        "projects": [
            {"id": pk, "name": name, "logical_source_id": sources.get(pk)}
            for pk, name in projects.items()
        ],
    }


def project_personnel_summary(
    actor,
    *,
    project_id=None,
    search="",
    member_type="",
    training_stage="",
    anomaly="",
    special_plan="",
    work_type="",
    offset=0,
    limit=20,
):
    from ninja.errors import HttpError

    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    projects = visible_projects(actor, include_members=True)
    if project_id is not None:
        project_for_actor(actor, project_id, include_members=True)
        projects = projects.filter(pk=project_id)
    result = []
    for project in projects.order_by("pk"):
        for row in project_personnel(actor, project.pk):
            if not row["current_member"]:
                continue
            if search.strip().casefold() not in f"{row['employee_no']} {row['name']}".casefold():
                continue
            if member_type and row["member_type"] != member_type:
                continue
            if training_stage and row.get("training_stage") != training_stage:
                continue
            if anomaly and anomaly not in row.get("onboarding_anomalies", []):
                continue
            if special_plan and special_plan not in row.get("special_plans", []):
                continue
            if work_type and work_type not in row["work_types"]:
                continue
            result.append(
                {
                    **row,
                    "project_id": project.pk,
                    "project_code": project.project_code,
                    "project_name": project.project_name,
                }
            )
    return {
        "count": len(result),
        "people_count": len({row["key"] for row in result}),
        "items": result[offset : offset + limit],
    }
