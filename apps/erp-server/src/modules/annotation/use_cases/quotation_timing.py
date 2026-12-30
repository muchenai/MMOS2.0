"""Pricing prerequisites are fixed by the effective initiation, independently of hierarchy."""

from django.db.models import Q
from ninja.errors import HttpError

from ..models import ProjectQuote

DEFERRED = "DEFERRED_BEFORE_ACCEPTANCE"
DEFERRED_STATES = ("WAITING_START", "OPERATING", "PAUSED", "STAGE_DELIVERED", "FINAL_DELIVERED")
DEFERRED_QUERY = Q(quotation_timing=DEFERRED, status__in=DEFERRED_STATES)
PRICING_QUERY = Q(status="WAITING_QUOTE") | DEFERRED_QUERY


def deferred_completion(project):
    return project.quotation_timing == DEFERRED and project.status in DEFERRED_STATES


def needs_trial(project):
    if project.requires_trial is None:
        return project.project_type == "ORDINARY"
    return project.requires_trial


def effective_quotes():
    return ProjectQuote.objects.filter(status="SUCCEEDED", unit_price__gt=0)


def effective_quote(project):
    return effective_quotes().filter(project=project).order_by("-round", "-pk").first()


def require_acceptance_price(project):
    if project.status == "CLOSED" and getattr(project, "manual_closure", None):
        if not effective_quotes().filter(project=project, is_legacy=False).exists():
            raise HttpError(409, "QUOTATION_REQUIRED_BEFORE_ACCEPTANCE 请联系 PMO 补齐生效报价")
        return
    # Pre-cutover in-flight batches retain their original approval path.
    if (project.quotation_timing or project.requires_trial is not None) and not effective_quote(
        project
    ):
        raise HttpError(409, "QUOTATION_REQUIRED_BEFORE_ACCEPTANCE 请联系 PMO 补齐生效报价")
