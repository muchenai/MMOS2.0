"""Permission-scoped audit projections. Never return the raw event payload."""

import csv
from io import StringIO

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from ninja.errors import HttpError

from modules.iam import services as iam

from ..models import BusinessOperation
from .labels import (
    ACTION_LABELS,
    DRAFT_SAVE_ACTIONS,
    ROUTINE_SYSTEM_NOTIFICATION_ACTIONS,
    action_label_zh,
    format_object_label,
    object_type_label_zh,
)

SAFE_FIELDS = {
    "started_at",
    "first_result_at",
    "revision_id",
    "version",
    "status",
    "state",
    "kind",
    "round",
    "decision",
    "project_type",
    "price_changed",
}
TRIAL_FIELDS = {
    "result",
    "failure_category",
    "failure_reason_code",
    "responsibility_code",
    "failure_flow",
    "confirmation_round",
    "failure_revision",
}
PROJECT_FIELDS = {
    "project_name",
    "project_code",
    "project_tag",
    "customer_manager",
    "business_type",
    "confidentiality_level",
    "terminal",
    "risk_level",
    "purpose",
    "pm_id",
    "pa_ids",
    "qa_lead_ids",
    "deputy_pm_id",
    "mentor_pm_id",
    "started_on",
    "ended_on",
    "remarks",
    "key_progress",
    "management_document_url",
    "is_trial_required",
    "quotation_timing",
    "quoted_efficiency",
}
MODES = {
    "SELF",
    "PA_DELEGATED",
    "QA_DELEGATED",
    "PMO_INTERVENTION",
    "SHARED_POOL_CLAIM",
    "HR_FINANCE_OVERRIDE",
    "EXTERNAL_APPROVAL_SYNC",
    "SYSTEM_AUTOMATION",
}


def _scope(actor):
    if iam.business_permissions_enabled():
        audit = iam.audit_permission_scope(actor)
        business = iam.business_permission_scope(actor, "audit.view_businessoperation")
        if "none" in (audit, business):
            return "none"
        if audit == "all" or audit == business:
            return business
        return audit if business == "all" else "none"
    if actor.has_perm("audit.view_auditevent") and actor.has_perm("audit.view_businessoperation"):
        return "all" if actor.has_perm("audit.view_all_audit_events") else "self"
    return "none"


def _visible(actor, criteria):
    from modules.annotation import services as projects
    from modules.annotation.models import ProjectInitiationRequest

    rows = BusinessOperation.objects.all()
    source = criteria["source"]
    if source == "MESSAGE":
        if not criteria["batch_key"]:
            raise HttpError(422, "缺少通知批次")
        person = iam.active_person_id(actor)
        if not person:
            raise PermissionDenied
        return rows.filter(
            deliveries__recipient_id=person,
            deliveries__channel="IN_APP",
            deliveries__batch_key=criteria["batch_key"],
        )
    if source == "OBJECT":
        object_id, kind = criteria.get("object_id"), criteria.get("object_type")
        if not object_id or not kind:
            raise HttpError(422, "缺少业务对象")
        checks = {
            "requirement": projects.requirement_detail,
            "project_initiation_request": projects.application_detail,
            "project_quote": projects.quotation_detail,
            "acceptance_batch": projects.acceptance_detail,
            "attendance_month_change": projects.attendance_month_change_detail,
        }
        if kind == "project_trial":
            from modules.annotation.models import ProjectTrial

            project_id = (
                ProjectTrial.objects.filter(pk=object_id)
                .values_list("project_id", flat=True)
                .first()
            )
            if not project_id:
                raise PermissionDenied
            projects.trial_detail(actor, project_id)
        elif kind in checks:
            checks[kind](actor, object_id)
        elif kind == "personnel_schedule":
            person = iam.active_person_id(actor)
            if not person or not iam.project_has_permission(
                actor, "annotation.read_personnel_schedule"
            ):
                raise PermissionDenied
            rows = rows.filter(Q(actor=actor) | Q(on_behalf_of_person_id=person))
        else:
            raise PermissionDenied
        return rows.filter(object_type=kind, object_id=object_id)
    if source == "PROJECT":
        project_id = criteria.get("project_id")
        if not project_id:
            raise HttpError(422, "缺少项目编号")
        project = projects.project_for_actor(actor, project_id)
        if not iam.project_has_permission(
            actor,
            "annotation.view_project_history"
            if iam.business_permissions_enabled()
            else "annotation.view_project",
            owner_person_id=project.pm_id,
        ):
            raise PermissionDenied
        applications = ProjectInitiationRequest.objects.filter(project_id=project_id).values("pk")
        return rows.filter(
            Q(project_id=project_id)
            | Q(application_id__in=applications)
            | Q(object_type="project", object_id=project_id)
            | Q(object_type="project_initiation_request", object_id__in=applications)
        ).exclude(domain__in=["HR", "FINANCE"])
    scope = _scope(actor)
    if scope == "none":
        raise PermissionDenied
    if scope == "self":
        rows = rows.filter(actor=actor)
    elif scope == "all_except_self":
        rows = rows.exclude(actor=actor)
    if source == "CLI":
        rows = rows.filter(client_source="cli")
    return rows


def _filtered(rows, criteria):
    if criteria.get("project_id") and criteria["source"] != "PROJECT":
        rows = rows.filter(project_id=criteria["project_id"])
    modes = set(filter(None, criteria["acting_mode"].split(",")))
    if modes - MODES:
        raise HttpError(422, "未知操作身份")
    if modes:
        rows = rows.filter(acting_mode__in=modes)
    if criteria["delegated_only"]:
        rows = rows.filter(acting_mode__in=("PA_DELEGATED", "QA_DELEGATED", "PMO_INTERVENTION"))
    if (
        criteria.get("exclude_routine_notifications")
        and "SYSTEM_AUTOMATION" not in modes
        and criteria.get("channel") != "SYSTEM_JOB"
    ):
        rows = rows.exclude(
            Q(action__in=ROUTINE_SYSTEM_NOTIFICATION_ACTIONS)
            & (Q(acting_mode="SYSTEM_AUTOMATION") | Q(actor__isnull=True))
        )
    if criteria.get("exclude_drafts"):
        rows = rows.exclude(action__in=DRAFT_SAVE_ACTIONS)
    filters = {
        "actor": "actor_name_snapshot__icontains",
        "owner": "on_behalf_of_name_snapshot__icontains",
        "channel": "channel",
        "object_type": "object_type",
        "object_id": "object_id",
        "application_id": "application_id",
        "domain": "domain",
        "request_id": "request_id",
        "event_id": "event_id",
        "execution_id": "execution_id",
        "grant_id": "grant_id",
        "command_id": "command_id__icontains",
        "date_from": "created_at__date__gte",
        "date_to": "created_at__date__lte",
    }
    return rows.filter(
        **{field: criteria[key] for key, field in filters.items() if criteria.get(key)}
    ).order_by("-created_at", "-pk")


def _project_access(actor, events):
    from modules.annotation import services as projects

    ids = {row.project_id for row in events if row.project_id}
    if not ids:
        return set()
    try:
        projects_visible = projects.visible_projects(actor).filter(pk__in=ids)
    except PermissionDenied:
        return set()
    return set(projects_visible.values_list("pk", flat=True))


def _diff(payload, fields):
    result = {
        key: value
        for key, value in payload.items()
        if key in fields and isinstance(value, (str, bool, int, float, list, type(None)))
    }
    approved = payload.get("project_fields")
    if isinstance(approved, dict):
        result.update(
            {
                key: value
                for key, value in approved.items()
                if key in fields and isinstance(value, (str, bool, int, float, list, type(None)))
            }
        )
    return {
        key: value
        for key, value in result.items()
        if not isinstance(value, list) or all(type(v) is int for v in value)
    }


def _resolve_object_labels(rows, source):
    if source != "OBJECT" or not rows:
        return {}
    from modules.annotation import models as annotation

    by_type = {}
    for row in rows:
        by_type.setdefault(row.object_type, set()).add(row.object_id)
    resolved = {}
    if ids := by_type.get("requirement"):
        for req in annotation.ProjectRequirement.objects.filter(pk__in=ids).only(
            "id", "requirement_code", "name"
        ):
            code = (req.requirement_code or "").strip()
            name = (req.name or "").strip()
            resolved[("requirement", req.pk)] = (
                f"{code} · {name}" if code and name else (name or code)
            )
    if ids := by_type.get("project_initiation_request"):
        for app in annotation.ProjectInitiationRequest.objects.filter(pk__in=ids).only(
            "id", "snapshot"
        ):
            name = str((app.snapshot or {}).get("project_name") or "").strip()
            if name:
                resolved[("project_initiation_request", app.pk)] = f"立项申请 · {name}"
    if ids := by_type.get("project_quote"):
        for quote in (
            annotation.ProjectQuote.objects.filter(pk__in=ids)
            .select_related("project")
            .only("id", "version", "project__project_name")
        ):
            project_name = quote.project.project_name if quote.project_id else ""
            ver = f"v{quote.version}" if quote.version else ""
            resolved[("project_quote", quote.pk)] = " · ".join(
                part for part in (project_name, f"报价 {ver}".strip()) if part
            )
    if ids := by_type.get("project_trial"):
        for trial in (
            annotation.ProjectTrial.objects.filter(pk__in=ids)
            .select_related("project")
            .only("id", "project__project_name")
        ):
            if trial.project_id and trial.project.project_name:
                resolved[("project_trial", trial.pk)] = f"试标 · {trial.project.project_name}"
    if ids := by_type.get("acceptance_batch"):
        for batch in (
            annotation.AcceptanceBatch.objects.filter(pk__in=ids)
            .select_related("project")
            .only("id", "project__project_name")
        ):
            if batch.project_id and batch.project.project_name:
                resolved[("acceptance_batch", batch.pk)] = f"验收 · {batch.project.project_name}"
    if ids := by_type.get("personnel_schedule"):
        kind_labels = {
            "TRANSFER": "长期使用",
            "SECONDMENT": "短期使用",
            "LEAVE": "实习调休",
            "EXTRACT": "调休提取",
            "RELEASE": "预计释放",
            "WORK": "在项安排",
        }
        for plan in (
            annotation.PersonnelArrangement.objects.filter(pk__in=ids)
            .select_related("person", "project")
            .only("id", "kind", "person__name", "project__project_name")
        ):
            parts = [
                kind_labels.get(plan.kind, "人员调配"),
                plan.person.name if plan.person_id else "",
                plan.project.project_name if plan.project_id else "",
            ]
            label_text = " · ".join(part for part in parts if part)
            if label_text:
                resolved[("personnel_schedule", plan.pk)] = label_text
    return resolved


def _items(actor, rows, source):
    from modules.annotation import services as projects
    from modules.assistant.models import CommandPlan

    visible = _project_access(actor, rows)
    trial_projects = projects.trial_readable_project_ids(actor, visible)
    resolved_labels = _resolve_object_labels(rows, source)
    confirmations = {
        r["consumed_by_execution_id"]: r
        for r in CommandPlan.objects.filter(
            consumed_by_execution_id__in=[row.execution_id for row in rows if row.execution_id]
        ).values("consumed_by_execution_id", "confirmed_by_id", "confirmed_at")
    }
    for row in rows:
        fields = SAFE_FIELDS
        granted = row.project_id in visible
        if row.project_id in trial_projects or (
            source == "OBJECT" and row.object_type == "project_trial"
        ):
            fields = fields | TRIAL_FIELDS
        if (
            granted
            and row.domain == "PROJECT"
            and row.object_type in {"project", "project_initiation_request"}
        ):
            fields = fields | PROJECT_FIELDS
        before, after = _diff(row.before, fields), _diff(row.after, fields)
        if source == "MESSAGE" and not granted:
            before, after = {}, {}
        changes = [
            {"field": key, "before": before.get(key), "after": after.get(key)}
            for key in sorted(before.keys() | after.keys())
            if before.get(key) != after.get(key)
        ]
        receipts = [
            {
                "channel": r.channel,
                "status": r.status,
                "attempts": r.attempts,
                "sent_at": r.sent_at,
                "read_at": r.read_at,
                "error_code": r.error_code,
                "receipt": r.receipt if source in {"AUDIT", "CLI"} else "",
            }
            for r in row.deliveries.all()
            if source != "MESSAGE" or r.recipient_id == iam.active_person_id(actor)
        ]
        confirmation = confirmations.get(row.execution_id)
        action_display = (
            ACTION_LABELS[row.action]
            if row.action in ACTION_LABELS
            and (
                not row.action_label_zh
                or row.action_label_zh == row.action
                or "." in row.action_label_zh
                or row.action_label_zh == "办理人员调配"
            )
            else row.action_label_zh
            if row.action_label_zh
            and row.action_label_zh != row.action
            and "." not in row.action_label_zh
            else action_label_zh(row.action)
        )
        label_display = format_object_label(
            row.object_type,
            row.object_id,
            row.object_label_snapshot,
            granted=granted or (row.project_id is None and source != "MESSAGE"),
            resolved_label=resolved_labels.get((row.object_type, row.object_id), ""),
        )
        yield {
            "id": row.pk,
            "event_id": row.event_id,
            "actor_name": row.actor_name_snapshot or "历史未记录",
            "owner_name": row.on_behalf_of_name_snapshot,
            "acting_mode": row.acting_mode,
            "channel": row.channel,
            "domain": row.domain,
            "project_id": row.project_id if granted else None,
            "object_type": row.object_type,
            "object_id": row.object_id,
            "label": label_display,
            "action": action_display,
            "action_code": row.action,
            "application_id": row.application_id,
            "round": row.round,
            "request_id": row.request_id,
            "command_id": row.command_id,
            "execution_id": row.execution_id,
            "grant_id": row.grant_id,
            "job_name": row.job_name,
            "job_id": row.job_id,
            "confirmed_at": confirmation["confirmed_at"] if confirmation else None,
            "basis": row.delegation_basis if granted or row.actor_id == actor.pk else {},
            "changes": changes,
            "deliveries": receipts,
            "created_at": row.created_at,
        }


@iam.authorization_read_scope
def operation_page(actor, criteria, *, export=False):
    from ..services import record_business_operation

    actor = iam.active_user(actor, exclude_authorities=False)
    if actor is None:
        raise PermissionDenied
    if (
        criteria["date_from"]
        and criteria["date_to"]
        and criteria["date_from"] > criteria["date_to"]
    ):
        raise HttpError(422, "开始日期不能晚于结束日期")
    source = criteria["source"]
    rows = _filtered(_visible(actor, criteria), criteria).prefetch_related("deliveries")
    total = rows.count()
    offset = (criteria["page"] - 1) * 20
    can_export = source in {"AUDIT", "CLI"} and (
        iam.business_has_permission(actor, "audit.export_businessoperation")
        if iam.business_permissions_enabled()
        else actor.has_perm("audit.export_businessoperation")
    )
    if not export:
        return {
            "total": total,
            "items": list(_items(actor, list(rows[offset : offset + 20]), source)),
            "can_export": can_export,
        }
    if not can_export:
        raise PermissionDenied
    if total > 10000:
        raise HttpError(422, "请缩小导出范围至一万条以内")
    data = StringIO()
    writer = csv.writer(data)
    writer.writerow(
        [
            "操作时间",
            "业务域",
            "操作人",
            "归属人",
            "身份",
            "渠道",
            "动作",
            "类型",
            "对象编号",
            "请求号",
            "事件号",
        ]
    )
    for event in rows.iterator(chunk_size=500):
        values = [
            event.created_at.isoformat(),
            event.domain,
            event.actor_name_snapshot,
            event.on_behalf_of_name_snapshot,
            event.acting_mode,
            event.channel,
            event.action_label_zh
            if event.action_label_zh
            and event.action_label_zh != event.action
            and "." not in event.action_label_zh
            else action_label_zh(event.action),
            object_type_label_zh(event.object_type),
            event.object_id,
            event.request_id,
            event.event_id,
        ]
        writer.writerow(
            [
                "'" + value
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                else value
                for value in values
            ]
        )
    record_business_operation(
        actor=actor,
        action="audit.exported",
        object_type="business_audit",
        object_id=actor.pk,
        after={"count": total, "source": source},
    )
    return data.getvalue()
