"""Read-only, permission-filtered signing projection from one approved quote."""

from ..models import ProjectQuote


def project_signing_summaries(actor, page, *, authorization):
    result = {project.pk: None for project in page}
    allowed = [
        project
        for project in page
        if actor.is_active
        and not project.is_legacy
        and authorization.has_permission(
            actor, "annotation.view_project", owner_person_id=project.pm_id
        )
        and authorization.has_permission(
            actor, "annotation.view_quotation", owner_person_id=project.pm_id
        )
    ]
    if not allowed:
        return result
    quotes = ProjectQuote.objects.filter(project_id__in=[p.pk for p in allowed], is_legacy=False)
    # PostgreSQL DISTINCT ON: at most one row per project, independent of round count.
    latest = {
        quote.project_id: quote
        for quote in quotes.order_by("project_id", "-round", "-pk").distinct("project_id")
    }
    approved = {
        quote.project_id: quote
        for quote in quotes.filter(status="SUCCEEDED")
        .select_related("signing_file")
        .order_by("project_id", "-round", "-pk")
        .distinct("project_id")
    }
    for project in allowed:
        quote, current = approved.get(project.pk), latest.get(project.pk)
        state = "PENDING" if project.customer.requires_quotation_signing else "NOT_REQUIRED"
        if quote:
            state = "HISTORICAL"
            if project.flow_revision >= 7 and quote.signing_required_at_review is True:
                state = "PENDING"
            if quote.signing_required_at_review is False:
                state = "NOT_REQUIRED"
            elif (
                quote.signing_required_at_review is True
                and quote.signing_confirmation_result == "CONFIRMED"
                and quote.signing_confirmed_at
                and quote.signing_file
                and quote.signing_file.project_id == project.pk
                and quote.signing_file.purpose == "SIGNING"
                and quote.signing_file.status == "READY"
            ):
                state = "CONFIRMED"
        confirmed = state == "CONFIRMED"
        result[project.pk] = {
            "state": state,
            "quote_id": quote.pk if quote else None,
            "quote_round": quote.round if quote else None,
            "latest_quote_status": current.status if current else None,
            "has_newer_quote": bool(quote and current and current.round > quote.round),
            "aidp_project_id": quote.aidp_project_id if confirmed else "",
            "aidp_subproject_id": quote.aidp_subproject_id if confirmed else "",
            "signing_confirmation_result": quote.signing_confirmation_result if confirmed else "",
            "signing_confirmed_at": quote.signing_confirmed_at if confirmed else None,
            "signing_file_id": quote.signing_file_id if confirmed else None,
            "signing_file_name": quote.signing_file.original_name if confirmed else "",
            "signing_file_content_type": quote.signing_file.content_type if confirmed else "",
        }
    return result
