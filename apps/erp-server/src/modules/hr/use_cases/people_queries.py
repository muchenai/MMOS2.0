"""人员目录的只读投影；任职资格经 IAM 公开服务统一计算。"""

from datetime import date

from django.core.exceptions import PermissionDenied
from django.db.models import F, OuterRef, Q, Subquery, TextField, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, NullIf, Trim, Upper
from django.utils import timezone
from ninja.errors import HttpError

from ..models import (
    Candidate,
    OnboardingSigningReceipt,
    PendingOnboarding,
    Person,
    PersonnelChange,
    ProbationConversion,
)
from .monthly_cost_labels import (
    current_label_month,
    current_monthly_cost_labels,
    empty_monthly_cost_label,
    pending_label_people,
)
from .people import require_people_admin

ASSIGNMENT_ISSUES = {
    "VALID": None,
    "PERSON_INELIGIBLE": "人员状态不符合有效内部人员要求",
    "COMPANY_UNCONFIRMED": "公司归属未确认",
    "NO_CURRENT_ASSIGNMENT": "没有当前有效主任职",
    "ASSIGNMENT_CONFLICT": "存在多个当前有效主任职",
    "PROJECTION_CONFLICT": "当前任职与人员资料不一致",
    "STRUCTURE_INVALID": "公司、部门、职位或主管关系无效",
    "READ_CHANGED": "读取期间任职资料发生变化，请重新查询",
}

_INTERNSHIP_TYPES = {
    "INTERN",
    "INTERNSHIP",
    "STUDENT_INTERN",
    "FORMER_INTERN",
    "实习生",
    "在校实习生",
    "往届实习生",
}
_REEMPLOYED_TYPES = {"REEMPLOYED", "REHIRED", "LABOR_REHIRED", "返聘", "劳务返聘"}


def _resource(row, prefix):
    if row is None:
        return None
    return {
        "id": row.pk,
        "name": getattr(row, prefix + "_name"),
        "code": getattr(row, prefix + "_code"),
    }


def _filter_resource_options(rows, relation, name, code):
    values = (
        rows.exclude(**{relation: None})
        .values_list(relation, name, code)
        .order_by(name, relation)
        .distinct()
    )
    return [{"id": pk, "name": label, "code": key or ""} for pk, label, key in values]


def _people_filter_options(rows):
    # 选项来自当前账号可见的全部人员，避免泄露其他部门，也避免翻页后选项消失。
    return {
        "departments": _filter_resource_options(
            rows,
            "organization_id",
            "organization__organization_name",
            "organization__organization_code",
        ),
        "positions": _filter_resource_options(
            rows, "position_id", "position__position_name", "position__position_code"
        ),
        "work_locations": _filter_resource_options(
            rows, "work_location_ref_id", "work_location_ref__name", "work_location_ref__code"
        ),
        "managers": _filter_resource_options(
            rows, "manager_id", "manager__name", "manager__employee_no"
        ),
        "employment_types": list(
            rows.exclude(employment_type="")
            .values_list("employment_type", flat=True)
            .order_by("employment_type")
            .distinct()
        ),
    }


def _personnel_stage(person):
    """Use explicit employment-type codes before probation facts.

    Unknown or empty source values remain unclassified. The directory must not
    infer an internship or rehire stage from a job title or a person's name.
    """
    employment_type = (person.employment_type or "").strip()
    normalized = employment_type.upper()
    if employment_type in _INTERNSHIP_TYPES or normalized in _INTERNSHIP_TYPES:
        return "INTERNSHIP"
    if employment_type in _REEMPLOYED_TYPES or normalized in _REEMPLOYED_TYPES:
        return "REEMPLOYED"
    if person.probation_status in (
        Person.ProbationStatus.PROBATION,
        Person.ProbationStatus.REGULAR,
    ):
        return person.probation_status
    return None


def visible_directory_people(actor):
    """Read-only scope shared by the personnel list, pickers and image delivery."""
    from modules.iam.services import business_permissions_enabled, business_read_scope

    if business_permissions_enabled():
        return Person.objects.filter(business_read_scope(actor, "hr.view_people").people_filter())
    require_people_admin(actor)
    return Person.objects.all()


def people_page(
    actor,
    *,
    search="",
    offset=0,
    limit=50,
    employment_status=None,
    probation_status=None,
    personnel_stage=None,
    onboarding_contract_status=None,
    department_id=None,
    position_id=None,
    work_location_id=None,
    manager_id=None,
    employment_type=None,
    include_filter_options=False,
    cost_label_pending=False,
    cost_month=None,
    hire_from=None,
    hire_to=None,
):
    # 必须先检查权限，再读取任何人员或任职数据；授权上下文不复用为写准入。
    rows = visible_directory_people(actor)
    if hire_from and hire_to and hire_from > hire_to:
        raise HttpError(422, "入职日期起点不能晚于终点")
    # 先按权限限定可见人员，再筛选和计数，分页总数才与列表一致。
    scoped_rows = rows
    term = (search or "").strip()
    if term:
        rows = rows.filter(Q(name__icontains=term) | Q(employee_no__icontains=term))
    filters = {
        "organization_id": department_id,
        "position_id": position_id,
        "work_location_ref_id": work_location_id,
        "manager_id": manager_id,
        "employment_type": employment_type,
        "employment_status": employment_status,
        "probation_status": probation_status,
    }
    rows = rows.filter(**{field: value for field, value in filters.items() if value is not None})
    if hire_from is not None or hire_to is not None:
        rows = rows.alias(effective_hire_date=Coalesce("hire_date", "probation_start_date"))
        if hire_from is not None:
            rows = rows.filter(effective_hire_date__gte=hire_from)
        if hire_to is not None:
            rows = rows.filter(effective_hire_date__lte=hire_to)
    if cost_month is not None:
        if cost_month.day != 1 or cost_month < date(2026, 12, 1):
            raise HttpError(422, "请选择有效的成本月份（不早于 2026-12-01）")
        resolved_cost_month = cost_month
    else:
        resolved_cost_month = current_label_month()
    if cost_label_pending:
        rows = pending_label_people(rows, resolved_cost_month)
    if personnel_stage is not None:
        rows = rows.alias(normalized_type=Upper(Trim("employment_type")))
        if personnel_stage == "INTERNSHIP":
            rows = rows.filter(normalized_type__in=_INTERNSHIP_TYPES)
        elif personnel_stage == "REEMPLOYED":
            rows = rows.filter(normalized_type__in=_REEMPLOYED_TYPES)
        else:
            rows = rows.exclude(normalized_type__in=_INTERNSHIP_TYPES | _REEMPLOYED_TYPES)
            if personnel_stage == "UNKNOWN":
                rows = rows.exclude(probation_status__in=["PROBATION", "REGULAR"])
            else:
                rows = rows.filter(probation_status=personnel_stage)
    if onboarding_contract_status == "UNSIGNED":
        latest = (
            _current_onboarding_rows().filter(person_id=OuterRef("pk")).values("contract_state")[:1]
        )
        rows = rows.alias(contract_state=Subquery(latest)).filter(contract_state="unsigned")
    count = rows.count()
    page = list(
        rows.select_related(
            "company", "organization", "position", "work_location_ref", "manager"
        ).order_by("person_id")[offset : offset + limit]
    )
    result = {"count": count, "items": directory_entries(page, cost_month=resolved_cost_month)}
    if include_filter_options:
        result["filter_options"] = _people_filter_options(scoped_rows)
    return result


def historical_person_check(actor, employee_no):
    from modules.iam.services import business_authorization_summary, business_permissions_enabled

    if not business_permissions_enabled():
        raise PermissionDenied
    authorization = business_authorization_summary(actor, granular=True)
    scope = authorization["read_scopes"].get("hr.view_people")
    # 只能由有全量人员读取和新增权限的账号查重，避免泄露其他部门的工号。
    if authorization["scopes"]["hr.create_person"] != "all" or not (
        scope
        and scope.allow_all
        and not (scope.deny_all or scope.deny_departments or scope.deny_people)
    ):
        raise PermissionDenied
    from modules.integration import services as integration_services

    from .historical_person import historical_person_source_ready

    already_recorded = Person.objects.filter(employee_no__iexact=employee_no).exists()
    source_ready = historical_person_source_ready()
    source_evidence = None
    if (
        not already_recorded
        and source_ready
        and integration_services.historical_person_source_configured()
    ):
        raw = integration_services.lookup_historical_person_source(employee_no)
        source_evidence = {
            "status": raw["status"],
            "issue": raw.get("issue"),
            "source_reference": raw.get("source_reference"),
            "account_evidence_reference": raw.get("account_evidence_reference"),
            "name": raw.get("name"),
            "hire_date": raw.get("hire_date"),
            "employment_type": raw.get("employment_type"),
            "employment_status": raw.get("employment_status"),
            "company_name": raw.get("company_name"),
            "department_name": raw.get("department_name"),
            "position_name": raw.get("position_name"),
        }

    return {
        "already_recorded": already_recorded,
        "source_ready": source_ready,
        "source_evidence": source_evidence,
    }


def people_projection(actor, person_ids):
    """Bounded directory projection for scoped cross-module read consumers."""

    if (
        not isinstance(person_ids, (list, tuple))
        or len(person_ids) > 100
        or any(type(value) is not int or value <= 0 for value in person_ids)
        or len(set(person_ids)) != len(person_ids)
    ):
        raise HttpError(422, "人员投影范围不合法")
    rows = visible_directory_people(actor).filter(pk__in=person_ids)
    return directory_entries(
        list(
            rows.select_related(
                "company", "organization", "position", "work_location_ref", "manager"
            ).order_by("person_id")
        )
    )


def directory_entries(page, *, cost_month=None):
    from modules.iam.services import company_assignment_qualifications
    from modules.integration.services import person_avatar_urls

    person_ids = [person.pk for person in page]
    avatars = person_avatar_urls(person_ids)
    cost_month = cost_month or current_label_month()
    labels = current_monthly_cost_labels(person_ids, month=cost_month)
    empty_label = empty_monthly_cost_label(cost_month)
    onboarding_contract_statuses = _onboarding_contract_statuses(page)
    on_duty_days = _on_duty_days(page)
    statuses = company_assignment_qualifications(
        person_ids,
        expected_versions={person.pk: person.assignment_version for person in page},
        allow_leaving=True,
    )
    # Legacy JSON and unapplied plans do not establish a conversion date.
    conversions = {}
    for person_id, conversion_date in (
        ProbationConversion.objects.filter(
            person_id__in=person_ids,
            person_id=F("change__person_id"),
            change__change_type="PROBATION_CONVERSION",
            change__status__in=["APPLIED", "COMPENSATION_REQUIRED"],
            change__applied_at__isnull=False,
            status="APPLIED",
            conversion_date__isnull=False,
        )
        .order_by("person_id", "-change__applied_at", "-pk")
        .values_list("person_id", "conversion_date")
    ):
        conversions.setdefault(person_id, conversion_date)
    return [
        {
            "person_id": person.pk,
            "monthly_cost_label": labels.get(person.pk, empty_label),
            "avatar_url": avatars.get(person.pk),
            "employee_no": person.employee_no,
            "name": person.name,
            "person_type": person.person_type,
            "status": person.status,
            "employment_status": person.employment_status,
            "probation_status": person.probation_status,
            # 试用、转正、实习和返聘只接受明确的阶段来源编码。
            "personnel_stage": _personnel_stage(person),
            "onboarding_contract_status": onboarding_contract_statuses.get(person.pk),
            "on_duty_days": on_duty_days.get(person.pk),
            "conversion_date": conversions.get(person.pk),
            "organization_id": person.organization_id,
            "position_id": person.position_id,
            "position_name": person.position.position_name if person.position else None,
            "manager_id": person.manager_id,
            # 列表与详情在入职日期缺失时安全兜底试用期开始日期，不覆盖已有正式入职日期。
            "hire_date": person.hire_date or person.probation_start_date,
            "probation_start_date": person.probation_start_date,
            "first_work_date": person.first_work_date,
            "special_plans": person.special_plans,
            "employment_type": person.employment_type,
            "current_manager": (
                {"id": manager.pk, "name": manager.name}
                if (manager := person.manager) is not None
                else None
            ),
            "current_company": _resource(person.company, "organization"),
            "current_department": _resource(person.organization, "organization"),
            "current_position": _resource(person.position, "position"),
            # 只展示已确认的地点引用，旧文字仍保留供核对。
            "current_work_location": (
                {"id": location.pk, "name": location.name, "code": location.code}
                if (location := person.work_location_ref) is not None
                else None
            ),
            "assignment_version": person.assignment_version,
            "assignment_status": statuses[person.pk],
            "assignment_issue": ASSIGNMENT_ISSUES[statuses[person.pk]],
        }
        for person in page
    ]


def _current_onboarding_rows():
    current_receipt = OnboardingSigningReceipt.objects.filter(
        onboarding_id=OuterRef("pk"), superseded_at__isnull=True
    )
    return (
        PendingOnboarding.objects.filter(status="ACTIVE")
        .annotate(
            contract_state=Coalesce(
                NullIf(KeyTextTransform("direct_contract_status", "details"), Value("")),
                NullIf(KeyTextTransform("local_contract_status", "details"), Value("")),
                Subquery(current_receipt.values("state")[:1]),
                output_field=TextField(),
            )
        )
        .order_by("person_id", "-updated_at", "-pk")
    )


def _onboarding_contract_statuses(page):
    """Project a locally verified onboarding contract state onto the directory."""
    person_ids = [person.pk for person in page]
    if not person_ids:
        return {}
    rows = (
        _current_onboarding_rows()
        .filter(person_id__in=person_ids)
        .distinct("person_id")
        .values_list("person_id", "contract_state")
    )
    labels = {"signed": "SIGNED", "unsigned": "UNSIGNED"}
    return {person_id: labels.get(status) for person_id, status in rows}


def _parse_source_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed


def _candidate_training_start(candidate):
    if candidate is None:
        return None
    details = candidate.details if isinstance(candidate.details, dict) else {}
    training = details.get("local_training")
    if isinstance(training, dict):
        schedule = training.get("schedule")
        if isinstance(schedule, dict):
            start = _parse_source_date(schedule.get("day_one"))
            if start is not None:
                return start
    return _parse_source_date(details.get("arrival_date"))


def _on_duty_days(page):
    """Calculate the documented inclusive natural-day duration from verified dates."""
    if not page:
        return {}
    person_ids = [person.pk for person in page]
    starts = {
        person.pk: (person.hire_date or person.probation_start_date)
        for person in page
        if (person.hire_date or person.probation_start_date) is not None
    }
    onboarding_rows = list(
        PendingOnboarding.objects.filter(person_id__in=person_ids)
        .order_by("person_id", "-updated_at", "-pk")
        .values_list("person_id", "details")
    )
    candidate_ids = {
        int(details["local_training_candidate_id"])
        for _, details in onboarding_rows
        if isinstance(details, dict)
        and str(details.get("local_training_candidate_id", "")).isdigit()
    }
    candidates = Candidate.objects.filter(pk__in=candidate_ids).only("pk", "details").in_bulk()
    for person_id, details in onboarding_rows:
        if person_id in starts or not isinstance(details, dict):
            continue
        candidate_key = details.get("local_training_candidate_id")
        if not str(candidate_key).isdigit():
            continue
        start = _candidate_training_start(candidates.get(int(candidate_key)))
        if start is not None:
            starts[person_id] = start

    left_ids = [
        person.pk for person in page if person.employment_status == Person.EmploymentStatus.LEFT
    ]
    end_dates = {}
    if left_ids:
        changes = (
            PersonnelChange.objects.filter(
                person_id__in=left_ids,
                change_type="RESIGNATION",
                status__in=["APPLIED", "COMPENSATION_REQUIRED"],
                resignation__last_working_date__isnull=False,
            )
            .order_by("person_id", "-resignation__last_working_date", "-applied_at", "-pk")
            .values_list("person_id", "resignation__last_working_date")
        )
        for person_id, last_working_date in changes:
            end_dates.setdefault(person_id, last_working_date)
        missing_left_ids = [person_id for person_id in left_ids if person_id not in end_dates]
        if missing_left_ids:
            from modules.integration import services as integration_services

            for (
                person_id,
                leave_date,
            ) in integration_services.personnel_snapshot_resignation_dates(
                missing_left_ids
            ).items():
                end_dates.setdefault(person_id, leave_date)

    today = timezone.localdate()
    result = {}
    for person in page:
        if person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING:
            result[person.pk] = None
            continue
        start = starts.get(person.pk)
        end = (
            end_dates.get(person.pk)
            if person.employment_status == Person.EmploymentStatus.LEFT
            else today
        )
        if start is not None and end is not None and end >= start:
            result[person.pk] = (end - start).days + 1
        else:
            # 缺少已核实起日、尚未到岗（未来起日）或已离职人员缺少获批最后工作日时，不计算在岗天数。
            result[person.pk] = None
    return result
