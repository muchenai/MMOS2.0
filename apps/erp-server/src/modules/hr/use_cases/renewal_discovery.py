"""Discover expiring main contracts and reconcile existing renewal records."""

import logging
from datetime import datetime, time, timedelta
from hashlib import sha256
from json import dumps
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.iam.models import User

from ..models import ContractRenewal, Person
from .onboarding_access import permits_contract_action
from .renewal_contract_sources import primary_contract_source
from .renewal_policy import (
    FINAL_STAGES,
    confirmation_source_ready,
    employee_group,
    lock_renewal_updates,
    original_contract_id,
    original_contract_references,
    record_person_id,
    record_version,
    renewal_period,
    renewal_round,
    renewal_stage,
    renewal_type,
)

logger = logging.getLogger(__name__)
BJ = ZoneInfo("Asia/Shanghai")


def can_discover_renewals(actor):
    return bool(
        settings.HR_CONTRACT_RENEWALS_ENABLED
        and actor
        and actor.is_active
        and actor.is_authenticated
        and not actor.is_integration_principal
        and not iam.interactive_login_forbidden(actor.pk)
        and not iam.person_access_ended(actor.pk)
        and permits_contract_action(actor, "hr.change_employmentcontract")
    )


def _source(person, today, *, lock=True):
    source = primary_contract_source(person.pk, today, lock=lock)
    contract = source["contract"]
    original = None
    if contract is not None:
        from .historical_contracts import _ledger_facts

        projected = _ledger_facts(contract)
        execution = source["execution"]
        terms = source["terms"]
        original = {
            "id": contract.pk,
            "number": projected.get("contract_number"),
            "starts_on": execution["starts_on"].isoformat() if execution["starts_on"] else None,
            "ends_on": terms.get("ends_on"),
            "term_type": terms.get("term_type"),
            "contract_type": projected.get("contract_type"),
            "affiliation": projected.get("affiliation"),
            "revision": terms.get("revision", 0),
            "source": projected.get("source"),
            "onboarding_id": projected.get("onboarding_id"),
        }
    values = {
        "person_id": person.pk,
        "employee_type": person.employment_type,
        "original_contract": original,
    }
    digest = sha256(dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {**source, "original": original, "digest": digest}


def _eligible(person):
    return (
        person.status == "ACTIVE"
        and person.person_type == "INTERNAL"
        and person.employment_status
        in {
            Person.EmploymentStatus.EMPLOYED,
            Person.EmploymentStatus.LEAVING,
        }
    )


def _initial_reminder_at(now):
    due = datetime.combine(now.date(), time(10), tzinfo=BJ)
    return due if now <= due else due + timedelta(days=1)


def _new_details(person, source, now):
    group = employee_group(person.employment_type)
    issues = list(source["issues"])
    kind = renewal_type(person.employment_type)
    starts_on = ends_on = None
    if group is None:
        issues.append("employee_type_unconfirmed")
    elif group == "INTERN":
        if kind is None:
            issues.append("intern_type_unconfirmed")
        if source.get("execution", {}).get("ends_on") is not None:
            try:
                starts_on, ends_on = renewal_period(source["execution"]["ends_on"])
            except (ValueError, OverflowError):
                issues.append("renewal_period_invalid")
    else:
        kind = "劳动合同"
    stage = "待人事核对" if issues else "待员工确认" if group == "INTERN" else "待人事办理"
    employee = stage == "待员工确认"
    return {
        "source_status": "CONTRACT_EXPIRY_SCAN",
        "person_id": person.pk,
        "employee_type": person.employment_type,
        "original_contract": source["original"] or {},
        "original_contract_id": (source["original"] or {}).get("id"),
        "original_starts_on": (source["original"] or {}).get("starts_on"),
        "original_ends_on": (source["original"] or {}).get("ends_on"),
        "renewal_type": kind,
        "renewal_starts_on": starts_on.isoformat() if starts_on else None,
        "renewal_ends_on": ends_on.isoformat() if ends_on else None,
        "stage": stage,
        "stage_entered_at": now.isoformat(),
        "assignee": {
            "kind": "EMPLOYEE" if employee else "HR",
            "name": person.name if employee else "人事",
        },
        "assignee_kind": "EMPLOYEE" if employee else "HR",
        "assignee_name": person.name if employee else "人事",
        "round_no": 1,
        "record_version": 1,
        "department_name": person.organization.organization_name if person.organization else None,
        "position_name": person.position.position_name if person.position else None,
        "work_location": person.work_location,
        "manager_name": person.manager.name if person.manager else None,
        "initial_reminder_at": _initial_reminder_at(now).isoformat(),
        "discovery": {
            "state": "review" if issues else "eligible",
            "issues": sorted(set(issues)),
            "source_digest": source["digest"],
            "contract_ids": source["contract_ids"],
            "discovered_at": now.isoformat(),
        },
    }


def _person_renewals(person_id):
    return (
        ContractRenewal.objects.select_for_update()
        .filter(
            Q(details__person_id=person_id)
            | Q(details__person_id=str(person_id))
            | Q(details__personId=person_id)
            | Q(details__personId=str(person_id))
        )
        .order_by("pk")
    )


def _deactivate(rows, *, keep=(), state, actor):
    for row in rows:
        if (
            row.pk in keep
            or row.discovery_key is None
            or renewal_stage(row.details) in FINAL_STAGES
        ):
            continue
        previous = row.details.get("discovery") or {}
        if row.status == "INACTIVE" and previous.get("state") == state:
            continue
        row.status = "INACTIVE"
        row.details = {
            **row.details,
            "record_version": record_version(row.details) + 1,
            "discovery": {
                **previous,
                "state": state,
                "issues": ["person_ineligible"] if state == "ineligible" else [],
            },
        }
        row.save(update_fields=["status", "details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.discovery_updated",
            object_type="contract_renewal",
            object_id=row.pk,
            after={"discovery_state": state},
            reason="续签来源资格已变化，保留原办理事实",
        )


def _merge(row, fresh):
    details = row.details
    previous = details.get("discovery") or {}
    if renewal_stage(details) in FINAL_STAGES:
        return details
    has_decision = any(
        details.get(key)
        for key in ("employee_decision", "employee_opinion", "pm_decision", "manager_decision")
    )
    manual_terms = employee_group(fresh["employee_type"]) == "FULL_TIME" and any(
        details.get(key) for key in ("renewal_starts_on", "renewal_ends_on", "manual_processing")
    )
    if (
        has_decision
        or manual_terms
        or renewal_stage(details)
        in {
            "待PM确认",
            "待发放合同",
            "签署中",
            "人事办理中",
        }
    ):
        original = details.get("original_contract") or details.get("originalContract") or {}
        same = previous.get("source_digest") == fresh["discovery"]["source_digest"]
        if not previous:
            same = (
                isinstance(original, dict)
                and original_contract_id(details) == fresh["original_contract_id"]
                and all(
                    original.get(key) is not None
                    and original.get(key) == fresh["original_contract"].get(key)
                    for key in ("starts_on", "ends_on")
                )
                and details.get("employee_type") == fresh["employee_type"]
            )
        issues = set(fresh["discovery"]["issues"])
        if not same or "contract_source_changed" in previous.get("issues", []):
            issues.add("contract_source_changed")
        return {
            **details,
            "initial_reminder_at": details.get("initial_reminder_at", fresh["initial_reminder_at"]),
            "discovery": {
                **fresh["discovery"],
                "discovered_at": previous.get("discovered_at", fresh["discovery"]["discovered_at"]),
                "issues": sorted(issues),
                "state": "review" if issues else "eligible",
            },
        }
    # Re-evaluate unconfirmed source conditions and keep this same workflow.
    return {
        **details,
        **fresh,
        "round_no": renewal_round(details),
        "record_version": record_version(details),
        "stage_entered_at": details.get("stage_entered_at", fresh["stage_entered_at"])
        if details.get("stage") == fresh["stage"]
        else fresh["stage_entered_at"],
        "initial_reminder_at": details.get("initial_reminder_at", fresh["initial_reminder_at"]),
        "discovery": {
            **fresh["discovery"],
            "discovered_at": previous.get("discovered_at", fresh["discovery"]["discovered_at"]),
        },
    }


def _hold_conflicting_renewals(rows, actor):
    for row in rows:
        if renewal_stage(row.details) in FINAL_STAGES:
            continue
        previous = row.details.get("discovery") or {}
        issues = sorted({*previous.get("issues", []), "existing_renewal_conflict"})
        discovery = {**previous, "state": "review", "issues": issues}
        if discovery == previous:
            continue
        row.details = {
            **row.details,
            "discovery": discovery,
            "record_version": record_version(row.details) + 1,
        }
        row.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.discovery_updated",
            object_type="contract_renewal",
            object_id=row.pk,
            after={"discovery_state": "review", "issue_codes": issues},
            reason="同一原合同的历史续签关联有冲突，保留办理记录并暂停确认",
        )


@transaction.atomic
def _discover_person(person_id, now, actor):
    lock_renewal_updates()
    person = (
        Person.objects.select_for_update(of=("self",))
        .select_related("organization", "position", "manager")
        .get(pk=person_id)
    )
    if actor is not None:
        from .contract_renewals import _visible_people

        actor = User.objects.get(pk=actor.pk)
        if (
            not can_discover_renewals(actor)
            or not _visible_people(actor).filter(pk=person.pk).exists()
        ):
            raise PermissionDenied
    rows = list(_person_renewals(person.pk))
    if not _eligible(person):
        _deactivate(rows, state="ineligible", actor=actor)
        return "skipped", False
    source = _source(person, now.date())
    if source.get("skip") or (
        not source["issues"]
        and (
            source["terms"]["term_type"] == "open_ended"
            or (source["execution"]["ends_on"] - now.date()).days > 30
        )
    ):
        _deactivate(rows, state="not_due", actor=actor)
        return "skipped", False
    contract_id = source["contract"].pk if source["contract"] else None
    conflicting_ids = set()
    matches = [
        row
        for row in rows
        if contract_id and contract_id in original_contract_references(row.details)
    ]
    if (
        any(
            record_person_id(row.details) != person.pk
            or original_contract_id(row.details) != contract_id
            for row in matches
        )
        or len(matches) > 1
    ):
        _hold_conflicting_renewals(matches, actor)
        conflicting_ids = {row.pk for row in matches}
        source = {
            **source,
            "contract": None,
            "original": None,
            "issues": [*source["issues"], "existing_renewal_conflict"],
        }
        contract_id = None
    key = f"contract:{contract_id}" if contract_id else f"person:{person.pk}:review"
    row = next((row for row in rows if row.discovery_key == key), None)
    if row is None and len(matches) == 1 and contract_id:
        row = matches[0]
    if row is None and contract_id:
        row = next(
            (
                row
                for row in rows
                if row.discovery_key == f"person:{person.pk}:review"
                and renewal_stage(row.details) not in FINAL_STAGES
            ),
            None,
        )
    fresh = _new_details(person, source, now)
    if row is None:
        row = ContractRenewal.objects.create(discovery_key=key, details=fresh)
        action = "created"
    else:
        merged = _merge(row, fresh)
        if row.discovery_key == key and row.details == merged and row.status == "ACTIVE":
            _deactivate(rows, keep={row.pk, *conflicting_ids}, state="not_current", actor=actor)
            return "existing", merged.get("discovery", {}).get("state") == "review"
        if merged != row.details:
            merged = {**merged, "record_version": record_version(row.details) + 1}
        row.discovery_key = key
        row.status = "ACTIVE"
        row.details = merged
        row.save(update_fields=["discovery_key", "status", "details", "updated_at"])
        action = "updated"
    _deactivate(rows, keep={row.pk, *conflicting_ids}, state="not_current", actor=actor)
    discovery = row.details.get("discovery") or {}
    record_business_operation(
        actor=actor,
        action=f"contract_renewal.discovery_{action}",
        object_type="contract_renewal",
        object_id=row.pk,
        after={
            "stage": row.details.get("stage"),
            "original_contract_id": contract_id,
            "discovery_state": discovery.get("state"),
            "issue_codes": discovery.get("issues", []),
        },
        reason="按当前在职人员用工主合同检查续签到期范围",
    )
    return action, discovery.get("state") == "review"


def _scan(people, now, actor=None):
    result = {
        "state": "COMPLETED",
        "scanned": 0,
        "created": 0,
        "updated": 0,
        "existing": 0,
        "skipped": 0,
        "needs_review": 0,
        "failed": 0,
    }
    for person_id in people.order_by("pk").values_list("pk", flat=True).iterator(chunk_size=200):
        result["scanned"] += 1
        try:
            outcome, review = _discover_person(person_id, now, actor)
        except PermissionDenied:
            raise
        except Exception as error:  # noqa: BLE001 - one malformed source must not stop other employees
            logger.error(
                "renewal discovery failed person_id=%s error_type=%s",
                person_id,
                type(error).__name__,
            )
            result["failed"] += 1
            continue
        result[outcome] += 1
        result["needs_review"] += int(review)
    if result["failed"]:
        result["state"] = "PARTIAL"
    return result


def discover_contract_renewals(actor):
    if not settings.HR_CONTRACT_RENEWALS_ENABLED:
        raise HttpError(404, "自动续签识别尚未启用")
    if not can_discover_renewals(actor):
        raise PermissionDenied
    from .contract_renewals import _visible_people

    return _scan(_visible_people(actor), timezone.now().astimezone(BJ), actor)


def scan_contract_renewals(*, now=None):
    if not settings.HR_CONTRACT_RENEWALS_ENABLED:
        return {"state": "SKIPPED", "reason": "contract_renewals_disabled"}
    return _scan(Person.objects.all(), (now or timezone.now()).astimezone(BJ))


def verify_discovered_renewal(record, person, *, lock=True):
    """预览读取当前来源，正式办理时在事务内锁定同一组依据。"""
    if not confirmation_source_ready(record):
        raise HttpError(409, "续签来源资料待核对，请先由人事处理")
    if record.discovery_key is None:
        return
    if lock:
        person = Person.objects.select_for_update().get(pk=person.pk)
    current = _source(person, timezone.localdate(timezone=BJ), lock=lock)
    discovery = record.details.get("discovery") or {}
    if (
        record.status != "ACTIVE"
        or not _eligible(person)
        or discovery.get("issues")
        or current.get("skip")
        or current["issues"]
        or current["digest"] != discovery.get("source_digest")
    ):
        raise HttpError(409, "续签来源条件已变化，请重新检查到期合同后核对当前记录")


def restarted_source_details(record, person, now):
    """Recheck current contract terms for a new confirmation round."""
    if record.discovery_key is None:
        if not confirmation_source_ready(record):
            raise HttpError(409, "续签记录关联待核对，请先处理历史记录冲突")
        return record.details
    person = Person.objects.select_for_update().get(pk=person.pk)
    source = _source(person, now.astimezone(BJ).date())
    contract = source.get("contract")
    fresh = _new_details(person, source, now.astimezone(BJ))
    issues = set((record.details.get("discovery") or {}).get("issues", []))
    if (
        not _eligible(person)
        or contract is None
        or record.discovery_key != f"contract:{contract.pk}"
        or fresh["discovery"]["issues"]
        or source.get("skip")
        or source["terms"].get("term_type") != "fixed"
        or (source["execution"]["ends_on"] - now.astimezone(BJ).date()).days > 30
        or issues - {"contract_source_changed"}
    ):
        raise HttpError(409, "当前续签来源不能重新确认，请先检查到期合同并核对资料")
    return {
        **record.details,
        **fresh,
        "initial_reminder_at": record.details.get(
            "initial_reminder_at", fresh["initial_reminder_at"]
        ),
        "discovery": {
            **fresh["discovery"],
            "discovered_at": (record.details.get("discovery") or {}).get(
                "discovered_at", fresh["discovery"]["discovered_at"]
            ),
        },
    }
