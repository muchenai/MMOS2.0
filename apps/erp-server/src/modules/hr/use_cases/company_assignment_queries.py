"""任职只读 DTO。历史名称只取快照，选项按公司而非部门筛职位。"""

from django.shortcuts import get_object_or_404
from django.utils import timezone

from erp_server.business import validated

from ..models import EmploymentAssignment, Person
from ..schemas import CompanyAssignmentOptionsInput


def assignment_history(actor, person_id):
    from modules.iam.services import business_read_scope

    scope = business_read_scope(actor, "hr.view_assignment_history")
    get_object_or_404(Person.objects.filter(scope.people_filter()).only("person_id"), pk=person_id)
    fields = [
        "assignment_id",
        "company_id",
        "position_id",
        "manager_id",
        "effective_from",
        "effective_to",
        "status",
        "changed_by_id",
        "change_reason",
        "created_at",
        "company_name_snapshot",
        "department_name_snapshot",
        "position_name_snapshot",
        "manager_name_snapshot",
        "work_location_id",
        "work_location_name_snapshot",
        "source_change_id",
    ]
    return {
        "items": [
            {
                **{field: getattr(row, field) for field in fields},
                "department_id": row.organization_id,
            }
            for row in EmploymentAssignment.objects.filter(
                person_id=person_id, is_primary=True
            ).order_by("-assignment_id")
        ]
    }


def assignment_options(actor, person_id, *, search="", limit=50):
    from modules.iam.services import company_assignment_options_context, require_assignment_operator

    scope = require_assignment_operator(actor, person_id)
    data = validated(CompanyAssignmentOptionsInput, dict(search=search, limit=limit))
    person = get_object_or_404(Person, pk=person_id)
    return {
        **company_assignment_options_context(
            person, data["search"], data["limit"], timezone.now(), scope=scope
        ),
        "assignment_version": person.assignment_version,
    }
