from contextvars import ContextVar

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import business_operations_for_object, record_business_operation
from modules.iam.services import (
    authorization_read_scope,
    business_permissions_enabled,
    project_has_permission,
)
from modules.integration.services import project_group_summaries
from modules.organization.services import lock_structure_mutation

from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    ProjectInitiationRequest,
    ProjectQuote,
    ProjectStatusHistory,
    ProjectType,
)
from ..project_roles import assignment_people, snapshot_projection, write_assignments
from ..project_status import CURRENT_PROJECT_STATUS_VALUES, ProjectStatus
from ..schemas import ProjectUpdate, ReassignInput
from .access import (
    check_dates,
    check_url,
    check_version,
    filter_project_list_search,
    manages_projects,
    project_for_actor,
    project_operation,
    project_result,
    project_snapshot,
    require_pmo,
    require_project_operation,
    visible_projects,
)
from .application_people import role_snapshots
from .creation import valid_pm
from .delivery import annotated_progress, finance_project_filter, read_project_filter
from .overview import PROJECT_STAGES
from .project_names import project_name_write, validate_project_name
from .project_read_authorization import ProjectReadAuthorization
from .project_signing import project_quotation_summaries, project_signing_summaries
from .settlement_access import operation_allowed

_reassignment_handoff = ContextVar("reassignment_handoff", default=None)


@authorization_read_scope
def project_children(actor, parent_id, *, offset=0, limit=20):
    """Read real child projects within the caller's own project visibility."""
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    authorization = ProjectReadAuthorization(actor)
    project_for_actor(actor, parent_id, authorization=authorization, include_members=True)
    rows = visible_projects(actor, authorization=authorization, include_members=True).filter(
        parent_id=parent_id, project_type="SUBPROJECT"
    )
    count = rows.count()
    page = rows.select_related("pm").order_by("project_id")[offset : offset + limit]
    return {
        "count": count,
        "items": [
            {
                "project_id": row.pk,
                "project_code": row.project_code,
                "project_name": row.project_name,
                "pm_name": row.pm.name,
                "status": row.status,
                "started_on": row.started_on,
            }
            for row in page
        ],
    }


def _filter_values(values, legacy):
    result = []
    for value in values or ():
        if value is not None and value not in result:
            result.append(value)
    if legacy is not None and legacy not in result:
        result.append(legacy)
    return result


@authorization_read_scope
def projects(
    actor,
    *,
    search="",
    project_type=None,
    status=None,
    statuses=None,
    stage=None,
    customer_id=None,
    customer_ids=None,
    pm_id=None,
    pm_ids=None,
    risk_level=None,
    risk_levels=None,
    confidentiality_level=None,
    confidentiality_levels=None,
    date_from=None,
    date_to=None,
    pending_acceptance=False,
    invoice_status=None,
    invoice_statuses=None,
    receipt_status=None,
    receipt_statuses=None,
    overdue_only=False,
    offset=0,
    limit=50,
):
    if project_type is not None and project_type not in ProjectType.values:
        raise HttpError(422, "项目类型筛选不合法")
    if status is not None and status not in CURRENT_PROJECT_STATUS_VALUES:
        raise HttpError(422, "项目状态筛选不合法")
    if date_from and date_to and date_from > date_to:
        raise HttpError(422, "日期区间的开始日期不能晚于结束日期")
    authorization = ProjectReadAuthorization(actor)
    rows = annotated_progress(
        visible_projects(actor, authorization=authorization, include_members=True)
    )
    if pending_acceptance:
        rows = rows.filter(
            read_project_filter(actor, "annotation.view_acceptance", authorization=authorization)
        ).filter(
            pk__in=AcceptanceBatch.objects.filter(
                status__in=["SUBMITTED", "INTERNAL_APPROVED", "NEEDS_CHANGES"]
            ).values("project_id")
        )
    invoice_values = _filter_values(invoice_statuses, invoice_status)
    receipt_values = _filter_values(receipt_statuses, receipt_status)
    status_values = _filter_values(statuses, status)
    if any(value not in CURRENT_PROJECT_STATUS_VALUES for value in status_values):
        raise HttpError(422, "项目状态筛选不合法")
    customer_values = _filter_values(customer_ids, customer_id)
    pm_values = _filter_values(pm_ids, pm_id)
    risk_values = _filter_values(risk_levels, risk_level)
    confidentiality_values = _filter_values(confidentiality_levels, confidentiality_level)
    if invoice_values:
        rows = rows.filter(
            read_project_filter(
                actor, "annotation.view_settlement_invoice", authorization=authorization
            )
        )
    if receipt_values:
        rows = rows.filter(
            read_project_filter(
                actor, "annotation.view_settlement_receipt", authorization=authorization
            )
        )
    if overdue_only:
        rows = rows.filter(finance_project_filter(actor, authorization=authorization))
        for code in ("annotation.view_settlement_receipt", "annotation.view_settlement_receivable"):
            rows = rows.filter(read_project_filter(actor, code, authorization=authorization))
    from django.db.models import F

    invoice_filters = Q()
    for value in invoice_values:
        if value == "UNINVOICED":
            invoice_filters |= Q(settlement_declared__gt=0, settlement_invoiced=0)
        elif value == "PARTIAL":
            invoice_filters |= Q(
                settlement_invoiced__gt=0, settlement_invoiced__lt=F("settlement_declared")
            )
        elif value == "INVOICED":
            invoice_filters |= Q(
                settlement_declared__gt=0, settlement_invoiced__gte=F("settlement_declared")
            )
        else:
            raise HttpError(422, "开票进度筛选不合法")
    if invoice_values:
        rows = rows.filter(invoice_filters)
    receipt_filters = Q()
    for value in receipt_values:
        if value == "UNPAID":
            receipt_filters |= Q(settlement_invoiced__gt=0, settlement_received=0)
        elif value == "PARTIAL":
            receipt_filters |= Q(
                settlement_received__gt=0, settlement_received__lt=F("settlement_invoiced")
            )
        elif value == "PAID":
            receipt_filters |= Q(
                settlement_invoiced__gt=0, settlement_received__gte=F("settlement_invoiced")
            )
        else:
            raise HttpError(422, "回款进度筛选不合法")
    if receipt_values:
        rows = rows.filter(receipt_filters)
    if overdue_only:
        rows = rows.filter(settlement_overdue_due__gt=F("settlement_overdue_paid"))
    rows = filter_project_list_search(rows, search, actor=actor, authorization=authorization)
    if project_type is not None:
        rows = rows.filter(project_type=project_type)
    if status_values:
        rows = rows.filter(status__in=status_values)
    if stage is not None:
        rows = rows.filter(status__in=PROJECT_STAGES[stage])
    if customer_values:
        rows = rows.filter(customer_id__in=customer_values)
    if pm_values:
        rows = rows.filter(pm_id__in=pm_values)
    if risk_values:
        rows = rows.filter(risk_level__in=risk_values)
    if confidentiality_values:
        rows = rows.filter(confidentiality_level__in=confidentiality_values)
    if date_from or date_to:
        rows = rows.exclude(started_on__isnull=True)
        if date_to:
            rows = rows.filter(started_on__lte=date_to)
        if date_from:
            rows = rows.filter(Q(ended_on__gte=date_from) | Q(ended_on__isnull=True))
    rows = rows.select_related(
        "customer", "requirement", "pm", "parent", "deputy_pm", "mentor_pm"
    ).prefetch_related("role_assignments__person")
    count = rows.count()
    from .acceptance_eligibility import supplementary_projects

    billing = AcceptanceBillingRequest.objects.filter(project_id=OuterRef("pk"))
    rows = rows.annotate(
        _can_supplement_acceptance=Exists(supplementary_projects().filter(pk=OuterRef("pk"))),
        _billing_pending=Exists(billing.filter(status="PENDING")),
        _billing_any=Exists(billing),
        _approved_execution_plan=Subquery(
            ProjectQuote.objects.filter(
                project_id=OuterRef("pk"), status="SUCCEEDED", is_legacy=False
            )
            .order_by("-round")
            .values("project_plan")[:1]
        ),
    )
    from .customer_contacts import prepare_project_customer_projections

    page = prepare_project_customer_projections(
        rows.order_by("-project_id")[offset : offset + limit]
    )
    authorization.preload_member_permissions(
        actor,
        {project.pk for project in page}
        | {project.parent_id for project in page if project.parent_id},
    )
    quotation_summaries = project_quotation_summaries(actor, page, authorization=authorization)
    signing_summaries = project_signing_summaries(
        actor, page, authorization=authorization, quotation_summaries=quotation_summaries
    )
    group_summaries = project_group_summaries([project.pk for project in page])
    # Project visibility alone does not grant independent milestone history.
    histories = {project.pk: [] for project in page}
    history_ids = [
        project.pk
        for project in page
        if project_operation(actor, project, "view_project_history", authorization=authorization)
    ]
    for history in (
        ProjectStatusHistory.objects.filter(project_id__in=history_ids)
        .order_by("history_id")
        .values("project_id", "history_id", "from_status", "to_status")
    ):
        histories[history.pop("project_id")].append(history)
    return {
        "count": count,
        "items": [
            {
                **project_result(
                    actor,
                    p,
                    authorization=authorization,
                    signing_summaries=signing_summaries,
                    quotation_summaries=quotation_summaries,
                ),
                "stage_history": histories[p.pk],
                **group_summaries.get(
                    p.pk, {"project_group_state": None, "project_group_chat_id": ""}
                ),
            }
            for p in page
        ],
    }


def project_filter_options(actor, kind, *, search="", offset=0, limit=50):
    rows = visible_projects(actor, include_members=True)
    if kind == "customer":
        field, label_field = "customer_id", "customer__customer_name"
    elif kind == "pm":
        field, label_field = "pm_id", "pm__name"
        rows = rows.exclude(pm_id__isnull=True)
    elif kind == "risk":
        field = label_field = "risk_level"
        rows = rows.exclude(risk_level__isnull=True).exclude(risk_level="")
    else:
        field = label_field = "confidentiality_level"
        rows = rows.exclude(confidentiality_level="")
    term = search.strip()
    if term:
        rows = rows.filter(**{f"{label_field}__icontains": term})
    choices = rows.order_by().values(field, label_field).distinct().order_by(label_field, field)
    return {
        "count": choices.count(),
        "items": [
            {"value": str(row[field]), "label": row[label_field]}
            for row in choices[offset : offset + limit]
        ],
    }


@authorization_read_scope
def project_detail(actor, project_id):
    from .project_manual_close import can_close_manually, closure_result

    authorization = ProjectReadAuthorization(actor, check_trial_role=True)
    project = project_for_actor(
        actor,
        project_id,
        authorization=authorization,
        include_members=True,
        with_relations=True,
    )
    result = project_result(actor, project, authorization=authorization)
    result["can_manual_close"] = can_close_manually(actor, project, authorization)
    closure = getattr(project, "manual_closure", None)
    if closure:
        if result["can_view_history"] or closure.history.changed_by_id == actor.pk:
            result["manual_closure"] = closure_result(closure)
        if result["quotation_summary"] is not None:
            from .quotation_queries import can_supplement_quote

            result["can_supplement_quote"] = can_supplement_quote(actor, project, authorization)
    return result


def _protected_history(actor, project, operations, statuses, *, authorization=None):
    """Project history is not a second ledger or a private acceptance history."""
    from ..models.settlement import ReceiptAllocation, SettlementInvoice, SettlementReceipt

    reads = {
        kind: operation_allowed(actor, project, "annotation." + read, authorization=authorization)
        for kind, read in (
            ("SettlementInvoice", "view_settlement_invoice"),
            ("SettlementReceipt", "view_settlement_receipt"),
            ("ReceiptAllocation", "view_settlement_receipt"),
        )
    }
    financial_types = {
        "settlement.invoice_created": {"SettlementInvoice"},
        "settlement.receipt_created": {"SettlementReceipt"},
        "settlement.receipt_allocated": {"SettlementReceipt"},
        "settlement.record_reversed": {"SettlementInvoice", "SettlementReceipt"},
        "settlement.allocation_reversed": {"SettlementReceipt", "ReceiptAllocation"},
    }
    identities = {}
    for kind, model in (
        ("SettlementInvoice", SettlementInvoice),
        ("SettlementReceipt", SettlementReceipt),
        ("ReceiptAllocation", ReceiptAllocation),
    ):
        ids = [
            row.after.get("record_id")
            for row in operations
            if row.action in financial_types
            and row.after.get("record_type") == kind
            and type(row.after.get("record_id")) is int
            and row.after["record_id"] > 0
        ]
        project_field = "receipt__project_id" if kind == "ReceiptAllocation" else "project_id"
        owned = Q(**{project_field: project.pk})
        if kind == "SettlementInvoice":
            owned |= Q(group__members__batch__project_id=project.pk)
        identities[kind] = (
            set(model.objects.filter(owned, pk__in=ids).values_list("pk", flat=True))
            if reads[kind]
            else set()
        )
    can_acceptance_history = operation_allowed(
        actor, project, "annotation.view_acceptance_history", authorization=authorization
    )
    can_trial = project_operation(actor, project, "view_trial", authorization=authorization)
    private_rejections = set()
    result = []
    for row in operations:
        if row.action.startswith("settlement."):
            kind = row.after.get("record_type")
            record_id = row.after.get("record_id")
            if (
                not isinstance(kind, str)
                or kind not in financial_types.get(row.action, set())
                or type(record_id) is not int
                or record_id not in identities.get(kind, set())
            ):
                continue
            safe = {"record_type", "record_id", "status", "version"}
            row.before = {key: value for key, value in row.before.items() if key in safe}
            row.after = {key: value for key, value in row.after.items() if key in safe}
        if row.action.startswith("acceptance.") and not can_acceptance_history:
            continue
        if row.action.startswith("project.trial_") and not can_trial:
            continue
        evidence = row.after.get("evidence")
        if (
            row.action == "project.delivery"
            and isinstance(evidence, dict)
            and evidence.get("trigger") == "final_acceptance_rejected"
            and not can_acceptance_history
        ):
            private_rejections.add((row.actor_id, row.reason))
            continue
        result.append(row)
    for status in statuses:
        if (
            status.from_status == ProjectStatus.ACCEPTING
            and status.to_status == ProjectStatus.OPERATING
            and (status.changed_by_id, status.reason) in private_rejections
        ):
            status.reason = ""
            status.changed_by_id = None
    return result


@authorization_read_scope
def project_history(actor, project_id):
    from modules.hr.services import person_display_names
    from modules.iam.services import attach_user_names, user_display_names

    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    if not project_operation(actor, project, "view_project_history", authorization=authorization):
        raise PermissionDenied
    try:
        application = project.initiation
    except ProjectInitiationRequest.DoesNotExist:
        application = None
    snapshot = snapshot_projection(application.snapshot) if application else {}
    operations = list(
        business_operations_for_object(actor=actor, object_type="project", object_id=project.pk)
    )
    statuses = list(project.status_history.order_by("history_id"))
    if authorization.granular:
        operations = _protected_history(
            actor, project, operations, statuses, authorization=authorization
        )
    reviews = (
        [dict(row) for row in application.details.get("review_history", [])] if application else []
    )
    names = user_display_names(
        ([application.actor_id] if application else [])
        + [row.actor_id for row in operations]
        + [row.changed_by_id for row in statuses]
        + [row.get("reviewer_id") for row in reviews]
    )
    attach_user_names(operations, names=names)
    attach_user_names(statuses, id_field="changed_by_id", name_field="changed_by_name", names=names)
    attach_user_names(reviews, id_field="reviewer_id", name_field="reviewer_name", names=names)
    person_ids = [snapshot.get("pm_id")]
    for operation in operations:
        person_ids.extend([operation.before.get("pm_id"), operation.after.get("pm_id")])
    people = person_display_names(person_ids)
    if not snapshot.get("pm_name"):
        snapshot["pm_name"] = people.get(snapshot.get("pm_id"), "姓名未维护")
    for operation in operations:
        for field in ("before", "after"):
            values = dict(getattr(operation, field))
            if values.get("pm_id") is not None:
                values["pm_name"] = people.get(values["pm_id"], "姓名未维护")
            setattr(operation, field, values)
    if not manages_projects(actor, authorization=authorization):
        snapshot["parent_id"] = None
        for operation in operations:
            operation.before = {k: v for k, v in operation.before.items() if k != "parent_id"}
            operation.after = {k: v for k, v in operation.after.items() if k != "parent_id"}
    application_result = (
        {
            "id": application.pk,
            "actor_id": application.actor_id,
            "actor_name": names.get(application.actor_id, "姓名未维护")
            if application.actor_id is not None
            else "系统/未认证",
            "created_at": application.created_at,
            "source": "ERP_WEB",
            "status": application.status,
            "version": application.version,
            "snapshot": snapshot,
            "reviews": reviews,
        }
        if application
        else None
    )
    if (
        application
        and authorization.granular
        and (
            not application.responsible_pm_id
            or (
                application.project_type == "ORDINARY"
                and not application.requirement_id
                and not application.initiation_source
            )
            or not authorization.has_permission(
                actor, "annotation.view_application", owner_person_id=application.responsible_pm_id
            )
        )
    ):
        application_result = None
    return {
        "project_origin": project.project_origin,
        "historical_import_metadata": project.historical_import_metadata,
        "application": application_result,
        "statuses": statuses,
        "operations": operations,
    }


@transaction.atomic
def update_project(actor, project_id, data):
    lock_structure_mutation()
    project = project_for_actor(actor, project_id, lock=True, no_key=True)
    if not business_permissions_enabled() and not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    try:
        data = ProjectUpdate.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
    version = data.pop("version")
    if not data:
        raise HttpError(422, "至少修改一个字段")
    from .access import editable_project_fields

    check_version(project, version)
    allowed = editable_project_fields(actor, project, ProjectReadAuthorization(actor))
    if "quoted_efficiency" in data and "quoted_efficiency" not in allowed:
        from .quoted_efficiency import efficiency_write_error

        raise efficiency_write_error(project, allowed)
    if data.keys() - set(allowed):
        raise PermissionDenied
    current = {**project.__dict__, **assignment_people(project)}
    role_snapshots(
        {key: value for key, value in data.items() if current.get(key) != value}, existing=current
    )
    if "started_on" in data or "ended_on" in data:
        check_dates(
            data.get("started_on", project.started_on),
            data.get("ended_on", project.ended_on),
        )
    if "project_name" in data:
        data["project_name"] = validate_project_name(data["project_name"], exclude_id=project.pk)
    from .feishu_project_master_sync import (
        SYNCED_PROJECT_FIELDS,
        schedule_project_feishu_master_sync,
    )

    before_synced = {field: getattr(project, field) for field in SYNCED_PROJECT_FIELDS}
    before = project_snapshot(project)
    if "management_document_url" in data and project.flow_revision == 7:
        from .project_startup import persist_management_link
        from .project_work_items import valid_management_url

        url = data.pop("management_document_url").strip()
        if not valid_management_url(url):
            raise HttpError(422, "请填写有效管理文档链接")
        persist_management_link(actor, project, url, save_project=False)
    else:
        check_url(data.get("management_document_url", ""))
    write_assignments(project, data, actor)
    for key, value in data.items():
        if key in {"pa_ids", "qa_lead_ids"}:
            continue
        setattr(project, key, value)
    project.version += 1
    with project_name_write():
        project.save()
    after_synced = {field: getattr(project, field) for field in SYNCED_PROJECT_FIELDS}
    if after_synced != before_synced:
        schedule_project_feishu_master_sync(project.pk)
    record_business_operation(
        actor=actor,
        action="project.updated",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
    )
    return project_result(actor, project)


@transaction.atomic
def reassign_project(actor, project_id, data):
    lock_structure_mutation()
    if not business_permissions_enabled():
        require_pmo(actor)
    data = validated(ReassignInput, data)
    pm = valid_pm(data["pm_id"], no_key=True)
    project = project_for_actor(actor, project_id, lock=True, no_key=True)
    require_project_operation(actor, project, "reassign_project")
    check_version(project, data["version"])
    if project.pm_id == pm.pk:
        raise HttpError(422, "新 PM 与当前 PM 相同")
    before = {"pm_id": project.pm_id, "version": project.version}
    project.pm = pm
    project.version += 1
    project.save()
    from modules.hr.services import handoff_project_onboarding_items

    # 仅在本次同步交接中沿用改派前的授权。项目已加锁，新旧负责人均来自本事务。
    token = _reassignment_handoff.set((actor.pk, project.pk, before["pm_id"], pm.pk))
    try:
        handoff_project_onboarding_items(
            actor,
            project_id=project.pk,
            trigger="RESPONSIBLE_CHANGED",
            previous_pm_id=before["pm_id"],
            new_pm_id=pm.pk,
        )
    finally:
        _reassignment_handoff.reset(token)
    from .personnel_reconciliation import record_project_pm_change

    record_project_pm_change(project, before, actor)
    if project.flow_revision == 7 and project.status == "WAITING_START":
        from .project_work_items import ensure_startup_work_items

        ensure_startup_work_items(project)
    if project.flow_revision == 7:
        from .project_work_items import sync_management_work

        sync_management_work(project)
    if project.flow_revision == 7 and project.status == "TRIAL":
        from ..models import ProjectTrial
        from .trial_output import ensure_trial_output_work

        for trial in ProjectTrial.objects.filter(project=project, status="IN_PROGRESS", result=""):
            ensure_trial_output_work(trial)
    record_business_operation(
        actor=actor,
        action="project.reassigned",
        object_type="project",
        object_id=project.pk,
        before=before,
        after={"pm_id": pm.pk, "version": project.version},
        reason=data["reason"],
    )
    from .feishu_project_master_sync import schedule_project_feishu_master_sync

    schedule_project_feishu_master_sync(project.pk)
    return project_result(actor, project)
