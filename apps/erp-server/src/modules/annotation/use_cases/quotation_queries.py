from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from modules.iam.services import (
    active_person_id,
    business_permissions_enabled,
    company_assignment_qualification,
    project_has_permission,
    project_permission_scope,
)

from ..models import Project, ProjectQuote, ProjectTrial
from ..pricing import PricingMethod
from ..project_status import ProjectStatus
from .access import filter_project_list_search, project_for_actor, visible_projects
from .project_read_authorization import ProjectReadAuthorization


def quotation_projects(actor, permission="annotation.view_quotation", *, authorization=None):
    if authorization is not None:
        if not actor.is_active:
            raise PermissionDenied
        rows = Project.objects.filter(is_legacy=False)
        person_id = authorization["person_id"]
        for code in ("annotation.view_project", permission):
            scope = authorization["scopes"][code]
            if scope == "none":
                raise PermissionDenied
            if scope == "self":
                rows = rows.filter(pm_id=person_id) if person_id else rows.none()
            elif scope == "all_except_self" and person_id:
                rows = rows.exclude(pm_id=person_id)
        return rows
    rows = visible_projects(actor)
    scope = project_permission_scope(actor, permission)
    if scope == "none":
        raise PermissionDenied
    person_id = active_person_id(actor)
    if scope == "self":
        return rows.filter(pm_id=person_id) if person_id else rows.none()
    if scope == "all_except_self" and person_id:
        return rows.exclude(pm_id=person_id)
    return rows


def quotation_project(actor, project_id, *, write=False, lock=False, authorization=None):
    if authorization is not None and not write and not lock:
        return get_object_or_404(
            quotation_projects(actor, authorization=authorization), pk=project_id
        )
    project = project_for_actor(actor, project_id, lock=lock)
    if not quotation_projects(actor).filter(pk=project.pk).exists():
        from django.http import Http404

        raise Http404
    if write and not project_has_permission(
        actor, "annotation.change_quotation", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    if write and project.flow_revision >= 7 and not rev7_quote_manager(actor):
        raise PermissionDenied
    return project


def rev7_quote_manager(actor, *, authorization=None):
    from .pmo_initiation import pmo_initiation_allowed

    if authorization is not None and "rev7_quote_manager" in authorization:
        return authorization["rev7_quote_manager"]
    if business_permissions_enabled():
        if authorization is not None:
            person_id = authorization.get("person_id")
            return bool(
                person_id
                and company_assignment_qualification(person_id) == "VALID"
                and authorization["scopes"].get("annotation.perform_project_quotation") == "all"
            )
        # Quoting is a separately delegated responsibility, never inferred from
        # the ability to initiate a project or assign its PM.
        return bool(
            active_person_id(actor)
            and company_assignment_qualification(active_person_id(actor)) == "VALID"
            and project_has_permission(actor, "annotation.perform_project_quotation")
        )
    return pmo_initiation_allowed(actor)


def signing_permission(actor, project, quote, *, authorization=None):
    """Preserve signing's existing scoped review or direct-quotation authority."""
    authority = authorization or quotation_authorization(actor)
    own = authority["person_id"] == project.pm_id

    def allowed(code):
        scope = authority["scopes"].get("annotation." + code, "none")
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    return (
        actor.is_active
        and allowed("view_quotation")
        and (
            allowed("review_quotation")
            and authority["reviewer_eligible"]
            and quote.submitted_by_id != actor.pk
            or allowed("change_quotation")
            and allowed("bypass_quotation_review")
        )
    )


def can_confirm_signing(actor, project, quote, *, authorization=None):
    # Legacy quote endpoint is read-only; project signing has its own authority.
    return False


def source_for_project(project):
    try:
        trial = project.trial
    except ProjectTrial.DoesNotExist:
        trial = None
    revision = (
        trial._quote_revisions[0]
        if trial and getattr(trial, "_quote_revisions", None)
        else trial.result_revisions.order_by("-revision").first()
        if trial
        else None
    )
    from ..models import ProjectInitiationRequest

    try:
        initiation = project.initiation
    except ProjectInitiationRequest.DoesNotExist:
        initiation = None
    return {
        "project_type": project.project_type,
        "project_id": project.pk,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_id": project.customer_id,
        "customer_name": project.customer.customer_name,
        "requirement_id": project.requirement_id,
        "requirement_name": "" if not project.requirement_id else project.requirement.name,
        "requirement_code": None
        if not project.requirement_id
        else project.requirement.requirement_code,
        "requirement_pricing_method": ""
        if not project.requirement_id
        else project.requirement.pricing_method,
        "initiation_id": initiation.pk if initiation else None,
        "initiation_status": initiation.status if initiation else None,
        "pm_id": project.pm_id,
        "pm_name": project.pm.name,
        "trial_id": trial.pk if trial else None,
        "trial_result": trial.result if trial else "",
        "trial_status": trial.status if trial else "",
        "trial_result_revision_id": revision.pk if revision else None,
        "trial_result_revision": revision.revision if revision else None,
    }


def eligibility(project, source, *, review=False):
    if project.project_type == "SUBPROJECT":
        if project.flow_revision >= 7:
            return (
                (True, "")
                if not review
                and project.status == "WAITING_QUOTE"
                and source["initiation_status"] == "APPROVED"
                else (False, "子项目须立项通过且处于待报价状态")
            )
        return False, "子项目报价已随立项审核确认，不适用独立报价审批"
    if (
        source["trial_result"] != "SUCCESS"
        or source["trial_status"] != "SUCCEEDED"
        or not source["trial_result_revision_id"]
    ):
        return False, "只有试标成功且有可核验修订记录的项目可以报价"
    if project.commercial_workflow_version == 2:
        return (
            (True, "")
            if project.status == (ProjectStatus.QUOTING if review else ProjectStatus.WAITING_QUOTE)
            else (False, "当前项目状态不允许报价")
        )
    if project.status != ProjectStatus.QUOTING:
        return False, "历史项目须核验后接入报价流程"
    if hasattr(project, "_legacy_quotation_eligible"):
        return (
            (True, "")
            if project._legacy_quotation_eligible
            else (False, "项目已有历史，请先核验历史")
        )
    # Historical quote JSON has no trustworthy relation. Do not infer a project
    # from names or unchecked JSON IDs and do not mutate it during reads.
    if ProjectQuote.objects.filter(is_legacy=True).exists():
        return False, "存在无法可靠归属的历史报价，请先核验历史"
    if (
        ProjectQuote.objects.filter(project=project).exists()
        or project.status_history.filter(to_status="ESTABLISHED").exists()
        or any(
            getattr(project, relation).exists()
            for relation in ("receivables", "invoices", "payment_plans", "acceptance_batches")
        )
    ):
        return False, "项目已有立项、报价或财务历史，请先核验历史"
    from ..models.settlement import SettlementInvoice, SettlementReceipt

    if (
        SettlementInvoice.objects.filter(project=project).exists()
        or SettlementReceipt.objects.filter(project=project).exists()
    ):
        return False, "项目已有财务历史，请先核验历史"
    return True, ""


def quote_history(project):
    return list(
        ProjectQuote.objects.filter(project=project, is_legacy=False)
        .order_by("round")
        .values(
            "id",
            "round",
            "status",
            "version",
            "unit_price",
            "pricing_method",
            "submitted_at",
            "submitted_by_id",
            "previous_quote_id",
        )
    )


def amendment_source_valid(project, quote):
    """Revisions keep the original ordinary/child source and approval identity."""
    if project.project_type == "ORDINARY":
        return quote is None or quote.project_id == project.pk and quote.source == "ORDINARY"
    if (
        project.project_type != "SUBPROJECT"
        or quote is None
        or quote.project_id != project.pk
        or quote.source != "SUBPROJECT"
    ):
        return False
    from ..models import ProjectInitiationRequest

    try:
        application = project.initiation
    except ProjectInitiationRequest.DoesNotExist:
        return False
    return (
        application.project_type == "SUBPROJECT"
        and application.status == "APPROVED"
        and application.pk == quote.source_application_id
    )


def can_submit_directly(actor, project, *, authorization=None):
    authority = authorization or quotation_authorization(actor)
    own = authority["person_id"] == project.pm_id

    def allowed(scope):
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    if project.flow_revision >= 7:
        return bool(
            rev7_quote_manager(actor, authorization=authority)
            and allowed(authority["write"])
            and allowed(authority["scopes"].get("annotation.view_quotation", "none"))
        )
    return bool(
        authority.get("quotation_policies", {}).get("ORDINARY_QUOTATION", {}).get("mode")
        != "REQUIRED"
        and allowed(authority["write"])
        and allowed(authority["scopes"].get("annotation.view_quotation", "none"))
        and allowed(authority["scopes"].get("annotation.bypass_quotation_review", "none"))
    )


def quote_capabilities(actor, project, quote=None, *, authorization=None, source=None):
    source = source if source is not None else source_for_project(project)
    eligible, _ = eligibility(project, source)
    review_eligible, _ = (
        eligibility(project, source, review=True)
        if quote and quote.status == "SUBMITTED"
        else (False, "")
    )
    if authorization is None:
        authorization = quotation_authorization(actor)
    own = authorization["person_id"] == project.pm_id

    def allowed(scope):
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    write = allowed(authorization["write"]) and (
        project.flow_revision < 7 or rev7_quote_manager(actor, authorization=authorization)
    )
    review = allowed(authorization["review"])
    if quote and quote.status == "SUBMITTED":
        from modules.approval.services import quotation_review_projection

        if "quote_reviews" not in authorization:
            authorization["quote_reviews"] = quotation_review_projection(
                actor, "PROJECT_QUOTATION", [quote.pk], authorization=authorization
            )
        review = review and authorization["quote_reviews"].get(quote.pk, True)
    amendable_source = amendment_source_valid(project, quote)
    from modules.approval.services import quotation_policy_capability

    policy = (
        None
        if project.flow_revision >= 7
        else quotation_policy_capability(
            authorization.get("quotation_policies", {}),
            "ORDINARY_QUOTATION",
            project.pm_id,
            has_bypass=can_submit_directly(actor, project, authorization=authorization),
        )
    )

    return dict(
        can_confirm_signing=can_confirm_signing(actor, project, quote, authorization=authorization),
        submission_policy=policy,
        can_submit_directly=eligible
        and can_submit_directly(actor, project, authorization=authorization),
        can_create=bool(write and eligible and quote is None),
        can_request_amendment=bool(
            project.flow_revision < 7
            and amendable_source
            and quote
            and quote.status == "SUCCEEDED"
            and project.status not in {"CLOSED", "VOIDED", "CANCELLED", "ENDED"}
            and allowed(
                authorization["scopes"].get("annotation.request_quotation_amendment", "none")
            )
        ),
        can_apply_amendment=bool(
            (
                rev7_quote_manager(actor, authorization=authorization)
                if project.flow_revision >= 7
                else authorization.get("quotation_policies", {})
                .get("QUOTATION_AMENDMENT", {})
                .get("mode")
                != "REQUIRED"
            )
            and amendable_source
            and quote
            and quote.status == "SUCCEEDED"
            and project.status not in {"CLOSED", "VOIDED", "CANCELLED", "ENDED"}
            and allowed(authorization["scopes"].get("annotation.apply_quotation_amendment", "none"))
        ),
        can_adjust_history=amendable_source
        and allowed(authorization["scopes"].get("annotation.adjust_quotation_history", "none")),
        can_edit=bool(write and eligible and quote and quote.status == "DRAFT"),
        can_submit=bool(
            write
            and eligible
            and quote
            and quote.status == "DRAFT"
            and (policy is None or not policy["blocked_reason"])
        ),
        can_review=bool(
            review
            and authorization["pmo"]
            and review_eligible
            and quote
            and quote.status == "SUBMITTED"
            and quote.submitted_by_id != actor.pk
        ),
        can_requote=bool(write and eligible and quote and quote.status == "RETURNED"),
    )


def quotation_authorization(actor):
    from modules.approval.services import quotation_policy_projection

    authorization = ProjectReadAuthorization(actor)
    scopes = authorization.scopes
    return {
        "rev7_quote_manager": rev7_quote_manager(
            actor, authorization={"person_id": authorization.person_id, "scopes": scopes}
        ),
        "person_id": authorization.person_id,
        "quotation_policies": quotation_policy_projection(
            actor,
            granular=authorization.granular,
            kinds=("ORDINARY_QUOTATION", "QUOTATION_AMENDMENT"),
        ),
        "routing_subject": authorization.routing_subject,
        "application_context": authorization.application_context,
        "reviewer_eligible": authorization.reviewer_eligible,
        "granular": authorization.granular,
        "scopes": scopes,
        "write": scopes["annotation.change_quotation"],
        "review": scopes["annotation.review_quotation"],
        "pmo": authorization.granular or scopes["annotation.manage_all_projects"] != "none",
    }


def quote_list_item(actor, project, quote, *, authorization=None, capabilities=None):
    submitted_count = getattr(project, "quotation_submitted_count", None)
    if submitted_count is None:
        submitted_count = ProjectQuote.objects.filter(
            project=project, is_legacy=False, submitted_at__isnull=False
        ).count()
    return dict(
        flow_revision=project.flow_revision,
        project_type=project.project_type,
        project_id=project.pk,
        project_code=project.project_code,
        project_name=project.project_name,
        customer_name=project.customer.customer_name,
        pm_name=project.pm.name,
        project_status=project.status,
        quote_id=quote.pk if quote else None,
        pricing_method=quote.pricing_method or None if quote else None,
        unit_price=quote.unit_price if quote else None,
        submitted_round_count=submitted_count,
        stage=quote.status
        if quote
        else "WAITING_QUOTE"
        if eligibility(project, source_for_project(project))[0]
        else "LEGACY",
        updated_at=quote.updated_at if quote else project.updated_at,
        capabilities=capabilities
        if capabilities is not None
        else quote_capabilities(actor, project, quote, authorization=authorization),
    )


def quotation_result(
    actor, quote, project=None, *, authorization=None, history=None, capabilities=None
):
    from modules.iam.services import attach_user_names

    project = project or quote.project
    # Default callers include write responses: establish a fresh projection after mutation.
    authorization = authorization if authorization is not None else quotation_authorization(actor)
    return quote_list_item(
        actor, project, quote, authorization=authorization, capabilities=capabilities
    ) | {
        "source_type": quote.source,
        "quotation_policy": quote.details.get("quotation_policy"),
        "source_application_id": quote.source_application_id,
        "status": quote.status,
        "round": quote.round,
        "previous_quote_id": quote.previous_quote_id,
        "version": quote.version,
        "currency": quote.currency,
        "project_plan": quote.project_plan,
        "theoretical_output": quote.theoretical_output,
        "profit_file_id": quote.profit_file_id,
        "profit_url": quote.profit_url,
        "requires_signing_confirmation": False,
        "signing_required_at_review": quote.signing_required_at_review,
        "aidp_project_id": quote.aidp_project_id,
        "aidp_subproject_id": quote.aidp_subproject_id,
        "signing_confirmation_result": quote.signing_confirmation_result,
        "signing_confirmed_at": quote.signing_confirmed_at,
        "signing_file_id": quote.signing_file_id,
        "signing_file_name": quote.signing_file.original_name if quote.signing_file_id else "",
        "signing_file_content_type": quote.signing_file.content_type
        if quote.signing_file_id
        else "",
        "created_by_id": quote.created_by_id,
        "submitted_by_id": quote.submitted_by_id,
        "submitted_at": quote.submitted_at,
        "created_at": quote.created_at,
        "source": quote.details.get("source", {}),
        "events": attach_user_names(
            quote.events.values(
                "id", "action", "actor_id", "recorded_at", "reason", "before", "after"
            )
        ),
        "history": history if history is not None else quote_history(project),
    }


def quotations(actor, *, search="", stage=None, offset=0, limit=50):
    from django.db.models import (
        BooleanField,
        Case,
        CharField,
        Count,
        Exists,
        F,
        OuterRef,
        Prefetch,
        Q,
        Subquery,
        Value,
        When,
    )
    from django.db.models.functions import Coalesce

    from ..models import (
        AcceptanceBatch,
        Invoice,
        PaymentPlan,
        ProjectStatusHistory,
        ProjectTrialResultRevision,
        Receivable,
    )
    from ..models.settlement import SettlementInvoice, SettlementReceipt

    authorization = quotation_authorization(actor)

    latest = ProjectQuote.objects.filter(project_id=OuterRef("pk"), is_legacy=False).order_by(
        "-round"
    )
    rows = (
        filter_project_list_search(quotation_projects(actor, authorization=authorization), search)
        .filter(
            Q(trial__result="SUCCESS", trial__status="SUCCEEDED")
            | Q(Exists(latest))
            | Q(flow_revision__gte=7, project_type="SUBPROJECT", initiation__status="APPROVED")
        )
        .annotate(
            latest_quote_id=Subquery(latest.values("pk")[:1]),
            latest_stage=Subquery(latest.values("status")[:1]),
            quotation_submitted_count=Coalesce(
                Subquery(
                    ProjectQuote.objects.filter(
                        project_id=OuterRef("pk"), is_legacy=False, submitted_at__isnull=False
                    )
                    .order_by()
                    .values("project_id")
                    .annotate(total=Count("pk"))
                    .values("total")[:1]
                ),
                0,
            ),
        )
    )
    blockers = Q()
    linked_models = {
        "quote": ProjectQuote,
        "established": ProjectStatusHistory,
        "acceptance": AcceptanceBatch,
        "invoice": Invoice,
        "payment_plan": PaymentPlan,
        "receivable": Receivable,
        "settlement_invoice": SettlementInvoice,
        "settlement_receipt": SettlementReceipt,
    }
    for name, model in linked_models.items():
        query = model.objects.filter(project_id=OuterRef("pk"))
        if name == "established":
            query = query.filter(to_status="ESTABLISHED")
        alias = f"_quotation_has_{name}"
        rows = rows.alias(**{alias: Exists(query)})
        blockers &= Q(**{alias: False})
    rows = rows.alias(
        _quotation_has_revision=Exists(
            ProjectTrialResultRevision.objects.filter(
                trial__project_id=OuterRef("pk"), result="SUCCESS"
            )
        )
    )
    legacy_condition = (
        Q(
            commercial_workflow_version=1,
            status="QUOTING",
            trial__result="SUCCESS",
            trial__status="SUCCEEDED",
            _quotation_has_revision=True,
        )
        & blockers
    )
    if ProjectQuote.objects.filter(is_legacy=True).exists():
        legacy_condition = Q(pk__in=[])
    rows = rows.annotate(
        _legacy_quotation_eligible=Case(
            When(legacy_condition, then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        )
    )
    rows = rows.annotate(
        _quotation_stage=Case(
            When(latest_stage__isnull=False, then=F("latest_stage")),
            When(
                Q(
                    commercial_workflow_version=2,
                    status="WAITING_QUOTE",
                    _quotation_has_revision=True,
                )
                | Q(
                    flow_revision__gte=7,
                    project_type="SUBPROJECT",
                    status="WAITING_QUOTE",
                    initiation__status="APPROVED",
                )
                | Q(_legacy_quotation_eligible=True),
                then=Value("WAITING_QUOTE"),
            ),
            default=Value("LEGACY"),
            output_field=CharField(),
        )
    )
    summary = {
        value: 0
        for value in ("WAITING_QUOTE", "DRAFT", "SUBMITTED", "RETURNED", "SUCCEEDED", "LEGACY")
    }
    for entry in rows.order_by().values("_quotation_stage").annotate(total=Count("pk")):
        summary[entry["_quotation_stage"]] = entry["total"]
    if stage == "ACTIONABLE":
        rows = rows.filter(_quotation_stage__in=["WAITING_QUOTE", "DRAFT", "RETURNED"])
    elif stage:
        rows = rows.filter(_quotation_stage=stage)
    count = rows.count()
    # Evaluate complex eligibility only on the narrow page projection. Joining all
    # display columns into it inflates planner/JIT work before LIMIT can help.
    page_metadata = list(
        rows.order_by("-updated_at", "-pk").values(
            "pk", "latest_quote_id", "quotation_submitted_count", "_legacy_quotation_eligible"
        )[offset : offset + limit]
    )
    projects = (
        quotation_projects(actor, authorization=authorization)
        .filter(pk__in=[row["pk"] for row in page_metadata])
        .select_related("customer", "requirement", "pm", "trial", "initiation")
        .prefetch_related(
            Prefetch(
                "trial__result_revisions",
                queryset=ProjectTrialResultRevision.objects.order_by("-revision"),
                to_attr="_quote_revisions",
            )
        )
        .in_bulk()
    )
    page = []
    for metadata in page_metadata:
        project = projects.get(metadata["pk"])
        if project is None:
            continue
        for name, value in metadata.items():
            if name != "pk":
                setattr(project, name, value)
        page.append(project)
    quotes = ProjectQuote.objects.in_bulk(
        row.latest_quote_id for row in page if row.latest_quote_id
    )
    from modules.approval.services import quotation_review_projection

    authorization["quote_reviews"] = quotation_review_projection(
        actor, "PROJECT_QUOTATION", list(quotes), authorization=authorization
    )
    return {
        "count": count,
        "summary": summary,
        "items": [
            quote_list_item(
                actor, row, quotes.get(row.latest_quote_id), authorization=authorization
            )
            for row in page
        ],
    }


def quotation_context(actor, project_id):
    authorization = quotation_authorization(actor)
    project = quotation_project(actor, project_id, authorization=authorization)
    source = source_for_project(project)
    eligible, reason = eligibility(project, source)
    quote = ProjectQuote.objects.filter(project=project, is_legacy=False).order_by("-round").first()
    history = quote_history(project)
    capabilities = quote_capabilities(
        actor, project, quote, authorization=authorization, source=source
    )
    return dict(
        flow_revision=project.flow_revision,
        project_id=project.pk,
        commercial_workflow_version=project.commercial_workflow_version,
        requires_signing_confirmation=False,
        source=source,
        eligible=eligible,
        blocked_reason=reason,
        latest_quote=quotation_result(
            actor,
            quote,
            project,
            authorization=authorization,
            history=history,
            capabilities=capabilities,
        )
        if quote
        else None,
        history=history,
        pricing_methods=[item.value for item in PricingMethod],
        capabilities=capabilities,
    )


def quotation_detail(actor, quote_id, *, authorization=None):
    pointer = get_object_or_404(ProjectQuote, pk=quote_id, is_legacy=False)
    if authorization is None:
        authorization = quotation_authorization(actor)
    elif "quotation_policies" not in authorization:
        from modules.approval.services import quotation_policy_projection

        authorization["quotation_policies"] = quotation_policy_projection(actor)
    project = quotation_project(actor, pointer.project_id, authorization=authorization)
    authorization = {
        **authorization,
        "write": authorization["scopes"]["annotation.change_quotation"],
        "review": authorization["scopes"]["annotation.review_quotation"],
        "pmo": authorization["granular"]
        or authorization["scopes"]["annotation.manage_all_projects"] != "none",
    }
    return quotation_result(actor, pointer, project, authorization=authorization)


def quotation_task_scope(actor, *, review=False, authorization=None):
    """Public read projection for fixed quotation approval visibility."""
    from .access import manages_projects

    if authorization is not None:
        scopes = authorization["scopes"]
        if scopes["annotation.view_quotation"] == "none" or (
            authorization["granular"] and scopes["annotation.view_project"] == "none"
        ):
            return ProjectQuote.objects.none()
        rows = quotation_projects(actor, authorization=authorization)
        if review:
            if (
                not authorization["granular"] and scopes["annotation.manage_all_projects"] == "none"
            ) or scopes["annotation.review_quotation"] == "none":
                return ProjectQuote.objects.none()
            rows = rows.filter(
                pk__in=quotation_projects(
                    actor, "annotation.review_quotation", authorization=authorization
                ).values("pk")
            )
        return ProjectQuote.objects.filter(project__in=rows, is_legacy=False).values("pk")
    if not project_has_permission(actor, "annotation.view_quotation"):
        return ProjectQuote.objects.none()
    if business_permissions_enabled() and not project_has_permission(
        actor, "annotation.view_project"
    ):
        return ProjectQuote.objects.none()
    rows = quotation_projects(actor)
    if review:
        if (
            not business_permissions_enabled() and not manages_projects(actor)
        ) or not project_has_permission(actor, "annotation.review_quotation"):
            return ProjectQuote.objects.none()
        rows = rows.filter(
            pk__in=quotation_projects(actor, "annotation.review_quotation").values("pk")
        )
    return ProjectQuote.objects.filter(project__in=rows, is_legacy=False).values("pk")
