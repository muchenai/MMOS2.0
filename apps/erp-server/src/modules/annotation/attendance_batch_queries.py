"""Owner-only batch projections; wage data is authorized separately for every project."""

from collections import defaultdict

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404

from .attendance_access import SUBMIT, VIEW, allowed, attendance_self_filter, authorization
from .attendance_queries import pagination
from .models import AttendanceBatch, Project
from .project_roles import operator_filter


def batch_authorization(actor):
    auth = authorization(actor)
    if all(auth[1].get(code, "none") == "none" for code in (SUBMIT, VIEW)):
        raise PermissionDenied
    return auth


def accessible_projects(auth, *, submit=False):
    own = operator_filter(auth[2])
    visible = Q(pk__in=[])
    for code in (SUBMIT,) if submit else (SUBMIT, VIEW):
        scope = auth[1].get(code, "none")
        if scope == "all":
            visible = Q()
            break
        if scope == "self":
            visible |= attendance_self_filter(auth[1], auth[2], code)
        elif scope == "all_except_self":
            visible |= ~own
    return Project.objects.filter(visible).prefetch_related("role_assignments")


def owned_batch(actor, batch_id, *, lock=False):
    auth = batch_authorization(actor)
    query = AttendanceBatch.objects.select_for_update() if lock else AttendanceBatch.objects
    return get_object_or_404(query, pk=batch_id, actor=auth[0]), auth


def _row_projection(row, projects, auth):
    project = projects.get(row.project_id)
    can_read = bool(project and allowed(project, auth[1], auth[2], VIEW))
    can_submit = bool(project and allowed(project, auth[1], auth[2], SUBMIT))
    available = can_read or can_submit
    raw = row.raw_values
    return dict(
        source_row=row.source_row,
        project_id=project.pk if available else None,
        project_code=str(raw.get("project_code") or ""),
        source_project_name=str(raw.get("project_name") or ""),
        employee_no=str(raw.get("employee_no") or ""),
        source_name=str(raw.get("name") or ""),
        name=row.candidate.get("name", "") if can_read and row.candidate.get("person_key") else "",
        role=row.candidate.get("role", "") if available else "",
        available_roles=row.available_roles if can_submit else [],
        errors=row.errors if available or row.project_id is None else ["project_unavailable"],
        values=row.candidate.get("values", {}) if can_read else None,
        raw_values=raw if can_read else None,
        can_read=can_read,
    )


def batch_result(batch, auth):
    rows = list(batch.rows.order_by("source_row"))
    projects = {
        p.pk: p
        for p in accessible_projects(auth).filter(
            pk__in={r.project_id for r in rows if r.project_id}
        )
    }
    groups = defaultdict(list)
    for row in rows:
        groups[(row.project_id, str(row.raw_values.get("project_code") or ""))].append(row)
    summaries = []
    identified_people = set()
    for (project_id, source_code), grouped in groups.items():
        project = projects.get(project_id)
        names = sorted({str(r.raw_values.get("project_name") or "") for r in grouped})
        valid = sum(not _row_projection(r, projects, auth)["errors"] for r in grouped)
        people = {
            r.candidate.get("person_key")
            for r in grouped
            if project and r.candidate.get("person_key")
        }
        identified_people.update(people)
        summaries.append(
            dict(
                project_id=project.pk if project else None,
                project_code=source_code,
                project_name=project.project_name if project else "",
                source_project_names=names,
                row_count=len(grouped),
                person_count=len(people),
                valid_count=valid,
                error_count=len(grouped) - valid,
                name_mismatch=bool(project and names != [project.project_name]),
                can_read=bool(project and allowed(project, auth[1], auth[2], VIEW)),
                can_submit=bool(project and allowed(project, auth[1], auth[2], SUBMIT)),
            )
        )
    children = [
        dict(
            id=s.pk,
            project_id=s.project_id,
            read_status=s.read_status,
            approval_status=s.approval_status,
            late=s.late,
            can_view_submission=allowed(projects[s.project_id], auth[1], auth[2], VIEW),
        )
        for s in batch.submissions.filter(project_id__in=projects).order_by("project_id")
    ]
    status = batch.read_status
    if batch.confirmed_at:
        states = {child["approval_status"] for child in children}
        status = (
            "RESTRICTED"
            if batch.submissions.exclude(project_id__in=projects).exists()
            else "PENDING_REVIEW"
            if "PENDING_REVIEW" in states
            else "PARTIALLY_REJECTED"
            if "REJECTED" in states and len(states) > 1
            else "REJECTED"
            if states == {"REJECTED"}
            else "COMPLETED"
        )
    source = batch.source_snapshot
    locator = source.get("locator", {})
    return dict(
        id=batch.pk,
        month=batch.month.strftime("%Y-%m"),
        created_at=batch.created_at,
        confirmed_at=batch.confirmed_at,
        version=batch.version,
        read_status=batch.read_status,
        status=status,
        error_code=batch.error_code,
        valid_count=sum(p["valid_count"] for p in summaries),
        error_count=sum(p["error_count"] for p in summaries),
        row_count=len(rows),
        person_count=len(identified_people),
        missing_columns=batch.missing_columns,
        source=dict(
            url=source.get("url", ""),
            document_id=locator.get("document_id", ""),
            sheet_id=locator.get("table_id", ""),
            revision=source.get("revision", ""),
            content_digest=source.get("content_digest", ""),
            read_at=source.get("read_at"),
        ),
        projects=summaries,
        submissions=children,
        can_confirm=bool(
            not batch.confirmed_at
            and batch.read_status == "SUCCEEDED"
            and any(p["valid_count"] for p in summaries)
            and all(p["can_submit"] for p in summaries if p["valid_count"])
        ),
    )


def attendance_batch_detail(actor, batch_id):
    batch, auth = owned_batch(actor, batch_id)
    return batch_result(batch, auth)


def list_attendance_batches(actor, query):
    auth = batch_authorization(actor)
    offset, limit = pagination(query)
    batches = AttendanceBatch.objects.filter(actor=auth[0]).order_by("-created_at", "-pk")
    return dict(
        count=batches.count(),
        items=[batch_result(b, auth) for b in batches[offset : offset + limit]],
    )


def attendance_batch_rows(actor, batch_id, query):
    batch, auth = owned_batch(actor, batch_id)
    offset, limit = pagination(query)
    rows = batch.rows.order_by("source_row")
    if query.get("project_id"):
        rows = rows.filter(project_id=query["project_id"])
    projects = {
        p.pk: p
        for p in accessible_projects(auth).filter(
            pk__in=rows.exclude(project_id=None).values("project_id")
        )
    }
    if query.get("errors_only"):
        rows = rows.filter(
            ~Q(errors=[]) | (~Q(project_id__in=projects) & Q(project_id__isnull=False))
        )
    count = rows.count()
    items = [_row_projection(r, projects, auth) for r in rows[offset : offset + limit]]
    return dict(count=count, items=items)
