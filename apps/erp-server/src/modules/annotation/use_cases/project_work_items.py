"""Domain-owned work is completed by saved business evidence, never by viewing."""

from contextlib import suppress

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone

from modules.iam.services import active_person_id

from ..models.project_flow import ProjectStartupLink, ProjectWorkItem
from .access import visible_projects
from .settlement_access import operation_rows

MANAGEMENT_PENDING_STATES = {"OPERATING", "PAUSED", "STAGE_DELIVERED"}
_validate_management_url = URLValidator(schemes=["http", "https"])


def valid_management_url(url):
    if not url:
        return False
    try:
        _validate_management_url(url)
    except ValidationError:
        return False
    return True


def management_document(project, link):
    # Imported projects may already have a valid link without a submission record.
    if valid_management_url(project.management_document_url):
        return project.management_document_url
    if link and valid_management_url(link.url):
        return link.url
    return ""


def sync_management_work(project):
    """The caller holds the project lock. Never create a synthetic completion."""
    if project.flow_revision != 7:
        return
    key = f"startup:{project.pk}:MANAGEMENT"
    link = ProjectStartupLink.objects.filter(project=project, kind="MANAGEMENT").first()
    url = management_document(project, link)
    if url:
        evidence = {"link_id": link.pk} if link and link.url == url else {"source": "project"}
        ProjectWorkItem.objects.filter(source_key=key, status="OPEN").update(
            status="DONE", completed_at=timezone.now(), evidence=evidence
        )
    elif project.status in MANAGEMENT_PENDING_STATES and project.pm_id:
        title = "补齐项目管理表"
        item, created = ProjectWorkItem.objects.get_or_create(
            source_key=key,
            defaults={
                "project": project,
                "kind": "STARTUP_MANAGEMENT",
                "assignee_id": project.pm_id,
                "title": title,
            },
        )
        if (
            not created
            and item.status == "OPEN"
            and (item.assignee_id != project.pm_id or item.title != title)
        ):
            item.assignee_id = project.pm_id
            item.title = title
            item.save(update_fields=["assignee", "title"])


def reconcile_startup_work_items(*, apply=False):
    """Explicit maintenance only: never change project state or submit links."""
    from modules.organization.services import lock_structure_mutation

    from ..models import Project

    report = {
        "projects": 0,
        "missing": 0,
        "applied": apply,
        "waiting_open": 0,
        "started_missing_link": 0,
        "linked_open": 0,
        "link_mismatch": 0,
    }
    with transaction.atomic():
        if apply:
            lock_structure_mutation()
        projects = Project.objects.filter(
            is_legacy=False,
            flow_revision=7,
            status__in=MANAGEMENT_PENDING_STATES | {"WAITING_START"},
            pm_id__isnull=False,
        ).order_by("pk")
        if apply:
            projects = projects.select_for_update()
        for project in projects:
            report["projects"] += 1
            current = (
                ProjectWorkItem.objects.filter(source_key=f"startup:{project.pk}:MANAGEMENT")
                .values_list("status", flat=True)
                .first()
            )
            link = ProjectStartupLink.objects.filter(project=project, kind="MANAGEMENT").first()
            if link and project.management_document_url != link.url:
                report["link_mismatch"] += 1
            if current == "OPEN" and project.status == "WAITING_START":
                report["waiting_open"] += 1
            if management_document(project, link):
                report["linked_open"] += current == "OPEN"
            elif project.status in MANAGEMENT_PENDING_STATES:
                report["started_missing_link"] += 1
                report["missing"] += current is None
            if apply:
                if project.status == "WAITING_START":
                    ensure_startup_work_items(project)
                sync_management_work(project)
    return report


def ensure_startup_work_items(project):
    from .output_binding import effective_output, output_work_evidence
    from .trial_output import ensure_output_repair_work

    ensure_output_repair_work(project)
    config = effective_output(project)
    if config:
        ProjectWorkItem.objects.filter(
            project=project, kind="STARTUP_OUTPUT", status="OPEN"
        ).update(status="RETIRED")
        now = timezone.now()
        evidence = output_work_evidence(config)
        for item in ProjectWorkItem.objects.filter(
            project=project, kind="TRIAL_OUTPUT", status="OPEN"
        ):
            item.assignee_id = project.pm_id
            item.status = "DONE"
            item.completed_at = item.completed_at or now
            item.evidence = evidence
            item.save(update_fields=["assignee", "status", "completed_at", "evidence"])


def pending_startup_rows(actor, *, authorization=None):
    """Personal actionable work; supervisor visibility never implies ownership."""
    from .output_sources import output_allowed
    from .project_read_authorization import ProjectReadAuthorization
    from .project_startup import _can_submit

    authorization = authorization or ProjectReadAuthorization(actor)
    person_id = authorization.person_id
    if not person_id or not actor.is_active:
        return ProjectWorkItem.objects.none()
    try:
        projects = visible_projects(actor, authorization=authorization)
    except PermissionDenied:
        return ProjectWorkItem.objects.none()
    rows = ProjectWorkItem.objects.filter(
        project__in=projects,
        project__pm_id=person_id,
        project__flow_revision=7,
        audience="PM",
        status="OPEN",
    ).filter(
        Q(project__status="WAITING_START", kind="OUTPUT_REPAIR")
        | Q(project__status__in=MANAGEMENT_PENDING_STATES, kind="STARTUP_MANAGEMENT")
        | Q(project__status="TRIAL", kind="TRIAL_OUTPUT")
    )
    # Per-project lifecycle and current scope matter when trial/startup work coexist.
    permitted_ids = []
    rows = rows.annotate(
        management_url=Subquery(
            ProjectStartupLink.objects.filter(
                project_id=OuterRef("project_id"), kind="MANAGEMENT"
            ).values("url")[:1]
        )
    )
    for item in rows.select_related("project").prefetch_related("project__role_assignments"):
        if item.kind == "STARTUP_MANAGEMENT":
            if valid_management_url(item.project.management_document_url) or valid_management_url(
                item.management_url
            ):
                continue
            allowed = _can_submit(actor, item.project, authorization=authorization)
        else:
            allowed = output_allowed(actor, item.project, write=True, authorization=authorization)
        if allowed:
            permitted_ids.append(item.pk)
    rows = rows.filter(pk__in=permitted_ids)
    # Canonical validated binding wins even if asynchronous reconciliation lags.
    from .output_binding import validated_output_configurations

    rows = rows.exclude(
        kind__in=["OUTPUT_REPAIR", "TRIAL_OUTPUT"],
        project_id__in=validated_output_configurations().values("project_id"),
    )
    return rows


def pending_startup_count(actor, *, authorization=None):
    from .project_read_authorization import ProjectReadAuthorization

    auth = ProjectReadAuthorization(actor, snapshot=authorization)
    return pending_startup_rows(actor, authorization=auth).count()


def invoice_todo_rows(actor, *, authorization=None, history=False):
    from modules.iam.services import finance_field_access, finance_workspace_allowed

    from ..models import AcceptanceGroupHandoff
    from .acceptance_groups import scoped_group_rows
    from .billing_applications import scoped_application_rows
    from .billing_finance_scope import single_billing_work_rows
    from .project_read_authorization import ProjectReadAuthorization

    if not actor.is_active or not finance_workspace_allowed(actor):
        return ProjectWorkItem.objects.none()
    if finance_field_access(actor, "invoice").get("status", {}).get("read") != "full":
        return ProjectWorkItem.objects.none()
    auth = (
        authorization
        if isinstance(authorization, ProjectReadAuthorization)
        else ProjectReadAuthorization(actor, snapshot=authorization)
    )
    try:
        projects = visible_projects(actor, authorization=auth)
    except PermissionDenied:
        return ProjectWorkItem.objects.none()
    allowed = Q(pk__in=[])
    try:
        finance_groups = scoped_group_rows(actor, finance=True, authorization=auth)
        allowed |= Q(
            pk__in=AcceptanceGroupHandoff.objects.filter(group__in=finance_groups).values(
                "finance_work_item_id"
            ),
            audience="FINANCE",
        )
    except PermissionDenied:
        pass
    with suppress(PermissionDenied):
        allowed |= Q(pk__in=single_billing_work_rows(actor, authorization=auth), audience="FINANCE")
    try:
        applications = scoped_application_rows(actor, finance=True, authorization=auth)
        allowed |= Q(pk__in=applications.values("finance_work_item_id"), audience="FINANCE")
    except PermissionDenied:
        pass
    return (
        ProjectWorkItem.objects.filter(
            project__in=projects,
            kind__in=INVOICE_WORK_KINDS,
            audience="FINANCE",
        )
        .filter(allowed)
        .filter(Q() if history else Q(status="OPEN"))
    )


def invoice_todo_count(actor, *, authorization=None):
    if not ProjectWorkItem.objects.filter(
        kind__in=INVOICE_WORK_KINDS, audience="FINANCE", status="OPEN"
    ).exists():
        return 0
    return invoice_todo_rows(actor, authorization=authorization).count()


def project_work_items(
    actor,
    *,
    offset=0,
    limit=20,
    pending_startup=False,
    category="ALL",
    search="",
    kind="",
    exclude_acceptance_task=False,
):
    term = search.strip()
    kind_filter = kind.strip()
    if pending_startup:
        rows = pending_startup_rows(actor)
        if kind_filter:
            rows = rows.filter(kind=kind_filter)
        if term:
            rows = rows.filter(
                Q(project__project_code__icontains=term)
                | Q(project__project_name__icontains=term)
                | Q(title__icontains=term)
            )
        return _work_page(
            rows, actor=actor, offset=offset, limit=limit, pending=True, include_finance=False
        )
    from .personnel_todos import schedule_work_items

    if category == "PROJECT_PENDING":
        scheduling = [
            row
            for row in schedule_work_items(actor, term)
            if row["kind"] == "PERSONNEL_COORDINATE"
            and (not kind_filter or row["kind"] == kind_filter)
        ]
        rows = pending_startup_rows(actor)
        if kind_filter:
            rows = rows.filter(kind=kind_filter)
        if term:
            rows = rows.filter(
                Q(project__project_code__icontains=term)
                | Q(project__project_name__icontains=term)
                | Q(title__icontains=term)
            )
        scheduled = scheduling[offset : offset + limit]
        page = _work_page(
            rows,
            actor=actor,
            offset=max(0, offset - len(scheduling)),
            limit=limit - len(scheduled),
            pending=True,
            include_finance=False,
        )
        return {"count": page["count"] + len(scheduling), "items": scheduled + page["items"]}

    scheduling = list(schedule_work_items(actor, term)) if category in {"ALL", "PROJECT"} else []
    has_scheduling_access = bool(scheduling)
    if category == "PROJECT":
        scheduling = [row for row in scheduling if row["kind"] == "PERSONNEL_COORDINATE"]
    if kind_filter:
        scheduling = [row for row in scheduling if row["kind"] == kind_filter]
    try:
        projects = visible_projects(actor)
    except PermissionDenied:
        if not has_scheduling_access:
            raise
        return {"count": len(scheduling), "items": scheduling[offset : offset + limit]}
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
        "BILLING_APPLICATION_FINANCE",
        "ACCEPTANCE_GROUP_FINANCE",
        "ACCEPTANCE_GROUP_EXCEPTION",
        "ACCEPTANCE_BILLING_FINANCE",
    ]
    allowed = allowed & ~Q(kind__in=group_kinds)
    if category != "PROJECT":
        try:
            from modules.iam.services import require_finance_workspace

            require_finance_workspace(actor)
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
            from .billing_applications import scoped_application_rows

            applications = scoped_application_rows(actor, finance=True)
            allowed |= Q(pk__in=applications.values("finance_work_item_id"), audience="FINANCE")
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
        .exclude(kind__in=["PROJECT_SIGNING", "PROJECT_QUOTATION"])
        .exclude(kind="STARTUP_MANAGEMENT", status="OPEN", project__status="WAITING_START")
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
    # Classify before any existence checks so PROJECT never evaluates finance work.
    if category == "PROJECT" or exclude_acceptance_task:
        rows = rows.exclude(kind__in=INVOICE_WORK_KINDS)
    if category == "PROJECT":
        rows = rows.exclude(kind__in=operating_kinds)
    elif category == "INVOICE_PENDING":
        if rows.filter(kind__in=INVOICE_WORK_KINDS).exists():
            from .finance_projection import require_search

            require_search(actor, "invoice", ("status",))
        rows = rows.filter(kind__in=INVOICE_WORK_KINDS, audience="FINANCE", status="OPEN")
    if kind_filter:
        rows = rows.filter(kind=kind_filter)
    if rows.filter(kind__in=operating_kinds).exists():
        from .operations.work_items import operating_issue_projects

        rows = rows.filter(
            ~Q(kind__in=operating_kinds) | Q(project__in=operating_issue_projects(actor))
        )
    if term:
        if rows.filter(kind__in=INVOICE_WORK_KINDS).exists():
            from .finance_projection import require_search

            require_search(
                actor, "invoice", ("project_code", "project_name", "customer_name", "acceptance_no")
            )
        rows = _search_work(rows, term)
    scheduled = scheduling[offset : offset + limit]
    page = _work_page(
        rows,
        actor=actor,
        offset=max(0, offset - len(scheduling)),
        limit=limit - len(scheduled),
        include_finance=category != "PROJECT" and not exclude_acceptance_task,
    )
    return {"count": page["count"] + len(scheduling), "items": scheduled + page["items"]}


def _search_work(rows, term):
    from django.db.models import CharField, Value
    from django.db.models.functions import Cast, Concat

    from ..models import AcceptanceBillingRequest, AcceptanceGroupHandoff, BillingApplication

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
        | (~Q(kind__in=INVOICE_WORK_KINDS) & Q(title__icontains=term))
        | Q(pk__in=group_ids)
        | Q(source_key__in=single_keys)
        | Q(
            pk__in=BillingApplication.objects.filter(members__billing_request__in=requests).values(
                "finance_work_item_id"
            )
        )
    )


def _work_page(rows, *, actor, offset, limit, pending=False, include_finance=True):
    from .invoice_todo_projection import invoice_todo_evidence

    rows = rows.select_related("project").order_by("-status", "-id")
    if include_finance and rows.filter(kind__in=INVOICE_WORK_KINDS).exists():
        from modules.iam.services import finance_field_access

        if finance_field_access(actor, "invoice")["status"]["read"] != "full":
            rows = rows.order_by("-id")
    count = rows.count()
    page = list(rows[offset : offset + limit])
    evidence = invoice_todo_evidence(page)
    from .finance_projection import FinanceProjection

    outputs = [_work_item_out(row, pending=pending, evidence=evidence.get(row.pk)) for row in page]
    financial = [row for row in outputs if row["kind"] in INVOICE_WORK_KINDS]
    if financial:
        projection = FinanceProjection(actor, value={"items": financial})
        for index, row in enumerate(outputs):
            if row["kind"] in INVOICE_WORK_KINDS:
                output = projection.row("invoice", row)
                output.update(
                    audience=row["audience"],
                    acceptance_task=True,
                    title="开票事项",
                    target_url=row["target_url"]
                    if all(
                        output["field_access"][key]["read"] == "full"
                        for key in ("project_name", "project_code", "acceptance_no")
                    )
                    else None,
                )
                outputs[index] = output
    return {
        "count": count,
        "items": outputs,
    }


INVOICE_WORK_KINDS = {
    "ACCEPTANCE_GROUP_FINANCE",
    "ACCEPTANCE_BILLING_FINANCE",
    "BILLING_APPLICATION_FINANCE",
}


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


def work_item_target_url(row, *, evidence=None):
    return _target_url(row, evidence=evidence)


def _target_url(row, *, evidence=None):
    evidence = (row.evidence or {}) if evidence is None else evidence
    if row.kind in {"OPERATING_RECONCILE", "OPERATING_STAFFING"}:
        from .operations.work_items import issue_result

        return issue_result(row)["target_url"]
    if row.kind == "BILLING_APPLICATION_FINANCE":
        return f"/finance/billing-applications/{evidence['billing_application_id']}"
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
    if row.kind == "TRIAL_OUTPUT":
        return f"/trials/{row.project_id}"
    if row.kind == "OUTPUT_REPAIR":
        return f"/projects/{row.project_id}/startup/OUTPUT"
    if row.kind in {"STARTUP_MANAGEMENT", "STARTUP_OUTPUT"}:
        return f"/projects/{row.project_id}/startup/{row.kind.removeprefix('STARTUP_')}"
    return f"/projects/{row.project_id}"


def record_shared_completion(item, actor):
    from modules.audit.services import record_business_operation

    record_business_operation(
        actor=actor,
        action="approval.work_completed",
        object_type="project_work_item",
        object_id=item.pk,
        after={
            "kind": item.kind,
            "status": item.status,
            "completed_at": item.completed_at,
            "project_id": item.project_id,
            "source_key": item.source_key,
            "reason": item.evidence.get("close_reason", ""),
        },
        attribution={"delegation_basis": {"work_item_id": item.pk, "audience": item.audience}},
    )


def visible_shared_work(actor, *, team=True, search=""):
    from modules.iam.services import business_has_permission, business_permissions_enabled

    from .project_read_authorization import ProjectReadAuthorization
    from .project_signing_management import signing_projects
    from .quotation_queries import quotation_projects

    def history_right(code):
        return (
            business_has_permission(actor, code)
            if business_permissions_enabled()
            else actor.has_perm(code)
        )

    auth = ProjectReadAuthorization(actor)
    if team and not auth.routing_subject["ready"]:
        return ProjectWorkItem.objects.none()
    # Work items have no frozen approval candidates. Personal history is already filtered
    # by the actual event actor, while shared history requires the corresponding team grant.
    visible = Q(pk__in=[])
    if not team or history_right("approval.view_finance_team_history"):
        finance = invoice_todo_rows(actor, history=True, authorization=auth)
        visible |= Q(pk__in=finance.values("pk"))
    if not team or history_right("approval.view_project_team_history"):
        signing = signing_projects(actor, authorization=auth)
        visible |= Q(project__in=signing, kind="PROJECT_SIGNING", audience="PMO")
        with suppress(PermissionDenied):
            quotations = quotation_projects(actor)
            visible |= Q(project__in=quotations, kind="PROJECT_QUOTATION", audience="PMO")
    rows = ProjectWorkItem.objects.filter(visible)
    term = search.strip()
    if not term:
        return rows
    return _search_work(rows, term) | rows.filter(
        Q(project__customer__customer_name__icontains=term)
    )
