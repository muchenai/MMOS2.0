"""Read-only weekly projection shared by list, detail and mutation responses."""

from datetime import timedelta

from django.db.models import CharField, F, Q
from django.db.models.functions import Cast
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam.services import attach_user_names

from ...models import OperatingWeeklyReport, Project
from .access import (
    _denied,
    _matches,
    _scope,
    authorization,
    can_comment,
    can_edit,
    require_project,
    visible_operating_projects,
)
from .amount_access import (
    amount_permissions,
    report_amount_permissions,
    standing_amount_permissions,
)
from .amount_projection import report_projection
from .report_manager_scope import ReportManagerScope, partial_week, scoped_week_data
from .trial_costs import prepare_trial_costs
from .week_scope import project_week_scope, project_week_scopes

VALUE_KEYS = ("automatic_quantity", "output_value", "total_cost", "profit", "profit_margin")
DETAIL_METRICS = (
    ("formula_price", "用于计算的价格", "operating", "元"),
    ("internal_cost", "内部人员成本", "operating", "元"),
    ("external_cost", "外部理论成本", "operating", "元"),
    ("external_trial_cost", "外部试标理论成本", "operating", "元"),
    ("trial_hours", "试标出勤工时", "operating", "小时"),
    ("trial_cost_total", "试标成本（已计入总成本）", "operating", "元"),
    ("production_cost", "非试标人员成本", "operating", "元"),
    ("senior_pm_days", "中级项目经理出勤", "staffing", "人天"),
    ("pm_days", "项目经理出勤", "staffing", "人天"),
    ("assistant_days", "项目助理出勤", "staffing", "人天"),
    ("senior_assistant_days", "高级项目助理出勤", "staffing", "人天"),
    ("qa_lead_days", "质检组长出勤", "staffing", "人天"),
    ("full_time_days", "全职岗位出勤", "staffing", "人天"),
    ("offline_intern_days", "线下实习生出勤", "staffing", "人天"),
    ("online_intern_days", "线上实习生出勤", "staffing", "人天"),
    ("deyang_bachelor_days", "德阳本科出勤", "staffing", "人天"),
    ("deyang_college_days", "德阳专科出勤", "staffing", "人天"),
    ("external_hours", "外部人员出勤", "staffing", "小时"),
    ("operator_count", "作业人数", "staffing", "人"),
    ("quality_count", "质检人数", "staffing", "人"),
)
FIELD_NAMES = (
    "checked_quantity",
    "subsidy",
    "extra_cost",
    "deviation",
    "measures",
    "plan_quantity",
    "staffing_plan",
    "remarks",
)


def computation_projection(report):
    from ... import services

    hook = getattr(services, "operating_report_computation", None)
    if callable(hook):
        return hook(report)
    current = (
        report.calculation_version == report.desired_version
        and report.calculation_status == "SUCCEEDED"
    )
    return {
        "calculation_status": report.calculation_status,
        "computed_at": report.computed_at,
        "input_version": report.desired_version,
        "baseline_version": "MMOS1.0-WEEKLY-20261023-V1",
        **{key: report.result.get(key) if current else None for key in VALUE_KEYS},
        "quantity_unit": report.result.get("quantity_unit"),
        "reference_unit": report.result.get("reference_unit"),
        "issues": report.result.get("issues", [])
        if current
        else [
            {
                "code": report.error_code or "CALCULATION_PENDING",
                "message": "尚无当前输入版本的有效计算结果",
            }
        ],
    }


def calculation_detail_projection(report, computed, *, include_rows):
    """Keep published metrics; enrich only rows from the identical input snapshot."""
    cached = computed.get("calculation_detail")
    if cached is None:
        return None
    detail = {**cached, "rows": []}
    current = (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
    )
    fingerprint = computed.get("input_fingerprint")
    if include_rows and current and fingerprint:
        from .sources import calculate_report

        fresh = calculate_report(report, include_calculation_rows=True)
        if fresh.get("input_fingerprint") == fingerprint:
            detail["rows"] = fresh["calculation_detail"]["rows"]
    return detail


def report_lookups(project, auth, values):
    main = project.parent if project.parent_id else project
    if project.parent_id:
        assigned = auth.get("member_permissions", {}).get(main.pk, ())
        standing = _matches(
            _scope(auth, "view_project"), main.pm_id, auth["routing_subject"]["person_id"]
        )
        if (
            main.is_legacy
            or _denied(auth, "view_project", main.pm_id)
            or not (standing or "project_read" in assigned)
        ):
            main = None
    return {
        **values,
        "main_project_id": main.pk if main else None,
        "main_project_name": main.project_name if main else None,
    }


def report_result(actor, report, *, auth=None, include_audit=True, scope=None, manager_scope=None):
    auth = auth or authorization(actor)
    project = report.project
    historical = manager_scope is not None and project.pk in manager_scope.historical
    windows = manager_scope.week_windows(project.pk, report.week_start) if manager_scope else None
    permissions = (
        manager_scope.permissions(project, auth)
        if manager_scope
        else report_amount_permissions(project, auth)
    )
    if windows == []:
        raise Http404
    if partial_week(windows, report.week_start):
        # 周级备注、人工费用、审计及人员明细均无法切分，使用逐日结果填充只读投影。
        result = {
            "id": report.pk,
            "project_id": project.pk,
            "project_name": project.project_name,
            "project_code": project.project_code,
            "pm_id": project.pm_id,
            "pm_name": project.pm.name if project.pm else "",
            "week_start": report.week_start,
            "week_end": report.week_start + timedelta(days=6),
            "first_submitted_at": report.first_submitted_at,
            "updated_at": report.updated_at,
            "version": report.version,
            "comment_version": report.comment_version,
            "checked_quantity": "",
            "subsidy": None,
            "extra_cost": None,
            "deviation": "",
            "measures": "",
            "plan_quantity": None,
            "staffing_plan": "",
            "remarks": "",
            "pmo_comment": "",
            "can_edit": False,
            "can_comment": False,
            "confirmation_status": "CONFIRMED",
            "calculation_status": report.calculation_status,
            "computed_at": report.computed_at,
            "input_version": report.desired_version,
            "calculated_version": report.calculation_version,
            "baseline_version": report.result.get("baseline_version", ""),
            "audit": [],
            "financial_summary": None,
            **scoped_week_data(report, manager_scope, windows),
        }
        return report_projection(result, **permissions)
    include_audit = include_audit and not historical
    computed = computation_projection(report)
    computed["calculation_detail"] = calculation_detail_projection(
        report, computed, include_rows=include_audit
    )
    details = computed.get("details", {})
    events = attach_user_names(report.events.all()) if include_audit else []
    result = {
        "id": report.pk,
        "project_id": project.pk,
        "project_name": project.project_name,
        "project_code": project.project_code,
        "pm_id": project.pm_id,
        "pm_name": project.pm.name if project.pm else "",
        "week_start": report.week_start,
        "week_end": report.week_start + timedelta(days=6),
        **(scope or project_week_scope(project, report.week_start)).projection(),
        "first_submitted_at": report.first_submitted_at,
        "updated_at": report.updated_at,
        "version": report.version,
        "comment_version": report.comment_version,
        **{name: getattr(report, name) for name in FIELD_NAMES},
        "pmo_comment": report.pmo_comment,
        "can_edit": can_edit(auth, project),
        "can_comment": can_comment(auth, project),
        "confirmation_status": "CONFIRMED",
        **computed,
        "calculated_version": report.calculation_version,
        "metrics": [
            {
                "key": key,
                "label": label,
                "section": section,
                "unit": unit,
                "value": details.get(key, {}).get("value"),
                "complete": details.get(key, {}).get("complete", False),
                "issues": details.get(key, {}).get("issues", ["尚无有效计算结果"]),
            }
            for key, label, section, unit in DETAIL_METRICS
        ],
        "lookups": {
            **report_lookups(project, auth, details.get("lookups", {})),
            "mentor_pm_id": project.mentor_pm_id,
            "mentor_pm_name": project.mentor_pm.name if project.mentor_pm_id else None,
        },
        "financial_summary": _financial_summary(project, auth) if include_audit else None,
        "audit": [
            {
                "id": event.pk,
                "actor_id": event.actor_id,
                "actor_name": event.actor_name,
                "action": event.action,
                "created_at": event.created_at,
                "version": event.version,
                "comment_version": event.comment_version,
                "changed_fields": event.changed_fields,
            }
            for event in events
        ]
        if include_audit
        else [],
    }

    return report_projection(result, **permissions)


def financial_summary(actor, project_id):
    auth = authorization(actor)
    project = require_project(actor, project_id, auth=auth, member_actions=("weekly_read",))
    return _financial_summary(project, auth)


def _financial_summary(project, auth):
    """Keep the established operating summary and scope each delegated monetary field."""
    from ...models import AcceptanceBillingRequest
    from ..delivery import _invoice_status, _receipt_status, annotated_progress

    assigned = auth.get("member_permissions", {}).get(project.pk, ())
    standing_value = standing_amount_permissions(project, auth)["value"]
    member_progress = "project_read" in assigned
    invoice_read = not _denied(auth, "view_settlement_invoice", project.pm_id)
    receipt_read = not _denied(auth, "view_settlement_receipt", project.pm_id)
    show_invoice = invoice_read and (standing_value or "invoice" in assigned)
    show_receipt = receipt_read and (standing_value or "receipt" in assigned)
    if not (standing_value or member_progress):
        return {
            "available": False,
            "reason": "无产值金额查看权限",
            "basis": "PROJECT_CUMULATIVE",
            **{
                key: None
                for key in (
                    "accepted_amount",
                    "invoiced_amount",
                    "received_amount",
                    "outstanding_amount",
                    "unallocated_amount",
                    "invoice_status",
                    "receipt_status",
                )
            },
        }
    totals = annotated_progress(type(project).objects.filter(pk=project.pk)).get()
    invoice_status = _invoice_status(totals.settlement_declared, totals.settlement_invoiced)
    if project.commercial_workflow_version == 2:
        billing = AcceptanceBillingRequest.objects.filter(project=project)
        invoice_status = (
            "PENDING"
            if billing.filter(status="PENDING").exists()
            else "COMPLETED"
            if billing.exists()
            else "PARTIAL"
            if totals.settlement_invoiced
            else "NOT_APPLICABLE"
        )
    receipt_status = _receipt_status(totals.settlement_invoiced, totals.settlement_received)
    if totals.quotation_adjustment_pending:
        if project.commercial_workflow_version != 2 or invoice_status != "COMPLETED":
            invoice_status = "ADJUSTMENT_PENDING"
        receipt_status = "ADJUSTMENT_PENDING"
    return {
        "available": True,
        "reason": "",
        "basis": "PROJECT_CUMULATIVE",
        "accepted_amount": str(totals.settlement_accepted) if standing_value else None,
        "invoiced_amount": str(totals.settlement_invoiced) if show_invoice else None,
        "received_amount": str(totals.settlement_received) if show_receipt else None,
        "outstanding_amount": str(totals.settlement_invoiced - totals.settlement_received)
        if show_invoice and show_receipt
        else None,
        "unallocated_amount": str(totals.settlement_cash - totals.settlement_received)
        if standing_value and show_receipt
        else None,
        "invoice_status": invoice_status if invoice_read else None,
        "receipt_status": receipt_status if receipt_read else None,
    }


def member_financial_summary(actor, project_id):
    from .sources import _quote

    auth = authorization(actor)
    if "project_read" not in auth["member_permissions"].get(project_id, ()):
        raise Http404
    project = get_object_or_404(Project, pk=project_id, is_legacy=False)
    finances = _financial_summary(project, auth)
    quote = None
    if report_amount_permissions(project, auth)["quote_allowed"]:
        quote, _ = _quote(project)
    return {
        "quote_unit_price": str(quote.unit_price)
        if quote and quote.unit_price is not None
        else None,
        "quote_pricing_method": quote.pricing_method if quote else None,
        "invoiced_amount": finances["invoiced_amount"],
        "received_amount": finances["received_amount"],
        "invoice_status": finances["invoice_status"] or "HIDDEN",
        "receipt_status": finances["receipt_status"] or "HIDDEN",
    }


def scoped_reports(actor, *, auth=None):
    return OperatingWeeklyReport.objects.filter(
        project__in=visible_operating_projects(actor, auth=auth, member_actions=("weekly_read",))
    ).select_related("project__pm", "project__requirement", "project__parent", "project__mentor_pm")


def detail(actor, report_id):
    auth = authorization(actor)
    current = scoped_reports(actor, auth=auth).filter(pk=report_id).first()
    if current is not None:
        return report_result(actor, current, auth=auth)
    row = get_object_or_404(
        OperatingWeeklyReport.objects.select_related(
            "project__pm", "project__parent", "project__mentor_pm"
        ),
        pk=report_id,
    )
    scope = ReportManagerScope(
        actor,
        auth,
        project_id=row.project_id,
        start=row.week_start,
        end=row.week_start + timedelta(days=6),
    )
    if row.project_id not in scope.historical:
        raise Http404
    if partial_week(scope.week_windows(row.project_id, row.week_start), row.week_start):
        prepare_trial_costs([row])
    return report_result(actor, row, auth=auth, manager_scope=scope)


def page(
    actor,
    *,
    project_id=None,
    pm_id=None,
    start=None,
    end=None,
    search="",
    calculation_status=None,
    has_issues=False,
    offset=0,
    limit=50,
):
    if offset < 0 or not 1 <= limit <= 200 or start and end and start > end:
        raise HttpError(422, "查询范围不合法")
    auth = authorization(actor)
    manager_scope = ReportManagerScope(
        actor, auth, start=start, end=end, pm_id=pm_id, project_id=project_id
    )
    rows = OperatingWeeklyReport.objects.filter(manager_scope.report_filter()).select_related(
        "project__pm", "project__requirement", "project__parent", "project__mentor_pm"
    )
    if has_issues:
        rows = rows.filter(
            ~Q(calculation_status="SUCCEEDED")
            | ~Q(calculation_version=F("desired_version"))
            | Q(result__issues__0__isnull=False)
            | Q(result__value_complete=False)
            | Q(result__cost_complete=False)
            | Q(result__profit_complete=False)
        )
    if calculation_status is not None:
        if calculation_status not in {"PENDING", "RUNNING", "SUCCEEDED", "FAILED"}:
            raise HttpError(422, "计算状态不合法")
        rows = rows.filter(calculation_status=calculation_status)
    if project_id is not None:
        rows = rows.filter(project_id=project_id)
    if start:
        rows = rows.filter(week_start__gte=start - timedelta(days=6))
    if end:
        rows = rows.filter(week_start__lte=end)
    if search:
        term = search.strip()
        match = (
            Q(project__project_name__icontains=term)
            | Q(project__project_code__icontains=term)
            | Q(project__pm__name__icontains=term)
            | Q(week_label__icontains=term)
        )
        number = term.removeprefix("#")
        if number.isascii() and number.isdigit() and len(number) <= 19 and int(number) < 2**63:
            match |= Q(pk=int(number))
        rows = rows.annotate(week_label=Cast("week_start", output_field=CharField())).filter(match)
    total = rows.count()
    selected = list(rows.order_by("-week_start", "-pk")[offset : offset + limit])
    prepare_trial_costs(
        [
            row
            for row in selected
            if partial_week(
                manager_scope.week_windows(row.project_id, row.week_start), row.week_start
            )
        ]
    )
    scopes = project_week_scopes(
        {row.project_id: row.project for row in selected}.values(),
        {row.week_start for row in selected},
    )
    return {
        "items": [
            report_result(
                actor,
                row,
                auth=auth,
                include_audit=False,
                scope=scopes[row.project_id, row.week_start],
                manager_scope=manager_scope,
            )
            for row in selected
        ],
        "total": total,
    }


def projects(actor, *, search="", offset=0, limit=200, start=None, end=None):
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "分页范围不合法")
    auth = authorization(actor)
    match = Q(project_name__icontains=search) | Q(project_code__icontains=search) if search else Q()
    if start is not None or end is not None:
        from .dashboard_scope import dashboard_pool
        from .periods import DateRange

        if not start or not end or end < start or (end - start).days > 366:
            raise HttpError(422, "项目查询期间不合法")
        rows = sorted(
            dashboard_pool(actor, auth, [DateRange(start, end)], selection=match),
            key=lambda p: (p.project_code, p.pk),
        )
        total = len(rows)
    else:
        rows = (
            visible_operating_projects(actor, auth=auth, member_actions=("weekly_read",))
            .filter(match)
            .order_by("project_code", "pk")
        )
        total = rows.count()
    selected = list(rows[offset : offset + limit])
    managers = {
        p.pk: sorted({seg.manager_id for seg in p.operating_segments if seg.manager_id is not None})
        for p in selected
        if hasattr(p, "operating_segments")
    }
    from modules.hr.models import Person

    names = dict(
        Person.objects.filter(pk__in={pk for ids in managers.values() for pk in ids}).values_list(
            "pk", "name"
        )
    )
    return {
        "items": [
            {
                "managers": [
                    {"id": pk, "name": names[pk]} for pk in managers[row.pk] if pk in names
                ]
                if row.pk in managers
                else None,
                "id": row.pk,
                "name": row.project_name,
                "group_id": row.parent_id or row.pk,
                "code": row.project_code,
                "pm_id": row.pm_id,
                "pm_name": row.pm.name if row.pm else "",
                "can_submit": can_edit(auth, row),
                "amount_permissions": amount_permissions(actor, row, auth=auth),
            }
            for row in selected
        ],
        "total": total,
    }
