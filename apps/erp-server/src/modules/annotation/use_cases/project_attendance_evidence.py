"""Read-only evidence linking project workflows to PM-month attendance."""

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Q

from ..attendance_access import REVIEW, VIEW
from ..attendance_month_access import (
    VIEW_SUMMARY,
    authorized_targets,
    month_authorization,
    target_filter,
)
from ..attendance_month_queries import visible_effectives
from ..models import AttendanceMonth, AttendanceMonthChange, AttendanceMonthRow, Project
from ..project_roles import operator_filter


def attendance_sheet_reused(change):
    """A later ONLINE submission may repurpose a live sheet, even across PM months."""
    if change.kind != "ONLINE":
        return False
    same = Q(pk__in=[])
    if change.source_snapshot.get("url"):
        same |= Q(source_snapshot__url=OuterRef("source_snapshot__url"))
    locator = change.source_snapshot.get("locator")
    if (
        isinstance(locator, dict)
        and locator.get("kind") == "SHEETS"
        and locator.get("document_id")
        and locator.get("table_id")
    ):
        same |= Q(
            source_snapshot__locator__kind="SHEETS",
            source_snapshot__locator__document_id=OuterRef("source_snapshot__locator__document_id"),
            source_snapshot__locator__table_id=OuterRef("source_snapshot__locator__table_id"),
        )
    newer = AttendanceMonthChange.objects.filter(
        Q(submitted_at__gt=OuterRef("submitted_at"))
        | Q(submitted_at=OuterRef("submitted_at"), pk__gt=OuterRef("pk")),
        same,
        kind="ONLINE",
    )
    # Compare stored identifiers inside the DB; no row contents, URLs or locator tokens
    # are fetched for other submissions or included as query parameters.
    return AttendanceMonthChange.objects.filter(Exists(newer), pk=change.pk).exists()


def latest_project_attendance_url(actor, project_id):
    from .attendance_month_changes import _review_allowed

    # An online sheet is associated by an actual source row, not ownership of the PM month.
    # REMOVE rows are generated at confirmation for people absent from the source.
    source_row = AttendanceMonthRow.objects.filter(
        change_id=OuterRef("pk"), project_id=project_id, department__isnull=True, action="UPSERT"
    )
    change = (
        AttendanceMonthChange.objects.filter(Exists(source_row), kind="ONLINE")
        .select_related("month")
        .only("actor_id", "kind", "source_snapshot", "month__owner_pm_id", "month__month")
        .order_by("-submitted_at", "-pk")
        .first()
    )
    if not change or not (url := change.source_snapshot.get("url")):
        return ""
    try:
        fresh, scopes, person = month_authorization(actor)
    except PermissionDenied:
        return ""
    can_review = change.actor_id != fresh.pk and _review_allowed(fresh, change)
    if change.actor_id != fresh.pk and not can_review:
        return ""
    # The detail grants source access only to the submitter or an authorized reviewer.
    # A raw sheet cannot redact an unreadable row (even an invalid/unresolved row).
    review_scope = scopes.get(REVIEW) if can_review else None
    if review_scope != "all":
        try:
            _, _, readable_targets = authorized_targets(
                fresh, change.month.owner_pm_id, change.month.month
            )
        except PermissionDenied:
            readable_targets = {}
        readable = target_filter(readable_targets)
        if review_scope in {"self", "all_except_self"}:
            own_projects = Project.objects.filter(operator_filter(person)).values("pk")
            own = Q(project_id__in=own_projects)
            readable |= (
                own
                if review_scope == "self"
                else Q(department__isnull=False) | (Q(project__isnull=False) & ~own)
            )
        if change.rows.exclude(readable).exists():
            return ""
    # Fail closed, without walking or serializing prior changes' details.
    return "" if attendance_sheet_reused(change) else url


def rest_attendance_evidence(actor, project_id, person_id, month):
    """返回调配项目内可见的提报及有效行编号，并指明是否仍须人工复核。"""
    submitted = AttendanceMonthRow.objects.filter(
        project_id=project_id,
        department__isnull=True,
        person_id=person_id,
        change__month__month=month,
        action="UPSERT",
    ).filter(
        Q(
            change__kind="ONLINE",
            change__status__in=("PREVIEW", "PENDING_REVIEW", "APPLIED", "REJECTED"),
            # The worker writes an ISO datetime after a complete source read. A missing
            # key, JSON null or arbitrary non-date value is not evidence of a read.
            change__source_snapshot__read_at__regex=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:",
        )
        | Q(
            change__kind__in=("ROSTER", "ROW_EDIT"),
            change__status__in=("PENDING_REVIEW", "APPLIED", "REJECTED"),
            change__confirmed_at__isnull=False,
        )
        | Q(change__kind="MIGRATION", change__status="APPLIED")
    )
    _, scopes, _ = month_authorization(actor)
    full_read = scopes.get(VIEW) == "all" and scopes.get(VIEW_SUMMARY) == "all"
    if not full_read:
        months = AttendanceMonth.objects.filter(pk__in=submitted.values("change__month_id"))
        visible_months = [
            pk
            for pk, owner_id in months.values_list("pk", "owner_pm_id")
            if ("PROJECT", project_id) in authorized_targets(actor, owner_id, month)[2]
        ]
        submitted = submitted.filter(change__month_id__in=visible_months)
    effective = visible_effectives(actor, month).filter(project_id=project_id, person_id=person_id)
    submitted_ids = list(submitted.order_by("pk").values_list("pk", flat=True))
    effective_ids = list(effective.order_by("row_id").values_list("row_id", flat=True))
    return {
        "submitted_row_ids": submitted_ids,
        "effective_row_ids": effective_ids,
        # 只有全量读者才能凭空结果排除该月份需要对账的出勤。
        "review_required": not full_read or bool(submitted_ids or effective_ids),
    }
