"""Versioned, recoverable publication of operating results after committed source changes."""

import calendar
import logging
from datetime import date, timedelta

from django.conf import settings
from django.db import InterfaceError, OperationalError, transaction
from django.db.models import CharField, DateField, ExpressionWrapper, F, Q, Value
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Least
from django.utils import timezone

from ...models import OperatingReportCalculationSnapshot, OperatingWeeklyReport, Project
from .numeric_policy import (
    BASELINE,
    EMPTY_PROJECT_PAYMENT_DIGEST,
    includes_legacy_payment_costs,
    needs_piecework_review,
)

logger = logging.getLogger(__name__)


def calculate_report(report):
    from .sources import calculate_report as calculate

    return calculate(report, include_output_snapshot=True)


def schedule_operating_report_recalculation(report_id):
    from ...tasks import recalculate_operating_report_task

    version = (
        OperatingWeeklyReport.objects.filter(pk=report_id)
        .values_list("desired_version", flat=True)
        .first()
    )
    if version is None:
        return False
    try:
        recalculate_operating_report_task.delay(report_id, version)
    except Exception:
        # Pending is a durable outbox: recovery retries dispatch without leaking task inputs.
        logger.warning("Operating calculation dispatch pending report=%s", report_id)
        return False
    return True


def invalidate_operating_sources(
    project_id=None, *, date_from=None, date_to=None, calendar_months=None, week_starts=None
):
    with transaction.atomic():
        rows = OperatingWeeklyReport.objects.select_for_update().order_by("pk")
        if project_id is not None:
            rows = rows.filter(project_id=project_id)
        if date_from:
            rows = rows.filter(week_start__gte=date_from - timedelta(days=6))
        if date_to:
            rows = rows.filter(week_start__lte=date_to)
        if week_starts is not None:
            rows = rows.filter(week_start__in=week_starts)
        if calendar_months is not None:
            affected = Q(pk__in=[])
            for month in set(calendar_months):
                start = date.fromisoformat(month + "-01")
                end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
                affected |= Q(week_start__range=(start - timedelta(days=6), end))
            rows = rows.filter(affected)
        ids = list(rows.values_list("pk", flat=True))
        OperatingWeeklyReport.objects.filter(pk__in=ids).update(
            desired_version=F("desired_version") + 1, calculation_status="PENDING", error_code=""
        )
        from .work_items import sync_operating_work_item

        for report in OperatingWeeklyReport.objects.filter(pk__in=ids).select_related("project"):
            sync_operating_work_item(report)
        for report_id in ids:
            transaction.on_commit(lambda pk=report_id: schedule_operating_report_recalculation(pk))
        from .work_items import dispatch_source_operating_work_items

        source_eligible = project_id is None or (
            Project.objects.filter(pk=project_id, is_legacy=False)
            .filter(Q(status="OPERATING") | Q(projectoutputconfiguration__logical_source_id__gt=""))
            .exists()
        )
        if source_eligible:
            transaction.on_commit(lambda: dispatch_source_operating_work_items(project_id))
    return len(ids)


def invalidate_operating_calendar(company_id, day):
    return invalidate_operating_calendar_months(company_id, [day.strftime("%Y-%m")])


def invalidate_operating_calendar_months(company_id, months):
    from modules.organization.services import sole_calendar_company_id

    if sole_calendar_company_id() != company_id:
        return 0
    return invalidate_operating_sources(calendar_months=months)


def recalculate_operating_report(report_id, target_version):
    with transaction.atomic():
        report = OperatingWeeklyReport.objects.select_for_update().filter(pk=report_id).first()
        if not report:
            return "MISSING"
        if report.desired_version != target_version:
            return "STALE"
        if (
            report.calculation_version == target_version
            and report.calculation_status == "SUCCEEDED"
        ):
            return "CURRENT"
        if report.calculation_status == "RUNNING":
            return "RUNNING"
        report.calculation_status = "RUNNING"
        report.calculation_started_at = timezone.now()
        report.error_code = ""
        report.save(update_fields=["calculation_status", "calculation_started_at", "error_code"])
    try:
        computed = calculate_report(report)
        with transaction.atomic():
            current = OperatingWeeklyReport.objects.select_for_update().get(pk=report_id)
            if current.desired_version != target_version:
                return "STALE"
            if current.result and current.calculation_version:
                OperatingReportCalculationSnapshot.objects.get_or_create(
                    report=current,
                    calculation_version=current.calculation_version,
                    defaults={"result": current.result, "computed_at": current.computed_at},
                )
            current.result = computed
            current.calculation_version = target_version
            current.calculation_status = "SUCCEEDED"
            current.computed_at = timezone.now()
            current.error_code = ""
            current.save(
                update_fields=[
                    "result",
                    "calculation_version",
                    "calculation_status",
                    "computed_at",
                    "error_code",
                ]
            )
            from .work_items import sync_operating_work_item

            sync_operating_work_item(current)
    except Exception as error:
        with transaction.atomic():
            failed = OperatingWeeklyReport.objects.select_for_update().get(pk=report_id)
            if failed.desired_version != target_version:
                return "STALE"
            failed.calculation_status = "FAILED"
            failed.error_code = "CALCULATION_FAILED"
            failed.save(update_fields=["calculation_status", "error_code"])
            from .work_items import sync_operating_work_item

            sync_operating_work_item(failed)
        logger.warning(
            "Operating calculation failed report=%s version=%s", report_id, target_version
        )
        if isinstance(error, (OperationalError, InterfaceError)):
            raise
        return "FAILED"
    return "SUCCEEDED"


def legacy_payment_cost_filter():
    return Q(result__source_snapshot__project_payment_costs__isnull=False) & ~Q(
        result__source_snapshot__project_payment_costs=EMPTY_PROJECT_PAYMENT_DIGEST
    )


def invalidate_legacy_calculations(*, limit=100):
    """Version old result caches in bounded batches, retaining published evidence."""
    from .work_items import sync_operating_work_item

    with transaction.atomic():
        ids = list(
            OperatingWeeklyReport.objects.select_for_update(skip_locked=True)
            .filter(calculation_status="SUCCEEDED")
            .filter(
                Q(result__baseline_version__isnull=True)
                | ~Q(result__baseline_version=BASELINE)
                | Q(result__calculation_detail__isnull=True)
                | Q(result__calculation_detail=None)
                | Q(result__calculation_detail__position_attendance__isnull=True)
                | Q(result__calculation_detail__position_attendance=None)
                | legacy_payment_cost_filter()
            )
            .order_by("pk")
            .values_list("pk", flat=True)[:limit]
        )
        OperatingWeeklyReport.objects.filter(pk__in=ids).update(
            desired_version=F("desired_version") + 1,
            calculation_status="PENDING",
            error_code="",
        )
        for report in OperatingWeeklyReport.objects.filter(pk__in=ids).select_related("project"):
            sync_operating_work_item(report)
    return len(ids)


def invalidate_stale_cutoff_calculations(today, *, limit=100):
    """Catch up current and historical weeks without invalidating complete snapshots."""
    from .work_items import sync_operating_work_item

    required_cutoff = Least(
        ExpressionWrapper(F("week_start") + Value(6), output_field=DateField()),
        Value(today),
    )
    with transaction.atomic():
        ids = list(
            OperatingWeeklyReport.objects.select_for_update(skip_locked=True)
            .filter(calculation_status="SUCCEEDED", week_start__lte=today)
            .alias(
                snapshot_cutoff=KeyTextTransform.from_lookup("result__source_snapshot__cutoff"),
                required_cutoff=Cast(required_cutoff, CharField()),
            )
            .filter(snapshot_cutoff__lt=F("required_cutoff"))
            .exclude(snapshot_cutoff="")
            .order_by("pk")
            .values_list("pk", flat=True)[:limit]
        )
        OperatingWeeklyReport.objects.filter(pk__in=ids).update(
            desired_version=F("desired_version") + 1,
            calculation_status="PENDING",
            error_code="",
        )
        for report in OperatingWeeklyReport.objects.filter(pk__in=ids).select_related("project"):
            sync_operating_work_item(report)
    return len(ids)


def recover_operating_calculations():
    from zoneinfo import ZoneInfo

    from .position_cost_impact import recover_position_cost_recalculations
    from .work_items import (
        ensure_operating_source_work_items,
        reconcile_source_work_item_absence,
        recover_operating_weekly_reminders,
    )

    recover_position_cost_recalculations()
    ensure_operating_source_work_items()
    reconcile_source_work_item_absence()
    recover_operating_weekly_reminders()
    invalidate_legacy_calculations()
    today = timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    invalidate_stale_cutoff_calculations(today)
    seconds = getattr(settings, "OPERATING_CALCULATION_LEASE_SECONDS", 300)
    stale = timezone.now() - timedelta(seconds=seconds)
    OperatingWeeklyReport.objects.filter(
        calculation_status="RUNNING", calculation_started_at__lt=stale
    ).update(calculation_status="PENDING", desired_version=F("desired_version") + 1)
    ids = list(
        OperatingWeeklyReport.objects.filter(calculation_status="PENDING")
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    return sum(schedule_operating_report_recalculation(pk) for pk in ids)


def operating_report_computation(report):
    data = {**report.result}
    payment_stale = includes_legacy_payment_costs(data)
    effective_stale = (
        needs_piecework_review(data)
        or bool(report.result)
        and "business_effective_quantities" not in (report.result.get("source_snapshot") or {})
    )
    identity_stale = False
    if (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
        and report.result
        and not (report.result.get("source_snapshot") or {}).get("position_cost_identity")
    ):
        from .position_cost_impact import _position_cost_targets

        keys, blocked = _position_cost_targets(
            position_id=None,
            company_id=None,
            intervals=[
                {
                    "start": report.week_start.isoformat(),
                    "end": (report.week_start + timedelta(days=7)).isoformat(),
                }
            ],
            include_unmapped=True,
            scope_keys={(report.project_id, report.week_start)},
        )
        identity_stale = bool(keys) or blocked > 0
    if payment_stale:
        # Keep the original result in storage for audit. Until the correction is published,
        # only the independent production figures can be presented from this snapshot.
        data = {
            key: data[key]
            for key in ("automatic_quantity", "output_value", "quantity_unit", "reference_unit")
            if key in data
        }
        data["details"] = {"lookups": report.result.get("details", {}).get("lookups", {})}
    issues = [
        item if isinstance(item, dict) else {"code": item, "message": issue_message(item)}
        for item in data.get("issues", [])
    ]
    if payment_stale:
        issues.append({"code": "THEORETICAL_COST_PENDING", "message": "理论成本待重算"})
    if effective_stale:
        issues.append(
            {
                "code": "OUTPUT_EFFECTIVE_QUANTITY_PENDING",
                "message": "有效产出规则尚未重新计算，显示金额为旧结果",
            }
        )
    if identity_stale:
        issues.append(
            {
                "code": "POSITION_COST_IDENTITY_PENDING",
                "message": "职位成本身份切换尚未重新计算；显示金额为旧结果",
            }
        )
    if report.calculation_status == "FAILED":
        issues.append({"code": report.error_code, "message": "本次计算失败，保留上次成功结果"})
    elif (
        report.calculation_version != report.desired_version
        or report.calculation_status != "SUCCEEDED"
    ):
        issues.append(
            {
                "code": "CALCULATION_PENDING",
                "message": "最新输入尚未完成计算；已显示金额为上次成功结果"
                if report.result
                else "等待计算当前输入",
            }
        )
    data.update(
        calculation_status="PENDING"
        if identity_stale
        or (effective_stale or payment_stale)
        and report.calculation_status == "SUCCEEDED"
        else report.calculation_status,
        computed_at=report.computed_at,
        input_version=report.desired_version,
        baseline_version=report.result.get("baseline_version", "MMOS1.0-WEEKLY-20261023-V1"),
        issues=issues,
    )
    for field in ("automatic_quantity", "output_value", "total_cost", "profit", "profit_margin"):
        data.setdefault(field, None)
    return data


def issue_message(code):
    from .monthly_pricing import LABEL_MISSING, LAST_SUCCESS, RATE_MISSING

    if code == "missing:deferred_quote":
        return "待补报价（暂未核算产值）"
    if code == LABEL_MISSING:
        return "成本标签待补"
    if code == RATE_MISSING:
        return "取价待核对"
    if code == LAST_SUCCESS:
        return "本次重算失败，显示上次成功结果"
    labels = {
        "approved_quote": "有效报价",
        "configured_output_source": "已配置的产出表",
        "output_date_coverage": "部分产出未成功导入，请核对同步异常记录",
        "latest_output_sync": "最近产出同步未成功",
        "output_sync_failure": "后续产出同步未读到来源数据，相关日期待来源恢复后重算",
        "source_mapping": "产出字段映射已失效",
        "calendar": "公司工作日历",
        "output_columns": "产出表字段",
        "output_fact": "产出记录版本已过期",
        "hourly_cost": "岗位小时成本",
        "position_cost_mapping": "岗位成本与人事职位的明确关联，请先完成映射预检和处理异常",
        "position_cost_company": "人员与职位所属公司不一致，请核对人事任职",
        "approval_cost_date": "项目付款审批通过日期",
        "approval_cost_currency": "项目付款结算币种",
        "approval_cost_processing": "项目付款审批成本归集状态",
        "external_rate": "外部人员单价",
        "cost_pricing_method": "人员成本结算方式",
        "external_pricing_method": "外部成本计费方式",
        "internal_cost": "内部人员成本",
        "external_cost": "外部人员成本",
        "qc_passed_quantity": "质检通过量",
        "monthly_days": "客户月度要求天数",
        "formula_unit_price": "用于计算的项目单价",
        "unit_price": "项目报价单价",
        "pricing_method": "项目计价方式",
        "value": "有效产值",
        "cost": "成本",
        "profit": "利润",
        "margin": "有效利润率",
        "subsidy": "本周项目补贴",
        "extra_cost": "本周额外成本",
        "company_calendar": "公司工作日历",
        "company_working_days": "本周公司工作日",
        "current_role": "人员当前岗位",
        "attendance_hours": "出勤工时",
        "settlement_hours": "项目结算工时",
        "effective_quantity": "有效产出量",
        "automatic_quantity": "系统产值计费量",
        "output_quantity": "产出量",
        "trial_cost": "试标成本",
        "external_person_type": "外部人员类别",
        "source_kind": "内外部人员身份",
        "rejected_person_type": "来源人员类型校验失败，旧事实已排除当前计算",
        "source_quantity": "产出数量单位与计价方式",
        "first_submission_month": "首次提交所属月份",
        "project_week_source": "该项目本周来源数据",
        "business_date": "当前业务日期对应的计算结果",
        "headcount": "人员统计依据",
        "online_intern_empty_or_operand": "原线上实习生公式中的空条件，待基线对账确认",
    }
    parts = code.split(":")
    detail = labels.get(parts[1] if len(parts) > 1 else parts[0], "来源数据，请检查项目配置")
    return {
        "missing": "缺少",
        "missing_column": "来源表缺少字段：",
        "invalid": "格式无效：",
        "incomplete": "需核对：",
        "stale": "需更新：",
        "ambiguous": "存在多条匹配：",
        "zero": "当前为零，无法计算对应比例：",
        "unit_conflict": "单位不一致，请核对：",
        "retained": "沿用上次成功导入的产出：",
    }.get(parts[0], "需核对：") + detail


def invalidate_acceptance_output(batch, before_status):
    """Acceptance scope changes affect every cached week of the project."""
    if "ACCEPTED" in {before_status, batch.status}:
        invalidate_operating_sources(project_id=batch.project_id)
