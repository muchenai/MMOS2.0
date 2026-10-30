"""Domain-owned work is completed by saved business evidence, never by viewing."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from modules.iam.services import active_person_id

from ..models.project_flow import ProjectStartupLink, ProjectWorkItem
from .access import visible_projects
from .settlement_access import operation_rows


def reconcile_startup_work_items(*, apply=False):
    """Explicit maintenance only: never change project state or submit links."""
    from modules.organization.services import lock_structure_mutation

    from ..models import Project

    report = {"projects": 0, "missing": 0, "applied": apply}
    with transaction.atomic():
        if apply:
            lock_structure_mutation()
        projects = Project.objects.filter(
            is_legacy=False, flow_revision=7, status="WAITING_START", pm_id__isnull=False
        )
        if apply:
            projects = projects.select_for_update()
        for project in projects:
            report["projects"] += 1
            report["missing"] += sum(
                not ProjectWorkItem.objects.filter(
                    source_key=f"startup:{project.pk}:{kind}"
                ).exists()
                for kind in ("MANAGEMENT", "OUTPUT")
            )
            if apply:
                ensure_startup_work_items(project)
    return report


def ensure_startup_work_items(project):
    from .output_binding import effective_output, output_work_evidence

    for kind, label in [("MANAGEMENT", "项目管理表"), ("OUTPUT", "产出表")]:
        link = ProjectStartupLink.objects.filter(project=project, kind=kind).first()
        config = effective_output(project) if kind == "OUTPUT" else None
        complete = bool(config) if kind == "OUTPUT" else bool(link)
        item, _ = ProjectWorkItem.objects.get_or_create(
            source_key=f"startup:{project.pk}:{kind}",
            defaults={
                "project": project,
                "kind": f"STARTUP_{kind}",
                "assignee_id": project.pm_id,
                "title": "配置产出表" if kind == "OUTPUT" else f"提交{label}链接",
            },
        )
        if complete:
            if item.status != "DONE" or item.completed_at is None:
                item.completed_at = timezone.now()
            item.status = "DONE"
            item.evidence = output_work_evidence(config) if config else {"link_id": link.pk}
            item.save(update_fields=["status", "completed_at", "evidence"])
        elif kind == "OUTPUT" and project.status == "WAITING_START" and item.status == "DONE":
            item.status = "OPEN"
            item.completed_at = None
            item.evidence = {}
            item.assignee_id = project.pm_id
            item.save(update_fields=["status", "completed_at", "evidence", "assignee"])
        elif item.status == "OPEN" and item.assignee_id != project.pm_id:
            item.assignee_id = project.pm_id
            item.save(update_fields=["assignee"])


def pending_startup_rows(actor):
    """Personal actionable work; supervisor visibility never implies ownership."""
    from .output_sources import output_allowed
    from .project_startup import _can_submit

    person_id = active_person_id(actor)
    if not person_id or not actor.is_active:
        return ProjectWorkItem.objects.none()
    try:
        projects = visible_projects(actor)
    except PermissionDenied:
        return ProjectWorkItem.objects.none()
    rows = ProjectWorkItem.objects.filter(
        project__in=projects,
        project__pm_id=person_id,
        project__flow_revision=7,
        project__status="WAITING_START",
        audience="PM",
        kind__in=["STARTUP_MANAGEMENT", "STARTUP_OUTPUT"],
    )
    first = rows.select_related("project").first()
    if first is None:
        return rows.none()
    # Each field uses the same authority as its own editor; neither grants the other.
    permitted = Q(pk__in=[])
    if _can_submit(actor, first.project):
        permitted |= Q(kind="STARTUP_MANAGEMENT")
    if output_allowed(actor, first.project, write=True):
        permitted |= Q(kind="STARTUP_OUTPUT")
    rows = rows.filter(permitted)
    rows = rows.filter(Q(status="OPEN") | Q(kind="STARTUP_OUTPUT"))
    # Canonical validated binding wins even if asynchronous reconciliation lags.
    from .output_binding import validated_output_configurations

    for kind in ("MANAGEMENT", "OUTPUT"):
        rows = rows.exclude(
            kind=f"STARTUP_{kind}",
            project_id__in=validated_output_configurations().values("project_id")
            if kind == "OUTPUT"
            else ProjectStartupLink.objects.filter(kind=kind).values("project_id"),
        )
    return rows


def pending_startup_count(actor):
    return pending_startup_rows(actor).count()


def project_work_items(
    actor, *, offset=0, limit=20, pending_startup=False, category="ALL", search=""
):
    if pending_startup:
        return _work_page(pending_startup_rows(actor), offset=offset, limit=limit, pending=True)
    projects = visible_projects(actor)
    person_id = active_person_id(actor)
    allowed = Q(pk__in=[])
    if person_id:
        allowed |= Q(audience="PM", project__pm_id=person_id)
    try:
        managed = operation_rows(actor, projects, "annotation.view_project_notifications", "pm_id")
        allowed |= Q(project__in=managed, audience__in=["PM", "PMO"])
    except PermissionDenied:
        pass
    from ..models import AcceptanceGroupHandoff
    from .acceptance_groups import scoped_group_rows

    # Finance-only to-dos never leak into the PM/PMO projection below.
    group_kinds = [
        "ACCEPTANCE_GROUP_FINANCE",
        "ACCEPTANCE_GROUP_EXCEPTION",
        "ACCEPTANCE_BILLING_FINANCE",
    ]
    allowed = allowed & ~Q(kind__in=group_kinds)
    try:
        finance_groups = scoped_group_rows(actor, finance=True)
        allowed |= Q(
            pk__in=AcceptanceGroupHandoff.objects.filter(group__in=finance_groups).values(
                "finance_work_item_id"
            ),
            audience="FINANCE",
        )
    except PermissionDenied:
        pass
    try:
        from .billing_finance_scope import single_billing_work_rows

        allowed |= Q(pk__in=single_billing_work_rows(actor), audience="FINANCE")
    except PermissionDenied:
        pass
    try:
        retry_groups = scoped_group_rows(actor, operation="annotation.retry_acceptance_billing")
        allowed |= Q(
            pk__in=AcceptanceGroupHandoff.objects.filter(group__in=retry_groups).values(
                "exception_work_item_id"
            ),
            audience="PMO",
        )
    except PermissionDenied:
        pass
    rows = (
        ProjectWorkItem.objects.filter(project__in=projects)
        .filter(allowed)
        .exclude(kind="PROJECT_SIGNING")
        .select_related("project")
        .annotate(
            handoff_error=Subquery(
                AcceptanceGroupHandoff.objects.filter(exception_work_item_id=OuterRef("pk")).values(
                    "error_code"
                )[:1]
            )
        )
    )
    operating_kinds = {"OPERATING_RECONCILE", "OPERATING_STAFFING"}
    if rows.filter(kind__in=operating_kinds).exists():
        from .operations.work_items import operating_issue_projects

        rows = rows.filter(
            ~Q(kind__in=operating_kinds) | Q(project__in=operating_issue_projects(actor))
        )
    # Classify before pagination; a busy project queue must not hide finance work.
    if category == "PROJECT":
        rows = rows.exclude(kind__in=INVOICE_WORK_KINDS)
    elif category == "INVOICE_PENDING":
        rows = rows.filter(kind__in=INVOICE_WORK_KINDS, audience="FINANCE", status="OPEN")
    if search.strip():
        rows = _search_work(rows, search.strip())
    return _work_page(rows, offset=offset, limit=limit)


def _search_work(rows, term):
    from django.db.models import CharField, Value
    from django.db.models.functions import Cast, Concat

    from ..models import AcceptanceBillingRequest, AcceptanceGroupHandoff

    # Match canonical request snapshots, including every project of a merged group.
    # Historical work-item JSON can be stale or empty; reading must not rewrite it.
    requests = AcceptanceBillingRequest.objects.filter(
        Q(project_code__icontains=term)
        | Q(project_name__icontains=term)
        | Q(customer_name__icontains=term)
        | Q(acceptance_no__icontains=term)
    )
    group_ids = AcceptanceGroupHandoff.objects.filter(
        group__members__batch_id__in=requests.values("batch_id")
    ).values("finance_work_item_id")
    single_keys = requests.annotate(
        work_key=Concat(Value("billing-request:"), Cast("pk", CharField()), Value(":finance"))
    ).values("work_key")
    return rows.filter(
        Q(project__project_code__icontains=term)
        | Q(project__project_name__icontains=term)
        | Q(pk__in=group_ids)
        | Q(source_key__in=single_keys)
    )


def _work_page(rows, *, offset, limit, pending=False):
    from .invoice_todo_projection import invoice_todo_evidence

    rows = rows.select_related("project").order_by("-status", "-id")
    count = rows.count()
    page = list(rows[offset : offset + limit])
    evidence = invoice_todo_evidence(page)
    return {
        "count": count,
        "items": [
            _work_item_out(row, pending=pending, evidence=evidence.get(row.pk)) for row in page
        ],
    }


INVOICE_WORK_KINDS = {"ACCEPTANCE_GROUP_FINANCE", "ACCEPTANCE_BILLING_FINANCE"}


def _work_item_out(row, *, pending=False, evidence=None):
    """Preserve both finance evidence and the team's startup/operations links."""
    evidence = (row.evidence or {}) if evidence is None else evidence
    output = {
        "id": row.pk,
        "project_id": row.project_id,
        "project_name": row.project.project_name,
        "project_code": row.project.project_code,
        "kind": row.kind,
        "title": row.title,
        "status": "OPEN" if pending else row.status,
        "created_at": row.created_at,
        "completed_at": None if pending else row.completed_at,
        "audience": row.audience,
        "target_url": _target_url(row, evidence=evidence),
        "error_code": (getattr(row, "handoff_error", "") or "")
        if row.kind == "ACCEPTANCE_GROUP_EXCEPTION"
        else "",
    }
    if row.kind in INVOICE_WORK_KINDS:
        output["acceptance_task"] = True
        output["customer_id"] = evidence.get("customer_id")
        output["total_amount"] = evidence.get("total_amount")
        output["current_target_total_amount"] = evidence.get("current_target_total_amount")
        output["member_count"] = evidence.get("member_count", 0)
        output["members"] = evidence.get("members", [])
    else:
        output["acceptance_task"] = False
    return output


def _target_url(row, *, evidence=None):
    evidence = (row.evidence or {}) if evidence is None else evidence
    if row.kind in {"OPERATING_RECONCILE", "OPERATING_STAFFING"}:
        from .operations.work_items import issue_result

        return issue_result(row)["target_url"]
    if row.kind == "ACCEPTANCE_GROUP_FINANCE":
        return f"/finance-groups/{evidence['approval_group_id']}"
    if row.kind == "ACCEPTANCE_GROUP_EXCEPTION":
        return f"/acceptance-groups/{row.evidence['approval_group_id']}"
    if row.kind == "ACCEPTANCE_BILLING_FINANCE":
        members = evidence.get("members", [])
        request_id = members[0].get("billing_request_id") if members else None
        return f"/invoices?billing_request_id={request_id}" if request_id else "/invoices"
    if row.kind == "TRIAL_REVIEW":
        return f"/trials/{row.project_id}"
    if row.kind in {"STARTUP_MANAGEMENT", "STARTUP_OUTPUT"}:
        return f"/projects/{row.project_id}/startup/{row.kind.removeprefix('STARTUP_')}"
    return f"/projects/{row.project_id}"
