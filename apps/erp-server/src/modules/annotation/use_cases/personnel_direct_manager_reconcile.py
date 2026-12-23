"""上线前存量一线交付人员调配归属与人员主库直属经理基线对账与受控初始化服务。"""

from datetime import date

from django.db import transaction

from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelManagementPeriod,
    Project,
)
from modules.hr import services as hr_services
from modules.hr.models import Person

from .personnel_scheduling_state import (
    active_memberships_on,
    covering_day,
    covering_secondments,
    effective_management_periods,
    effective_secondments,
    is_person_managed_by_project_scheduling,
    person_manager_evidence,
    schedule_date,
    schedule_today,
    scheduling_classification,
)


def _resolve_expected_scheduling_pm(
    person: Person, as_of: date
) -> tuple[str, int | None, list[int]]:
    """Return (state, expected_pm_id, candidate_pm_ids) for a frontline scheduled person."""
    periods = list(
        covering_day(effective_management_periods(person.pk), as_of)
        .filter(evidence__verified=True)
        .order_by("starts_on", "pk")
    )
    period_pms = sorted({p.manager_id for p in periods if p.manager_id})
    if len(period_pms) == 1:
        return "RESOLVED", period_pms[0], period_pms
    if len(period_pms) > 1:
        return "MULTIPLE_MANAGEMENT_PERIODS", None, period_pms

    # 直接调休入池期间无当前所属 PM，明确保留人员主库直属经理不变（PRD §4.3）。
    active_direct_leave = PersonnelArrangement.objects.filter(
        person=person,
        kind="LEAVE",
        status__in=("ACTIVE", "CLAIMED"),
        starts_on__lte=as_of,
        restored_on__isnull=True,
        ends_on__isnull=True,
    ).exists()
    if active_direct_leave:
        return "IN_DIRECT_REST_POOL", person.manager_id, []

    borrowed_project_ids = set(
        covering_secondments(effective_secondments(person.pk), as_of).values_list(
            "project_id", flat=True
        )
    )
    own_project_ids = set(
        covering_day(
            PersonnelArrangement.objects.filter(
                person=person, kind="WORK", status__in=("ACTIVE", "ENDED")
            ),
            as_of,
        ).values_list("project_id", flat=True)
    )
    own_project_ids.update(
        active_memberships_on(person.pk, as_of).values_list("project_id", flat=True)
    )
    own_project_ids -= borrowed_project_ids
    if not own_project_ids:
        return "NO_ACTIVE_OWN_PROJECT", None, []

    project_pms = sorted(
        set(
            Project.objects.filter(pk__in=own_project_ids, pm_id__isnull=False).values_list(
                "pm_id", flat=True
            )
        )
    )
    if len(project_pms) == 1:
        return "RESOLVED", project_pms[0], project_pms
    if len(project_pms) > 1:
        return "MULTIPLE_PROJECT_PMS", None, project_pms
    return "NO_ACTIVE_OWN_PROJECT", None, []


def reconcile_scheduling_direct_managers(
    *, apply: bool = False, effective_date: date | str | None = None, actor=None
) -> dict:
    """对账并可选对齐在职一线交付人员的调配所属 PM 与 hr.Person.manager / 主任职。"""
    if apply and actor is None:
        raise ValueError("apply=True requires an active actor user")
    target_date = schedule_date(effective_date) if effective_date else schedule_today()
    counts = {
        "scanned_managed": 0,
        "aligned": 0,
        "needs_update": 0,
        "updated": 0,
        "in_direct_rest_pool": 0,
        "no_active_own_project": 0,
        "conflicts": 0,
        "blocked": 0,
    }
    items = []

    candidates = Person.objects.filter(
        person_type="INTERNAL",
        status="ACTIVE",
        employment_status__in=("EMPLOYED", "LEAVING"),
    ).order_by("pk")
    for person in candidates:
        if not is_person_managed_by_project_scheduling(person.pk):
            continue
        counts["scanned_managed"] += 1
        state, expected_pm_id, candidate_pms = _resolve_expected_scheduling_pm(person, target_date)
        base_entry = {
            "person_id": person.pk,
            "employee_no": person.employee_no,
            "current_manager_id": person.manager_id,
            "expected_pm_id": expected_pm_id,
        }
        if state == "IN_DIRECT_REST_POOL":
            counts["in_direct_rest_pool"] += 1
            items.append({**base_entry, "status": "IN_DIRECT_REST_POOL"})
            continue
        if state == "NO_ACTIVE_OWN_PROJECT":
            counts["no_active_own_project"] += 1
            items.append({**base_entry, "status": "NO_ACTIVE_OWN_PROJECT"})
            continue
        if state in {"MULTIPLE_MANAGEMENT_PERIODS", "MULTIPLE_PROJECT_PMS"}:
            counts["conflicts"] += 1
            items.append(
                {
                    **base_entry,
                    "status": "CONFLICT",
                    "reason": state,
                    "candidate_pm_ids": candidate_pms,
                }
            )
            continue

        error_code = hr_services.validate_person_manager_for_project_transfer(
            person.pk, expected_pm_id
        )
        if person.manager_id == expected_pm_id and error_code is None:
            counts["aligned"] += 1
            if (
                apply
                and not covering_day(effective_management_periods(person.pk), target_date).exists()
            ):
                with transaction.atomic():
                    refreshed = Person.objects.select_for_update(no_key=True).get(pk=person.pk)
                    if not covering_day(
                        effective_management_periods(refreshed.pk), target_date
                    ).exists():
                        evidence = person_manager_evidence(refreshed)
                        PersonnelManagementPeriod.objects.create(
                            person=refreshed,
                            manager_id=expected_pm_id,
                            starts_on=target_date,
                            classification=scheduling_classification(refreshed),
                            evidence=evidence,
                            confirmed_by=actor,
                            version=1,
                        )
            continue
        if error_code is not None:
            counts["blocked"] += 1
            items.append({**base_entry, "status": "BLOCKED", "error_code": error_code})
            continue
        if not apply:
            counts["needs_update"] += 1
            items.append({**base_entry, "status": "NEEDS_UPDATE"})
            continue

        try:
            with transaction.atomic():
                sync_result = hr_services.reconcile_person_manager_from_scheduling(
                    actor,
                    person.pk,
                    manager_id=expected_pm_id,
                    effective_date=target_date,
                    source_id=person.pk,
                )
                refreshed = Person.objects.select_for_update(no_key=True).get(pk=person.pk)
                if not covering_day(
                    effective_management_periods(refreshed.pk), target_date
                ).exists():
                    evidence = person_manager_evidence(refreshed)
                    PersonnelManagementPeriod.objects.create(
                        person=refreshed,
                        manager_id=expected_pm_id,
                        starts_on=target_date,
                        classification=scheduling_classification(refreshed),
                        evidence=evidence,
                        confirmed_by=actor,
                        version=1,
                    )
            counts["updated"] += 1
            items.append(
                {
                    **base_entry,
                    "status": "UPDATED",
                    "assignment_id": sync_result["assignment_id"],
                }
            )
        except hr_services.PersonManagerSyncError as exc:
            counts["blocked"] += 1
            items.append({**base_entry, "status": "BLOCKED", "error_code": exc.code})

    return {
        "mode": "apply" if apply else "dry_run",
        "effective_date": target_date.isoformat(),
        "counts": counts,
        "items": items,
    }
