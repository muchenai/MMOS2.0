"""Explicit company calendar. No weekends/holiday inference or implicit defaults."""

from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from ninja.errors import HttpError

from modules.audit.services import record_business_operation

from ..models import (
    CompanyCalendarDay,
    CompanyCalendarPreview,
    CompanyCalendarRefreshRun,
    HolidayCalendarDataset,
    Organization,
)


def _require_manager(actor):
    from modules.iam.services import business_permissions_enabled, project_authorization_summary

    if (
        not actor
        or not actor.is_authenticated
        or not actor.is_active
        or not get_user_model().objects.filter(pk=actor.pk, is_active=True).exists()
    ):
        raise PermissionDenied
    granular = business_permissions_enabled()
    code = (
        "organization.manage_operating_calendar"
        if granular
        else "annotation.manage_operating_sources"
    )
    summary = project_authorization_summary(
        actor,
        granular=granular,
        permission_codes=(code,),
    )
    allowed = summary["scopes"].get(code) == "all"
    if not allowed:
        raise PermissionDenied


def require_calendar_company(company_id):
    row = Organization.objects.filter(
        pk=company_id, organization_type="COMPANY", status="ACTIVE"
    ).first()
    if row is None:
        raise HttpError(422, "公司工作日历必须归属明确的有效公司")
    return row


def sole_calendar_company_id():
    """Resolve the confirmed single-company model, never guess among companies."""
    rows = list(Organization.objects.filter(organization_type="COMPANY")[:2])
    if len(rows) != 1:
        return None
    row = rows[0]
    if row.status != "ACTIVE" or row.parent_id is not None or row.company_id is not None:
        return None
    return row.pk


def company_calendar_projection(company_id, date_from, date_to):
    """Internal read service; domain caller already authorizes its project."""
    if date_to < date_from or (date_to - date_from).days > 3660:
        raise HttpError(422, "日历日期范围不合法")
    rows = list(
        CompanyCalendarDay.objects.filter(
            company_id=company_id, day__range=(date_from, date_to)
        ).order_by("day")
    )
    calendar = {row.day: row.is_working_day for row in rows}
    days = [date_from + timedelta(days=i) for i in range((date_to - date_from).days + 1)]
    return {
        "days": calendar,
        "missing_days": [day for day in days if day not in calendar],
        "versions": [(row.pk, row.version) for row in rows],
    }


def holiday_day_values(day, overrides):
    override = overrides.get(day.isoformat())
    if override:
        working = override["is_working_day"]
        return working, "MAKEUP" if working else "HOLIDAY", override["name"]
    working = day.weekday() < 5
    return working, "WEEKDAY" if working else "WEEKEND", ""


def _matches_applied_calendar(rows, year, digests):
    # 增量导入保留未变化日期的原始来源。仅核对已有日期，不推测或补写缺失日。
    datasets = HolidayCalendarDataset.objects.filter(year=year, digest__in=digests)
    for days in datasets.values_list("days", flat=True):
        overrides = {item["date"]: item for item in days}
        if all(
            day.year == year and holiday_day_values(day, overrides) == (working, category, name)
            for day, working, _, category, _, name in rows
        ):
            return True
    return False


def payroll_calendar_dates(date_from, date_to):
    """二期试算的日历依据。连休安排不能推导出其中国家法定计薪日的个数。"""
    company_id = sole_calendar_company_id()
    if company_id is None:
        return None, None
    rows = list(
        CompanyCalendarDay.objects.filter(
            company_id=company_id, day__range=(date_from, date_to)
        ).values_list(
            "day", "is_working_day", "source", "category", "dataset__digest", "holiday_name"
        )
    )
    if len(rows) != (date_to - date_from).days + 1:
        return None, None
    working = {day for day, is_work, *_ in rows if is_work}
    digests = {digest for *_, digest, _ in rows}
    if not all(
        source == "HOLIDAY_CN"
        and digest
        and category in {"WEEKDAY", "WEEKEND", "MAKEUP", "HOLIDAY"}
        for _, _, source, category, digest, _ in rows
    ):
        return working, None
    closures = {day for day, _, _, category, _, _ in rows if category == "HOLIDAY"}
    if not closures:
        if len(digests) > 1 and not _matches_applied_calendar(rows, date_from.year, digests):
            return working, None
        return working, set()
    # 法定日和调休日不能按名称猜。只消费与本月已应用的官方快照摘要一致的核准清单。
    authority = settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(date_from.strftime("%Y-%m"))
    if (
        not isinstance(authority, dict)
        or not isinstance(authority.get("calendar_digest"), str)
        or not isinstance(authority.get("source_ref"), str)
        or not authority["source_ref"].strip()
    ):
        return working, None
    digest = authority["calendar_digest"]
    # 其他月份有改动时，本月所有行仍可能保留旧来源。只接受本公司已应用的版本。
    if digest not in digests:
        applied = (
            CompanyCalendarPreview.objects.filter(
                company_id=company_id,
                applied_at__isnull=False,
                dataset__digest=digest,
                dataset__year=date_from.year,
            ).exists()
            or CompanyCalendarRefreshRun.objects.filter(
                company_id=company_id,
                year=date_from.year,
                status="SUCCEEDED",
                result__digest=digest,
            ).exists()
        )
        if not applied:
            return working, None
    if digests != {digest} and not _matches_applied_calendar(rows, date_from.year, [digest]):
        return working, None
    raw = authority.get("paid_dates")
    if (
        not isinstance(raw, list)
        or len(raw) > 31
        or not all(isinstance(value, str) for value in raw)
    ):
        return working, None
    try:
        paid = {date.fromisoformat(value) for value in raw}
    except ValueError:
        return working, None
    if len(paid) != len(raw) or not paid.issubset(closures) or paid & working:
        return working, None
    return working, paid


def payroll_calendar_evidence(date_from, date_to):
    working, paid = payroll_calendar_dates(date_from, date_to)
    return working, len(paid) if paid is not None else None


def list_calendar_days(actor, *, company_id, date_from, date_to):
    _require_manager(actor)
    require_calendar_company(company_id)
    projection = company_calendar_projection(company_id, date_from, date_to)
    return {
        "items": list(
            CompanyCalendarDay.objects.filter(
                company_id=company_id, day__range=(date_from, date_to)
            )
            .select_related("dataset")
            .order_by("day")
        ),
        "missing_days": projection["missing_days"],
    }


def _prepare_calendar_day_update(actor, company, *, day, is_working_day, version, row):
    if type(is_working_day) is not bool:
        raise HttpError(422, "必须明确指定是否工作日")
    before = {"is_working_day": row.is_working_day, "source": row.source} if row else {}
    if row is None:
        if version not in (0, None):
            return None, before, True
        row = CompanyCalendarDay(
            company=company, day=day, is_working_day=is_working_day, updated_by=actor
        )
    else:
        if version != row.version:
            return None, before, True
        row.is_working_day = is_working_day
        row.version += 1
        row.updated_by = actor
    row.source = "MANUAL"
    row.category = "MANUAL"
    row.holiday_name = ""
    row.dataset = None
    return row, before, False


@transaction.atomic
def save_calendar_day(actor, *, company_id, day, is_working_day, version=None):
    _require_manager(actor)
    Organization.objects.select_for_update().filter(pk=company_id).first()
    _require_manager(actor)
    company = require_calendar_company(company_id)
    existing = (
        CompanyCalendarDay.objects.select_for_update().filter(company=company, day=day).first()
    )
    row, before, conflicted = _prepare_calendar_day_update(
        actor, company, day=day, is_working_day=is_working_day, version=version, row=existing
    )
    if conflicted:
        raise HttpError(409, "日历版本已变化，请刷新")
    row.save()
    record_business_operation(
        actor=actor,
        action="company_calendar.saved",
        object_type="company_calendar",
        object_id=row.pk,
        before=before,
        after={
            "company_id": company.pk,
            "day": day,
            "version": row.version,
            "is_working_day": row.is_working_day,
            "source": row.source,
        },
    )
    from modules.annotation import services

    if not before or before["is_working_day"] != is_working_day:
        services.invalidate_operating_calendar(company.pk, day)
    return row


@transaction.atomic
def save_calendar_days_batch(actor, *, company_id, items):
    _require_manager(actor)
    Organization.objects.select_for_update().filter(pk=company_id).first()
    _require_manager(actor)
    company = require_calendar_company(company_id)
    if not items or len(items) > 62:
        raise HttpError(422, "批量保存日期数量须在 1 到 62 天之间")
    days = [item["day"] for item in items]
    if len(set(days)) != len(days):
        raise HttpError(422, "批量保存日期不能重复")
    ordered_items = sorted(items, key=lambda item: item["day"])
    existing_by_day = {
        row.day: row
        for row in CompanyCalendarDay.objects.select_for_update()
        .filter(company=company, day__in=days)
        .order_by("day")
    }
    prepared = []
    conflicts = []
    for item in ordered_items:
        row, before, conflicted = _prepare_calendar_day_update(
            actor,
            company,
            day=item["day"],
            is_working_day=item["is_working_day"],
            version=item.get("version"),
            row=existing_by_day.get(item["day"]),
        )
        if conflicted:
            conflicts.append(item["day"].isoformat())
        else:
            prepared.append((row, before))
    if conflicts:
        raise HttpError(409, f"以下日期日历版本已变化，请刷新：{', '.join(conflicts)}")
    from modules.annotation import services

    saved_rows = []
    for row, before in prepared:
        row.save()
        saved_rows.append(row)
        if not before or before["is_working_day"] != row.is_working_day:
            services.invalidate_operating_calendar(company.pk, row.day)
    record_business_operation(
        actor=actor,
        action="company_calendar.batch_saved",
        object_type="company_calendar",
        object_id=company.pk,
        after={
            "company_id": company.pk,
            "saved": len(saved_rows),
            "days": [
                {"day": row.day, "version": row.version, "is_working_day": row.is_working_day}
                for row in saved_rows
            ],
        },
    )
    return {"saved": len(saved_rows), "items": saved_rows}


def operating_calendar_companies(actor):
    _require_manager(actor)
    return [
        {"id": row.pk, "label": row.organization_name}
        for row in Organization.objects.filter(
            organization_type="COMPANY", status="ACTIVE"
        ).order_by("organization_id")
    ]
