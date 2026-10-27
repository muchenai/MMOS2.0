"""Explicit annual review and opt-in refresh, serialized with manual company edits."""

import calendar
import hashlib
import json
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import (
    CompanyCalendarDay,
    CompanyCalendarPreview,
    CompanyCalendarRefreshRun,
    CompanyCalendarSyncPolicy,
    HolidayCalendarDataset,
    Organization,
)
from .calendar import _require_manager, require_calendar_company

PREVIEW_TTL = 900
TOKEN_SALT = "organization.holiday-calendar.v1"


def shanghai_today():
    return timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))


def _next_month(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _validate_year(year):
    from modules.integration import services as integration

    try:
        integration.validate_holiday_year(year)
    except integration.HolidayCalendarError as error:
        raise HttpError(422, str(error)) from error


def _lock_company(actor, company_id):
    Organization.objects.select_for_update().filter(pk=company_id).first()
    _require_manager(actor)
    return require_calendar_company(company_id)


def _dataset(feed):
    row, _ = HolidayCalendarDataset.objects.get_or_create(
        year=feed["year"],
        digest=feed["digest"],
        defaults={key: feed[key] for key in ("source_url", "papers", "days")},
    )
    return row


def _calendar_state(company, year):
    rows = list(CompanyCalendarDay.objects.filter(company=company, day__year=year).order_by("day"))
    payload = [
        company.version,
        company.status,
        [
            [
                r.pk,
                str(r.day),
                r.version,
                r.is_working_day,
                r.source,
                r.category,
                r.holiday_name,
                r.dataset_id,
            ]
            for r in rows
        ],
    ]
    return rows, hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def _changes(rows, dataset, today):
    current = {row.day: row for row in rows}
    overrides = {item["date"]: item for item in dataset.days}
    changes, manual_count = [], 0
    for index in range(366 if calendar.isleap(dataset.year) else 365):
        day = date(dataset.year, 1, 1) + timedelta(days=index)
        old = current.get(day)
        if old and old.source == "MANUAL":
            manual_count += 1
            continue
        override = overrides.get(str(day))
        working = override["is_working_day"] if override else day.weekday() < 5
        name = override["name"] if override else ""
        category = (
            ("MAKEUP" if working else "HOLIDAY")
            if override
            else ("WEEKDAY" if working else "WEEKEND")
        )
        if old and (old.is_working_day, old.category, old.holiday_name) == (
            working,
            category,
            name,
        ):
            continue
        financial = old is None or old.is_working_day != working
        protected = day <= today or (financial and day < _next_month(today))
        changes.append(
            {
                "day": str(day),
                "previous": old.is_working_day if old else None,
                "previous_version": old.version if old else None,
                "is_working_day": working,
                "category": category,
                "holiday_name": name,
                "protected": protected,
                "financial": financial,
            }
        )
    return changes, manual_count


def _preview_out(preview):
    dataset = preview.dataset
    protected = sum(item["protected"] for item in preview.changes)
    return {
        "token": signing.dumps({"id": str(preview.pk)}, salt=TOKEN_SALT),
        "company_id": preview.company_id,
        "year": dataset.year,
        "digest": dataset.digest,
        "source_url": dataset.source_url,
        "papers": dataset.papers,
        "fetched_at": dataset.fetched_at,
        "checked_at": preview.created_at,
        "expires_at": preview.created_at + timedelta(seconds=PREVIEW_TTL),
        "changed_count": len(preview.changes),
        "manual_count": preview.manual_count,
        "protected_count": protected,
        "historical_effects": protected > 0,
        "affected_months": sorted({c["day"][:7] for c in preview.changes if c["financial"]}),
        "changes": preview.changes,
    }


def preview_holiday_calendar(actor, *, company_id, year):
    from modules.integration import services as integration

    _require_manager(actor)
    require_calendar_company(company_id)
    _validate_year(year)
    try:
        feed = integration.fetch_holiday_calendar(year)
    except integration.HolidayCalendarError as error:
        raise HttpError(422, str(error)) from error
    with transaction.atomic():
        company = _lock_company(actor, company_id)
        dataset = _dataset(feed)
        rows, fingerprint = _calendar_state(company, year)
        today = shanghai_today()
        changes, manual_count = _changes(rows, dataset, today)
        preview = CompanyCalendarPreview.objects.create(
            company=company,
            actor=actor,
            dataset=dataset,
            fingerprint=fingerprint,
            business_day=today,
            changes=changes,
            manual_count=manual_count,
        )
        return _preview_out(preview)


def _apply_changes(actor, company, dataset, changes, *, confirm_history, pending_count=0):
    rows = {
        row.day: row
        for row in CompanyCalendarDay.objects.filter(company=company, day__year=dataset.year)
    }
    create, update = [], []
    for change in changes:
        day = date.fromisoformat(change["day"])
        row = rows.get(day)
        if row is None:
            row = CompanyCalendarDay(company=company, day=day, updated_by=actor)
            create.append(row)
        else:
            row.version += 1
            update.append(row)
        row.is_working_day = change["is_working_day"]
        row.source, row.category = "HOLIDAY_CN", change["category"]
        row.holiday_name, row.dataset = change["holiday_name"], dataset
        row.updated_by, row.updated_at = actor, timezone.now()
    CompanyCalendarDay.objects.bulk_create(create)
    CompanyCalendarDay.objects.bulk_update(
        update,
        [
            "is_working_day",
            "source",
            "category",
            "holiday_name",
            "dataset",
            "version",
            "updated_by",
            "updated_at",
        ],
    )
    months = sorted({item["day"][:7] for item in changes if item["financial"]})
    result = {
        "changed_count": len(changes),
        "pending_count": pending_count,
        "affected_months": months,
        "digest": dataset.digest,
    }
    if changes:
        record_business_operation(
            actor=actor,
            action="company_calendar.annual_applied",
            object_type="company_calendar_annual",
            object_id=company.pk,
            after={
                "company_id": company.pk,
                "year": dataset.year,
                **result,
                "confirm_history": confirm_history,
                "changes": changes,
            },
        )
    if months:
        from modules.annotation.services import invalidate_operating_calendar_months

        invalidate_operating_calendar_months(company.pk, months)
    return result


@transaction.atomic
def apply_holiday_calendar(actor, *, company_id, token, confirm_history=False):
    _require_manager(actor)
    company = _lock_company(actor, company_id)
    try:
        payload = signing.loads(token, salt=TOKEN_SALT, max_age=PREVIEW_TTL)
        preview = CompanyCalendarPreview.objects.select_related("dataset").get(
            pk=payload["id"], company=company, actor=actor
        )
    except (
        signing.BadSignature,
        CompanyCalendarPreview.DoesNotExist,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        raise HttpError(409, "年度预览无效或已过期，请重新预览") from error
    if preview.applied_at:
        return preview.result
    _, fingerprint = _calendar_state(company, preview.dataset.year)
    if (
        fingerprint != preview.fingerprint
        or preview.business_day != shanghai_today()
        or timezone.now() > preview.created_at + timedelta(seconds=PREVIEW_TTL)
    ):
        raise HttpError(409, "日历或业务日期已变化，请重新预览")
    if type(confirm_history) is not bool:
        raise HttpError(422, "必须明确确认历史影响")
    if any(change["protected"] for change in preview.changes) and not confirm_history:
        raise HttpError(422, "变更涉及历史日期或当前月份计算，请明确确认历史影响")
    preview.result = _apply_changes(
        actor,
        company,
        preview.dataset,
        preview.changes,
        confirm_history=confirm_history,
    )
    preview.applied_at = timezone.now()
    preview.save(update_fields=["result", "applied_at"])
    return preview.result


def _policy_out(company_id, policy):
    return {
        "company_id": company_id,
        "enabled": bool(policy and policy.enabled),
        "granted_by_id": policy.granted_by_id if policy else None,
        "version": policy.version if policy else 0,
        "year_status": policy.year_status if policy else {},
        "scheduler_enabled": settings.HOLIDAY_CALENDAR_REFRESH_ENABLED,
    }


def calendar_sync_policy(actor, *, company_id):
    _require_manager(actor)
    require_calendar_company(company_id)
    return _policy_out(
        company_id, CompanyCalendarSyncPolicy.objects.filter(company_id=company_id).first()
    )


@transaction.atomic
def save_calendar_sync_policy(actor, *, company_id, enabled, version):
    company = _lock_company(actor, company_id)
    if type(enabled) is not bool:
        raise HttpError(422, "必须明确指定是否启用自动刷新")
    policy = CompanyCalendarSyncPolicy.objects.filter(company=company).first()
    if version != (policy.version if policy else 0):
        raise HttpError(409, "自动刷新配置已变化，请重新读取")
    if policy and policy.enabled == enabled:
        return _policy_out(company_id, policy)
    if policy is None:
        policy = CompanyCalendarSyncPolicy(company=company)
    else:
        policy.version += 1
    policy.enabled = enabled
    policy.granted_by = actor if enabled else policy.granted_by
    cancelled_at = timezone.now()
    CompanyCalendarRefreshRun.objects.filter(company=company, status="RUNNING").exclude(
        policy_version=policy.version
    ).update(status="CANCELLED", error_code="AUTHORIZATION_CHANGED", checked_at=cancelled_at)
    policy.year_status = {
        year: {
            **status,
            "status": "CANCELLED",
            "error_code": "AUTHORIZATION_CHANGED",
            "checked_at": cancelled_at.isoformat(),
        }
        if status.get("status") == "RUNNING"
        else status
        for year, status in policy.year_status.items()
    }
    policy.save()
    out = _policy_out(company_id, policy)
    record_business_operation(
        actor=actor,
        action="company_calendar.sync_policy_saved",
        object_type="company_calendar_annual",
        object_id=company.pk,
        after={key: out[key] for key in ("company_id", "enabled", "version", "granted_by_id")},
    )
    return out


def _status(policy, run, **values):
    # An old grant cannot publish into a reconfigured company's current status or run.
    if policy.version != run.policy_version:
        return
    run.status = values.pop("status")
    run.error_code = values.pop("error_code", "")
    run.result = values
    run.save()
    policy.year_status = {
        **policy.year_status,
        str(run.year): {
            **values,
            "status": run.status,
            "error_code": run.error_code,
            "checked_at": timezone.now().isoformat(),
            "attempts": run.attempts,
        },
    }
    policy.save(update_fields=["year_status", "updated_at"])


def _owned_refresh_run(run_id, attempt_generation, grant_version):
    """Caller holds the company lock; reload rather than saving a pre-HTTP instance."""
    return CompanyCalendarRefreshRun.objects.filter(
        pk=run_id,
        attempts=attempt_generation,
        policy_version=grant_version,
        status="RUNNING",
    ).first()


def refresh_company_holiday_calendar(company_id, year, idempotency_key):
    """Internal task entry: only explicitly granted, still-authorized policies can execute."""
    from modules.integration import services as integration

    _validate_year(year)
    with transaction.atomic():
        Organization.objects.select_for_update().filter(pk=company_id).first()
        policy = (
            CompanyCalendarSyncPolicy.objects.select_related("granted_by")
            .filter(company_id=company_id)
            .first()
        )
        if not policy or not policy.enabled:
            raise PermissionDenied
        run, _ = CompanyCalendarRefreshRun.objects.get_or_create(
            company_id=company_id,
            idempotency_key=idempotency_key,
            defaults={"year": year, "policy_version": policy.version},
        )
        if run.year != year or run.policy_version != policy.version:
            raise HttpError(409, "刷新授权版本已变化")
        if run.status == "SUCCEEDED":
            _require_manager(policy.granted_by)
            require_calendar_company(company_id)
            return run.result
        if run.status == "RUNNING" and run.checked_at > timezone.now() - timedelta(minutes=5):
            return {"status": "RUNNING"}
        if run.attempts >= 3:
            return {"status": "FAILED", "error_code": run.error_code}
        run.attempts += 1
        _status(policy, run, status="RUNNING")
        grant_version = policy.version
        attempt_generation = run.attempts
    try:
        _require_manager(policy.granted_by)
        require_calendar_company(company_id)
        feed = integration.fetch_holiday_calendar(year)
        with transaction.atomic():
            company = _lock_company(policy.granted_by, company_id)
            policy = CompanyCalendarSyncPolicy.objects.select_related("granted_by").get(
                company=company
            )
            if not policy.enabled or policy.version != grant_version:
                raise PermissionDenied
            owned_run = _owned_refresh_run(run.pk, attempt_generation, grant_version)
            if owned_run is None:
                return {"status": "SUPERSEDED"}
            run = owned_run
            _require_manager(policy.granted_by)
            dataset = _dataset(feed)
            rows, _ = _calendar_state(company, year)
            today = shanghai_today()
            changes, _ = _changes(rows, dataset, today)
            # Even future current-month changes can alter earlier weekly denominators.
            safe = [
                change
                for change in changes
                if date.fromisoformat(change["day"]) >= _next_month(today)
            ]
            result = _apply_changes(
                policy.granted_by,
                company,
                dataset,
                safe,
                confirm_history=False,
                pending_count=len(changes) - len(safe),
            )
            _status(policy, run, status="SUCCEEDED", **result)
            return result
    except Exception as error:
        with transaction.atomic():
            Organization.objects.select_for_update().get(pk=company_id)
            policy = CompanyCalendarSyncPolicy.objects.get(company_id=company_id)
            owned_run = _owned_refresh_run(run.pk, attempt_generation, grant_version)
            if owned_run is not None:
                _status(
                    policy,
                    owned_run,
                    status="FAILED",
                    error_code=(
                        error.code
                        if isinstance(error, integration.HolidayCalendarError)
                        else "AUTHORIZATION_REVOKED"
                        if isinstance(error, (PermissionDenied, HttpError))
                        else "REFRESH_FAILED"
                    ),
                )
        raise


def schedule_holiday_calendar_refresh():
    if not settings.HOLIDAY_CALENDAR_REFRESH_ENABLED:
        return 0
    from ..tasks import refresh_company_holiday_calendar_task

    today = shanghai_today()
    policies = CompanyCalendarSyncPolicy.objects.filter(enabled=True).order_by("updated_at", "pk")[
        :100
    ]
    count = 0
    for policy in policies:
        for year in (today.year, today.year + 1):
            key = f"{today}:{year}:v{policy.version}"
            refresh_company_holiday_calendar_task.delay(policy.company_id, year, key)
            count += 1
    return count
