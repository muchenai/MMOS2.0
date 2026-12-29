"""任职事实单写内核；调用方先完成身份、范围、预览/审批证据与结构锁校验。"""

from datetime import timedelta

from ..models import EmploymentAssignment


def replace_assignment(
    *, actor, person, current, company, department, position, manager, date, reason
):
    if current:
        closed_to = (
            date - timedelta(days=1)
            if current.effective_from and date > current.effective_from
            else date
        )
        current.status, current.effective_to = "CLOSED", closed_to
        current.save(update_fields=["status", "effective_to", "updated_at"])
    location = person.work_location_ref
    assignment = EmploymentAssignment.objects.create(
        person=person,
        company=company,
        organization=department,
        position=position,
        manager=manager,
        employment_type=person.employment_type,
        job_level=person.job_level,
        effective_from=date,
        changed_by=actor,
        change_reason=reason,
        company_name_snapshot=company.organization_name,
        department_name_snapshot=department.organization_name,
        position_name_snapshot=position.position_name if position else None,
        manager_name_snapshot=manager.name if manager else None,
        work_location=location,
        work_location_name_snapshot=location.name if location else None,
    )
    person.organization, person.position, person.manager = department, position, manager
    person.assignment_version += 1
    person.save(
        update_fields=["organization", "position", "manager", "assignment_version", "updated_at"]
    )
    from modules.payroll import services as payroll_services

    payroll_services.recalculate_cost_grade_for_assignment(
        person=person,
        assignment=assignment,
        effective_date=date,
        before_department_id=current.organization_id if current else None,
        before_position_id=current.position_id if current else None,
        before_location_name=(
            current.work_location.name
            if current and current.work_location_id
            else ((current.work_location_name_snapshot or "") if current else "")
        ),
        trigger_ref=f"任职变更 #{assignment.pk}（生效日 {date.isoformat()}）",
        reason=reason,
        actor=actor,
    )
    return assignment
