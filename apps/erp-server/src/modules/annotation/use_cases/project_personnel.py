"""Current responsibilities and observed participation, merged by person identity."""

from collections import defaultdict
from datetime import date, datetime

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q
from django.db.models.fields.json import KeyTextTransform
from django.http import Http404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from modules.hr import services as hr
from modules.hr.models import Candidate, OnboardingAnomaly, PendingOnboarding, Person

from ..models import (
    PersonnelArrangement,
    ProjectMember,
    ProjectOutputParticipation,
    ProjectRoleAssignment,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import project_for_actor, require_project_operation, visible_projects

ROLE_LABELS = {
    "ANNOTATOR": "标注员",
    "QC": "质检员",
    "TRIAL_PARTICIPANT": "试标人员",
    "MEMBER": "项目成员",
    "PM": "PM",
    "PA": "PA",
    "QA": "QA",
}
WORK_TYPE_LABELS = {
    "ANNOTATION": "标注",
    "LABELING": "标注",
    "QA": "质检",
    "QUALITY": "质检",
    "INSPECTION": "质检",
    "TRIAL": "试标",
    "COLLECTION": "采集",
    "REVIEW": "审核",
    "AUDIT": "审核",
    "OFFICIAL": "正式",
}


def authorize_personnel_handoff(actor, project_id, trigger, *, previous_pm_id=None, new_pm_id=None):
    """Validate the originating project action at the HR service boundary."""
    if trigger == "RESPONSIBLE_CHANGED":
        from .projects import _reassignment_handoff

        change = _reassignment_handoff.get()
        if change is not None:
            if change != (actor.pk, project_id, previous_pm_id, new_pm_id):
                raise PermissionDenied
            return
    project = project_for_actor(actor, project_id, include_members=True)
    if trigger == "RESPONSIBLE_CHANGED":
        require_project_operation(actor, project, "reassign_project")
    elif trigger == "PROJECT_ENDED":
        from .project_manual_close import manual_close_authorized
        from .project_read_authorization import ProjectReadAuthorization
        from .settlement_access import operation_allowed

        if project.status == "CLOSED" and manual_close_authorized(
            actor, project, ProjectReadAuthorization(actor, check_trial_role=True)
        ):
            return
        if not any(
            operation_allowed(actor, project, code)
            for code in (
                "annotation.approve_acceptance",
                "annotation.retry_acceptance_billing",
            )
        ):
            raise PermissionDenied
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
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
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


PERSON_FIELDS = (
    "employee_no",
    "name",
    "person_type",
    "special_plans",
    "status",
    "employment_status",
    "position__position_name",
)
SUBJECT_FIELDS = ("subject_code", "display_name", "identity_status", "is_active")
IDENTITY_FIELDS = (
    *(f"person__{field}" for field in PERSON_FIELDS),
    *(f"external_subject__{field}" for field in SUBJECT_FIELDS),
)


def _by_project(records):
    groups = defaultdict(list)
    for record in records:
        groups[record.project_id].append(record)
    return groups


def _matches_identity(search, employee_no, name):
    return not search or search in f"{employee_no or ''} {name}".casefold()


def _active_membership(member, now):
    return (
        member.status == "ACTIVE"
        and member.joined_at <= now
        and (member.exited_at is None or member.exited_at > now)
    )


def _personnel_rosters(projects, *, current_only, now, anomaly="", anomalies=None, search=""):
    if not projects:
        return
    project_ids = [project.pk for project in projects]
    owners = {
        project.pk: [
            (project.pm_id, "PM"),
            (project.deputy_pm_id, "代理 PM"),
            (project.mentor_pm_id, "带教 PM"),
        ]
        for project in projects
    }
    for project_id, person_id, role in (
        ProjectRoleAssignment.objects.filter(project_id__in=project_ids)
        .order_by("role", "person_id")
        .values_list("project_id", "person_id", "role")
    ):
        owners[project_id].append((person_id, role))
    people = (
        Person.objects.select_related("position")
        .only(*PERSON_FIELDS)
        .in_bulk({pk for entries in owners.values() for pk, _ in entries if pk})
    )

    members = _by_project(
        ProjectMember.objects.filter(project_id__in=project_ids)
        .filter(Q(joined_at__lte=now) | Q(exited_at__lte=now))
        .filter(Q(secondment_request__isnull=True) | Q(secondment_request__status="APPROVED"))
        .select_related("person__position", "external_subject")
        .only(
            "project_id",
            "status",
            "joined_at",
            "exited_at",
            "work_type",
            "project_role",
            *IDENTITY_FIELDS,
        )
        .order_by("pk")
    )
    candidates = defaultdict(list)
    candidate_ids = []
    for candidate in (
        Candidate.objects.filter(training_project_id__in=project_ids)
        .only("training_project_id", "details", "status")
        .order_by("pk")
    ):
        candidates[candidate.training_project_id].append(candidate)
        candidate_ids.append(str(candidate.pk))
    cases = defaultdict(list)
    for case in (
        PendingOnboarding.objects.annotate(
            training_candidate=KeyTextTransform("local_training_candidate_id", "details")
        )
        .filter(training_candidate__in=candidate_ids)
        .select_related("person__position")
        .only("status", *(f"person__{field}" for field in PERSON_FIELDS))
    ):
        cases[case.training_candidate].append(case)

    links = ProjectOutputParticipation.objects.filter(project_id__in=project_ids)
    if current_only:
        # Output contributes order, work types and history, but cannot make a relation current.
        # Use the already loaded identities to narrow the output query. Keep all member
        # rows for a matching person so historical work types and role ordering survive.
        internal_ids = {
            case.person_id
            for group in cases.values()
            for case in group
            if case.person_id
            and _matches_identity(search, case.person.employee_no, case.person.name)
        }
        external_ids = set()
        for group in members.values():
            for member in group:
                if not _active_membership(member, now):
                    continue
                if member.person_id:
                    person = member.person
                    if _matches_identity(search, person.employee_no, person.name):
                        internal_ids.add(member.person_id)
                elif member.external_subject_id:
                    subject = member.external_subject
                    if _matches_identity(search, subject.subject_code, subject.display_name):
                        external_ids.add(member.external_subject_id)
        links = links.filter(
            Q(person_id__in=internal_ids) | Q(external_subject_id__in=external_ids)
        )
    participation = _by_project(
        links.select_related("person__position", "external_subject")
        .only(
            "project_id",
            "work_types",
            "first_work_date",
            "last_work_date",
            "relation_review_state",
            *IDENTITY_FIELDS,
        )
        .order_by("person_id", "pk")
    )
    training = hr.project_training_personnel_states(project_ids) if candidates else {}
    # 初始名册可只建 WORK，不建 ProjectMember。调配结束的工作同样构成离项依据。
    transferred_out = set(
        PersonnelArrangement.objects.filter(
            project_id__in=project_ids,
            person_id__in={c.person_id for group in cases.values() for c in group if c.person_id},
            kind="WORK",
            status__in=["ENDED", "CANCELLED"],
            source__has_key="ended_by_transfer_id",
        ).values_list("project_id", "person_id")
    )
    anomaly_set = {
        token
        for raw in [*(anomalies or ()), anomaly]
        if isinstance(raw, str) and (token := raw.strip())
    }
    if anomaly_set:
        # Filter and display from a single read, even if HR resolves an anomaly mid-request.
        case_anomalies = _onboarding_anomalies(
            [case.pk for group in cases.values() for case in group]
        )
    for project in projects:
        rows = _merge_roster(
            project,
            owners[project.pk],
            people,
            members[project.pk],
            participation[project.pk],
            candidates[project.pk],
            training,
            transferred_out,
            cases,
            now,
        )
        if anomaly_set:
            rows = [
                row
                for row in rows
                if anomaly_set.intersection(case_anomalies.get(row.get("_case_id"), ()))
            ]
            for row in rows:
                row["onboarding_anomalies"] = case_anomalies[row["_case_id"]]
        yield project, rows


def _merge_roster(
    project,
    owners,
    people,
    members,
    participation,
    candidates,
    training,
    transferred_out,
    cases,
    now,
):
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
                "_role_sources": [],
                "_outputs": [],
                "current_member": False,
                "work_types": [],
                "first_work_date": None,
                "last_work_date": None,
                "relation_review_state": "NORMAL",
            }
        rows[key]["_role_sources"].append((role, source))
        return rows[key]

    def internal(person, role, source):
        row = add(
            f"person:{person.pk}",
            person.employee_no,
            person.name,
            person.position.position_name if person.position_id else "",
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
    member_person_ids = set()
    for member in members:
        if member.person_id:
            member_person_ids.add(member.person_id)
            current = (
                project.status not in TERMINAL_PROJECT_STATUSES
                and _active_membership(member, now)
                and member.person.status == "ACTIVE"
                and member.person.employment_status != Person.EmploymentStatus.LEFT
            )
            row = internal(member.person, member.project_role, "项目成员")
            row["current_member"] |= current
        elif member.external_subject_id:
            row = external(member.external_subject, member.project_role, "项目成员")
            row["current_member"] |= (
                project.status not in TERMINAL_PROJECT_STATUSES
                and _active_membership(member, now)
                and member.external_subject.is_active
                and member.external_subject.identity_status != "MERGED"
            )
        else:
            continue
        if member.work_type and member.work_type not in row["work_types"]:
            row["work_types"].append(member.work_type)
    for link in participation:
        if link.external_subject_id and link.external_subject.identity_status == "MERGED":
            continue
        row = (
            internal(link.person, "", "产出同步")
            if link.person_id
            else external(link.external_subject, "", "产出同步")
        )
        row["work_types"] = sorted(set(row["work_types"]) | set(link.work_types))
        # Output synchronization revises all four fields in one write. Keep this
        # version together even when its display fields are aggregated after pagination.
        row["_outputs"].append(
            (link.first_work_date, link.last_work_date, link.relation_review_state)
        )
    for candidate in candidates:
        current_training = training.get((project.pk, candidate.pk))
        if candidate.details.get("training_flow") == "project_v1" and current_training is None:
            continue
        candidate_row = _training_candidate_row(
            candidate, project_is_current=project.status not in TERMINAL_PROJECT_STATUSES
        )
        if current_training:
            candidate_row["candidate_id"] = candidate.pk
            candidate_row["_assessment"] = (
                current_training["state"] == "training" and current_training["current_member"]
            )
            candidate_row["current_member"] &= current_training["current_member"]
        matching_cases = cases.get(str(candidate.pk), [])
        case = matching_cases[0] if len(matching_cases) == 1 else None
        if len(matching_cases) > 1:
            candidate_row["relation_review_state"] = "PENDING_REVIEW"
            candidate_row["_assessment"] = False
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
        candidate_row["_case_id"] = case.pk if case else None
        if case and case.status != "ACTIVE":
            candidate_row["current_member"] = False
        if case and case.person_id:
            target = internal(case.person, "", "候选人培训")
            target["training_stage"] = candidate_row["training_stage"]
            target["_case_id"] = candidate_row["_case_id"]
            target["candidate_id"] = candidate.pk
            target["_assessment"] = candidate_row.get("_assessment", False)
            # 已有项目成员记录时以实际在项期间为准，历史培训不能恢复已退出的关系。
            if (
                case.person_id not in member_person_ids
                and (project.pk, case.person_id) not in transferred_out
            ):
                target["current_member"] |= (
                    candidate_row["current_member"]
                    and case.person.status == "ACTIVE"
                    and case.person.employment_status != "LEFT"
                )
        else:
            rows.setdefault(candidate_row["key"], candidate_row)
    return rows.values()


def _onboarding_anomalies(case_ids):
    anomalies = defaultdict(list)
    for case_id, kind in (
        OnboardingAnomaly.objects.filter(
            onboarding_id__in=case_ids, state__in=["OPEN", "NEEDS_REVIEW"]
        )
        .values_list("onboarding_id", "kind")
        .distinct()
    ):
        anomalies[case_id].append(kind)
    return anomalies


def _complete_personnel(actor, entries):
    """Resolve display fields and actionable links only for the rows returned to the caller."""
    from .external_people import _current_external_members

    conflicts = defaultdict(set)
    for subject_id, project_id in (
        _current_external_members()
        .filter(
            external_subject_id__in={
                row["external_subject_id"] for _, row in entries if row.get("external_subject_id")
            }
        )
        .values_list("external_subject_id", "project_id")
        .distinct()
    ):
        conflicts[subject_id].add(project_id)

    case_ids = {row["_case_id"] for _, row in entries if row.get("_case_id")}
    visible_cases = hr.visible_project_onboarding_case_ids(actor, case_ids)
    anomalies = _onboarding_anomalies(
        {
            row["_case_id"]
            for _, row in entries
            if row.get("_case_id") and "onboarding_anomalies" not in row
        }
    )
    assessable = hr.assessable_project_training_candidates(
        actor,
        [(project.pk, row["candidate_id"]) for project, row in entries if row.get("_assessment")],
    )
    cost_labels = hr.current_monthly_cost_labels(
        {row["person_id"] for _, row in entries if row.get("person_id")}
    )
    for project, row in entries:
        if "_role_sources" in row:
            role_sources = row.pop("_role_sources")
            row["roles"] = list(
                dict.fromkeys(ROLE_LABELS.get(role, role) for role, _ in role_sources if role)
            )
            row["sources"] = list(dict.fromkeys(source for _, source in role_sources))
        for first, last, state in row.pop("_outputs", []):
            row["first_work_date"] = min(row["first_work_date"] or first, first)
            row["last_work_date"] = max(row["last_work_date"] or last, last)
            row["relation_review_state"] = _merge_review_state(row["relation_review_state"], state)
        if conflicts.get(row.get("external_subject_id"), set()) - {project.pk}:
            row["relation_review_state"] = "PENDING_REVIEW"
        if "_case_id" in row:
            case_id = row.pop("_case_id")
            row.setdefault("onboarding_anomalies", anomalies.get(case_id, []))
            row["onboarding_id"] = case_id if case_id in visible_cases else None
        if "_assessment" in row:
            eligible = row.pop("_assessment")
            row["can_assess_training"] = (
                eligible and (project.pk, row["candidate_id"]) in assessable
            )
        if row.get("person_id"):
            cost_label = cost_labels[row["person_id"]]
            row["monthly_cost_label"] = {
                "month": cost_label["month"],
                "label": cost_label["label"],
                "pending": cost_label["pending"],
            }


def _roster_employment(raw, position, location):
    kind, label = hr.employment_type_display(raw)
    if kind in {"PART_TIME", "PART_TIME_LABOR"}:
        return "", True
    if "实习" in label or "INTERN" in raw.upper():
        for source in (raw, position, location):
            upper = source.upper()
            online = any(tag in upper for tag in ("线上", "远程", "ONLINE", "REMOTE"))
            offline = any(tag in upper for tag in ("线下", "现场", "OFFLINE", "ONSITE"))
            if online or offline:
                if online and offline:
                    break
                return ("线上实习生" if online else "线下实习生"), False
        return "实习生", False
    return ("" if kind == "unfilled" else label), False


def _current_roster_fields(actor, project, entries):
    from modules.payroll.services import monthly_cost_rates

    from .external_people import current_part_time_subject_q
    from .operations.access import _denied, authorization
    from .operations.cost_visibility import cost_visibility_decision

    current = [row for _, row in entries if row["current_member"]]
    if not current:
        return
    auth = authorization(actor)
    denied = any(
        _denied(auth, code, project.pm_id)
        for code in ("view_project", "view_project_cost_details", "view_operating_cost")
    )
    can_read_cost = not denied and (
        "cost" in auth["member_permissions"].get(project.pk, ())
        or cost_visibility_decision(actor, project, auth=auth).details.allowed
    )
    people = Person.objects.filter(pk__in=[r.get("person_id") for r in current])
    locations = people.filter(
        Q(work_location_ref__validity_mode="ALWAYS_ENABLED")
        | Q(
            work_location_ref__validity_mode="DATE_RANGE",
            work_location_ref__valid_from__lte=timezone.localdate(),
            work_location_ref__valid_until__gte=timezone.localdate(),
        ),
        work_location_ref__deleted_at=None,
        work_location_ref__status="IN_USE",
    )
    places = dict(locations.values_list("pk", "work_location_ref__name"))
    types = dict(people.values_list("pk", "employment_type"))
    part_time = set(
        ProjectMember.objects.filter(
            current_part_time_subject_q(),
            project=project,
            external_subject__is_active=True,
            external_subject_id__in=[
                r["external_subject_id"] for r in current if r.get("external_subject_id")
            ],
        ).values_list("external_subject_id", flat=True)
    )
    if can_read_cost:
        cost_labels_map = hr.current_monthly_cost_labels(
            {r["person_id"] for r in current if r.get("person_id")}
        )
    else:
        cost_labels_map = {}
    rates = None
    for row in current:
        pk = row.get("person_id")
        if pk in types:
            row["roster_employment_type"], row["roster_is_part_time"] = _roster_employment(
                types[pk], row["position"], places.get(pk, "")
            )
        else:
            row["roster_is_part_time"] = row.get("external_subject_id") in part_time
        label = row.get("monthly_cost_label")
        if can_read_cost and label and label["label"]:
            full_label = cost_labels_map.get(pk, {}) if pk else {}
            special_rate_raw = full_label.get("special_daily_rate")
            if special_rate_raw is not None:
                from decimal import Decimal

                rate = Decimal(str(special_rate_raw))
            else:
                if rates is None:
                    rates = monthly_cost_rates(label["month"])
                rate = rates.get(label["label"])
            row["roster_cost"] = {
                "month": label["month"],
                "daily_rate": f"{rate:.2f}" if rate is not None else None,
            }


def project_personnel(actor, project_id):
    project = project_for_actor(actor, project_id, include_members=True)
    entries = [
        (project, row)
        for _, rows in _personnel_rosters([project], current_only=False, now=timezone.now())
        for row in rows
    ]
    _complete_personnel(actor, entries)
    _current_roster_fields(actor, project, entries)
    return [row for _, row in entries]


@sensitive_variables()
def project_personnel_profile(actor, project_id, key):
    """返回指定项目内成员的脱敏用人画像；严禁越权查询项目外人员或透出 HR 隐私字段。"""
    row = next((item for item in project_personnel(actor, project_id) if item["key"] == key), None)
    if row is None:
        raise Http404
    profile = hr.project_person_staffing_profile(row["person_id"]) if row.get("person_id") else None
    special_plans = list(
        dict.fromkeys(
            plan.strip()
            for plan in [
                *(row.get("special_plans") or []),
                *(profile["special_plans"] if profile else []),
            ]
            if isinstance(plan, str) and plan.strip()
        )
    )
    return {
        "key": row["key"],
        "person_id": row.get("person_id"),
        "employee_no": row.get("employee_no") or (profile["employee_no"] or "" if profile else ""),
        "name": row["name"],
        "position": row.get("position") or "",
        "roster_employment_type": row.get("roster_employment_type", ""),
        "roster_is_part_time": row.get("roster_is_part_time", False),
        "member_type": row.get("member_type") or "INTERNAL",
        "identity_status": row.get("identity_status"),
        "current_member": bool(row.get("current_member")),
        "roles": list(row.get("roles") or []),
        "sources": list(row.get("sources") or []),
        "work_types": list(row.get("work_types") or []),
        "first_work_date": row.get("first_work_date"),
        "last_work_date": row.get("last_work_date"),
        "relation_review_state": row.get("relation_review_state") or "NORMAL",
        "training_stage": row.get("training_stage"),
        "onboarding_anomalies": list(row.get("onboarding_anomalies") or []),
        "special_plans": special_plans,
        "monthly_cost_label": (profile["monthly_cost_label"] if profile else None)
        or row.get("monthly_cost_label"),
        "has_master_profile": profile is not None,
        "employment_status": profile["employment_status"] if profile else None,
        "department_name": profile["department_name"] if profile else None,
        "position_name": profile["position_name"] if profile else None,
        "work_location_name": profile["work_location_name"] if profile else None,
        "manager_name": profile["manager_name"] if profile else None,
        "gender": profile["gender"] if profile else None,
        "work_email": profile["work_email"] if profile else None,
        "company_feishu_account": profile["company_feishu_account"] if profile else None,
        "company_feishu_account_conflict": (
            profile["company_feishu_account_conflict"] if profile else False
        ),
        "employment_type": profile["employment_type"] if profile else None,
        "personnel_stage": profile["personnel_stage"] if profile else None,
        "job_level": profile["job_level"] if profile else None,
        "hire_date": profile["hire_date"] if profile else None,
        "on_duty_days": profile["on_duty_days"] if profile else None,
        "onboarding_contract_status": profile["onboarding_contract_status"] if profile else None,
        "background": (
            {
                **profile["background"],
                "education_attachments": [
                    {
                        "name": item["name"],
                        "download_url": (
                            f"/api/v1/annotation-projects/projects/{project_id}/personnel/"
                            f"{row['key']}/education-attachments/{item['attachment_key']}"
                        ),
                        "state": item["state"],
                        "observed_at": item["observed_at"],
                        "current_source_available": item["current_source_available"],
                    }
                    for item in profile["background"].get("education_attachments", [])
                ],
            }
            if profile
            else None
        ),
    }


@sensitive_variables()
def download_project_personnel_education_attachment(actor, project_id, key, attachment_key):
    """下载项目内成员的白名单学历证明附件；先校验项目访问权与成员归属。"""
    row = next((item for item in project_personnel(actor, project_id) if item["key"] == key), None)
    if row is None or not row.get("person_id"):
        raise Http404
    return hr.download_project_person_education_attachment(row["person_id"], attachment_key)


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
    project_ids=None,
    search="",
    member_type="",
    member_types=None,
    training_stage="",
    training_stages=None,
    anomaly="",
    anomalies=None,
    special_plan="",
    special_plans=None,
    work_type="",
    work_types=None,
    offset=0,
    limit=20,
):
    from ninja.errors import HttpError

    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    projects = visible_projects(actor, include_members=True)
    projects = projects.only(
        "pk", "status", "project_code", "project_name", "pm_id", "deputy_pm_id", "mentor_pm_id"
    )
    now = timezone.now()
    requested_project_ids = list(
        dict.fromkeys([*(project_ids or ()), *([project_id] if project_id is not None else ())])
    )
    if requested_project_ids:
        matched = list(projects.filter(pk__in=requested_project_ids).order_by("pk"))
        if len(matched) != len(requested_project_ids):
            raise Http404
        projects = [p for p in matched if p.status not in TERMINAL_PROJECT_STATUSES]
    else:
        # Duties and output alone cannot make a person current. Keep the detailed
        # merge for eligible projects, including their historical work types and role order.
        active_member = ProjectMember.objects.filter(
            project_id=OuterRef("pk"), status="ACTIVE", joined_at__lte=now
        ).filter(Q(exited_at__isnull=True) | Q(exited_at__gt=now))
        active_candidate = Candidate.objects.filter(
            training_project_id=OuterRef("pk"), status="ACTIVE"
        )
        projects = list(
            projects.exclude(status__in=TERMINAL_PROJECT_STATUSES)
            .filter(Exists(active_member) | Exists(active_candidate))
            .order_by("pk")
        )

    search = search.strip().casefold()
    member_type_set = {
        token
        for raw in [*(member_types or ()), member_type]
        if isinstance(raw, str) and (token := raw.strip())
    }
    training_stage_set = {
        token
        for raw in [*(training_stages or ()), training_stage]
        if isinstance(raw, str) and (token := raw.strip())
    }
    special_plan_terms = [
        token.casefold()
        for raw in [*(special_plans or ()), special_plan]
        if isinstance(raw, str) and (token := raw.strip())
    ]
    work_type_terms = [
        token.casefold()
        for raw in [*(work_types or ()), work_type]
        if isinstance(raw, str) and (token := raw.strip())
    ]
    count = 0
    people = set()
    page = []
    for project, rows in _personnel_rosters(
        projects, current_only=True, now=now, anomaly=anomaly, anomalies=anomalies, search=search
    ):
        for row in rows:
            if not row["current_member"]:
                continue
            if not _matches_identity(search, row["employee_no"], row["name"]):
                continue
            if member_type_set and row["member_type"] not in member_type_set:
                continue
            if training_stage_set and (row.get("training_stage") or "") not in training_stage_set:
                continue
            if special_plan_terms and not any(
                term in str(plan).casefold()
                for plan in row.get("special_plans", [])
                for term in special_plan_terms
            ):
                continue
            if work_type_terms:
                row_work_type_forms = {
                    candidate
                    for raw_wt in row["work_types"]
                    if isinstance(raw_wt, str) and raw_wt.strip()
                    for candidate in (
                        raw_wt.strip().casefold(),
                        WORK_TYPE_LABELS.get(raw_wt.strip().upper(), raw_wt.strip()).casefold(),
                    )
                }
                if not any(
                    term in candidate
                    for candidate in row_work_type_forms
                    for term in work_type_terms
                ):
                    continue
            if offset <= count < offset + limit:
                page.append((project, row))
            count += 1
            people.add(row["key"])
    _complete_personnel(actor, page)
    return {
        "count": count,
        "people_count": len(people),
        "items": [
            {
                **row,
                "project_id": project.pk,
                "project_code": project.project_code,
                "project_name": project.project_name,
            }
            for project, row in page
        ],
    }
