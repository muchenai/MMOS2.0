"""Permanent transfers are plans until the effective business date is applied."""

from datetime import date

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from modules.annotation.models import (
    PersonnelArrangement,
    PersonnelManagementPeriod,
    PersonnelScheduleEvidence,
    PersonnelScheduleItem,
    Project,
    ProjectMember,
)
from modules.hr import services as hr_services
from modules.hr.models import Person
from modules.iam.models import User

from .personnel_releases import published_releases, validate_release_context
from .personnel_routing import (
    authorize_live_decision,
    handling_pm,
    handling_project,
    live_route,
    validate_approved_route,
)
from .personnel_scheduling import SchedulingConflict, SchedulingVerificationRequired
from .personnel_scheduling_access import personnel_schedule_project
from .personnel_scheduling_state import (
    BUSINESS_ZONE,
    TRANSFER_EVIDENCE_SOURCE,
    LiveManagement,
    active_memberships,
    arrangement_conflict,
    arrangement_for,
    arrangement_snapshot,
    authorize_project_row,
    check_version,
    covering_day,
    day_start,
    effective_management_periods,
    employment_type_evidence,
    find_secondment_conflict,
    has_work_project,
    lock_schedule_projects,
    record_arrangement_change,
    require_arrangement_scope,
    require_scheduling_person,
    require_work_project,
    schedule_date,
    schedule_today,
    scheduling_operation,
    unreturned_secondments,
)


def _require_origin(person_id, project, manager_id, day):
    if project.pm_id != manager_id or not has_work_project(person_id, project.pk, day):
        raise PermissionDenied


def _work_from_prior_transfer(work):
    transfer_id = work.source.get("transfer_id")
    evidence_id = work.source.get("evidence_id")
    if type(transfer_id) is not int or type(evidence_id) is not int:
        return False
    return PersonnelArrangement.objects.filter(
        pk=transfer_id,
        person_id=work.person_id,
        project_id=work.project_id,
        manager_id=work.manager_id,
        kind="TRANSFER",
        status="ACTIVE",
        starts_on__lte=work.starts_on,
        source__evidence_id=evidence_id,
    ).exists()


def _verified_work(work):
    evidence_id = work.source.get("evidence_id")
    return (
        type(evidence_id) is int
        and PersonnelScheduleEvidence.objects.filter(pk=evidence_id, verified=True).exists()
    )


def _require_valid_transfer_manager(person_id, current_pm_id, target_pm_id, *, version=0):
    if target_pm_id == current_pm_id:
        return
    error_code = hr_services.validate_person_manager_for_project_transfer(person_id, target_pm_id)
    if error_code is not None:
        raise SchedulingConflict(error_code, current_version=version)


def _transfer_conflicts(person_id, project_id, starts_on, period, *, existing=None, booking=True):
    version = existing.version if existing else 0
    if period.pk is not None:
        if (period.ends_on is not None and period.ends_on < starts_on) or (
            effective_management_periods(person_id).filter(starts_on__gt=period.starts_on).exists()
        ):
            raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=version)
    elif effective_management_periods(person_id).filter(starts_on__gt=schedule_today()).exists():
        raise SchedulingConflict("OWNERSHIP_BOUNDARY", current_version=version)
    code, conflict = find_secondment_conflict(person_id, starts_on, booking=booking)
    if code:
        raise SchedulingConflict(code, current_version=version, conflict=conflict)
    confirmed = (
        PersonnelArrangement.objects.select_related("project")
        .filter(person_id=person_id, kind="TRANSFER", status="CONFIRMED")
        .exclude(pk=existing.pk if existing else None)
        .order_by("starts_on", "pk")
        .first()
    )
    if confirmed is not None:
        raise SchedulingConflict(
            "TRANSFER_OCCUPIED", current_version=version, conflict=arrangement_conflict(confirmed)
        )
    if (
        active_memberships(person_id)
        .alias(joined_on=TruncDate("joined_at", tzinfo=BUSINESS_ZONE))
        .filter(project_id=project_id, joined_on__gt=starts_on)
        .exists()
    ):
        raise SchedulingConflict("FUTURE_PROJECT_MEMBERSHIP", current_version=version)
    work = PersonnelArrangement.objects.filter(
        person_id=person_id, kind="WORK", status__in=["ACTIVE", "ENDED"]
    )
    if work.filter(project_id=project_id, starts_on__gt=starts_on).exists():
        raise SchedulingConflict("FUTURE_PROJECT_WORK", current_version=version)
    for old_work in work.filter(starts_on__gte=starts_on).exclude(project_id=project_id):
        if (old_work.starts_on > starts_on or _verified_work(old_work)) and not (
            _work_from_prior_transfer(old_work)
        ):
            raise SchedulingConflict("FUTURE_PROJECT_WORK", current_version=version)


def _origin_details(arrangement):
    return {
        "original_pm_id": arrangement.source["original_pm_id"],
        "original_project_id": arrangement.source["original_project_id"],
        "release_id": arrangement.source.get("release_id"),
        **{k: v for k, v in arrangement.source.items() if k.startswith("handling_")},
    }


def _save_transfer(item, arrangement, action, *, before=None, **details):
    item.version = arrangement.version
    item.represented_pm_id = details.pop("represented_pm_id", arrangement.manager_id)
    return record_arrangement_change(
        item,
        arrangement,
        action,
        represented_pm_id=item.represented_pm_id,
        before=before,
        **_origin_details(arrangement),
        **details,
    )


def request_personnel_transfers(actor, *, request_key, rows):
    def authorize_scope(row, *, item=None):
        _, target = personnel_schedule_project(
            actor, row.get("project_id"), row.get("represented_pm_id"), "request"
        )
        person_id = row["person_id"]
        original_id = row.get("original_project_id")
        if item is None:
            item = PersonnelScheduleItem.objects.filter(
                request__actor=actor,
                request__request_key=request_key,
                person_id=person_id,
                status="SUCCEEDED",
            ).first()
        if item is not None and item.status == "SUCCEEDED":
            if item.result.get("release_id") is None:
                personnel_schedule_project(actor, original_id, target.pm_id, "request")
            return

        today = schedule_today()
        original = Project.objects.filter(pk=original_id).first()
        if original is None:
            raise PermissionDenied
        if original.pm_id == target.pm_id:
            personnel_schedule_project(actor, original_id, target.pm_id, "request")
            if not has_work_project(person_id, original_id, today):
                raise PermissionDenied
            return
        release = (
            published_releases(person_id)
            .filter(pk=row.get("release_id"), project=original)
            .select_related("person", "project")
            .first()
        )
        if release is None:
            raise PermissionDenied
        try:
            validate_release_context(release, today)
        except (SchedulingConflict, SchedulingVerificationRequired):
            raise PermissionDenied from None

    def authorize(item, row):
        lock_schedule_projects(row.get("project_id"), row.get("original_project_id"))
        authorize_scope(row, item=item)

    def apply(item, row):
        today = schedule_today()
        starts_on = schedule_date(row.get("starts_on"))
        if starts_on < today:
            raise SchedulingConflict("PAST_DATE")
        period = require_scheduling_person(item.person, "FULL_TIME", day=today)
        original = Project.objects.get(pk=row.get("original_project_id"))
        _require_origin(item.person_id, original, period.manager_id, today)
        _, target = personnel_schedule_project(
            actor, row["project_id"], row["represented_pm_id"], "request"
        )
        if original.pk == target.pk:
            raise SchedulingConflict("SAME_PROJECT")
        require_work_project(target, starts_on)
        _require_valid_transfer_manager(item.person_id, period.manager_id, target.pm_id)
        same_pm = target.pm_id == period.manager_id
        release = None
        if same_pm:
            if published_releases(item.person_id).exists():
                raise SchedulingConflict("WITHDRAW_RELEASE_FIRST")
            _transfer_conflicts(item.person_id, target.pk, starts_on, period)
        else:
            release = published_releases(item.person_id).get(
                pk=row.get("release_id"), project=original
            )
            if starts_on < release.starts_on:
                raise SchedulingConflict("BEFORE_RELEASE_DATE")
            confirmed = (
                PersonnelArrangement.objects.select_related("project")
                .filter(person_id=item.person_id, kind="TRANSFER", status="CONFIRMED")
                .order_by("starts_on", "pk")
                .first()
            )
            if confirmed is not None:
                raise SchedulingConflict(
                    "TRANSFER_OCCUPIED", conflict=arrangement_conflict(confirmed)
                )
            # 区间重叠返回 SECONDMENT_OVERLAP，仅未归还冲突返回 LOAN_NOT_RETURNED。
            code, conflict = find_secondment_conflict(
                item.person_id, starts_on, unreturned_only=True
            )
            if code:
                raise SchedulingConflict(code, conflict=conflict)
        source = {
            "original_pm_id": period.manager_id,
            "original_project_id": original.pk,
            "release_id": release.pk if release else None,
            "request_item_id": item.pk,
        }
        if same_pm:
            source.update(
                handling_management_period_id=period.pk,
                handling_management_version=period.version if period.pk is not None else None,
                handling_manager_evidence_id=period.evidence_id,
            )
            source["confirmed_at"] = timezone.now().isoformat()
        transfer = PersonnelArrangement.objects.create(
            person_id=item.person_id,
            project=target,
            manager_id=target.pm_id,
            actor=actor,
            kind="TRANSFER",
            status="CONFIRMED" if same_pm else "PENDING",
            starts_on=starts_on,
            version=1,
            source=source,
        )
        return _save_transfer(
            item, transfer, "transfer_confirmed" if same_pm else "transfer_requested"
        )

    return scheduling_operation(
        actor,
        request_key,
        "transfer_request",
        rows,
        authorize,
        apply,
        authorize_row=authorize_scope,
    )


def decide_personnel_transfers(actor, *, request_key, rows):
    def authorize_row(row):
        authorize_live_decision(actor, row, "TRANSFER")

    def authorize(item, row):
        authorize_live_decision(actor, row, "TRANSFER", lock=True)

    def apply(item, row):
        transfer = arrangement_for(item, row, "TRANSFER")
        check_version(transfer, row.get("version"))
        if transfer.status != "PENDING":
            raise SchedulingConflict("INVALID_STATE", current_version=transfer.version)
        approved = row.get("approved")
        reason = row.get("reason", "")
        if type(approved) is not bool or not isinstance(reason, str) or len(reason) > 1000:
            raise ValueError("invalid decision")
        if not approved and not reason.strip():
            raise SchedulingConflict("REJECTION_REASON_REQUIRED", current_version=transfer.version)
        before = arrangement_snapshot(transfer)
        if approved:
            if row["project_id"] == transfer.project_id:
                raise SchedulingConflict("SAME_PROJECT", current_version=transfer.version)
            today = schedule_today()
            if transfer.starts_on < today:
                raise SchedulingConflict("PAST_DATE", current_version=transfer.version)
            period = require_scheduling_person(item.person, "FULL_TIME", day=today)
            _, target = personnel_schedule_project(
                transfer.actor, transfer.project_id, transfer.manager_id, "request"
            )
            require_work_project(target, transfer.starts_on, current_version=transfer.version)
            _require_valid_transfer_manager(
                item.person_id, period.manager_id, target.pm_id, version=transfer.version
            )
            _transfer_conflicts(
                item.person_id, target.pk, transfer.starts_on, period, existing=transfer
            )
        transfer.status = "CONFIRMED" if approved else "REJECTED"
        transfer.version += 1
        transfer.source = {
            **transfer.source,
            **live_route(transfer),
            "decided_at": timezone.now().isoformat(),
            "decision_actor_id": actor.pk,
            "decision_reason": reason.strip() if not approved else "",
        }
        transfer.save(update_fields=["status", "version", "source"])
        return _save_transfer(
            item,
            transfer,
            "transfer_confirmed" if approved else "transfer_rejected",
            represented_pm_id=row["represented_pm_id"],
            before=before,
            decided_at=transfer.source["decided_at"],
            decision_reason=transfer.source["decision_reason"],
        )

    return scheduling_operation(
        actor,
        request_key,
        "transfer_decide",
        rows,
        authorize,
        apply,
        authorize_row=authorize_row,
    )


def _update_transfers(actor, request_key, rows, *, cancel):
    from .personnel_loans import authorize_historical_cancel

    def authorize_row(row):
        transfer = require_arrangement_scope(row, "TRANSFER", project_id=row["project_id"])
        if "historical_evidence" in transfer.source:
            if not cancel:
                raise PermissionDenied
            return authorize_historical_cancel(actor, transfer, row["represented_pm_id"])
        authorize_project_row(actor, row, "change", include_new_project=not cancel)
        personnel_schedule_project(actor, transfer.project_id, row["represented_pm_id"], "change")

    def authorize(item, row):
        transfer = arrangement_for(item, row, "TRANSFER")
        represented_pm_id = row.get("represented_pm_id")
        project_id = row.get("project_id")
        new_project_id = row.get("new_project_id", project_id) if not cancel else project_id
        lock_schedule_projects(
            project_id, new_project_id, transfer.project_id, handling_project(transfer)
        )
        if "historical_evidence" in transfer.source:
            return authorize_row(row)
        for scoped_project_id in {project_id, new_project_id, transfer.project_id}:
            personnel_schedule_project(actor, scoped_project_id, represented_pm_id, "change")

    def apply(item, row):
        transfer = arrangement_for(item, row, "TRANSFER")
        check_version(transfer, row.get("version"))
        if transfer.project_id != row.get("project_id"):
            raise PermissionDenied
        today = schedule_today()
        if transfer.status != "CONFIRMED" and not (cancel and transfer.status == "PENDING"):
            raise SchedulingConflict("INVALID_STATE", current_version=transfer.version)
        before = arrangement_snapshot(transfer)
        if cancel:
            transfer.status = "CANCELLED"
        else:
            starts_on = schedule_date(row.get("starts_on", transfer.starts_on))
            if starts_on < today:
                raise SchedulingConflict("PAST_DATE", current_version=transfer.version)
            period = require_scheduling_person(item.person, "FULL_TIME", day=today)
            original = Project.objects.get(pk=handling_project(transfer))
            _require_origin(item.person_id, original, period.manager_id, today)
            if period.manager_id != handling_pm(transfer):
                raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=transfer.version)
            target = Project.objects.get(pk=row.get("new_project_id", transfer.project_id))
            if transfer.source.get("decision_actor_id") is None and target.pm_id != handling_pm(
                transfer
            ):
                raise SchedulingConflict("OWNERSHIP_CHANGED", current_version=transfer.version)
            if original.pk == target.pk:
                raise SchedulingConflict("SAME_PROJECT", current_version=transfer.version)
            require_work_project(target, starts_on, current_version=transfer.version)
            _require_valid_transfer_manager(
                item.person_id, period.manager_id, target.pm_id, version=transfer.version
            )
            _transfer_conflicts(item.person_id, target.pk, starts_on, period, existing=transfer)
            transfer.project = target
            transfer.manager_id = target.pm_id
            transfer.starts_on = starts_on
            transfer.source = {
                **transfer.source,
                "change_actor_id": actor.pk,
                "changed_at": timezone.now().isoformat(),
            }
        transfer.version += 1
        transfer.save(
            update_fields=["status", "project", "manager", "starts_on", "version", "source"]
        )
        return _save_transfer(
            item,
            transfer,
            "transfer_cancelled" if cancel else "transfer_changed",
            represented_pm_id=row["represented_pm_id"],
            before=before,
        )

    return scheduling_operation(
        actor,
        request_key,
        "transfer_cancel" if cancel else "transfer_change",
        rows,
        authorize,
        apply,
        authorize_row=authorize_row,
    )


def change_personnel_transfers(actor, *, request_key, rows):
    return _update_transfers(actor, request_key, rows, cancel=False)


def cancel_personnel_transfers(actor, *, request_key, rows):
    return _update_transfers(actor, request_key, rows, cancel=True)


def _revalidate_activation(transfer, person, today):
    period = require_scheduling_person(person, "FULL_TIME", day=transfer.starts_on)
    validate_approved_route(transfer, period, transfer.starts_on)
    actor_pk = transfer.source.get("change_actor_id")
    plan_actor = transfer.actor if actor_pk is None else User.objects.get(pk=actor_pk)
    _, target = personnel_schedule_project(
        plan_actor,
        transfer.project_id,
        transfer.manager_id,
        "request" if actor_pk is None else "change",
    )
    require_work_project(target, transfer.starts_on, current_version=transfer.version)
    _require_valid_transfer_manager(
        person.pk, period.manager_id, target.pm_id, version=transfer.version
    )
    original = Project.objects.get(pk=handling_project(transfer))
    _require_origin(person.pk, original, period.manager_id, transfer.starts_on)
    approver_id = transfer.source.get("decision_actor_id")
    if approver_id is not None:
        personnel_schedule_project(
            User.objects.get(pk=approver_id), original.pk, period.manager_id, "confirm"
        )
    elif transfer.manager_id != period.manager_id:
        raise PermissionDenied
    _transfer_conflicts(
        person.pk, target.pk, transfer.starts_on, period, existing=transfer, booking=False
    )
    if today > transfer.starts_on:
        historical_work = PersonnelArrangement.objects.filter(
            person=person,
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
            starts_on__lt=transfer.starts_on,
            ends_on__gte=transfer.starts_on,
        ).exclude(project=target)
        if any(
            _verified_work(work) and not _work_from_prior_transfer(work) for work in historical_work
        ):
            raise SchedulingVerificationRequired(
                "HISTORICAL_PROJECT_WORK", current_version=transfer.version
            )
        later_membership = (
            active_memberships(person.pk)
            .exclude(project_id=transfer.project_id)
            .filter(
                Q(joined_at__gt=day_start(transfer.starts_on))
                | (~Q(project_id=original.pk) & Q(joined_at__gte=day_start(transfer.starts_on)))
            )
            .exists()
        )
        later_work = (
            PersonnelArrangement.objects.filter(
                person=person,
                kind="WORK",
                status__in=["ACTIVE", "ENDED"],
                starts_on__gt=transfer.starts_on,
            )
            .exclude(project=target)
            .exists()
        )
        if later_membership or later_work:
            raise SchedulingVerificationRequired(
                "LATER_PROJECT_MEMBERSHIP", current_version=transfer.version
            )
    return period, plan_actor


def _apply_project_relationships(transfer, person, actor, evidence_id):
    starts_on = transfer.starts_on
    members = active_memberships(person.pk).select_for_update()
    target_member = members.filter(project_id=transfer.project_id).first()
    closed_member_ids = []
    for member in members.exclude(project_id=transfer.project_id).order_by("pk"):
        member.exited_at = max(day_start(starts_on), member.joined_at)
        member.status = "EXITED"
        member.save(update_fields=["status", "exited_at", "updated_at"])
        closed_member_ids.append(member.pk)
    if target_member is None:
        target_member = ProjectMember.objects.create(
            person=person,
            project_id=transfer.project_id,
            member_type=ProjectMember.MemberType.INTERNAL,
            status="ACTIVE",
            joined_at=day_start(starts_on),
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no,
            project_role="",
            work_type="",
        )

    work = (
        PersonnelArrangement.objects.select_for_update()
        .filter(
            person=person,
            kind="WORK",
            status__in=["ACTIVE", "ENDED"],
        )
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=starts_on))
    )
    target_work = (
        work.filter(project_id=transfer.project_id, starts_on__lte=starts_on)
        .order_by(F("ends_on").desc(nulls_first=True), "pk")
        .first()
    )
    closed_work_ids = []
    for row in work.exclude(project_id=transfer.project_id).order_by("pk"):
        if row.starts_on < starts_on:
            row.status = "ENDED"
            row.ends_on = starts_on - date.resolution
        else:
            row.status = "CANCELLED"
            row.ends_on = row.starts_on
        row.version += 1
        row.source = {**row.source, "ended_by_transfer_id": transfer.pk}
        row.save(update_fields=["status", "ends_on", "version", "source"])
        closed_work_ids.append(row.pk)
    if target_work is None or (target_work.ends_on is not None and target_work.ends_on < date.max):
        continuation = starts_on if target_work is None else target_work.ends_on + date.resolution
        target_work = PersonnelArrangement.objects.create(
            person=person,
            project_id=transfer.project_id,
            manager_id=transfer.manager_id,
            actor=actor,
            kind="WORK",
            status="ACTIVE",
            starts_on=continuation,
            version=1,
            source={"transfer_id": transfer.pk, "evidence_id": evidence_id},
        )
    return {
        "closed_member_ids": closed_member_ids,
        "target_member_id": target_member.pk,
        "closed_work_ids": closed_work_ids,
        "target_work_id": target_work.pk,
    }


def _apply_management_period(transfer, management, actor, evidence):
    starts_on = transfer.starts_on
    # 新期间记下换项证据里的类型：当前生效取人员主库，历史补办沿用原期间。
    classification = evidence.snapshot["classification"]
    period = management.period if isinstance(management, LiveManagement) else management
    if period is not None:
        if period.starts_on == starts_on:
            # The original owner had no covered days; retain the previous value in transfer audit.
            period.manager_id = transfer.manager_id
            period.ends_on = None
            period.classification = classification
            period.version += 1
            period.confirmed_by = actor
            period.confirmed_at = timezone.now()
            period.evidence = evidence
            period.save(
                update_fields=[
                    "manager",
                    "ends_on",
                    "classification",
                    "version",
                    "confirmed_by",
                    "confirmed_at",
                    "evidence",
                ]
            )
            return period
        period.ends_on = starts_on - date.resolution
        period.version += 1
        period.save(update_fields=["ends_on", "version"])
    else:
        # 清理可能残留于人员主库手工变更经理前的旧管理期间，避免新期间重叠。
        for existing in covering_day(
            effective_management_periods(transfer.person_id).select_for_update(), starts_on
        ):
            existing.version += 1
            if existing.starts_on == starts_on:
                existing.superseded_at = timezone.now()
                existing.save(update_fields=["superseded_at", "version"])
            else:
                existing.ends_on = starts_on - date.resolution
                existing.save(update_fields=["ends_on", "version"])
    return PersonnelManagementPeriod.objects.create(
        person_id=transfer.person_id,
        manager_id=transfer.manager_id,
        starts_on=starts_on,
        classification=classification,
        evidence=evidence,
        confirmed_by=actor,
        version=1,
    )


def _transfer_evidence(transfer, period, actor, *, classification_evidence=None):
    if classification_evidence is not None:
        # 当前生效：记下办理当时人员主库的员工类型。
        classification = classification_evidence.snapshot["classification"]
        classification_evidence_id = classification_evidence.pk
    else:
        # 历史补办：沿用当时管理期间记录的类型。
        classification = period.classification
        classification_evidence_id = period.evidence_id
        if period.evidence.source_system == TRANSFER_EVIDENCE_SOURCE:
            classification_evidence_id = period.evidence.snapshot["classification_evidence_id"]
    return PersonnelScheduleEvidence.objects.create(
        source_system=TRANSFER_EVIDENCE_SOURCE,
        source_key=str(transfer.pk),
        source_version=str(transfer.version + 1),
        verified=True,
        snapshot={
            "transfer_id": transfer.pk,
            "confirmed_version": transfer.version,
            "effective_version": transfer.version + 1,
            "person_id": transfer.person_id,
            "project_id": transfer.project_id,
            "manager_id": transfer.manager_id,
            **_origin_details(transfer),
            "starts_on": transfer.starts_on.isoformat(),
            "confirmed_at": transfer.source.get("decided_at") or transfer.source["confirmed_at"],
            "confirmed_by_id": transfer.source.get("decision_actor_id") or transfer.actor_id,
            "plan_changed_at": transfer.source.get("changed_at"),
            "authorized_actor_id": actor.pk,
            "activated_at": timezone.now().isoformat(),
            "classification": classification,
            "classification_evidence_id": classification_evidence_id,
            "prior_management_evidence_id": period.evidence_id,
            "prior_management_period_id": period.pk,
        },
    )


@transaction.atomic
def activate_personnel_transfer(arrangement_id, *, version):
    """Run from a scheduler with an ID/version pair. Replays never edit effective facts."""
    person_id = (
        PersonnelArrangement.objects.filter(pk=arrangement_id, kind="TRANSFER")
        .values_list("person_id", flat=True)
        .first()
    )
    if person_id is None:
        return {"status": "STALE"}
    person = Person.objects.select_for_update(no_key=True).get(pk=person_id)
    transfer = PersonnelArrangement.objects.select_for_update().get(pk=arrangement_id)
    if type(version) is not int or transfer.version != version or transfer.status != "CONFIRMED":
        return {"status": "STALE", "version": transfer.version}
    today = schedule_today()
    if transfer.starts_on > today:
        return {"status": "NOT_DUE", "version": transfer.version}
    try:
        lock_schedule_projects(transfer.project_id, handling_project(transfer))
        # 上线前已存在的长期使用预订：使用中的借调归还前不生效。
        if unreturned_secondments(person.pk).filter(status="ACTIVE").exists():
            raise SchedulingConflict("AWAITING_RETURN", current_version=transfer.version)
        period, actor = _revalidate_activation(transfer, person, today)
    except (SchedulingConflict, SchedulingVerificationRequired) as exc:
        return {"status": "BLOCKED", "version": transfer.version, "error_code": exc.code}
    except (PermissionDenied, ObjectDoesNotExist):
        return {"status": "BLOCKED", "version": transfer.version, "error_code": "FORBIDDEN"}

    before = {
        **arrangement_snapshot(transfer),
        **_origin_details(transfer),
        "prior_person_manager_id": person.manager_id,
        "management_period_id": period.pk,
        "management_period_version": period.version if period.pk is not None else None,
        "management_confirmed_by_id": period.confirmed_by_id,
        "management_confirmed_at": (
            period.confirmed_at.isoformat() if period.confirmed_at is not None else None
        ),
        "evidence_id": period.evidence_id,
    }
    try:
        with transaction.atomic():
            manager_sync = hr_services.update_person_manager_for_project_transfer(
                actor,
                person.pk,
                manager_id=transfer.manager_id,
                effective_date=transfer.starts_on,
                transfer_id=transfer.pk,
            )
            evidence = _transfer_evidence(
                transfer, period, actor, classification_evidence=employment_type_evidence(person)
            )
            relationships = _apply_project_relationships(transfer, person, actor, evidence.pk)
            management_period = _apply_management_period(transfer, period, actor, evidence)
            transfer.status = "ACTIVE"
            transfer.version += 1
            transfer.source = {**transfer.source, "evidence_id": evidence.pk}
            transfer.save(update_fields=["status", "version", "source"])
            release = published_releases(person.pk).select_for_update().first()
            if release is not None:
                release.status = "TAKEN"
                release.version += 1
                release.save(update_fields=["status", "version"])
            item = PersonnelScheduleItem.objects.get(pk=transfer.source["request_item_id"])
            return record_arrangement_change(
                item,
                transfer,
                "transfer_activated",
                actor=actor,
                before=before,
                system=True,
                **_origin_details(transfer),
                management_period_id=management_period.pk,
                evidence_id=evidence.pk,
                authorized_actor_id=actor.pk,
                taken_release_id=release.pk if release is not None else None,
                person_manager_changed=manager_sync["changed"],
                person_manager_before_id=manager_sync["before_manager_id"],
                person_manager_after_id=manager_sync["after_manager_id"],
                **relationships,
            )
    except hr_services.PersonManagerSyncError as exc:
        return {"status": "BLOCKED", "version": transfer.version, "error_code": exc.code}
