"""Permission-filtered project signing projection, independent of quotation state."""

from modules.iam.services import user_display_names

from ..models import ProjectQuote, ProjectSigning
from ..pricing import PricingMethod
from .project_read_authorization import member_permissions_for_project
from .project_signing_management import can_manage_project_signing, signing_scope_owners
from .quoted_efficiency import remember_piecework


def project_quotation_summaries(actor, page, *, authorization):
    result = {project.pk: None for project in page}
    quote_projects = [
        project.pk
        for project in page
        if not project.is_legacy
        and authorization.has_permission(
            actor, "annotation.view_project", owner_person_id=project.pm_id
        )
        and authorization.has_permission(
            actor, "annotation.view_quotation", owner_person_id=project.pm_id
        )
    ]
    latest = {
        quote.project_id: quote
        for quote in ProjectQuote.objects.filter(project_id__in=quote_projects, is_legacy=False)
        .order_by("project_id", "-round", "-pk")
        .distinct("project_id")
    }
    # The effective quote is read for every visible project once: whether it is 计件 decides
    # the 报价人效 display/edit for anyone who may open the project, while price and method
    # below stay limited to quotation readers.
    effective = {
        quote.project_id: quote
        for quote in ProjectQuote.objects.filter(
            project_id__in=[project.pk for project in page if not project.is_legacy],
            is_legacy=False,
            status="SUCCEEDED",
        )
        .order_by("project_id", "-round", "-pk")
        .distinct("project_id")
    }
    remember_piecework(
        page,
        {
            project_id
            for project_id, quote in effective.items()
            if quote.pricing_method == PricingMethod.PIECEWORK
        },
    )
    readable = set(quote_projects)
    approved = {
        project_id: quote for project_id, quote in effective.items() if project_id in readable
    }
    deferred_ids = {p.pk for p in page if p.quotation_timing == "DEFERRED_BEFORE_ACCEPTANCE"}
    if deferred_ids:
        priced = set(
            ProjectQuote.objects.filter(
                project_id__in=deferred_ids, status="SUCCEEDED", unit_price__gt=0
            ).values_list("project_id", flat=True)
        )
        for p in page:
            if p.pk in deferred_ids:
                p.pending_deferred_price = p.pk not in priced
    submitters = user_display_names(
        quote.submitted_by_id for quote in latest.values() if quote.source == "SUPPLEMENTARY"
    )
    for project_id in quote_projects:
        source, current = approved.get(project_id), latest.get(project_id)
        result[project_id] = {
            "is_supplementary": bool(current and current.source == "SUPPLEMENTARY"),
            "submitted_by_name": submitters.get(current.submitted_by_id)
            if current and current.source == "SUPPLEMENTARY"
            else None,
            "quote_id": source.pk if source else None,
            "quote_round": source.round if source else None,
            "latest_quote_status": current.status if current else None,
            "has_newer_quote": bool(source and current and current.round > source.round),
            "pricing_method": source.pricing_method if source else None,
            "unit_price": source.unit_price if source else None,
        }
    return result


def project_signing_summaries(actor, page, *, authorization, quotation_summaries=None):
    result = {project.pk: None for project in page}
    owners = signing_scope_owners(actor, authorization=authorization)
    independent = {
        project.pk
        for project in page
        if not project.is_legacy
        and ("self" if authorization.person_id == project.pm_id else "other") in owners
    }
    allowed = [
        project
        for project in page
        if not project.is_legacy
        and (
            project.pk in independent
            or "signing_read" in member_permissions_for_project(authorization, actor, project.pk)
        )
    ]
    if not allowed:
        return result
    rows = {
        row.project_id: row
        for row in ProjectSigning.objects.filter(
            project_id__in=[project.pk for project in allowed]
        ).select_related("signing_file")
    }
    if quotation_summaries is None:
        quotation_summaries = project_quotation_summaries(actor, page, authorization=authorization)
    for project in allowed:
        row = rows.get(project.pk)
        required = row.required if row else project.customer.requires_quotation_signing
        state = row.state if row else "PENDING" if required else "NOT_REQUIRED"
        quotation = quotation_summaries[project.pk] if project.pk in independent else None
        file = row.signing_file if row and project.pk in independent else None
        result[project.pk] = {
            "required": required,
            "state": state,
            "version": row.version if row else 1,
            "can_manage": can_manage_project_signing(actor, project, authorization=authorization),
            "can_view_quotation": quotation is not None,
            "quote_id": quotation["quote_id"] if quotation else None,
            "quote_round": quotation["quote_round"] if quotation else None,
            "latest_quote_status": quotation["latest_quote_status"] if quotation else None,
            "has_newer_quote": quotation["has_newer_quote"] if quotation else False,
            "aidp_project_id": row.aidp_project_id if row else "",
            "aidp_subproject_id": row.aidp_subproject_id if row else "",
            "signing_confirmation_result": "CONFIRMED" if state == "CONFIRMED" else "",
            "signing_confirmed_at": row.signing_confirmed_at if row else None,
            "signing_file_id": file.pk if file else None,
            "signing_file_name": file.original_name if file else "",
            "signing_file_content_type": file.content_type if file else "",
        }
    return result
