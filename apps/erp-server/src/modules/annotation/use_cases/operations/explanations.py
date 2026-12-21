"""Read-only explanations over the exact project/week population used by the dashboard."""

from dataclasses import asdict
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone
from ninja.errors import HttpError

from ...models import ProjectOutputError, ProjectOutputFact, ProjectOutputSyncJob
from ..output_access import output_authorization, output_project_allowed
from ..output_person_types import source_field_value
from .access import authorization, can_edit, current_week
from .amount_access import aggregate_amount_permissions, amount_permissions, permits_metric
from .dashboard import KEYS, _period, _period_reports, _projects, confirmation_counts, scoped_entry
from .monthly_pricing import MONTHLY_COST_ISSUES
from .recalculation import issue_message

COST_ONLY_SUBJECTS = frozenset(
    {
        "hourly_cost",
        "position_cost_mapping",
        "position_cost_company",
        "approval_cost_date",
        "approval_cost_currency",
        "approval_cost_processing",
        "external_rate",
        "external_person_type",
        "external_trial_cost",
        "external_settlement",
        "cost_pricing_method",
        "external_pricing_method",
        "internal_cost",
        "external_cost",
        "company_borne_cost",
        "role_cost",
        "approved_pay",
        "cost",
        "subsidy",
        "extra_cost",
        "trial_cost",
        "daily_cost",
        "monthly_cost_label",
        "monthly_cost_rate",
        "online_intern_empty_or_operand",
    }
)
COST_ONLY_CODES = frozenset(MONTHLY_COST_ISSUES) | {
    "unmapped:scheme_two",
    "incomplete:daily_cost",
    "trial:failure_reason_missing",
    "trial:start_missing",
}
PROFIT_ONLY_CODES = frozenset(
    {
        "incomplete:daily_profit",
        "missing:profit",
        "incomplete:profit",
    }
)
MARGIN_ONLY_CODES = frozenset(
    {
        "missing:margin",
        "incomplete:margin",
    }
)
VALUE_ONLY_SUBJECTS = frozenset(
    {
        "daily_value",
        "value",
        "approved_quote",
        "deferred_quote",
        "formula_unit_price",
        "unit_price",
        "pricing_method",
        "monthly_days",
        "first_submission_month",
        "manager_value_allocation",
        "checked_quantity",
    }
)


def _reason_permitted(code, perms):
    subject = code.split(":", 1)[1] if ":" in code else code
    if not perms["cost"] and (code in COST_ONLY_CODES or subject in COST_ONLY_SUBJECTS):
        return False
    if not permits_metric(perms, "margin") and code in MARGIN_ONLY_CODES:
        return False
    if not permits_metric(perms, "profit") and code in PROFIT_ONLY_CODES:
        return False
    return perms["value"] or subject not in VALUE_ONLY_SUBJECTS


MESSAGES = {
    "output_after_pause_or_end": "暂停或结束后仍有产出记录，已保留数据，请核对业务日期。",
    "status_time_unknown": "状态时间记录不完整，请核对；未按最后编辑时间推算。",
    "status_date_conflict": "基础资料结束日期与状态记录不一致，请核对。",
    "incomplete:output_date_coverage": (
        "部分产出未成功导入，请核对下列日期的同步异常记录；无产出的日期不要求补齐。"
    ),
    "unknown:external_person_type": "无法识别外部计费类别，请核对产出表的外部人员类型及费率。",
    "unknown:source_kind": "人员内外部身份缺失或与人员主库冲突，请核对人员绑定与来源身份。",
    "unmapped:scheme_two": "外部人员方案二尚无可用计算分支，不能作为完整成本计入。",
    "report:unsubmitted": "该业务周尚未提交经营周报，当前使用来源数据自动预览；不代表权限不足。",
    "calculation:pending": "当前输入版本尚未完成计算，请在周报中查看计算进度。",
    "calculation:failed": "当前输入版本计算失败，请在周报中查看失败原因。",
    "incomplete:latest_output_sync": "该业务周对应的产出同步未全部成功。",
    "source_state_unverified": "当前来源尚未完成读取核对，暂不要求提交空周报。",
    "detail:unavailable": "指标不完整，但当前计算结果未保存具体原因，请进入周报来源核对。",
    "incomplete:daily_value": "所选日期内的逐日产值不完整。",
    "incomplete:daily_cost": "所选日期内的逐日成本不完整。",
    "incomplete:daily_profit": "所选日期内的逐日利润不完整。",
}


def explain_report(report, entry):
    current = entry["calculation_state"] == "success"
    reconciliation_only = not entry["confirmed"] and not entry.get("submission_required", True)
    detail = (report.result.get("calculation_detail") or {}) if current else {}
    grouped = {}
    if not entry["confirmed"] and not reconciliation_only:
        grouped["report:unsubmitted"] = {}
    for reason in detail.get("issues", []):
        grouped[reason["code"]] = reason
    for code in (
        entry["issues"]
        if current or reconciliation_only
        else ["calculation:" + entry["calculation_state"]]
    ):
        if reconciliation_only and code == "calculation:pending":
            continue
        grouped.setdefault(code, {})
    affected = [key for key in KEYS if not entry[key + "_complete"]]
    if "value" in affected or "profit" in affected:
        affected.append("margin")
    if affected and not any(code != "report:unsubmitted" for code in grouped):
        grouped["detail:unavailable"] = {}
    return {
        "week_start": report.week_start,
        "week_end": report.week_start + timedelta(days=6),
        "report_id": report.pk,
        "report_status": "SUBMITTED"
        if entry["confirmed"]
        else "RECONCILIATION_REQUIRED"
        if reconciliation_only
        else "UNSUBMITTED",
        "calculation_state": entry["calculation_state"],
        "computed_at": entry.get("computed_at"),
        "affected_metrics": affected,
        "reasons": [
            {
                "code": code,
                "message": MESSAGES.get(code) or item.get("message") or issue_message(code),
                "count": item.get("count", 1),
                "dates": item.get("dates", []),
                "source_ids": item.get("source_ids", []),
                "job_id": item.get("job_id")
                or (
                    detail.get("latest_sync_id")
                    if code == "incomplete:latest_output_sync"
                    else None
                ),
            }
            for code, item in grouped.items()
        ],
    }


def explanations(
    actor,
    *,
    kind="week",
    selected_date=None,
    custom_end=None,
    project_ids=None,
    pm_id=None,
    category="all",
    metric=None,
    offset=0,
    limit=20,
    group_ids=None,
):
    if category not in {"all", "unconfirmed", "incomplete", "source"} or metric not in {
        None,
        *KEYS,
    }:
        raise HttpError(422, "说明筛选条件不合法")
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页范围不合法")
    period = _period(kind, selected_date, custom_end).query_range
    auth = authorization(actor)
    projects = _projects(
        actor, project_ids, pm_id, group_ids=group_ids, auth=auth, periods=[period]
    )
    amount_scope = {p.pk: amount_permissions(actor, p, auth=auth) for p in projects}
    if metric and any(not permits_metric(perms, metric) for perms in amount_scope.values()):
        raise HttpError(403, "无该指标的完整范围查看权限")
    by_id = {project.pk: project for project in projects}
    reports = _period_reports(projects, period)
    pairs = [
        (report, entry)
        for report in reports
        if (entry := scoped_entry(report, by_id[report.project_id], period)) is not None
    ]
    selected = []
    for report, entry in pairs:
        unconfirmed = not entry["confirmed"] and entry.get("submission_required", True)
        source_only = report.source_reconciliation_only
        incomplete = not source_only and (
            not entry[metric + "_complete"]
            if metric
            else any(
                not entry[key + "_complete"]
                and permits_metric(amount_scope[report.project_id], key)
                for key in KEYS
            )
        )
        matches = (
            source_only
            if category == "source"
            else unconfirmed
            if category == "unconfirmed"
            else incomplete
            if category == "incomplete"
            else unconfirmed or incomplete or source_only
        )
        if matches:
            selected.append((report, entry))
    selected.sort(key=lambda pair: (pair[0].project_id, pair[0].week_start))
    output_auth = output_authorization(actor)
    items = []
    error_cache = {}
    for report, entry in selected[offset : offset + limit]:
        project = by_id[report.project_id]
        can_output = output_project_allowed(actor, project, authorization=output_auth)
        item = explain_report(report, entry)
        if project.operating_former_reader:
            # 周级异常证据可能包含交接后的人员、日期和任务号。
            can_output = False
            item["reasons"] = [
                {
                    "code": "historical:manager_scope",
                    "message": "仅展示本人负责期间的小计，不展示整周来源。",
                    "count": 1,
                    "dates": [],
                    "source_ids": [],
                    "job_id": None,
                }
            ]
        item["amount_permissions"] = amount_scope[project.pk]
        item["affected_metrics"] = [
            key for key in item["affected_metrics"] if permits_metric(amount_scope[project.pk], key)
        ]
        item["reasons"] = [
            reason
            for reason in item["reasons"]
            if _reason_permitted(reason["code"], amount_scope[project.pk])
            and not (reason["code"] == "detail:unavailable" and not item["affected_metrics"])
        ]
        ids = {pk for reason in item["reasons"] for pk in reason["source_ids"][:20]}
        records = (
            {
                row.pk: row
                for row in ProjectOutputFact.objects.filter(
                    project=project,
                    pk__in=ids,
                    work_date__range=(report.week_start, item["week_end"]),
                )
            }
            if can_output
            else {}
        )
        job_ids = {reason["job_id"] for reason in item["reasons"] if reason["job_id"]}
        jobs = (
            {
                job.pk: job
                for job in ProjectOutputSyncJob.objects.filter(project=project, pk__in=job_ids)
            }
            if can_output
            else {}
        )
        for reason in item["reasons"]:
            source_ids = reason.pop("source_ids")
            reason["record_count"] = len(source_ids)
            reason["records"] = [
                {
                    "id": records[pk].pk,
                    "person_name": records[pk].person_name,
                    "employee_no": records[pk].employee_no,
                    "date": records[pk].work_date,
                    "external_category": str(source_field_value(records[pk], "外部人员类型") or ""),
                }
                for pk in source_ids[:20]
                if pk in records
            ]
            reason["records_note"] = (
                "无产出查看权限，仅显示原因概要"
                if source_ids and not can_output
                else "仅显示前20条，完整记录请查看周报来源核对"
                if len(source_ids) > 20
                else "部分来源记录已变化或移除，请查看历史同步任务"
                if len(reason["records"]) < len(source_ids)
                else ""
            )
            job = jobs.get(reason["job_id"])
            reason["job_status"] = job.status if job else None
            reason["can_view_job"] = job is not None
            if job and job.pk not in error_cache:
                error_cache[job.pk] = [
                    {"code": row["code"], "count": row["count"]}
                    for row in ProjectOutputError.objects.filter(job=job)
                    .values("code")
                    .annotate(count=Count("pk"))
                ]
            reason["job_errors"] = error_cache[job.pk] if job else []
        item.update(
            project_id=project.pk,
            project_code=project.project_code,
            project_name=project.project_name,
            can_create=not report.pk
            and report.week_start <= current_week()[0]
            and report.submission_required
            and can_edit(auth, project),
            can_view_output=can_output,
        )
        items.append(item)
    return {
        "amount_permissions": aggregate_amount_permissions(actor, projects, auth=auth),
        "period": asdict(period),
        "total": len(selected),
        "offset": offset,
        "limit": limit,
        "matching_project_count": len({row.project_id for row, _ in selected}),
        **confirmation_counts([entry for _, entry in pairs]),
        "items": items,
        "checked_at": timezone.now(),
    }
