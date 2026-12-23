"""Explicit company calendar. No weekends/holiday inference or implicit defaults."""

import calendar as py_calendar
import hashlib
import json
import re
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
    CompanyStatutoryPaidMonth,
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


def _month_rows_digest(rows) -> str:
    payload = [
        [day.isoformat(), bool(is_work), source, category, ds_digest or "", name]
        for day, is_work, source, category, ds_digest, name in sorted(rows, key=lambda r: r[0])
    ]
    return hashlib.sha256(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def payroll_statutory_paid_authority(month_key: str) -> dict | None:
    configured = settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(month_key)
    if configured is not None:
        return configured
    if not isinstance(month_key, str) or not re.fullmatch(
        r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", month_key
    ):
        return None
    company_id = sole_calendar_company_id()
    if company_id is None:
        return None
    row = CompanyStatutoryPaidMonth.objects.filter(
        company_id=company_id, month=date.fromisoformat(f"{month_key}-01")
    ).first()
    if row is None:
        return None
    return {
        "mode": "DB_CONFIRMED",
        "calendar_digest": row.calendar_digest,
        "source_ref": row.source_ref,
        "paid_dates": row.paid_dates,
        "version": row.version,
    }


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
    month_key = date_from.strftime("%Y-%m")
    authority = settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(month_key)
    if (
        authority is None
        and date_from.day == 1
        and (date_to.year, date_to.month)
        == (
            date_from.year,
            date_from.month,
        )
    ):
        db_row = CompanyStatutoryPaidMonth.objects.filter(
            company_id=company_id, month=date_from
        ).first()
        if db_row is not None:
            if (
                db_row.calendar_digest != _month_rows_digest(rows)
                or not isinstance(db_row.paid_dates, list)
                or len(db_row.paid_dates) > 31
                or not all(isinstance(v, str) for v in db_row.paid_dates)
            ):
                return working, None
            try:
                paid = {date.fromisoformat(v) for v in db_row.paid_dates}
            except ValueError:
                return working, None
            if (
                len(paid) != len(db_row.paid_dates)
                or any(d < date_from or d > date_to for d in paid)
                or (paid & working)
            ):
                return working, None
            return working, paid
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
    row.is_statutory_paid_holiday = False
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


def _parse_calendar_month(month: str) -> tuple[date, date]:
    if not isinstance(month, str) or not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", month):
        raise HttpError(422, "月份格式须为 YYYY-MM")
    start = date.fromisoformat(f"{month}-01")
    end = start.replace(day=py_calendar.monthrange(start.year, start.month)[1])
    return start, end


def _month_calendar_digest(company, start: date, end: date) -> tuple[bool, str]:
    rows = list(
        CompanyCalendarDay.objects.filter(company=company, day__range=(start, end))
        .values_list(
            "day", "is_working_day", "source", "category", "dataset__digest", "holiday_name"
        )
        .order_by("day")
    )
    if len(rows) != (end - start).days + 1:
        return False, ""
    return True, _month_rows_digest(rows)


def get_statutory_paid_holidays(actor, *, company_id: int, month: str) -> dict:
    from modules.payroll import services as payroll_services

    _require_manager(actor)
    company = require_calendar_company(company_id)
    start, end = _parse_calendar_month(month)
    salary_locked, salary_lock_reason = payroll_services.salary_month_calendar_lock_status(start)
    env_cfg = settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(month)
    if isinstance(env_cfg, dict) and isinstance(env_cfg.get("paid_dates"), list):
        return {
            "company_id": company.pk,
            "month": month,
            "configured": True,
            "source": "SETTINGS",
            "source_ref": str(env_cfg.get("source_ref") or ""),
            "calendar_digest": str(env_cfg.get("calendar_digest") or ""),
            "paid_dates": [date.fromisoformat(v) for v in env_cfg["paid_dates"]],
            "version": 1,
            "editable": False,
            "locked": True,
            "lock_reason": salary_lock_reason or "该月份法定带薪假已由系统配置锁定，保持只读",
            "stale": False,
            "recalculated_trial": False,
        }
    row = CompanyStatutoryPaidMonth.objects.filter(company=company, month=start).first()
    if row is None:
        return {
            "company_id": company.pk,
            "month": month,
            "configured": False,
            "source": "NONE",
            "source_ref": "",
            "calendar_digest": "",
            "paid_dates": [],
            "version": 0,
            "editable": not salary_locked,
            "locked": salary_locked,
            "lock_reason": salary_lock_reason,
            "stale": False,
            "recalculated_trial": False,
        }
    complete, current_digest = _month_calendar_digest(company, start, end)
    return {
        "company_id": company.pk,
        "month": month,
        "configured": True,
        "source": "DATABASE",
        "source_ref": row.source_ref,
        "calendar_digest": row.calendar_digest,
        "paid_dates": [date.fromisoformat(v) for v in row.paid_dates],
        "version": row.version,
        "editable": not salary_locked,
        "locked": salary_locked,
        "lock_reason": salary_lock_reason,
        "stale": (not complete) or (row.calendar_digest != current_digest),
        "recalculated_trial": False,
    }


@transaction.atomic
def save_statutory_paid_holidays(
    actor, *, company_id: int, month: str, paid_dates: list[date], source_ref: str
) -> dict:
    from modules.payroll import services as payroll_services

    _require_manager(actor)
    company = require_calendar_company(company_id)
    start, end = _parse_calendar_month(month)
    env_cfg = settings.PAYROLL_STATUTORY_PAID_CALENDAR.get(month)
    if isinstance(env_cfg, dict) and isinstance(env_cfg.get("paid_dates"), list):
        raise HttpError(409, "该月份法定带薪假已由系统配置锁定，不可在线修改")
    salary_locked, salary_lock_reason = payroll_services.salary_month_calendar_lock_status(start)
    if salary_locked:
        raise HttpError(409, salary_lock_reason)
    clean_ref = (source_ref or "").strip()
    if not clean_ref:
        raise HttpError(422, "请填写法定带薪假核定文号或依据")
    parsed_paid: list[date] = []
    for item in paid_dates:
        if type(item) is date:
            parsed_paid.append(item)
        elif isinstance(item, str):
            try:
                parsed_paid.append(date.fromisoformat(item))
            except ValueError:
                raise HttpError(422, "法定带薪假日格式无效，须为 YYYY-MM-DD") from None
        else:
            raise HttpError(422, "法定带薪假日格式无效")
    ordered_paid = sorted(set(parsed_paid))
    if len(ordered_paid) != len(parsed_paid):
        raise HttpError(422, "法定带薪假日列表不能包含重复日期")
    if any(d < start or d > end for d in ordered_paid):
        raise HttpError(422, "法定带薪假日必须位于所选月份内")
    day_qs = list(
        CompanyCalendarDay.objects.select_for_update(of=("self",))
        .select_related("dataset")
        .filter(company=company, day__range=(start, end))
        .order_by("day")
    )
    if len(day_qs) != (end - start).days + 1:
        raise HttpError(409, "当月企业工作日历尚未完整铺设，请先补齐或应用年度日历")
    by_day = {r.day: r for r in day_qs}
    if any(by_day[d].is_working_day for d in ordered_paid):
        raise HttpError(422, "工作日不可同时设为国家法定带薪放假日")
    paid_set = set(ordered_paid)
    for r in day_qs:
        flag = r.day in paid_set
        if r.is_statutory_paid_holiday != flag:
            r.is_statutory_paid_holiday = flag
            r.save(update_fields=["is_statutory_paid_holiday", "updated_at"])
    rows_tuples = [
        (
            r.day,
            r.is_working_day,
            r.source,
            r.category,
            r.dataset.digest if r.dataset_id else None,
            r.holiday_name,
        )
        for r in day_qs
    ]
    digest = _month_rows_digest(rows_tuples)
    paid_iso = [d.isoformat() for d in ordered_paid]
    existing = (
        CompanyStatutoryPaidMonth.objects.select_for_update()
        .filter(company=company, month=start)
        .first()
    )
    if existing is None:
        obj = CompanyStatutoryPaidMonth.objects.create(
            company=company,
            month=start,
            calendar_digest=digest,
            paid_dates=paid_iso,
            source_ref=clean_ref,
            version=1,
            updated_by=actor,
        )
    else:
        existing.calendar_digest = digest
        existing.paid_dates = paid_iso
        existing.source_ref = clean_ref
        existing.version += 1
        existing.updated_by = actor
        existing.save()
        obj = existing
    recalculated_trial = payroll_services.invalidate_unarchived_salary_for_calendar(start)
    record_business_operation(
        actor=actor,
        action="company_calendar.statutory_paid_saved",
        object_type="company_calendar",
        object_id=obj.pk,
        after={
            "company_id": company.pk,
            "month": month,
            "paid_dates": paid_iso,
            "source_ref": clean_ref,
            "calendar_digest": digest,
            "version": obj.version,
        },
    )
    return {
        "company_id": company.pk,
        "month": month,
        "configured": True,
        "source": "DATABASE",
        "source_ref": obj.source_ref,
        "calendar_digest": obj.calendar_digest,
        "paid_dates": ordered_paid,
        "version": obj.version,
        "editable": True,
        "locked": False,
        "lock_reason": "",
        "stale": False,
        "recalculated_trial": recalculated_trial,
    }
